# GHCR 이미지 기반 배포 전환 — PRD v0.7

작성일: 2026-12-03 · 트랙: deploy · 이전 버전: [v0.6](ghcr_deploy_PRD_v0.6.md)

## 변경
1. **backend 진입 경로 단일화**: backend 포트를 호스트 로컬에만 바인딩했다. 외부 요청은 nginx(8088)를 거쳐야 rate limit과 캐시가 적용된다. nginx는 도커 내부망으로 backend에 붙으므로 기능에는 영향이 없다.
2. v0.6 남은 과제 점검 결과
   - `/map/clusters`: 캐시를 비운 상태에서 0.13~0.4s로 측정됐다. MV로 전환하지 않는다.
   - 라우터 `except` 이후 세션 재사용: search의 savepoint 패턴 외에는 모두 rollback한다. 변경하지 않는다.

## 남은 과제
- 없음
