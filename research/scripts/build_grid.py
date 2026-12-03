"""
설정된 GRID_SIZE_M 기준 격자 생성 → research.grid_{GRID_SIZE_M}m 테이블.

1. admin_boundary 전체 union → EPSG:5179 변환
2. 5179 bbox 기반 격자 생성
3. centroid가 행정구역 내에 있는 격자만 유지
4. 시군구(sig_cd) 할당
5. pv_facility spatial join → y_g_obs 집계
6. parquet 내보내기

실행:
    uv run python research/scripts/build_grid.py
"""
import logging
import sys
import time

import geopandas as gpd
import numpy as np
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values
from shapely.geometry import box

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from config import (
    DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD,
    CRS_CALC, CRS_STORE, SRID_CALC, SRID_STORE,
    GRID_SIZE_M, OUTPUTS_DIR,
)

GRID_TABLE = f"research.grid_{GRID_SIZE_M}m"
GRID_OUTPUT = OUTPUTS_DIR / f"grid_{GRID_SIZE_M}m.parquet"
GRID_INDEX_PREFIX = f"idx_grid{GRID_SIZE_M}"

DDL = f"""
CREATE SCHEMA IF NOT EXISTS research;

DROP TABLE IF EXISTS {GRID_TABLE} CASCADE;
CREATE TABLE {GRID_TABLE} (
    grid_id SERIAL PRIMARY KEY,
    sig_cd VARCHAR(10),
    geom_4326 GEOMETRY(POLYGON, 4326),
    geom_5179 GEOMETRY(POLYGON, 5179),
    centroid_5179 GEOMETRY(POINT, 5179),
    y_g_obs INTEGER DEFAULT 0
);

CREATE INDEX {GRID_INDEX_PREFIX}_geom4326 ON {GRID_TABLE} USING GIST (geom_4326);
CREATE INDEX {GRID_INDEX_PREFIX}_geom5179 ON {GRID_TABLE} USING GIST (geom_5179);
CREATE INDEX {GRID_INDEX_PREFIX}_centroid ON {GRID_TABLE} USING GIST (centroid_5179);
CREATE INDEX {GRID_INDEX_PREFIX}_sigcd ON {GRID_TABLE} (sig_cd);
"""


def get_connection():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT,
        dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD,
    )


def load_admin_boundaries(conn) -> gpd.GeoDataFrame:
    """admin_boundary 테이블에서 시군구 경계 로드."""
    logger.info("admin_boundary 로드...")
    sql = """
        SELECT sig_cd, sig_kor_nm,
               ST_AsText(geom) AS geom_wkt
        FROM admin_boundary
    """
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()

    from shapely import wkt
    records = []
    for sig_cd, sig_nm, geom_wkt in rows:
        geom = wkt.loads(geom_wkt)
        records.append({"sig_cd": sig_cd, "sig_nm": sig_nm, "geometry": geom})

    gdf = gpd.GeoDataFrame(records, crs=CRS_STORE)
    logger.info(f"시군구 {len(gdf)}개 로드")
    return gdf


def generate_grid(admin_gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """행정구역 union의 bbox 기반 설정 격자 생성."""
    # EPSG:5179 변환
    admin_5179 = admin_gdf.to_crs(CRS_CALC)
    # 잘못된 지오메트리 수정 (TopologyException 방지)
    admin_5179["geometry"] = admin_5179["geometry"].buffer(0)
    union_geom = admin_5179.union_all()

    minx, miny, maxx, maxy = union_geom.bounds
    logger.info(f"5179 bbox: ({minx:.0f}, {miny:.0f}) ~ ({maxx:.0f}, {maxy:.0f})")

    # 격자 그리드 좌상단 시작점 정렬
    x_start = np.floor(minx / GRID_SIZE_M) * GRID_SIZE_M
    y_start = np.floor(miny / GRID_SIZE_M) * GRID_SIZE_M
    x_end = np.ceil(maxx / GRID_SIZE_M) * GRID_SIZE_M
    y_end = np.ceil(maxy / GRID_SIZE_M) * GRID_SIZE_M

    nx = int((x_end - x_start) / GRID_SIZE_M)
    ny = int((y_end - y_start) / GRID_SIZE_M)
    total = nx * ny
    logger.info(f"격자 후보: {nx} × {ny} = {total:,}셀")

    # 격자 생성
    from shapely.strtree import STRtree
    from shapely.geometry import Point

    # union_geom의 prepared geometry로 빠른 contains 판별
    t0 = time.time()
    cells = []
    centroids = []
    xs = np.arange(x_start, x_end, GRID_SIZE_M)
    ys = np.arange(y_start, y_end, GRID_SIZE_M)

    for y in ys:
        for x in xs:
            cx = x + GRID_SIZE_M / 2
            cy = y + GRID_SIZE_M / 2
            centroids.append(Point(cx, cy))
            cells.append(box(x, y, x + GRID_SIZE_M, y + GRID_SIZE_M))

    logger.info(f"격자 후보 생성: {len(cells):,}셀 ({time.time() - t0:.1f}s)")

    # centroid가 행정구역 내에 있는 것만 유지
    t0 = time.time()
    centroid_gdf = gpd.GeoDataFrame(geometry=centroids, crs=CRS_CALC)

    # spatial join으로 행정구역 내 centroid 필터
    admin_5179_simple = admin_5179[["sig_cd", "geometry"]].copy()
    joined = gpd.sjoin(centroid_gdf, admin_5179_simple, how="inner", predicate="within")
    valid_indices = joined.index.unique()
    logger.info(f"행정구역 내 격자: {len(valid_indices):,}셀 ({time.time() - t0:.1f}s)")

    # sig_cd 할당 (중복 시 첫 번째)
    sig_cd_map = joined.groupby(joined.index)["sig_cd"].first()

    grid_cells = [cells[i] for i in valid_indices]
    grid_centroids = [centroids[i] for i in valid_indices]
    grid_sig_cds = [sig_cd_map.get(i, None) for i in valid_indices]

    grid_gdf = gpd.GeoDataFrame({
        "sig_cd": grid_sig_cds,
        "geometry": grid_cells,
        "centroid": grid_centroids,
    }, crs=CRS_CALC)

    return grid_gdf


def count_pv_per_grid(conn, grid_gdf: gpd.GeoDataFrame) -> pd.Series:
    """pv_facility와 spatial join → 격자별 PV 개수."""
    logger.info("pv_facility spatial join으로 y_g_obs 집계...")

    # pv_facility 좌표 로드
    sql = """
        SELECT ST_X(ST_Transform(geom, %s)) AS x,
               ST_Y(ST_Transform(geom, %s)) AS y
        FROM pv_facility
        WHERE geom IS NOT NULL
    """
    with conn.cursor() as cur:
        cur.execute(sql, (SRID_CALC, SRID_CALC))
        pv_rows = cur.fetchall()

    logger.info(f"PV 좌표 {len(pv_rows):,}건 로드")

    from shapely.geometry import Point
    pv_points = [Point(x, y) for x, y in pv_rows]
    pv_gdf = gpd.GeoDataFrame(geometry=pv_points, crs=CRS_CALC)

    # spatial join
    t0 = time.time()
    joined = gpd.sjoin(pv_gdf, grid_gdf[["geometry"]].reset_index(), how="inner", predicate="within")
    right_col = [c for c in joined.columns if c.startswith("index_right") or c == "index_right"][0]
    counts = joined.groupby(right_col).size()
    logger.info(f"PV spatial join 완료: {counts.sum():,}건 → {len(counts):,}격자 ({time.time() - t0:.1f}s)")

    return counts


def main():
    conn = get_connection()
    try:
        # 1. 행정경계 로드
        admin_gdf = load_admin_boundaries(conn)

        # 2. 격자 생성
        logger.info(f"{GRID_SIZE_M}m 격자 생성 시작...")
        t_total = time.time()
        grid_gdf = generate_grid(admin_gdf)
        logger.info(f"격자 생성 완료: {len(grid_gdf):,}셀")

        # 3. PV 카운트
        pv_counts = count_pv_per_grid(conn, grid_gdf)
        grid_gdf["y_g_obs"] = 0
        grid_gdf.loc[pv_counts.index, "y_g_obs"] = pv_counts.values

        # 4. DDL 실행
        logger.info(f"{GRID_TABLE} 테이블 생성...")
        with conn.cursor() as cur:
            cur.execute(DDL)
        conn.commit()

        # 5. 4326 변환 후 INSERT
        logger.info("격자 DB 적재 시작...")
        grid_4326 = grid_gdf.copy()
        grid_4326["geom_4326"] = grid_gdf["geometry"].to_crs(CRS_STORE)
        grid_4326["centroid_4326"] = gpd.GeoSeries(grid_gdf["centroid"], crs=CRS_CALC).to_crs(CRS_STORE)

        rows = []
        for idx, row in grid_gdf.iterrows():
            geom_5179_wkt = row["geometry"].wkt
            centroid_5179_wkt = row["centroid"].wkt
            geom_4326_wkt = grid_4326.loc[idx, "geom_4326"].wkt
            rows.append((
                row["sig_cd"],
                f"SRID=4326;{geom_4326_wkt}",
                f"SRID=5179;{geom_5179_wkt}",
                f"SRID=5179;{centroid_5179_wkt}",
                int(row["y_g_obs"]),
            ))

        sql = f"""INSERT INTO {GRID_TABLE}
                 (sig_cd, geom_4326, geom_5179, centroid_5179, y_g_obs) VALUES %s"""
        template = "(%s, ST_GeomFromEWKT(%s), ST_GeomFromEWKT(%s), ST_GeomFromEWKT(%s), %s)"

        BATCH = 5000
        with conn.cursor() as cur:
            for i in range(0, len(rows), BATCH):
                batch = rows[i:i + BATCH]
                execute_values(cur, sql, batch, template=template, page_size=BATCH)
                conn.commit()
                if (i // BATCH) % 10 == 0:
                    logger.info(f"  적재: {min(i + BATCH, len(rows)):,} / {len(rows):,}")

        # ANALYZE
        with conn.cursor() as cur:
            cur.execute(f"ANALYZE {GRID_TABLE}")
        conn.commit()

        # 검증
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM {GRID_TABLE}")
            total = cur.fetchone()[0]
            cur.execute(f"SELECT COUNT(DISTINCT sig_cd) FROM {GRID_TABLE}")
            n_sig = cur.fetchone()[0]
            cur.execute(f"SELECT SUM(y_g_obs) FROM {GRID_TABLE}")
            total_pv = cur.fetchone()[0]

        logger.info(f"{GRID_TABLE} 적재 완료:")
        logger.info(f"  격자 수: {total:,}")
        logger.info(f"  시군구 수: {n_sig}")
        logger.info(f"  PV 총합: {total_pv:,}")
        logger.info(f"  총 소요: {time.time() - t_total:.1f}s")

        # 6. parquet 내보내기
        export_path = GRID_OUTPUT
        export_df = pd.DataFrame({
            "grid_id": range(1, len(grid_gdf) + 1),
            "sig_cd": grid_gdf["sig_cd"].values,
            "centroid_x_5179": [g.x for g in grid_gdf["centroid"]],
            "centroid_y_5179": [g.y for g in grid_gdf["centroid"]],
            "y_g_obs": grid_gdf["y_g_obs"].values,
        })
        export_df.to_parquet(str(export_path), index=False)
        logger.info(f"parquet 내보내기: {export_path}")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
