"""제주 에너지 디지털 트윈 — 수급/발전믹스/수요 CSV → PostGIS 적재.

데이터: /mnt/iscsi-renewable/jeju_data/
  sukub/jeju_sukub_YYYYMM.csv  → jeju_supply_demand   (5분, 2021~현재)
  gen/jeju_gen_YYYY.csv        → jeju_generation_mix  (시간, 연료원별)
  demand/jeju_demand_YYYY.csv  → jeju_demand_hourly   (시간, 공공데이터)

실행:
    DB_HOST=localhost DB_PORT=5437 DB_NAME=energy_hub \
    DB_USER=energy_user DB_PASSWORD=<.env 참조> \
    JEJU_DATA_DIR=/mnt/iscsi-renewable/jeju_data \
    uv run python etl/load_jeju_energy.py

특징:
  - ON CONFLICT UPSERT → 재실행/라이브 증분 안전 (멱등)
  - utf-8-sig 인코딩 (BOM 호환)
  - execute_values 배치 (page_size 5000)
"""

import csv
import glob
import logging
import os
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def _f(val: str):
    """문자열 → float, 빈값/오류 시 None."""
    if val is None:
        return None
    s = str(val).strip()
    if s == "" or s.lower() in ("nan", "none", "null"):
        return None
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def _connect():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5437")),
        dbname=os.getenv("DB_NAME", "energy_hub"),
        user=os.getenv("DB_USER", "energy_user"),
        password=os.getenv("DB_PASSWORD", ""),
    )


def _apply_ddl(conn, ddl_path: Path):
    logger.info("DDL 적용: %s", ddl_path)
    with conn.cursor() as cur:
        cur.execute(ddl_path.read_text(encoding="utf-8"))
    conn.commit()


def load_sukub(conn, sukub_dir: Path) -> int:
    """sukub/*.csv → jeju_supply_demand (5분 수급)."""
    files = sorted(glob.glob(str(sukub_dir / "jeju_sukub_*.csv")))
    if not files:
        logger.warning("sukub CSV 없음: %s", sukub_dir)
        return 0

    total = 0
    sql = """
        INSERT INTO jeju_supply_demand
            (ts, supply_mw, demand_mw, renewable_total_mw, solar_mw, wind_mw)
        VALUES %s
        ON CONFLICT (ts) DO UPDATE SET
            supply_mw = EXCLUDED.supply_mw,
            demand_mw = EXCLUDED.demand_mw,
            renewable_total_mw = EXCLUDED.renewable_total_mw,
            solar_mw = EXCLUDED.solar_mw,
            wind_mw = EXCLUDED.wind_mw
    """
    for fp in files:
        rows = []
        with open(fp, encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for r in reader:
                ts = (r.get("timestamp") or "").strip()
                if not ts:
                    continue
                rows.append((
                    ts,
                    _f(r.get("supply_mw")),
                    _f(r.get("demand_mw")),
                    _f(r.get("renewable_total_mw")),
                    _f(r.get("solar_mw")),
                    _f(r.get("wind_mw")),
                ))
        if rows:
            with conn.cursor() as cur:
                execute_values(cur, sql, rows, page_size=5000)
            conn.commit()
            total += len(rows)
        logger.info("  sukub %s: %d행", Path(fp).name, len(rows))

    logger.info("✅ jeju_supply_demand 적재 완료: %d행 (%d파일)", total, len(files))
    return total


def load_gen(conn, gen_dir: Path) -> int:
    """gen/*.csv → jeju_generation_mix (시간 발전믹스, long format)."""
    files = sorted(glob.glob(str(gen_dir / "jeju_gen_*.csv")))
    if not files:
        logger.warning("gen CSV 없음: %s", gen_dir)
        return 0

    total = 0
    sql = """
        INSERT INTO jeju_generation_mix (ts, fuel_type, gen_mwh)
        VALUES %s
        ON CONFLICT (ts, fuel_type) DO UPDATE SET gen_mwh = EXCLUDED.gen_mwh
    """
    for fp in files:
        rows = []
        with open(fp, encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for r in reader:
                ts = (r.get("timestamp") or "").strip()
                fuel = (r.get("fuel_type") or "").strip()
                if not ts or not fuel:
                    continue
                rows.append((ts, fuel, _f(r.get("gen_mwh"))))
        if rows:
            with conn.cursor() as cur:
                execute_values(cur, sql, rows, page_size=5000)
            conn.commit()
            total += len(rows)
        logger.info("  gen %s: %d행", Path(fp).name, len(rows))

    logger.info("✅ jeju_generation_mix 적재 완료: %d행 (%d파일)", total, len(files))
    return total


def load_demand(conn, demand_dir: Path) -> int:
    """demand/*.csv → jeju_demand_hourly (시간 수요)."""
    files = sorted(glob.glob(str(demand_dir / "jeju_demand_*.csv")))
    if not files:
        logger.warning("demand CSV 없음: %s", demand_dir)
        return 0

    total = 0
    sql = """
        INSERT INTO jeju_demand_hourly (ts, demand_mw, source)
        VALUES %s
        ON CONFLICT (ts) DO UPDATE SET
            demand_mw = EXCLUDED.demand_mw,
            source = EXCLUDED.source
    """
    for fp in files:
        rows = []
        with open(fp, encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for r in reader:
                ts = (r.get("timestamp") or "").strip()
                if not ts:
                    continue
                rows.append((ts, _f(r.get("demand_mw")), (r.get("source") or "").strip() or None))
        if rows:
            with conn.cursor() as cur:
                execute_values(cur, sql, rows, page_size=5000)
            conn.commit()
            total += len(rows)
        logger.info("  demand %s: %d행", Path(fp).name, len(rows))

    logger.info("✅ jeju_demand_hourly 적재 완료: %d행 (%d파일)", total, len(files))
    return total


def main():
    data_dir = Path(os.getenv("JEJU_DATA_DIR", "/mnt/iscsi-renewable/jeju_data"))
    ddl_path = Path(__file__).parent / "schema" / "jeju_energy_ddl.sql"

    logger.info("제주 에너지 데이터 적재 시작: %s", data_dir)
    conn = _connect()
    try:
        _apply_ddl(conn, ddl_path)
        n1 = load_sukub(conn, data_dir / "sukub")
        n2 = load_gen(conn, data_dir / "gen")
        n3 = load_demand(conn, data_dir / "demand")
        logger.info("🎉 전체 완료: sukub=%d, gen=%d, demand=%d", n1, n2, n3)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
