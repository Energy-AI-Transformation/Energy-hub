# GHCR 이미지 기반 배포 전환 — PRD v0.1

작성일: 2026-12-02 · 트랙: deploy · 저장소: `Energy-AI-Transformation/Energy-hub`

## Context
지금까지 서버는 소스 폴더를 컨테이너에 바인드 마운트해서 돌렸다. backend는 `./backend/app` 마운트에 `--reload`를 걸었고, frontend는 vite dev 서버였다. 그래서 서버의 코드가 곧 운영 코드였고, 개발자마다 서버에 들어와 직접 수정해야 했다.

목표: 개발자는 각자 PC에서 수정해 `main`에 push하고, GitHub Actions가 이미지를 빌드해 GHCR에 올리며, 서버는 `docker compose pull && docker compose up -d`만 실행한다.

## 설계
| 이미지 | 빌드 컨텍스트 | 내용 |
|---|---|---|
| `ghcr.io/energy-ai-transformation/energy-hub-backend` | `src/backend` | FastAPI. 코드는 이미지에 포함하고 `--reload`는 제거 |
| `ghcr.io/energy-ai-transformation/energy-hub-frontend` | `src/frontend` | node 빌드 결과를 `nginx:1.25-alpine`에 담은 이미지. 리버스 프록시 nginx가 이 이미지로 정적 파일까지 서빙하므로 별도 frontend 컨테이너가 없다 |
| `ghcr.io/energy-ai-transformation/energy-hub-etl` | `etl` | `load_all.py` 체인 (psycopg2, polars) |

- 워크플로우: `.github/workflows/docker-publish.yml`. `main`에 push하거나 수동 실행하면 3종을 빌드하고 `latest`와 `<sha>` 태그를 붙인다. 캐시는 GHA 캐시를 쓴다.
- GHCR 경로는 소문자만 허용하므로 org 이름을 소문자로 고정했다.
- compose는 `image:`와 `build:`를 함께 둔다. 서버는 `pull`로 이미지를 받고, 로컬에서는 `up --build`로 직접 빌드한다.
- 마운트로 남는 것은 설정과 데이터뿐이다: `nginx.conf`, `martin.yaml`, `terrain-tiles`, `source_code/src/data/*`, 기상 NAS.

## ETL 분리 (데이터 보호)
ETL은 `pv_facility`, `substation`, `power_line`, `power_plant`, `admin_boundary`를 `TRUNCATE ... CASCADE`한 뒤 다시 적재한다. 기존에는 backend가 `depends_on: etl`이라서 `up`할 때마다 ETL이 돌았다. 배포가 `up -d`를 반복하는 구조가 되면 매번 테이블이 비워졌다 다시 채워진다.
→ `profiles: ["etl"]`로 분리하고 backend의 의존을 제거했다. 재적재는 `docker compose --profile etl run --rm etl`로 수동 실행한다.

## 부수 수정
`tsc && vite build`가 기존 타입 에러 16건 때문에 실패했다. dev 서버는 타입 검사를 하지 않아 드러나지 않았던 에러다. 런타임 동작은 바꾸지 않고 타입만 맞췄다.
- `LayerToggle.tsx`: `ReturnType<typeof useUiStore>`가 `unknown`으로 추론됨 → `UiState`를 export해서 사용
- `MapView.tsx`: 필터 배열에 `FilterSpecification` 타입 지정
- `plantIcons.ts`: `addImage`에 canvas 대신 `ImageData` 전달

## 검증
- `docker compose config` 통과. 이미지 3종 로컬 빌드 성공
- etl 이미지: `import load_all` 정상. backend 이미지: `import app.main` 정상
- frontend 이미지에 실제 `nginx.conf`를 마운트: `nginx -t` 통과, `/`, `/twin`(SPA 라우트), `/assets/*.js` 모두 200

## 운영 절차
1. org Settings → Actions → General → Workflow permissions를 "Read and write"로 설정
2. 서버에서 1회: `docker login ghcr.io` (PAT에 `read:packages` 권한)
3. 배포: `cd src && docker compose pull && docker compose up -d`
