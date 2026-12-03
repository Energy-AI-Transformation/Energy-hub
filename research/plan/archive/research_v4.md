# PV 누락 위치 복원을 위한 연구계획서 초안
## ML 기반 격자 점수화 + 시군구 총량 제약 + Multinomial Allocation

---

## 1. 연구 목적

본 연구의 목적은 **시군구별 공식 PV 총량은 알려져 있지만 모든 설치의 정확한 좌표는 공개되지 않은 상황**에서, 일부 관측된 실제 PV 점자료와 GIS 공변량을 이용하여 **누락된 PV 위치를 격자 단위로 복원**하는 것이다.

즉 본 연구는 전통적인 “최적입지 선정” 연구라기보다, 다음을 수행하는 **spatial reconstruction / spatial allocation 연구**에 가깝다.

- 시군구별 공식 총량 보존
- 실제 관측된 PV 공간 패턴 반영
- GIS 공변량 기반 격자 점수 산정
- 시군구 내부 확률화 및 누락 개수 분배

현재 버전에서는 **AHP를 본체 모델에서 제외**하고, **ML 기반 격자 점수화 + softmax + multinomial allocation**을 메인 프레임으로 사용한다.  
LGCP는 현 단계에서는 **확장모델(future extension)** 로만 제시한다.

---

## 2. 핵심 문제 정의

시군구 \(r\) 에 대해 다음을 정의한다.

- \(N_r\): 공식 PV 총량
- \(n_r^{obs}\): 실제 point layer에서 관측된 PV 개수
- \(U_r\): 아직 위치를 배분해야 하는 누락 개수

따라서,

\[
U_r = N_r - n_r^{obs}
\]

가 된다.

본 연구의 핵심은 이 \(U_r\) 를 **시군구 내부의 격자들 중 어디에 얼마나 배분할 것인가**를 추정하는 것이다.

---

## 3. 연구 철학 및 현재 버전의 선택

### 3.1 왜 AHP를 이번 버전의 본체에서 제외하는가

AHP를 사용하면 다음과 같은 추가 전제가 들어간다.

> 이론적으로 좋은 입지일수록 실제 PV 설치가 많이 분포할 것이다.

하지만 이 전제를 한국 PV 실제 데이터로 다시 검증하려면:

1. 국내 AHP 논문 조사
2. 동일 변수체계 재현
3. AHP suitability map 구축
4. 실제 PV와의 정렬도(enrichment) 검증

까지 추가로 필요해진다.

현재 연구의 중심은 **이론적 최적입지 증명**보다 **누락 좌표의 현실적 복원**이므로, 이번 버전은 AHP를 본체에서 제외하고 **empirical ML 기반 spatial reconstruction**으로 설계한다.

### 3.2 현재 버전의 핵심 아이디어

1. 500m 격자 단위로 실제 PV 관측 패턴을 학습한다.
2. 각 격자의 GIS 공변량을 이용해 격자 점수 \(s_g\) 를 예측한다.
3. 점수를 시군구 내부에서 softmax로 정규화하여 확률 \(p_{rg}\) 를 만든다.
4. 누락 개수 \(U_r\) 를 multinomial 또는 기대값 방식으로 배분한다.

즉 구조는 다음과 같다.

\[
\text{Observed PV points} + \text{GIS covariates}
\rightarrow
\text{grid score } s_g
\rightarrow
\text{within-region softmax } p_{rg}
\rightarrow
\text{multinomial allocation}
\]

---

## 4. 공간 단위

### 4.1 분석 단위

본 연구의 기본 분석 단위는 **500m × 500m 격자(grid)** 로 설정한다.

### 4.2 격자를 사용하는 이유

격자를 사용하는 이유는 다음과 같다.

- 점자료, GIS 레이어, 행정구역 총량을 공통된 공간 support 위에서 결합할 수 있음
- 시군구 내부 allocation 문제를 셀 수준으로 세분화할 수 있음
- 향후 LGCP 같은 fine-scale 확장모형으로 연결하기 쉬움

### 4.3 격자 해상도에 대한 현재 판단

- 기본안: **500m × 500m**
- 추후 필요 시 민감도 분석: 250m, 1km

현재 버전에서는 500m 격자를 사용하여 모델 구조를 먼저 안정화하는 것이 우선이다.

---

## 5. 데이터 구조

### 5.1 입력 데이터

#### A. 시군구별 공식 PV 총량 데이터
- 필수 컬럼: `region_id`, `region_name`, `cnt`
- 여기서 `cnt`를 \(N_r\) 로 사용

#### B. 실제 PV point layer
- 일부 실제 좌표가 존재하는 PV 점자료
- 시군구 조인 후 \(n_r^{obs}\) 계산 가능
- 격자 조인 후 \(y_g^{obs}\) 계산 가능

#### C. GIS 공간 공변량 레이어
필수 후보:
- GHI
- DEM
- slope
- aspect
- elevation
- land use / land cover (LULC)
- road network
- powerline
- substation
- urban area
- water body
- protected area

---

## 6. region_summary_table

시군구 단위 총량 및 관측량 요약 테이블을 먼저 구축해야 한다.

필수 컬럼:

- `region_id`
- `region_name`
- `N_r` = 공식 PV 총량
- `n_r_obs` = 실제 관측 point 수
- `U_r = N_r - n_r_obs`

이 단계에서 가장 먼저 확인할 것은:

- \(U_r < 0\) 인 지역이 있는지 여부
- 공식 총량과 point layer의 단위가 일치하는지 여부
- 기준 시점이 동일한지 여부

---

## 7. grid_master_table

모델 입력용 핵심 테이블은 **한 행 = 한 격자** 구조로 만든다.

### 7.1 필수 식별자
- `grid_id`
- `region_id`
- `cx`, `cy` (격자 centroid)
- `grid_area_m2`

### 7.2 타깃/관측값
- `y_g_obs` = 격자 내 관측된 PV 점 개수
- `has_obs_pv` = `1(y_g_obs > 0)`

### 7.3 Hard mask
- `M_hard`
- `mask_water`
- `mask_protected`
- `mask_steep`
- `mask_restricted_lulc`

### 7.4 기본 공변량
- `ghi`
- `slope`
- `aspect`
- `elevation`
- `lulc_class`
- `developable_ratio`

### 7.5 거리형 공변량
- `dist_road`
- `dist_powerline`
- `dist_substation`
- `dist_urban`

### 7.6 로그 변환 거리형 공변량
- `log_dist_road = log(1 + dist_road)`
- `log_dist_powerline = log(1 + dist_powerline)`
- `log_dist_substation = log(1 + dist_substation)`

### 7.7 주변 요약 공변량
- `road_density_1km`
- `developable_ratio_1km`
- `urban_ratio_1km`

### 7.8 상호작용 공변량
- `ghi_x_developable`
- `ghi_x_log_dist_substation`

---

## 8. 공변량 \(x_g\) 의 정의

현재 버전에서 격자 \(g\) 의 공변량 벡터는 다음과 같이 둔다.

\[
x_g = (
\text{GHI},
\text{slope},
\text{aspect},
\text{elevation},
\text{LULC},
\log(1+\text{dist\_road}),
\log(1+\text{dist\_powerline}),
\log(1+\text{dist\_substation}),
\log(1+\text{dist\_urban}),
\text{road\_density\_1km},
\text{developable\_ratio\_1km},
\text{urban\_ratio\_1km}
)
\]

필요시 다음 파생항을 추가한다.

\[
\text{ghi} \times \text{developable\_ratio\_1km}
\]

\[
\text{ghi} \times \log(1+\text{dist\_substation})
\]

---

## 9. Hard mask의 정의

설치가 물리적으로 불가능한 셀은 사전에 제거한다.

\[
M_g^{hard} \in \{0,1\}
\]

예시:

- 수면 = 0
- 보호구역 = 0
- 과도한 경사 = 0
- 설치 불가 LULC = 0
- 그 외 = 1

최종 intensity 계산 시 \(M_g^{hard}=0\) 인 셀은 자동으로 제외된다.

---

## 10. 메인 모델: ML 기반 격자 점수 추정

### 10.1 모델 목적

본 연구의 ML 모델은 binary classification 자체가 목적이 아니다.  
핵심은 **시군구 내부에서 어떤 격자가 상대적으로 더 높은 우선순위를 가져야 하는가**를 점수화하는 것이다.

### 10.2 score model

격자 \(g\) 의 점수는 다음과 같이 정의한다.

\[
s_g = f_\theta(x_g)
\]

여기서 \(f_\theta\) 는 다음 후보 중 하나를 사용한다.

- CatBoost
- XGBoost

현재 버전에서는 **CatBoost 또는 XGBoost 기반 empirical score model** 을 사용한다.

### 10.3 intensity 정의

점수를 intensity로 바꿀 때는 hard mask를 곱한다.

\[
\lambda_g = M_g^{hard}\exp(s_g)
\]

즉,
- score가 높을수록 intensity가 커지고
- 설치 불가능 셀은 intensity가 0이 된다.

---

## 11. softmax 정규화

현재 문제는 각 셀이 독립적으로 PV냐 아니냐를 맞히는 문제가 아니라,  
**시군구 내부에서 누락 개수를 어떻게 나눌 것인가**의 문제이다.

따라서 격자 점수는 반드시 **시군구 내부 확률**로 정규화해야 한다.

\[
p_{rg}
=
\frac{\lambda_g}
{\sum_{h\in G_r}\lambda_h}
\]

여기서:
- \(G_r\): 시군구 \(r\) 안에 속한 격자 집합
- \(p_{rg}\): 시군구 \(r\) 내부에서 추가 PV가 격자 \(g\) 로 갈 상대확률

### 현재 판단
- **softmax**: 메인 모델에 적합
- **sigmoid**: binary baseline에는 가능하지만 allocation에는 부적합
- **tanh**: 최종 확률 출력으로는 부적합

즉 현재 연구계획서에서는 **softmax를 채택**한다.

---

## 12. multinomial allocation

시군구 \(r\) 에서 누락된 PV 수는:

\[
U_r = N_r - n_r^{obs}
\]

이고, 이를 시군구 내부 확률 \(p_r\) 에 따라 분배한다.

### 12.1 기대값 기반 분배

\[
\hat m_{rg} = U_r p_{rg}
\]

이 값은 논문 본문에서 대표 결과를 보여주기에 적합하다.

### 12.2 확률적 분배

\[
(m_{r1}, \dots, m_{rK_r}) \sim \text{Multinomial}(U_r, p_r)
\]

이 방식은 실제 integer 셀 count를 생성하는 데 적합하다.

### 현재 계획
- **대표 결과**: 기대값 기반 분배
- **실제 synthetic dataset 생성 / 시뮬레이션**: multinomial draw

즉 multinomial은 현재 모델의 자연스러운 allocation 단계로 사용한다.

---

## 13. 최종 격자 복원 결과

격자 \(g\) 의 최종 PV 개수는 다음과 같이 정의한다.

\[
\hat Z_g = y_g^{obs} + \hat m_{rg}
\]

즉,
- 실제로 관측된 PV 개수
- 새로 배분된 PV 개수

를 합쳐서 최종 reconstructed grid dataset을 만든다.

---

## 14. LGCP의 위치 (확장모델)

현재 연구계획서에서는 LGCP를 본체 모델에 직접 넣지 않는다.  
다만 향후 확장모델로 다음과 같이 제시한다.

### 14.1 LGCP의 역할
LGCP는 coarse grid allocation 이후,  
**격자 내부 또는 연속공간에서 점들의 군집적 배치 패턴을 더 현실적으로 생성하기 위한 fine-scale point generation layer** 로 사용될 수 있다.

### 14.2 현재 계획서 내 위치
- 현재 버전: **격자 수준 count 복원까지 수행**
- 확장 버전: **fine-scale point generation을 위해 LGCP 도입 가능**

즉 LGCP는 현재 단계에서는 **future work / extension model** 로 둔다.

---

## 15. 현재 버전의 장점

1. 구조가 단순하고 명확하다.
2. AHP 관련 추가 전제를 두지 않아도 된다.
3. 시군구 총량 제약이 자연스럽게 반영된다.
4. ML score + softmax + multinomial 구조가 일관적이다.
5. coarse allocation을 먼저 안정화한 뒤 추후 LGCP 확장이 가능하다.

---

## 16. 현재 버전의 한계

1. 최종 결과가 **격자 수준 count 복원**에 머문다.
2. 격자 내부에서 점들이 어떤 군집 모양을 가져야 하는지까지는 직접 반영하지 않는다.
3. 공간 군집성은 ML score와 공변량에 간접적으로만 반영된다.
4. 실제 점 패턴의 미세 구조는 향후 LGCP 확장 단계에서 다뤄야 한다.

---

## 17. 검증 전략

현재 버전에서는 **격자 및 지역 수준 검증**에 집중한다.

### 17.1 구조적 검증
- 각 시군구의 총합이 공식 총량 \(N_r\) 와 일치하는가

### 17.2 위치 복원력 검증
- hold-out observed points를 기준으로 상위 확률 격자 hit rate
- rank-based evaluation

### 17.3 공간 패턴 검증
- Moran’s I
- hotspot pattern
- region-level clustering pattern

### 17.4 환경적 검증
복원된 PV와 실제 관측 PV의 다음 분포를 비교한다.

- road distance
- powerline distance
- substation distance
- LULC 구성비
- slope 분포
- GHI 분포

---

## 18. 현재 시점의 실제 작업 순서

### Phase 1. 데이터 정합성 확인
1. 시군구 총량 \(N_r\) 와 point layer 단위 일치 여부 확인
2. 기준 시점 일치 여부 확인
3. 좌표계 통일

### Phase 2. 격자 구축
1. 500m 격자 생성
2. region-grid join
3. point-grid join
4. `y_g_obs` 계산

### Phase 3. GIS 변수 생성
1. GHI, DEM, slope, aspect, elevation 추출
2. LULC 및 developable ratio 계산
3. `dist_road`, `dist_powerline`, `dist_substation`, `dist_urban` 계산
4. 버퍼 기반 주변 요약 변수 생성

### Phase 4. 모델 적합
1. CatBoost/XGBoost 중 하나 선택
2. \(s_g = f_\theta(x_g)\) 계산
3. \(\lambda_g\) 계산
4. 시군구 내부 softmax로 \(p_{rg}\) 계산

### Phase 5. allocation
1. \(U_r = N_r - n_r^{obs}\) 계산
2. 기대값 또는 multinomial 방식으로 \(m_{rg}\) 생성
3. 최종 \(\hat Z_g\) 생성

### Phase 6. validation
1. 총량 일치 여부 확인
2. 공간패턴 비교
3. 환경분포 비교

---

## 19. 핵심 수식 정리

### score model
\[
s_g = f_\theta(x_g)
\]

### feasible intensity
\[
\lambda_g = M_g^{hard}\exp(s_g)
\]

### within-region probability
\[
p_{rg}
=
\frac{\lambda_g}{\sum_{h\in G_r}\lambda_h}
\]

### missing count
\[
U_r = N_r - n_r^{obs}
\]

### allocation
\[
\hat m_{rg}=U_r p_{rg}
\]

또는

\[
(m_{r1},\dots,m_{rK_r})\sim \text{Multinomial}(U_r,p_r)
\]

### final reconstructed count
\[
\hat Z_g = y_g^{obs} + \hat m_{rg}
\]

---

## 20. 한 문장 정의

본 연구의 현재 버전은 다음과 같이 정의할 수 있다.

> **시군구별 공식 PV 총량과 일부 관측된 실제 PV 점자료를 이용하여, GIS 공변량 기반 ML 모델로 격자 점수를 학습하고, 이를 시군구 내부 softmax 확률로 변환한 뒤 multinomial allocation을 통해 누락된 PV를 격자 단위로 복원하는 empirical spatial reconstruction framework**

---

## 21. 다음 단계

현재 연구계획서 단계에서 다음으로 필요한 것은 다음 두 가지이다.

1. 실제 보유 데이터와 비교하여 `grid_master_table` 컬럼 설계를 확정하는 것
2. CatBoost/XGBoost에 실제로 투입 가능한 GIS 레이어가 무엇인지 점검하는 것

LGCP는 이후 fine-scale point generation을 위한 확장모델로만 유지한다.
