# GHCR 이미지 기반 배포 전환 — PRD v0.2

작성일: 2026-12-02 · 트랙: deploy · 이전 버전: [v0.1](ghcr_deploy_PRD_v0.1.md)

## Context
v0.1에서 backend를 바인드 마운트 방식에서 GHCR 이미지로 바꿨다. 그러자 운영 중이던 **미커밋 코드**가 이미지에서 빠졌다. 바인드 마운트 시절에는 서버 디스크의 코드가 곧 운영 코드였기 때문에 드러나지 않던 문제다.
- GHCR 이미지의 `generation.py`와 `search.py`는 폐지된 `nambu_plants`를 조회했다. 이미지를 직접 열어 확인했다.
- 결과: `/api/v1/generation/plants`는 빈 응답, `/api/v1/search`는 503.

이와 별개로 배포 전부터 FDW가 끊겨 있었다. FDW 서버에 상대 컨테이너의 IP가 하드코딩돼 있었는데, 컨테이너가 재시작되면서 IP가 바뀌었다.

| FDW 서버 | 저장돼 있던 주소 | 실제 주소 |
|---|---|---|
| `pv_data_server` | 172.26.0.3 | 172.26.0.7 |
| `demand_server` | 172.20.0.2 | 172.20.0.3 |

## 변경
1. **미커밋 운영 코드 커밋**: backend `generation.py`, `search.py`(plants 마스터로 전환), `GatePanel.tsx`, `etl/` SQL 4개, jeju·recloud 적재 스크립트와 DDL.
2. **search 격리**: 발전소 검색(FDW)과 EV 검색을 각각 `db.begin_nested()` SAVEPOINT 안에서 실행한다. 한 하위 검색이 실패해도 바깥 트랜잭션이 깨지지 않으므로 PV 검색은 계속 응답한다. 실제 DB에서 수정 전/후를 비교해 확인했다.
3. **FDW host를 컨테이너 이름으로 변경** (DB에 반영 완료): `ALTER SERVER ... OPTIONS (SET host 'pv-data-postgres' | 'demand-postgres')`. `setup_fdw.sql`도 같은 값을 쓴다. 확인 결과 `plants` 142행, `demand_5min` 1,356,052행 조회 정상.
4. **평문 비밀번호 기본값 제거**: `etl/*.py`의 `os.getenv("DB_PASSWORD", "<평문>")`를 빈 기본값으로 바꿨다. 로테이션 전의 옛 값이었지만 저장소가 public이라 제거했다.

## 교훈
이미지 배포로 바꿀 때는 **서버 작업 트리 = 운영 코드**라는 전제가 깨진다. 코드베이스를 삭제하기 전에 `git status`가 깨끗한지 확인하는 것을 필수 게이트로 둔다.
