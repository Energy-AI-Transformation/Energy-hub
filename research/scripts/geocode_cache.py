"""
KEPCO 주소 지오코딩 캐시.

kepco_grid 주소를 Kakao API로 지오코딩하여 research.kepco_geocoded 테이블에 저장.
한 번 캐싱하면 이후 알고리즘 비교 시 재사용.

사용법:
    # 서울만 (~15분)
    uv run python research/scripts/geocode_cache.py --addr-do 서울특별시

    # 특정 변전소
    uv run python research/scripts/geocode_cache.py --subst-cd 2654

    # 전국 (~3시간)
    uv run python research/scripts/geocode_cache.py

    # OSM 미매칭 변전소만 (~20만건, 2일)
    uv run python research/scripts/geocode_cache.py --unmatched-only
"""

import os
import argparse
import asyncio
import logging
import time

import aiohttp
import psycopg2
import psycopg2.extras
import pyproj

from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("geocache")

KAKAO_API_URL = "https://dapi.kakao.com/v2/local/search/address.json"
KAKAO_API_KEY = os.getenv("KAKAO_API_KEY", "")

WGS84 = pyproj.CRS("EPSG:4326")
KOREA_TM = pyproj.CRS("EPSG:5179")
to_meter = pyproj.Transformer.from_crs(WGS84, KOREA_TM, always_xy=True)

DDL = """
CREATE TABLE IF NOT EXISTS research.kepco_geocoded (
    id          SERIAL PRIMARY KEY,
    subst_cd    TEXT NOT NULL,
    subst_nm    TEXT,
    addr_query  TEXT NOT NULL,
    lon         DOUBLE PRECISION,
    lat         DOUBLE PRECISION,
    mx          DOUBLE PRECISION,
    my          DOUBLE PRECISION,
    geocode_ok  BOOLEAN DEFAULT FALSE,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (subst_cd, addr_query)
);
CREATE INDEX IF NOT EXISTS idx_geocoded_subst ON research.kepco_geocoded (subst_cd);
"""


def get_conn():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT,
        dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD,
    )


def init_db():
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(DDL)
        conn.commit()
        log.info("테이블 준비 완료: research.kepco_geocoded")
    finally:
        conn.close()


def build_query(row: dict) -> str:
    parts = []
    for key in ("addr_do", "addr_si", "addr_gu", "addr_lidong", "addr_li", "addr_jibun"):
        val = row.get(key, "")
        if val and val != "-기타지역":
            parts.append(val)
    return " ".join(parts)


def build_query_fallback(row: dict) -> str:
    """번지를 제외한 동/리 단위 주소 (fallback용)."""
    parts = []
    for key in ("addr_do", "addr_si", "addr_gu", "addr_lidong", "addr_li"):
        val = row.get(key, "")
        if val and val != "-기타지역":
            parts.append(val)
    return " ".join(parts)


def get_uncached_addresses(addr_do: str | None, subst_cd: str | None) -> list[dict]:
    """캐시되지 않은 주소 목록 조회."""
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            where = ["k.subst_cd IS NOT NULL", "k.subst_cd != ''",
                     "k.addr_jibun IS NOT NULL", "k.addr_jibun != ''"]
            params = []

            if addr_do:
                where.append("k.addr_do = %s")
                params.append(addr_do)
            if subst_cd:
                where.append("k.subst_cd = %s")
                params.append(subst_cd)

            sql = f"""
                SELECT DISTINCT k.subst_cd, k.subst_nm,
                       k.addr_do, k.addr_si, k.addr_gu,
                       k.addr_lidong, k.addr_li, k.addr_jibun
                FROM research.kepco_grid k
                WHERE {' AND '.join(where)}
                  AND NOT EXISTS (
                      SELECT 1 FROM research.kepco_geocoded g
                      WHERE g.subst_cd = k.subst_cd
                        AND g.addr_query = CONCAT_WS(' ',
                            NULLIF(CASE WHEN k.addr_do = '-기타지역' THEN NULL ELSE k.addr_do END, ''),
                            NULLIF(CASE WHEN k.addr_si = '-기타지역' THEN NULL ELSE k.addr_si END, ''),
                            NULLIF(CASE WHEN k.addr_gu = '-기타지역' THEN NULL ELSE k.addr_gu END, ''),
                            NULLIF(CASE WHEN k.addr_lidong = '-기타지역' THEN NULL ELSE k.addr_lidong END, ''),
                            NULLIF(k.addr_li, ''),
                            NULLIF(k.addr_jibun, ''))
                  )
                ORDER BY k.subst_cd
            """
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def bulk_insert(rows: list[dict]):
    if not rows:
        return
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            sql = """
                INSERT INTO research.kepco_geocoded
                    (subst_cd, subst_nm, addr_query, lon, lat, mx, my, geocode_ok)
                VALUES (%(subst_cd)s, %(subst_nm)s, %(addr_query)s,
                        %(lon)s, %(lat)s, %(mx)s, %(my)s, %(geocode_ok)s)
                ON CONFLICT (subst_cd, addr_query) DO NOTHING
            """
            psycopg2.extras.execute_batch(cur, sql, rows, page_size=100)
        conn.commit()
    finally:
        conn.close()


async def geocode_one(session: aiohttp.ClientSession, sem: asyncio.Semaphore, query: str):
    async with sem:
        headers = {"Authorization": f"KakaoAK {KAKAO_API_KEY}"}
        try:
            async with session.get(
                KAKAO_API_URL, headers=headers, params={"query": query},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
                docs = data.get("documents", [])
                if not docs:
                    return None
                return (float(docs[0]["x"]), float(docs[0]["y"]))
        except Exception:
            return None
        finally:
            await asyncio.sleep(0.05)


def get_unmatched_subst_codes() -> list[str]:
    """OSM substation과 이름 매칭되지 않는 KEPCO 변전소 코드 조회."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                WITH osm_names AS (
                    SELECT replace(replace(name, '변전소', ''), ' ', '') AS short_name
                    FROM substation WHERE name IS NOT NULL AND name != ''
                )
                SELECT DISTINCT k.subst_cd
                FROM research.kepco_grid k
                WHERE NOT EXISTS (
                    SELECT 1 FROM osm_names o WHERE o.short_name = k.subst_nm
                )
                AND k.subst_nm NOT LIKE '%%SA%%'
                AND k.subst_nm NOT LIKE '%%S/S%%'
                AND k.subst_nm NOT LIKE '%%(SA)%%'
                AND k.subst_nm NOT LIKE '%%발전%%'
                AND k.subst_nm NOT LIKE '%%화력%%'
                AND k.subst_nm NOT LIKE '%%복합%%'
            """)
            return [r[0] for r in cur.fetchall()]
    finally:
        conn.close()


async def main(addr_do: str | None, subst_cd: str | None, concurrency: int,
               unmatched_only: bool = False):
    init_db()

    # 캐시 현황
    conn = get_conn()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM research.kepco_geocoded WHERE geocode_ok")
        cached = cur.fetchone()[0]
    conn.close()
    log.info(f"기존 캐시: {cached:,}건")

    # 미매칭 변전소 코드 조회
    unmatched_codes = None
    if unmatched_only:
        unmatched_codes = get_unmatched_subst_codes()
        log.info(f"OSM 미매칭 변전소: {len(unmatched_codes)}개")

    # 미캐시 주소 조회 (NOT EXISTS로 이미 있는 건 제외)
    # 간단하게: 전체 주소를 가져오되 Python에서 필터
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            where = ["subst_cd IS NOT NULL", "subst_cd != ''",
                     "addr_jibun IS NOT NULL", "addr_jibun != ''"]
            params = []
            if addr_do:
                where.append("addr_do = %s")
                params.append(addr_do)
            if subst_cd:
                where.append("subst_cd = %s")
                params.append(subst_cd)
            if unmatched_codes:
                where.append("subst_cd = ANY(%s)")
                params.append(unmatched_codes)

            cur.execute(f"""
                SELECT DISTINCT subst_cd, subst_nm,
                       addr_do, addr_si, addr_gu, addr_lidong, addr_li, addr_jibun
                FROM research.kepco_grid
                WHERE {' AND '.join(where)}
                ORDER BY subst_cd
            """, params)
            all_addrs = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    # 쿼리 문자열 생성 + 기존 캐시 확인
    to_geocode = []
    for row in all_addrs:
        row["addr_query"] = build_query(row)
        to_geocode.append(row)

    # 이미 캐시된 (subst_cd, addr_query) 쌍 로드
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            if subst_cd:
                cur.execute("SELECT subst_cd, addr_query FROM research.kepco_geocoded WHERE subst_cd = %s", (subst_cd,))
            elif addr_do:
                cur.execute("""
                    SELECT g.subst_cd, g.addr_query FROM research.kepco_geocoded g
                    JOIN (SELECT DISTINCT subst_cd FROM research.kepco_grid WHERE addr_do = %s) k
                    ON g.subst_cd = k.subst_cd
                """, (addr_do,))
            else:
                cur.execute("SELECT subst_cd, addr_query FROM research.kepco_geocoded")
            existing = {(r[0], r[1]) for r in cur.fetchall()}
    finally:
        conn.close()

    uncached = [r for r in to_geocode if (r["subst_cd"], r["addr_query"]) not in existing]
    log.info(f"전체 주소: {len(to_geocode):,}건, 미캐시: {len(uncached):,}건")

    if not uncached:
        log.info("모두 캐시됨. 완료.")
        return

    sem = asyncio.Semaphore(concurrency)
    buffer = []
    ok_count = 0
    fail_count = 0
    t0 = time.time()

    async with aiohttp.ClientSession() as session:
        for i, row in enumerate(uncached):
            coord = await geocode_one(session, sem, row["addr_query"])

            # 번지 단위 실패 시 동/리 단위로 fallback
            if not coord:
                fallback_q = build_query_fallback(row)
                if fallback_q and fallback_q != row["addr_query"]:
                    coord = await geocode_one(session, sem, fallback_q)

            rec = {
                "subst_cd": row["subst_cd"],
                "subst_nm": row["subst_nm"],
                "addr_query": row["addr_query"],
                "lon": None, "lat": None, "mx": None, "my": None,
                "geocode_ok": False,
            }

            if coord:
                lon, lat = coord
                mx, my = to_meter.transform(lon, lat)
                rec.update(lon=lon, lat=lat, mx=mx, my=my, geocode_ok=True)
                ok_count += 1
            else:
                fail_count += 1

            buffer.append(rec)

            if len(buffer) >= 50:
                bulk_insert(buffer)
                buffer.clear()

            if (i + 1) % 200 == 0:
                elapsed = time.time() - t0
                rate = (i + 1) / elapsed
                log.info(f"  진행: {i+1:,}/{len(uncached):,} "
                         f"(성공: {ok_count:,}, 실패: {fail_count:,}, "
                         f"{rate:.1f}건/초)")

    if buffer:
        bulk_insert(buffer)

    elapsed = time.time() - t0
    log.info(f"완료: 성공 {ok_count:,} / 실패 {fail_count:,} / "
             f"총 {len(uncached):,}건 ({elapsed:.1f}초)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="KEPCO 주소 지오코딩 캐시")
    parser.add_argument("--addr-do", default=None, help="시도 필터 (예: 서울특별시)")
    parser.add_argument("--subst-cd", default=None, help="변전소 코드 필터")
    parser.add_argument("--concurrency", type=int, default=10, help="동시 요청 수")
    parser.add_argument("--unmatched-only", action="store_true",
                        help="OSM과 매칭 안 되는 변전소만 지오코딩")
    args = parser.parse_args()
    asyncio.run(main(args.addr_do, args.subst_cd, args.concurrency,
                     args.unmatched_only))
