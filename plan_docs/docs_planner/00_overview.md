# Energy Hub 통합 대시보드 — Phase별 상세 계획 색인

작성일: 2026-03-03
상위 문서: `plan_docs/PRD_Energy_Hub_Dashboard_v1.0.md`

---

## 문서 구조

```
docs_planner/
├── 00_overview.md                  ← 현재 문서 (색인 + 의존성 맵)
├── phase1_data_integration.md      ← DB 통합·마이그레이션·ETL
├── phase2_backend_api.md           ← FastAPI 엔드포인트 확장
├── phase3_frontend_ui.md           ← React + MapLibre 통합 대시보드
├── phase4_security_deploy.md       ← Nginx·TLS·보안·프로덕션 배포
├── phase5_enhancement.md           ← WebSocket·고도화·향후 확장
└── landcover_db_integration.md     ← EGIS 토지피복 PostGIS 저장 기획서
```

---

## Phase 간 의존성 맵

```
Phase 1 (데이터 통합)
  │
  ├──→ Phase 2 (백엔드 API)
  │      │
  │      ├──→ Phase 3 (프론트엔드 UI)
  │      │      │
  │      │      └──→ Phase 4 (보안·배포)
  │      │             │
  │      │             └──→ Phase 5 (고도화)
  │      │
  │      └──→ Phase 4 (Nginx 설정은 API 구조 확정 후)
  │
  └──→ Phase 3 (지도 데이터 포맷은 DB 스키마에 의존)
```

**병렬 가능 구간**:
- Phase 2 진행 중 Phase 3의 UI 컴포넌트 설계·목업 가능
- Phase 4의 Nginx 기본 설정 + TLS는 Phase 2~3과 병렬 가능

---

## 현재 코드베이스 기준선

| 구성요소 | 현재 상태 | 파일 위치 |
|----------|-----------|-----------|
| 백엔드 FastAPI | v0.1 (PV 전용, 7개 엔드포인트) | `generator_next/ui/backend/app/` |
| 프론트엔드 React | v0.1 (PV 지도 + 검색) | `generator_next/ui/frontend/src/` |
| DB (sdc) | PG 16 + PostGIS, 3 테이블 | `/mnt/iscsi-renewable/postgres/pv-data-postgres/` |
| DB (sdb) | PG 14, 4 테이블 + 2 MV | `/mnt/iscsi/postgres/demand-postgres/` |
| ETL | one-shot Python (parquet + GeoJSON → PostGIS) | `backend/app/db/load_data.py` |
| Docker | 4 서비스 (db, etl, backend, frontend) | `generator_next/ui/docker-compose.yml` |

---

## 핵심 결정 사항 (Cross-Phase)

| 결정 | 선택 | 근거 |
|------|------|------|
| DB 통합 위치 | sdc (`/mnt/iscsi-renewable`) | PostGIS 이미 설치, PG 16 최신 버전, 용량 여유 (92GB 남음) |
| DB명 | `energy_hub` (신규 생성) | 기존 `pv_profile`과 분리하여 안전한 마이그레이션 |
| 마이그레이션 방식 | `pg_dump` 텍스트 포맷 → `psql` 로드 | PG 14→16 호환, 스키마 조정 가능 |
| API 버전 | `/api/v1/` 프리픽스 도입 | 기존 `/api/` 유지하면서 신규 통합 API 병행 |
| 프론트엔드 접근 | 기존 코드 점진적 리팩토링 | 전면 재작성 대비 리스크 낮음, 기존 패턴 활용 |
| 폴링 → WebSocket | Phase 1~4는 HTTP 폴링, Phase 5에서 전환 | 안정성 우선, 아키텍처적 분리는 미리 준비 |
