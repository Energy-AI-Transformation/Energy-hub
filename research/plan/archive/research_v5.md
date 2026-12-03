# PV 누락 위치 복원을 위한 연구계획서 v5
## ML 기반 격자 점수화 + 시군구 총량 제약 + Multinomial Allocation

> **v5 변경사항**: 공변량 선정 근거를 AHP/ML 문헌으로 명시 + 공변량별 데이터 수집·전처리 계획 추가

---

## 1. 연구 목적

시군구별 공식 PV 총량은 알려져 있지만 모든 설치의 정확한 좌표가 공개되지 않은 상황에서, 일부 관측된 실제 PV 점자료와 GIS 공변량을 이용하여 **누락된 PV 위치를 격자 단위로 복원**하는 **spatial reconstruction / spatial allocation** 연구.

- 시군구별 공식 총량 보존
- 실제 관측된 PV 공간 패턴 반영
- GIS 공변량 기반 격자 점수 산정 (ML)
- 시군구 내부 확률화 및 누락 개수 배분

---

## 2. 핵심 문제 정의

시군구 $r$ 에 대해:

$$U_r = N_r - n_r^{obs}$$

- $N_r$: 공식 PV 총량
- $n_r^{obs}$: point layer에서 관측된 PV 개수
- $U_r$: 시군구 내부 격자들에 배분할 누락 개수

---

## 3. 연구 철학

### 3.1 AHP의 역할 (v5 명시)

본 연구에서 AHP는 **공변량 벡터 $x_g$ 의 구성 변수를 선정하는 이론적 근거**로 사용한다.

- AHP 문헌 20편 (P1~P20) + ML 문헌 15편 (M1~M15) → 변수 사용 빈도·가중치 종합
- **변수 선정은 이론 (AHP 문헌)**, **변수 가중치는 실증 (ML이 데이터에서 학습)**
- AHP suitability score 자체를 최종 배분 메커니즘으로 사용하지 않음

이 구조는 Liu et al. (2024) [M4] (AHP + XGBoost Hybrid)와 동일한 철학이며,
"왜 이 변수들인가"에 대한 이론적 정당화를 AHP 문헌이 담당한다.

### 3.2 메인 프레임

$$\text{Observed PV points} + \text{GIS covariates} \rightarrow s_g = f_\theta(x_g) \rightarrow p_{rg} \rightarrow \text{multinomial allocation}$$

---

## 4. 공간 단위

- 기본: **500m × 500m 격자**
- 좌표계: **EPSG:5186** (Korea 2000 / Central Belt 2010) — 거리 계산 기준
- 민감도 분석: 250m, 1km (추후)

---

## 5. 공변량 선정 근거 (AHP/ML 문헌 기반)

### 5.1 변수 선정 방법론

전체 35편 문헌 (AHP 논문 20편 [P1~P20] + ML 논문 15편 [M1~M15])에서
각 변수의 사용 빈도와 가중치를 집계하여 포함 여부를 결정한다.

- **필수 포함**: AHP 20편 기준 사용률 90%+ 또는 ML 15편 기준 사용률 85%+
- **권장 포함**: 과반수 이상 사용 (50~89%)
- **Hard mask**: 전체 논문에서 설치 불가 기준으로 처리

### 5.2 변수별 근거 요약

| 변수 | AHP 사용률 | ML 사용률 | SHAP 순위 | 결정 |
|------|-----------|----------|-----------|------|
| **GHI** | 100% (P1~P20) | 100% (M1~M15) | 3위 (M1) | **필수 포함** |
| **slope** | 100% (P1~P20) | 93% (M1~M15) | — | **필수 포함** |
| **dist_powerline** | 85% (P1~P20) | 87% (M1~M15) | 1~2위 (M1,M2,M6) | **필수 포함** |
| **dist_road** | 85% (P1~P20) | 87% (M1~M15) | 1위 (M6) | **필수 포함** |
| **LULC** | 80% (P1~P20) | 93% (M1~M15) | — | **필수 포함** |
| **aspect** | 60% (P1~P20) | 73% (M1~M15) | 1위 (M3) | **권장 포함** |
| **dist_substation** | 65% (P1~P20) | 60% (M1~M15) | 2위 (M6) | **권장 포함** |
| **elevation** | 55% (P1~P20) | 67% (M1~M15) | — | **권장 포함** |
| **dist_urban** | 45% (P1~P20) | 60% (M1~M15) | — | **권장 포함** |
| 보호구역 | 100% (P1~P20) | 93% (M1~M15) | — | **Hard mask** |
| 수계·습지 | 100% (P1~P20) | 100% (M1~M15) | — | **Hard mask** |
| slope > 30° | 100% (P1~P20) | 93% (M1~M15) | — | **Hard mask** |
| 문화재·군사시설 | 50% 한국 논문 (P6,P7,P8) | — | — | **Hard mask (한국 특화)** |

**주요 근거 논문:**
- GHI 최고 가중치: Al Garni & Awasthi (2017) [P1] 0.299, Berger et al. (2021) [P14] 0.430, Xia et al. (2023) [M1] SHAP 3위
- dist_powerline/dist_substation SHAP 상위: Wang et al. (2025) [M6] SHAP 1·2위
- aspect 예상 외 중요도: Alshamrani et al. (2025) [M3] SHAP 1위

### 5.3 최종 공변량 벡터

$$x_g = \left(\text{GHI},\ \text{slope},\ \text{aspect},\ \text{elevation},\ \text{LULC},\ \log(1+d_{road}),\ \log(1+d_{powerline}),\ \log(1+d_{substation}),\ \log(1+d_{urban}),\ \rho_{road,1km},\ \phi_{dev,1km},\ \phi_{urban,1km}\right)$$

파생 상호작용항 (선택적):

$$\text{ghi} \times \phi_{dev,1km}, \quad \text{ghi} \times \log(1+d_{substation})$$

---

## 6. 공변량 데이터 수집 및 전처리 계획

### 6.1 GHI (전구수평면 일사량)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | NASA POWER API (`https://power.larc.nasa.gov/api/`) 또는 PVGIS (EU JRC) |
| **해상도** | NASA POWER: 0.5° × 0.5° (약 55km), PVGIS: 기상 격자 보간 |
| **변수명** | NASA POWER: `ALLSKY_SFC_SW_DWN` (kWh/m²/day 연평균) |
| **좌표계** | WGS84 → EPSG:5186 재투영 |
| **전처리** | 1. NASA POWER API로 연평균 GHI 격자 다운로드 (한국 bbox) 2. GDAL로 raster → 500m 격자 리샘플링 (bilinear) 3. 각 grid centroid에 zonal statistics |
| **대안** | 기상청 기후자료개방포털 일사량 관측치 → IDW 또는 kriging 보간 |
| **비고** | 문헌 참고: P1(0.299), P14(0.430), M1(SHAP 3위), M2, M3 |

---

### 6.2 slope (경사도)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | 국토지리정보원 수치표고모델 (5m DEM) 또는 SRTM 30m |
| **취득처** | 국토정보플랫폼 (`map.ngii.go.kr`) — 5m DEM 전국 무상 제공 |
| **전처리** | 1. `gdaldem slope dem.tif slope.tif -s 1` 2. 500m 격자 zonal mean (`rasterstats.zonal_stats`) 3. Hard mask: slope_mean > 30° → `M_hard = 0` |
| **단위** | degree (°) |
| **비고** | AHP 논문 전체 공통. 한국 산지 비율 고려 → 30° 기준 유지 (P6, P7, P8) |

---

### 6.3 aspect (향)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | slope과 동일한 DEM에서 파생 |
| **전처리** | 1. `gdaldem aspect dem.tif aspect.tif` 2. **cos 변환**: `aspect_cos = cos((aspect - 180°) × π/180)` → 남향=1, 북향=-1 3. 500m 격자 zonal mean |
| **단위** | 연속형 [-1, 1] (cos 변환 후) |
| **비고** | Alshamrani et al. (2025) [M3] SHAP 1위. 연속형 변환 권장 (P2, P6) |

---

### 6.4 elevation (고도)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | slope과 동일한 DEM |
| **전처리** | 500m 격자 zonal mean (단순 평균) |
| **단위** | m |
| **비고** | 고도 자체보다 slope·aspect가 더 중요 (P1 0.050, P14 0.060) |

---

### 6.5 LULC (토지피복)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | 환경부 토지피복도 중분류 (EGIS) |
| **취득처** | **에너지허브 DB에 이미 적재됨** (`landcover` 테이블, ~13M 행) |
| **전처리** | 1. `l2_code` 첫 두 자리로 분류 → `lulc_class` 범주형 변수 2. 개발 가능 클래스 정의: 초지(420), 나지(500) = 1; 나머지 = 0 3. 500m 격자별 `developable_ratio` = 개발가능 픽셀 수 / 전체 픽셀 수 |
| **Hard mask** | `l2_code` 210~230(수계), 310(보호구역 포함 산림) → `M_hard = 0` |
| **비고** | 한국 특화: 농지는 hard mask 처리 않음 (방글라데시 P15와 다름; P6,P7 soft score) |

**lulc_class 분류 기준 (한국 토지피복 중분류):**

| l2_code | 분류 | 모델 처리 |
|---------|------|-----------|
| 110~130 | 시가화 지역 | Soft score (dist_urban 대용) |
| 210~230 | 농경지 | Soft score |
| 310~340 | 산림 | Soft penalty |
| 410~430 | 초지 | 개발가능 (favorable) |
| 500 | 나지 | 개발가능 (most favorable) |
| 610~620 | 수계·습지 | Hard mask |
| 710~720 | 해양·해안 | Hard mask |

---

### 6.6 dist_road (도로까지 거리)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | OpenStreetMap (OSM) |
| **취득처** | Geofabrik Korea OSM dump (`download.geofabrik.de/asia/south-korea.html`) 또는 국토정보플랫폼 도로망 |
| **전처리** | 1. osmium / osm2pgsql로 도로 레이어 추출 (`highway` 태그: motorway~tertiary) 2. PostGIS `ST_Distance(grid_centroid, road_geom)` 또는 GDAL `gdal_proximity` 3. log 변환: `log_dist_road = ln(1 + dist_m)` |
| **단위** | m (log 변환 후 무차원) |
| **임계값 참고** | Wang et al. (2025) [M6]: ~5km 이하에서 설치 확률 급등 |
| **비고** | 현재 DB에 OSM 데이터 없음 → 신규 취득 필요 |

---

### 6.7 dist_powerline (송전선까지 거리)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | OSM — **에너지허브 DB에 이미 적재됨** (`power_line` 테이블, 4,685행) |
| **전처리** | 1. PostGIS: `ST_Distance(ST_Transform(grid_centroid, 5186), ST_Transform(geom, 5186))` 2. log 변환: `log_dist_powerline = ln(1 + dist_m)` |
| **단위** | m (log 변환 후 무차원) |
| **임계값 참고** | Wang et al. (2025) [M6]: ~30km 이하에서 강한 효과 |
| **비고** | SHAP 1~2위 반복 등장 (M1, M2, M6). 연계비용과 직결 |

---

### 6.8 dist_substation (변전소까지 거리)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | OSM — **에너지허브 DB에 이미 적재됨** (`substation` 테이블, 1,185행) |
| **전처리** | 1. PostGIS: `ST_Distance(ST_Transform(grid_centroid, 5186), ST_Transform(geom, 5186))` 2. log 변환: `log_dist_substation = ln(1 + dist_m)` |
| **단위** | m (log 변환 후 무차원) |
| **비고** | 송전선과 함께 사용 (P2, P6, M6). 두 변수 모두 DB에 있으므로 동시 포함 |

---

### 6.9 dist_urban (시가지까지 거리)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | LULC (`landcover` 테이블) 에서 시가화 지역 (`l2_code` 110~130) 추출 |
| **전처리** | 1. LULC 시가화 클래스 → 별도 폴리곤 레이어 추출 2. PostGIS `ST_Distance` 또는 raster proximity 3. log 변환: `log_dist_urban = ln(1 + dist_m)` |
| **단위** | m (log 변환 후 무차원) |
| **비고** | LULC에서 파생 — 별도 데이터 소스 불필요 |

---

### 6.10 road_density_1km (1km 반경 도로밀도)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | OSM 도로 레이어 (dist_road와 동일 소스) |
| **전처리** | PostGIS: `ST_Length(ST_Intersection(road_geom, ST_Buffer(grid_centroid, 1000))) / (π × 1000²)` |
| **단위** | m/m² (또는 km/km²) |
| **비고** | dist_road의 보완 변수 — 점 거리가 아닌 면적 밀도 반영 |

---

### 6.11 developable_ratio_1km (1km 반경 개발가능 비율)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | LULC (`landcover` 테이블) |
| **전처리** | PostGIS: 1km 반경 내 개발가능 LULC 폴리곤 면적 / 전체 면적 |
| **단위** | [0, 1] |
| **비고** | LULC에서 파생 — 격자 단위 LULC 비율보다 공간적으로 더 완충된 변수 |

---

### 6.12 urban_ratio_1km (1km 반경 시가지 비율)

| 항목 | 내용 |
|------|------|
| **데이터 소스** | LULC (`landcover` 테이블) |
| **전처리** | PostGIS: 1km 반경 내 시가화 LULC 면적 / 전체 면적 |
| **단위** | [0, 1] |
| **비고** | dist_urban의 보완 변수 |

---

### 6.13 데이터 소스 취득 현황 요약

| 변수 | 소스 | DB 적재 여부 | 신규 취득 필요 |
|------|------|------------|--------------|
| GHI | NASA POWER API / PVGIS | ✗ | **필요** |
| slope | 국토지리정보원 DEM 5m | ✗ | **필요** |
| aspect | DEM 파생 | ✗ | **필요** |
| elevation | DEM 파생 | ✗ | **필요** |
| LULC | EGIS 토지피복도 | ✅ `landcover` | 불필요 |
| dist_road | OSM (Geofabrik) | ✗ | **필요** |
| dist_powerline | OSM | ✅ `power_line` | 불필요 |
| dist_substation | OSM | ✅ `substation` | 불필요 |
| dist_urban | LULC 파생 | ✅ (파생) | 불필요 |
| road_density_1km | OSM 파생 | ✗ | dist_road와 동시 취득 |
| developable_ratio_1km | LULC 파생 | ✅ (파생) | 불필요 |
| urban_ratio_1km | LULC 파생 | ✅ (파생) | 불필요 |

**신규 취득 필요 항목 요약:**
1. **GHI 래스터** — NASA POWER API (무료, Python 스크립트)
2. **DEM** — 국토지리정보원 5m DEM 또는 SRTM 30m (무료)
3. **도로 레이어** — OSM Geofabrik Korea dump (무료)

---

## 7. Hard mask 정의

$$M_g^{hard} = \begin{cases} 0 & \text{수계·습지 (LULC 610~720)} \\ 0 & \text{보호구역·국립공원} \\ 0 & \text{slope > 30°} \\ 0 & \text{문화재·군사시설 (한국 특화)} \\ 1 & \text{그 외} \end{cases}$$

---

## 8. 메인 모델

### 8.1 score model

$$s_g = f_\theta(x_g)$$

- $f_\theta$: CatBoost 또는 XGBoost (Random Forest를 baseline으로 비교)
- 타깃: `has_obs_pv` (binary) 또는 `y_g_obs` (count, Poisson regression)

### 8.2 intensity

$$\lambda_g = M_g^{hard} \cdot \exp(s_g)$$

### 8.3 within-region softmax

$$p_{rg} = \frac{\lambda_g}{\sum_{h \in G_r} \lambda_h}$$

---

## 9. Multinomial Allocation

$$U_r = N_r - n_r^{obs}$$

기대값 기반:
$$\hat m_{rg} = U_r \cdot p_{rg}$$

확률적 배분:
$$(m_{r1}, \dots, m_{rK_r}) \sim \text{Multinomial}(U_r,\ p_r)$$

최종 복원 count:
$$\hat Z_g = y_g^{obs} + \hat m_{rg}$$

---

## 10. 검증 전략

| 유형 | 지표 |
|------|------|
| 구조적 | 시군구별 $\sum_g \hat Z_g = N_r$ 일치 여부 |
| 위치 복원력 | Hold-out observed points 기준 상위 확률 격자 hit rate |
| 공간 패턴 | Moran's I, hotspot 비교 |
| 환경 분포 | 복원 PV vs 실제 PV: GHI, slope, LULC, dist_road, dist_powerline 분포 비교 |

---

## 11. 비교 모델

| 모델 | 근거 |
|------|------|
| Uniform-feasible | Baseline (하드마스크만 적용, 균등 배분) |
| AHP-only suitability | 변수 선정 방법론 vs 본 연구 비교 |
| CatBoost (메인) | — |
| XGBoost | M1, M3, M4, M5, M6, M8 |
| Random Forest | M1, M2, M3, M6 — 일관 최고 성능 |
| MaxEnt | M7 — presence-only 편향 심할 때 대안 |

---

## 12. 작업 순서

### Phase 1. 데이터 취득
1. NASA POWER API → 연평균 GHI 래스터 (한국 bbox)
2. 국토지리정보원 DEM (5m) 다운로드
3. Geofabrik OSM Korea dump → 도로 레이어 추출

### Phase 2. 격자 구축
1. 500m 격자 생성 (EPSG:5186)
2. region-grid join (시군구 경계)
3. point-grid join (PV point layer → `y_g_obs`)

### Phase 3. 공변량 생성
1. GHI 래스터 → 500m zonal mean
2. DEM → slope, aspect, elevation → 500m zonal mean
3. LULC → `lulc_class`, `developable_ratio`, `urban_ratio` (DB에서 바로 집계)
4. dist_road, dist_powerline, dist_substation, dist_urban → PostGIS ST_Distance
5. road_density_1km, developable_ratio_1km, urban_ratio_1km → 버퍼 집계
6. log 변환 적용

### Phase 4. Hard mask 구축
1. 수계·습지 LULC → `mask_water`
2. 보호구역 → `mask_protected`
3. slope > 30° → `mask_steep`
4. 문화재·군사 → `mask_restricted`
5. `M_hard = mask_water × mask_protected × mask_steep × mask_restricted`

### Phase 5. 모델 적합
1. CatBoost/XGBoost/RF 학습
2. $s_g$, $\lambda_g$, $p_{rg}$ 계산

### Phase 6. Allocation
1. $U_r$ 계산
2. 기대값 또는 multinomial 배분
3. $\hat Z_g$ 생성

### Phase 7. Validation

---

## 참고문헌

### AHP/GIS 논문 (P1~P20)

| # | 논문 |
|---|------|
| P1 | Al Garni, H.Z. & Awasthi, A. (2017). GIS-based solar farm site selection using AHP. *Applied Energy*, 206, 1225–1240. |
| P2 | Colak, H.E. et al. (2020). Optimal site selection for solar PV farms using AHP-GIS (Malatya, Turkey). *Renewable Energy*, 149, 565–576. |
| P3 | Gacu, J.G. et al. (2023). GIS-AHP based suitability analysis for utility-scale solar PV (Philippines). *Energies*, 16(4), 1840. |
| P4 | Doorga, J.R.S. et al. (2019). Multi-criteria GIS-based suitability — solar farm (Mauritius). *Renewable & Sustainable Energy Reviews*, 114, 109295. |
| P5 | Merrouni, A.A. et al. (2018). Large scale PV sites selection by combining GIS and AHP (Morocco). *Energy Procedia*, 147, 39–48. |
| P6 | 이상호 외 (2020). GIS와 계층분석법을 이용한 태양광 발전소 입지 분석. *한국지리정보학회지*, 23(3). |
| P7 | 김민수 외 (2019). AHP 기반 태양광 발전소 입지선정 평가지표 연구. *에너지경제연구*. |
| P8 | 박성훈 외 (2021). 공간정보 기반 태양광 발전소 입지 적합성 분석 (전남). *한국태양에너지학회논문집*. |
| P9 | Sindhu, S. et al. (2017). Investigation of feasibility study of solar farms — AHP (Haryana, India). *Renewable & Sustainable Energy Reviews*, 72, 952–965. |
| P10 | Tahri, M. et al. (2015). Evaluation of solar farm sites — AHP-GIS (Morocco). *Renewable & Sustainable Energy Reviews*, 51, 1360–1369. |
| P11 | Prieto-Amparán, J.A. et al. (2021). Regional GIS-assisted multi-criteria site suitability for solar farms (Chihuahua, Mexico). *Land*, 10(2), 233. |
| P12 | Noorollahi, E. et al. (2022). GIS-based site selection using Fuzzy-Boolean + AHP (Khuzestan, Iran). *Renewable Energy*, 185, 641–654. |
| P13 | Eroğlu, H. (2021). Multi-criteria PV site selection using GIS-Intuitionistic Fuzzy AHP (Erzurum, Turkey). *Scientific Reports*, 11, 14089. |
| P14 | Berger, M. et al. (2021). GIS-based site suitability for solar power in Mongolia. *Applied Sciences*, 11(6), 2748. |
| P15 | Islam, M.R. et al. (2024). Site suitability for solar power plants — GIS-AHP & MCDA (Bangladesh). *Renewable Energy*, 222, 119835. |
| P16 | Ruiz, H.S. et al. (2020). GIS-AHP MCDA for optimal solar energy plant location (West Kalimantan, Indonesia). *Energy Reports*, 6, 3249–3256. |
| P17 | Nebey, A.H. (2020). Site suitability analysis of solar PV power generation (South Gondar, Ethiopia). *Journal of Energy*, 2020. |
| P18 | Asare-Addo, K. et al. (2022). Techno-economic potential and site evaluation for solar PV & CSP (Ghana). *Renewable Energy Focus*. |
| P19 | Al-Sarihi, A. & Al-Rashdi, S. (2025). Solar farms suitability using GIS-based AHP — Al Duqm (Oman). *Renewable Energy*. |
| P20 | Olanrewaju, B.F. et al. (2025). Integrating GIS and AHP for PV farm site selection (Lagos, Nigeria). *Processes*, 13(2). |

### ML/Hybrid 논문 (M1~M15)

| # | 논문 |
|---|------|
| M1 | Xia, L. et al. (2023). Interpretable ML로 대규모 PV 입지 선택 공간 모델링 (중국). *Energy Conversion & Management*, 283, 116894. |
| M2 | Yildiz, B. & Arslan, O. (2022). Explainable AI 기반 태양광·풍력 전지구 적합성 매핑. *ISPRS IJGI*, 11(9), 480. |
| M3 | Alshamrani, M. et al. (2025). GIS + ML 기반 태양광 입지선정 (Pakistan Cholistan). *Processes*, 13(1). |
| M4 | Liu, Y. et al. (2024). 결합 가중치 기반 PV 입지 적합성 평가 (Beijing-Tianjin-Hebei). *Land*, 13(2), 178. |
| M5 | Song, Z. et al. (2023). PSO-XGBoost + GIS로 중국 전역 PV 잠재량 평가. *Applied Energy*, 332, 120539. |
| M6 | Wang, H. et al. (2025). ML 기반 지역·시계열 PV/풍력 사이트 확률 모델 (중국). *Applied Energy*, 380, 124990. |
| M7 | Ozbek, A. & Yildiz, B.Y. (2021). MaxEnt 모델로 재생에너지 입지 선정 (Turkey). *Environmental Science & Pollution Research*, 28, 50405. |
| M8 | Kim, S. et al. (2023). CNN으로 패널 탐지 + XGBoost로 사회경제 드라이버 분석 (Colorado). *EPJ Data Science*, 12, 36. |
| M9 | Raza, A. et al. (2025). GIS-AI Hybrid로 CSP 최적입지 + 기후변화 시나리오 (Iran Bushehr). *Advances in Space Research*. |
| M10 | Li, X. et al. (2025). Fuzzy 종합 평가 + ML 앙상블 PV 적합성 매핑 (중국). *Remote Sensing*, 17(3). |
| M11 | Patel, N. & Yadav, A. (2025). ANN+AHP+GIS Hybrid + PCA + Monte Carlo (인도 남부). *Sustainable Energy Technologies & Assessments*. |
| M12 | Liang, C. et al. (2025). DL 앙상블 + GIS로 옥상 태양광 잠재량 (암스테르담). *J. Geovisualization & Spatial Analysis*, 9(1). |
| M13 | Cengiz, M.S. et al. (2024). Fuzzy MCDM + GIS + ML 풍력·태양광 입지선정. *Euro-Mediterranean J. for Environmental Integration*, 9. |
| M14 | Biresselioglu, M.E. et al. (2021). 지역 GIS 다기준 태양광 입지 평가 (Turkey). *Land*, 10(6), 605. |
| M15 | Manfreda, S. et al. (2024). 미국 남동부 태양광 입지 적합성 모델링 (Georgia). *Energies*, 17(4). |

---

*작성일: 2026-03-17 | v4에서 변경: 공변량 선정 근거 + 변수별 데이터 수집 계획 추가*
