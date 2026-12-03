# PV 누락 위치 복원을 위한 연구계획서 v6
## KEPCO 계통접속 데이터 통합 + 배전망 서비스 영역 추정

> **v6 변경사항**:
> 1. KEPCO 계통접속 용량 데이터 수집 파이프라인 추가 (리버스 엔지니어링 완료, 크롤링 진행중)
> 2. 계통 공변량 5개 신규 추가 (`dl_capacity`, `dl_available`, `subst_saturation`, `dl_saturation`, `grid_connectable`)
> 3. 배전망 서비스 영역 추정 방법론 추가 (Voronoi partitioning)
> 4. OSM 인프라 데이터 정밀 분석 결과 반영
> 5. data.go.kr vs recloud 모집단 차이 정리 (전기사업허가 vs RPS 설비확인)

---

## 1. 연구 목적

시군구별 공식 PV 총량은 알려져 있지만 모든 설치의 정확한 좌표가 공개되지 않은 상황에서, 일부 관측된 실제 PV 점자료와 GIS 공변량을 이용하여 **누락된 PV 위치를 격자 단위로 복원**하는 **spatial reconstruction / spatial allocation** 연구.

**v6 핵심 추가**: KEPCO 계통접속 데이터를 공변량에 포함하여, **배전선로 여유용량(grid capacity constraint)**을 반영한 현실적인 입지 적합성 평가.

---

## 2. 핵심 문제 정의

시군구 $r$ 에 대해:

$$U_r = N_r - n_r^{obs}$$

- $N_r$: 공식 PV 총량 (**recloud RPS 기준 195,486개소** — 아래 §4 참조)
- $n_r^{obs}$: point layer에서 관측된 PV 개수 (data.go.kr 114,840건, 좌표 보유)
- $U_r$: 시군구 내부 격자들에 배분할 누락 개수

---

## 3. 데이터 소스 및 모집단 정의

### 3.1 data.go.kr 전기사업허가 현황

| 항목 | 값 |
|------|---|
| 총 건수 | 119,558건 |
| 정상가동 | 111,155건 (93%) |
| 좌표 보유 | 114,840건 (96%) |
| 설비용량 | 119,547건 (~100%) |
| 지번주소 | 93,159건 (78%) |

**설비용량 분포 (정상가동):**

| 구간 | 건수 | 비율 | 총용량 |
|------|------|------|--------|
| 100kW 미만 | 90,955 | 81.8% | 7,337 MW |
| 100~500kW | 15,122 | 13.6% | 4,557 MW |
| 500~1000kW | 4,416 | 4.0% | 3,913 MW |
| 1~3MW | 629 | 0.6% | 1,099 MW |
| 3MW 이상 | 23 | 0.02% | 오기 데이터 포함 |

> **주의**: 10MW 초과 11건은 오기 데이터 (예: 경천5호 3,630,562,275kW). 전처리 시 필터 필요.

### 3.2 recloud RPS 발전설비

| 항목 | 값 |
|------|---|
| 총 개소 | 195,486건 |
| 총 설비용량 | 30,291,747 kW (30.3 GW) |
| 단위 | 시군구별 집계 (개별 발전소 아님) |
| 포함 범위 | RPS 설비확인 완료 전체 (사업용 + 자가소비용) |

### 3.3 모집단 차이 (핵심)

| | data.go.kr 전기사업허가 | recloud RPS 설비확인 |
|---|---|---|
| **관할** | 산업부/지자체 | 한국에너지공단 |
| **기준** | 전기사업법상 사업용 허가 | 신재생에너지법상 REC 발급 대상 |
| **대상** | **사업용만** | **사업용 + 자가용** |
| **건수** | 111,155 (정상가동) | 195,486 |
| **커버율** | RPS 대비 약 **57%** | 100% (기준) |

**검증 (단양군 사례):**

| 구간 | recloud 허가 | data.go.kr | 비율 |
|------|-------------|-----------|------|
| 100kW 미만 | 489 | 236 | 48% |
| 100~500kW | 140 | 51 | 36% |
| 500~1000kW | 87 | 25 | 29% |
| 합계 | 729 | 312 | **43%** |

> data.go.kr은 지자체 업로드 의존 → 시군구별 커버율 편차 큼.
> $N_r$ 산정 시 **recloud RPS cnt를 기준**으로 사용해야 함.

### 3.4 recloud 전기사업허가 API

```
POST https://recloud.energy.or.kr/main/pop_cgg_license.do
Body: code={시군구코드5자리}

응답:
{
  "area2_term": "단양군",
  "permit_cnt_1": "489",   // 100kW 미만 허가
  "report_cnt_1": "321",   // 100kW 미만 사업개시
  "permit_cnt_2": "140",   // 100~500kW 허가
  ...
}
```

→ 시군구별 용량 구간별 허가/사업개시 건수 확보 가능.

---

## 4. KEPCO 계통접속 데이터 (v6 신규)

### 4.1 데이터 소스

한전ON (`online.kepco.co.kr`) EWM092D00 페이지의 계통접속 용량 조회 API를 리버스 엔지니어링하여 수집.

**API 엔드포인트:**

| # | 엔드포인트 | 용도 | 메서드 |
|---|-----------|------|--------|
| 1 | `/ew/cpct/retrieveAddrInit` | 시도 목록 | POST |
| 2 | `/ew/cpct/retrieveAddrGbn` | 주소 계단식 조회 (gbn 0~4) | POST |
| 3 | `/ew/cpct/retrieveMeshNo` | **계통정보 조회** | POST |
| 4 | `/ew/cpct/retrieveDl` | 배전선로 상세 | POST |

**필수 헤더:**
```
Content-Type: application/json; charset="UTF-8"
submissionid: mf_wfm_layout_sbm_retrieveMeshNo
```

### 4.2 수집 데이터 스키마

`research.kepco_grid` 테이블:

| 컬럼 | 타입 | 설명 |
|------|------|------|
| addr_do~addr_jibun | TEXT | 주소 (시도/시/구/동/리/번지) |
| subst_nm / subst_cd | TEXT | 변전소명 / 코드 |
| subst_pwr | NUMERIC | 변전소 접속용량 (kW) |
| subst_capa | NUMERIC | 변전소 접속기준용량 |
| g_subst_capa | NUMERIC | 접속계획 반영 용량 |
| mtr_no | TEXT | 주변압기 번호 |
| mtr_pwr / mtr_capa / g_mtr_capa | NUMERIC | 주변압기 접속/기준/계획 용량 |
| dl_nm / dl_cd | TEXT | 배전선로명 / 코드 |
| dl_pwr | NUMERIC | 배전선로 접속용량 |
| dl_capa | NUMERIC | 배전선로 기준용량 |
| g_dl_capa | NUMERIC | 접속계획 반영 용량 |

### 4.3 크롤러 현황

- **스크립트**: `research/scripts/crawl_kepco_grid.py`
- **방식**: aiohttp 비동기, 코루틴 17개 (시도별), 세마포어 10, 딜레이 3초
- **진행**: 전국 크롤링 중 (2026-03-24 기준 ~35,000건, 변전소 46개, 에러 0건)
- **예상 완료**: ~50만건, 2~3일 소요
- **재개 가능**: 읍면동 단위 체크포인트 (이미 수집된 읍면동 자동 스킵)
- **저장**: `energy-hub-db` (NAS `/mnt/iscsi-renewable`, port 5437) → `research.kepco_grid`

### 4.4 OSM 인프라 데이터와의 관계

| 데이터 | OSM | KEPCO |
|--------|-----|-------|
| 변전소 위치 (좌표) | ✓ 1,185건 | ✗ (주소만) |
| 변전소 이름 | ✓ 817건 (69%) | ✓ 전수 |
| 송전선 경로 (154kV+) | ✓ 19,205km | ✗ |
| 배전선 경로 (22.9kV) | △ 83건 (거의 없음) | ✗ |
| 배전선로 연결 토폴로지 | ✗ | ✓ (주소→배전선로→변전소) |
| 접속용량/여유용량 | ✗ | ✓ |

**이름 매칭률**: KEPCO 변전소명 + "변전소" → OSM substation 매칭 **85%** 성공.
- `장연` → `장연변전소` ✓
- `남대전SA` → 매칭 실패 (개폐소, OSM에 다른 카테고리)

**OSM 송배전선 한계:**

| 전압 | OSM 건수 | 비고 |
|------|---------|------|
| 345kV (초고압) | 952 | 잘 잡혀있음 |
| 154kV (고압) | 2,391 | 잘 잡혀있음 |
| **22.9kV (배전)** | **83** | 거의 없음 — 태양광 접속 구간 |

→ 배전망 정보는 KEPCO 크롤 데이터가 **유일한 소스**.

---

## 5. 배전망 서비스 영역 추정 (v6 신규)

### 5.1 방법론

KEPCO 크롤 완료 후, 주소-변전소/배전선로 매핑 데이터를 이용하여 배전망 토폴로지를 추정.

**파이프라인:**

```
1. KEPCO 크롤 완료 (주소 → 변전소/배전선로)
2. 주소 → 좌표 변환 (Kakao 지오코딩 or pv_facility 기존 좌표 활용)
3. 배전선로별 좌표 클러스터링
4. Voronoi / Convex Hull → 배전선로 서비스 영역 폴리곤
5. OSM 변전소 좌표 매칭 → 서비스 영역 중심 연결
6. 500m 격자에 배전선로 속성 조인
```

**참고 문헌:**
- Sheridan et al. (2024) "Estimating primary substation boundaries" — Voronoi 파티셔닝으로 변전소 서비스 경계 추정 (Applied Energy)
- Melo et al. (2022) "Ensembles of realistic power distribution networks" — 도로망+건물 데이터로 배전망 합성 (PNAS)

### 5.2 추정 가능 범위

| 항목 | 가능 여부 | 방법 |
|------|----------|------|
| 변전소 서비스 영역 | ✓ | 주소 클러스터 → Voronoi |
| 배전선로 서비스 영역 | ✓ | 동일 배전선로 주소 → Convex Hull |
| 변전소 위치 | ✓ | OSM 매칭 (85%) |
| 배전선 물리적 경로 | ✗ | 도로 기반 추정만 가능 (참고용) |
| 배전선로 여유용량 | ✓ | `dl_capa - dl_pwr` |

### 5.3 개폐소(SA) 처리

KEPCO API에서 `남대전SA`, `대저SA` 등 개폐소도 변전소 필드로 반환됨.
개폐소는 전압 변환 없이 배전선로를 분기/차단하는 시설이며, **태양광 접속 가능**.
변전소와 동일하게 처리하되, `subst_nm` 접미사 `SA`로 구분.

---

## 6. 공변량 선정 (v5 기반 + v6 추가)

### 6.1 기존 공변량 (v5 유지)

$$x_g^{base} = \left(\text{GHI},\ \text{slope},\ \text{aspect\_cos},\ \text{elevation},\ \text{LULC},\ \log(d_{road}),\ \log(d_{powerline}),\ \log(d_{substation}),\ \log(d_{urban}),\ \rho_{road},\ \phi_{dev},\ \phi_{urban}\right)$$

### 6.2 계통 공변량 (v6 신규 — 5개)

| 변수 | 산출 방법 | 단위 | 의미 |
|------|----------|------|------|
| `dl_capacity` | 격자 소속 배전선로의 `dl_capa` | kW | 배전선로 기준용량 |
| `dl_available` | `dl_capa - dl_pwr` | kW | **배전선로 여유용량** (핵심) |
| `subst_saturation` | `subst_pwr / subst_capa` | 비율 | 변전소 포화율 |
| `dl_saturation` | `dl_pwr / dl_capa` | 비율 | 배전선로 포화율 |
| `grid_connectable` | `dl_available > 0` ? 1 : 0 | 이진 | 접속 가능 여부 |

### 6.3 확장 공변량 벡터

$$x_g = x_g^{base} \cup \left(\text{dl\_capacity},\ \text{dl\_available},\ \text{subst\_saturation},\ \text{dl\_saturation},\ \text{grid\_connectable}\right)$$

**기대 효과:**
- `dl_available`은 기존 논문에서 사용하지 못한 **실제 계통 제약** 반영
- `grid_connectable = 0`인 격자는 사실상 신규 태양광 설치 불가 → Hard mask 후보
- Wang et al. (2025) [M6]에서 `dist_powerline`, `dist_substation`이 SHAP 1·2위 → 거리뿐 아니라 **용량**까지 반영하면 설명력 대폭 향상

### 6.4 격자-배전선로 매핑 방법

```sql
-- 500m 격자 centroid → KEPCO 서비스 영역 조인
-- (Voronoi 폴리곤 생성 후)
UPDATE research.grid_master g
SET dl_capacity = k.dl_capa,
    dl_available = k.dl_capa - k.dl_pwr,
    subst_saturation = k.subst_pwr / NULLIF(k.subst_capa, 0),
    dl_saturation = k.dl_pwr / NULLIF(k.dl_capa, 0),
    grid_connectable = CASE WHEN k.dl_capa - k.dl_pwr > 0 THEN 1 ELSE 0 END
FROM research.kepco_grid_voronoi v
JOIN research.kepco_grid k ON v.dl_cd = k.dl_cd AND v.subst_cd = k.subst_cd
WHERE ST_Within(g.centroid_5179, v.geom);
```

---

## 7. 메인 프레임 (v5 유지)

$$\text{Observed PV points} + \text{GIS covariates (확장)} \rightarrow s_g = f_\theta(x_g) \rightarrow p_{rg} \rightarrow \text{multinomial allocation}$$

1. **학습**: 관측된 PV 위치 ($y_g = 1$) vs 비관측 ($y_g = 0$) → XGBoost/LightGBM 이진 분류
2. **점수화**: 모든 격자에 적합성 점수 $s_g$ 부여
3. **정규화**: 시군구 내 $p_{rg} = s_g / \sum_{g \in r} s_g$
4. **배분**: $U_r$개를 확률 $p_{rg}$로 multinomial allocation

---

## 8. 실행 계획

### Phase 1: 데이터 수집 (진행중)

| 작업 | 상태 | 비고 |
|------|------|------|
| KEPCO 계통접속 크롤링 | 🔄 진행중 | ~35,000건/50만건, 2~3일 예상 |
| DEM/slope/aspect | ✅ 완료 | SRTM 30m → slope.tif, aspect_cos.tif |
| OSM 도로 | ✅ 완료 | roads.gpkg 614K건 |
| 토지피복 | ✅ 완료 | DB landcover ~13M행 |
| GHI (일사량) | ⏳ 미수집 | Global Solar Atlas 250m 수동 다운로드 필요 |
| NDVI | ⏳ 미수집 | Sentinel-2 또는 MODIS |
| recloud 시군구별 허가 현황 | ⏳ 미수집 | API 확인 완료, 크롤러 필요 |

### Phase 2: 전처리 + 격자 구축

| 작업 | 상태 | 비고 |
|------|------|------|
| 500m 격자 생성 | ✅ 완료 | research.grid_500m 400,911건 |
| 도로 DB 적재 | ⏳ | load_roads.py |
| 기본 공변량 계산 | ⏳ | build_covariates.py (GHI, slope 등 12개) |
| KEPCO 서비스 영역 생성 | ⏳ | Voronoi partitioning (크롤 완료 후) |
| 계통 공변량 조인 | ⏳ | 격자 ← 서비스 영역 ← kepco_grid |

### Phase 3: 모델링

| 작업 | 비고 |
|------|------|
| XGBoost 이진 분류 학습 | $y_g$ = 관측 PV 유무 |
| SHAP feature importance | 계통 공변량의 기여도 확인 |
| 시군구 총량 제약 배분 | multinomial allocation |
| 검증 | spatial cross-validation (시도 단위 leave-out) |

### Phase 4: 시각화 + 논문

| 작업 | 비고 |
|------|------|
| 배전선로 서비스 영역 지도 | 포화도 색상 (초록→빨강) |
| 변전소별 접속 여유용량 지도 | 클러스터 뷰 |
| 복원된 PV 분포 지도 | 격자 히트맵 |
| UI 통합 (선택) | Energy Hub 대시보드에 레이어 추가 |

---

## 9. 차별점 (기존 연구 대비)

1. **계통 용량 제약 반영**: 기존 AHP/ML 논문은 `dist_substation` (거리)만 사용. 본 연구는 **실제 접속 여유용량**을 공변량으로 포함 → "가깝지만 포화된 변전소" vs "멀지만 여유 있는 변전소" 구분 가능.

2. **배전망 토폴로지 추정**: KEPCO 주소-계통 매핑 + Voronoi → 전국 배전선로 서비스 영역 최초 추정. Sheridan et al. (2024) 방법론의 한국 적용.

3. **다중 데이터 소스 교차 검증**: data.go.kr (개별 좌표) + recloud (시군구 총량) + KEPCO (계통 연결) → 모집단 보정 및 공간 배분의 신뢰도 향상.

---

## 10. 리스크 및 대응

| 리스크 | 영향 | 대응 |
|--------|------|------|
| KEPCO 크롤 중단/차단 | 계통 공변량 불완전 | 읍면동 단위 재개 가능, 딜레이 조절 |
| KEPCO 주소 체계 ≠ 표준 행정주소 | 매핑 실패 | 시군구+읍면동 수준 fuzzy 매칭 |
| 배전선로 서비스 영역 추정 오차 | 격자 속성 부정확 | 같은 읍면동 내 다수 번지 → 다수결 투표 |
| data.go.kr 모집단 불완전 (RPS의 57%) | $n_r^{obs}$ 과소추정 | $N_r$은 recloud 기준, 누락분은 복원 대상 |
| 이상치 (설비용량 오기) | 모델 왜곡 | capacity_kw > 100MW 필터 (11건) |
