# PRD — Energy Hub 통합 대시보드 v1.0

작성일: 2026-03-03
작성자: Energy-hub 팀
상위 문서: `plan/overall/PRD_v0.7.md`
상세 계획: `plan_docs/docs_planner/` (Phase별 상세 문서)

### 관련 문서

| 문서 | 경로 | 내용 |
|------|------|------|
| Phase 개요 | `docs_planner/00_overview.md` | Phase 간 의존성, 결정 사항 |
| Phase 1 상세 | `docs_planner/phase1_data_integration.md` | DB 통합, 마이그레이션, ETL |
| Phase 2 상세 | `docs_planner/phase2_backend_api.md` | FastAPI 엔드포인트 확장 |
| Phase 3 상세 | `docs_planner/phase3_frontend_ui.md` | React + MapLibre 대시보드 |
| Phase 4 상세 | `docs_planner/phase4_security_deploy.md` | Nginx, TLS, 보안, 배포 |
| Phase 5 상세 | `docs_planner/phase5_enhancement.md` | WebSocket, 고도화 |

---

## 1. 제품 개요

### 1.1 배경

현재 Energy-hub 프로젝트는 두 개의 독립된 데이터 시스템이 운영 중이다:

| 구분 | 마운트 | 디바이스 | DB 엔진 | 용도 |
|------|--------|----------|---------|------|
| 수요·기상 DB | `/mnt/iscsi` | `/dev/sdb` (98GB, 3% 사용) | PostgreSQL 14.20 | 전력수요(5분), 기상관측(1시간), 열수요 |
| 재생에너지 DB | `/mnt/iscsi-renewable` | `/dev/sdc` (98GB, 6% 사용) | PostgreSQL 16 + PostGIS 3.4 | PV 발전소, 변전소, 송배전선 |

이 두 시스템의 데이터를 통합하여, **PV(태양광)·Wind(풍력)·Demand(전력수요)·기상 데이터**를 지도 기반으로 직관적으로 시각화하는 통합 대시보드를 구축한다.

### 1.2 목적

- 분산된 에너지 데이터를 단일 지도 UI에서 통합 조회
- 시·공간 기반의 직관적 데이터 탐색 (변수 선택 → 시간 선택 → 지도 렌더링)
- 보안이 확보된 프로덕션 배포 환경 구성 (Nginx 리버스 프록시)
- 향후 WebSocket 실시간 스트리밍으로 확장 가능한 아키텍처

### 1.3 사용자

- **1차 사용자**: 내부 에너지 분석가 (데이터 조회·비교·추세 분석)
- **2차 사용자**: 관리자 (시스템 모니터링, 데이터 품질 확인)

---

## 2. 현황 분석

### 2.1 기존 데이터 현황

#### A. 수요·기상 DB (`/mnt/iscsi` — sdb)

**DB명**: `demand` / **사용자**: `demand` / **엔진**: PostgreSQL 14.20

| 테이블 | 행 수 | 주기 | 주요 컬럼 |
|--------|--------|------|-----------|
| `demand_5min` | 1,269,828 | 5분 | timestamp, current_demand(MW), current_supply(MW), supply_capacity, supply_reserve, reserve_rate(%), operation_reserve, is_holiday, day_type |
| `demand_weather_1h` | 5,685,761 | 1시간 | timestamp, station_name, temperature, humidity, demand_avg, is_holiday, day_type |
| `heat_demand` | 499,302 | 1시간 | timestamp, branch, wind_direction, wind_speed, rain_daily, rain_1h, humidity, temperature_chill, temperature, heat_demand |
| `heat_demand_location` | 19 | 참조 | name, address, latitude, longitude |
| `mv_hourly_national` | — | 집계 | timestamp, avg_temp, avg_humidity, avg_demand, day_type |
| `mv_latest_weather` | — | 최신값 | station_name, temperature, humidity, demand_avg |

**관측 지점 (19개소)**:
강남, 고양, 광교, 광주전남, 김해, 대구, 동탄, 분당, 삼송, 세종, 수원, 양산, 용인, 중앙, 청주, 파주, 판교, 평택, 화성

#### B. 재생에너지 DB (`/mnt/iscsi-renewable` — sdc)

**DB명**: `pv` / **사용자**: `pv` / **엔진**: PostgreSQL 14 / **컨테이너**: `pv-data-postgres` (port 5436)

| 테이블 | 행 수 | 주요 컬럼 |
|--------|--------|-----------|
| `nambu_generation` | 819,432 | datetime, plant_name, generation, daily_total/avg/max/min |
| `nambu_plants` | 58 | plant_name, address, capacity, latitude, longitude |
| `namdong_generation` | 810,096 | datetime, plant_name, generation |
| `namdong_plants` | 23 | plant_name, base_name, latitude, longitude |
| `wind_hangyoung` | 213,240 | timestamp, plant_name, generation(kWh) |
| `wind_namdong` | 158,520 | timestamp, plant_name, generation(kWh) |
| `wind_seobu` | 73,704 | timestamp, plant_name, generation(kWh) |

#### C. generator_next 수집 데이터 (파일 시스템)

| 소스 | 포맷 | 크기 | 비고 |
|------|------|------|------|
| data.go.kr PV CSV | CSV × 99개 | ~50MB | 시군구별 태양광 허가 데이터 |
| 전처리 결과 | Parquet | 3.4MB | pv_facility_processed.parquet |
| OSM 인프라 | GeoJSON × 48개 | ~20MB | 16개 시도 × (변전소 + 송배전선 + 발전소) |
| RE:Cloud RPS | CSV | — | 시군구별 이용률·설비용량·발전량 |
| 행정경계 | GeoJSON | 732KB | 시군구 경계 (2018) |

### 2.2 데이터 규격 불일치 문제

**핵심 이슈**: generator_next에서 수집한 GeoJSON/CSV/Parquet 데이터는 현재 sdc DB의 테이블 스키마와 직접 호환되지 않는다.

| 데이터 | 현재 포맷 | sdc DB 스키마 | 불일치 사항 |
|--------|-----------|---------------|-------------|
| OSM 발전소 (plants_*.geojson) | GeoJSON Feature (다양한 속성) | `pv_facility` 테이블 | 컬럼 구조 완전히 상이 — OSM 속성(tags, output, source 등) vs 허가 데이터 속성(permit_date, capacity_kw 등) |
| RPS 이용률 | CSV (시군구 집계) | 대응 테이블 없음 | 시군구 단위 집계 ↔ 개별 발전소 단위: 집계 수준 불일치 |
| 행정경계 | GeoJSON (MultiPolygon) | 대응 테이블 없음 | 경계 폴리곤용 테이블 자체 부재 |
| 수요·기상 | sdb DB 테이블 | sdc에 없음 | 별도 DB 인스턴스, 스키마 구조 상이 |

**해결 방향**: sdc에 신규 테이블을 추가 설계하여 각 데이터를 적절한 스키마로 적재한다 (섹션 4 참조).

---

## 3. 제품 요구사항

### 3.1 기능 요구사항 (FR)

| ID | 우선순위 | 기능 | 설명 |
|----|----------|------|------|
| FR-01 | P0 | 통합 지도 뷰 | MapLibre GL JS 기반 전국 지도에 PV·Wind·Demand·기상 데이터를 레이어로 표시 |
| FR-02 | P0 | 변수 선택기 | 드롭다운으로 표시 변수 전환 (PV 발전량, Wind 풍속, Demand 전력수요, 기온, 습도 등) |
| FR-03 | P0 | 시간 선택기 | 날짜·시간 선택 UI (DateTimePicker), 최소 단위: 1시간 |
| FR-04 | P0 | 집계 모드 토글 | "현재값" vs "오늘 누적" 라디오 버튼 전환 |
| FR-05 | P0 | 지도 마커 히트맵 | 선택 변수·시간에 따라 마커/영역의 색상 그라데이션 (범례 표시) |
| FR-06 | P1 | 사이트 상세 패널 | 지도 마커 클릭 시 우측 패널에 상세 정보 표시 (이름, ID, 좌표, 현재 PV/Wind/Demand 값) |
| FR-07 | P1 | 미니 시계열 차트 | 상세 패널 내 선택 지점의 최근 24시간 시계열 라인 차트 |
| FR-08 | P1 | 기상 정보 표시 | 상세 패널 하단에 해당 지점의 기상 데이터 (기온, 풍속, 습도, 강수량) |
| FR-09 | P1 | 행정경계 오버레이 | 시군구 경계 GeoJSON을 지도에 폴리곤 레이어로 표시 |
| FR-10 | P1 | 클러스터링 | 줌 레벨에 따른 마커 클러스터링 (줌 아웃: 시군구 집계 / 줌 인: 개별 마커) |
| FR-11 | P2 | 자동 새로고침 | HTTP 폴링 방식으로 N분 간격 데이터 갱신 (향후 WebSocket 전환 대비) |
| FR-12 | P2 | 레이어 토글 | 변전소, 송배전선, 행정경계 등 보조 레이어 ON/OFF |
| FR-13 | P2 | 다변수 비교 | 두 변수를 동시에 split-view로 비교 |

### 3.2 비기능 요구사항 (NFR)

| ID | 항목 | 요구사항 |
|----|------|----------|
| NFR-01 | 보안 | Nginx 리버스 프록시 경유, 직접 백엔드/DB 포트 노출 금지 |
| NFR-02 | 보안 | HTTPS/TLS 적용 (Let's Encrypt 또는 자체 인증서) |
| NFR-03 | 보안 | API Rate Limiting (Nginx `limit_req_zone`) |
| NFR-04 | 보안 | CORS 정책 — 허용 오리진 화이트리스트만 |
| NFR-05 | 보안 | DB 크레덴셜 환경변수 관리 (docker secret 또는 .env, 절대 하드코딩 금지) |
| NFR-06 | 성능 | 지도 초기 로드 < 3초 (타일 + 초기 데이터) |
| NFR-07 | 성능 | API 응답시간 < 500ms (P95, 단일 변수·시간 조회) |
| NFR-08 | 확장성 | HTTP 폴링 → WebSocket 전환 시 API 인터페이스 변경 최소화 |
| NFR-09 | 가용성 | Docker Compose 기반 서비스 자동 재시작 (`restart: unless-stopped`) |
| NFR-10 | 데이터 | PostgreSQL 데이터 영속성 — iSCSI 볼륨 직접 마운트 |

---

## 4. 데이터 아키텍처

### 4.1 통합 DB 설계 — FDW(Foreign Data Wrapper) 방식

**전략**: 기존 DB(sdb, sdc)는 그대로 운영하고, 신규 `energy-hub-db` (PG 16 + PostGIS) 컨테이너를 추가. FDW로 기존 DB를 원격 조회하며, generator_next 데이터만 로컬 테이블로 적재.

```
energy-hub-db (PG 16 + PostGIS, port 5437, /mnt/iscsi-renewable)
├── 로컬 테이블: pv_facility, substation, power_line,
│                rps_utilization, admin_boundary, weather_station
├── FDW → demand-postgres (sdb:5433): demand_5min, demand_weather_1h, heat_demand 등
└── FDW → pv-data-postgres (sdc:5436): nambu_*, namdong_*, wind_* 등
```

> 백엔드(FastAPI)는 energy-hub-db **하나만 연결**하면 3개 DB의 전체 데이터를 투명하게 조회 가능.

#### 4.1.1 FDW 외래 테이블 (읽기 전용, 데이터 복사 없음)

```
sdb 경유: demand_5min, demand_weather_1h, heat_demand, heat_demand_location
sdc 경유: nambu_generation, nambu_plants, namdong_generation, namdong_plants,
          wind_hangyoung, wind_namdong, wind_seobu
```

#### 4.1.2 신규 테이블 설계

```sql
-- ① 전력수요 (5분 단위, sdb에서 마이그레이션)
CREATE TABLE demand_5min (
    id              SERIAL PRIMARY KEY,
    timestamp       TIMESTAMPTZ NOT NULL,
    current_demand  DOUBLE PRECISION,       -- 현재수요(MW)
    current_supply  DOUBLE PRECISION,       -- 현재공급(MW)
    supply_capacity DOUBLE PRECISION,       -- 공급가능용량(MW)
    supply_reserve  DOUBLE PRECISION,       -- 공급예비력(MW)
    reserve_rate    DOUBLE PRECISION,       -- 공급예비율(%)
    operation_reserve DOUBLE PRECISION,     -- 운영예비력(MW)
    is_holiday      BOOLEAN,
    day_type        SMALLINT DEFAULT 0,     -- 0=평일, 1=주말, 2=공휴일
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE UNIQUE INDEX idx_demand_5min_ts ON demand_5min(timestamp);

-- ② 기상·수요 결합 (1시간 단위, sdb에서 마이그레이션)
CREATE TABLE weather_station_1h (
    id              SERIAL PRIMARY KEY,
    timestamp       TIMESTAMPTZ NOT NULL,
    station_name    VARCHAR(50) NOT NULL,
    temperature     DOUBLE PRECISION,       -- 기온(℃)
    humidity        DOUBLE PRECISION,       -- 습도(%)
    demand_avg      DOUBLE PRECISION,       -- 평균수요(MW)
    is_holiday      BOOLEAN,
    day_type        SMALLINT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_weather_1h_ts ON weather_station_1h(timestamp);
CREATE INDEX idx_weather_1h_station ON weather_station_1h(station_name, timestamp DESC);

-- ③ 관측소 위치 (좌표 포함, PostGIS POINT)
CREATE TABLE weather_station (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(50) NOT NULL UNIQUE,
    address         VARCHAR(200),
    geom            GEOMETRY(POINT, 4326) NOT NULL,
    station_type    VARCHAR(20) DEFAULT 'heat_demand'  -- 추후 기상청 등 구분
);
CREATE INDEX idx_weather_station_geom ON weather_station USING GIST(geom);

-- ④ 열수요 (1시간 단위, sdb에서 마이그레이션)
CREATE TABLE heat_demand (
    id              SERIAL PRIMARY KEY,
    timestamp       TIMESTAMPTZ NOT NULL,
    station_name    VARCHAR(50) NOT NULL,   -- weather_station.name FK
    wind_direction  DOUBLE PRECISION,
    wind_speed      DOUBLE PRECISION,       -- 풍속(m/s) → Wind 레이어 소스
    rain_daily      DOUBLE PRECISION,
    rain_1h         DOUBLE PRECISION,
    humidity        DOUBLE PRECISION,
    temperature_chill DOUBLE PRECISION,
    temperature     DOUBLE PRECISION,
    heat_demand     DOUBLE PRECISION NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_heat_demand_ts ON heat_demand(timestamp);
CREATE INDEX idx_heat_demand_station ON heat_demand(station_name, timestamp DESC);

-- ⑤ RPS 이용률 (시군구 단위 집계)
CREATE TABLE rps_utilization (
    id              SERIAL PRIMARY KEY,
    sido_code       VARCHAR(5) NOT NULL,
    sido_name       VARCHAR(20) NOT NULL,
    gugun_code      VARCHAR(10) NOT NULL,
    gugun_name      VARCHAR(20) NOT NULL,
    cnt             INTEGER,                -- 설비 수
    inst_capa       DOUBLE PRECISION,       -- 설비용량(kW)
    gelec_qty       DOUBLE PRECISION,       -- 발전량
    cnt_ratio       DOUBLE PRECISION,       -- 설비수 비율(%)
    capa_ratio      DOUBLE PRECISION,       -- 용량 비율(%)
    gelec_diff      DOUBLE PRECISION,       -- 발전량 차이
    collected_at    DATE NOT NULL           -- 수집 시점
);
CREATE UNIQUE INDEX idx_rps_gugun ON rps_utilization(gugun_code, collected_at);

-- ⑥ 행정경계 (시군구 폴리곤)
CREATE TABLE admin_boundary (
    id              SERIAL PRIMARY KEY,
    sig_cd          VARCHAR(10) NOT NULL UNIQUE,  -- 시군구 코드
    sig_kor_nm      VARCHAR(50) NOT NULL,         -- 시군구 한글명
    sig_eng_nm      VARCHAR(100),                 -- 시군구 영문명
    geom            GEOMETRY(MULTIPOLYGON, 4326) NOT NULL
);
CREATE INDEX idx_admin_boundary_geom ON admin_boundary USING GIST(geom);

-- ⑦ Materialized View — 시군구별 최신 집계
CREATE MATERIALIZED VIEW mv_sigungu_summary AS
SELECT
    ab.sig_cd,
    ab.sig_kor_nm,
    COUNT(pf.id) AS pv_count,
    COALESCE(SUM(pf.capacity_kw), 0) AS total_capacity_kw,
    rps.gelec_qty AS rps_gelec_qty,
    rps.cnt_ratio AS rps_cnt_ratio
FROM admin_boundary ab
LEFT JOIN pv_facility pf
    ON ST_Within(pf.geom, ab.geom) AND pf.has_coord = true
LEFT JOIN rps_utilization rps
    ON ab.sig_cd = rps.gugun_code
GROUP BY ab.sig_cd, ab.sig_kor_nm, rps.gelec_qty, rps.cnt_ratio;

CREATE UNIQUE INDEX idx_mv_sigungu ON mv_sigungu_summary(sig_cd);
```

### 4.2 데이터 마이그레이션 계획

```
┌─────────────────────┐         ┌──────────────────────────────┐
│  sdb (/mnt/iscsi)   │         │  sdc (/mnt/iscsi-renewable)  │
│  demand DB (PG 14)  │  ETL    │  energy_hub DB (PG 16)       │
│                     │ ──────> │                              │
│  demand_5min        │  pg_dump│  demand_5min                 │
│  demand_weather_1h  │  + load │  weather_station_1h          │
│  heat_demand        │         │  heat_demand                 │
│  heat_demand_location│        │  weather_station (PostGIS)   │
└─────────────────────┘         │                              │
                                │  + 기존 유지:                 │
┌─────────────────────┐         │  pv_facility                 │
│  generator_next/    │  ETL    │  substation                  │
│  source/            │ ──────> │  power_line                  │
│                     │  Python │                              │
│  recloud/rps_*.csv  │  Script │  + 신규:                      │
│  boundaries/*.geojson│        │  rps_utilization             │
└─────────────────────┘         │  admin_boundary              │
                                └──────────────────────────────┘
```

#### 마이그레이션 단계

| 단계 | 작업 | 도구 | 비고 |
|------|------|------|------|
| M-1 | sdc에 `energy_hub` DB 생성, PostGIS 확장 활성화 | `psql` | 기존 `pv_profile` 테이블은 새 DB로 덤프 후 복원, 또는 DB 리네임 |
| M-2 | sdb `demand_5min` → sdc `demand_5min` | `pg_dump -t demand_5min` + `psql` | timestamp → timestamptz 변환 필요 |
| M-3 | sdb `demand_weather_1h` → sdc `weather_station_1h` | `pg_dump` + 컬럼명 매핑 | station_name 유지 |
| M-4 | sdb `heat_demand` → sdc `heat_demand` | `pg_dump` + 컬럼명 매핑 | branch → station_name |
| M-5 | sdb `heat_demand_location` → sdc `weather_station` | Python ETL | lat/lng → PostGIS POINT 변환 |
| M-6 | `rps_*.csv` → sdc `rps_utilization` | Python (Polars) | inst_capa 쉼표 제거, 타입 변환 |
| M-7 | `sigungu_2018_simple.geojson` → sdc `admin_boundary` | Python (ogr2ogr 또는 GeoAlchemy2) | MultiPolygon 그대로 적재 |
| M-8 | Materialized View 생성 및 리프레시 | `psql` | `REFRESH MATERIALIZED VIEW CONCURRENTLY` |

---

## 5. UI 설계

### 5.1 화면 레이아웃
```
┌─────────────────────────────────────────────────────────────────────────────────┐
│  ■ Energy Hub                                                    ⟳ 5분 자동갱신 │
├─────────────────────────────────────────────────────────────────────────────────┤
│  변수: [PV 발전량 ▼]  시간: [2026-03-03  12:00 ▼]                              │
│  집계: (●) 현재값  (○) 오늘 누적  (○) 최근 24h 평균                             │
│  범례: ■ 낮음 ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ ■ 높음    [레이어 ☰]              │
├────────────────────────────────────────────┬────────────────────────────────────┤
│                                            │                                    │
│              지 도 영 역                     │    📍 선택된 사이트 상세             │
│                                            │                                    │
│    ┌──┐  ┌──┐                              │    이름: 화성 태양광 #1024           │
│    │●●│  │● │    ← 클러스터 (줌 아웃)       │    ID: PVF-1024                    │
│    └──┘  └──┘                              │    좌표: 37.2185°N, 127.0768°E     │
│         ● ●                                │    상태: 정상가동                    │
│       ●       ← 개별 마커 (줌 인)           │                                    │
│    ●     ●                                 │    ── 현재 요약 ──────────────────  │
│                                            │    PV: 245 kW  Wind: 3.2 m/s      │
│    ┈┈┈ 행정경계 (시군구)                    │    Demand: 52,340 MW               │
│    ── 송배전선                              │                                    │
│    ◆ 변전소                                 │    ── 시계열 (최근 24h) ──────────  │
│                                            │    ┌─────────────────────────────┐  │
│    [+][-] 줌 컨트롤                         │    │  📈 ~~~~~~~~~~~~            │  │
│    🗺️ 레이어 패널                           │    │     (선택 변수 차트)          │  │
│                                            │    └─────────────────────────────┘  │
│                                            │                                    │
│                                            │    ── 기상 (가장 가까운 관측소) ──  │
│                                            │    관측소: 화성 (2.3km)             │
│                                            │    기온: 12.5℃  습도: 45%          │
│                                            │    풍속: 3.2m/s  풍향: SW          │
│                                            │    강수: 0mm                       │
├────────────────────────────────────────────┴────────────────────────────────────┤
│  하단 바: 전국 현재 수요 52,340MW | 공급예비율 12.3% | 최종 갱신: 12:05:00       │
└─────────────────────────────────────────────────────────────────────────────────┘
```

### 5.2 컴포넌트 상세

#### 5.2.1 상단 컨트롤 바

| 요소 | 타입 | 동작 |
|------|------|------|
| 변수 선택 | `<Select>` 드롭다운 | PV 발전량, PV 설비용량, Wind 풍속, Demand 전력수요, 기온, 습도, RPS 이용률 |
| 시간 선택 | `<DateTimePicker>` | 날짜 + 시간(1시간 단위), 기본값: 현재 시각 라운드다운 |
| 집계 모드 | `<RadioGroup>` | 현재값 / 오늘 누적 / 최근 24h 평균 |
| 범례 | `<GradientBar>` | 선택된 변수의 min~max 컬러 매핑 (동적 업데이트) |
| 레이어 토글 | `<Popover>` 메뉴 | 행정경계, 변전소, 송배전선, 히트맵/마커 전환 |

#### 5.2.2 지도 영역 (좌측 60%)

| 기능 | 설명 |
|------|------|
| 베이스맵 | OpenStreetMap / CartoDB 타일 (밝은 테마 기본) |
| 마커 렌더링 | 변수 값에 따른 컬러 원(circle) — 색상: 파랑(낮음) → 빨강(높음) |
| 클러스터링 | zoom < 10: 시군구 단위 원형 집계 (원 크기 = 데이터 수, 색상 = 평균값) |
| 줌 전환 | zoom ≥ 10: 개별 마커 표시 |
| 행정경계 | 시군구 폴리곤 (투명 채우기 + 실선 경계), 코로플레스 모드 지원 |
| 인프라 레이어 | 변전소(◆) + 송배전선(─) 토글 가능 |
| 관측소 마커 | 기상 관측소 19개소 전용 마커 (▲), 클릭 시 기상 팝업 |
| 인터랙션 | 마커 클릭 → 우측 패널 업데이트, 마커 호버 → 미니 툴팁 |

#### 5.2.3 상세 패널 (우측 40%)

| 섹션 | 데이터 소스 | 표시 내용 |
|------|-------------|-----------|
| 사이트 메타 | `pv_facility` / `weather_station` | 이름, ID, 좌표, 상태, 설비용량 |
| 현재 요약 | 각 테이블 최신 행 | PV(kW), Wind(m/s), Demand(MW) — 해당 지점 또는 최근접 관측소 |
| 시계열 차트 | `weather_station_1h` / `demand_5min` | 최근 24h 라인 차트 (선택 변수), 라이브러리: Chart.js 또는 Recharts |
| 기상 정보 | `heat_demand` + `weather_station` | 가장 가까운 관측소 데이터, 거리 표시 (PostGIS ST_Distance) |

#### 5.2.4 하단 상태 바

| 요소 | 데이터 소스 | 갱신 주기 |
|------|-------------|-----------|
| 전국 현재 수요 | `demand_5min` (최신 행) | 5분 |
| 공급예비율 | `demand_5min.reserve_rate` | 5분 |
| 최종 갱신 시각 | 클라이언트 타임스탬프 | 매 폴링 시 |

### 5.3 변수별 지도 렌더링 사양

| 변수 | 데이터 소스 | 공간 단위 | 컬러 스케일 | 단위 |
|------|-------------|-----------|-------------|------|
| PV 발전량 | `rps_utilization.gelec_qty` | 시군구 (코로플레스) | Viridis | kWh |
| PV 설비용량 | `pv_facility.capacity_kw` | 개별 마커 | YlOrRd | kW |
| Wind 풍속 | `heat_demand.wind_speed` | 관측소 보간 | Blues | m/s |
| Demand 전력수요 | `demand_5min.current_demand` | 전국 단일값 (하단 바) | — | MW |
| 기온 | `weather_station_1h.temperature` | 관측소 보간 | RdBu (반전) | ℃ |
| 습도 | `weather_station_1h.humidity` | 관측소 보간 | GnBu | % |
| RPS 이용률 | `rps_utilization.cnt_ratio` | 시군구 (코로플레스) | Plasma | % |

> **"보간"**: 19개 관측소 포인트 데이터를 IDW(Inverse Distance Weighting) 또는 Voronoi 분할로 면적 렌더링. Phase 1에서는 관측소 마커 + 반경 원(radius circle)으로 간소화.

---

## 6. 시스템 아키텍처

### 6.1 배포 구성도

```
                    ┌──────────────────────────────┐
                    │          Client (Browser)      │
                    │   React + MapLibre GL JS       │
                    └──────────┬───────────────────┘
                               │ HTTPS (443)
                    ┌──────────▼───────────────────┐
                    │        Nginx                   │
                    │   리버스 프록시 + TLS 종단      │
                    │   Rate Limiting                │
                    │   Static File Serving          │
                    │   ┌───────────────────────┐   │
                    │   │ / → React SPA (빌드)   │   │
                    │   │ /api/* → FastAPI:8000  │   │
                    │   │ /ws/* → (향후 WS 프록시)│   │
                    │   └───────────────────────┘   │
                    └──────────┬───────────────────┘
                               │ HTTP (내부망)
                    ┌──────────▼───────────────────┐
                    │     FastAPI Backend (:8000)    │
                    │   SQLAlchemy 2.0 + AsyncPG    │
                    │   GeoAlchemy2 (PostGIS)        │
                    │   Pydantic v2 직렬화           │
                    └──────────┬───────────────────┘
                               │ postgresql (5432)
              ┌────────────────▼─────────────────────┐
              │   PostgreSQL 16 + PostGIS 3.4         │
              │   DB: energy_hub                      │
              │   Volume: /mnt/iscsi-renewable/       │
              │           postgres/energy-hub-data/   │
              │                                       │
              │   기존: pv_facility, substation,       │
              │         power_line                     │
              │   신규: demand_5min, weather_station_1h│
              │         weather_station, heat_demand,  │
              │         rps_utilization,               │
              │         admin_boundary                 │
              └───────────────────────────────────────┘
```

### 6.2 Docker Compose 서비스 구성

| 서비스 | 이미지 | 포트 | 볼륨 | 비고 |
|--------|--------|------|------|------|
| `nginx` | `nginx:1.25-alpine` | 80, 443 → Host | `./nginx/nginx.conf`, `./nginx/certs/`, 프론트엔드 빌드 결과 | TLS 종단, 리버스 프록시 |
| `db` | `postgis/postgis:16-3.4` | 5432 (내부만) | `/mnt/iscsi-renewable/postgres/energy-hub-data` | 외부 포트 바인딩 제거 |
| `etl` | 커스텀 Python | — | source/ 디렉토리 | 원샷 실행 후 종료 |
| `backend` | 커스텀 Python (FastAPI) | 8000 (내부만) | 소스코드 | Nginx에서만 접근 |
| `frontend` | `node:20-alpine` (빌드만) | — | 빌드 결과를 Nginx에 전달 | 프로덕션: Vite 빌드 → 정적 파일 |

### 6.3 Nginx 설정 핵심

```nginx
# /etc/nginx/conf.d/energy-hub.conf (프로덕션 설정)

upstream api_backend {
    server backend:8000;
}

# Rate Limiting
limit_req_zone $binary_remote_addr zone=api:10m rate=30r/s;
limit_req_zone $binary_remote_addr zone=general:10m rate=10r/s;

server {
    listen 80;
    server_name _;
    return 301 https://$host$request_uri;   # HTTP → HTTPS 리다이렉트
}

server {
    listen 443 ssl http2;
    server_name energy-hub.local;           # 실제 도메인으로 교체

    # TLS
    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         HIGH:!aNULL:!MD5;

    # 보안 헤더
    add_header X-Frame-Options DENY;
    add_header X-Content-Type-Options nosniff;
    add_header X-XSS-Protection "1; mode=block";
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains";
    add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://*.tile.openstreetmap.org;";

    # React SPA (프론트엔드 정적 파일)
    location / {
        root /usr/share/nginx/html;
        try_files $uri $uri/ /index.html;
        limit_req zone=general burst=20 nodelay;
    }

    # API 프록시
    location /api/ {
        proxy_pass http://api_backend/api/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        limit_req zone=api burst=50 nodelay;

        # CORS
        add_header Access-Control-Allow-Origin "https://energy-hub.local";
        add_header Access-Control-Allow-Methods "GET, POST, OPTIONS";
        add_header Access-Control-Allow-Headers "Content-Type, Authorization";
    }

    # WebSocket 프록시 (향후 활성화)
    # location /ws/ {
    #     proxy_pass http://api_backend/ws/;
    #     proxy_http_version 1.1;
    #     proxy_set_header Upgrade $websocket_upgrade;
    #     proxy_set_header Connection "upgrade";
    # }

    # 맵 타일 캐시 프록시 (선택)
    location /tiles/ {
        proxy_pass https://tile.openstreetmap.org/;
        proxy_cache_valid 200 7d;
        proxy_cache tiles_cache;
    }
}
```

---

## 7. API 설계

### 7.1 엔드포인트 목록

| Method | Path | 설명 | Query 파라미터 |
|--------|------|------|----------------|
| GET | `/api/v1/map/points` | 지도 마커 데이터 (변수·시간별) | `variable`, `timestamp`, `agg_mode`, `bbox`, `zoom` |
| GET | `/api/v1/map/choropleth` | 시군구 코로플레스 데이터 | `variable`, `timestamp`, `agg_mode` |
| GET | `/api/v1/map/layers/infra` | 변전소 + 송배전선 GeoJSON | `bbox`, `types[]` |
| GET | `/api/v1/map/layers/boundary` | 행정경계 GeoJSON | `bbox` |
| GET | `/api/v1/site/{id}` | 사이트 상세 정보 | — |
| GET | `/api/v1/site/{id}/timeseries` | 시계열 데이터 (최근 24h) | `variable`, `from`, `to` |
| GET | `/api/v1/site/{id}/weather` | 최근접 관측소 기상 데이터 | — |
| GET | `/api/v1/demand/current` | 현재 전력수요 (하단 바용) | — |
| GET | `/api/v1/demand/timeseries` | 전국 수요 시계열 | `from`, `to` |
| GET | `/api/v1/weather/stations` | 관측소 목록 + 최신 기상 | — |
| GET | `/api/v1/stats/summary` | 전체 통계 요약 | — |

### 7.2 주요 API 응답 스키마

```jsonc
// GET /api/v1/map/points?variable=pv_capacity&timestamp=2026-03-03T12:00&agg_mode=current&zoom=8
{
  "type": "FeatureCollection",
  "variable": "pv_capacity",
  "timestamp": "2026-03-03T12:00:00+09:00",
  "agg_mode": "current",
  "features": [
    {
      "type": "Feature",
      "geometry": { "type": "Point", "coordinates": [127.0768, 37.2185] },
      "properties": {
        "id": 1024,
        "name": "화성 태양광 #1024",
        "value": 245.5,         // 선택 변수의 값
        "unit": "kW",
        "status": "정상가동",
        "cluster_count": null    // zoom >= 10이면 null, 미만이면 클러스터 수
      }
    }
  ],
  "legend": {
    "min": 0,
    "max": 999,
    "unit": "kW",
    "palette": "YlOrRd"
  }
}

// GET /api/v1/site/1024/timeseries?variable=pv_capacity&from=2026-03-02T12:00&to=2026-03-03T12:00
{
  "site_id": 1024,
  "variable": "pv_capacity",
  "unit": "kW",
  "data": [
    { "timestamp": "2026-03-02T12:00:00+09:00", "value": 230.1 },
    { "timestamp": "2026-03-02T13:00:00+09:00", "value": 245.5 }
    // ...
  ]
}

// GET /api/v1/demand/current
{
  "timestamp": "2026-03-03T12:05:00+09:00",
  "current_demand": 52340.5,
  "current_supply": 58120.3,
  "supply_capacity": 65000.0,
  "reserve_rate": 12.3,
  "operation_reserve": 5879.7
}
```

### 7.3 HTTP 폴링 → WebSocket 전환 전략

**Phase 1 (현재)**: HTTP 폴링
```
Client → setInterval(5min) → GET /api/v1/demand/current
Client → setInterval(5min) → GET /api/v1/map/points?...
```

**Phase 2 (향후)**: WebSocket 스트리밍
```
Client → WS /ws/v1/stream?topics=demand,weather
Server → { topic: "demand", data: {...} }  // push
```

전환 시 변경 범위:
- 백엔드: WebSocket 핸들러 추가 (`/ws/v1/stream`), 기존 REST API 유지 (하위호환)
- 프론트엔드: `usePolling()` 훅 → `useWebSocket()` 훅 교체
- Nginx: WebSocket 프록시 설정 활성화 (섹션 6.3 주석 해제)

---

## 8. 보안 설계

### 8.1 네트워크 보안

| 계층 | 정책 | 구현 |
|------|------|------|
| 외부 접근 | Nginx 80/443만 노출 | Docker 포트 매핑: Nginx만 Host 바인딩 |
| 내부 통신 | Docker 내부 네트워크 | `backend`, `db`는 포트 미노출 (`expose`만 사용) |
| TLS | HTTPS 강제 | HTTP → HTTPS 301 리다이렉트 |
| Rate Limiting | API: 30req/s, 일반: 10req/s | Nginx `limit_req_zone` |

### 8.2 애플리케이션 보안

| 항목 | 정책 |
|------|------|
| CORS | 허용 오리진 화이트리스트 (프로덕션 도메인만) |
| 보안 헤더 | X-Frame-Options, CSP, HSTS, X-Content-Type-Options |
| SQL Injection | SQLAlchemy ORM 파라미터 바인딩 (raw SQL 금지) |
| 입력 검증 | Pydantic v2 스키마 — 모든 API 입력 검증 |
| 에러 응답 | 프로덕션: 스택 트레이스 미노출, 구조화된 에러 JSON만 반환 |

### 8.3 데이터 보안

| 항목 | 정책 |
|------|------|
| DB 크레덴셜 | `.env` 파일 또는 Docker Secrets, docker-compose에 하드코딩 금지 |
| DB 접근 | 내부 네트워크만 허용, 외부 포트 바인딩 없음 |
| 백업 | iSCSI 볼륨 자체 스냅샷 + `pg_dump` 주기적 백업 |
| 로그 | 접근 로그(Nginx) + 에러 로그(FastAPI) → 로컬 파일 → 향후 ELK 등 연동 가능 |

---

## 9. 기술 스택

| 계층 | 기술 | 버전 | 비고 |
|------|------|------|------|
| 프론트엔드 | React | 18.x | SPA, TypeScript |
| 지도 | MapLibre GL JS | 4.x | WebGL 기반 벡터 타일 |
| 상태관리 | Zustand | 4.x | 경량 상태관리 |
| CSS | Tailwind CSS | 3.x | 유틸리티 퍼스트 |
| 차트 | Recharts | 2.x | React 네이티브 차트 |
| 빌드 | Vite | 5.x | 프로덕션 빌드 |
| 백엔드 | FastAPI | 0.111+ | 비동기 Python 웹 프레임워크 |
| ORM | SQLAlchemy | 2.0+ | Async 모드 + GeoAlchemy2 |
| DB 드라이버 | asyncpg | — | PostgreSQL 비동기 드라이버 |
| DB | PostgreSQL | 16 | + PostGIS 3.4 |
| 프록시 | Nginx | 1.25 | 리버스 프록시 + TLS + Rate Limit |
| 컨테이너 | Docker Compose | v2 | 서비스 오케스트레이션 |
| 스토리지 | iSCSI (/dev/sdc) | ext4 | 98GB, `/mnt/iscsi-renewable` |

---

## 10. 구현 로드맵

### Phase 1: 데이터 통합 (1주차)

| 태스크 | 설명 | 산출물 |
|--------|------|--------|
| P1-1 | sdc에 `energy_hub` DB 생성 + 신규 테이블 DDL 실행 | DB 스키마 |
| P1-2 | sdb → sdc 데이터 마이그레이션 스크립트 작성 | `etl/migrate_demand.py` |
| P1-3 | `heat_demand_location` → `weather_station` PostGIS 변환 | `etl/migrate_stations.py` |
| P1-4 | RPS CSV → `rps_utilization` 적재 | `etl/load_rps.py` |
| P1-5 | 행정경계 GeoJSON → `admin_boundary` 적재 | `etl/load_boundaries.py` |
| P1-6 | Materialized View 생성 + 리프레시 | SQL 스크립트 |
| P1-7 | 데이터 무결성 검증 (행 수, 좌표 범위, 조인 정합성) | 검증 리포트 |

### Phase 2: 백엔드 API (2주차)

| 태스크 | 설명 | 산출물 |
|--------|------|--------|
| P2-1 | FastAPI 프로젝트 구조 리팩토링 (`/api/v1/` 라우팅) | 리팩토링된 백엔드 |
| P2-2 | `/api/v1/map/points` — 변수·시간별 지도 데이터 엔드포인트 | API 구현 |
| P2-3 | `/api/v1/map/choropleth` — 시군구 코로플레스 엔드포인트 | API 구현 |
| P2-4 | `/api/v1/site/{id}/*` — 상세 + 시계열 + 기상 | API 구현 |
| P2-5 | `/api/v1/demand/*` — 전력수요 엔드포인트 | API 구현 |
| P2-6 | `/api/v1/weather/stations` — 관측소 엔드포인트 | API 구현 |
| P2-7 | 쿼리 최적화 (인덱스 튜닝, 공간 쿼리 EXPLAIN) | 성능 리포트 |

### Phase 3: 프론트엔드 UI (3주차)

| 태스크 | 설명 | 산출물 |
|--------|------|--------|
| P3-1 | 상단 컨트롤 바 (변수 선택, 시간 선택, 집계 모드) | 컴포넌트 |
| P3-2 | 지도 영역 리팩토링 (변수별 렌더링, 클러스터링, 코로플레스) | MapView 확장 |
| P3-3 | 우측 상세 패널 (사이트 메타 + 현재 요약 + 기상) | 컴포넌트 |
| P3-4 | 미니 시계열 차트 (Recharts) | 컴포넌트 |
| P3-5 | 하단 상태 바 (실시간 수요) | 컴포넌트 |
| P3-6 | 레이어 토글 패널 | 컴포넌트 |
| P3-7 | HTTP 폴링 훅 (`usePolling`) 구현 | 훅 |
| P3-8 | 반응형 레이아웃 (데스크톱 우선, 태블릿 대응) | CSS |

### Phase 4: 보안·배포 (4주차)

| 태스크 | 설명 | 산출물 |
|--------|------|--------|
| P4-1 | Nginx 서비스 추가 (Docker Compose) | nginx 설정 |
| P4-2 | TLS 인증서 설정 (자체 서명 또는 Let's Encrypt) | 인증서 |
| P4-3 | Rate Limiting + 보안 헤더 적용 | nginx.conf |
| P4-4 | `.env` 기반 크레덴셜 분리 | .env.example |
| P4-5 | React 프로덕션 빌드 → Nginx 정적 서빙 | 빌드 파이프라인 |
| P4-6 | Docker Compose 프로덕션 프로파일 (`docker-compose.prod.yml`) | 배포 설정 |
| P4-7 | 통합 테스트 (API 응답, 지도 렌더링, 보안 헤더 검증) | 테스트 결과 |
| P4-8 | PostgreSQL 데이터 볼륨을 iSCSI 직접 마운트로 전환 | 볼륨 설정 |

### Phase 5: 고도화 (이후)

| 태스크 | 설명 |
|--------|------|
| P5-1 | WebSocket 실시간 스트리밍 구현 |
| P5-2 | 다변수 split-view 비교 모드 |
| P5-3 | IDW 보간 히트맵 레이어 |
| P5-4 | 데이터 자동 수집 스케줄러 (크론 + 크롤러 연동) |
| P5-5 | 사용자 인증 (JWT / OAuth2) — 필요시 |
| P5-6 | 통계적 증강 (Track 4) 연동 |

---

## 11. 성공 지표

| 지표 | 목표 | 측정 방법 |
|------|------|-----------|
| 지도 초기 로드 | < 3초 | Chrome DevTools Performance |
| API P95 응답시간 | < 500ms | FastAPI 미들웨어 로깅 |
| 데이터 통합 완결성 | 기존 sdb 전체 행 수 보존 | `COUNT(*)` 비교 |
| 보안 헤더 적격 | A+ 등급 | securityheaders.com |
| 가용성 | Docker 재시작 후 자동 복구 | `docker compose restart` 테스트 |

---

## 12. 리스크 및 완화 방안

| 리스크 | 영향 | 완화 방안 |
|--------|------|-----------|
| sdb → sdc 마이그레이션 중 데이터 유실 | 높음 | 마이그레이션 전 sdb 전체 백업 (`pg_dump`), 행 수 검증 스크립트 |
| 5.7M행 weather 데이터 쿼리 지연 | 중간 | 타임스케일 파티셔닝 검토, Materialized View 활용, 인덱스 최적화 |
| PostgreSQL 14→16 호환성 | 낮음 | `pg_dump` 텍스트 포맷으로 마이그레이션 (바이너리 호환 불필요) |
| 19개 관측소로는 전국 커버리지 부족 | 중간 | Phase 5에서 기상청 ASOS/AWS 데이터 추가 크롤링 검토 |
| iSCSI 디스크 장애 | 높음 | 주기적 `pg_dump` 백업 + 별도 스토리지 복제 |

---

## 13. 용어 정의

| 용어 | 설명 |
|------|------|
| PV | Photovoltaic — 태양광 발전 |
| RPS | Renewable Portfolio Standard — 신재생에너지 공급의무화제도 |
| PostGIS | PostgreSQL 공간 데이터 확장 |
| iSCSI | Internet Small Computer System Interface — 네트워크 스토리지 프로토콜 |
| IDW | Inverse Distance Weighting — 역거리 가중 보간법 |
| 코로플레스 | Choropleth — 행정구역별 값을 색상으로 표현하는 주제도 |
| ETL | Extract, Transform, Load — 데이터 추출·변환·적재 |

---

## 변경 이력

| 버전 | 일자 | 변경 내용 |
|------|------|-----------|
| v1.0 | 2026-03-03 | 최초 작성 — 통합 대시보드 PRD |
