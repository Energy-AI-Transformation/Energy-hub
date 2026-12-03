"""서울 KEPCO-OSM 매칭 변전소 일괄 테스트."""

import os
import asyncio
import json
import math
import time
import logging

import aiohttp
import psycopg2
import psycopg2.extras
import numpy as np
import pyproj

from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("batch")

KAKAO_API_URL = "https://dapi.kakao.com/v2/local/search/address.json"
KAKAO_API_KEY = os.getenv("KAKAO_API_KEY", "")

WGS84 = pyproj.CRS("EPSG:4326")
KOREA_TM = pyproj.CRS("EPSG:5179")
to_meter = pyproj.Transformer.from_crs(WGS84, KOREA_TM, always_xy=True)
to_wgs84 = pyproj.Transformer.from_crs(KOREA_TM, WGS84, always_xy=True)


def get_conn():
    return psycopg2.connect(host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD)


def haversine(lat1, lon1, lat2, lon2):
    R = 6371000
    dlat, dlon = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    return R * 2 * math.asin(math.sqrt(a))


def get_test_targets():
    """서울 KEPCO-OSM 매칭 변전소 목록."""
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            cur.execute("""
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
                WHERE k.cnt BETWEEN 50 AND 1500
                ORDER BY k.cnt
            """)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_addresses(subst_cd):
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            cur.execute("""
                SELECT DISTINCT addr_do, addr_si, addr_gu, addr_lidong, addr_li, addr_jibun
                FROM research.kepco_grid
                WHERE subst_cd = %s AND addr_jibun IS NOT NULL AND addr_jibun != ''
            """, (subst_cd,))
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def build_query(row):
    parts = []
    for key in ("addr_do", "addr_si", "addr_gu", "addr_lidong", "addr_li", "addr_jibun"):
        val = row.get(key, "")
        if val and val != "-기타지역":
            parts.append(val)
    return " ".join(parts)


async def geocode_batch(addresses, sem, session):
    results = []
    for row in addresses:
        query = build_query(row)
        async with sem:
            headers = {"Authorization": f"KakaoAK {KAKAO_API_KEY}"}
            try:
                async with session.get(KAKAO_API_URL, headers=headers, params={"query": query},
                                       timeout=aiohttp.ClientTimeout(total=10)) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        docs = data.get("documents", [])
                        if docs:
                            results.append((float(docs[0]["x"]), float(docs[0]["y"])))
            except Exception:
                pass
            finally:
                await asyncio.sleep(0.05)
    return results


def find_density_peak(points_m, radius):
    """밀도 최대점 찾기."""
    min_x = min(x for x, y in points_m) - radius
    max_x = max(x for x, y in points_m) + radius
    min_y = min(y for x, y in points_m) - radius
    max_y = max(y for x, y in points_m) + radius

    best_count, best_x, best_y = 0, 0, 0
    for gx in np.arange(min_x, max_x, 100):
        for gy in np.arange(min_y, max_y, 100):
            count = sum(1 for x, y in points_m if (x-gx)**2 + (y-gy)**2 <= radius**2)
            if count > best_count:
                best_count = count
                best_x, best_y = gx, gy

    for gx in np.arange(best_x - 100, best_x + 100, 10):
        for gy in np.arange(best_y - 100, best_y + 100, 10):
            count = sum(1 for x, y in points_m if (x-gx)**2 + (y-gy)**2 <= radius**2)
            if count > best_count:
                best_count = count
                best_x, best_y = gx, gy

    return best_x, best_y, best_count


async def main():
    targets = get_test_targets()
    log.info(f"테스트 대상: {len(targets)}개 변전소")

    sem = asyncio.Semaphore(10)
    results = []

    async with aiohttp.ClientSession() as session:
        for t in targets:
            subst_cd = t["subst_cd"]
            subst_nm = t["subst_nm"]
            osm_lat, osm_lon = t["osm_lat"], t["osm_lon"]
            cnt = t["cnt"]

            addresses = get_addresses(subst_cd)
            if not addresses:
                continue

            coords = await geocode_batch(addresses, sem, session)
            if len(coords) < 3:
                continue

            points_m = [to_meter.transform(lon, lat) for lon, lat in coords]

            # centroid
            cx = np.mean([x for x, y in points_m])
            cy = np.mean([y for x, y in points_m])
            c_lon, c_lat = to_wgs84.transform(cx, cy)

            # 거리 분포
            dists = [np.sqrt((x-cx)**2 + (y-cy)**2) for x, y in points_m]
            med_dist = np.median(dists)

            # 여러 반경 테스트
            row = {
                "subst_cd": subst_cd, "subst_nm": subst_nm,
                "addr_cnt": cnt, "geocoded": len(coords),
                "dist_median_m": round(med_dist),
                "osm_lat": osm_lat, "osm_lon": osm_lon,
                "centroid_lat": round(c_lat, 6), "centroid_lon": round(c_lon, 6),
                "centroid_err_m": round(haversine(c_lat, c_lon, osm_lat, osm_lon)),
            }

            for radius in [500, 750, 1000, 1500, 2000]:
                bx, by, bc = find_density_peak(points_m, radius)
                d_lon, d_lat = to_wgs84.transform(bx, by)
                err = round(haversine(d_lat, d_lon, osm_lat, osm_lon))
                pct = round(bc / len(points_m) * 100, 1)
                row[f"r{radius}_err_m"] = err
                row[f"r{radius}_cov"] = pct

            results.append(row)
            log.info(f"  {subst_nm}({cnt}건) — centroid오차: {row['centroid_err_m']}m | "
                     f"r500: {row['r500_err_m']}m | r1000: {row['r1000_err_m']}m | r2000: {row['r2000_err_m']}m")

    # 결과 출력
    print("\n" + "=" * 120)
    print(f"{'변전소':<6} {'주소':>4} {'거리중앙':>6} {'centroid':>8} {'r500m':>7} {'r750m':>7} {'r1000m':>7} {'r1500m':>7} {'r2000m':>7}")
    print("-" * 120)
    for r in results:
        print(f"{r['subst_nm']:<6} {r['addr_cnt']:>4} {r['dist_median_m']:>5}m "
              f"{r['centroid_err_m']:>7}m {r['r500_err_m']:>6}m {r['r750_err_m']:>6}m "
              f"{r['r1000_err_m']:>6}m {r['r1500_err_m']:>6}m {r['r2000_err_m']:>6}m")

    # 통계
    print("-" * 120)
    for method in ["centroid_err_m", "r500_err_m", "r750_err_m", "r1000_err_m", "r1500_err_m", "r2000_err_m"]:
        vals = [r[method] for r in results]
        print(f"{method:<16} 평균: {np.mean(vals):>7.0f}m  중앙값: {np.median(vals):>7.0f}m  "
              f"p25: {np.percentile(vals,25):>6.0f}m  p75: {np.percentile(vals,75):>6.0f}m")

    # JSON 저장
    with open("research/outputs/seoul_substation_accuracy.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    log.info(f"\n결과 저장: research/outputs/seoul_substation_accuracy.json")


if __name__ == "__main__":
    asyncio.run(main())
