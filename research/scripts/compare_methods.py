"""
배전변전소 위치 추정 — 다중 알고리즘 비교.

캐시된 지오코딩 좌표를 사용하여 8개 방법을 서울 68개 변전소에 적용,
OSM ground truth와 비교.

사용법:
    uv run python research/scripts/compare_methods.py
    uv run python research/scripts/compare_methods.py --subst-cd 2654
"""

import argparse
import csv
import json
import logging
import math
import time

import numpy as np
import psycopg2
import psycopg2.extras
import pyproj

from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD
from localization_methods import ALL_METHODS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("compare")

KOREA_TM = pyproj.CRS("EPSG:5179")
WGS84 = pyproj.CRS("EPSG:4326")
to_wgs84 = pyproj.Transformer.from_crs(KOREA_TM, WGS84, always_xy=True)


def get_conn():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT,
        dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD,
    )


def haversine(lat1, lon1, lat2, lon2):
    R = 6371000
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    return R * 2 * math.asin(math.sqrt(a))


def get_seoul_targets(subst_cd: str | None = None) -> list[dict]:
    """서울 KEPCO-OSM 매칭 변전소 목록."""
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            extra = ""
            params = []
            if subst_cd:
                extra = "AND k.subst_cd = %s"
                params.append(subst_cd)

            cur.execute(f"""
                SELECT k.subst_cd, k.subst_nm, k.cnt,
                       ST_Y(s.geom) AS osm_lat, ST_X(s.geom) AS osm_lon
                FROM (
                    SELECT subst_cd, subst_nm, COUNT(*) AS cnt
                    FROM research.kepco_grid
                    WHERE subst_cd IS NOT NULL AND subst_cd != ''
                      AND addr_do = '서울특별시'
                    GROUP BY subst_cd, subst_nm
                ) k
                JOIN substation s ON s.name = k.subst_nm || '변전소' AND s.voltage = '154000'
                WHERE k.cnt >= 10 {extra}
                ORDER BY k.cnt
            """, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_cached_points(subst_cd: str) -> np.ndarray | None:
    """캐시된 지오코딩 좌표를 EPSG:5179 numpy 배열로 반환."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT mx, my FROM research.kepco_geocoded
                WHERE subst_cd = %s AND geocode_ok = TRUE
            """, (subst_cd,))
            rows = cur.fetchall()
        if len(rows) < 3:
            return None
        return np.array(rows, dtype=np.float64)
    finally:
        conn.close()


def run_comparison(targets: list[dict]) -> list[dict]:
    """모든 대상에 8개 방법 적용."""
    method_names = list(ALL_METHODS.keys())
    results = []

    for t in targets:
        subst_cd = t["subst_cd"]
        subst_nm = t["subst_nm"]
        osm_lat, osm_lon = t["osm_lat"], t["osm_lon"]

        points_m = get_cached_points(subst_cd)
        if points_m is None:
            log.warning(f"  {subst_nm}({subst_cd}): 캐시 부족, 스킵")
            continue

        # 거리 통계
        c = points_m.mean(axis=0)
        dists = np.linalg.norm(points_m - c, axis=1)
        dist_median = float(np.median(dists))

        row = {
            "subst_cd": subst_cd,
            "subst_nm": subst_nm,
            "n_points": len(points_m),
            "addr_cnt": t["cnt"],
            "dist_median_m": round(dist_median),
            "osm_lat": osm_lat,
            "osm_lon": osm_lon,
            "methods": {},
        }

        best_err = float("inf")
        best_method = ""

        for name in method_names:
            method_fn = ALL_METHODS[name]
            t0 = time.time()
            try:
                ex, ey = method_fn(points_m)
                elapsed_ms = (time.time() - t0) * 1000
                elon, elat = to_wgs84.transform(ex, ey)
                err_m = round(haversine(elat, elon, osm_lat, osm_lon))
            except Exception as e:
                log.warning(f"  {subst_nm} {name} 실패: {e}")
                err_m = 99999
                elat, elon = 0, 0
                elapsed_ms = 0

            row["methods"][name] = {
                "lat": round(elat, 6),
                "lon": round(elon, 6),
                "error_m": err_m,
                "time_ms": round(elapsed_ms, 1),
            }

            if err_m < best_err:
                best_err = err_m
                best_method = name

        row["best_method"] = best_method
        row["best_error_m"] = best_err

        results.append(row)
        errors_str = " | ".join(f"{n}:{row['methods'][n]['error_m']}m" for n in method_names)
        log.info(f"  {subst_nm}({len(points_m)}pts) best={best_method}({best_err}m) | {errors_str}")

    return results


def print_summary(results: list[dict]):
    """터미널 비교표 출력."""
    method_names = list(ALL_METHODS.keys())

    print()
    print("=" * 140)
    header = f"{'Method':<20} {'Mean':>7} {'Median':>7} {'P25':>6} {'P75':>6} {'≤500m':>7} {'≤1km':>7} {'≤2km':>7} {'Wins':>6}"
    print(header)
    print("-" * 140)

    for name in method_names:
        errs = [r["methods"][name]["error_m"] for r in results if r["methods"][name]["error_m"] < 99999]
        if not errs:
            continue
        errs = np.array(errs)
        wins = sum(1 for r in results if r["best_method"] == name)
        n = len(results)
        print(f"{name:<20} {np.mean(errs):>6.0f}m {np.median(errs):>6.0f}m "
              f"{np.percentile(errs, 25):>5.0f}m {np.percentile(errs, 75):>5.0f}m "
              f"{sum(errs <= 500):>3}/{n} {sum(errs <= 1000):>3}/{n} {sum(errs <= 2000):>3}/{n} "
              f"{wins:>3}/{n}")

    # Best-of-All
    best_errs = np.array([r["best_error_m"] for r in results])
    n = len(results)
    print("-" * 140)
    print(f"{'Best-of-All':<20} {np.mean(best_errs):>6.0f}m {np.median(best_errs):>6.0f}m "
          f"{np.percentile(best_errs, 25):>5.0f}m {np.percentile(best_errs, 75):>5.0f}m "
          f"{sum(best_errs <= 500):>3}/{n} {sum(best_errs <= 1000):>3}/{n} {sum(best_errs <= 2000):>3}/{n} "
          f"{'—':>4}")
    print("=" * 140)

    # 최적 방법 분포
    from collections import Counter
    mc = Counter(r["best_method"] for r in results)
    print(f"\n최적 방법 분포: {dict(mc)}")


def save_outputs(results: list[dict]):
    """JSON + CSV 저장."""
    from pathlib import Path
    out_dir = Path(__file__).parent.parent / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    # JSON
    json_path = out_dir / "method_comparison_seoul.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    log.info(f"JSON 저장: {json_path}")

    # CSV (논문 표용)
    csv_path = out_dir / "method_comparison_seoul.csv"
    method_names = list(ALL_METHODS.keys())
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["subst_cd", "subst_nm", "n_points", "dist_median_m"]
                   + [f"{m}_err_m" for m in method_names]
                   + ["best_method", "best_error_m"])
        for r in results:
            w.writerow([r["subst_cd"], r["subst_nm"], r["n_points"], r["dist_median_m"]]
                       + [r["methods"][m]["error_m"] for m in method_names]
                       + [r["best_method"], r["best_error_m"]])
    log.info(f"CSV 저장: {csv_path}")


def main(subst_cd: str | None):
    targets = get_seoul_targets(subst_cd)
    if not targets:
        log.error("대상 없음!")
        return

    log.info(f"대상: {len(targets)}개 변전소")
    results = run_comparison(targets)

    if not results:
        log.error("결과 없음!")
        return

    print_summary(results)
    save_outputs(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="배전변전소 위치 추정 방법 비교")
    parser.add_argument("--subst-cd", default=None, help="특정 변전소만")
    args = parser.parse_args()
    main(args.subst_cd)
