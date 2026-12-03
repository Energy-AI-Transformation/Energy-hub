# KEPCO 계통접속 크롤링 + 전기사업허가 비교 작업 정리
## 2026-03-24 작업 기록

> 작성일: 2026-03-24
> 목적: KEPCO 계통접속 용량 API 리버스 엔지니어링, 전국 크롤링 파이프라인 구축, data.go.kr vs recloud 전기사업허가 비교 CSV 생성

---

## 1. KEPCO 계통접속 용량 API 리버스 엔지니어링

### 1.1 대상

- 한전ON: `https://online.kepco.co.kr/EWM092D00`
- WebSquare 기반 SPA (Inswave)
- 주소 입력 → 해당 위치의 변전소/주변압기/배전선로 접속용량 조회 서비스

### 1.2 분석 과정

1. `curl`로 HTML 확인 → WebSquare SPA, 서버가 모든 URL에 같은 셸 반환
2. Playwright로 실제 브라우저 띄워 네트워크 요청 캡처
3. WebSquare 페이지 XML 경로 발견: `/ui/ew/cpct/EWM092D00.xml`
4. XML 내 `xf:submission` 태그에서 API 엔드포인트 4개 추출
5. Playwright로 충청북도 제천시 전체 검색 플로우 실행 → 요청/응답 완벽 캡처

### 1.3 발견한 API 엔드포인트

| # | URL | 용도 | 메서드 |
|---|-----|------|--------|
| 1 | `/ew/cpct/retrieveAddrInit` | 시도 목록 | POST |
| 2 | `/ew/cpct/retrieveAddrGbn` | 주소 계단식 조회 (gbn 0~4) | POST |
| 3 | `/ew/cpct/retrieveMeshNo` | **계통정보 조회 (핵심)** | POST |
| 4 | `/ew/cpct/retrieveDl` | 배전선로 상세 | POST |

### 1.4 필수 헤더

```
Content-Type: application/json; charset="UTF-8"
submissionid: mf_wfm_layout_sbm_retrieveMeshNo
```

`submissionid` 헤더 없으면 에러 반환. WebSquare 프레임워크 특유의 요구사항.

### 1.5 주소 계단식 조회 (gbn)

| gbn | 요청 키 | 응답 |
|-----|---------|------|
| 0 | `addr_do` | 시/군 목록 (ADDR_SI) |
| 1 | + `addr_si` | 구 목록 (ADDR_GU) |
| 2 | + `addr_gu` | 읍면동 목록 (ADDR_LIDONG) |
| 3 | + `addr_lidong` | 리 목록 (ADDR_LI) |
| 4 | + `addr_li` | 번지 목록 (ADDR_JIBUN) |

KEPCO 주소 체계는 표준 행정주소와 다름:
- 군 단위는 `시` 드롭다운에 `-기타지역`으로 표시 → 구 단위에서 군명 나옴
- 예: 충청북도 → 시: `-기타지역` → 구: `괴산군` → 읍면동: `감물면`

### 1.6 retrieveMeshNo 응답 데이터

```json
{
  "dlt_resultList": [{
    "SUBST_NM": "제천",        // 변전소명
    "SUBST_CD": "4596",        // 변전소코드
    "SUBST_PWR": "101869",     // 변전소 접속용량 (kW)
    "SUBST_CAPA": 0,           // 변전소 접속기준용량
    "G_SUBST_CAPA": "69838",   // 접속계획반영 용량
    "MTR_NO": "1",             // 주변압기 번호
    "MTR_PWR": "34060",        // 주변압기 접속용량
    "DL_NM": "동현",           // 배전선로명
    "DL_CD": "12",             // 배전선로코드
    "DL_PWR": 8665,            // 배전선로 접속용량
    "DL_CAPA": 13000,          // 배전선로 기준용량
    "G_DL_CAPA": "7322"        // 접속계획반영 용량
  }]
}
```

핵심 파생값: **배전선로 여유용량** = `DL_CAPA - DL_PWR` (음수면 포화)

---

## 2. 전국 크롤러 구축 및 실행

### 2.1 크롤러

- 스크립트: `research/scripts/crawl_kepco_grid.py`
- 방식: aiohttp 비동기, 코루틴 17개 (시도별), 세마포어 10, 딜레이 3초
- 재개 가능: 읍면동 단위 체크포인트 (이미 수집된 읍면동 자동 스킵)
- 저장: `energy-hub-db` (NAS) → `research.kepco_grid` 테이블

### 2.2 DB 테이블

```sql
research.kepco_grid (
    addr_do, addr_si, addr_gu, addr_lidong, addr_li, addr_jibun,  -- 주소
    subst_nm, subst_cd, subst_pwr, subst_capa, g_subst_capa,      -- 변전소
    mtr_no, mtr_pwr, mtr_capa, g_mtr_capa,                        -- 주변압기
    dl_nm, dl_cd, dl_pwr, dl_capa, g_dl_capa,                     -- 배전선로
    vol_1, vol_2, vol_3,                                           -- 전압
    crawled_at,                                                    -- 수집일시
    UNIQUE(addr_do, addr_si, addr_gu, addr_lidong, addr_li, addr_jibun)
)
```

### 2.3 크롤링 현황 (2026-03-24 08:00 기준)

- 경과: ~10시간
- API 호출: ~117,000건
- DB 저장: **104,470건**
- 변전소: **80개**
- 배전선로: **379개**
- 읍면동: 133개
- 에러: 1건 (무시 가능)
- 속도: 3.3건/초 (안정)
- 전국 17개 시도 동시 수집 중

### 2.4 데이터 검증 결과

- 같은 읍면동 내에서도 번지에 따라 배전선로가 다름 확인
- OSM 변전소와 이름 매칭률 **85%** (KEPCO `장연` → OSM `장연변전소`)
- 개폐소(SA)는 매칭 실패 (OSM에 다른 카테고리)
- 배전선로 포화 사례 확인: 장연변전소 DL_PWR(13,367) > DL_CAPA(13,000) = 여유 -367kW

### 2.5 실행 방법

```bash
# 전국 크롤링 (백그라운드)
nohup uv run python research/scripts/crawl_kepco_grid.py --concurrency 10 --delay 3 > /tmp/kepco_crawl.log 2>&1 &

# 특정 시도만
uv run python research/scripts/crawl_kepco_grid.py --sido 충청북도

# 진행 확인
tail -5 /tmp/kepco_crawl.log
```

---

## 3. OSM 인프라 데이터 분석

### 3.1 송배전선 (power_line)

| 구분 | 건수 | 연장 |
|------|------|------|
| line (가공선) | 3,844 | 19,205km |
| cable (지중선) | 489 | 1,034km |
| minor_line | 352 | 206km |
| **합계** | **4,685** | **20,445km** |

전압별:
- 345kV: 952건 (초고압 송전)
- 154kV: 2,391건 (고압 송전)
- **22.9kV: 83건** (배전선 — 거의 없음!)

### 3.2 변전소 (substation)

- 총: 1,185건
- 이름 있음: 817건 (69%)
- distribution(배전): 638건
- traction(철도): 212건 (태양광 무관)
- transmission(송전): 120건

### 3.3 핵심 결론

OSM은 송전망(154kV+)은 잘 잡혀있지만, **배전망(22.9kV)은 83건뿐**으로 거의 없음.
태양광 접속에 중요한 배전망 정보는 **KEPCO 크롤 데이터가 유일한 소스**.

---

## 4. data.go.kr vs recloud 전기사업허가 비교

### 4.1 비교 CSV 생성

- 출력: `research/data/exports/permit_compare_20260324.csv`
- 230행 (direct 219 + city_aggregate 11)
- 시도명 + 시군구명 기반 매칭 (코드 체계가 다르므로)
- 미추홀구 → 남구 변환 처리

### 4.2 전체 수치

| 항목 | 건수 |
|------|------|
| recloud 사업개시 총계 | 171,332 |
| pv_facility 정상가동 | 106,243 |
| **누락 (사업개시 - 정상가동)** | **65,089 (38%)** |

### 4.3 역전 현상 (pv > 사업개시): 31개 시군구

대표 사례:
- 남원시: 사업개시 3,578 vs pv 5,377 (pv가 1,799건 더 많음)
- 진안군: 사업개시 1,305 vs pv 2,197
- 화성시: 사업개시 2,919 vs pv 3,780

원인:
1. **pv_facility CSV가 더 최신** (2025년 기준) — recloud 사업개시보다 늦게 수집
2. **사업개시 신고 누락/지연** — 실제 가동 중인데 사업개시 미신고
3. **모집단 정의 차이** — "정상가동"과 "사업개시"의 기준이 다름

### 4.4 코드 매핑 이슈

- admin_boundary: 옛 코드체계 (11=서울, 21=부산)
- recloud: 신 코드체계 (11=서울, 26=부산)
- → 코드 직접 매칭 불가, **시도명+시군구명** 기반 매칭 사용
- 중복 이름 (중구 6개, 동구 6개 등) → 시도 prefix로 해결

### 4.5 통합시 처리

11개 통합시 (수원, 성남, 안양, 안산, 고양, 용인, 청주, 천안, 포항, 창원, 전주):
- recloud는 시 단위 합산값 반환
- pv_facility는 구 단위로 분리 가능
- 비교 시 pv도 구 합산하여 시 단위로 비교
- `match_type=city_aggregate`로 표기

### 4.6 비교 CSV 컬럼

```
sido, sigungu, sig_cd, recloud_code, match_type,
permit_total, report_total,                          -- recloud 허가/사업개시
permit_1~4, report_1~4,                              -- 용량구간별
pv_total, pv_active, pv_coord,                       -- data.go.kr
pv_bin1~4,                                           -- 용량구간별
missing_total, missing_bin1~4                        -- 누락 (사업개시 - pv정상)
```

---

## 5. 배전망 서비스 영역 추정 구상

### 5.1 방법론

KEPCO 크롤 완료 후:
1. 주소 → 좌표 변환 (지오코딩)
2. 배전선로별 좌표 클러스터링
3. Voronoi / Convex Hull → 서비스 영역 폴리곤
4. OSM 변전소 좌표 매칭

### 5.2 참고 논문

- Sheridan et al. (2024) "Estimating primary substation boundaries" — Applied Energy
- Melo et al. (2022) "Ensembles of realistic power distribution networks" — PNAS

### 5.3 추정 가능/불가능

- ✓ 변전소 위치 + 접속용량 + 여유용량
- ✓ 배전선로 서비스 영역 (커버리지)
- ✓ 배전선로별 포화도
- ✗ 배전선 물리적 경로 (도로 기반 추정만 가능)

---

## 6. 연구계획서 v6 작성

- 파일: `research/plan/main/research_v6.md`
- KEPCO 계통접속 데이터 통합 + 배전망 서비스 영역 추정 반영
- 계통 공변량 5개 신규 정의: `dl_capacity`, `dl_available`, `subst_saturation`, `dl_saturation`, `grid_connectable`
- 기존 v5 프레임(XGBoost + multinomial allocation) 유지, 공변량만 확장

---

## 7. 환경 설정

### 7.1 Context7 MCP 추가

```bash
claude mcp add context7 -- npx -y @upstash/context7-mcp@latest
```

- 프로젝트 로컬 설정 (`/mnt/nvme/Energy-hub` 전용)
- 공식 문서 실시간 조회 가능

### 7.2 claude-code-router

- 설치 후 제거 — Claude 모델 간 자동 분배 목적이었으나, 외부 provider(DeepSeek 등) 라우팅용이라 목적에 안 맞음
- Claude 내 모델 전환은 `/model` 또는 subagent `model` 파라미터로 수동 처리

---

## 8. 현재 상태 요약

| 작업 | 상태 | 비고 |
|------|------|------|
| KEPCO API 리버스 엔지니어링 | ✅ 완료 | 4개 엔드포인트 확인 |
| 전국 크롤러 구축 | ✅ 완료 | `crawl_kepco_grid.py` |
| 전국 크롤링 실행 | 🔄 진행중 | ~104K건, 백그라운드 nohup |
| OSM 인프라 분석 | ✅ 완료 | 배전선 83건뿐 확인 |
| KEPCO-OSM 매칭 테스트 | ✅ 완료 | 85% 매칭률 |
| 비교 CSV 생성 | ✅ 완료 | `permit_compare_20260324.csv` |
| 연구계획서 v6 | ✅ 완료 | 계통 공변량 추가 |
| Context7 MCP | ✅ 완료 | 프로젝트 로컬 |

---

## 9. 다음 작업

1. KEPCO 크롤링 완료 대기 (수일)
2. 비교 CSV 역전 현상 원인 정밀 분석 (남원시 등)
3. `rps_utilization` 기반 UI를 `recloud_license_status` 기반으로 교체
4. 크롤 완료 후 배전선로 서비스 영역 Voronoi 생성
5. `build_covariates.py`에 계통 공변량 추가

---

## 10. 오픈 이슈

1. pv_facility가 사업개시보다 많은 31개 시군구 — 비교 시 `max(0, missing)` 처리 필요
2. 남원시 5,373건 vs recloud 3,578건 원인 규명 필요 (시점? 모집단?)
3. KEPCO 크롤 완료 예상 시간 — 딜레이 3초 기준 수일
4. KEPCO 주소체계와 pv_facility 지번주소 매칭 전략 미정
5. 배전선로 포화 데이터의 복원(reconstruction) vs 신규입지(siting)에서의 해석 차이
