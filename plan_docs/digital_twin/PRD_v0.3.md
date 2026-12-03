# Energy Hub — 제주 에너지 디지털 트윈 (PRD v0.3)

- **트랙**: digital_twin
- **작성일**: 2026-06-12
- **상태**: 확정 (구현 시작)
- **기반**: PRD_v0.2.md 위에 A+B 결합 방식으로 구현
- **목표 릴리스**: 2026-07-03 (3주)

---

## 아키텍처 요약 (2-Layer)

```
[Layer 1 — 실제 제주 지도]  MapLibre + Deck.gl
  발전소 실제 위치 → 송전선 → HVDC → 육지
  Deck.gl TripsLayer: 빛 입자가 실제 경로로 흐름

        ↓ "파이프라인 보기" 버튼

[Layer 2 — 3D 파이프라인 시뮬레이션]  React Three Fiber 팝업
  [바람/태양] → [발전소] → [송전선] → [변전소] → [배전선] → [집 💡]
  실시간 DB 데이터로 속도·밝기·회전수 연동
```

---

## 구현 스택

```
신규 설치 패키지:
  @deck.gl/core @deck.gl/layers @deck.gl/react @deck.gl/geo-layers  ← Layer 1
  three @react-three/fiber @react-three/drei                         ← Layer 2
  @turf/along @turf/length                                           ← 경로 계산
```

---

## Layer 1 — 실제 지도 위 에너지 흐름 (Deck.gl)

### 사용 레이어

| Deck.gl 레이어 | 용도 |
|---------------|------|
| `TripsLayer` | 발전소 → 변전소 → HVDC 빛 입자 이동 |
| `ArcLayer` | HVDC 해저케이블 (제주→해남, 수출/수입 색상) |
| `ScatterplotLayer` | 발전소 위치 (발전량 비례 반경+brightness) |
| `LineLayer` | 154kV 송전선 (흰 선) |

### TripsLayer 데이터 구조

```ts
// /api/v1/twin/jeju/flow 응답
{
  trips: [
    {
      path: [[lng, lat], [lng, lat], ...],  // 발전소→변전소 경로
      timestamps: [0, 50, 100, ...],         // ms 타임스탬프
      source_type: "wind" | "solar" | "gas", // 색상 결정
      power_mw: 142                           // 속도 비례
    }
  ]
}
```

### HVDC ArcLayer

```ts
{
  from: { coordinates: [126.47, 33.45] },  // 서제주변환소
  to:   { coordinates: [126.19, 34.38] },  // 해남변환소 (육지)
  direction: "export" | "import",
  power_mw: 217
}
// 수출: cyan(#00b8d9), 수입: amber(#f0b90b)
```

---

## Layer 2 — 3D 파이프라인 시뮬레이션 (React Three Fiber)

### 씬 구성

```
카메라: 약간 위에서 비스듬히 내려다보기 (isometric-ish, orbit controls)

[왼쪽] 에너지 생산 구역
  풍력터빈 3개  (Three.js 프로시저럴 모델, 블레이드 회전)
  태양광 패널 어레이 (glow 강도 = 현재 PV 발전량)

        ↓ 전기 입자(Points) 흐름 ↓

[중간] 송전/변전 구역
  154kV 송전탑 2개 (wireframe 박스, 타워 형태)
  변전소 박스  (amber glow)
  서제주변환소 (보라 glow, HVDC 표시)

        ↓ 해저케이블 (파란 빛 흐름) ↓

[오른쪽 위] 육지 방향 (작은 표시)
  해남변환소 마커 (dim 처리)

        ↓ 배전선 ↓

[오른쪽] 수요 구역 (제주 시내)
  주택 8채  (불 밝기 = 현재 발전량/수요 비율)
  아파트 3동 (높이 다양, 창문 불빛)
  상가 2개  (네온 효과)
```

### 3D 오브젝트 구현

#### 풍력터빈 (프로시저럴)
```
타워:  CylinderGeometry(1, 2, 80, 8) — 아래 넓고 위 좁은 원기둥
블레이드: 3개, BoxGeometry(1, 30, 0.3) — 120도 간격 배치
        rotation.z += wind_rpm * delta (실시간 RPM)
나셀:  CylinderGeometry(2, 2, 5, 8) — 타워 정상
색상:  MeshStandardMaterial({ color: #e0e0e0, metalness: 0.6 })
RPM:  wind_mw / capacity_mw × max_rpm (현재 풍력 출력 비례)
```

#### 태양광 패널
```
패널:  BoxGeometry(40, 0.3, 25) — 납작한 직사각형
기울기: rotation.x = -0.3 rad (남향 경사)
색상:  MeshStandardMaterial({
  color: #0d1b2a,
  emissive: #1a3a8a,
  emissiveIntensity: pv_ratio × 2.0  // 발전량 비례 glow
})
배치:  3×4 그리드 (12개 패널)
```

#### 전기 입자 흐름
```
Three.js Points 시스템:
  - 경로 (CatmullRomCurve3) 따라 300개 파티클 이동
  - 색상: 발전원에 따라 cyan(풍력) / amber(PV) / 혼합
  - 속도: total_mw / capacity × base_speed
  - 생산구역→변전소: 굵고 빠름
  - 변전소→가정: 가늘고 분기
```

#### 집 (주택)
```
본체:  BoxGeometry(8, 6, 8)
지붕:  ConeGeometry(7, 4, 4) — 피라미드 지붕
창문:  BoxGeometry(1.5, 1.5, 0.1) × 4 — 발광 재질
색상:  창문 emissiveIntensity = delivery_ratio × 1.5
      (전기 도달 시 불 켜짐, 부족 시 어두워짐)
애니:  전기 입자가 집 앞 도달 시 창문 brightness 0→1 점등
```

#### 아파트
```
본체:  BoxGeometry(12, 30, 12) — 고층
창문:  10×4 그리드 = 40개 창문 (개별 emissive)
효과:  전기 도달 시 창문이 순차적으로 켜짐 (위→아래 또는 랜덤)
```

### 실시간 데이터 연동

```ts
// 30초마다 API 호출 → Three.js 씬 업데이트
const data = await fetch('/api/v1/twin/jeju/summary')

turbine.rpm = data.wind_mw / 295 × 30      // 최대 RPM 30
solarGlow.emissiveIntensity = data.pv_mw / 850 × 2.0
particleSpeed = data.total_mw / 1145 × base
houseLight.intensity = data.total_mw / estimatedDemand × 1.5
hvdcParticle.direction = data.hvdc_direction  // export/import
```

### UI 오버레이 (씬 위 HTML)

```
[씬 좌상단]
  WIND   ████ 142 MW  48%
  SOLAR  ████ 326 MW  38%
  TOTAL  ████ 668 MW

[씬 우상단]
  HVDC → 육지 수출  347 MW
  SMP 제주 116.01원

[씬 하단 중앙]
  [실시간 | 일시정지]  [카메라 리셋]  [닫기 ×]
```

---

## API 추가 목록

### `/api/v1/twin/jeju/smp` (신규)
```json
{
  "jeju_price": 116.01,
  "land_price": 116.01,
  "diff": 0.00,
  "direction": "balanced",  // export | import | balanced | curtailment
  "timestamp": "2026-06-12T23:00:00"
}
```

### `/api/v1/twin/jeju/flow` (신규)
```json
{
  "trips": [
    { "path": [...], "timestamps": [...], "source_type": "wind", "power_mw": 142 }
  ],
  "hvdc_arcs": [
    { "from": [126.47, 33.45], "to": [126.19, 34.38], "direction": "export", "power_mw": 217 }
  ]
}
```

### `/api/v1/twin/jeju/summary` (기존 개선)
- `hvdc_direction`, `hvdc_export_mw` 필드 추가
- `smp_jeju`, `smp_land` 필드 추가

---

## 파일 변경 매트릭스

### 신규 파일

```
src/frontend/src/
  components/twin/
    SimulationModal.tsx      ← Three.js 팝업 전체 컨테이너
    ThreeScene.tsx           ← R3F Canvas + Scene 설정
    WindTurbine.tsx          ← 풍력터빈 3D 컴포넌트
    SolarArray.tsx           ← 태양광 패널 어레이
    PowerLine3D.tsx          ← 송전탑 + 전선
    Substation3D.tsx         ← 변전소 박스
    House3D.tsx              ← 주택 컴포넌트
    Apartment3D.tsx          ← 아파트 컴포넌트
    EnergyParticles.tsx      ← 전기 입자 Points 시스템
    HvdcCable3D.tsx          ← HVDC 해저케이블 + 방향
    SimulationOverlay.tsx    ← HTML 오버레이 (수치 표시)
  components/map/
    DeckGlOverlay.tsx        ← Deck.gl MapLibre 통합 컴포넌트
    EnergyTripsLayer.tsx     ← TripsLayer 설정
    HvdcArcLayer.tsx         ← HVDC ArcLayer
  api/
    twinApi.ts               ← smp, flow, hvdc 엔드포인트 추가

src/backend/app/api/v1/
  twin.py                    ← /smp, /flow, /hvdc 엔드포인트 추가

etl/
  setup_fdw.sql              ← SMP 외래 테이블 3개 추가
```

### 수정 파일

```
src/frontend/
  package.json               ← three, r3f, deck.gl, turf 추가
  src/components/twin/
    TwinMap.tsx               ← DeckGlOverlay 통합
    TwinPanel.tsx             ← SmpCard, HvdcCard 추가 + "파이프라인 보기" 버튼
  src/stores/twinStore.ts    ← smp, hvdc, simOpen 상태 추가
```

---

## 구현 순서 (3주)

### Week 1 — 백엔드 + Deck.gl 기반

| 일 | 작업 | 완료 기준 |
|----|------|----------|
| 1 | SMP FDW 외래 테이블 3개 추가 (`setup_fdw.sql`) | `SELECT * FROM smp_hourly LIMIT 1` 동작 |
| 1 | `/twin/jeju/smp` 엔드포인트 | jeju/land 가격, diff, direction 반환 |
| 2 | `/twin/jeju/flow` 엔드포인트 | TripsLayer용 path+timestamps GeoJSON |
| 2 | Deck.gl 패키지 설치 + MapLibre 통합 | 기존 지도에 TripsLayer 렌더 |
| 3 | 발전소별 TripsLayer 흐름 (풍력→변전소) | 빛 입자 이동 확인 |
| 4 | HVDC ArcLayer (제주↔해남, 색상+방향) | 수출/수입 방향 표시 |
| 5 | TwinPanel: SmpCard + HvdcCard + "파이프라인 보기" 버튼 | UI 표시 확인 |

### Week 2 — Three.js 씬 기본

| 일 | 작업 | 완료 기준 |
|----|------|----------|
| 6 | R3F 패키지 설치 + SimulationModal 기본 | 검은 Canvas 팝업 열림 |
| 7 | WindTurbine3D: 타워+블레이드+나셀 | 블레이드 회전 확인 |
| 8 | SolarArray3D: 패널 그리드 + glow | emissive 변화 확인 |
| 9 | EnergyParticles: Points 경로 이동 | 발전소→변전소 흐름 |
| 10 | House3D + Apartment3D: 창문 점등 | 전기 도달 시 불 켜짐 |

### Week 3 — 통합 + 연동 + 마감

| 일 | 작업 | 완료 기준 |
|----|------|----------|
| 11 | 씬 전체 레이아웃 (발전→송전→배전→가정) | 전체 흐름 확인 |
| 12 | 실시간 API 연동 (RPM, glow, 파티클 속도) | 데이터 변화 반영 |
| 13 | SimulationOverlay HTML (수치 표시) | 수치 실시간 갱신 |
| 14 | HvdcCable3D: 해저케이블 씬에 추가 | 수출/수입 방향 표시 |
| 15 | 카메라 컨트롤, 퍼포먼스 최적화, QA | 30fps 유지 |

---

## 성공 기준

- "파이프라인 보기" 버튼 클릭 → 2초 이내 3D 씬 로드
- 풍력터빈 블레이드가 **실제 발전량에 비례**해 회전
- 전기 입자가 발전소에서 집까지 **끊기지 않고** 흐름
- 비전공자가 30초 안에 "전기가 어디서 와서 어디로 가는지" 설명 가능
- 30fps 이상 유지 (Chrome, 1080p 기준)
