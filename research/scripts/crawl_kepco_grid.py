"""
KEPCO 계통접속 용량 정보 크롤러.

한전ON(online.kepco.co.kr) EWM092D00 페이지의 주소 계단식 조회 API를 이용하여
전국 모든 주소의 변전소·주변압기·배전선로 접속용량 정보를 수집한다.

사용법:
    # 전국 크롤링
    uv run python research/scripts/crawl_kepco_grid.py

    # 특정 시도만 (테스트)
    uv run python research/scripts/crawl_kepco_grid.py --sido 충청북도

    # 동시 요청수·딜레이 조정
    uv run python research/scripts/crawl_kepco_grid.py --concurrency 5 --delay 5

저장: energy_hub DB → kepco_grid 테이블 (NAS /mnt/iscsi-renewable)
"""

import argparse
import asyncio
import json
import logging
import random
import time
from datetime import datetime

import aiohttp
import psycopg2
import psycopg2.extras

from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

# ── 설정 ────────────────────────────────────────────────
KEPCO_BASE = "https://online.kepco.co.kr/ew/cpct"

HEADERS = {
    "Content-Type": "application/json; charset=UTF-8",
    "Accept": "application/json",
    "Referer": "https://online.kepco.co.kr/EWM092D00",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
}

# submission ID (WebSquare 필수 헤더)
SBM_ADDR_INIT = "mf_wfm_layout_sbm_retrieveAddrInit"
SBM_ADDR_GBN = "mf_wfm_layout_sbm_retrieveAddrGbn"
SBM_MESH_NO = "mf_wfm_layout_sbm_retrieveMeshNo"

# gbn 레벨 → 응답 키
GBN_KEYS = {
    0: "ADDR_SI",
    1: "ADDR_GU",
    2: "ADDR_LIDONG",
    3: "ADDR_LI",
    4: "ADDR_JIBUN",
}

# 로깅
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("kepco")

# ── DDL ─────────────────────────────────────────────────
DDL = """
CREATE SCHEMA IF NOT EXISTS research;

CREATE TABLE IF NOT EXISTS research.kepco_grid (
    id            SERIAL PRIMARY KEY,
    addr_do       TEXT NOT NULL,
    addr_si       TEXT,
    addr_gu       TEXT,
    addr_lidong   TEXT,
    addr_li       TEXT,
    addr_jibun    TEXT,
    subst_nm      TEXT,
    subst_cd      TEXT,
    subst_pwr     NUMERIC,
    subst_capa    NUMERIC,
    g_subst_capa  NUMERIC,
    mtr_no        TEXT,
    mtr_pwr       NUMERIC,
    mtr_capa      NUMERIC,
    g_mtr_capa    NUMERIC,
    dl_nm         TEXT,
    dl_cd         TEXT,
    dl_pwr        NUMERIC,
    dl_capa       NUMERIC,
    g_dl_capa     NUMERIC,
    vol_1         NUMERIC,
    vol_2         NUMERIC,
    vol_3         NUMERIC,
    crawled_at    TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(addr_do, addr_si, addr_gu, addr_lidong, addr_li, addr_jibun)
);

CREATE INDEX IF NOT EXISTS idx_kepco_grid_addr
    ON research.kepco_grid (addr_do, addr_si, addr_gu, addr_lidong);
CREATE INDEX IF NOT EXISTS idx_kepco_grid_subst
    ON research.kepco_grid (subst_cd, dl_cd);
"""

# ── 통계 ────────────────────────────────────────────────
stats = {
    "api_calls": 0,
    "grid_found": 0,
    "grid_empty": 0,
    "errors": 0,
    "db_inserts": 0,
    "start_time": None,
}


# ── DB ──────────────────────────────────────────────────
def get_conn():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT,
        dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD,
    )


def init_db():
    """테이블 생성."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(DDL)
        conn.commit()
        log.info("DB 테이블 준비 완료: research.kepco_grid")
    finally:
        conn.close()


def get_existing_count():
    """이미 크롤링된 건수."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM research.kepco_grid")
            return cur.fetchone()[0]
    finally:
        conn.close()


def bulk_insert(rows: list[dict]):
    """배치 INSERT (ON CONFLICT 무시)."""
    if not rows:
        return
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            sql = """
                INSERT INTO research.kepco_grid (
                    addr_do, addr_si, addr_gu, addr_lidong, addr_li, addr_jibun,
                    subst_nm, subst_cd, subst_pwr, subst_capa, g_subst_capa,
                    mtr_no, mtr_pwr, mtr_capa, g_mtr_capa,
                    dl_nm, dl_cd, dl_pwr, dl_capa, g_dl_capa,
                    vol_1, vol_2, vol_3
                ) VALUES (
                    %(addr_do)s, %(addr_si)s, %(addr_gu)s, %(addr_lidong)s,
                    %(addr_li)s, %(addr_jibun)s,
                    %(subst_nm)s, %(subst_cd)s, %(subst_pwr)s, %(subst_capa)s,
                    %(g_subst_capa)s, %(mtr_no)s, %(mtr_pwr)s, %(mtr_capa)s,
                    %(g_mtr_capa)s, %(dl_nm)s, %(dl_cd)s, %(dl_pwr)s,
                    %(dl_capa)s, %(g_dl_capa)s, %(vol_1)s, %(vol_2)s, %(vol_3)s
                )
                ON CONFLICT (addr_do, addr_si, addr_gu, addr_lidong, addr_li, addr_jibun)
                DO NOTHING
            """
            psycopg2.extras.execute_batch(cur, sql, rows, page_size=100)
        conn.commit()
        stats["db_inserts"] += len(rows)
    finally:
        conn.close()


def is_already_crawled(addr_do: str, addr_si: str, addr_gu: str, addr_lidong: str) -> bool:
    """읍면동 단위로 이미 크롤링됐는지 확인 (재개용)."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT 1 FROM research.kepco_grid
                   WHERE addr_do=%s AND addr_si=%s AND addr_gu=%s AND addr_lidong=%s
                   LIMIT 1""",
                (addr_do, addr_si, addr_gu, addr_lidong),
            )
            return cur.fetchone() is not None
    finally:
        conn.close()


# ── HTTP 호출 ───────────────────────────────────────────
async def api_call(
    session: aiohttp.ClientSession,
    sem: asyncio.Semaphore,
    delay: float,
    url: str,
    payload: dict | None,
    submission_id: str,
) -> dict | None:
    """KEPCO API 호출 (세마포어 + 딜레이)."""
    async with sem:
        headers = {**HEADERS, "submissionid": submission_id}
        try:
            async with session.post(url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                stats["api_calls"] += 1
                if resp.status != 200:
                    log.warning(f"HTTP {resp.status}: {url}")
                    stats["errors"] += 1
                    return None
                data = await resp.json(content_type=None)
                # 에러 체크
                rs = data.get("rsMsg", {})
                if rs.get("statusCode") == "E":
                    log.warning(f"API 에러: {rs.get('message')}")
                    stats["errors"] += 1
                    return None
                return data
        except Exception as e:
            log.warning(f"요청 실패: {e}")
            stats["errors"] += 1
            return None
        finally:
            # 딜레이 (±20% 랜덤)
            jitter = delay * random.uniform(0.8, 1.2)
            await asyncio.sleep(jitter)


async def get_sido_list(session, sem, delay) -> list[str]:
    """시도 목록 조회."""
    data = await api_call(
        session, sem, delay,
        f"{KEPCO_BASE}/retrieveAddrInit", None, SBM_ADDR_INIT,
    )
    if not data:
        return []
    return [row["ADDR_DO"] for row in data.get("dlt_sido", [])]


async def get_addr_children(
    session, sem, delay,
    gbn: int, addr_do: str, addr_si: str = "",
    addr_gu: str = "", addr_lidong: str = "",
    addr_li: str = "", addr_jibun: str = "",
) -> list[str]:
    """주소 하위 목록 조회."""
    payload = {
        "dma_addrGbn": {
            "gbn": gbn,
            "addr_do": addr_do,
            "addr_si": addr_si,
            "addr_gu": addr_gu,
            "addr_lidong": addr_lidong,
            "addr_li": addr_li,
            "addr_jibun": addr_jibun,
        }
    }
    data = await api_call(
        session, sem, delay,
        f"{KEPCO_BASE}/retrieveAddrGbn", payload, SBM_ADDR_GBN,
    )
    if not data:
        return []

    key = GBN_KEYS.get(gbn, "")
    items = data.get("dlt_addrGbn", [])
    return [row[key] for row in items if row.get(key, "") != ""]


async def get_grid_info(
    session, sem, delay,
    addr_do: str, addr_si: str, addr_gu: str,
    addr_lidong: str, addr_li: str, addr_jibun: str,
) -> list[dict]:
    """계통정보(변전소/주변압기/배전선로) 조회."""
    payload = {
        "dma_reqParam": {
            "searchCondition": "address",
            "do": addr_do,
            "si": addr_si,
            "gu": addr_gu,
            "lidong": addr_lidong,
            "li": addr_li,
            "jibun": addr_jibun,
        }
    }
    data = await api_call(
        session, sem, delay,
        f"{KEPCO_BASE}/retrieveMeshNo", payload, SBM_MESH_NO,
    )
    if not data:
        return []
    return data.get("dlt_resultList", [])


def to_num(val) -> float | None:
    """문자열 → 숫자 변환."""
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


# ── 크롤 로직 ───────────────────────────────────────────
async def crawl_lidong(
    session, sem, delay, buffer: list,
    addr_do: str, addr_si: str, addr_gu: str, addr_lidong: str,
):
    """읍면동 하나의 리→번지→계통정보 크롤링."""
    # 이미 크롤링된 읍면동이면 스킵
    if is_already_crawled(addr_do, addr_si, addr_gu, addr_lidong):
        log.debug(f"  스킵 (이미 있음): {addr_do} {addr_si} {addr_gu} {addr_lidong}")
        return

    # gbn=3: 리 목록
    li_list = await get_addr_children(
        session, sem, delay, 3,
        addr_do, addr_si, addr_gu, addr_lidong,
    )

    # 리가 없으면 읍면동 직속 번지 조회
    if not li_list:
        li_list = [""]

    for li in li_list:
        # gbn=4: 번지 목록
        jibun_list = await get_addr_children(
            session, sem, delay, 4,
            addr_do, addr_si, addr_gu, addr_lidong, li,
        )

        if not jibun_list:
            # 번지 없으면 리 단위로 한 번 시도
            jibun_list = [""]

        for jibun in jibun_list:
            results = await get_grid_info(
                session, sem, delay,
                addr_do, addr_si, addr_gu, addr_lidong, li, jibun,
            )

            if results:
                stats["grid_found"] += 1
                for r in results:
                    buffer.append({
                        "addr_do": addr_do,
                        "addr_si": addr_si,
                        "addr_gu": addr_gu,
                        "addr_lidong": addr_lidong,
                        "addr_li": li,
                        "addr_jibun": jibun,
                        "subst_nm": r.get("SUBST_NM"),
                        "subst_cd": str(r.get("SUBST_CD", "")),
                        "subst_pwr": to_num(r.get("SUBST_PWR")),
                        "subst_capa": to_num(r.get("SUBST_CAPA")),
                        "g_subst_capa": to_num(r.get("G_SUBST_CAPA")),
                        "mtr_no": str(r.get("MTR_NO", "")),
                        "mtr_pwr": to_num(r.get("MTR_PWR")),
                        "mtr_capa": to_num(r.get("MTR_CAPA")),
                        "g_mtr_capa": to_num(r.get("G_MTR_CAPA")),
                        "dl_nm": r.get("DL_NM"),
                        "dl_cd": str(r.get("DL_CD", "")),
                        "dl_pwr": to_num(r.get("DL_PWR")),
                        "dl_capa": to_num(r.get("DL_CAPA")),
                        "g_dl_capa": to_num(r.get("G_DL_CAPA")),
                        "vol_1": to_num(r.get("VOL_1")),
                        "vol_2": to_num(r.get("VOL_2")),
                        "vol_3": to_num(r.get("VOL_3")),
                    })
            else:
                stats["grid_empty"] += 1

            # 버퍼가 20건 이상이면 DB에 플러시
            if len(buffer) >= 20:
                bulk_insert(buffer)
                buffer.clear()


async def crawl_sido(
    session, sem, delay,
    addr_do: str,
):
    """시도 하나의 전체 주소 트리 크롤링."""
    log.info(f"▶ 시작: {addr_do}")
    buffer = []

    # gbn=0: 시/군 목록
    si_list = await get_addr_children(session, sem, delay, 0, addr_do)
    log.info(f"  {addr_do} → 시/군 {len(si_list)}개: {si_list[:5]}...")

    for si in si_list:
        # gbn=1: 구 목록
        gu_list = await get_addr_children(session, sem, delay, 1, addr_do, si)

        # 구가 없으면 -기타지역으로 패스스루
        if not gu_list:
            gu_list = ["-기타지역"]

        for gu in gu_list:
            # gbn=2: 읍면동 목록
            lidong_list = await get_addr_children(
                session, sem, delay, 2, addr_do, si, gu,
            )

            if not lidong_list:
                continue

            log.info(f"  {addr_do} {si} {gu} → 읍면동 {len(lidong_list)}개")

            for lidong in lidong_list:
                await crawl_lidong(
                    session, sem, delay, buffer,
                    addr_do, si, gu, lidong,
                )

    # 남은 버퍼 플러시
    if buffer:
        bulk_insert(buffer)
        buffer.clear()

    log.info(f"✓ 완료: {addr_do}")


def print_stats():
    """진행 상황 출력."""
    elapsed = time.time() - stats["start_time"]
    rate = stats["api_calls"] / elapsed if elapsed > 0 else 0
    log.info(
        f"── 통계 ── API호출: {stats['api_calls']:,} | "
        f"계통정보: {stats['grid_found']:,} | 빈결과: {stats['grid_empty']:,} | "
        f"에러: {stats['errors']:,} | DB저장: {stats['db_inserts']:,} | "
        f"속도: {rate:.1f}건/초 | 경과: {elapsed/60:.1f}분"
    )


async def stats_printer():
    """30초마다 통계 출력."""
    while True:
        await asyncio.sleep(30)
        print_stats()


async def main(target_sido: list[str] | None, concurrency: int, delay: float):
    """메인 오케스트레이터."""
    stats["start_time"] = time.time()

    # DB 초기화
    init_db()
    existing = get_existing_count()
    if existing > 0:
        log.info(f"기존 데이터 {existing:,}건 있음 (이미 크롤링된 읍면동은 스킵)")

    sem = asyncio.Semaphore(concurrency)

    async with aiohttp.ClientSession() as session:
        # 시도 목록
        sido_list = await get_sido_list(session, sem, delay)
        if not sido_list:
            log.error("시도 목록 조회 실패!")
            return

        log.info(f"전체 시도: {len(sido_list)}개 — {sido_list}")

        # 특정 시도만 필터
        if target_sido:
            sido_list = [s for s in sido_list if s in target_sido]
            log.info(f"대상 시도: {sido_list}")

        if not sido_list:
            log.error("대상 시도가 없습니다.")
            return

        # 통계 출력 태스크
        stats_task = asyncio.create_task(stats_printer())

        # 시도별 코루틴 동시 실행
        tasks = [crawl_sido(session, sem, delay, sido) for sido in sido_list]
        await asyncio.gather(*tasks)

        stats_task.cancel()

    print_stats()
    log.info("=== 크롤링 완료 ===")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="KEPCO 계통접속 용량 크롤러")
    parser.add_argument(
        "--sido", nargs="*", default=None,
        help="크롤링할 시도 (미지정 시 전국). 예: --sido 충청북도 경기도",
    )
    parser.add_argument(
        "--concurrency", type=int, default=10,
        help="동시 요청 수 (기본: 10)",
    )
    parser.add_argument(
        "--delay", type=float, default=3.0,
        help="요청 간 딜레이 초 (기본: 3.0)",
    )
    args = parser.parse_args()

    asyncio.run(main(args.sido, args.concurrency, args.delay))
