"""
시군구 단위 Train/Test split 생성.

- 광역시도(sig_cd 앞 2자리) 기준 stratified sampling
- test 비율: 약 20% (시도별 최소 1개 시군구)
- 결과: research.grid_{GRID_SIZE_M}m.split 컬럼 업데이트 + outputs/split_assignment_{GRID_SIZE_M}m.parquet

실행:
    uv run python research/scripts/build_split.py
"""
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg2

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD, OUTPUTS_DIR, GRID_SIZE_M

GRID_TABLE = f"research.grid_{GRID_SIZE_M}m"
SPLIT_OUTPUT = OUTPUTS_DIR / f"split_assignment_{GRID_SIZE_M}m.parquet"

# 광역시도 코드 → 이름 매핑 (표시용)
SIDO_NAMES = {
    "11": "서울", "26": "부산", "27": "대구", "28": "인천",
    "29": "광주", "30": "대전", "31": "울산", "36": "세종",
    "41": "경기", "42": "강원", "43": "충북", "44": "충남",
    "45": "전북", "46": "전남", "47": "경북", "48": "경남", "50": "제주",
}

TEST_RATIO = 0.20
RANDOM_SEED = 42


def get_connection():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT,
        dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD,
    )


def load_sigungu(conn) -> pd.DataFrame:
    """시군구별 격자 수, PV 관측 수 로드."""
    sql = f"""
        SELECT sig_cd,
               COUNT(*)        AS n_grid,
               SUM(y_g_obs)    AS n_pv
        FROM {GRID_TABLE}
        GROUP BY sig_cd
        ORDER BY sig_cd
    """
    with conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    df = pd.DataFrame(rows, columns=["sig_cd", "n_grid", "n_pv"])
    df["sido_cd"] = df["sig_cd"].str[:2]
    df["sido_name"] = df["sido_cd"].map(SIDO_NAMES).fillna("기타")
    logger.info(f"시군구 {len(df)}개, 광역시도 {df['sido_cd'].nunique()}개 로드")
    return df


def stratified_split(sigungu_df: pd.DataFrame) -> pd.DataFrame:
    """
    광역시도별 stratified split.
    - 시도별 n_total 중 ceil(n_total * TEST_RATIO) 개를 test로 배정
    - 세종(1개)처럼 1개짜리 시도는 train 배정
    - PV 관측 수 기준으로 정렬 후 계통 추출 (골고루 섞이게)
    """
    rng = np.random.default_rng(RANDOM_SEED)
    result = []

    for sido_cd, grp in sigungu_df.groupby("sido_cd"):
        n_total = len(grp)
        n_test = max(1, round(n_total * TEST_RATIO)) if n_total > 1 else 0

        # PV 많은 곳 / 적은 곳 골고루 test에 포함되도록
        # → n_pv 기준 정렬 후 등간격 추출
        sorted_idx = grp.sort_values("n_pv").index.tolist()
        if n_test > 0:
            step = n_total / n_test
            test_positions = [int(i * step + step / 2) for i in range(n_test)]
            test_positions = [min(p, n_total - 1) for p in test_positions]
            test_idx = set(sorted_idx[p] for p in test_positions)
        else:
            test_idx = set()

        for idx, row in grp.iterrows():
            result.append({
                "sig_cd": row["sig_cd"],
                "sido_cd": sido_cd,
                "sido_name": row["sido_name"],
                "n_grid": row["n_grid"],
                "n_pv": row["n_pv"],
                "split": "test" if idx in test_idx else "train",
            })

    return pd.DataFrame(result)


def update_db(conn, split_df: pd.DataFrame):
    """현재 격자 테이블에 split 컬럼 추가 후 업데이트."""
    with conn.cursor() as cur:
        # 컬럼 없으면 추가
        cur.execute(f"""
            ALTER TABLE {GRID_TABLE}
            ADD COLUMN IF NOT EXISTS split VARCHAR(5) DEFAULT 'train'
        """)
        conn.commit()

        # train 먼저 전체 초기화
        cur.execute(f"UPDATE {GRID_TABLE} SET split = 'train'")

        # test 시군구만 업데이트
        test_sigs = split_df.loc[split_df["split"] == "test", "sig_cd"].tolist()
        if test_sigs:
            cur.execute(
                f"UPDATE {GRID_TABLE} SET split = 'test' WHERE sig_cd = ANY(%s)",
                (test_sigs,)
            )
        conn.commit()

    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT split, COUNT(*) AS n_grid, SUM(y_g_obs) AS n_pv
            FROM {GRID_TABLE}
            GROUP BY split
        """)
        rows = cur.fetchall()

    logger.info("DB 업데이트 완료:")
    for split, n_grid, n_pv in rows:
        logger.info(f"  {split}: 격자 {n_grid:,}개, PV {n_pv:,}건")


def print_summary(split_df: pd.DataFrame):
    """시도별 분배 결과 출력."""
    logger.info("=" * 60)
    logger.info("광역시도별 split 결과:")
    logger.info(f"{'시도':<8} {'전체':>6} {'train':>6} {'test':>6} {'test비율':>8} {'PV(test)':>10}")
    logger.info("-" * 60)

    for sido_cd, grp in split_df.groupby("sido_cd"):
        n_total = len(grp)
        n_test = (grp["split"] == "test").sum()
        n_train = n_total - n_test
        test_ratio = n_test / n_total
        pv_test = grp.loc[grp["split"] == "test", "n_pv"].sum()
        sido_name = grp["sido_name"].iloc[0]
        logger.info(f"{sido_name:<8} {n_total:>6} {n_train:>6} {n_test:>6} {test_ratio:>8.1%} {pv_test:>10,}")

    logger.info("-" * 60)
    n_total = len(split_df)
    n_test = (split_df["split"] == "test").sum()
    pv_total = split_df["n_pv"].sum()
    pv_test = split_df.loc[split_df["split"] == "test", "n_pv"].sum()
    logger.info(f"{'합계':<8} {n_total:>6} {n_total-n_test:>6} {n_test:>6} {n_test/n_total:>8.1%} {pv_test:>10,}")
    logger.info(f"  PV 전체: {pv_total:,} / test PV 비율: {pv_test/pv_total:.1%}")
    logger.info("=" * 60)


def main():
    conn = get_connection()

    try:
        sigungu_df = load_sigungu(conn)
        split_df = stratified_split(sigungu_df)

        print_summary(split_df)
        update_db(conn, split_df)

        # parquet 저장
        out_path = SPLIT_OUTPUT
        split_df.to_parquet(str(out_path), index=False)
        logger.info(f"split 저장: {out_path}")

        # 간단 확인
        test_sigs = split_df.loc[split_df["split"] == "test", "sig_cd"].tolist()
        logger.info(f"test 시군구 예시: {test_sigs[:10]}")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
