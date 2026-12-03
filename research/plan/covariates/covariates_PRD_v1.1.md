# 공변량 계산 PRD v1.1

> **작성일**: 2026-03-21
> **기반**: covariates_PRD_v1.0.md (내부 버전 v1.4, 2026-03-20)
> **변경 사유**: Q&A 리뷰 후 타겟 변수 확장, 설치유형 분리, mask_steep 기준 변경, NDVI 명시적 제외
> **목적**: `research.grid_master` 생성을 위한 90m 해상도 공변량 계산 설계 정의
> **기준 격자(목표)**: `research.grid_90m`
> **대상 스크립트**: `research/scripts/build_grid.py`, `research/scripts/build_covariates.py`, `research/scripts/build_split.py`

---

## v1.0 → v1.1 변경 요약

| # | 변경 항목 | v1.0 | v1.1 | 근거 |
|---|----------|------|------|------|
| 1 | 타겟 변수 | `y_g_obs` (개수)만 | `y_g_obs` + **`y_capa_obs`** (용량 합산, kW) | 수도권 소형 vs 지방 대형 구분 필요 |
| 2 | 설치유형 분리 | 전체 PV 통합 | **`y_ground_obs`** / **`y_rooftop_obs`** 분리 저장 | 옥상/지상 공간패턴 상이 |
| 3 | `mask_steep` 임계값 | 고정 30도 | **데이터 기반 결정** (실측 PV slope 분포 95th percentile) | 30도 근거 부족, 90m 평균 경사 희석 |
| 4 | NDVI | "보류" (애매) | **v1.1에서 명시적 제외** — 1차 모델 잔차 분석 후 v2에서 재검토 | LULC+slope+거리로 충분, 데이터 크기 대비 가성비 낮음 |
| 5 | 1km 맥락 변수 | 3개 고정 | 3개 유지 + **feature importance 후 pruning 가능** 명시 | tabular 모델에 필수이나 과다 시 정리 |
| 6 | OSM PBF | 입력 데이터로 기재 | **도로 추출 완료, 삭제 가능** 메모 추가 | 260MB 절약 가능, 재다운로드 용이 |

---

## 0. 문서 목적

이 문서는 **90m x 90m 격자**를 최종 분석 단위로 사용할 때,
현재 확보한 GIS 데이터로 어떤 공변량을 어떻게 계산할지 정리한 PRD다.

이 연구는 전통적 최적입지 선정이 아니라, **관측된 PV 점자료와 GIS 공변량을 이용한 위치 복원(spatial reconstruction)** 연구다.
따라서 변수 설계는 "이론적으로 가장 좋은 부지"보다 **실제 설치가 나타날 법한 공간 패턴을 설명하는가**를 우선한다.

---

## 1. 분석 단위

### 1.1 최종 해상도

최종 분석 단위는 **90m x 90m 격자 1셀**이다.

- 기준 테이블(목표): `research.grid_90m`
- 계산 좌표계: EPSG:5179
- 저장 좌표계: EPSG:4326 병행 저장

### 1.2 90m를 선택한 이유

90m는 현재 데이터 스택에서 다음 균형점을 제공한다.

- `DEM 30m`를 3 x 3 수준으로 집계할 수 있어 지형 정보 손실이 크지 않다.
- `30m`처럼 점 좌표 오차를 과도하게 학습할 위험은 줄이면서, `500m`보다 훨씬 세밀한 복원이 가능하다.
- 전국 단위 계산량은 크지만, 30m보다는 현실적이다.
- 90m×90m = 8,100m²이므로 소~중규모 PV 부지 1건이 셀 1개에 거의 대응된다. 즉 **PV 점 하나가 격자 하나를 대표**한다고 볼 수 있는 해상도다.

### 1.3 90m 격자 생성 방식

`research.grid_90m`은 다음 절차로 생성한다.

1. `admin_boundary` 시군구 경계를 로드한다.
2. 경계를 EPSG:5179로 변환한다.
3. 전국 bbox를 기준으로 90m x 90m 후보 격자를 생성한다.
4. **격자 중심점(centroid)이 행정구역 내부에 있는 셀만 유지**한다.
5. 중심점이 속한 시군구의 `sig_cd`를 셀에 할당한다.
6. `pv_facility` 점을 격자와 spatial join하여 타겟 변수를 계산한다. **(v1.1 변경: 타겟 4종)**

### 1.4 타겟 변수 설계 (**v1.1 신규**)

기존 `y_g_obs`(PV 개수)만으로는 수도권 옥상 3kW 1건과 지방 대규모 50MW 1건이 동일하게 count=1로 잡힌다.
이를 해결하기 위해 타겟 변수를 4종으로 확장한다.

| 타겟 변수 | 타입 | 정의 | 용도 |
|----------|------|------|------|
| `y_g_obs` | int | 격자 내 전체 PV 개수 | 기본 count 모델 (v1.0 호환) |
| `y_capa_obs` | float | 격자 내 전체 PV 설비용량 합산 (kW) | capacity 가중 모델 |
| `y_ground_obs` | int | 격자 내 지상 설치 PV 개수 | 지상 전용 모델 |
| `y_rooftop_obs` | int | 격자 내 옥상 설치 PV 개수 | 옥상 전용 모델 |

#### 설치유형 분리 근거

- **옥상 PV**: 시가화 지역(110~130) 위에 집중. 건물 밀도·도시화 정도와 강한 상관.
- **지상 PV**: 농지(210, 220)·나지(500)·초지(420) 위에 집중. 경사·접근성·개발가능비율과 강한 상관.
- 두 유형의 **공간 패턴이 근본적으로 다른 현상**이므로, 통합 모델보다 분리 모델이 더 정확할 가능성이 높다.

#### 구현 방식

`pv_facility` 테이블의 설치유형 컬럼(있는 경우)을 기준으로 분류:

```python
# build_grid.py 에서 spatial join 시
y_g_obs      = COUNT(*)
y_capa_obs   = SUM(inst_capa)                          # kW 단위
y_ground_obs = COUNT(*) WHERE inst_type IN ('지상', ...)  # 실제 코드값 확인 필요
y_rooftop_obs = COUNT(*) WHERE inst_type IN ('옥상', ...) # 실제 코드값 확인 필요
```

> **주의**: `pv_facility`의 설치유형 컬럼명과 코드값은 실제 테이블 확인 후 확정. 컬럼이 없으면 `y_ground_obs` / `y_rooftop_obs`는 NULL로 두고, `y_g_obs` + `y_capa_obs`만 사용.

#### 모델 운영 트랙

| 트랙 | 타겟 | 설명 |
|------|------|------|
| A. 전체 count | `y_g_obs` | v1.0 호환 기본 모델 |
| B. 전체 capacity | `y_capa_obs` | 용량 가중 — 지방 대형 부지 패턴 학습 |
| C. 지상 전용 | `y_ground_obs` | 농지/나지/산림 패턴 특화 |
| D. 옥상 전용 | `y_rooftop_obs` | 시가화 지역 패턴 특화 |

4개를 모두 돌릴 필요는 없다. 우선순위는 **A → B → C** 순이며, D는 데이터 품질에 따라 판단.

### 1.5 예상 규모

기존 500m 격자 `400,911셀`을 기준으로 단순 면적비 환산 시,
90m 격자는 약 `(500 / 90)^2 = 30.86배` 증가한다.

| 항목 | 값 |
|------|----|
| 격자 크기 | 90m x 90m |
| 총 격자 수 | 약 12.4M 예상 |
| 시군구 수 | 250 |
| 관측 PV 총합 (`y_g_obs`) | 기존 point 수와 동일한 총합 유지 |
| 관측 PV 용량합 (`y_capa_obs`) | 기존 capacity 합과 동일한 총합 유지 |

이 수치는 실제 생성 후 재검증이 필요하다.

---

## 2. 입력 데이터 현황

### 2.1 파일 기반 데이터

| 경로 | 파일명 | 크기 | 역할 | 비고 |
|------|--------|------|------|------|
| `research/data/raw/` | `dem_korea.tif` | 209MB | SRTM 30m DEM | |
| `research/data/raw/` | `ghi_korea_250m.tif` | 4.2MB | Global Solar Atlas GHI 250m | |
| `research/data/raw/` | `south-korea-latest.osm.pbf` | 260MB | Geofabrik OSM 원본 | **도로 추출 완료, 삭제 가능** |
| `research/data/processed/` | `slope.tif` | 592MB | DEM 기반 slope | |
| `research/data/processed/` | `aspect.tif` | 590MB | DEM 기반 aspect | |
| `research/data/processed/` | `aspect_cos.tif` | 560MB | cos(aspect), 남향=+1 | |
| `research/data/processed/` | `roads.gpkg` | 190MB | OSM 도로 추출 결과 | |

### 2.2 DB 기반 데이터

| 테이블 | 크기 | 행수 | 역할 |
|--------|------|------|------|
| `research.grid_500m` | 187MB | 400,911 | 기존 500m 실험 산출물 (legacy) |
| `research.grid_90m` | 미생성 | 미정 | 90m 기준 신규 생성 예정 |
| `public.pv_facility` | 78MB | 114,840 | 관측 PV 점 원천 (**inst_capa, 설치유형 컬럼 활용**) |
| `public.road` | 404MB | 614,326 | OSM 도로망 |
| `public.power_line` | 1.9MB | 4,685 | 송배전선 |
| `public.substation` | 312KB | 1,185 | 변전소 |
| `public.landcover` | 15GB | 약 13M | 토지피복 중분류 |

### 2.3 아직 없는 데이터

현재 파이프라인에는 아래 데이터가 없다.

- 보호구역 (환경부 환경공간정보서비스 API / 국가공간정보포털)
- 문화재 보호구역 (문화재청 국가문화유산포털 GIS)
- 군사시설 또는 군사보호구역 (국방부 — 비공개 다수)

따라서 이번 버전의 hard mask는 위 레이어를 포함하지 않는다.

> **v1.1 변경**: NDVI는 이 목록에서 제거. v1.1에서는 명시적으로 사용하지 않는다. (사유: 11.2절 참조)

---

## 3. 공통 계산 원칙

### 3.1 좌표계

| 용도 | 좌표계 | 이유 |
|------|--------|------|
| 거리·면적·버퍼 계산 | EPSG:5179 | 미터 단위 계산 |
| 래스터 zonal stats 입력 | EPSG:4326 격자 폴리곤 | 현재 래스터와의 정합 |
| DB 저장 | EPSG:4326 + EPSG:5179 | 시각화와 계산 병행 |

### 3.2 계산 단위 원칙

- 거리 변수는 모두 **격자 중심점 기준 최근접 거리(m)** 로 계산한다.
- 버퍼 변수는 모두 **격자 중심점 기준 반경 1km** 원형 버퍼로 계산한다.
- LULC 변수는 **격자 폴리곤과 landcover polygon의 면적 교차**로 계산한다.
- `lulc_class`는 **격자 내 최대 면적을 차지하는 3자리 중분류 코드**다.
- `developable_ratio` 계열은 모두 `[0, 1]` 비율값이다.

### 3.3 90m 해상도에서의 해석

변수는 3가지 수준으로 나뉜다:

| 수준 | 변수 | 의미 |
|------|------|------|
| **격자 자체 특성** | `slope`, `aspect_cos`, `lulc_class`, `developable_ratio` | 셀 내부의 물리적 조건 |
| **격자 중심점 접근성** | `dist_road`, `dist_major_road`, `dist_powerline`, `dist_substation`, `dist_urban` | 중심점에서 인프라까지 거리 |
| **격자 주변 맥락** | `road_density_1km`, `developable_ratio_1km`, `urban_ratio_1km` | 1km 버퍼 내 주변 구조 |

**주변 맥락 변수가 왜 필요한가**:
일반적인 tabular ML 모델(XGBoost, LightGBM 등)은 각 행(셀)을 독립적으로 본다. 이웃 셀 정보를 자동으로 참조하지 않는다.
따라서 "이 셀 주변이 어떤 환경인지"를 명시적으로 피처로 만들어줘야 한다.
예: 동일한 나지(500) 셀이라도, 주변 1km가 논밭 평야인지 vs 산 한가운데인지에 따라 설치 확률이 전혀 다르다.

> **v1.1 참고**: 1km 맥락 변수 3개는 유지하되, 1차 모델의 feature importance 결과를 보고 기여도가 낮은 변수는 pruning할 수 있다.

즉 90m 모델은 "한 픽셀의 완벽한 좌표 맞히기"라기보다,
**90m 셀 단위의 부지 특성과 중심점 접근성을 동시에 설명하는 모델**로 해석한다.

---

## 4. 현재 걱정되는 부분

90m 전환에서 특히 주의해야 할 리스크는 아래와 같다.

### 4.1 라벨 정밀도

- `pv_facility` 점이 실제 설비 중심을 정확히 찍지 않았을 수 있다.
- 90m는 500m보다 이 오차에 더 민감하다.
- 다만 90m에서는 PV 점 1개 ≈ 격자 1개이므로, 대부분 `y_g_obs`가 0 또는 1이 된다.
- exact-cell accuracy만으로 해석하면 과도하게 엄격할 수 있다.

### 4.2 GHI 해상도 mismatch

- `GHI`는 250m다.
- 따라서 90m 셀 여러 개가 동일하거나 매우 유사한 GHI 값을 공유할 수 있다.
- 즉 90m 전환이 모든 변수의 정밀도를 동시에 높이는 것은 아니다.

### 4.3 centroid distance 해석

- 거리 변수는 셀 전체의 거리라기보다 **중심점의 거리**다.
- 도로가 셀 한쪽 변을 스쳐 지나가도 중심점이 멀면 큰 거리로 계산될 수 있다.
- 해석 문구에서 반드시 "center-based accessibility"라는 점을 분명히 해야 한다.

### 4.4 zero inflation

- 90m에서는 `y_g_obs=0` 셀이 압도적으로 많아진다.
- 이 자체는 문제는 아니지만, 학습/평가 설계를 함께 조정해야 한다.
- 예: class weighting, ranking 관점 평가, region-level allocation 평가.

### 4.5 계산량 폭증

- `public.landcover` 15GB가 가장 큰 병목이다.
- 90m는 500m보다 격자 수가 약 31배 많다.
- 특히 `lulc_class`, `developable_ratio`, `dist_urban`, 1km 버퍼 변수들이 무겁다.

### 4.6 설치유형 분류 품질 (**v1.1 신규**)

- `pv_facility`의 설치유형 컬럼이 존재하는지, 값이 일관적인지 사전 확인 필요.
- 결측이 많으면 ground/rooftop 분리 모델의 신뢰도가 떨어진다.
- 결측률 50% 이상이면 분리 모델 대신 capacity 모델에 집중하는 것이 현실적.

---

## 5. LULC 코드 정의

현재 코드에서 쓰는 주요 토지피복 중분류 3자리 코드는 다음과 같다.

| 범주 | 코드 | 의미 |
|------|------|------|
| 시가화 | `110`, `120`, `130` | 주거, 상업, 공업 |
| 농지 | `210`, `220`, `240` | 밭, 논, 혼합농지 (**실측 38% — 실제 1위 피복**) |
| 산림 | `310`, `320`, `330` | 활엽수림, 침엽수림, 혼합수림 (**실측 21% — 2위**) |
| 개발가능 후보 | `410`, `420`, `430`, `500` | 초지, 관목/기타초지, 나지 |
| 수계·습지·해양 | `610`, `620`, `710`, `720` | 현재 hard mask 대상 |

---

## 6. Hard Mask 설계

### 6.1 현재 hard mask에 포함하는 것

현재 버전의 hard mask는 보수적으로 다음만 포함한다.

- `mask_water`: 수계, 습지, 해양
- `mask_steep`: 평균 slope > **임계값** (**v1.1 변경: 고정 30도 → 데이터 기반 결정**)

최종식:

```python
mask_hard = mask_water * mask_steep
```

### 6.2 mask_steep 임계값 결정 방식 (**v1.1 변경**)

v1.0에서는 30도를 고정 사용했으나, 근거가 부족하다.
90m 셀 평균 경사는 실제 급경사를 희석하므로, 전국 데이터 기반으로 결정한다.

**결정 절차**:

1. `pv_facility` 전체 114,840건의 위치에서 slope 값 추출
2. 실제 PV 설치 위치의 slope 분포(히스토그램) 작성
3. **95th percentile** 값을 기준 임계값으로 채택
4. 전국 격자의 slope 히스토그램과 비교하여 합리성 검증
5. 최종 임계값을 본 문서에 업데이트

```python
# 사전 분석 코드 (build_grid.py 실행 전 또는 별도 스크립트)
pv_slopes = extract_slope_at_pv_locations(pv_facility, slope_tif)
threshold = np.percentile(pv_slopes, 95)
print(f"mask_steep threshold: {threshold:.1f} degrees")
# → mask_steep = 0 if slope_g > threshold else 1
```

> **대안**: hard mask를 아예 안 쓰고, slope 자체를 연속 변수로만 두어 모델이 학습하게 하는 것도 가능. 1차 모델 결과를 보고 판단.

### 6.3 hard mask에 포함하지 않는 것

- `mask_forest`는 계산하되 `mask_hard`에 곱하지 않는다.
- 이유: 복원 연구에서 산림 우세 셀을 일괄 제거하면 실제 혼합 셀 설치 가능성을 과하게 차단할 수 있다.
- 실측 데이터에서도 산림(21.2%)에 PV 설치가 매우 많음.

### 6.4 향후 추가 후보

향후 데이터 확보 시 다음을 추가한다.

- `mask_protected` (환경부 환경공간정보서비스 API / 국가공간정보포털)
- `mask_cultural` (문화재청 국가문화유산포털 GIS)
- `mask_military` (국방부 — 비공개 다수, 확보 어려움)
- `steep_area_ratio` 기반 급경사 마스크

> **참고**: 보호구역/문화재는 EGIS 토지피복(lv2)에 포함되어 있지 않다. 토지피복은 물리적 피복만 분류하며, 보호구역은 별도 데이터셋이다.

---

## 7. 공변량 그룹별 정의

### 7.1 래스터 공변량

#### `ghi`

| 항목 | 내용 |
|------|------|
| 정의 | 90m 격자 내 GHI 평균 |
| 소스 | `ghi_korea_250m.tif` |
| 단위 | kWh/m2/day |
| 계산식 | `ghi_g = mean(GHI pixels intersecting grid g)` |
| 구현식 | `zonal_stats(..., stats=["mean"])` |
| 해석 | 해당 셀의 일사 자원 조건 |
| 걱정되는 부분 | 원본이 250m라 90m보다 거칠다. 인접 셀 간 차이가 작게 나올 수 있다. |

#### `elevation`

| 항목 | 내용 |
|------|------|
| 정의 | 90m 격자 내 평균 고도 |
| 소스 | `dem_korea.tif` |
| 단위 | m |
| 계산식 | `elevation_g = mean(DEM pixels intersecting grid g)` |
| 해석 | 셀의 지형적 위치 |
| 걱정되는 부분 | 단독 설명력은 제한적이고 slope/aspect와 함께 해석해야 한다. |

#### `slope`

| 항목 | 내용 |
|------|------|
| 정의 | 90m 격자 내 평균 경사 |
| 소스 | `slope.tif` |
| 단위 | degree |
| 계산식 | `slope_g = mean(slope pixels intersecting grid g)` |
| 해석 | 설치 난이도, 공사성 |
| hard mask | `mask_steep = 0 if slope_g > THRESHOLD else 1` (**v1.1: 데이터 기반 임계값**) |
| 걱정되는 부분 | 평균 경사만 쓰면 셀 일부 급경사를 놓칠 수 있다. 향후 `steep_area_ratio` 보완 가능. |

#### `aspect_cos`

| 항목 | 내용 |
|------|------|
| 정의 | 90m 격자 내 평균 남향성 |
| 소스 | `aspect_cos.tif` |
| 범위 | [-1, 1] |
| 계산식 | `aspect_cos_g = mean(cos(aspect_i - 180deg))` |
| 해석 | 남향일수록 값이 크다 |
| 걱정되는 부분 | 평지에서는 aspect 자체 의미가 약할 수 있다. slope와 함께 보는 것이 안전하다. |

공통 구현식:

```python
stats = zonal_stats(polygons_4326, raster_path, stats=["mean"], nodata=-9999)
value = stats[i]["mean"]
```

---

### 7.2 거리 공변량

거리 변수는 모두 **격자 중심점 기준 최근접 거리(m)** 로 계산한다.

공통 계산식:

```sql
SELECT g.grid_id,
       (SELECT ST_Distance(g.centroid_5179, ST_Transform(t.geom, 5179))
        FROM {table} t
        {WHERE_CLAUSE}
        ORDER BY g.centroid_5179 <-> ST_Transform(t.geom, 5179)
        LIMIT 1) AS dist
FROM research.grid_90m g
WHERE g.sig_cd = %(sig_cd)s
```

#### `dist_road`

| 항목 | 내용 |
|------|------|
| 정의 | 중심점에서 임의 도로까지 최근접 거리 |
| 대상 | `public.road` 전체 |
| 계산식 | `dist_road_g = min_r d(centroid_g, road_r)` |
| 해석 | 기본 접근성 |
| 걱정되는 부분 | 셀 전체 접근성이 아니라 중심점 접근성이다. 셀 경계의 도로를 과소평가할 수 있다. |

#### `dist_major_road`

| 항목 | 내용 |
|------|------|
| 정의 | 중심점에서 주요 도로까지 최근접 거리 |
| 대상 | `motorway`, `trunk`, `primary`, `secondary` 및 link |
| 계산식 | `dist_major_road_g = min_r d(centroid_g, major_road_r)` |
| 해석 | 대형 장비 진입 및 공사성 |
| 걱정되는 부분 | 도로 등급 정의에 따라 값이 민감하게 달라질 수 있다. |

#### `dist_powerline`

| 항목 | 내용 |
|------|------|
| 정의 | 중심점에서 송배전선까지 최근접 거리 |
| 대상 | `public.power_line` |
| 계산식 | `dist_powerline_g = min_l d(centroid_g, line_l)` |
| 해석 | 계통 연계 비용 |
| 걱정되는 부분 | OSM power_line completeness 한계가 있을 수 있다. |

#### `dist_substation`

| 항목 | 내용 |
|------|------|
| 정의 | 중심점에서 변전소까지 최근접 거리 |
| 대상 | `public.substation` |
| 계산식 | `dist_substation_g = min_s d(centroid_g, substation_s)` |
| 해석 | 대용량 연계 거점 접근성 |
| 걱정되는 부분 | 점 데이터 completeness와 위치 정밀도에 영향받는다. |

#### `dist_urban`

| 항목 | 내용 |
|------|------|
| 정의 | 중심점에서 시가화 지역까지 최근접 거리 |
| 대상 | landcover `110`, `120`, `130` |
| 계산식 | `dist_urban_g = min_u d(centroid_g, urban_u)` |
| 해석 | 도시 외곽/도심 인접성 |
| 걱정되는 부분 | landcover 시점과 PV 설치 시점이 다를 수 있다. |

---

### 7.3 로그 거리 공변량

거리의 긴 꼬리를 줄이기 위해 모두 `log1p` 변환을 추가 저장한다.

계산식:

```python
log_dist_road        = log1p(dist_road)
log_dist_major_road  = log1p(dist_major_road)
log_dist_powerline   = log1p(dist_powerline)
log_dist_substation  = log1p(dist_substation)
log_dist_urban       = log1p(dist_urban)
```

해석:

- 짧은 거리 차이는 더 민감하게
- 매우 긴 거리 차이는 더 완만하게 반영

걱정되는 부분:

- 원시 거리와 로그 거리를 동시에 넣으면 상관성이 높다.
- 트리 모델에서는 문제는 작지만, 선형계열 모델이면 선택적으로 써야 한다.

---

### 7.4 1km 주변 맥락 공변량

이 그룹은 90m 셀 하나보다 넓은 주변 구조를 반영한다.
tabular ML 모델은 이웃 셀 정보를 자동으로 참조하지 않으므로, 주변 맥락을 명시적 피처로 제공해야 한다.

공통 규칙:

- 중심점 기준 반경 1,000m 원형 버퍼
- 분모 = `pi * 1000^2`

#### `road_density_1km`

| 항목 | 내용 |
|------|------|
| 정의 | 1km 버퍼 내 도로 길이 밀도 |
| 계산식 | `road_density_g = sum(length(road intersect buffer_g)) / (pi * 1000^2)` |
| 해석 | 주변 도로망 조밀도 — 도로 바로 옆이지만 주변이 오지인 셀 vs 도로망 촘촘한 지역 구분 |
| 걱정되는 부분 | 90m 셀 기준으로는 매우 넓은 문맥 변수라, 국지 특성을 희석할 수 있다. |

#### `developable_ratio_1km`

| 항목 | 내용 |
|------|------|
| 정의 | 1km 버퍼 내 개발가능 LULC 면적 비율 |
| 계산식 | `developable_ratio_1km_g = sum(area(dev_lulc intersect buffer_g)) / (pi * 1000^2)` |
| 해석 | 주변 개발가능 토지의 연속성 — 나지 한 셀이 산림에 둘러싸인 건지 넓은 평야 일부인지 구분 |
| 걱정되는 부분 | 90m 셀 자체보다 주변 맥락 비중이 커서 해석을 구분해야 한다. |

#### `urban_ratio_1km`

| 항목 | 내용 |
|------|------|
| 정의 | 1km 버퍼 내 시가화 면적 비율 |
| 계산식 | `urban_ratio_1km_g = sum(area(urban_lulc intersect buffer_g)) / (pi * 1000^2)` |
| 해석 | 주변 도시화 정도 — 도시 외곽 전이대 vs 완전 시골 구분 |
| 걱정되는 부분 | 도시 전이대와 도시 핵심부를 모두 큰 버퍼로 섞을 수 있다. |

> **v1.1 참고**: 3개 모두 유지하되, 1차 모델 feature importance에서 기여도가 낮으면 pruning 대상.

---

### 7.5 LULC 기반 공변량

#### `lulc_class`

| 항목 | 내용 |
|------|------|
| 정의 | 셀 내 최대 면적을 차지하는 LULC 코드 |
| 계산식 | `lulc_class_g = argmax_c area(lulc_c intersect grid_g)` |
| 해석 | 지배적 토지이용 |
| 걱정되는 부분 | 단일 대표값이라 혼합 셀 정보를 잃는다. |

#### `developable_ratio`

| 항목 | 내용 |
|------|------|
| 정의 | 셀 내부 개발가능 토지 비율 |
| 계산식 | `developable_ratio_g = area(dev_lulc intersect grid_g) / area(grid_g)` |
| 해석 | 셀 자체 개발 여지 |
| 걱정되는 부분 | LULC 시점 차이에 민감하다. |

#### `mask_forest`

| 항목 | 내용 |
|------|------|
| 정의 | 산림 우세 셀 여부 |
| 계산식 | `mask_forest_g = 0 if lulc_class_g in {310,320,330} else 1` |
| 해석 | 산림 우세 여부를 보는 보조 변수 |
| 걱정되는 부분 | 산림이라는 이유만으로 hard exclusion하지는 않는다. |

---

### 7.6 Feasibility mask 변수

#### `mask_water`

| 항목 | 내용 |
|------|------|
| 정의 | 수계·해양 셀 제외 여부 |
| 계산식 | `mask_water_g = 0 if lulc_class_g in {610,620,710,720} else 1` |
| 걱정되는 부분 | dominant class 기준이라 혼합 셀 처리에 한계가 있다. |

#### `mask_steep`

| 항목 | 내용 |
|------|------|
| 정의 | 급경사 셀 제외 여부 |
| 계산식 | `mask_steep_g = 0 if slope_g > THRESHOLD else 1` (**v1.1: 데이터 기반 임계값**) |
| 걱정되는 부분 | 평균 slope 기준이라 부분 급경사 셀을 놓칠 수 있다. |

#### `mask_hard`

| 항목 | 내용 |
|------|------|
| 정의 | 최종 feasibility mask |
| 계산식 | `mask_hard_g = mask_water_g * mask_steep_g` |
| 해석 | intensity 계산에서 0이면 완전 제외 |
| 걱정되는 부분 | 아직 보호구역, 문화재, 군사 제약이 포함되지 않았다. |

---

## 8. 전체 변수 목록

메타 컬럼:

- `grid_id`
- `sig_cd`
- `split`

타겟 컬럼 (**v1.1 확장**):

| # | 변수명 | 타입 | 설명 |
|---|--------|------|------|
| T1 | `y_g_obs` | int | 관측 PV 전체 개수 |
| T2 | `y_capa_obs` | float | 관측 PV 전체 설비용량 합산 (kW) |
| T3 | `y_ground_obs` | int | 지상 설치 PV 개수 |
| T4 | `y_rooftop_obs` | int | 옥상 설치 PV 개수 |

모델용 컬럼:

| # | 변수명 | 타입 | 설명 |
|---|--------|------|------|
| 1 | `ghi` | float | 90m 셀 평균 GHI |
| 2 | `elevation` | float | 90m 셀 평균 고도 |
| 3 | `slope` | float | 90m 셀 평균 경사 |
| 4 | `aspect_cos` | float | 90m 셀 평균 남향성 |
| 5 | `dist_road` | float | 중심점 기준 전체 도로 최근접 거리 |
| 6 | `dist_major_road` | float | 중심점 기준 주요 도로 최근접 거리 |
| 7 | `dist_powerline` | float | 중심점 기준 송배전선 최근접 거리 |
| 8 | `dist_substation` | float | 중심점 기준 변전소 최근접 거리 |
| 9 | `dist_urban` | float | 중심점 기준 시가화 지역 최근접 거리 |
| 10 | `log_dist_road` | float | `log1p(dist_road)` |
| 11 | `log_dist_major_road` | float | `log1p(dist_major_road)` |
| 12 | `log_dist_powerline` | float | `log1p(dist_powerline)` |
| 13 | `log_dist_substation` | float | `log1p(dist_substation)` |
| 14 | `log_dist_urban` | float | `log1p(dist_urban)` |
| 15 | `road_density_1km` | float | 1km 내 도로망 밀도 |
| 16 | `developable_ratio_1km` | float | 1km 내 개발가능 비율 |
| 17 | `urban_ratio_1km` | float | 1km 내 시가화 비율 |
| 18 | `lulc_class` | varchar(3) | 지배적 토지피복 |
| 19 | `developable_ratio` | float | 셀 내부 개발가능 비율 |
| 20 | `mask_forest` | int(0/1) | 산림 우세 셀 여부 |
| 21 | `mask_water` | int(0/1) | 수계·해양 제외 |
| 22 | `mask_steep` | int(0/1) | 급경사 제외 (데이터 기반 임계값) |
| 23 | `mask_hard` | int(0/1) | 최종 feasibility mask |

총 메타 3 + 타겟 4 + 피처 23 = **30개 컬럼**.

---

## 9. Train/Test split 전략

split은 격자가 아니라 **시군구 단위**로 만든다.

| 항목 | 내용 |
|------|------|
| 분리 단위 | 시군구 (`sig_cd`) |
| 이유 | 공간 자기상관 누출 방지 |
| 비율 | train 약 80%, test 약 20% |
| 층화 기준 | 광역시도 (`sig_cd` 앞 2자리) |
| 추가 기준 | PV 관측 수 분포를 고려한 계통 추출 |

---

## 10. 실행 계획과 병목

| 단계 | 스크립트 | 예상 시간 | 주요 병목 |
|------|---------|----------|-----------|
| 0 | slope 분포 사전분석 | 수분 | PV 위치 slope 추출 → mask_steep 임계값 결정 |
| 1 | `build_grid.py` | 수십 분~수 시간 | 90m 전국 격자 생성 + PV join (타겟 4종) |
| 2 | `build_covariates.py` | 수 시간 이상 | `landcover` polygon 교차 |
| 3 | `build_split.py` | 수분 이내 | 없음 |

핵심 병목:

- `public.landcover`가 약 15GB로 매우 크다.
- 90m는 500m 대비 격자 수가 약 31배 증가한다.
- `lulc_class`, `developable_ratio`, `developable_ratio_1km`, `urban_ratio_1km`, `dist_urban`이 가장 무겁다.
- 시군구 단위 배치 처리와 timeout 관리가 필수다.

---

## 11. 이번 버전에서 확정한 것과 보류한 것

### 11.1 확정

- 최종 분석 단위는 90m x 90m로 둔다.
- `dist_road`와 `dist_major_road`를 분리한다.
- 거리 변수는 원시값과 `log1p`값을 함께 저장한다.
- hard mask는 현재 `mask_water * mask_steep`로 둔다.
- 산림은 hard exclusion이 아니라 보조 이진변수로 둔다.
- **`y_capa_obs` (설비용량 합산)를 타겟 변수로 추가한다.** (v1.1)
- **`y_ground_obs` / `y_rooftop_obs` 분리 저장한다.** (v1.1, 데이터 품질 조건부)
- **`mask_steep` 임계값은 실측 PV slope 분포 기반으로 결정한다.** (v1.1)
- **NDVI는 v1.1에서 사용하지 않는다.** (v1.1)

### 11.2 보류

- 보호구역, 문화재, 군사시설 hard mask
- `steep_area_ratio` 같은 면적 기반 급경사 지표
- 1km 버퍼를 500m 또는 2km와 함께 민감도 분석할지 여부
- 1km 맥락 변수 pruning 여부 (1차 모델 feature importance 후 결정)
- **NDVI 도입**: 1차 모델 잔차 분석 결과 식생 관련 잔차 패턴이 뚜렷하면 v2에서 재검토. LULC + slope + 거리 변수로 대부분 설명될 가능성이 높아 현재는 제외.

---

## 12. 실제 PV 설치 토지피복 분포 (관측 데이터)

> 2026-03-20 측정. `research.grid_500m` (y_g_obs > 0, 33,371개 격자) 기준.
> 격자 centroid → `public.landcover` point-in-polygon 매칭.
> (centroid가 속한 landcover 폴리곤의 l2_code를 해당 격자의 대표 토지피복으로 사용)

| 순위 | l2_code | 토지피복 | PV 격자 수 | PV 개수 | 비율 |
|------|---------|---------|-----------|---------|------|
| 1 | 220 | 논 | 8,157 | 27,111 | 17.8% |
| 2 | 210 | 밭 | 6,920 | 25,912 | 17.0% |
| 3 | 320 | 침엽수림 | 4,958 | 15,235 | 10.0% |
| 4 | 420 | 관목·기타초지 | 4,779 | 14,903 | 9.8% |
| 5 | 310 | 활엽수림 | 4,216 | 13,196 | 8.6% |
| 6 | 120 | 공업지역 | 1,657 | 8,543 | 5.6% |
| 7 | 150 | 교통·통신 | 2,433 | 7,014 | 4.6% |
| 8 | 160 | 공공·나지 | 894 | 6,953 | 4.6% |
| 9 | 240 | 혼합농지 | 1,587 | 5,596 | 3.7% |
| 10 | 110 | 주거지역 | 2,399 | 5,253 | 3.4% |
| - | 130 | 상업지역 | 1,536 | 4,578 | 3.0% |
| - | 330 | 혼합수림 | 1,232 | 3,981 | 2.6% |
| - | 620 | 내륙습지 | 1,125 | 3,755 | 2.5% (수상태양광) |
| - | 기타 | - | - | 8,285 | 5.4% |

### 주요 시사점

**농지(논+밭+혼합농지) 합산 37.8%** — 실제 1위 피복.
PRD에서 `개발가능(410~430, 500)` 코드가 주력 후보로 설정되어 있으나, 실제 설치는 농지에 압도적으로 집중됨.

**산림(310+320+330) 합산 21.2%** — 2위.
`mask_forest`를 hard mask에 포함하지 않기로 한 결정이 실데이터로 검증됨.
산림 코드 격자에서도 실제 설치가 매우 많음 (능선부 소규모 태양광, 혼합 토지 셀 등).

**수계·습지(620+710) 합산 3.7%** — 수상태양광 존재 확인.
mask_water 적용 대상임에도 설치가 있는 것은 500m 격자 centroid 기준의 한계.
90m에서는 이 비율이 줄어들 것으로 예상.

**개발가능 코드(420) 9.8%** — 예상보다 낮음.
`developable_ratio` 변수 단독의 설명력에 한계가 있을 수 있음.
농지 코드(210, 220)의 개발가능 여부를 LULC 분류 외 다른 변수(거리, 경사 등)와 함께 봐야 함.

**v1.1 시사점**: 이 분포에서 시가화(110+120+130) 합산 12%는 대부분 **옥상 PV**일 가능성이 높고, 농지+산림+초지 합산 69%는 대부분 **지상 PV**일 가능성이 높다. → 설치유형 분리 모델의 근거.

---

## 13. 다음 단계

### 우선순위

0. **mask_steep 임계값 사전분석** (v1.1 신규)
   - PV 설치 위치의 slope 분포 추출
   - 95th percentile로 임계값 확정
   - 본 문서 6.2절에 확정값 업데이트

1. **`pv_facility` 설치유형 컬럼 확인** (v1.1 신규)
   - 설치유형(옥상/지상) 컬럼 존재 여부
   - 코드값 종류 및 결측률 확인
   - 결측률 50% 이상이면 ground/rooftop 분리 보류

2. **`build_grid.py` 90m 버전으로 수정**
   - 격자 크기 500m → 90m
   - 테이블명 `grid_500m` → `grid_90m`
   - 타겟 변수 4종 계산: `y_g_obs`, `y_capa_obs`, `y_ground_obs`, `y_rooftop_obs`
   - 예상 행 수: ~12.4M

3. **landcover 래스터 변환 (병목 해소 핵심)**
   - `gdal_rasterize`로 `public.landcover` → `lulc_90m.tif` (90m 해상도)
   - polygon 교차 연산 제거 → array lookup으로 대체
   - `lulc_class`, `developable_ratio`, `mask_water`, `mask_forest` 모두 래스터에서 계산

4. **`build_covariates.py` 90m 버전으로 수정**
   - 테이블명 변경
   - landcover 변수: polygon join → raster zonal_stats 방식으로 전환
   - log_dist 변수 5개 추가
   - mask_steep 임계값 적용 (사전분석 결과)

5. **`build_split.py` 테이블명 변경**
   - `grid_500m` → `grid_90m`

### 병목 예상 구간

| 구간 | 예상 시간 | 비고 |
|------|----------|------|
| gdal_rasterize (landcover) | 30분~2시간 | 15GB polygon → raster |
| build_grid.py (90m) | 1~3시간 | 12.4M 격자 생성 + PV join (타겟 4종) |
| build_covariates.py | 수 시간 | 12.4M × 거리 계산 (배치) |

---

## 14. 한 줄 요약

이번 버전의 `grid_master`는 **90m 격자 단위에서, DEM/GHI/도로/송전선/변전소/LULC 데이터를 이용해, 실제 PV 위치 복원에 필요한 지형·접근성·주변 맥락·토지이용·보수적 feasibility 정보를 한 테이블에 모으되, capacity 가중 타겟과 옥상/지상 분리 타겟을 추가하고, mask_steep 임계값을 데이터 기반으로 결정하는 설계안**이다.

*v1.1 — 2026-03-21*
