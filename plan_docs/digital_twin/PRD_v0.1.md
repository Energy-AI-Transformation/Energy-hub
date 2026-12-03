# Energy Hub — 제주도 디지털 트윈 (PRD v0.1)

- **트랙**: digital_twin (신규)
- **작성일**: 2026-04-27
- **상태**: Draft (v0.1, PoC 단계)
- **연관 트랙**: ui (MapView/SidePanel), backend (FastAPI v1), martin (벡터타일)
- **목표 릴리스**: 2.5D PoC — 2026-05 중

---

## 1. 개요 (Why)

현재 Energy Hub 메인 대시보드는 한국 전역의 발전소·전력계통·기상을 2D 지도로 표시한다.
본 트랙은 **메인 대시보드 우측에 작은 "Digital Twin" 진입 카드**를 추가하고,
클릭 시 **제주도 한정 2.5D 디지털 트윈 뷰**로 전환되는 기능을 추가한다.

### 1.1 배경

- 제주는 RE100 선도 지역 + 풍력/태양광 비중이 전국 최상위 → 디지털 트윈 PoC에 가장 적합한 작은 지리권역
- 현재 인프라(Martin Rust 벡터타일 + MapLibre 3D terrain + SRTM 30m DEM + FDW 풍력/PV 발전량)로 추가 데이터 수집 없이 2.5D 트윈이 즉시 가능
- 향후 LOD2 건물·1m DEM·실시간 IoT 동기화로 확장할 디지털 트윈 트랙의 첫 진입점 역할

### 1.2 비목표 (Out of Scope, v0.1)

- 건물 LOD2/3D 모델 (별도 v0.2에서 VWorld·국토부 데이터 추가)
- 양방향 IoT 동기화 (디바이스 트윈, 명령 채널)
- 시뮬레이션 엔진 (전력 조류 계산, 수요 예측)
- 다른 지역(전남·울릉도 등) 트윈 — 제주 한정

---

## 2. 사용자 시나리오 (User Story)

### US-1. 메인 → 트윈 진입
> *"메인 지도를 보다가 우측에 'JEJU DIGITAL TWIN' 카드가 보인다. 클릭하면 화면이 전환되며 제주도가 3D로 회전·확대된 시점으로 바뀐다."*

### US-2. 트윈 내 발전 실시간 확인
> *"3D 지형 위에 풍력터빈·PV 마커가 떠 있고, 마우스를 올리면 현재 출력(MW)이 툴팁에 표시된다. 좌측 패널에는 제주 전체 풍력/PV 현재 합산 출력 + 그날의 시간별 그래프가 보인다."*

### US-3. 메인으로 복귀
> *"좌상단 'BACK' 또는 헤더의 ENERGY HUB 로고를 누르면 다시 한국 전역 메인 대시보드로 돌아간다."*

---

## 3. UI/UX 설계

### 3.1 진입점 — Digital Twin 카드

**위치**: 메인 화면 `MainLayout.tsx` 우측 `SidePanel` **상단** 또는 **DashboardPanel 최상단 위젯**

```
┌───────────────────────────────┐
│  ENERGY HUB                   │ ← TopBar (기존)
├──────────────┬────────────────┤
│              │ ┌────────────┐ │
│              │ │ 🌀 JEJU    │ │ ← 신규 카드 (140×72px)
│              │ │ DIGITAL    │ │
│              │ │ TWIN  →    │ │
│   MapView    │ └────────────┘ │
│   (전역)     │                │
│              │  OVERVIEW      │ ← 기존 SidePanel 탭
│              │  SEARCH        │
│              │  DETAIL        │
└──────────────┴────────────────┘
```

- **스타일**: Hyperbeat Trader 톤 유지 — `bg-hb-panel`, `border-hb-border`, accent `cyan=#00b8d9`
- **인터랙션**:
  - hover → 좌측 그라디언트 펄스, "→" 화살표 1px 우측 시프트
  - 좌상단에 작은 LIVE 점(0ecb81 깜박임)으로 실시간성 암시
- **카피**:
  - 헤더: `JEJU DIGITAL TWIN`
  - 서브: `풍력 N% · PV N% · 실시간` (현재 제주 발전량 합산 미니 텍스트)

### 3.2 진입 전환

**라우팅**: React Router 추가 — 기존: `/` (메인) / 신규: `/twin/jeju`
**전환 효과**: 200ms fade + MapLibre `flyTo({ center: [126.55, 33.38], zoom: 9.5, pitch: 60, bearing: -20, duration: 1500 })`

### 3.3 트윈 뷰 레이아웃 (`/twin/jeju`)

```
┌─────────────────────────────────────────────────┐
│ ← BACK   JEJU DIGITAL TWIN · LIVE   2026-04-27  │ ← TwinTopBar
├──────────────┬──────────────────────────────────┤
│              │  PRESENT NOW                     │
│              │  ─ 풍력  142 MW (88%)            │
│              │  ─ PV    326 MW (74%)            │
│              │  ─ 합계  468 MW                  │
│  3D Map      │                                  │
│  (제주 only) │  TODAY                            │
│  pitch=60°   │  [Recharts 시간별 그래프]         │
│              │                                  │
│              │  ASSETS                          │
│              │  ─ 풍력터빈   124기              │
│              │  ─ PV 발전소  3,210개            │
│              │  ─ 변전소     11개               │
│              │  ─ EV 충전소  892개              │
│              │                                  │
│              │  LAYERS                          │
│              │  [ ] 행정경계  [x] 풍력  ...     │
└──────────────┴──────────────────────────────────┘
```

- **3D 지도 우측 패널** (320px 폭): 제주 KPI · 시계열 · 자산 카운트 · 레이어 토글
- **카메라 락**: 제주 BBOX 외부로 이동 시 자동 복귀 (`maxBounds: [[125.8, 32.9], [127.2, 33.7]]`)
- **terrain3d 강제 ON**: `setTerrain({ source: "terrain-dem", exaggeration: 2.5 })` 항상 활성

---

## 4. 기능 요구사항 (Functional Requirements)

| ID | 요구사항 | 우선순위 |
|----|---------|---------|
| FR-1 | 메인 우측에 Digital Twin 진입 카드 표시 | P0 |
| FR-2 | 카드 클릭 시 `/twin/jeju` 라우트로 전환 + flyTo 애니메이션 | P0 |
| FR-3 | 트윈 뷰는 제주 BBOX `(126.1–127.0, 33.1–33.6)` 한정 카메라 락 | P0 |
| FR-4 | 3D terrain + hillshade 강제 활성화 | P0 |
| FR-5 | 풍력·PV·변전소·송전선·EV충전소 레이어 BBOX 필터 적용 | P0 |
| FR-6 | 우측 패널: 제주 발전량 합산 KPI (실시간, 60s 폴링) | P0 |
| FR-7 | 우측 패널: 당일 시간별 시계열 차트 (풍력+PV) | P1 |
| FR-8 | 자산 카운트 카드 (풍력/PV/변전소/EV) | P1 |
| FR-9 | 레이어 토글 (트윈 전용 축소된 LayerToggle) | P1 |
| FR-10 | BACK 버튼 / 로고 클릭으로 메인 복귀 (`/`) | P0 |
| FR-11 | 카드 미니 텍스트에 현재 제주 발전 % 실시간 반영 | P2 |
| FR-12 | 다크/라이트 모드 동기화 | P1 |

---

## 5. 데이터 / API 설계

### 5.1 신규 백엔드 엔드포인트

| 엔드포인트 | 메서드 | 응답 | 캐시 | 비고 |
|-----------|-------|------|------|------|
| `/api/v1/twin/jeju/summary` | GET | `{ wind_mw, pv_mw, total_mw, wind_pct, pv_pct, asset_counts: { wind, pv, substation, ev } }` | 60s | 카드 미니텍스트 + 우측 패널 KPI |
| `/api/v1/twin/jeju/timeseries` | GET | `{ ts, wind_mw, pv_mw }[]` (당일 5분 단위) | 60s | 우측 패널 차트 |
| `/api/v1/twin/jeju/assets` | GET | GeoJSON FeatureCollection (BBOX 필터) | 300s | 트윈 전용 자산 레이어 (선택) |

- 기존 `/api/v1/generation/plants`, `/api/v1/map/points` 등을 BBOX 파라미터로 재활용 가능 → **신규 엔드포인트 최소화**
- `wind_pct`, `pv_pct`는 제주 풍력/PV 설비용량 합 대비 현재 출력 (임시: KPX/제주에너지공사 공개치 하드코딩, v0.2에서 DB화)

### 5.2 기존 데이터 활용

- **풍력 실시간**: FDW `wind_*` (pv-data-postgres) → `addr ILIKE '%제주%'` 또는 BBOX 공간필터
- **PV 실시간**: FDW `nambu_plants/generation`, `namdong_plants/generation` 중 제주 분
- **PV 설비**: `pv_facility` (114K건) BBOX 필터
- **변전소/송전선**: `substation`, `power_line` BBOX 필터
- **EV 충전소**: `ev_charger_latest` BBOX 필터
- **DEM**: 기존 `terrain-tiles/` 그대로 재사용 (제주 영역 zoom 8–12 타일 포함됨)

### 5.3 BBOX 표준값

```
JEJU_BBOX = (126.10, 33.10, 127.00, 33.60)  # (west, south, east, north)
JEJU_CENTER = (126.55, 33.38)
JEJU_ZOOM_DEFAULT = 9.5
```

---

## 6. 아키텍처

### 6.1 변경 파일 매트릭스

| 영역 | 파일 | 변경 유형 |
|------|------|----------|
| **Frontend** | `src/frontend/src/App.tsx` | React Router 도입 |
| | `src/frontend/src/routes/MainPage.tsx` | 신규 (기존 MainLayout 래핑) |
| | `src/frontend/src/routes/JejuTwinPage.tsx` | 신규 |
| | `src/frontend/src/components/twin/TwinEntryCard.tsx` | 신규 (진입 카드) |
| | `src/frontend/src/components/twin/TwinMap.tsx` | 신규 (제주 한정 MapView) |
| | `src/frontend/src/components/twin/TwinPanel.tsx` | 신규 (우측 KPI 패널) |
| | `src/frontend/src/components/twin/TwinTopBar.tsx` | 신규 |
| | `src/frontend/src/stores/twinStore.ts` | 신규 (Zustand) |
| | `src/frontend/src/api/twin.ts` | 신규 |
| | `src/frontend/src/components/panels/SidePanel.tsx` | TwinEntryCard 삽입 |
| **Backend** | `src/backend/app/api/v1/twin.py` | 신규 |
| | `src/backend/app/api/v1/router.py` | twin 라우터 등록 |
| | `src/backend/app/utils/geo.py` | `JEJU_BBOX` 상수 추가 |
| **Infra** | `src/nginx/nginx.conf` | 변경 없음 (이미 SPA 라우팅) |
| | `src/martin/martin.yaml` | 변경 없음 |

### 6.2 컴포넌트 트리

```
App
 └─ Router
     ├─ "/"        → MainPage
     │              └─ MainLayout (기존)
     │                  └─ SidePanel
     │                      └─ TwinEntryCard ★ 신규
     └─ "/twin/jeju" → JejuTwinPage ★ 신규
                       ├─ TwinTopBar
                       ├─ TwinMap (MapLibre, BBOX 락)
                       └─ TwinPanel
                           ├─ TwinKpiCard
                           ├─ TwinTimeseries
                           ├─ TwinAssetCounts
                           └─ TwinLayerToggle
```

### 6.3 상태 관리 (twinStore)

```ts
interface TwinState {
  summary: { wind_mw, pv_mw, total_mw, wind_pct, pv_pct } | null;
  timeseries: { ts, wind_mw, pv_mw }[];
  assetCounts: { wind, pv, substation, ev } | null;
  layers: { wind: boolean, pv: boolean, substation: boolean, ev: boolean, road: boolean };
  lastUpdated: number;
  loading: boolean;
  error: string | null;
}
```

폴링: `usePolling` 훅 재사용, 60초 간격, `visibilitychange` 시 일시정지.

---

## 7. 비기능 요구사항 (Non-Functional)

- **성능**: 트윈 진입 후 첫 렌더 ≤ 2.0s (LCP), terrain 타일은 캐시 히트 시 ≤ 500ms
- **메모리**: 트윈 페이지 GPU VRAM ≤ 256MB (terrain + 마커 1만개 이내)
- **호환성**: 모바일은 v0.1 비대응 (≥ 1024px 해상도 권장)
- **접근성**: 진입 카드 `role=button`, 키보드 Enter 동작, aria-label `"제주도 디지털 트윈으로 이동"`
- **라이트모드**: hb 팔레트 라이트 변형과 일관

---

## 8. 구현 단계 (Milestones)

| 단계 | 작업 | 산출물 | 예상 |
|------|------|--------|------|
| **M0** | React Router 도입 + 빈 `/twin/jeju` 라우트 | App.tsx, MainPage.tsx, JejuTwinPage.tsx | 0.5d |
| **M1** | TwinEntryCard SidePanel 상단 배치 + 클릭 라우팅 | TwinEntryCard.tsx | 0.5d |
| **M2** | TwinMap — 제주 BBOX 락 + 3D terrain 강제 + 기존 벡터타일 BBOX 필터 | TwinMap.tsx | 1.5d |
| **M3** | Backend `/api/v1/twin/jeju/summary` + `/timeseries` | twin.py, router.py | 1.0d |
| **M4** | TwinPanel UI (KPI · 차트 · 자산 카운트 · 레이어) | TwinPanel.tsx 외 | 1.5d |
| **M5** | flyTo 전환 애니메이션 + BACK 동선 + 다크/라이트 | 통합 | 0.5d |
| **M6** | 카드 미니텍스트 실시간 반영 (FR-11) | TwinEntryCard 폴링 | 0.5d |
| **M7** | QA + 문서 + PRD v0.2 (확장 계획) | 문서 | 0.5d |

**합계**: 약 6.5인일 (1주 PoC 가능)

---

## 9. 리스크 & 가정

| 리스크 | 영향 | 대응 |
|--------|------|------|
| FDW에서 제주 풍력/PV를 BBOX·주소로 분리하기 어려울 수 있음 | 데이터 부정확 | 발전소 메타테이블에 `region='제주'` 컬럼 추가 (ETL 단계) |
| 설비용량 합계(`wind_pct` 분모)가 DB에 없음 | KPI 표시 불가 | v0.1은 KPX 공개치 하드코딩 → v0.2에 capacity 컬럼화 |
| terrain-rgb 타일이 zoom 12 이상 미생성 | 가까이 줌인 시 평평해짐 | 트윈 maxZoom 12로 클램프, 또는 zoom 13–14 추가 생성 (~수백 MB) |
| MapLibre `pitch=60` 시 마커 클릭 좌표 정확도 저하 | UX 저하 | unproject로 보정, 또는 클릭 시 일시 pitch=0 |
| React Router 도입으로 기존 SPA 동작 회귀 | 회귀 | 기존 페이지를 `MainPage`로 그대로 래핑, 라우트는 추가만 |

### 가정

- 제주 풍력/PV 발전량은 FDW를 통해 `addr ILIKE '%제주%'` 또는 좌표 BBOX로 분리 가능하다
- 사용자는 먼저 메인 대시보드를 본 뒤 트윈에 진입한다 (메인 → 트윈 단방향)
- v0.1은 데스크톱 위주 (1280px 이상)

---

## 10. 향후 확장 (Out of v0.1, → v0.2+)

- **v0.2**: VWorld 건물 footprint + height → `fill-extrusion`으로 LOD1 건물
- **v0.3**: 국토지리정보원 5m DEM (제주만 ~수GB) 교체 → terrain 디테일 향상
- **v0.4**: 시뮬레이션 — 풍속 × 터빈 곡선으로 5분 후 출력 예측, 지도에 색상 오버레이
- **v0.5**: 양방향 IoT 채널 (WebSocket + Redis Pub/Sub) — 디바이스 트윈 모델
- **v0.6**: KEPCO 제주 계통도 + 연계 토폴로지 그래프 사이드 뷰
- **v0.7**: Rust 네이티브 렌더 PoC (`maplibre-rs` 또는 `rerun`) — WebGPU 비교

---

## 11. 측정 지표 (Success Metrics)

- **사용자**: 메인 진입 사용자 중 ≥ 30%가 트윈 카드 클릭 (1주차 기준)
- **성능**: 트윈 진입 LCP p95 ≤ 2.5s, terrain 캐시 히트율 ≥ 80%
- **데이터 신선도**: 트윈 KPI lag p95 ≤ 90s (FDW 5분 + 폴링 60s + 네트워크)
- **에러**: 트윈 페이지 5xx 비율 < 0.5%

---

## 12. 변경 이력

- **v0.1 (2026-04-27)**: 최초 작성, 2.5D PoC 범위 정의

---

## 부록 A. UI 시안 (텍스트 와이어프레임)

### A.1 진입 카드 (SidePanel 상단)

```
╔═══════════════════════════════╗
║ ● LIVE                        ║
║                               ║
║   🌀 JEJU                     ║
║   DIGITAL TWIN          →     ║
║                               ║
║   풍력 88% · PV 74%           ║
╚═══════════════════════════════╝
```

### A.2 트윈 뷰 (전체)

```
┌──────────────────────────────────────────────────────────┐
│ ←  JEJU DIGITAL TWIN · LIVE          2026-04-27 14:32   │
├──────────────────────────────────────┬───────────────────┤
│                                      │ PRESENT NOW       │
│            ╱╲                        │ ─────────────     │
│         ╱╲╱  ╲   (3D 한라산)          │ WIND   142 MW     │
│       ╱  ●●  ╲                       │ PV     326 MW     │
│     ╱    ●    ╲                      │ TOTAL  468 MW     │
│   ╱   ●    ●   ╲                     │                   │
│ ╱_______●_______╲                    │ TODAY             │
│                                      │ ╭───────────────╮ │
│  ● = 풍력터빈 (점멸)                  │ │  ╱╲    ╱╲     │ │
│  ◆ = PV 발전소                       │ │ ╱  ╲  ╱  ╲    │ │
│  ◯ = 변전소                          │ ╰───────────────╯ │
│                                      │                   │
│                                      │ ASSETS · LAYERS   │
└──────────────────────────────────────┴───────────────────┘
```

---

## 부록 B. 의사결정 로그

- **왜 제주만?** — 작은 BBOX + 풍부한 RE 발전량 + KPX 공시 분리 가능 → PoC 성공률 높음
- **왜 라우팅 (모달 아님)?** — flyTo+pitch 변경 후 메인으로 깔끔하게 복귀하려면 별도 페이지가 상태 관리에 유리. 모달은 카메라 상태 충돌 위험
- **왜 우측 카드 (좌측 아님)?** — 좌측은 LayerToggle/ControlBar 영역, 우측 SidePanel 상단에 두면 시선 흐름이 자연스러움
- **왜 v0.1에 시뮬 미포함?** — 시뮬은 모델 검증 필요, PoC 단계에서는 시각화·모니터링에 집중
