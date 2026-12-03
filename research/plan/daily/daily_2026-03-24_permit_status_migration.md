# 전기사업허가 현황 전환 작업 정리
## 2026-03-24 기준 PRD + 진행 현황

> 작성일: 2026-03-24
> 목적: 프론트/DB의 기준축을 `RPS 발전소현황`에서 `recloud 전기사업허가 현황`으로 전환하기 위한 오늘까지의 작업 내용을 정리한다.

---

## 1. 오늘 정리한 핵심 결론

1. `pv_facility`와 직접 비교해야 하는 집계축은 `RPS 발전소현황`이 아니라 `전기사업허가 현황`이다.
2. `recloud RPS`와 `recloud 전기사업허가 현황`은 모집단과 집계단위가 달라 직접 비교 기준으로 쓰지 않는다.
3. 메인 비교 기준은 우선 `사업개시`(`engy_2_tot`, `report_cnt_*`)로 잡는다.
4. `RPS`는 당장 삭제하지 않고 보조 지표로만 남긴다.
5. 통합시(수원시, 청주시 등)는 `시 단위 집계`가 맞으므로 구 단위로 억지 분배하지 않는다.

---

## 2. 오늘 완료한 작업

### 2.1 recloud 전기사업허가 현황 수집기 작성

신규 스크립트:
- `research/scripts/crawl_recloud_license.py`

역할:
- `area_code/gugun.do`로 시도별 시군구 코드 조회
- `main/pop_cgg_license.do`로 시군구별 허가/사업개시 현황 수집
- CSV로 저장

출력 위치:
- `research/data/exports/recloud/recloud_license_20260324_021304.csv`
- `research/data/exports/recloud/recloud_license_latest.csv`

수집 결과:
- 총 230건
- 주요 컬럼:
  - `engy_1_tot`, `engy_2_tot`
  - `permit_cnt_1~4`
  - `report_cnt_1~4`
  - `query_code`, `source_code`, `query_type`

### 2.2 전환 PRD 작성

신규 문서:
- `research/plan/main/permit_status_migration_prd_v1.md`

핵심 내용:
- 왜 `RPS` 대신 `전기사업허가 현황`으로 바꿔야 하는지
- DB/API/UI 전환 방향
- 비교 기준을 `사업개시`로 두는 이유
- 시군구/용량구간 비교 뷰 설계 방향

### 2.3 DB 테이블 추가

신규 테이블:
- `recloud_license_status`

추가 파일:
- `etl/schema/energy_hub_ddl.sql`

역할:
- recloud 전기사업허가 현황 CSV의 원본 적재
- 수집일 이력 보존

현재 적재 상태:
- 적재 완료: 230건
- 수집일: 2026-03-24

### 2.4 ETL 적재 스크립트 작성

신규 스크립트:
- `etl/load_recloud_license.py`

역할:
- 최신 `recloud_license_*.csv` 읽기
- `recloud_license_status` 적재
- `source_code` 기준 중복 제거

실행 결과:
- `recloud_license_status` 적재 완료: 230건

### 2.5 코드 매핑 MV 생성

신규 MV:
- `mv_recloud_license_region_map`
- `mv_recloud_license_latest`

추가 파일:
- `etl/create_views.sql`

역할:
- recloud 최신 5자리 코드와 현재 `admin_boundary.sig_cd`(구 코드 체계) 사이의 연결 상태를 저장
- 자동 매핑 가능 지역과 보류 지역을 구분

현재 매핑 결과:
- `matched_name`: 216건
- `matched_special`: 2건
- `aggregate_city`: 11건
- `legacy_duplicate`: 1건

즉,
- 최신 뷰 총 230건 중
- `sig_cd`까지 바로 붙은 건 218건
- 별도 처리 필요한 건 12건

---

## 3. 현재 상태 해석

### 3.1 `matched_name`

자동 매핑이 끝난 일반 시군구.

예:
- 종로구
- 강릉시
- 해남군

이 행들은 바로 `admin_boundary`와 조인해서 비교 가능하다.

### 3.2 `matched_special`

이름 또는 코드 특례 처리가 필요한 행.

현재 포함:
1. `미추홀구 -> admin 남구(23030)`
2. `군위군(47720) -> admin 군위군(37310)`

### 3.3 `aggregate_city`

통합시로 집계되는 도시.

현재 포함 11건:
- 수원시
- 성남시
- 안양시
- 안산시
- 고양시
- 용인시
- 청주시
- 천안시
- 포항시
- 창원시
- 전주시

이건 매핑 실패가 아니라 **집계 단위가 시 단위인 상태**다.
즉 `admin_boundary`는 구 단위인데, `recloud 전기사업허가 현황`은 시 단위 총량을 주고 있다.
따라서 지금 단계에서 구별 분배는 하지 않는다.

### 3.4 `legacy_duplicate`

현재 포함 1건:
- `27720 군위군`

이건 대구 편입 이전/이후 코드가 중복으로 남아 있는 레거시 케이스로 보고,
비교 기준에서는 제외 후보로 본다.

---

## 4. 왜 통합시는 시 단위로 남겨야 하는가

오늘 확인한 핵심 사실:
- `recloud 전기사업허가 현황` API는 일부 도시를 구 단위가 아니라 **시 단위 합산값**으로 반환한다.
- 현재 `admin_boundary`는 수원시장안구, 청주시상당구 등 **구 단위**로 저장되어 있다.

따라서 아래와 같은 도시는
- `수원시 -> 장안/권선/팔달/영통`
- `청주시 -> 상당/서원/흥덕/청원`

1:1 매핑이 불가능하다.

현재 결론:
- 이 11건은 `aggregate_city`로 유지
- 억지로 구 단위 분배하지 않음
- 추후 필요 시 별도 분배 규칙을 설계

---

## 5. 프론트/백엔드 관점의 현재 판단

### 5.1 프론트

즉시 바꿔야 하는 것:
- `발전소현황`이라는 표현을 `전기사업허가 현황` 기준으로 바꾸기
- 현재 `pv_facility` 기반 총계는 그대로 두되, 해석 문구를 바로잡기

### 5.2 백엔드

현재 준비된 데이터 소스:
- `recloud_license_status`
- `mv_recloud_license_latest`

즉시 가능한 활용:
- permit/report 총계 조회
- 용량구간별 허가/사업개시 조회
- 매핑된 218개 시군구 기준 비교

아직 남은 것:
- `pv_facility`와 붙이는 비교 뷰
- 통합시 11건 처리 전략
- 프론트 API 교체

---

## 6. 오늘까지의 수치 요약

### 6.1 상세 설비 DB
- `pv_facility` 전체: 119,558
- `pv_facility` 좌표 보유: 114,840
- `pv_facility` 정상가동: 111,155

### 6.2 recloud 전기사업허가 현황
- 허가 총계: 270,936
- 사업개시 총계: 171,332
- 적재 행수: 230

### 6.3 코드 매핑 결과
- 전체 최신 행: 230
- `sig_cd` 매핑 완료: 218
- 통합시/레거시 등 보류: 12

---

## 7. 다음 작업 우선순위

### Phase 1. 비교 뷰 생성

신규 뷰 목표:
- `mv_sigungu_permit_compare`

포함 내용:
- `recloud 사업개시 수`
- `recloud 허가 수`
- `pv_facility 전체 건수`
- `pv_facility 정상가동 건수`
- `pv_facility 정상가동+좌표보유 건수`
- 용량구간별 비교 컬럼

단, v1에서는 우선 `matched_name + matched_special`만 대상으로 한다.

### Phase 2. 프론트 교체

1. 라벨 변경
- `발전소현황` -> `전기사업허가 현황`

2. 비교 기준 교체
- `RPS` 직접 비교 제거
- `permit/report` 기준 비교로 이동

### Phase 3. 통합시 처리 정책

선택지:
1. 시 단위 별도 카드/표로 유지
2. 비교표에서 별도 섹션으로 분리
3. 추후 구별 분배 규칙 설계

현재 권장:
- 시 단위 별도 취급
- 당장은 구별 분배 안 함

---

## 8. 오픈 이슈

1. `aggregate_city` 11건을 프론트에서 어떻게 보여줄지
2. `legacy_duplicate` 27720 군위군을 완전히 제외할지
3. 비교 뷰를 `사업개시 기준`만 우선 제공할지, `허가 기준`도 같이 넣을지
4. `mv_sigungu_summary`의 기존 `RPS` 컬럼을 언제 메인 지표에서 내릴지

---

## 9. 현재 결론

오늘 기준으로는 아래까지 끝난 상태다.

- recloud 전기사업허가 현황 수집기 작성 완료
- CSV 생성 완료
- DB 원본 테이블 적재 완료
- 코드 매핑 MV 생성 완료
- 통합시/특례/중복 케이스 분리 완료

즉 다음부터는
**데이터 수집/적재가 아니라 비교 뷰와 프론트 전환 작업**으로 넘어가면 된다.
