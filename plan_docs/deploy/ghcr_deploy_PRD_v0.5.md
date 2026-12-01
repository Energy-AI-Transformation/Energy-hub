# GHCR 이미지 기반 배포 전환 — PRD v0.5

작성일: 2026-12-02 · 트랙: deploy · 이전 버전: [v0.4](ghcr_deploy_PRD_v0.4.md)

## Context
v0.4 이후 서비스에 필요한 것은 이미지 4개(backend, frontend, etl, terrain)와 설정 파일 4개뿐이다. 그런데 이 설정 파일들은 아직 연구 자료가 함께 있는 `/mnt/nvme/Energy-hub/src` 안에 있다.

## 변경
- **운영 폴더 분리**: `/opt/energy-hub/`에 `docker-compose.yml`, `.env`, `nginx/nginx.conf`, `martin/martin.yaml`만 둔다.
- **compose 프로젝트명 고정 `name: src`**: compose는 폴더 이름으로 프로젝트명을 정한다. 폴더를 옮기면 기존 컨테이너와 네트워크(`src_energy-hub-net`)를 알아보지 못하고, 같은 `container_name`으로 새로 만들려다 충돌한다. 프로젝트명을 고정해 이를 막는다.

## 운영
```
cd /opt/energy-hub && docker compose pull && docker compose up -d
```
- 설정 원본은 git(`src/`)에 있다. 설정을 바꾸면 커밋한 뒤 `/opt/energy-hub`에 복사한다.
- ETL은 원본이 있는 곳에서 `ETL_DATA_DIR=<경로> docker compose --profile etl run --rm etl`로 실행한다.
