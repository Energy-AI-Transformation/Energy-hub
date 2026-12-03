# Phase 1: 데이터 통합 — 상세 계획

작성일: 2026-03-03
**수정일: 2026-03-03** (실제 인프라 확인 후 전면 수정)
예상 소요: 1주
선행 조건: 없음 (첫 번째 Phase)

---

## 1. 목표

**두 DB를 모두 살린 채로** 통합 대시보드를 구축한다.

- sdb (demand-postgres): 기존 운영 유지
- sdc (pv-data-postgres): 기존 운영 유지 + generator_next 데이터 추가 적재
- **FDW(Foreign Data Wrapper)**로 sdc에서 sdb 데이터를 원격 조회

> **데이터 복사/마이그레이션 없음** — 각 DB는 독립적으로 운영되며, sdc가 FDW를 통해 sdb의 테이블을 읽기 전용으로 접근한다.

---

## 2. 실제 인프라 현황 (2026-03-03 확인)

### 2.1 sdb — demand-postgres

| 항목 | 값 |
|------|-----|
| 컨테이너 | `demand-postgres` |
| 이미지 | `postgres:14` |
| 호스트 포트 | **5433** |
| 볼륨 | `/mnt/iscsi/postgres/demand-postgres` |
| Docker 네트워크 | `weather-pipeline_prefect-new` (172.20.0.2) |
| DB 사용자 | `demand` |
| 상태 | Up 4 weeks (healthy) |

| 테이블 | 행 수 | 설명 |
|--------|--------|------|
| demand_5min | 1,277,421 | 전력수요 5분 단위 |
| demand_weather_1h | 5,725,287 | 기상+수요 1시간 단위 |
| heat_demand | 499,301 | 열수요+기상 1시간 단위 |
| heat_demand_location | 19 | 관측소 좌표 |

### 2.2 sdc — pv-data-postgres

| 항목 | 값 |
|------|-----|
| 컨테이너 | `pv-data-postgres` |
| 이미지 | `postgres:14` |
| 호스트 포트 | **5436** |
| 볼륨 | `/mnt/iscsi-renewable/postgres/pv-data-postgres` |
| Docker 네트워크 | `pv-pipeline-network` (172.26.0.3) |
| DB 사용자 | `pv` |
| 상태 | Up 3 weeks (healthy) |

| 테이블 | 행 수 | 설명 |
|--------|--------|------|
| nambu_generation | 819,432 | 남부발전 PV 발전량 시계열 |
| nambu_plants | 58 | 남부발전 PV 발전소 메타 (좌표 포함) |
| namdong_generation | 810,096 | 남동발전 PV 발전량 시계열 |
| namdong_plants | 23 | 남동발전 PV 발전소 메타 |
| wind_hangyoung | 213,240 | 한경 풍력 발전량 시계열 |
| wind_namdong | 158,520 | 남동 풍력 발전량 시계열 |
| wind_seobu | 73,704 | 서부 풍력 발전량 시계열 |

### 2.3 generator_next 데이터 (파일 시스템, DB 미적재)

| 데이터 | 포맷 | 건수 | 적재 대상 |
|--------|------|------|-----------|
| data.go.kr PV 허가 데이터 | Parquet | 114,840 | sdc에 신규 테이블 |
| OSM 변전소 | GeoJSON | 1,185 | sdc에 신규 테이블 |
| OSM 송배전선 | GeoJSON | 4,685 | sdc에 신규 테이블 |
| RE:Cloud RPS 이용률 | CSV | 228 | sdc에 신규 테이블 |
| 시군구 행정경계 | GeoJSON | 250 | sdc에 신규 테이블 |

### 2.4 네트워크 구조

```
두 DB는 서로 다른 Docker 네트워크에 있지만,
둘 다 호스트 포트가 열려 있으므로 호스트 IP(172.17.0.1 또는 host.docker.internal)로
상호 접근 가능.

  demand-postgres ──[ 172.20.0.0/16 ]──→ host:5433
  pv-data-postgres ──[ 172.26.0.0/16 ]──→ host:5436
                         │
                    host network
                    (둘 다 접근 가능)
```

---

## 3. 사전 준비 — 반드시 확인할 사항

### 3.1 sdb 데이터 수집 현황 확인
- sdb의 demand DB가 현재 실시간 수집 중인 경우, 마이그레이션 중 데이터 누락 방지를 위해 수집기를 일시 중지하거나, 마이그레이션 후 delta sync를 수행해야 한다.

```bash
# 마이그레이션 직전 최신 백업 생성
docker exec demand-postgres pg_dump -U demand -d demand --format=plain --no-owner \
  | gzip > /mnt/iscsi/backup/demand_$(date +%Y%m%d_%H%M%S).sql.gz
```

### 3.2 sdc 디스크 용량 확인

```bash
df -h /mnt/iscsi-renewable
# 현재: 5.1GB 사용 / 92GB 남음
```

**신규 테이블 예상 용량** (generator_next 데이터만, sdb 데이터는 복사 안 함):

| 데이터 | 예상 크기 | 산출 근거 |
|--------|-----------|-----------|
| pv_facility (114,840 rows) | ~30MB | 20 컬럼 × POINT geom |
| substation (1,185 rows) | ~1MB | — |
| power_line (4,685 rows) | ~5MB | LINESTRING geom |
| rps_utilization (228 rows) | <100KB | — |
| admin_boundary (250 polygons) | ~10MB | GeoJSON 732KB → PostGIS + 인덱스 |
| 인덱스 총합 | ~50MB | GIST, GIN, B-tree |
| **합계** | **~100MB** | **sdc 용량의 <0.1% — 안전** |

### 3.3 PostgreSQL 버전 및 확장

```
sdb (demand-postgres): PostgreSQL 14  ← 그대로 유지
sdc (pv-data-postgres): PostgreSQL 14 ← 그대로 유지 (PostGIS 추가 필요)
```

**고려사항**:
- 이전 PRD에서 sdc를 PG 16 + PostGIS로 기술했으나, 실제로는 **PG 14 (vanilla)** — PostGIS가 아직 없음
- PostGIS 확장을 현재 `pv-data-postgres` 컨테이너에 설치하려면 이미지를 `postgis/postgis:14-3.4`로 변경하거나, 별도 컨테이너를 띄워야 함
- **대안**: 기존 `pv-data-postgres`는 건드리지 않고, Energy Hub 전용 **새 컨테이너**(postgis/postgis:16-3.4)를 sdc에 추가
- FDW는 PG 14 ↔ PG 14, PG 14 ↔ PG 16 모두 동작

---

## 4. 단계별 실행 계획

### Step 1: Energy Hub 전용 PostgreSQL 컨테이너 생성

기존 `pv-data-postgres`를 수정하지 않고, 동일한 sdc 볼륨에 **새 DB 컨테이너**를 추가한다.

```yaml
# docker-compose.yml (Energy Hub 전용)
services:
  energy-hub-db:
    image: postgis/postgis:16-3.4
    container_name: energy-hub-db
    restart: unless-stopped
    environment:
      POSTGRES_DB: energy_hub
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    ports:
      - "5437:5432"       # 기존 5432(pv-main), 5433(demand), 5436(pv-data)과 충돌 방지
    volumes:
      - /mnt/iscsi-renewable/postgres/energy-hub-data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d energy_hub"]
      interval: 10s
      timeout: 5s
      retries: 5
    networks:
      - energy-hub-net

networks:
  energy-hub-net:
    driver: bridge
```

```bash
# 디렉토리 생성 + 권한 설정
sudo mkdir -p /mnt/iscsi-renewable/postgres/energy-hub-data
sudo chown 999:999 /mnt/iscsi-renewable/postgres/energy-hub-data
```

**고려사항**:
- 기존 `pv-data-postgres`의 볼륨(`pv-data-postgres/`)과 별도 디렉토리(`energy-hub-data/`)
- 포트 5437로 매핑 (5432, 5433, 5435, 5436 이미 사용 중)
- PostGIS 16-3.4 이미지는 PostGIS + pg_trgm 기본 포함
- `energy-hub-net` 네트워크에 향후 backend, nginx도 연결

### Step 2: FDW로 sdb(demand-postgres) 연결

sdc의 `energy-hub-db`에서 sdb의 테이블을 외래 테이블로 매핑한다.

```sql
-- energy-hub-db (port 5437) 접속
\c energy_hub

-- FDW 확장 활성화
CREATE EXTENSION IF NOT EXISTS postgres_fdw;
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- sdb(demand-postgres) 서버 등록
-- 호스트 IP: Docker 호스트의 IP (host.docker.internal 또는 172.17.0.1)
CREATE SERVER demand_server
    FOREIGN DATA WRAPPER postgres_fdw
    OPTIONS (
        host '172.17.0.1',     -- Docker 호스트 IP (확인 필요)
        port '5433',           -- demand-postgres 호스트 포트
        dbname 'demand'
    );

-- 사용자 매핑 (energy_hub 사용자 → demand DB 사용자)
CREATE USER MAPPING FOR energy_user
    SERVER demand_server
    OPTIONS (
        user 'demand',
        password '<demand_db_password>'
    );

-- 외래 테이블 생성 (sdb의 테이블을 sdc에서 읽기)
IMPORT FOREIGN SCHEMA public
    LIMIT TO (demand_5min, demand_weather_1h, heat_demand, heat_demand_location)
    FROM SERVER demand_server
    INTO public;
-- 또는 개별 정의:
```

**고려사항**:

1. **호스트 IP 확인**:
   ```bash
   # Docker 호스트 IP 확인 (컨테이너 내에서)
   docker exec energy-hub-db ip route | grep default | awk '{print $3}'
   # 보통 172.17.0.1 또는 host.docker.internal
   ```

2. **네트워크 접근성 테스트**:
   ```bash
   # energy-hub-db 컨테이너에서 demand-postgres 접근 가능 확인
   docker exec energy-hub-db pg_isready -h 172.17.0.1 -p 5433
   ```

3. **IMPORT FOREIGN SCHEMA vs 수동 정의**:
   - `IMPORT FOREIGN SCHEMA`: 자동으로 컬럼 매핑 → 편리하지만 컬럼명 변경 불가
   - 수동 `CREATE FOREIGN TABLE`: 컬럼명 변경 가능 (예: `branch` → `station_name`)
   - **권장**: 먼저 IMPORT로 빠르게 연결 확인 후, 필요 시 수동 정의로 전환

4. **FDW 성능 특성**:
   - WHERE 절은 sdb로 push-down됨 (불필요한 전체 스캔 방지)
   - JOIN은 로컬에서 수행 → 대용량 JOIN 시 sdb 전체 테이블을 가져올 수 있음
   - `demand_5min` 최신 1행 조회: 매우 빠름 (인덱스 push-down)
   - `demand_weather_1h` 시계열 범위 조회: WHERE timestamp 조건이 push-down되므로 적절

5. **읽기 전용 제한**: FDW 외래 테이블은 기본적으로 읽기 전용 (sdb 데이터 보호)

### Step 3: FDW로 sdc 기존 테이블(pv-data-postgres) 연결

```sql
-- pv-data-postgres 서버 등록
CREATE SERVER pv_data_server
    FOREIGN DATA WRAPPER postgres_fdw
    OPTIONS (
        host '172.17.0.1',
        port '5436',           -- pv-data-postgres 호스트 포트
        dbname 'pv'
    );

CREATE USER MAPPING FOR energy_user
    SERVER pv_data_server
    OPTIONS (user 'pv', password '<pv_db_password>');

-- PV/Wind 발전량 테이블 매핑
IMPORT FOREIGN SCHEMA public
    LIMIT TO (
        nambu_generation, nambu_plants,
        namdong_generation, namdong_plants,
        wind_hangyoung, wind_namdong, wind_seobu
    )
    FROM SERVER pv_data_server
    INTO public;
```

**고려사항**:
- 기존 pv-data-postgres의 7개 테이블을 FDW로 그대로 조회
- 기존 수집 파이프라인이 계속 pv-data-postgres에 데이터를 쌓으므로 항상 최신
- 향후 `nambu_plants`, `namdong_plants`의 좌표를 지도에 표시할 때 사용

### Step 4: generator_next 데이터용 로컬 테이블 생성

energy-hub-db에 **로컬 테이블**로 generator_next 파일 시스템 데이터를 적재한다.

```sql
-- ① PV 허가 데이터 (data.go.kr 114,840건)
CREATE TABLE pv_facility (
    id              SERIAL PRIMARY KEY,
    name            TEXT,
    addr_road       TEXT,
    addr_jibun      TEXT,
    geom            GEOMETRY(POINT, 4326),       -- 좌표 결측 허용
    has_coord       BOOLEAN GENERATED ALWAYS AS (geom IS NOT NULL) STORED,
    install_type    TEXT,
    status          TEXT NOT NULL,
    capacity_kw     NUMERIC(15, 2),
    voltage         TEXT,
    frequency       TEXT,
    install_year    SMALLINT,
    usage_detail    TEXT,
    install_area_m2 NUMERIC(12, 2),
    permit_date     DATE,
    permit_org      TEXT,
    data_date       DATE,
    source_file     TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_pv_geom ON pv_facility USING GIST(geom) WHERE geom IS NOT NULL;
CREATE INDEX idx_pv_status ON pv_facility(status);
CREATE INDEX idx_pv_name_trgm ON pv_facility USING GIN(name gin_trgm_ops);
CREATE INDEX idx_pv_addr_trgm ON pv_facility USING GIN(addr_road gin_trgm_ops);
CREATE INDEX idx_pv_capacity ON pv_facility(capacity_kw);
CREATE INDEX idx_pv_year ON pv_facility(install_year);

-- ② 변전소 (OSM 1,185건)
CREATE TABLE substation (
    id       SERIAL PRIMARY KEY,
    name     TEXT,
    name_en  TEXT,
    geom     GEOMETRY(POINT, 4326) NOT NULL,
    voltage  TEXT,
    sub_type TEXT,
    frequency TEXT,
    operator TEXT,
    osm_id   BIGINT,
    sido     TEXT
);
CREATE INDEX idx_sub_geom ON substation USING GIST(geom);

-- ③ 송배전선 (OSM 4,685건)
CREATE TABLE power_line (
    id         SERIAL PRIMARY KEY,
    name       TEXT,
    geom       GEOMETRY(LINESTRING, 4326) NOT NULL,
    power_type TEXT,
    voltage    TEXT,
    sido       TEXT
);
CREATE INDEX idx_pl_geom ON power_line USING GIST(geom);

-- ④ RPS 이용률 (228행)
CREATE TABLE rps_utilization (
    id              SERIAL PRIMARY KEY,
    sido_code       VARCHAR(5) NOT NULL,
    sido_name       VARCHAR(20) NOT NULL,
    gugun_code      VARCHAR(10) NOT NULL,
    gugun_name      VARCHAR(20) NOT NULL,
    cnt             INTEGER,
    inst_capa       DOUBLE PRECISION,
    gelec_qty       DOUBLE PRECISION,
    cnt_ratio       DOUBLE PRECISION,
    capa_ratio      DOUBLE PRECISION,
    gelec_diff      DOUBLE PRECISION,
    collected_at    DATE NOT NULL
);
CREATE UNIQUE INDEX idx_rps_gugun_date ON rps_utilization(gugun_code, collected_at);

-- ⑤ 행정경계 (250개 시군구)
CREATE TABLE admin_boundary (
    id              SERIAL PRIMARY KEY,
    sig_cd          VARCHAR(10) NOT NULL UNIQUE,
    sig_kor_nm      VARCHAR(50) NOT NULL,
    sig_eng_nm      VARCHAR(100),
    base_year       VARCHAR(4),
    geom            GEOMETRY(MULTIPOLYGON, 4326) NOT NULL
);
CREATE INDEX idx_ab_geom ON admin_boundary USING GIST(geom);

-- ⑥ 관측소 위치 (19개소 → sdb heat_demand_location 기반)
CREATE TABLE weather_station (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(50) NOT NULL UNIQUE,
    address         VARCHAR(200),
    geom            GEOMETRY(POINT, 4326) NOT NULL,
    station_type    VARCHAR(20) DEFAULT 'heat_demand'
);
CREATE INDEX idx_ws_geom ON weather_station USING GIST(geom);
```

### Step 5: ETL 데이터 적재

기존 `load_data.py`의 로직을 재활용하여 generator_next 데이터를 energy-hub-db에 적재한다.

```bash
# 기존 ETL 스크립트를 energy-hub-db (port 5437)를 바라보도록 환경변수 변경
DB_HOST=localhost DB_PORT=5437 DB_NAME=energy_hub DB_USER=energy_user DB_PASSWORD=<pw> \
    python -m app.db.load_data
```

**추가 적재**: RPS, 행정경계, 관측소 위치
```bash
python etl/load_rps.py          # rps_*.csv → rps_utilization
python etl/load_boundaries.py   # GeoJSON → admin_boundary
python etl/load_stations.py     # heat_demand_location → weather_station (PostGIS POINT)
```

**고려사항**:
- 기존 `load_data.py`는 psycopg2 동기 드라이버 사용 → DB_HOST/PORT만 바꾸면 동작
- 관측소 위치 19건은 직접 INSERT SQL로도 충분 (스크립트 없이 SQL 파일로 처리 가능)
- RPS inst_capa 쉼표 처리: `"4,278"` → `4278.0`

### Step 6: Materialized View 생성

```sql
CREATE MATERIALIZED VIEW mv_sigungu_summary AS
SELECT
    ab.sig_cd,
    ab.sig_kor_nm,
    COUNT(pf.id)                                          AS pv_count,
    COUNT(pf.id) FILTER (WHERE pf.status = '정상가동')     AS pv_active,
    COALESCE(SUM(pf.capacity_kw), 0)                      AS total_capacity_kw,
    rps.cnt                                               AS rps_facility_cnt,
    rps.gelec_qty                                         AS rps_gelec_qty
FROM admin_boundary ab
LEFT JOIN pv_facility pf
    ON ST_Within(pf.geom, ab.geom) AND pf.has_coord = true
LEFT JOIN rps_utilization rps
    ON ab.sig_cd = rps.gugun_code
GROUP BY ab.sig_cd, ab.sig_kor_nm, rps.cnt, rps.gelec_qty;

CREATE UNIQUE INDEX idx_mv_sigungu ON mv_sigungu_summary(sig_cd);
```

### Step 7: FDW 연결 검증

```sql
-- ✅ sdb 외래 테이블 조회 테스트
SELECT COUNT(*) FROM demand_5min;
-- 기대: 1,277,421

SELECT * FROM demand_5min ORDER BY timestamp DESC LIMIT 1;
-- 기대: 최신 5분 수요 데이터

-- ✅ sdc 외래 테이블 조회 테스트
SELECT COUNT(*) FROM nambu_generation;
-- 기대: 819,432

-- ✅ 로컬 테이블 조회
SELECT COUNT(*) FROM pv_facility;
-- 기대: 114,840

-- ✅ 크로스 DB 조인 테스트 (외래+로컬)
-- 가장 가까운 관측소의 최신 기상 데이터와 PV 발전소 조인
SELECT pf.name, ws.name AS station,
       ST_Distance(pf.geom::geography, ws.geom::geography) AS dist_m
FROM pv_facility pf, weather_station ws
WHERE pf.id = 1 AND pf.geom IS NOT NULL
ORDER BY pf.geom <-> ws.geom
LIMIT 1;
```

---

## 5. 최종 데이터 아키텍처

```
┌─ energy-hub-db (PG 16 + PostGIS, port 5437) ──────────────────────┐
│                                                                    │
│  ── 로컬 테이블 (generator_next 데이터) ──                          │
│  pv_facility        114,840행   data.go.kr 허가 데이터              │
│  substation          1,185행    OSM 변전소                          │
│  power_line          4,685행    OSM 송배전선                        │
│  rps_utilization       228행    RE:Cloud RPS 이용률                 │
│  admin_boundary        250행    시군구 경계 폴리곤                   │
│  weather_station        19행    관측소 좌표 (PostGIS POINT)          │
│  mv_sigungu_summary   250행    시군구별 집계 (MV)                   │
│                                                                    │
│  ── FDW 외래 테이블 (sdb, demand-postgres:5433) ──                 │
│  demand_5min       1,277,421행  전력수요 5분 (읽기 전용)             │
│  demand_weather_1h 5,725,287행  기상+수요 1시간 (읽기 전용)          │
│  heat_demand         499,301행  열수요+기상 1시간 (읽기 전용)        │
│  heat_demand_location     19행  관측소 원본 (읽기 전용)              │
│                                                                    │
│  ── FDW 외래 테이블 (sdc, pv-data-postgres:5436) ──                │
│  nambu_generation    819,432행  남부 PV 발전량 (읽기 전용)           │
│  nambu_plants             58행  남부 PV 발전소 메타 (읽기 전용)      │
│  namdong_generation  810,096행  남동 PV 발전량 (읽기 전용)           │
│  namdong_plants           23행  남동 PV 발전소 메타 (읽기 전용)      │
│  wind_hangyoung      213,240행  한경 풍력 발전량 (읽기 전용)         │
│  wind_namdong        158,520행  남동 풍력 발전량 (읽기 전용)         │
│  wind_seobu           73,704행  서부 풍력 발전량 (읽기 전용)         │
│                                                                    │
│  백엔드(FastAPI)는 이 DB 하나만 연결하면 전체 데이터 접근 가능       │
└────────────────────────────────────────────────────────────────────┘
```

---

## 6. 파일 산출물 목록

```
generator_next/
├── etl/                              ← 신규 디렉토리
│   ├── load_pv_facility.py           # parquet → pv_facility (기존 load_data.py 기반)
│   ├── load_infra.py                 # GeoJSON → substation, power_line
│   ├── load_rps.py                   # rps CSV → rps_utilization
│   ├── load_boundaries.py            # GeoJSON → admin_boundary
│   ├── load_stations.sql             # weather_station INSERT 19건
│   ├── setup_fdw.sql                 # FDW 서버 + 사용자 매핑 + 외래 테이블
│   ├── create_views.sql              # Materialized View 생성
│   ├── verify_all.sql                # 전체 검증 쿼리 모음
│   └── schema/
│       └── energy_hub_ddl.sql        # 로컬 테이블 DDL (pv_facility ~ weather_station)
└── ui/
    └── docker-compose.yml            # energy-hub-db 서비스 추가
```

---

## 7. 리스크 및 완화

| 리스크 | 영향도 | 발생 확률 | 완화 방안 |
|--------|--------|-----------|-----------|
| FDW 네트워크 지연 (sdb↔energy-hub-db) | 중간 | 중간 | WHERE push-down 활용, 대용량 JOIN 회피, 캐시 |
| sdb/sdc 컨테이너 다운 시 FDW 쿼리 실패 | 높음 | 낮음 | try/catch + 에러 메시지로 어떤 DB가 다운인지 표시 |
| Docker 호스트 IP 변경 | 낮음 | 낮음 | FDW SERVER OPTIONS 업데이트, 또는 Docker network 공유 |
| RPS gugun_code ↔ boundary sig_cd 불일치 | 중간 | 높음 | 코드 매핑 테이블 수동 보정 |
| Polygon/MultiPolygon 혼재 | 낮음 | 높음 | Shapely로 일괄 MultiPolygon 변환 |
| FDW 외래 테이블에 인덱스 미적용 | 중간 | 확실 | 원본 DB(sdb/sdc)에 인덱스가 있으므로 push-down 시 활용됨 |

---

## 8. 완료 기준

- [ ] energy-hub-db 컨테이너 생성 (PG 16 + PostGIS 3.4, port 5437)
- [ ] PostGIS, pg_trgm, postgres_fdw 확장 활성화
- [ ] FDW: demand-postgres (sdb:5433) 연결 + 4개 외래 테이블 매핑
- [ ] FDW: pv-data-postgres (sdc:5436) 연결 + 7개 외래 테이블 매핑
- [ ] 로컬: pv_facility 114,840행 적재 (generator_next parquet)
- [ ] 로컬: substation 1,185행 + power_line 4,685행 적재 (GeoJSON)
- [ ] 로컬: rps_utilization 228행 적재 (CSV)
- [ ] 로컬: admin_boundary 250개 폴리곤 적재 (GeoJSON)
- [ ] 로컬: weather_station 19개소 PostGIS POINT 삽입
- [ ] mv_sigungu_summary Materialized View 생성 + 리프레시
- [ ] FDW 크로스 DB 조인 테스트 통과
- [ ] 전체 검증 쿼리 (verify_all.sql) 통과
