# GHCR 이미지 기반 배포 전환 — PRD v0.3

작성일: 2026-12-02 · 트랙: deploy · 이전 버전: [v0.2](ghcr_deploy_PRD_v0.2.md)

## Context
v0.2까지 배포 파이프라인(main push → Actions → GHCR → `docker compose pull`)이 동작하게 됐다. 이번 단계에서는 서버에서 코드를 걷어내고, 실행에 필요한 설정과 데이터만 남긴다.

## 변경
1. **nginx `/api/v1/` 읽기 타임아웃 30s → 120s**
   - `clusters`는 redis 캐시(TTL 300s)가 만료된 직후 첫 쿼리가 약 17s, 경우에 따라 30s를 넘는다. 그래서 첫 요청이 504가 났다.
   - 다른 블록(tiles, data)은 이미 120s였고, 이번에 API 블록만 맞췄다.
   - 쿼리 자체를 MV로 옮기는 개선은 별도 과제로 남긴다.
2. **compose 정리**
   - backend의 `boundaries` 마운트와 `BOUNDARIES_PATH` 환경변수를 삭제했다. 코드는 이 값을 읽지 않고 DB `admin_boundary`를 쓴다.
   - ETL 데이터 마운트 5개를 `${ETL_DATA_DIR:-../source_code/src/data}:/data:ro` 하나로 합쳤다. landcover 마운트는 `load_all.py`가 쓰지 않아서 뺐다.
3. **서버 작업 트리에서 코드 제외 (git sparse-checkout)**
   ```
   git sparse-checkout set --no-cone '/*' '!/src/backend/' '!/src/frontend/' '!/etl/'
   ```
   - 디렉토리를 `rm`하지 않고 sparse-checkout을 쓴 이유: git 인덱스는 그대로라 커밋에 코드 삭제가 섞이지 않는다. 되돌릴 때는 `git sparse-checkout disable`.
   - 빌드 컨텍스트가 없으므로 서버에서 `docker compose build`를 할 수 없다. 서버에서 로컬 빌드로 GHCR `:latest` 태그를 덮어쓰는 사고(v0.2의 복구 빌드)를 구조적으로 막는다.
4. **DB 적재가 확인된 원본 삭제 (약 25G)** — 파일과 DB 행 수를 1:1로 대조한 뒤 삭제했다.

   | 원본 | DB | 대조 |
   |---|---|---|
   | landcover `*_lv2_2024y.geojson` 16개 시도 | `landcover` | 시도별 feature 수 = DB 행 수 |
   | `openinframap/by_sido/*` | `substation` 1,185 / `power_line` 4,685 / `power_plant` 12,235 | 일치 |
   | `processed/pv_facility_processed.parquet` | `pv_facility` 119,558 | 일치 |
   | `boundaries/sigungu_2018_simple.geojson` | `admin_boundary` 250 | 일치 |
   | `recloud/rps_20260228_205828.csv` | `rps_utilization` 227 | 228-1 (군위군 대구/경북 중복을 적재기가 의도적으로 제거) |

## 보류 (DB에 없거나 불완전)
- **landcover 경남 2024y**: 파일은 1,350,070행인데 DB에는 600,000행뿐이다. **적재가 중간에 끊긴 것으로 보이며 재적재가 필요하다.**
- landcover 2025y 17개 파일(5G): DB에 적재되지 않았다. 일부 시도는 빈 파일이다.
- `preprocess_state.csv`, `sigungu_2013_simple.geojson`, `raw_csv`, `final`, `logs`, `research/data`.

## 검증
- 코드 디렉토리가 없는 상태에서 `docker compose config / pull / up -d --remove-orphans` 정상. 예전 frontend 컨테이너와 etl 컨테이너를 정리했다.
- `/`, `/twin`, `/health`, `stats/summary`, `generation/plants`(57건), `search`, 타일, terrain 타일 모두 200.
- `clusters`: 캐시를 비운 상태에서 첫 요청 17.0s → 200, 두 번째 요청 0.06s.

## 운영 규칙
- 코드 수정은 개발 PC에서 하고 main에 push한다. 서버는 `cd src && docker compose pull && docker compose up -d`만 한다.
- 설정(`src/docker-compose.yml`, `src/nginx`, `src/martin`)은 git으로 관리하고, 서버에서 `git pull`로 받는다.
- ETL 재적재는 원본이 있는 곳에서 `ETL_DATA_DIR=<경로> docker compose --profile etl run --rm etl`로 실행한다.
