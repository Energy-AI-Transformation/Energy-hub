# 공변량 계산 PRD v1.4

> **작성일**: 2026-03-20
> **업데이트**: 2026-03-20 (PV 토지피복 분포 실측, NDVI 수집 진행, 진행 현황 추가)
> **목적**: `research.grid_master` 생성을 위한 90m 해상도 공변량 계산 설계 정의
> **기준 격자(목표)**: `research.grid_90m`
> **대상 스크립트**: `research/scripts/build_grid.py`, `research/scripts/build_covariates.py`, `research/scripts/build_split.py`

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
- `NDVI 10m~30m`를 넣을 경우에도 셀 내부 요약값이 의미를 가진다.
- `30m`처럼 점 좌표 오차를 과도하게 학습할 위험은 줄이면서, `500m`보다 훨씬 세밀한 복원이 가능하다.
- 전국 단위 계산량은 크지만, 30m보다는 현실적이다.

### 1.3 90m 격자 생성 방식

`research.grid_90m`은 다음 절차로 생성한다.

1. `admin_boundary` 시군구 경계를 로드한다.
2. 경계를 EPSG:5179로 변환한다.
3. 전국 bbox를 기준으로 90m x 90m 후보 격자를 생성한다.
4. **격자 중심점(centroid)이 행정구역 내부에 있는 셀만 유지**한다.
5. 중심점이 속한 시군구의 `sig_cd`를 셀에 할당한다.
6. `pv_facility` 점을 격자와 spatial join하여 `y_g_obs`를 계산한다.

### 1.4 예상 규모

기존 500m 격자 `400,911셀`을 기준으로 단순 면적비 환산 시,
90m 격자는 약 `(500 / 90)^2 = 30.86배` 증가한다.

| 항목 | 값 |
|------|----|
| 격자 크기 | 90m x 90m |
| 총 격자 수 | 약 12.4M 예상 |
| 시군구 수 | 250 |
| 관측 PV 총합 (`y_g_obs`) | 기존 point 수와 동일한 총합 유지 |

이 수치는 실제 생성 후 재검증이 필요하다.

---

## 2. 입력 데이터 현황

### 2.1 파일 기반 데이터

| 경로 | 파일명 | 크기 | 역할 |
|------|--------|------|------|
| `research/data/raw/` | `dem_korea.tif` | 209MB | SRTM 30m DEM |
| `research/data/raw/` | `ghi_korea_250m.tif` | 4.2MB | Global Solar Atlas GHI 250m |
| `research/data/raw/` | `south-korea-latest.osm.pbf` | 260MB | Geofabrik OSM 원본 |
| `research/data/processed/` | `slope.tif` | 592MB | DEM 기반 slope |
| `research/data/processed/` | `aspect.tif` | 590MB | DEM 기반 aspect |
| `research/data/processed/` | `aspect_cos.tif` | 560MB | cos(aspect), 남향=+1 |
| `research/data/processed/` | `roads.gpkg` | 190MB | OSM 도로 추출 결과 |

### 2.2 DB 기반 데이터

| 테이블 | 크기 | 행수 | 역할 |
|--------|------|------|------|
| `research.grid_500m` | 187MB | 400,911 | 기존 500m 실험 산출물 (legacy) |
| `research.grid_90m` | 미생성 | 미정 | 90m 기준 신규 생성 예정 |
| `public.pv_facility` | 78MB | 114,840 | 관측 PV 점 원천 |
| `public.road` | 404MB | 614,326 | OSM 도로망 |
| `public.power_line` | 1.9MB | 4,685 | 송배전선 |
| `public.substation` | 312KB | 1,185 | 변전소 |
| `public.landcover` | 15GB | 약 13M | 토지피복 중분류 |

### 2.3 아직 없는 데이터

현재 파이프라인에는 아래 데이터가 없다.

- 보호구역
- 문화재 보호구역
- 군사시설 또는 군사보호구역
- NDVI 래스터

따라서 이번 버전의 hard mask는 위 레이어를 포함하지 않는다.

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

- `dist_road`, `dist_powerline`, `dist_substation`, `dist_urban`은 **격자 중심점의 접근성**이다.
- `road_density_1km`, `developable_ratio_1km`, `urban_ratio_1km`은 **격자 주변 맥락**이다.
- `developable_ratio`, `lulc_class`, `slope`, `aspect_cos`는 **격자 자체 특성**이다.

즉 90m 모델은 "한 픽셀의 완벽한 좌표 맞히기"라기보다,
**90m 셀 단위의 부지 특성과 중심점 접근성을 동시에 설명하는 모델**로 해석한다.

---

## 4. 현재 걱정되는 부분

90m 전환에서 특히 주의해야 할 리스크는 아래와 같다.

### 4.1 라벨 정밀도

- `pv_facility` 점이 실제 설비 중심을 정확히 찍지 않았을 수 있다.
- 90m는 500m보다 이 오차에 더 민감하다.
- 따라서 exact-cell accuracy만으로 해석하면 과도하게 엄격할 수 있다.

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

---

## 5. LULC 코드 정의

현재 코드에서 쓰는 주요 토지피복 중분류 3자리 코드는 다음과 같다.

| 범주 | 코드 | 의미 |
|------|------|------|
| 시가화 | `110`, `120`, `130` | 주거, 상업, 공업 |
| 개발가능 후보 | `410`, `420`, `430`, `500` | 초지, 관목/기타초지, 나지 |
| 수계·습지·해양 | `610`, `620`, `710`, `720` | 현재 hard mask 대상 |
| 산림 | `310`, `320`, `330` | 보조 이진변수로 계산 |

---

## 6. Hard Mask 설계

### 6.1 현재 hard mask에 포함하는 것

현재 버전의 hard mask는 보수적으로 다음만 포함한다.

- `mask_water`: 수계, 습지, 해양
- `mask_steep`: 평균 slope > 30도

최종식:

```python
mask_hard = mask_water * mask_steep
```

### 6.2 hard mask에 포함하지 않는 것

- `mask_forest`는 계산하되 `mask_hard`에 곱하지 않는다.
- 이유: 복원 연구에서 산림 우세 셀을 일괄 제거하면 실제 혼합 셀 설치 가능성을 과하게 차단할 수 있다.

### 6.3 향후 추가 후보

향후 데이터 확보 시 다음을 추가한다.

- `mask_protected`
- `mask_cultural`
- `mask_military`
- `steep_area_ratio` 기반 급경사 마스크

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
| hard mask | `mask_steep = 0 if slope_g > 30 else 1` |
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

공통 규칙:

- 중심점 기준 반경 1,000m 원형 버퍼
- 분모 = `pi * 1000^2`

#### `road_density_1km`

| 항목 | 내용 |
|------|------|
| 정의 | 1km 버퍼 내 도로 길이 밀도 |
| 계산식 | `road_density_g = sum(length(road intersect buffer_g)) / (pi * 1000^2)` |
| 해석 | 주변 도로망 조밀도 |
| 걱정되는 부분 | 90m 셀 기준으로는 매우 넓은 문맥 변수라, 국지 특성을 희석할 수 있다. |

#### `developable_ratio_1km`

| 항목 | 내용 |
|------|------|
| 정의 | 1km 버퍼 내 개발가능 LULC 면적 비율 |
| 계산식 | `developable_ratio_1km_g = sum(area(dev_lulc intersect buffer_g)) / (pi * 1000^2)` |
| 해석 | 주변 개발가능 토지의 연속성 |
| 걱정되는 부분 | 90m 셀 자체보다 주변 맥락 비중이 커서 해석을 구분해야 한다. |

#### `urban_ratio_1km`

| 항목 | 내용 |
|------|------|
| 정의 | 1km 버퍼 내 시가화 면적 비율 |
| 계산식 | `urban_ratio_1km_g = sum(area(urban_lulc intersect buffer_g)) / (pi * 1000^2)` |
| 해석 | 주변 도시화 정도 |
| 걱정되는 부분 | 도시 전이대와 도시 핵심부를 모두 큰 버퍼로 섞을 수 있다. |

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
| 계산식 | `mask_steep_g = 0 if slope_g > 30 else 1` |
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
| 22 | `mask_steep` | int(0/1) | 급경사 제외 |
| 23 | `mask_hard` | int(0/1) | 최종 feasibility mask |
| 24 | `y_g_obs` | int | 관측 PV 개수 |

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
| 1 | `build_grid.py` | 수십 분~수 시간 예상 | 90m 전국 격자 생성 + PV join |
| 2 | `build_covariates.py` | 수 시간 이상 예상 | `landcover` polygon 교차 |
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

### 11.2 보류

- 보호구역, 문화재, 군사시설 hard mask
- NDVI 도입 시 어떤 요약 통계를 저장할지
- `steep_area_ratio` 같은 면적 기반 급경사 지표
- 1km 버퍼를 500m 또는 2km와 함께 민감도 분석할지 여부

---

---

## 12. 실제 PV 설치 토지피복 분포 (관측 데이터)

> 2026-03-20 측정. `research.grid_500m` (y_g_obs > 0, 33,371개 격자) 기준.
> 격자 centroid → `public.landcover` point-in-polygon 매칭.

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

---

## 13. 오늘(2026-03-20) 진행 현황

### 완료된 작업

| 작업 | 상태 | 비고 |
|------|------|------|
| 격자 해상도 500m → 90m 확정 | ✅ | 중심점 오차 354m → 64m |
| log_dist 변수 5개 추가 확정 | ✅ | PRD v1.3 반영 |
| NDVI 수집 스크립트 작성 | ✅ | `collect_ndvi.py` |
| NDVI 수집 실행 중 | 🔄 | 80타일 / 16병렬, 백그라운드 진행 중 |
| PV 토지피복 분포 실측 | ✅ | 본 문서 12절 |
| landcover 래스터 변환 방향 결정 | ✅ | polygon → 90m raster (gdal_rasterize) |

### NDVI 처리 현황

- 소스: Sentinel-2 L2A, AWS S3 (무료, 인증 불필요)
- 검색 씬: 2022년 전국, 구름 15% 미만 → 2,000씬, 80개 MGRS 타일
- 출력: `research/data/raw/ndvi_korea_30m.tif`
- 완료 시 `build_covariates.py`에서 자동 포함 (없으면 NULL)
- NDVI 변수 요약 통계 방식은 보류 (11.2)

---

## 14. 다음 단계

### 우선순위

1. **`build_grid.py` 90m 버전으로 수정**
   - 격자 크기 500m → 90m
   - 테이블명 `grid_500m` → `grid_90m`
   - 예상 행 수: ~12.4M

2. **landcover 래스터 변환 (병목 해소 핵심)**
   - `gdal_rasterize`로 `public.landcover` → `lulc_90m.tif` (90m 해상도)
   - polygon 교차 연산 제거 → array lookup으로 대체
   - `lulc_class`, `developable_ratio`, `mask_water`, `mask_forest` 모두 래스터에서 계산

3. **`build_covariates.py` 90m 버전으로 수정**
   - 테이블명 변경
   - landcover 변수: polygon join → raster zonal_stats 방식으로 전환
   - log_dist 변수 5개 추가
   - NDVI 조건부 포함 유지

4. **`build_split.py` 테이블명 변경**
   - `grid_500m` → `grid_90m`

### 병목 예상 구간

| 구간 | 예상 시간 | 비고 |
|------|----------|------|
| gdal_rasterize (landcover) | 30분~2시간 | 15GB polygon → raster |
| build_grid.py (90m) | 1~3시간 | 12.4M 격자 생성 + PV join |
| build_covariates.py | 수 시간 | 12.4M × 거리 계산 (배치) |

---

## 15. 한 줄 요약

이번 버전의 `grid_master`는 **90m 격자 단위에서, 현재 확보한 DEM/GHI/도로/송전선/변전소/LULC 데이터를 이용해, 실제 PV 위치 복원에 필요한 지형·접근성·주변 맥락·토지이용·보수적 feasibility 정보를 한 테이블에 모으는 설계안**이다.

실측 결과, 실제 PV 설치는 농지(38%)와 산림(21%)에 집중되어 있으며, 이는 변수 설계와 hard mask 보수적 설계를 지지한다.

*v1.4 — 2026-03-20*
