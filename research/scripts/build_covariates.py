"""
격자별 공변량 계산 → research.grid_master 테이블.

계산 그룹:
1. 래스터 공변량: GHI, elevation, slope, aspect_cos (rasterstats)
2. 거리 공변량: dist_road, dist_major_road, dist_powerline, dist_substation, dist_urban (PostGIS KNN)
3. 버퍼 비율: road_density_1km, developable_ratio_1km, urban_ratio_1km (PostGIS)
4. LULC: lulc_class, developable_ratio (PostGIS)
5. 이진 파생 변수: mask_water, mask_steep, mask_forest, mask_hard
6. 로그 변환: log_dist_* (5개)

실행:
    uv run python research/scripts/build_covariates.py
"""
import logging
import sys
import time
from collections import defaultdict

import numpy as np
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from config import (
    DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD,
    SRID_CALC,
    DEM_RAW, GHI_RAW, NDVI_RAW, SLOPE_TIF, ASPECT_COS_TIF,
    LULC_DEVELOPABLE, LULC_URBAN, LULC_WATER, LULC_FOREST,
    MAJOR_ROAD_TYPES, SLOPE_THRESHOLD, OUTPUTS_DIR,
)

DDL = """
CREATE SCHEMA IF NOT EXISTS research;

DROP TABLE IF EXISTS research.grid_master CASCADE;
CREATE TABLE research.grid_master (
    grid_id INTEGER PRIMARY KEY,
    sig_cd VARCHAR(10),
    -- 래스터 공변량
    ghi DOUBLE PRECISION,
    ndvi DOUBLE PRECISION,
    elevation DOUBLE PRECISION,
    slope DOUBLE PRECISION,
    aspect_cos DOUBLE PRECISION,
    -- 거리 공변량 (미터)
    dist_road DOUBLE PRECISION,
    dist_major_road DOUBLE PRECISION,
    dist_powerline DOUBLE PRECISION,
    dist_substation DOUBLE PRECISION,
    dist_urban DOUBLE PRECISION,
    -- 로그 거리
    log_dist_road DOUBLE PRECISION,
    log_dist_major_road DOUBLE PRECISION,
    log_dist_powerline DOUBLE PRECISION,
    log_dist_substation DOUBLE PRECISION,
    log_dist_urban DOUBLE PRECISION,
    -- 버퍼 비율
    road_density_1km DOUBLE PRECISION,
    developable_ratio DOUBLE PRECISION,
    developable_ratio_1km DOUBLE PRECISION,
    urban_ratio_1km DOUBLE PRECISION,
    -- LULC
    lulc_class VARCHAR(10),
    -- Hard mask / 이진 파생 변수
    mask_water SMALLINT DEFAULT 1,
    mask_steep SMALLINT DEFAULT 1,
    mask_forest SMALLINT DEFAULT 1,
    mask_hard SMALLINT DEFAULT 1,
    -- 타깃
    y_g_obs INTEGER DEFAULT 0
);
"""


def get_connection():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT,
        dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD,
    )


def load_grid(conn) -> pd.DataFrame:
    """현재 격자 테이블에서 격자 정보 로드."""
    sql = f"""
        SELECT grid_id, sig_cd, y_g_obs,
               ST_X(centroid_5179) AS cx, ST_Y(centroid_5179) AS cy,
               ST_AsText(geom_4326) AS geom_wkt_4326
        FROM {GRID_TABLE}
        ORDER BY grid_id
    """
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    df = pd.DataFrame(rows, columns=["grid_id", "sig_cd", "y_g_obs", "cx", "cy", "geom_wkt_4326"])
    logger.info(f"격자 {len(df):,}건 로드")
    return df


# ──────────────────────────────────────────────────────────────
# 1. 래스터 공변량
# ──────────────────────────────────────────────────────────────

def compute_raster_stats(grid_df: pd.DataFrame) -> pd.DataFrame:
    """래스터 파일 → 격자별 zonal statistics (mean)."""
    from rasterstats import zonal_stats
    from shapely import wkt

    logger.info("래스터 공변량 계산 시작...")
    polygons = [wkt.loads(w) for w in grid_df["geom_wkt_4326"]]

    raster_configs = [
        ("elevation",  str(DEM_RAW)),
        ("slope",      str(SLOPE_TIF)),
        ("aspect_cos", str(ASPECT_COS_TIF)),
    ]
    if GHI_RAW.exists():
        raster_configs.append(("ghi", str(GHI_RAW)))
    else:
        logger.warning(f"GHI 파일 없음 ({GHI_RAW}) — ghi 컬럼은 NULL")

    if NDVI_RAW.exists():
        raster_configs.append(("ndvi", str(NDVI_RAW)))
    else:
        logger.warning(f"NDVI 파일 없음 ({NDVI_RAW}) — ndvi 컬럼은 NULL (collect_ndvi.py 먼저 실행)")

    result = pd.DataFrame({"grid_id": grid_df["grid_id"]})
    for name, raster_path in raster_configs:
        t0 = time.time()
        try:
            stats = zonal_stats(polygons, raster_path, stats=["mean"], nodata=-9999)
            values = [s["mean"] for s in stats]
            result[name] = values
            valid = sum(1 for v in values if v is not None)
            logger.info(f"  {name}: {valid:,}/{len(values):,} 유효 ({time.time() - t0:.1f}s)")
        except Exception as e:
            logger.error(f"  {name} 실패: {e}")
            result[name] = None

    return result


# ──────────────────────────────────────────────────────────────
# 2. 거리 공변량 (PostGIS KNN)
# ──────────────────────────────────────────────────────────────

def _knn_distance(conn, grid_df: pd.DataFrame, col_name: str,
                  table: str, geom_col: str, where: str = "") -> pd.Series:
    """시군구 배치 KNN 거리 계산 공통 함수."""
    sig_cds = grid_df["sig_cd"].unique()
    dist_map = {}
    batch_count = 0
    t0 = time.time()

    for sig_cd in sig_cds:
        sql = f"""
            SELECT g.grid_id,
                   (SELECT ST_Distance(g.centroid_5179, ST_Transform(t.{geom_col}, %(srid)s))
                    FROM {table} t
                    {where}
                    ORDER BY g.centroid_5179 <-> ST_Transform(t.{geom_col}, %(srid)s)
                    LIMIT 1) AS dist
            FROM {GRID_TABLE} g
            WHERE g.sig_cd = %(sig_cd)s
        """
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '120s'")
                cur.execute(sql, {"srid": SRID_CALC, "sig_cd": sig_cd})
                for grid_id, dist in cur.fetchall():
                    dist_map[grid_id] = dist
            batch_count += 1
            if batch_count % 50 == 0:
                logger.info(f"    {col_name}: {batch_count}/{len(sig_cds)} 시군구 완료")
        except Exception as e:
            logger.warning(f"    {col_name} sig_cd={sig_cd} 실패: {e}")
            conn.rollback()

    series = grid_df["grid_id"].map(dist_map)
    valid = series.notna().sum()
    logger.info(f"  {col_name}: {valid:,}/{len(grid_df):,} 유효 ({time.time() - t0:.1f}s)")
    return series


def compute_distances(conn, grid_df: pd.DataFrame) -> pd.DataFrame:
    """PostGIS KNN <-> 연산자로 최근접 거리 계산."""
    logger.info("거리 공변량 계산 시작...")
    result = pd.DataFrame({"grid_id": grid_df["grid_id"]})

    # dist_road: 모든 등급 (어떤 도로든 최소 접근 가능성)
    logger.info("  dist_road 계산 (전체 도로)...")
    result["dist_road"] = _knn_distance(
        conn, grid_df, "dist_road", "public.road", "geom"
    )

    # dist_major_road: secondary 이상 (공사 차량 진입 가능 등급)
    logger.info("  dist_major_road 계산 (secondary 이상)...")
    major_types_sql = "WHERE t.highway IN %s"
    sig_cds = grid_df["sig_cd"].unique()
    dist_map = {}
    t0 = time.time()
    batch_count = 0
    for sig_cd in sig_cds:
        sql = f"""
            SELECT g.grid_id,
                   (SELECT ST_Distance(g.centroid_5179, ST_Transform(t.geom, %(srid)s))
                    FROM public.road t
                    WHERE t.highway = ANY(%(types)s)
                    ORDER BY g.centroid_5179 <-> ST_Transform(t.geom, %(srid)s)
                    LIMIT 1) AS dist
            FROM {GRID_TABLE} g
            WHERE g.sig_cd = %(sig_cd)s
        """
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '120s'")
                cur.execute(sql, {"srid": SRID_CALC, "sig_cd": sig_cd,
                                  "types": list(MAJOR_ROAD_TYPES)})
                for grid_id, dist in cur.fetchall():
                    dist_map[grid_id] = dist
            batch_count += 1
            if batch_count % 50 == 0:
                logger.info(f"    dist_major_road: {batch_count}/{len(sig_cds)} 시군구 완료")
        except Exception as e:
            logger.warning(f"    dist_major_road sig_cd={sig_cd} 실패: {e}")
            conn.rollback()
    result["dist_major_road"] = grid_df["grid_id"].map(dist_map)
    valid = result["dist_major_road"].notna().sum()
    logger.info(f"  dist_major_road: {valid:,}/{len(grid_df):,} 유효 ({time.time() - t0:.1f}s)")

    # dist_powerline
    logger.info("  dist_powerline 계산...")
    result["dist_powerline"] = _knn_distance(
        conn, grid_df, "dist_powerline", "public.power_line", "geom"
    )

    # dist_substation
    logger.info("  dist_substation 계산...")
    result["dist_substation"] = _knn_distance(
        conn, grid_df, "dist_substation", "public.substation", "geom"
    )

    # dist_urban: landcover 시가화(110~130)까지 거리
    logger.info("  dist_urban 계산 (landcover 시가화)...")
    urban_codes = list(LULC_URBAN)
    dist_map = {}
    t0 = time.time()
    for sig_cd in sig_cds:
        sql = f"""
            SELECT g.grid_id,
                   (SELECT ST_Distance(g.centroid_5179, ST_Transform(lc.geom, %(srid)s))
                    FROM landcover lc
                    WHERE LEFT(lc.l2_code, 3) = ANY(%(codes)s)
                    ORDER BY g.centroid_5179 <-> ST_Transform(lc.geom, %(srid)s)
                    LIMIT 1) AS dist
            FROM {GRID_TABLE} g
            WHERE g.sig_cd = %(sig_cd)s
        """
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '300s'")
                cur.execute(sql, {"srid": SRID_CALC, "codes": urban_codes, "sig_cd": sig_cd})
                for grid_id, dist in cur.fetchall():
                    dist_map[grid_id] = dist
        except Exception as e:
            logger.warning(f"    dist_urban sig_cd={sig_cd} 실패: {e}")
            conn.rollback()
    result["dist_urban"] = grid_df["grid_id"].map(dist_map)
    valid = result["dist_urban"].notna().sum()
    logger.info(f"  dist_urban: {valid:,}/{len(grid_df):,} 유효 ({time.time() - t0:.1f}s)")

    return result


# ──────────────────────────────────────────────────────────────
# 3. 버퍼 비율
# ──────────────────────────────────────────────────────────────

def compute_buffer_ratios(conn, grid_df: pd.DataFrame) -> pd.DataFrame:
    """1km 반경 버퍼 내 도로밀도, 개발가능비율, 시가화비율."""
    logger.info("버퍼 비율 계산 시작...")
    result = pd.DataFrame({"grid_id": grid_df["grid_id"]})

    buffer_radius = 1000  # 1km
    buffer_area = np.pi * buffer_radius ** 2
    sig_cds = grid_df["sig_cd"].unique()

    # road_density_1km
    t0 = time.time()
    logger.info("  road_density_1km 계산...")
    road_map = {}
    for sig_cd in sig_cds:
        sql = f"""
            SELECT g.grid_id,
                   COALESCE(SUM(ST_Length(ST_Intersection(
                       ST_Transform(r.geom, %(srid)s),
                       ST_Buffer(g.centroid_5179, %(radius)s)
                   ))), 0) / %(area)s AS density
            FROM {GRID_TABLE} g
            LEFT JOIN public.road r
              ON ST_DWithin(g.centroid_5179, ST_Transform(r.geom, %(srid)s), %(radius)s)
            WHERE g.sig_cd = %(sig_cd)s
            GROUP BY g.grid_id
        """
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '300s'")
                cur.execute(sql, {"srid": SRID_CALC, "radius": buffer_radius,
                                  "area": buffer_area, "sig_cd": sig_cd})
                for grid_id, density in cur.fetchall():
                    road_map[grid_id] = density
        except Exception as e:
            logger.warning(f"    road_density sig_cd={sig_cd} 실패: {e}")
            conn.rollback()
    result["road_density_1km"] = grid_df["grid_id"].map(road_map)
    logger.info(f"  road_density_1km 완료 ({time.time() - t0:.1f}s)")

    # developable_ratio_1km
    t0 = time.time()
    dev_codes = list(LULC_DEVELOPABLE)
    logger.info(f"  developable_ratio_1km 계산 (코드: {dev_codes})...")
    dev_map = {}
    for sig_cd in sig_cds:
        sql = f"""
            SELECT g.grid_id,
                   COALESCE(SUM(ST_Area(ST_Intersection(
                       ST_Transform(lc.geom, %(srid)s),
                       ST_Buffer(g.centroid_5179, %(radius)s)
                   ))), 0) / %(area)s AS ratio
            FROM {GRID_TABLE} g
            LEFT JOIN landcover lc
              ON ST_DWithin(g.centroid_5179, ST_Transform(lc.geom, %(srid)s), %(radius)s)
              AND LEFT(lc.l2_code, 3) = ANY(%(codes)s)
            WHERE g.sig_cd = %(sig_cd)s
            GROUP BY g.grid_id
        """
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '600s'")
                cur.execute(sql, {"srid": SRID_CALC, "radius": buffer_radius,
                                  "area": buffer_area, "codes": dev_codes, "sig_cd": sig_cd})
                for grid_id, ratio in cur.fetchall():
                    dev_map[grid_id] = ratio
        except Exception as e:
            logger.warning(f"    developable_ratio_1km sig_cd={sig_cd} 실패: {e}")
            conn.rollback()
    result["developable_ratio_1km"] = grid_df["grid_id"].map(dev_map)
    logger.info(f"  developable_ratio_1km 완료 ({time.time() - t0:.1f}s)")

    # urban_ratio_1km
    t0 = time.time()
    urban_codes = list(LULC_URBAN)
    logger.info(f"  urban_ratio_1km 계산 (코드: {urban_codes})...")
    urban_map = {}
    for sig_cd in sig_cds:
        sql = f"""
            SELECT g.grid_id,
                   COALESCE(SUM(ST_Area(ST_Intersection(
                       ST_Transform(lc.geom, %(srid)s),
                       ST_Buffer(g.centroid_5179, %(radius)s)
                   ))), 0) / %(area)s AS ratio
            FROM {GRID_TABLE} g
            LEFT JOIN landcover lc
              ON ST_DWithin(g.centroid_5179, ST_Transform(lc.geom, %(srid)s), %(radius)s)
              AND LEFT(lc.l2_code, 3) = ANY(%(codes)s)
            WHERE g.sig_cd = %(sig_cd)s
            GROUP BY g.grid_id
        """
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '600s'")
                cur.execute(sql, {"srid": SRID_CALC, "radius": buffer_radius,
                                  "area": buffer_area, "codes": urban_codes, "sig_cd": sig_cd})
                for grid_id, ratio in cur.fetchall():
                    urban_map[grid_id] = ratio
        except Exception as e:
            logger.warning(f"    urban_ratio_1km sig_cd={sig_cd} 실패: {e}")
            conn.rollback()
    result["urban_ratio_1km"] = grid_df["grid_id"].map(urban_map)
    logger.info(f"  urban_ratio_1km 완료 ({time.time() - t0:.1f}s)")

    return result


# ──────────────────────────────────────────────────────────────
# 4. LULC 분류 + developable_ratio (격자 자체)
# ──────────────────────────────────────────────────────────────

def compute_lulc(conn, grid_df: pd.DataFrame) -> pd.DataFrame:
    """격자별 최다 LULC 클래스 + 개발가능비율."""
    logger.info("LULC 분류 계산 시작...")
    result = pd.DataFrame({"grid_id": grid_df["grid_id"]})

    sig_cds = grid_df["sig_cd"].unique()
    lulc_map = {}
    dev_ratio_map = {}
    dev_codes = set(LULC_DEVELOPABLE)

    t0 = time.time()
    for sig_cd in sig_cds:
        sql = f"""
            SELECT g.grid_id,
                   LEFT(lc.l2_code, 3) AS lulc,
                   SUM(ST_Area(ST_Intersection(
                       ST_Transform(lc.geom, %(srid)s),
                       g.geom_5179
                   ))) AS area
            FROM {GRID_TABLE} g
            JOIN landcover lc ON ST_Intersects(g.geom_4326, lc.geom)
            WHERE g.sig_cd = %(sig_cd)s
            GROUP BY g.grid_id, LEFT(lc.l2_code, 3)
        """
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '600s'")
                cur.execute(sql, {"srid": SRID_CALC, "sig_cd": sig_cd})
                rows = cur.fetchall()

            grid_lulc = defaultdict(dict)
            for grid_id, lulc, area in rows:
                grid_lulc[grid_id][lulc] = grid_lulc[grid_id].get(lulc, 0) + (area or 0)

            for grid_id, lulc_areas in grid_lulc.items():
                lulc_map[grid_id] = max(lulc_areas, key=lulc_areas.get)
                dev_area = sum(a for c, a in lulc_areas.items() if c in dev_codes)
                total_area = sum(lulc_areas.values())
                dev_ratio_map[grid_id] = dev_area / total_area if total_area > 0 else 0

        except Exception as e:
            logger.warning(f"    lulc sig_cd={sig_cd} 실패: {e}")
            conn.rollback()

    result["lulc_class"] = grid_df["grid_id"].map(lulc_map)
    result["developable_ratio"] = grid_df["grid_id"].map(dev_ratio_map)
    logger.info(f"  LULC 분류 완료 ({time.time() - t0:.1f}s)")
    return result


# ──────────────────────────────────────────────────────────────
# 5. Hard mask + 로그 변환 + 조립 + 저장
# ──────────────────────────────────────────────────────────────

def assemble_and_store(conn, grid_df: pd.DataFrame,
                       raster_df: pd.DataFrame,
                       dist_df: pd.DataFrame,
                       buffer_df: pd.DataFrame,
                       lulc_df: pd.DataFrame):
    """모든 공변량 조립 → grid_master 테이블 + parquet."""
    logger.info("공변량 조립 시작...")

    master = grid_df[["grid_id", "sig_cd", "y_g_obs"]].copy()
    master = master.merge(raster_df, on="grid_id", how="left")
    master = master.merge(dist_df,   on="grid_id", how="left")
    master = master.merge(buffer_df, on="grid_id", how="left")
    master = master.merge(lulc_df,   on="grid_id", how="left")

    # 로그 변환 (5개)
    for col in ["dist_road", "dist_major_road", "dist_powerline", "dist_substation", "dist_urban"]:
        master[f"log_{col}"] = np.log1p(master[col].fillna(0))
    logger.info("  로그 변환 완료")

    # 이진 파생 변수
    water_codes  = set(LULC_WATER)
    forest_codes = set(LULC_FOREST)

    master["mask_water"] = master["lulc_class"].apply(
        lambda x: 0 if x in water_codes else 1
    ).astype(int)

    master["mask_steep"] = master["slope"].apply(
        lambda x: 0 if pd.notna(x) and x > SLOPE_THRESHOLD else 1
    ).astype(int)

    master["mask_forest"] = master["lulc_class"].apply(
        lambda x: 0 if x in forest_codes else 1
    ).astype(int)

    # 현재 v1.1에서는 산림을 hard exclusion으로 자르지 않는다.
    # 물/해양과 과도한 경사만 보수적으로 hard mask에 반영한다.
    master["mask_hard"] = master["mask_water"] * master["mask_steep"]
    logger.info("  이진 파생 변수 계산 완료")
    logger.info(f"    mask_water=0  (수계·해양): {(master['mask_water']  == 0).sum():,}")
    logger.info(f"    mask_steep=0  (경사>30°):  {(master['mask_steep']  == 0).sum():,}")
    logger.info(f"    mask_forest=0 (산림 우세): {(master['mask_forest'] == 0).sum():,}")
    logger.info(f"    mask_hard=0   (설치불가):  {(master['mask_hard']   == 0).sum():,}")

    # DDL + INSERT
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()

    columns = [
        "grid_id", "sig_cd",
        "ghi", "ndvi", "elevation", "slope", "aspect_cos",
        "dist_road", "dist_major_road", "dist_powerline", "dist_substation", "dist_urban",
        "log_dist_road", "log_dist_major_road", "log_dist_powerline",
        "log_dist_substation", "log_dist_urban",
        "road_density_1km", "developable_ratio", "developable_ratio_1km", "urban_ratio_1km",
        "lulc_class",
        "mask_water", "mask_steep", "mask_forest", "mask_hard",
        "y_g_obs",
    ]

    logger.info("grid_master DB 적재...")
    rows = []
    for _, row in master.iterrows():
        vals = []
        for c in columns:
            v = row.get(c)
            if pd.isna(v):
                vals.append(None)
            elif isinstance(v, np.integer):
                vals.append(int(v))
            elif isinstance(v, np.floating):
                vals.append(float(v))
            else:
                vals.append(v)
        rows.append(tuple(vals))

    col_str = ", ".join(columns)
    placeholders = ", ".join(["%s"] * len(columns))
    sql = f"INSERT INTO research.grid_master ({col_str}) VALUES %s"

    BATCH = 5000
    with conn.cursor() as cur:
        for i in range(0, len(rows), BATCH):
            execute_values(cur, sql, rows[i:i + BATCH],
                           template=f"({placeholders})", page_size=BATCH)
            conn.commit()
            if (i // BATCH) % 20 == 0:
                logger.info(f"  적재: {min(i + BATCH, len(rows)):,} / {len(rows):,}")

    with conn.cursor() as cur:
        cur.execute("ANALYZE research.grid_master")
    conn.commit()

    # 검증
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*), COUNT(DISTINCT sig_cd) FROM research.grid_master")
        total, n_sig = cur.fetchone()
        cur.execute("SELECT AVG(ghi), AVG(dist_major_road), MIN(slope), MAX(slope) FROM research.grid_master")
        avg_ghi, avg_dmr, min_slope, max_slope = cur.fetchone()

    logger.info("=" * 60)
    logger.info("grid_master 적재 결과:")
    logger.info(f"  총 격자: {total:,} / 시군구: {n_sig}")
    logger.info(f"  GHI 평균: {avg_ghi:.3f} kWh/m²/day" if avg_ghi else "  GHI: NULL")
    logger.info(f"  dist_major_road 평균: {avg_dmr:.0f}m" if avg_dmr else "  dist_major_road: NULL")
    logger.info(f"  slope 범위: [{min_slope:.1f}, {max_slope:.1f}]°")
    logger.info(f"  y_g_obs 합계: {master['y_g_obs'].sum():,}")
    logger.info(f"  mask_hard=1 (설치가능): {(master['mask_hard'] == 1).sum():,}")
    logger.info(f"  mask_hard=0 (설치불가): {(master['mask_hard'] == 0).sum():,}")
    logger.info("=" * 60)

    # parquet
    export_path = OUTPUTS_DIR / "grid_master.parquet"
    master.to_parquet(str(export_path), index=False)
    logger.info(f"parquet 저장: {export_path}")

    # NULL 비율 요약
    logger.info("NULL 비율 (>0%만 표시):")
    for c in master.columns:
        null_pct = master[c].isna().mean() * 100
        if null_pct > 0:
            logger.info(f"  {c}: {null_pct:.1f}%")


def main():
    t_total = time.time()
    conn = get_connection()
    try:
        grid_df   = load_grid(conn)
        raster_df = compute_raster_stats(grid_df)
        dist_df   = compute_distances(conn, grid_df)
        buffer_df = compute_buffer_ratios(conn, grid_df)
        lulc_df   = compute_lulc(conn, grid_df)
        assemble_and_store(conn, grid_df, raster_df, dist_df, buffer_df, lulc_df)
        logger.info(f"총 소요시간: {(time.time() - t_total) / 60:.1f}분")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
