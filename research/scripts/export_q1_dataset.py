"""
연구용 통합 데이터 추출 — 2024-Q1 (열수요만 2023-Q1)

출력
----
research/data/exports/2024Q1/
├── parquet/                            # 데이터셋별 13개 파일
└── energy_q1_2024.duckdb               # 통합 단일 파일

사용
----
uv run python research/scripts/export_q1_dataset.py
uv run python research/scripts/export_q1_dataset.py --skip-duckdb
"""

from __future__ import annotations

import argparse
import logging
from datetime import datetime
from pathlib import Path

import duckdb
import polars as pl
import psycopg2

# ───────────────────────────────────────────────────────────────────────────
# 설정
# ───────────────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXPORT_DIR = PROJECT_ROOT / "research" / "data" / "exports" / "2024Q1"
PARQUET_DIR = EXPORT_DIR / "parquet"
DUCKDB_PATH = EXPORT_DIR / "energy_q1_2024.duckdb"

PERIOD_START = "2024-01-01"
PERIOD_END = "2024-04-01"  # exclusive
HEAT_START = "2023-01-01"
HEAT_END = "2023-04-01"

DEMAND_DSN = "host=localhost port=5433 user=demand password=demand dbname=demand"
PV_DSN = "host=localhost port=5436 user=pv password=pv dbname=pv"

NAS_ROOT = Path("/home/dlwhdtmd/seri-data/Oil+weather")
WEATHER_AWS_PATH = NAS_ROOT / "Oil+weather" / "weather_all.csv"
OIL_PATH = NAS_ROOT / "Oil+weather" / "oil_all.csv"
FUEL_HOURLY_PATH = NAS_ROOT / "EPSIS_FuelPrice" / "FuelPRICE_byHOUR.csv"
KPX_MONTHLY_PATH = NAS_ROOT / "EPSIS_FuelPrice" / "kpx_total연료비용_202201_202604.csv"
GAS_PATH = NAS_ROOT / "천연가스가격.csv"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("export")


# ───────────────────────────────────────────────────────────────────────────
# 추출기
# ───────────────────────────────────────────────────────────────────────────

def fetch_pg(dsn: str, query: str, params: tuple = ()) -> pl.DataFrame:
    """Postgres → polars DataFrame."""
    with psycopg2.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
    return pl.DataFrame(rows, schema=cols, orient="row")


def extract_demand_postgres() -> dict[str, pl.DataFrame]:
    """전국 수급·기상실측·열수요(23Q1)."""
    log.info("demand-postgres 추출 시작")
    tables = {}

    # 원본 5분
    tables["demand_5min"] = fetch_pg(
        DEMAND_DSN,
        """
        SELECT timestamp, current_demand, current_supply, supply_capacity,
               supply_reserve, reserve_rate, operation_reserve, is_holiday, day_type
        FROM demand_5min
        WHERE timestamp >= %s AND timestamp < %s
        ORDER BY timestamp
        """,
        (PERIOD_START, PERIOD_END),
    )
    log.info("  demand_5min: %d행", tables["demand_5min"].height)

    # 5분 → 1시간 집계 (평균)
    tables["demand_1h"] = fetch_pg(
        DEMAND_DSN,
        """
        SELECT date_trunc('hour', timestamp) AS timestamp,
               AVG(current_demand)    AS current_demand,
               AVG(current_supply)    AS current_supply,
               AVG(supply_capacity)   AS supply_capacity,
               AVG(supply_reserve)    AS supply_reserve,
               AVG(reserve_rate)      AS reserve_rate,
               AVG(operation_reserve) AS operation_reserve,
               BOOL_OR(is_holiday)    AS is_holiday,
               MAX(day_type)          AS day_type
        FROM demand_5min
        WHERE timestamp >= %s AND timestamp < %s
        GROUP BY 1
        ORDER BY 1
        """,
        (PERIOD_START, PERIOD_END),
    )
    log.info("  demand_1h (5min→1h 집계): %d행", tables["demand_1h"].height)

    tables["demand_weather_1h"] = fetch_pg(
        DEMAND_DSN,
        """
        SELECT timestamp, station_name, temperature, humidity,
               demand_avg, is_holiday, day_type
        FROM demand_weather_1h
        WHERE timestamp >= %s AND timestamp < %s
        ORDER BY timestamp, station_name
        """,
        (PERIOD_START, PERIOD_END),
    )
    log.info("  demand_weather_1h: %d행", tables["demand_weather_1h"].height)

    tables["heat_demand_2023Q1"] = fetch_pg(
        DEMAND_DSN,
        """
        SELECT timestamp, branch, wind_direction, wind_speed,
               rain_daily, rain_1h, humidity, temperature_chill, temperature,
               year, month, day, hour, heat_demand
        FROM heat_demand
        WHERE timestamp >= %s AND timestamp < %s
        ORDER BY timestamp, branch
        """,
        (HEAT_START, HEAT_END),
    )
    log.info("  heat_demand (23Q1): %d행", tables["heat_demand_2023Q1"].height)

    return tables


def extract_pv_postgres() -> dict[str, pl.DataFrame]:
    """남부·남동 PV + 한경·남동 풍력 + plant 메타 (신규 코어 generation/plants).

    구 테이블(nambu_generation 등) 폐지 → 통합 코어 노출뷰 v_generation_hourly + plants 에서 추출.
    시계열은 단일 timestamp/generation 으로 통일(구버전의 datetime+hour 분리, daily_*, gencd/hogi 는 제거 —
    daily 집계는 timestamp 기준 GROUP BY 로 재계산 가능).
    """
    log.info("pv-data-postgres 추출 시작 (신규 코어)")
    tables = {}

    gen_sources = {
        "nambu_generation":   "operator = 'nambu'",
        "namdong_generation": "operator = 'namdong' AND fuel_type = 'solar'",
        "wind_hangyoung":     "operator = 'hangyoung'",
        "wind_namdong":       "operator = 'namdong' AND fuel_type = 'wind'",
    }
    for name, flt in gen_sources.items():  # flt 는 하드코딩 상수(주입 위험 없음)
        sql = f"""
            SELECT timestamp, plant_name, gen_kwh AS generation
            FROM v_generation_hourly
            WHERE {flt} AND timestamp >= %s AND timestamp < %s
            ORDER BY timestamp, plant_name
        """
        tables[name] = fetch_pg(PV_DSN, sql, (PERIOD_START, PERIOD_END))
        log.info("  %s: %d행", name, tables[name].height)

    # plant 메타 (신규 plants 마스터)
    tables["nambu_plants"] = fetch_pg(
        PV_DSN,
        """
        SELECT plant_name, address, capacity_mw AS capacity, install_angle,
               lat AS latitude, lon AS longitude
        FROM plants WHERE operator = 'nambu' AND fuel_type = 'solar'
        """,
    )
    log.info("  nambu_plants: %d행", tables["nambu_plants"].height)

    tables["namdong_plants"] = fetch_pg(
        PV_DSN,
        """
        SELECT plant_name, site_name AS base_name, lat AS latitude, lon AS longitude
        FROM plants WHERE operator = 'namdong' AND fuel_type = 'solar'
        """,
    )
    log.info("  namdong_plants: %d행", tables["namdong_plants"].height)

    return tables


def extract_nas() -> dict[str, pl.DataFrame]:
    """NAS 보조 데이터 — AWS 기온·유가·연료비·LNG."""
    log.info("NAS 추출 시작")
    tables = {}

    # 1) 성남 AWS 기온 (datetime: YYYYMMDDHHMM)
    df = pl.read_csv(WEATHER_AWS_PATH, schema_overrides={"datetime": pl.Utf8})
    df = df.with_columns(
        pl.col("datetime").str.strptime(pl.Datetime, "%Y%m%d%H%M").alias("ts")
    )
    df = df.filter(
        (pl.col("ts") >= datetime(2024, 1, 1)) & (pl.col("ts") < datetime(2024, 4, 1))
    ).select(["ts", "temperature", "ta_avg", "ta_max", "ta_min"])
    tables["weather_aws_seongnam"] = df.sort("ts")
    log.info("  weather_aws_seongnam: %d행", df.height)

    # 시간별 연료비 (date=YYYY-MM, time=ISO8601, LNG 포함)
    df = pl.read_csv(FUEL_HOURLY_PATH)
    df = df.with_columns(
        pl.col("time").str.strptime(pl.Datetime, "%Y-%m-%dT%H:%M:%SZ").alias("ts")
    )
    df = df.filter(
        (pl.col("ts") >= datetime(2024, 1, 1)) & (pl.col("ts") < datetime(2024, 4, 1))
    ).select(["ts", "nuclear", "soft_fuel", "hard_fuel", "oil", "LNG"])
    tables["fuel_price_hourly"] = df.sort("ts")
    log.info("  fuel_price_hourly: %d행", df.height)

    return tables


# ───────────────────────────────────────────────────────────────────────────
# 출력
# ───────────────────────────────────────────────────────────────────────────

def write_parquet(tables: dict[str, pl.DataFrame]) -> None:
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        path = PARQUET_DIR / f"{name}.parquet"
        df.write_parquet(path, compression="zstd")
        size_kb = path.stat().st_size / 1024
        log.info("  → %s (%d행, %.1f KB)", path.name, df.height, size_kb)


def write_duckdb(tables: dict[str, pl.DataFrame]) -> None:
    if DUCKDB_PATH.exists():
        DUCKDB_PATH.unlink()
    con = duckdb.connect(str(DUCKDB_PATH))
    for name, df in tables.items():
        con.register("tmp_df", df.to_arrow())
        con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM tmp_df')
        con.unregister("tmp_df")
        log.info("  → duckdb.%s", name)
    con.close()
    log.info("  duckdb 파일: %.1f KB", DUCKDB_PATH.stat().st_size / 1024)


def write_readme(tables: dict[str, pl.DataFrame]) -> None:
    lines = [
        "# Energy Hub — 2024-Q1 Research Dataset",
        "",
        "**기간**: 2024-01-01 ~ 2024-03-31 (열수요는 2023-Q1)",
        "",
        "## 테이블 목록",
        "",
        "| # | 테이블 | 단위 | 행수 | 출처 |",
        "|---|---|---|---|---|",
    ]
    meta = {
        "demand_5min": ("5분", "demand-postgres (원본)"),
        "demand_1h": ("1시간 (5min→1h 집계)", "demand-postgres"),
        "demand_weather_1h": ("1시간 × 95개소", "demand-postgres (ASOS 실측)"),
        "heat_demand_2023Q1": ("1시간 × 19지사", "demand-postgres (2023-Q1)"),
        "nambu_generation": ("1시간 × 21개소", "pv-data-postgres"),
        "namdong_generation": ("1시간 × 23개소", "pv-data-postgres"),
        "wind_hangyoung": ("1시간 × 1개소", "pv-data-postgres"),
        "wind_namdong": ("1시간 × 5개소", "pv-data-postgres"),
        "nambu_plants": ("메타", "pv-data-postgres (좌표·용량)"),
        "namdong_plants": ("메타", "pv-data-postgres (좌표·용량)"),
        "weather_aws_seongnam": ("1시간 × 1개소", "NAS / KMA AWS (성남, 지점 572)"),
        "fuel_price_hourly": ("1시간 (월값 broadcast)", "NAS / EPSIS 5종 연료비 + LNG"),
    }
    for i, (name, df) in enumerate(tables.items(), 1):
        unit, src = meta.get(name, ("-", "-"))
        lines.append(f"| {i} | `{name}` | {unit} | {df.height:,} | {src} |")
    lines += [
        "",
        "## 사용 예시",
        "",
        "### Parquet (pandas/polars)",
        "```python",
        "import polars as pl",
        "df = pl.read_parquet('parquet/demand_5min.parquet')",
        "```",
        "",
        "### DuckDB (SQL JOIN 한 번에)",
        "```python",
        "import duckdb",
        "con = duckdb.connect('energy_q1_2024.duckdb')",
        "con.sql('''",
        "  SELECT d.timestamp, d.current_demand, w.temperature",
        "  FROM demand_1h d",
        "  JOIN demand_weather_1h w USING(timestamp)",
        "  WHERE w.station_name = '서울'",
        "''').show()",
        "```",
    ]
    (EXPORT_DIR / "README.md").write_text("\n".join(lines), encoding="utf-8")
    log.info("  → README.md")


# ───────────────────────────────────────────────────────────────────────────
# main
# ───────────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-duckdb", action="store_true", help="parquet만 생성")
    parser.add_argument("--skip-parquet", action="store_true", help="duckdb만 생성")
    args = parser.parse_args()

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    tables: dict[str, pl.DataFrame] = {}
    tables.update(extract_demand_postgres())
    tables.update(extract_pv_postgres())
    tables.update(extract_nas())

    total_rows = sum(df.height for df in tables.values())
    log.info("총 %d개 테이블, %d행 수집 완료", len(tables), total_rows)

    if not args.skip_parquet:
        log.info("Parquet 출력")
        write_parquet(tables)

    if not args.skip_duckdb:
        log.info("DuckDB 출력")
        write_duckdb(tables)

    write_readme(tables)
    log.info("완료 — %s", EXPORT_DIR)


if __name__ == "__main__":
    main()
