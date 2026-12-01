# Energy Hub

전국 태양광 발전소 전기사업허가 데이터(data.go.kr, 119,558건)를 정제하고 지오코딩한 뒤, PostGIS 기반 지리공간 대시보드로 시각화합니다. 전력수요, 발전량, 기상 데이터는 FDW(postgres_fdw)로 외부 DB에서 실시간으로 연결합니다. 토지피복, 송배전 인프라, 제주 디지털 트윈, 기상예보 데이터센터 화면을 함께 제공합니다.

> **운영 방식 요약.** 코드는 개발 PC에서 수정해 `main`에 push합니다. GitHub Actions가 이미지를 빌드해 GHCR에 올리고, 서버는 `/opt/energy-hub`에서 `docker compose pull && docker compose up -d`만 실행합니다. 운영 서버에서는 코드를 수정하거나 빌드하지 않습니다.

---

## 목차
1. [배포 구조](#배포-구조)
2. [서비스 아키텍처](#서비스-아키텍처)
3. [운영 가이드 (서버)](#운영-가이드-서버)
4. [개발 가이드 (개발 PC)](#개발-가이드-개발-pc)
5. [데이터 적재 (ETL)](#데이터-적재-etl)
6. [데이터베이스](#데이터베이스)
7. [API](#api)
8. [캐싱](#캐싱)
9. [보안 설정](#보안-설정)
10. [트러블슈팅](#트러블슈팅)
11. [저장소 구조](#저장소-구조)

---

## 배포 구조

```mermaid
flowchart LR
    Dev["개발 PC<br/>코드 수정"] -->|git push main| GH["GitHub<br/>Energy-AI-Transformation/Energy-hub"]
    GH -->|docker-publish.yml| GA["GitHub Actions<br/>이미지 3종 빌드"]
    GA -->|push :latest, :sha| GHCR["GHCR<br/>ghcr.io/energy-ai-transformation"]
    GHCR -->|docker compose pull| Server["운영 서버<br/>/opt/energy-hub"]
```

### 이미지

| 이미지 | 빌드 위치 | 내용 |
|---|---|---|
| `energy-hub-backend` | Actions (`src/backend`) | FastAPI (uvicorn) |
| `energy-hub-frontend` | Actions (`src/frontend`) | React 빌드 결과 + 지형 타일을 담은 nginx. **리버스 프록시 nginx가 이 이미지로 뜹니다** |
| `energy-hub-etl` | Actions (`etl`) | `load_all.py` 초기 적재 |
| `energy-hub-terrain:v1` | 서버에서 수동으로 1회 push | DEM terrain-rgb 타일 (`FROM scratch`, 664MB). frontend 빌드가 `COPY --from`으로 가져갑니다 |

- 태그는 `latest`와 커밋 SHA 두 가지입니다. 롤백할 때는 SHA 태그를 씁니다([트러블슈팅](#트러블슈팅) 참고).
- GHCR 경로는 소문자만 허용하므로 org 이름을 `energy-ai-transformation`(소문자)로 고정했습니다.

### 운영 서버 파일 (`/opt/energy-hub`)

```
/opt/energy-hub/
├── docker-compose.yml     # 원본: 저장소 src/docker-compose.yml
├── .env                   # 비밀값. git에 없음, 권한 600 — 지우면 복구 불가
├── nginx/nginx.conf       # 원본: src/nginx/nginx.conf
└── martin/martin.yaml     # 원본: src/martin/martin.yaml
```

서비스에 필요한 파일은 이 4개뿐입니다. 코드는 모두 이미지 안에 들어 있습니다.

---

## 서비스 아키텍처

```mermaid
graph TB
    Browser["Browser<br/>MapLibre GL JS"] -->|:8088| Nginx

    subgraph Compose["docker compose (project: src)"]
        Nginx["nginx<br/>(energy-hub-frontend 이미지)<br/>정적 파일 + 지형 타일 + 프록시"]
        Backend["backend<br/>FastAPI :8000"]
        Martin["martin<br/>MVT 벡터타일 :3000"]
        Redis["redis<br/>256MB LRU"]
        DB["energy-hub-db<br/>PostGIS 16-3.4<br/>127.0.0.1:5437"]
        ETL["etl<br/>(profile: etl, 수동 실행)"]
    end

    subgraph Ext["외부 DB (FDW)"]
        Demand["demand-postgres<br/>전력수요·기상"]
        PV["pv-data-postgres<br/>plants·발전량"]
    end

    Nginx -->|"/"| Static["React 정적 파일"]
    Nginx -->|"/tiles/terrain/*"| Terrain["지형 타일 (이미지 내장)"]
    Nginx -->|"/api/v1/*"| Backend
    Nginx -->|"/tiles/* (7개 레이어 allowlist)"| Martin
    Backend --> Redis
    Backend --> DB
    Martin --> DB
    ETL -.-> DB
    DB -.->|postgres_fdw| Demand
    DB -.->|postgres_fdw| PV
```

| 서비스 | 컨테이너 | 포트 | 비고 |
|---|---|---|---|
| nginx | `energy-hub-nginx` | `8088→80` | 프론트 정적 파일과 지형 타일까지 직접 서빙. 별도 frontend 컨테이너 없음 |
| backend | `energy-hub-backend` | `8000` | API 문서는 기본 비활성(`ENABLE_DOCS`) |
| martin | `energy-hub-martin` | 내부 3000 | `auto_publish.from_schemas: [public]` |
| redis | `energy-hub-redis` | 내부 | 256MB, allkeys-lru |
| db | `energy-hub-db` | `127.0.0.1:5437` | 데이터: `/mnt/iscsi-renewable/postgres/energy-hub-data` |
| etl | `energy-hub-etl` | — | `profiles: ["etl"]`. `up -d`로는 실행되지 않음 |

외부 네트워크 `weather-pipeline_prefect-new`(demand-postgres)와 `pv-pipeline-network`(pv-data-postgres)는 미리 만들어져 있어야 합니다.

---

## 운영 가이드 (서버)

### 최초 설치

```bash
# 1. GHCR 로그인 (read:packages 권한이 있는 classic PAT. org에 SSO가 있으면 토큰을 SSO 승인)
echo <PAT> | docker login ghcr.io -u <github-id> --password-stdin

# 2. 운영 폴더 준비
sudo mkdir -p /opt/energy-hub && sudo chown $USER:$USER /opt/energy-hub
cd /opt/energy-hub
mkdir -p nginx martin
# 저장소에서 설정 3개 복사
#   src/docker-compose.yml → ./docker-compose.yml
#   src/nginx/nginx.conf   → ./nginx/nginx.conf
#   src/martin/martin.yaml → ./martin/martin.yaml
cp <repo>/src/.env.example .env && chmod 600 .env   # 값 채우기

# 3. 실행
docker compose pull && docker compose up -d
```

### 일상 배포

```bash
cd /opt/energy-hub
docker compose pull          # main 최신 이미지 받기
docker compose up -d         # 바뀐 서비스만 재생성
docker compose ps
```

Actions 빌드가 끝났는지는 저장소의 **Actions → docker-publish** 탭에서 확인합니다. 보통 3~5분 걸립니다.

### 설정 변경 (compose / nginx / martin)

1. 개발 PC에서 저장소의 `src/` 아래 원본을 수정하고 커밋·push합니다.
2. 서버에서 해당 파일을 `/opt/energy-hub`에 복사합니다.
3. 아래 명령으로 반영합니다.
   - nginx: `docker exec energy-hub-nginx nginx -t && docker exec energy-hub-nginx nginx -s reload`
   - compose 또는 martin: `docker compose up -d`

### 자주 쓰는 명령

```bash
cd /opt/energy-hub
docker compose logs backend --tail 50
docker compose exec redis redis-cli FLUSHALL           # API 캐시 전체 초기화
curl -s -o /dev/null -w '%{http_code}\n' localhost:8088/health
curl -s localhost:8088/api/v1/stats/summary
```

### 주의 사항

- **서버에서 `docker compose build`를 하지 마세요.** 로컬에서 빌드하면 GHCR `:latest` 태그를 덮어써서, 저장소에 없는 코드가 운영에 올라갑니다.
- **compose의 `name: src`를 지우지 마세요.** compose는 폴더 이름으로 프로젝트 이름을 정합니다. 이 값이 없으면 기존 컨테이너와 `src_energy-hub-net` 네트워크를 알아보지 못하고 `container_name` 충돌이 납니다.
- `/mnt/nvme/Energy-hub`(연구용 저장소 사본)는 `git sparse-checkout`으로 `src/backend`, `src/frontend`, `etl`이 빠진 상태입니다. 코드를 수정하려면 `git worktree add --detach <경로> origin/main`으로 별도 작업 트리를 만들어 작업하고, `git push origin HEAD:main`으로 올립니다.

---

## 개발 가이드 (개발 PC)

```bash
git clone git@github.com:Energy-AI-Transformation/Energy-hub.git
cd Energy-hub/src
cp .env.example .env          # 로컬용 값 채우기

# 전체 스택을 로컬 빌드로 실행
docker compose up -d --build

# 프론트엔드 개발 서버 (HMR) — /api 요청은 VITE_API_TARGET 으로 프록시됨
cd frontend && npm ci && npm run dev    # http://localhost:5173
```

### push 전 확인

```bash
cd src/frontend && npm run build      # tsc 타입체크 포함. Actions 빌드와 같은 조건
cd src && docker compose build        # 이미지 3종 빌드 확인
```

- frontend 이미지는 `tsc && vite build`로 빌드합니다. dev 서버(`npm run dev`)는 타입 에러를 잡지 않으니 push 전에 반드시 `npm run build`를 돌려 보세요.
- FDW 쿼리는 실패해도 바깥 트랜잭션이 깨지지 않게 격리해야 합니다. 같은 세션에서 다음 쿼리를 실행해야 할 때는 `async with db.begin_nested():`(SAVEPOINT)로 감쌉니다.
- 커밋 규칙: 변경 내용에 해당하는 PRD를 `plan_docs/<트랙>/`에 새 버전으로 먼저 작성하고, PRD와 함께 커밋합니다.

### 연구 파이프라인 (uv, 저장소 루트)

```bash
uv sync
uv run python research/scripts/<script>.py
```

---

## 데이터 적재 (ETL)

`etl/load_all.py`는 DDL 실행 후 다음 테이블을 **TRUNCATE CASCADE한 뒤 다시 적재**합니다. 그래서 일반 `up -d`에서는 실행되지 않도록 profile로 분리해 두었습니다.

| 원본 (`$ETL_DATA_DIR` 아래) | 테이블 |
|---|---|
| `processed/pv_facility_processed.parquet` | `pv_facility` |
| `openinframap/by_sido/{substations,power_lines,plants}_*.geojson` | `substation`, `power_line`, `power_plant` |
| `recloud/rps_*.csv` | `rps_utilization` (군위군처럼 대구·경북 중복 등록된 gugun_code는 제거) |
| `boundaries/sigungu_2018_simple.geojson` | `admin_boundary` |

```bash
# 원본이 있는 곳에서만 실행. 운영 서버에는 원본이 없습니다
ETL_DATA_DIR=/path/to/data docker compose --profile etl run --rm etl
```

- **토지피복(landcover)**은 `load_all.py`에 포함되지 않습니다. `etl/load_landcover.py`(ijson 스트리밍, 2024y 레이어)를 따로 실행합니다. 이 스크립트는 시도에 기존 행이 있으면 건너뛰고, 테이블에 gid unique 제약이 없어 다시 돌리면 중복이 생깁니다.
- FDW 설정: `etl/setup_fdw.sql`. FDW 서버 host는 IP가 아니라 **컨테이너 이름**(`demand-postgres`, `pv-data-postgres`)을 씁니다. 상대 컨테이너가 재시작되면 IP가 바뀌기 때문입니다.

---

## 데이터베이스

### 로컬 테이블 (public)

| 테이블 | 행 수 | 지오메트리 | 출처 |
|---|---|---|---|
| `pv_facility` | 119,558 | POINT | data.go.kr 전기사업허가 |
| `landcover` | 13,843,551 | MULTIPOLYGON | EGIS 토지피복 중분류 2024 (17개 시도, 원본 파일과 시도별 건수 일치) |
| `substation` | 1,185 | POINT | OpenInfraMap |
| `power_line` | 4,685 | LINESTRING | OpenInfraMap |
| `power_plant` | 12,235 | POINT | OpenInfraMap |
| `admin_boundary` | 250 | MULTIPOLYGON | 시군구 경계 (2018) |
| `weather_station` | 19 | POINT | 기상 관측소 |
| `rps_utilization` | 227 | — | RE:Cloud RPS 이용률 |
| `ev_charger`, `ev_charger_status`, `ev_charger_latest` | 21M / 85M / 50만 | POINT | EV 충전기 |
| `mv_sigungu_summary` | 250 | — | 시군구 집계 MV |

`research` 스키마(`grid_500m`, `kepco_*`, `line_endpoint_clusters` 등)는 연구용이고, Martin 발행 대상에서 빠져 있습니다.

### FDW 외래 테이블

| 서버 | 원격 | 주요 테이블 |
|---|---|---|
| `demand_server` | `demand-postgres:5432/demand` | `demand_5min`, `demand_weather_1h`, `heat_demand`, `heat_demand_location` |
| `pv_data_server` | `pv-data-postgres:5432/pv` | `plants`(발전소 마스터, fuel_type별), 발전량 뷰 |

예전의 `nambu_*`, `namdong_*`, `wind_*` 외래 테이블은 폐지했고, `plants` 마스터가 이를 대체합니다.

---

## API

`/api/v1` 아래에 11개 라우터가 있습니다.

| 라우터 | 엔드포인트 |
|---|---|
| map | `/map/points`, `/map/clusters`, `/map/choropleth`, `/map/layers/infra`, `/map/layers/boundary` |
| site | `/site/{id}`, `/site/{id}/timeseries`, `/site/{id}/nearby` |
| search | `/search` — pg_trgm + ILIKE. PV, 발전소(FDW), EV 충전소 통합 |
| generation | `/generation/plants`, `/generation/timeseries`, `/generation/summary` |
| demand | `/demand/current`, `/demand/timeseries`, `/demand/regions`, `/demand/export`(CSV) |
| weather | `/weather/stations`, `/weather/stations/{name}/timeseries`, `/weather/stations/{name}/date-range` |
| data | `/data/weather/{cities,districts,towns,variables,files,years,preview,download,download-year}` — 기상청 단기예보 NAS |
| twin | `/twin/jeju/{summary,structures3d,timeseries,smp,flow,gridstate}` |
| ev_charger | `/ev-charger/{stat_id}/{chger_id}`, `/ev-charger/{stat_id}/{chger_id}/history` |
| landcover | `/landcover` |
| stats | `/stats/summary` |

- 헬스체크는 `/health`입니다.
- Swagger(`/docs`)는 기본으로 꺼져 있습니다. 로컬 개발에서만 `ENABLE_DOCS=1`로 켭니다.

---

## 캐싱

| 계층 | 대상 | TTL | 비고 |
|---|---|---|---|
| nginx | `/tiles/*` (Martin) | 1h | 1GB 디스크 캐시, `X-Cache-Status` 헤더 |
| Redis | API 응답 (`@redis_cached`) | 60s~24h | bbox를 소수점 2자리(약 1km)로 양자화. 장애 시 stale 응답(TTL×3) |
| 브라우저 | `Cache-Control` | 엔드포인트별 | |

`/map/clusters`는 캐시(300s)가 만료된 직후 첫 쿼리에 17~30초가 걸립니다. 그래서 nginx `/api/v1/` 읽기 타임아웃을 120s로 늘려 두었습니다.

---

## 보안 설정

- DB 포트는 `127.0.0.1:5437`로 묶여 있어 외부에서 직접 접속할 수 없습니다.
- nginx `/tiles/`는 UI가 쓰는 7개 레이어만 허용합니다. catalog를 포함한 나머지 경로는 404입니다.
- 다운로드와 Export 엔드포인트에는 저속 rate limit(10r/s)과 동시 연결 제한을 걸었습니다. API 전체는 60r/s입니다.
- Martin DB 접속 정보는 `.env`의 `MARTIN_DATABASE_URL`로 주입합니다. 평문 비밀번호를 git에 두지 않습니다.
- 비밀값은 `.env`에만 둡니다. 코드의 `os.getenv` 기본값에 비밀번호를 넣지 않습니다.

---

## 트러블슈팅

| 증상 | 원인과 조치 |
|---|---|
| `/api/v1/search` 503, 로그에 `current transaction is aborted` | FDW 접속 실패가 트랜잭션을 깨뜨림. FDW 서버 host와 외부 컨테이너 상태 확인: `SELECT srvname, srvoptions FROM pg_foreign_server;` |
| `could not connect to server "pv_data_server"` | 외부 컨테이너가 꺼져 있거나 네트워크가 끊김. `docker inspect energy-hub-db`에서 `pv-pipeline-network`, `weather-pipeline_prefect-new` 연결 여부 확인 |
| 장애가 복구됐는데 빈 결과가 계속 나옴 | 장애 중의 빈 응답이 Redis에 남아 있음. 해당 키만 삭제: `docker compose exec redis redis-cli --scan --pattern 'gen:*'` → `del` |
| `docker compose pull`이 `denied` | GHCR 로그인 만료 또는 권한 부족. PAT(`read:packages`)로 다시 로그인 |
| 배포한 버전으로 되돌리고 싶음 | compose의 `image:` 태그를 이전 커밋 SHA로 바꾸고 `up -d`. 또는 해당 커밋을 revert한 뒤 push |
| 지형(3D, hillshade)이 안 보임 | `/tiles/terrain/8/220/102.png`가 200인지 확인. 타일은 frontend 이미지 안의 `/data/terrain-tiles`에 있음 |

---

## 저장소 구조

```
Energy-hub/
├── .github/workflows/docker-publish.yml   # main push → GHCR 이미지 3종
├── src/
│   ├── docker-compose.yml                  # 운영/개발 공용 (name: src)
│   ├── .env.example
│   ├── nginx/nginx.conf
│   ├── martin/martin.yaml
│   ├── backend/                            # FastAPI (Dockerfile, app/api/v1 라우터 11개)
│   └── frontend/                           # React 18 + Vite 6 + MapLibre (Dockerfile: 빌드 → nginx)
├── etl/                                    # Dockerfile, load_all.py, setup_fdw.sql, schema/
├── research/                               # 공간 복원 연구 파이프라인 (uv)
└── plan_docs/                              # PRD (트랙별, 버전 파일로 관리)
    └── deploy/ghcr_deploy_PRD_v0.*.md      # 이 배포 구조의 변경 이력
```

## 기술 스택

| 영역 | 기술 |
|---|---|
| 프론트엔드 | React 18, TypeScript, Vite 6, Tailwind CSS, Zustand, Recharts, MapLibre GL JS, deck.gl |
| 백엔드 | FastAPI, SQLAlchemy 2 (async), asyncpg, GeoAlchemy2, pydantic-settings, orjson |
| DB | PostgreSQL 16, PostGIS 3.4, pg_trgm, postgres_fdw |
| 타일 | Martin 1.10.1 (digest 고정) |
| 인프라 | Docker Compose, GitHub Actions, GHCR, nginx 1.25, Redis 7 |
| 디자인 | Hyperbeat Trader 스타일 (풀블랙, 오더북형 UI, Inter + IBM Plex Mono) |
