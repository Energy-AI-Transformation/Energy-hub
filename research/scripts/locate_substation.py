"""
KEPCO 배전 변전소 위치 추정 스크립트.

수집된 주소 데이터를 Kakao 지오코딩하여 변전소별 교집합 영역으로 위치를 역추정한다.

사용법:
    # 변전소 하나 테스트
    uv run python research/scripts/locate_substation.py --subst-cd 2654

    # 반경 조정 (기본 1000m)
    uv run python research/scripts/locate_substation.py --subst-cd 2654 --radius 500
"""

import os
import argparse
import asyncio
import json
import logging
import time
from pathlib import Path

import aiohttp
import psycopg2
import psycopg2.extras
import numpy as np
from shapely.geometry import Point, MultiPoint
from shapely.ops import unary_union
import pyproj

from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("locate")

KAKAO_API_URL = "https://dapi.kakao.com/v2/local/search/address.json"
KAKAO_API_KEY = os.getenv("KAKAO_API_KEY", "")

# 좌표계 변환: WGS84 ↔ Korea 2000 (미터 단위)
WGS84 = pyproj.CRS("EPSG:4326")
KOREA_TM = pyproj.CRS("EPSG:5179")
to_meter = pyproj.Transformer.from_crs(WGS84, KOREA_TM, always_xy=True)
to_wgs84 = pyproj.Transformer.from_crs(KOREA_TM, WGS84, always_xy=True)


def get_conn():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT,
        dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD,
    )


def get_addresses(subst_cd: str) -> list[dict]:
    """변전소 코드로 고유 주소 목록 조회."""
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            cur.execute("""
                SELECT DISTINCT addr_do, addr_si, addr_gu, addr_lidong,
                       addr_li, addr_jibun, subst_nm
                FROM research.kepco_grid
                WHERE subst_cd = %s
                  AND addr_jibun IS NOT NULL AND addr_jibun != ''
            """, (subst_cd,))
            rows = [dict(r) for r in cur.fetchall()]
        return rows
    finally:
        conn.close()


def build_query(row: dict) -> str:
    """주소 dict → Kakao 검색 쿼리 문자열."""
    parts = []
    for key in ("addr_do", "addr_si", "addr_gu", "addr_lidong", "addr_li", "addr_jibun"):
        val = row.get(key, "")
        if val and val != "-기타지역":
            parts.append(val)
    return " ".join(parts)


async def geocode_one(
    session: aiohttp.ClientSession,
    sem: asyncio.Semaphore,
    query: str,
) -> tuple[float, float] | None:
    """Kakao 지오코딩 1건."""
    async with sem:
        headers = {"Authorization": f"KakaoAK {KAKAO_API_KEY}"}
        params = {"query": query}
        try:
            async with session.get(
                KAKAO_API_URL, headers=headers, params=params,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
                docs = data.get("documents", [])
                if not docs:
                    return None
                x = float(docs[0]["x"])
                y = float(docs[0]["y"])
                return (x, y)  # (lon, lat)
        except Exception as e:
            log.warning(f"지오코딩 실패: {query} → {e}")
            return None
        finally:
            await asyncio.sleep(0.05)  # rate limit


async def geocode_all(addresses: list[dict], concurrency: int = 10) -> list[dict]:
    """전체 주소 지오코딩."""
    sem = asyncio.Semaphore(concurrency)
    results = []

    async with aiohttp.ClientSession() as session:
        tasks = []
        for row in addresses:
            query = build_query(row)
            tasks.append((row, query, geocode_one(session, sem, query)))

        for i, (row, query, coro) in enumerate(tasks):
            coord = await coro
            if coord:
                results.append({
                    "query": query,
                    "lon": coord[0],
                    "lat": coord[1],
                })
            if (i + 1) % 50 == 0:
                log.info(f"  지오코딩 진행: {i+1}/{len(tasks)} (성공: {len(results)})")

    return results


def estimate_location(geocoded: list[dict], radius_m: float) -> dict:
    """
    지오코딩된 좌표들의 교집합 영역으로 변전소 위치 추정.

    1. 모든 좌표를 미터 좌표계로 변환
    2. 각 좌표에 반경 radius_m 원 생성
    3. 모든 원의 교집합 계산
    4. 교집합이 없으면 반경을 점진적으로 늘려 재시도
    5. 교집합의 centroid = 추정 위치
    """
    if not geocoded:
        return {}

    # WGS84 → 미터 좌표 변환
    points_m = []
    for g in geocoded:
        mx, my = to_meter.transform(g["lon"], g["lat"])
        points_m.append((mx, my))

    # 방법 1: 전체 교집합 (엄격)
    log.info(f"반경 {radius_m}m 원으로 교집합 계산 중...")
    circles = [Point(x, y).buffer(radius_m) for x, y in points_m]

    # 전체 교집합은 너무 엄격할 수 있으므로, 점진적으로 시도
    # 먼저 전체 포인트의 centroid를 기준점으로
    mp = MultiPoint([(x, y) for x, y in points_m])
    centroid_m = mp.centroid

    # 방법 2: 각 포인트에서 centroid까지의 거리 분포
    distances = [np.sqrt((x - centroid_m.x)**2 + (y - centroid_m.y)**2)
                 for x, y in points_m]
    distances = np.array(distances)

    log.info(f"포인트 중심까지 거리 — 중앙값: {np.median(distances):.0f}m, "
             f"평균: {np.mean(distances):.0f}m, 최소: {np.min(distances):.0f}m, "
             f"최대: {np.max(distances):.0f}m")

    # 방법 3: 밀도 기반 — 가장 많은 원이 겹치는 지점 찾기
    # 격자 탐색으로 교집합 밀도가 최대인 지점
    log.info("밀도 기반 최적 위치 탐색 중...")
    min_x = min(x for x, y in points_m) - radius_m
    max_x = max(x for x, y in points_m) + radius_m
    min_y = min(y for y, y2 in points_m) - radius_m
    max_y = max(y for y, y2 in points_m) + radius_m

    # 100m 격자로 탐색
    grid_step = 100
    best_count = 0
    best_x, best_y = centroid_m.x, centroid_m.y

    for gx in np.arange(min_x, max_x, grid_step):
        for gy in np.arange(min_y, max_y, grid_step):
            count = sum(1 for x, y in points_m
                       if (x - gx)**2 + (y - gy)**2 <= radius_m**2)
            if count > best_count:
                best_count = count
                best_x, best_y = gx, gy

    # 10m 격자로 정밀 탐색
    for gx in np.arange(best_x - grid_step, best_x + grid_step, 10):
        for gy in np.arange(best_y - grid_step, best_y + grid_step, 10):
            count = sum(1 for x, y in points_m
                       if (x - gx)**2 + (y - gy)**2 <= radius_m**2)
            if count > best_count:
                best_count = count
                best_x, best_y = gx, gy

    # 미터 → WGS84 역변환
    centroid_lon, centroid_lat = to_wgs84.transform(centroid_m.x, centroid_m.y)
    best_lon, best_lat = to_wgs84.transform(best_x, best_y)

    return {
        "method_centroid": {"lon": centroid_lon, "lat": centroid_lat},
        "method_density": {
            "lon": best_lon,
            "lat": best_lat,
            "covered_points": best_count,
            "coverage_pct": round(best_count / len(points_m) * 100, 1),
        },
        "stats": {
            "total_points": len(points_m),
            "distance_median_m": round(float(np.median(distances))),
            "distance_mean_m": round(float(np.mean(distances))),
            "distance_p25_m": round(float(np.percentile(distances, 25))),
            "distance_p75_m": round(float(np.percentile(distances, 75))),
        },
    }


async def main(subst_cd: str, radius: float):
    """메인."""
    log.info(f"=== 변전소 {subst_cd} 위치 추정 시작 ===")

    # 1. 주소 조회
    addresses = get_addresses(subst_cd)
    if not addresses:
        log.error("주소 없음!")
        return

    subst_nm = addresses[0]["subst_nm"]
    log.info(f"변전소: {subst_nm} ({subst_cd}) — 고유 주소 {len(addresses)}건")

    # 2. 지오코딩
    t0 = time.time()
    geocoded = await geocode_all(addresses)
    elapsed = time.time() - t0
    log.info(f"지오코딩 완료: {len(geocoded)}/{len(addresses)}건 성공 ({elapsed:.1f}초)")

    if len(geocoded) < 3:
        log.error("지오코딩 결과 부족!")
        return

    # 3. 위치 추정
    result = estimate_location(geocoded, radius)

    # 4. 결과 출력
    log.info("=" * 60)
    log.info(f"변전소: {subst_nm} ({subst_cd})")
    log.info(f"지오코딩: {len(geocoded)}건 / 반경: {radius}m")
    log.info(f"거리 통계: 중앙값 {result['stats']['distance_median_m']}m, "
             f"평균 {result['stats']['distance_mean_m']}m")
    log.info(f"[방법1] 단순 Centroid: "
             f"({result['method_centroid']['lat']:.6f}, {result['method_centroid']['lon']:.6f})")
    d = result["method_density"]
    log.info(f"[방법2] 밀도 최대점: "
             f"({d['lat']:.6f}, {d['lon']:.6f}) — "
             f"{d['covered_points']}/{result['stats']['total_points']}건 커버 "
             f"({d['coverage_pct']}%)")
    log.info(f"Google Maps: https://maps.google.com/maps?q={d['lat']},{d['lon']}")
    log.info("=" * 60)

    # 5. 결과 저장
    output = {
        "subst_cd": subst_cd,
        "subst_nm": subst_nm,
        "radius_m": radius,
        "geocoded_count": len(geocoded),
        "total_addresses": len(addresses),
        **result,
        "geocoded_points": geocoded,
    }
    out_dir = Path(__file__).parent.parent / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"substation_{subst_cd}_{subst_nm}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    log.info(f"결과 저장: {out_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="KEPCO 변전소 위치 추정")
    parser.add_argument("--subst-cd", required=True, help="변전소 코드")
    parser.add_argument("--radius", type=float, default=1000, help="탐색 반경 (m, 기본 1000)")
    args = parser.parse_args()

    asyncio.run(main(args.subst_cd, args.radius))
