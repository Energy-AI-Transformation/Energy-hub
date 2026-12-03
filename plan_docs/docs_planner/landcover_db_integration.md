# EGIS 토지피복 데이터 PostGIS 저장 기획서

작성일: 2026-03-03
상위 문서: `plan_docs/docs_planner/00_overview.md`, `plan_docs/docs_planner/phase1_data_integration.md`
관련 코드: `/mnt/nvme/Energy-hub/source_code/`

---

## 1. 개요

### 1.1 현재 상태

환경부 EGIS WFS(`api.mcee.go.kr/geoserver/wfs`)의 토지피복 중분류(`EGIS:lv2_2025y`) 데이터를
**매 지도 이동마다 실시간 API 호출**하여 프록시 서빙 중.

```
[프론트엔드] → /api/landcover?bbox=... → [FastAPI 프록시] → [EGIS WFS 외부 API] → GeoJSON 반환
```

### 1.2 문제점

| 문제 | 영향 |
|------|------|
| 외부 API 의존 | EGIS 서버 장애·점검 시 토지피복 레이어 불가 |
| 응답 지연 | 1~5초 (bbox 크기·네트워크 상태에 따라 변동) |
| 요청 제한 | `MAX_FEATURES=8,000` 상한 → 넓은 영역에서 데이터 누락 |
| 중복 요청 | 같은 영역 반복 이동 시 매번 재요청 |
| 기능 제한 | PostGIS 공간 분석(교차·버퍼·집계) 활용 불가 |

### 1.3 목표

EGIS 중분류 데이터를 **sdc (`/mnt/iscsi-renewable`) PostGIS에 일괄 저장**하여:

- 외부 API 의존 제거 → 오프라인 독립 운영
- 응답 속도 1~5초 → **~50ms** (GIST 인덱스 + bbox 연산)
- 8,000건 제한 해소 → 전국 전체 데이터 보유
- 향후 공간 분석 기반 확보 (발전소-토지피복 교차 분석 등)

---

## 2. 아키텍처 변경

### 2.1 AS-IS (실시간 WFS 프록시)

```
사용자 지도 이동
    │
    ▼
MapView.tsx  ──bbox──→  GET /api/landcover
                              │
                              ▼
                        landcover.py (FastAPI)
                              │
                              ▼ httpx.get()
                        api.mcee.go.kr/geoserver/wfs
                              │
                              ▼
                        GeoJSON 반환 (1~5초)
                              │
                              ▼
                        color 속성 주입
                              │
                              ▼
                        프론트엔드 렌더링
```

### 2.2 TO-BE (PostGIS 로컬 쿼리)

```
[일회성 오프라인 수집]                    [실시간 서빙]

land_cover_crawler.py                사용자 지도 이동
    │                                    │
    ▼ WFS 페이징 요청                     ▼
api.mcee.go.kr                     MapView.tsx  ──bbox──→  GET /api/landcover
    │                                                           │
    ▼                                                           ▼
시도별 GeoJSON 저장                                       landcover.py (FastAPI)
    │                                                           │
    ▼                                                           ▼ PostGIS 쿼리
load_data.py (ETL)                                       ST_Intersects + bbox
    │                                                           │
    ▼                                                           ▼
PostGIS landcover 테이블 ◄──────────────────────────── ~50ms 응답
(sdc: /mnt/iscsi-renewable)
```

---

## 3. 데이터 규모 추정

### 3.1 API 응답 분석 (실측)

```
서울 소범위 bbox (0.03° × 0.03°):  1,014건
전남+경남 bbox (2° × 2°):          2,428,308건
feature 평균 크기 (GeoJSON):       ~1.6 KB
```

### 3.2 전국 규모 추정

| 항목 | 보수적 추정 | 최대 추정 |
|------|------------|----------|
| 전국 폴리곤 수 | ~5,000,000건 | ~10,000,000건 |
| GeoJSON 원본 크기 | ~7.7 GB | ~15.3 GB |
| PostGIS 저장 크기 | **~5 GB** | **~10 GB** |
| GIST 인덱스 크기 | ~0.5 GB | ~1 GB |
| **합계** | **~5.5 GB** | **~11 GB** |

### 3.3 디스크 여유

| 디스크 | 마운트 | 전체 | 사용 | 여유 | 비고 |
|--------|--------|------|------|------|------|
| sdb | `/mnt/iscsi` | 98 GB | 2.2 GB | **91 GB** | demand-postgres (PG 14) |
| sdc | `/mnt/iscsi-renewable` | 98 GB | 5.7 GB | **88 GB** | pv-data-postgres (PG 16 + PostGIS) |

**결론**: sdc에 최대 11 GB 추가 시에도 77 GB 이상 여유 → **충분**

---

## 4. DB 스키마

### 4.1 대상 DB

**sdc의 기존 pv_profile DB** (또는 `energy_hub` 통합 DB 생성 시 해당 DB)
- PostgreSQL 16 + PostGIS 3.4 (이미 운용 중)
- 기존 테이블: `pv_facility`, `substation`, `power_line`
- **추가**: `landcover` 테이블

### 4.2 테이블 정의

```sql
-- ─── landcover 테이블 ──────────────────────────────────────
CREATE TABLE IF NOT EXISTS landcover (
    id          SERIAL PRIMARY KEY,
    geom        GEOMETRY(MULTIPOLYGON, 4326) NOT NULL,
    l2_code     SMALLINT NOT NULL,       -- 중분류 코드 (110~720)
    l2_name     TEXT,                     -- 중분류명 (주거지역, 상업지역, ...)
    l1_code     SMALLINT GENERATED ALWAYS AS (l2_code / 100) STORED,
                                          -- 대분류 코드 (1~7) 자동 계산
    color       TEXT,                     -- 렌더링 색상 (#ea580c 등)
    img_date    DATE,                     -- 영상 촬영일
    img_name    TEXT,                     -- 영상 유형 (항공정사영상 등)
    gid         BIGINT,                   -- EGIS 원본 GID
    sido        TEXT,                     -- 수집 시도 (크롤러 기준)
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─── 공간 인덱스 (bbox 쿼리 핵심) ───────────────────────────
CREATE INDEX IF NOT EXISTS idx_landcover_geom
    ON landcover USING GIST (geom);

-- ─── 대분류 코드 인덱스 (필터링용) ──────────────────────────
CREATE INDEX IF NOT EXISTS idx_landcover_l1_code
    ON landcover (l1_code);

-- ─── 중분류 코드 인덱스 ─────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_landcover_l2_code
    ON landcover (l2_code);
```

### 4.3 중분류 코드 체계 (EGIS lv2_2025y)

| 대분류(l1) | 중분류(l2) | 분류명 | 색상 |
|-----------|-----------|--------|------|
| 1 | 110 | 주거지역 | `#ea580c` |
| 1 | 120 | 공업지역 | `#ea580c` |
| 1 | 130 | 상업지역 | `#ea580c` |
| 1 | 140 | 위락시설지역 | `#ea580c` |
| 1 | 150 | 교통지역 | `#ea580c` |
| 1 | 160 | 공공시설지역 | `#ea580c` |
| 2 | 210 | 논 | `#eab308` |
| 2 | 220 | 밭 | `#eab308` |
| 2 | 230 | 하우스재배지 | `#eab308` |
| 2 | 240 | 과수원 | `#eab308` |
| 2 | 250 | 기타재배지 | `#eab308` |
| 3 | 310 | 활엽수림 | `#22c55e` |
| 3 | 320 | 침엽수림 | `#22c55e` |
| 3 | 330 | 혼효림 | `#22c55e` |
| 4 | 410 | 자연초지 | `#84cc16` |
| 4 | 420 | 인공초지 | `#84cc16` |
| 5 | 510 | 내륙습지 | `#06b6d4` |
| 5 | 520 | 연안습지 | `#06b6d4` |
| 6 | 610 | 자연나지 | `#d97706` |
| 6 | 620 | 인공나지 | `#d97706` |
| 7 | 710 | 내륙수 | `#3b82f6` |
| 7 | 720 | 해양수 | `#3b82f6` |

---

## 5. 구현 계획

### 5.1 작업 흐름 (3단계)

```
[Step 1] 오프라인 수집         [Step 2] ETL 적재          [Step 3] API 전환
land_cover_crawler.py        load_data.py 확장          landcover.py 수정
   │                             │                          │
   ▼                             ▼                          ▼
시도별 GeoJSON 17개 파일      GeoJSON → PostGIS          WFS 프록시 → PostGIS 쿼리
src/data/landcover/          landcover 테이블            ST_Intersects + GeoJSON 변환
```

### 5.2 Step 1: 오프라인 수집 (기존 크롤러 활용)

**파일**: `source_code/src/crawlers/land_cover_crawler.py` (이미 구현됨)

```bash
# 전국 중분류 수집 (17개 시도)
cd /mnt/nvme/Energy-hub/source_code
uv run python src/crawlers/land_cover_crawler.py \
    --layer lv2_2025y \
    --out-dir src/data/landcover
```

- 시도별 bbox 분할 → 페이징 요청 (PAGE_SIZE=5,000)
- 출력: `src/data/landcover/{시도}_lv2_2025y.geojson` × 17개
- 예상 소요: 30분~1시간 (시도별 1.0초 슬립)
- 예상 용량: ~8-15 GB (GeoJSON 원본)

### 5.3 Step 2: ETL 적재 (load_data.py 확장)

**수정 파일**: `source_code/src/ui/backend/app/db/load_data.py`

**추가 함수**: `load_landcover()`

```python
def load_landcover(conn: psycopg2.extensions.connection) -> int:
    """
    landcover GeoJSON → landcover 테이블 적재.
    기존 데이터 TRUNCATE 후 재적재 (idempotent).
    """
    landcover_glob = str(_data / "landcover" / "*_lv2_2025y.geojson")
    files = sorted(glob.glob(landcover_glob))

    # TRUNCATE
    with conn.cursor() as cur:
        cur.execute("TRUNCATE TABLE landcover RESTART IDENTITY CASCADE")
    conn.commit()

    total = 0
    for fpath in files:
        sido = Path(fpath).stem.replace("_lv2_2025y", "")
        with open(fpath, encoding="utf-8") as f:
            data = json.load(f)

        rows = []
        for feat in data.get("features", []):
            geom = feat.get("geometry")
            props = feat.get("properties", {})
            if not geom:
                continue

            l2_code = int(str(props.get("l2_code", 0))[:3] or 0)
            l1_digit = str(l2_code)[:1]
            color = _CODE_COLOR.get(l1_digit, "#9ca3af")

            # GeoJSON geometry → WKT 변환은 ST_GeomFromGeoJSON 사용
            geom_json = json.dumps(geom)

            rows.append((
                geom_json,
                l2_code,
                props.get("l2_name"),
                color,
                props.get("img_date"),    # ISO date string
                props.get("img_name"),
                props.get("gid"),
                sido,
            ))

        # 배치 INSERT
        if rows:
            sql = """
                INSERT INTO landcover (geom, l2_code, l2_name, color,
                                       img_date, img_name, gid, sido)
                VALUES %s
            """
            template = """(
                ST_GeomFromGeoJSON(%s),
                %s, %s, %s,
                %s::DATE, %s, %s, %s
            )"""
            with conn.cursor() as cur:
                execute_values(cur, sql, rows,
                               template=template, page_size=2000)
            conn.commit()
            total += len(rows)

        logger.info(f"  landcover [{sido}]: {len(rows):,}건")

    logger.info(f"landcover 적재 완료: 총 {total:,}건")
    return total
```

**main() 수정**:
```python
def main():
    ...
    # 5. 토지피복 GeoJSON 적재 (신규)
    load_landcover(conn)
    ...
```

**docker-compose.yml 볼륨 추가**:
```yaml
etl:
  volumes:
    - ../data/processed:/data/processed:ro
    - ../data/openinframap/by_sido:/data/openinframap/by_sido:ro
    - ../data/landcover:/data/landcover:ro          # 추가
```

### 5.4 Step 3: API 엔드포인트 전환

**수정 파일**: `source_code/src/ui/backend/app/api/landcover.py`

```python
"""
토지피복 중분류 엔드포인트.
AS-IS: EGIS WFS 실시간 프록시
TO-BE: PostGIS bbox 공간 쿼리
"""
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter(tags=["landcover"])


@router.get("/landcover")
async def get_landcover(
    xmin: float = Query(...),
    ymin: float = Query(...),
    xmax: float = Query(...),
    ymax: float = Query(...),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """
    bbox 내 토지피복 중분류 폴리곤 반환.
    PostGIS GIST 인덱스 활용 → ~50ms 응답.
    """
    try:
        stmt = text("""
            SELECT
                json_build_object(
                    'type', 'FeatureCollection',
                    'features', COALESCE(json_agg(
                        json_build_object(
                            'type', 'Feature',
                            'geometry', ST_AsGeoJSON(geom)::json,
                            'properties', json_build_object(
                                'l2_code', l2_code,
                                'l2_name', l2_name,
                                'l1_code', l1_code,
                                'color',   color
                            )
                        )
                    ), '[]'::json)
                ) AS geojson
            FROM landcover
            WHERE geom && ST_MakeEnvelope(:xmin, :ymin, :xmax, :ymax, 4326)
            LIMIT 10000
        """)

        result = await db.execute(
            stmt,
            {"xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax},
        )
        row = result.fetchone()
        return row.geojson if row else {"type": "FeatureCollection", "features": []}

    except SQLAlchemyError as e:
        logger.error(f"/api/landcover DB 오류: {e}")
        raise HTTPException(status_code=503, detail="토지피복 데이터 조회 실패")
```

### 5.5 ORM 모델 추가 (선택)

**수정 파일**: `source_code/src/ui/backend/app/models.py`

```python
class Landcover(Base):
    """토지피복 중분류 테이블. EGIS lv2_2025y 기반."""
    __tablename__ = "landcover"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    geom = Column(Geometry("MULTIPOLYGON", srid=4326), nullable=False)
    l2_code: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    l2_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    l1_code: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)  # GENERATED
    color: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    img_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    img_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    gid: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    sido: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=True
    )
```

### 5.6 프론트엔드 변경

**변경 없음**. API 응답 포맷(GeoJSON FeatureCollection + `color` 속성)이 동일하므로
`MapView.tsx`의 토지피복 fetch 로직은 그대로 유지.

```
현재:  fetch('/api/landcover?bbox=...') → GeoJSON (from EGIS WFS)
변경후: fetch('/api/landcover?bbox=...') → GeoJSON (from PostGIS)
                  ↑ 동일한 인터페이스
```

---

## 6. 수정 대상 파일 요약

| 파일 | 변경 유형 | 내용 |
|------|----------|------|
| `src/ui/backend/app/db/load_data.py` | **수정** | `load_landcover()` 함수 + `setup_extensions_and_tables`에 DDL 추가 + `main()`에 호출 추가 |
| `src/ui/backend/app/api/landcover.py` | **수정** | WFS 프록시 → PostGIS 쿼리 전환 (httpx 제거, SQLAlchemy 추가) |
| `src/ui/backend/app/models.py` | **수정** | `Landcover` ORM 모델 추가 |
| `src/ui/docker-compose.yml` | **수정** | ETL 볼륨에 `landcover` 디렉토리 마운트 추가 |
| `src/ui/frontend/**` | **변경 없음** | API 인터페이스 동일 |
| `src/crawlers/land_cover_crawler.py` | **변경 없음** | 이미 구현됨 (실행만 하면 됨) |

---

## 7. 성능 비교 예측

| 지표 | AS-IS (WFS 프록시) | TO-BE (PostGIS) |
|------|-------------------|-----------------|
| bbox 쿼리 응답 | 1~5초 | **~50ms** |
| 최대 반환 건수 | 8,000건 (하드코딩) | 10,000건 (LIMIT 조정 가능) |
| 전국 데이터 커버리지 | 요청 시점 실시간 | 전수 보유 |
| 외부 API 의존 | EGIS 서버 필수 | **없음** (독립 운영) |
| 공간 분석 가능 | 불가 | ST_Intersection, ST_Area 등 활용 가능 |
| 네트워크 비용 | 매 이동마다 외부 요청 | 로컬 쿼리만 |

---

## 8. 향후 활용 가능성

PostGIS에 토지피복이 저장되면 아래 분석이 SQL 한 줄로 가능:

```sql
-- 1. 발전소별 토지피복 유형 조인
SELECT f.name, f.capacity_kw, l.l2_name
FROM pv_facility f
JOIN landcover l ON ST_Intersects(f.geom, l.geom)
WHERE f.status = '정상가동';

-- 2. 토지피복 유형별 발전소 밀도
SELECT l.l2_name, COUNT(f.id) AS facility_count,
       SUM(f.capacity_kw) AS total_kw
FROM landcover l
LEFT JOIN pv_facility f ON ST_Intersects(f.geom, l.geom)
GROUP BY l.l2_name
ORDER BY total_kw DESC;

-- 3. 산림지역 내 태양광 발전소 (입지 부적합 후보)
SELECT f.name, f.addr_road, f.capacity_kw
FROM pv_facility f
JOIN landcover l ON ST_Intersects(f.geom, l.geom)
WHERE l.l1_code = 3;  -- 산림지역
```

---

## 9. 구현 일정 (예상)

| 단계 | 작업 | 선행 조건 |
|------|------|----------|
| Step 1 | 전국 크롤링 실행 (`land_cover_crawler.py`) | 없음 |
| Step 2 | `load_data.py` 확장 + DDL 추가 | Step 1 완료 |
| Step 3 | `landcover.py` API 전환 | Step 2 완료 |
| Step 4 | `models.py` ORM 추가 + `docker-compose.yml` 볼륨 | Step 2~3 병행 |
| Step 5 | Docker 재빌드 + ETL 실행 + 검증 | Step 2~4 완료 |
| Step 6 | 프론트엔드 동작 확인 (변경 없이 동일 동작) | Step 5 완료 |

---

## 10. 리스크 및 대응

| 리스크 | 영향 | 대응 |
|--------|------|------|
| 전국 크롤링 시 EGIS 서버 차단 | 수집 불완전 | 시도별 분할 + 슬립 1초 (이미 구현), IP 차단 시 시간차 재시도 |
| GeoJSON 파일 15GB+ 디스크 부족 (nvme) | 수집 실패 | `--out-dir /mnt/iscsi-renewable/landcover_staging` 으로 sdc에 직접 저장 |
| ETL 적재 중 메모리 부족 | OOM | 시도별 파일 순차 처리 (현재 구조) + `page_size=2000` 배치 |
| MultiPolygon ↔ Polygon 혼용 | geometry 타입 오류 | `ST_Multi()` 래핑 또는 `GEOMETRY` 타입 사용 |
| 데이터 갱신 주기 | 2025y 데이터 고정 | 연 1회 크롤러 재실행 → TRUNCATE + 재적재 |

---

## 부록: WFS API 실측 데이터

```
# 2026-03-03 실측
# 서울 소범위 (0.03° × 0.03°)
GET EGIS:lv2_2025y bbox=126.95,37.55,126.98,37.58
  totalFeatures: 1,014
  응답 시간: ~2초

# Feature 예시
{
  "l2_code": 420,
  "l2_name": "인공초지",
  "img_date": "2024-12-30Z",
  "img_name": "항공정사영상",
  "gid": 2161436,
  "geometry": { "type": "MultiPolygon", "coordinates": [...] }
}

# 전남+경남 bbox (2° × 2°)
GET EGIS:lv2_2025y bbox=126.0,34.0,128.0,36.0
  totalFeatures: 2,428,308

# 사용 가능한 토지피복 레이어 (GetCapabilities)
EGIS:lv2_2025y  ← 현재 대상 (중분류 최신)
EGIS:lv2_2024y / 2023y / 2022y
EGIS:lv3_2025y  ← 세분류 (향후 확장 가능)
EGIS:lv3_2024y / 2023y / 2022y
```
