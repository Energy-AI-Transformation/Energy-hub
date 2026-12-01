"""
발전량 엔드포인트.
/api/v1/generation/plants      — 남부+남동+풍력 발전소 목록 (GeoJSON)
/api/v1/generation/timeseries  — 특정 발전소 시계열
/api/v1/generation/summary     — 발전량 통계 요약
"""

import logging
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.utils.cache import redis_cached

logger = logging.getLogger(__name__)
router = APIRouter()



@router.get("/generation/plants")
@redis_cached("gen:plants", ttl=3600)
async def get_generation_plants(
    db: AsyncSession = Depends(get_db),
    response: Response = None,
) -> Any:
    """남부+남동 발전소 통합 목록 (GeoJSON FeatureCollection)."""
    if response:
        response.headers["Cache-Control"] = "public, max-age=3600"
    try:
        await db.execute(text("SET LOCAL statement_timeout = '5000'"))

        # 신규 코어 plants 마스터에서 태양광(남부+남동) 조회 (구 nambu_plants/namdong_plants 대체)
        solar_stmt = text("""
            SELECT plant_id AS id, plant_name, operator AS source,
                   address, capacity_mw, lat, lon
            FROM plants
            WHERE fuel_type = 'solar' AND lat IS NOT NULL AND lon IS NOT NULL
        """)
        solar_rows = (await db.execute(solar_stmt)).fetchall()
    except Exception:
        logger.warning("FDW generation plants query failed")
        await db.rollback()
        return {"type": "FeatureCollection", "features": []}

    features: list[dict] = []

    for r in solar_rows:
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [float(r.lon), float(r.lat)]},
            "properties": {
                "id": r.id,
                "plant_name": r.plant_name,
                "source": r.source,
                "address": r.address,
                "capacity": r.capacity_mw,
            },
        })

    # 풍력 발전소 (wind_plant_location 테이블에서 조회, 중복 label 제거)
    try:
        wind_stmt = text("""
            SELECT DISTINCT ON (label) plant_name, label, source_table, operator,
                   ST_X(geom) AS lng, ST_Y(geom) AS lat
            FROM wind_plant_location
            ORDER BY label, id
        """)
        wind_rows = (await db.execute(wind_stmt)).fetchall()
        for r in wind_rows:
            features.append({
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [float(r.lng), float(r.lat)]},
                "properties": {
                    "plant_name": r.label,
                    "source": r.source_table,
                    "source_type": "wind",
                    "wind_plant_name": r.plant_name,
                    "operator": r.operator,
                    "address": None,
                    "capacity": None,
                },
            })
    except Exception:
        logger.warning("wind_plant_location 조회 실패")
        await db.rollback()

    return {"type": "FeatureCollection", "features": features}


@router.get("/generation/timeseries")
@redis_cached("gen:ts", ttl=900)
async def get_generation_timeseries(
    source: str = Query(..., regex="^(nambu|namdong|wind_hangyoung|wind_namdong|wind_seobu)$"),
    plant_name: str = Query(...),
    hours: int = Query(default=168, ge=1, le=8760),
    start: str | None = Query(default=None, description="YYYY-MM-DD"),
    end: str | None = Query(default=None, description="YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """특정 발전소 시계열 데이터 (시간별 발전량). start/end가 주어지면 hours 무시."""
    try:
        await db.execute(text("SET LOCAL statement_timeout = '10000'"))

        if start and end:
            since = datetime.strptime(start, "%Y-%m-%d")
            until = datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1)
        else:
            since = datetime.now() - timedelta(hours=hours)
            until = None

        until_clause = "AND timestamp < :until" if until else ""

        # source -> 신규 코어(v_generation_hourly) operator/fuel 필터
        SOURCE_FILTER = {
            "nambu": "operator = 'nambu'",
            "namdong": "operator = 'namdong' AND fuel_type = 'solar'",
            "wind_namdong": "operator = 'namdong' AND fuel_type = 'wind'",
            "wind_seobu": "operator = 'seobu'",
            "wind_hangyoung": "operator = 'hangyoung'",
        }
        flt = SOURCE_FILTER[source]

        # 태양광(nambu/namdong)은 접미사 제거 후 LIKE, 풍력은 plant_name 그대로
        if source in ("nambu", "namdong"):
            short_name = plant_name
            for suffix in ("태양광발전소", "태양광", "발전소", "발전"):
                if short_name.endswith(suffix) and len(short_name) > len(suffix):
                    short_name = short_name[: -len(suffix)]
                    break
            like_pattern = f"%{short_name}%"
        else:
            like_pattern = f"%{plant_name}%"

        inner = f"""
            SELECT timestamp AS ts, SUM(gen_kwh) AS generation
            FROM v_generation_hourly
            WHERE {flt} AND plant_name LIKE :pattern
              AND timestamp >= :since {until_clause}
            GROUP BY timestamp
        """
        if source == "nambu":
            # daily_total: 구 nambu_generation 의 일별 합계 컬럼을 윈도우로 재현
            stmt = text(f"""
                SELECT ts, generation,
                       SUM(generation) OVER (PARTITION BY date_trunc('day', ts)) AS daily_total
                FROM ({inner}) s
                ORDER BY ts
            """)
        else:
            stmt = text(f"SELECT ts, generation FROM ({inner}) s ORDER BY ts")
        params: dict = {"pattern": like_pattern, "since": since}

        if until:
            params["until"] = until

        rows = (await db.execute(stmt, params)).fetchall()
    except Exception as exc:
        logger.warning("FDW generation timeseries query failed for %s/%s: %s", source, plant_name, exc)
        await db.rollback()
        return {"source": source, "plant_name": plant_name, "hours": hours, "data": []}

    data = []
    for r in rows:
        entry: dict[str, Any] = {
            "timestamp": str(r.ts),
            "generation": float(r.generation) if r.generation is not None else None,
        }
        if source == "nambu":
            entry["daily_total"] = float(r.daily_total) if r.daily_total is not None else None
        data.append(entry)

    return {
        "source": source,
        "plant_name": plant_name,
        "hours": hours,
        "count": len(data),
        "data": data,
    }


@router.get("/generation/summary")
@redis_cached("gen:summary", ttl=600)
async def get_generation_summary(
    db: AsyncSession = Depends(get_db),
) -> Any:
    """발전량 통계 요약."""
    result: dict[str, Any] = {
        "nambu_plant_count": 0,
        "namdong_plant_count": 0,
        "nambu_latest_total_mw": None,
        "namdong_latest_total_mw": None,
    }

    try:
        await db.execute(text("SET LOCAL statement_timeout = '5000'"))

        # nambu (신규 코어 plants/v_generation_hourly)
        r = await db.execute(text(
            "SELECT COUNT(*) AS cnt FROM plants WHERE operator = 'nambu' AND fuel_type = 'solar'"
        ))
        result["nambu_plant_count"] = r.fetchone().cnt

        r = await db.execute(text("""
            SELECT SUM(gen_kwh) / 1000.0 AS total_mw, MAX(timestamp) AS latest_ts
            FROM v_generation_hourly
            WHERE operator = 'nambu'
              AND timestamp = (SELECT MAX(timestamp) FROM v_generation_hourly WHERE operator = 'nambu')
        """))
        row = r.fetchone()
        if row and row.total_mw is not None:
            result["nambu_latest_total_mw"] = round(float(row.total_mw), 2)
            result["nambu_latest_ts"] = str(row.latest_ts)

        # namdong (태양광)
        r = await db.execute(text(
            "SELECT COUNT(*) AS cnt FROM plants WHERE operator = 'namdong' AND fuel_type = 'solar'"
        ))
        result["namdong_plant_count"] = r.fetchone().cnt

        r = await db.execute(text("""
            SELECT SUM(gen_kwh) / 1000.0 AS total_mw, MAX(timestamp) AS latest_ts
            FROM v_generation_hourly
            WHERE operator = 'namdong' AND fuel_type = 'solar'
              AND timestamp = (SELECT MAX(timestamp) FROM v_generation_hourly
                               WHERE operator = 'namdong' AND fuel_type = 'solar')
        """))
        row = r.fetchone()
        if row and row.total_mw is not None:
            result["namdong_latest_total_mw"] = round(float(row.total_mw), 2)
            result["namdong_latest_ts"] = str(row.latest_ts)
    except Exception:
        logger.warning("FDW generation summary query failed")
        await db.rollback()

    result["total_plant_count"] = result["nambu_plant_count"] + result["namdong_plant_count"]
    return result
