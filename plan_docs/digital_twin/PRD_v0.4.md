# 제주 에너지 디지털 트윈 — 구현 기획서 (PRD v0.4)

- **작성일**: 2026-06-12
- **상태**: 구현 준비 완료 (코드베이스 전체 분석 후 작성)
- **목표**: `/twin/jeju` 버튼 클릭 → 에너지 흐름 지도 + "파이프라인 보기" → 3D 시뮬레이션

---

## 1. 현재 코드베이스 완전 파악

### 1.1 파일 구조 (현재 상태)

```
src/frontend/src/
  App.tsx                          ← BrowserRouter, lazy routes (27줄)
  routes/
    JejuTwinPage.tsx               ← TwinTopBar + TwinMap + TwinPanel 레이아웃 (17줄)
    MainPage.tsx                   ← 기존 메인 (수정 불필요)
  components/twin/
    TwinTopBar.tsx    [55줄]       ← ← BACK, LIVE 배지, 시계, 다크모드 토글
    TwinMap.tsx       [615줄]      ← ★ 핵심. MapLibre 3D 지형 + 19개 레이어 + 클릭 팝업
    TwinPanel.tsx     [226줄]      ← PRESENT NOW / TODAY / ASSETS / LAYERS 패널
    TwinEntryCard.tsx [90줄]       ← SidePanel 진입 카드 (60s 폴링)
  stores/
    twinStore.ts                   ← summary, timeseries, layers (7 boolean) 상태
    uiStore.ts                     ← theme (dark/light), layers, panelMode
  api/
    twinApi.ts                     ← fetchJejuSummary, fetchJejuTimeseries, fetchJejuStructures3D
    client.ts                      ← apiFetch<T>("/twin/jeju/...") 베이스 클라이언트
  hooks/
    usePolling.ts                  ← AbortController + visibility 기반 폴링 훅

src/backend/app/api/v1/
  twin.py                          ← 3개 엔드포인트: /summary, /structures3d, /timeseries
  router.py                        ← twin 라우터 이미 등록됨
  utils/
    cache.py                       ← @redis_cached(prefix, ttl) 데코레이터
    geo.py                         ← JEJU_BBOX, bbox_filter(), parse_bbox()
```

### 1.2 현재 TwinMap.tsx 레이어 목록 (19개)

```
GeoJSON source:
  boundaries          → boundary-line (line)
  structures3d        → wind-tower-3d, wind-nacelle-3d, substation-3d,
                         transmission-tower-3d, powerline-overhead-3d,
                         powerline-underground-3d, pv-panel-3d, pv-panel-glow,
                         powerline-submarine-3d (fill-extrusion / fill)

Vector tile source (Martin):
  pv-points           → pv-markers (circle)
  substations         → substations-layer (circle), substation-labels (symbol)
  power-plants        → powerplants-layer (circle), powerplant-labels (symbol)
  power-lines         → powerlines-casing (line), powerlines-layer (line)
  roads               → road-layer (line)
  ev-chargers         → ev-charger-markers (circle)
```

### 1.3 현재 백엔드 패턴 (모든 신규 코드가 따라야 할 규칙)

```python
# 1) 모든 FDW 쿼리는 statement_timeout 설정 + except rollback 필수
await db.execute(text("SET LOCAL statement_timeout = '5000'"))
try:
    result = await db.execute(...)
except Exception:
    await db.rollback()
    # fallback or continue

# 2) 모든 엔드포인트는 @redis_cached 데코레이터
@router.get("/twin/jeju/xxx")
@redis_cached("twin:jeju:xxx", ttl=60)
async def get_xxx(db: AsyncSession = Depends(get_db), response: Response = None) -> Any:
    if response:
        response.headers["Cache-Control"] = "public, max-age=60"
    ...

# 3) JEJU_BBOX는 geo.py에서 import
from app.utils.geo import JEJU_BBOX
XMIN, YMIN, XMAX, YMAX = JEJU_BBOX
```

### 1.4 현재 프론트엔드 패턴

```ts
// 1) MapLibre 레이어 추가는 safe() 헬퍼 안에서
const safe = (label: string, fn: () => void) => {
  try { fn(); } catch (err) { console.error("[TwinMap] FAIL:", label, err); }
};
safe("layer:new-layer", () => map.addLayer({ ... }));

// 2) 레이어 토글은 useEffect + layers 의존성 패턴
useEffect(() => {
  if (!map || !mapReady) return;
  const setVis = (id: string, on: boolean) => {
    if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  };
  setVis("new-layer", layers.newKey);
}, [mapReady, layers]);

// 3) API 호출은 apiFetch<T> 사용
export function fetchJejuSmp(): Promise<JejuSmp> {
  return apiFetch<JejuSmp>("/twin/jeju/smp");
}

// 4) 로컬 헬퍼 컴포넌트는 파일 하단에 정의 (Section, Kpi, AssetRow 등)
// 5) 폴링은 useEffect 내 setInterval + visibilityState 체크
```

---

## 2. 추가 기능 전체 목록

### 2.1 Layer 1 — 지도 위 에너지 흐름 (Deck.gl 애니메이션)

**핵심**: 발전소 → 송전선 → 변환소 → HVDC → 육지 경로를 따라 빛 입자가 실시간 흐름

```
신규 레이어 (TwinMap.tsx에 추가):
  deck-trips       ← Deck.gl TripsLayer (발전소→변전소 경로 입자)
  deck-hvdc-arc    ← Deck.gl ArcLayer (제주↔해남 HVDC 호弧)
  deck-scatter     ← Deck.gl ScatterplotLayer (발전소 발전량 비례 원)

신규 소스 (TwinMap.tsx에 추가):
  flow-lines       ← 에너지 흐름 선 (대시 오프셋 애니메이션용 GeoJSON)
  hvdc-flow-src    ← HVDC 방향 화살표 GeoJSON
```

### 2.2 Layer 2 — 3D 파이프라인 시뮬레이션 (React Three Fiber 팝업)

**핵심**: TwinPanel의 "파이프라인 보기" 버튼 클릭 → 전체화면 팝업

```
[생산] 풍력터빈(회전) + 태양광(glow)
  → [전기 입자 흐름] Points 파티클
  → [변전소] amber 박스
  → [HVDC 케이블] 보라색 튜브
  → [집/아파트] 창문 점등

실시간: DB summary 데이터 → 터빈 RPM, 패널 밝기, 파티클 속도 연동
```

### 2.3 SMP 데이터 연동

**핵심**: pv-data-postgres FDW의 SMP 테이블 3개 활용

```
신규 백엔드:
  GET /api/v1/twin/jeju/smp           ← 현재 jeju/land SMP 비교
  
신규 패널 섹션:
  TwinPanel에 "SMP & HVDC" 섹션 추가  ← 가격 비교 + 방향 인디케이터
```

---

## 3. 파일별 변경 계획 (코드 수준)

### 3.1 백엔드: `twin.py` — 엔드포인트 3개 추가

**기존**: `/summary`, `/structures3d`, `/timeseries` (이미 구현됨)

**추가할 것**:

```python
# ① /twin/jeju/smp — SMP 가격 비교 (30s 캐시)
# pv_data_server FDW의 smp_hourly, smp_realtime_jeju 사용
# 응답: { jeju_price, land_price, diff, direction, timestamp }
# direction: "export" | "import" | "balanced" | "curtailment"

# ② /twin/jeju/flow — 에너지 흐름 경로 GeoJSON (60s 캐시)
# power_line + substation + wind_plant_location 조인으로
# 발전소→변전소 경로 LineString 생성
# 응답: { trips: [{path, timestamps, source_type, power_mw}],
#          hvdc_arcs: [{from, to, direction, power_mw}] }

# ③ /twin/jeju/hvdc — HVDC 방향 + 전력량 (30s 캐시)
# smp 비교 + 풍력+PV 발전량 기반 추론
# 응답: { lines: [{name, voltage, direction, est_mw, from, to}] }
```

**주의**: FDW smp 테이블은 `pv_data_server`에서 아직 외래 테이블로 등록 안 됨
→ `etl/setup_fdw.sql`에 먼저 추가해야 함

### 3.2 ETL: `setup_fdw.sql` — SMP 외래 테이블 추가

```sql
-- pv_data_server는 이미 존재 (twin.py에서 wind_* 테이블 사용 중)
-- 아래만 추가하면 됨

CREATE FOREIGN TABLE IF NOT EXISTS smp_hourly (
    id integer,
    timestamp timestamp without time zone,
    region character varying,
    price double precision
) SERVER pv_data_server OPTIONS (schema_name 'public', table_name 'smp_hourly');

CREATE FOREIGN TABLE IF NOT EXISTS smp_realtime_jeju (
    id integer,
    timestamp timestamp without time zone,
    region character varying,
    price double precision,
    is_confirmed boolean
) SERVER pv_data_server OPTIONS (schema_name 'public', table_name 'smp_realtime_jeju');

CREATE FOREIGN TABLE IF NOT EXISTS smp_weighted_avg (
    id integer,
    period_type character varying,
    period date,
    region character varying,
    price_type character varying,
    weighted_avg double precision
) SERVER pv_data_server OPTIONS (schema_name 'public', table_name 'smp_weighted_avg');
```

### 3.3 프론트엔드: `package.json` — 신규 패키지 4종

```json
{
  "dependencies": {
    "three": "^0.169.0",
    "@react-three/fiber": "^8.17.0",
    "@react-three/drei": "^9.115.0",
    "@deck.gl/core": "^9.1.0",
    "@deck.gl/layers": "^9.1.0",
    "@deck.gl/mapbox": "^9.1.0"
  }
}
```

**왜 turf 제외**: Deck.gl TripsLayer가 timestamps 배열로 경로 보간을 내장 처리함.
별도 turf 없어도 됨.

### 3.4 프론트엔드: `api/twinApi.ts` — 타입 + fetch 함수 추가

**기존**: JejuSummary, JejuTimeseries, JejuStructures3D (그대로 유지)

```ts
// 추가할 인터페이스
export interface JejuSmp {
  jeju_price: number | null;
  land_price: number | null;
  diff: number | null;
  direction: "export" | "import" | "balanced" | "curtailment" | "unknown";
  timestamp: string | null;
}

export interface FlowTrip {
  path: [number, number][];   // [lng, lat][]
  timestamps: number[];       // 0-based ms
  source_type: "wind" | "solar" | "gas" | "oil" | "diesel" | "biogas" | "hydro" | "battery" | "wave";
  power_mw: number;
}

export interface HvdcArc {
  from: [number, number];     // 제주 변환소
  to: [number, number];       // 육지 변환소
  direction: "export" | "import" | "balanced";
  power_mw: number;
  voltage: string;
  name: string;
}

export interface JejuFlow {
  trips: FlowTrip[];
  hvdc_arcs: HvdcArc[];
}

// 추가할 fetch 함수 (기존 apiFetch<T> 패턴 그대로)
export function fetchJejuSmp(): Promise<JejuSmp> {
  return apiFetch<JejuSmp>("/twin/jeju/smp");
}
export function fetchJejuFlow(): Promise<JejuFlow> {
  return apiFetch<JejuFlow>("/twin/jeju/flow");
}
```

### 3.5 프론트엔드: `stores/twinStore.ts` — 상태 확장

**기존 상태** (그대로 유지):
- `summary`, `timeseries`, `layers`, `loading`, `error`

**추가할 상태**:
```ts
// 기존 TwinLayers에 새 토글 추가
interface TwinLayers {
  // 기존 7개 그대로 +
  energyFlow: boolean;  // Deck.gl 흐름 애니메이션 ON/OFF
  hvdcArc: boolean;     // HVDC ArcLayer ON/OFF
}

// 새 최상위 상태
smp: JejuSmp | null;
flow: JejuFlow | null;
simOpen: boolean;       // 3D 시뮬레이션 팝업 열림/닫힘

// 새 setter
setSmp: (s: JejuSmp | null) => void;
setFlow: (f: JejuFlow | null) => void;
setSimOpen: (open: boolean) => void;
```

### 3.6 프론트엔드: `TwinPanel.tsx` — 섹션 2개 추가 + 버튼 1개

**기존 섹션** (순서 유지):
1. PRESENT NOW (wind/pv/total KPI)
2. TODAY 24H (Recharts LineChart)
3. ASSETS
4. LAYERS

**추가할 것**:

```
순서 변경:
1. PRESENT NOW              ← 기존 (wind/pv 에 thermal/battery 추가)
2. [신규] SMP & HVDC        ← SmpCard 섹션
3. TODAY 24H               ← 기존 (SMP 라인 추가)
4. ASSETS                  ← 기존
5. LAYERS                  ← 기존 (energyFlow, hvdcArc 토글 추가)
6. [신규] 파이프라인 버튼    ← 맨 하단, simOpen=true 트리거
```

**SMP & HVDC 섹션 UI**:
```
┌─ SMP & HVDC ──────────────────────────┐
│  JEJU   116.01 원/kWh                 │
│  LAND   116.01 원/kWh                 │
│  DIFF   ± 0.00 원   ⇔ BALANCED       │
│  ─────────────────────────────────    │
│  ① 서제주↔해남  250kV  → 수출 est.   │
│  ② 동제주↔완도  180kV  → 수출 est.   │
└───────────────────────────────────────┘
```

**파이프라인 버튼**:
```tsx
// TwinPanel.tsx 하단 footer 위에 추가
<button
  onClick={() => setSimOpen(true)}
  className="w-full py-2 font-mono text-[11px] uppercase tracking-wider
             border border-accent-cyan/40 bg-accent-cyan/10 text-accent-cyan
             hover:bg-accent-cyan/20 transition-colors"
>
  ▶ 파이프라인 시뮬레이션
</button>
```

### 3.7 프론트엔드: `TwinMap.tsx` — Deck.gl 통합

**통합 방식**: `@deck.gl/mapbox`의 `MapboxOverlay`를 MapLibre control로 추가.
기존 `map.on("load")` 패턴 안에서 초기화. 별도 컴포넌트 불필요.

```ts
// TwinMap.tsx 상단에 추가 (import)
import { MapboxOverlay } from "@deck.gl/mapbox";
import { TripsLayer, ArcLayer, ScatterplotLayer } from "@deck.gl/layers";

// map.on("load") 안 safe() 블록에 추가
const deckOverlayRef = useRef<MapboxOverlay | null>(null);

safe("deck:overlay", () => {
  const overlay = new MapboxOverlay({ layers: [] });
  map.addControl(overlay as any);
  deckOverlayRef.current = overlay;
});

// 별도 useEffect — flow 데이터 변경 시 Deck.gl 레이어 갱신
useEffect(() => {
  const overlay = deckOverlayRef.current;
  if (!overlay || !flow) return;

  const COLOR_MAP: Record<string, [number,number,number]> = {
    wind: [0, 184, 217], solar: [240, 185, 11],
    gas: [246, 70, 93], diesel: [158, 158, 158],
    biogas: [14, 203, 129], hydro: [41, 98, 255],
    battery: [168, 85, 247], wave: [103, 232, 249],
  };

  overlay.setProps({
    layers: [
      new TripsLayer({
        id: "trips",
        data: flow.trips,
        getPath: (d) => d.path,
        getTimestamps: (d) => d.timestamps,
        getColor: (d) => COLOR_MAP[d.source_type] ?? [255,255,255],
        opacity: 0.85,
        widthMinPixels: 2,
        trailLength: 120,
        currentTime: animTime,       // requestAnimationFrame 루프로 증가
        shadowEnabled: false,
      }),
      new ArcLayer({
        id: "hvdc-arcs",
        data: flow.hvdc_arcs,
        getSourcePosition: (d) => d.from,
        getTargetPosition: (d) => d.to,
        getSourceColor: (d) => d.direction === "export" ? [0,184,217] : [240,185,11],
        getTargetColor: (d) => d.direction === "export" ? [0,184,217,50] : [240,185,11,50],
        getWidth: (d) => Math.max(2, d.power_mw / 50),
        opacity: 0.8,
      }),
    ],
  });
}, [flow, animTime]);

// animTime 루프: requestAnimationFrame
const animTimeRef = useRef(0);
useEffect(() => {
  if (!mapReady) return;
  let rafId: number;
  const loop = () => {
    animTimeRef.current = (animTimeRef.current + 1) % 1000;
    setAnimTime(animTimeRef.current);   // useState → re-render 트리거
    rafId = requestAnimationFrame(loop);
  };
  rafId = requestAnimationFrame(loop);
  return () => cancelAnimationFrame(rafId);
}, [mapReady]);
```

**주의**: `setAnimTime`은 매 프레임마다 React 리렌더링을 유발함.
Deck.gl 레이어만 갱신되므로 MapLibre 레이어엔 영향 없지만,
TwinPanel 등 다른 컴포넌트 리렌더링을 막으려면 `animTime`을 별도 context/ref로 격리해야 함.
→ 해결: `deckOverlayRef.current.setProps()`를 `useEffect`가 아닌 `rAF 루프 내`에서 직접 호출.

```ts
// 더 나은 방식 — React 리렌더링 없이 Deck.gl만 갱신
useEffect(() => {
  if (!mapReady) return;
  let t = 0;
  let rafId: number;
  const loop = () => {
    t = (t + 1) % 1000;
    if (deckOverlayRef.current && flowRef.current) {
      deckOverlayRef.current.setProps({
        layers: buildDeckLayers(flowRef.current, t),  // 순수 함수
      });
    }
    rafId = requestAnimationFrame(loop);
  };
  rafId = requestAnimationFrame(loop);
  return () => cancelAnimationFrame(rafId);
}, [mapReady]);
```

### 3.8 신규 파일: `SimulationModal.tsx` (~120줄)

**역할**: 3D 시뮬레이션 전체 컨테이너. `simOpen` 상태로 open/close.

```tsx
// 구조
<div className="fixed inset-0 z-50 bg-black/90 flex flex-col">
  {/* HTML 오버레이 — 수치 표시 */}
  <SimOverlay summary={summary} smp={smp} onClose={closeHandler} />
  
  {/* Three.js Canvas */}
  <Canvas
    camera={{ position: [0, 80, 180], fov: 50 }}
    gl={{ antialias: true, alpha: false }}
    style={{ flex: 1 }}
  >
    <ambientLight intensity={0.3} />
    <directionalLight position={[10, 80, 10]} intensity={1.2} castShadow />
    <ThreeScene summary={summary} smp={smp} />
    <OrbitControls
      minDistance={50} maxDistance={400}
      minPolarAngle={0.2} maxPolarAngle={Math.PI / 2.2}
      target={[0, 20, 0]}
    />
  </Canvas>
</div>
```

### 3.9 신규 파일: `ThreeScene.tsx` (~200줄)

**역할**: Three.js 씬 구성 + 전체 `useFrame` 애니메이션 루프.
SceneObjects와 EnergyParticles를 자식으로 가짐.

```tsx
// 주요 구성
export function ThreeScene({ summary, smp }: Props) {
  const windRpm   = useWindRpm(summary);    // MW → RPM 변환 훅
  const pvGlow    = usePvGlow(summary);     // MW → emissiveIntensity
  const flowSpeed = useFlowSpeed(summary);  // MW → 파티클 속도

  return (
    <>
      <fog attach="fog" args={["#0b0b0e", 150, 600]} />
      <gridHelper args={[400, 40, "#1e1e28", "#111116"]} position={[0, -0.5, 0]} />
      
      {/* 생산 구역 (왼쪽) */}
      <SceneObjects windRpm={windRpm} pvGlow={pvGlow} flowSpeed={flowSpeed} />
      
      {/* 전기 입자 */}
      <EnergyParticles speed={flowSpeed} sourceType="wind" color={[0, 184, 217]} />
      <EnergyParticles speed={flowSpeed * 0.8} sourceType="solar" color={[240, 185, 11]} />
      
      {/* HVDC 효과 */}
      <HvdcBeam direction={smp?.direction ?? "balanced"} />
    </>
  );
}
```

### 3.10 신규 파일: `SceneObjects.tsx` (~320줄)

**역할**: WindTurbine / SolarArray / Substation / House / Apartment — 같은 파일.
이유: 모두 `useFrame`에서 공유 clock.delta를 써야 함. 분리하면 prop 드릴링 복잡해짐.

```tsx
// 씬 레이아웃 (x: 좌우, z: 앞뒤)
//
//  [풍력 3기]  x=-120~-80,  z=-20
//  [태양광]    x=-60~-20,   z=10
//  [송전탑 2]  x=-10~0,     z=0
//  [변전소]    x=20,         z=0
//  [서제주변환소] x=50,      z=0  (HVDC 시작점)
//  [주택 8채]  x=80~140,    z=-15~15
//  [아파트 3동] x=100~130,  z=30~40

// WindTurbine: tower(CylinderGeometry) + nacelle + blade×3
// 블레이드: BoxGeometry(0.8, 28, 0.25), 120도 간격, rotation.z += rpm * delta
//
// SolarPanel: BoxGeometry(5, 0.15, 3.5), rotation.x=-0.3, 3×4 그리드
// emissiveIntensity = pvGlow (0~2.0)
//
// House: BoxGeometry(8,6,8) + ConeGeometry(6,4,4) 지붕
// 창문 4개: BoxGeometry(1.5,1.5,0.1), MeshStandardMaterial emissive=#ffcc44
// intensity = flowSpeed > 0.1 ? 1.2 : 0.05

function WindTurbine({ x, z, rpm }: WindTurbineProps) { ... }
function SolarArray({ x, z, glow }: SolarArrayProps) { ... }
function Substation({ x, z }: { x: number; z: number }) { ... }
function HvdcConverter({ x, z }: { x: number; z: number }) { ... }
function House({ x, z, lit }: { x: number; z: number; lit: boolean }) { ... }
function Apartment({ x, z, lit }: ApartmentProps) { ... }

export function SceneObjects({ windRpm, pvGlow, flowSpeed }: SceneObjectsProps) {
  const lit = flowSpeed > 0.1;
  return (
    <>
      <WindTurbine x={-120} z={-20} rpm={windRpm} />
      <WindTurbine x={-100} z={-10} rpm={windRpm * 0.9} />
      <WindTurbine x={-80}  z={-25} rpm={windRpm * 1.1} />
      <SolarArray  x={-50}  z={10}  glow={pvGlow} />
      <Substation  x={20}   z={0} />
      <HvdcConverter x={50} z={0} />
      {/* 주택 8채 */}
      {[...Array(8)].map((_, i) => (
        <House key={i} x={80 + i * 8} z={-10 + (i % 3) * 10} lit={lit} />
      ))}
      <Apartment x={105} z={35} lit={lit} />
      <Apartment x={120} z={35} lit={lit} />
    </>
  );
}
```

### 3.11 신규 파일: `EnergyParticles.tsx` (~180줄)

**역할**: Three.js Points로 전기 입자 경로 애니메이션. 독립적이라 분리함.

```tsx
// CatmullRomCurve3으로 경로 정의
// 풍력 경로: 터빈(-100,0,-15) → 송전탑(-5,0,0) → 변전소(20,0,0)
//            → HVDC변환소(50,0,0) → 케이블 → 집(90,0,0)
//
// useFrame에서 매 프레임 positions 배열 업데이트
// 각 파티클: 경로의 다른 t(0~1) 위치에서 출발, speed에 비례 이동
// 속도=0이면 파티클 투명 처리 (야간/발전 없을 때)

const PARTICLE_COUNT = 300;

export function EnergyParticles({ speed, color }: Props) {
  const pointsRef = useRef<THREE.Points>(null);
  const positionsRef = useRef(new Float32Array(PARTICLE_COUNT * 3));
  const progressRef = useRef(
    Array.from({ length: PARTICLE_COUNT }, (_, i) => i / PARTICLE_COUNT)
  );

  useFrame((_, delta) => {
    for (let i = 0; i < PARTICLE_COUNT; i++) {
      progressRef.current[i] = (progressRef.current[i] + delta * speed * 0.08) % 1;
      const pt = curve.getPoint(progressRef.current[i]);
      positionsRef.current[i * 3]     = pt.x;
      positionsRef.current[i * 3 + 1] = pt.y + 2;
      positionsRef.current[i * 3 + 2] = pt.z;
    }
    if (pointsRef.current) {
      (pointsRef.current.geometry.attributes.position as THREE.BufferAttribute)
        .needsUpdate = true;
    }
  });

  return (
    <points ref={pointsRef}>
      <bufferGeometry>
        <bufferAttribute
          attach="attributes-position"
          array={positionsRef.current}
          itemSize={3}
          count={PARTICLE_COUNT}
        />
      </bufferGeometry>
      <pointsMaterial size={1.2} color={new THREE.Color(...color.map(c => c/255))}
                      transparent opacity={speed > 0.05 ? 0.9 : 0.1} sizeAttenuation />
    </points>
  );
}
```

---

## 4. 데이터 흐름 전체 그림

```
pv-data-postgres (FDW)
  smp_hourly ──────────────────┐
  smp_realtime_jeju            │      GET /api/v1/twin/jeju/smp
  wind_hangyoung/namdong/seobu ├─────► twin.py (backend)  ──► Redis ──► TwinPanel (SmpCard)
  nambu_generation             │      GET /api/v1/twin/jeju/summary
                               │      GET /api/v1/twin/jeju/flow
energy-hub-db (local)          │
  power_plant ─────────────────┘
  power_line
  substation
  pv_facility

TwinPanel
  ├── PRESENT NOW     ← /summary  (60s 폴링, 기존)
  ├── SMP & HVDC      ← /smp      (30s 폴링, 신규)
  ├── TODAY 24H       ← /timeseries (120s 폴링, 기존)
  ├── ASSETS          ← /summary  (기존)
  ├── LAYERS          ← twinStore.layers (기존 + 2개 추가)
  └── [파이프라인 버튼] ← simOpen=true

TwinMap
  ├── MapLibre 19개 레이어 (기존)
  └── Deck.gl overlay  ← /flow (60s 폴링, 신규)
        ├── TripsLayer (발전소→변전소 입자)
        └── ArcLayer   (HVDC 호弧 제주↔해남)

SimulationModal (simOpen=true 시)
  └── R3F Canvas
        ├── ThreeScene
        │     ├── SceneObjects (터빈/패널/변전소/집 — summary 연동)
        │     └── EnergyParticles (입자 흐름 — summary.total_mw 속도)
        └── SimOverlay (HTML 오버레이 수치)
```

---

## 5. 구현 순서 (3주, 의존성 순서 중요)

### Week 1 — 백엔드 + 데이터 연결

| 순서 | 작업 | 파일 | 의존 |
|------|------|------|------|
| 1 | SMP FDW 외래 테이블 등록 | `etl/setup_fdw.sql` | pv_data_server 이미 존재 |
| 2 | FDW 등록 Docker exec 적용 | DB 직접 실행 | Step 1 |
| 3 | `/twin/jeju/smp` 엔드포인트 | `twin.py` | Step 2 |
| 4 | `/twin/jeju/flow` 엔드포인트 | `twin.py` | power_plant, power_line, wind_plant_location |
| 5 | `twinApi.ts` 타입 + fetch 추가 | `twinApi.ts` | Step 3,4 |
| 6 | `twinStore.ts` smp/flow/simOpen 상태 추가 | `twinStore.ts` | Step 5 |
| 7 | `TwinPanel.tsx` SmpCard 섹션 + 버튼 추가 | `TwinPanel.tsx` | Step 6 |

### Week 2 — Deck.gl 지도 애니메이션

| 순서 | 작업 | 파일 | 의존 |
|------|------|------|------|
| 8 | 패키지 설치 (deck.gl) | `package.json` | — |
| 9 | `TwinMap.tsx`에 MapboxOverlay 초기화 | `TwinMap.tsx` | Step 8 |
| 10 | `buildDeckLayers()` 순수 함수 | `TwinMap.tsx` 하단 | Step 9 |
| 11 | rAF 루프 → deckOverlay.setProps() | `TwinMap.tsx` | Step 10 |
| 12 | flow 데이터 폴링 TwinPanel에 추가 | `TwinPanel.tsx` | Step 5 |
| 13 | TwinMap에서 flowRef 업데이트 | `TwinMap.tsx` | Step 12 |

### Week 3 — Three.js 3D 시뮬레이션

| 순서 | 작업 | 파일 | 의존 |
|------|------|------|------|
| 14 | 패키지 설치 (three, r3f, drei) | `package.json` | — |
| 15 | `SimulationModal.tsx` 기본 Canvas | 신규 | Step 14 |
| 16 | `SceneObjects.tsx` (터빈+패널+집) | 신규 | Step 15 |
| 17 | `EnergyParticles.tsx` | 신규 | Step 16 |
| 18 | `ThreeScene.tsx` 통합 | 신규 | Step 16, 17 |
| 19 | SimOverlay HTML 오버레이 | `SimulationModal.tsx`에 추가 | Step 18 |
| 20 | `JejuTwinPage.tsx`에 SimulationModal 추가 | `JejuTwinPage.tsx` | Step 19 |
| 21 | 실시간 데이터 연동 (rpm, glow, speed) | `ThreeScene.tsx` | summary, smp |
| 22 | 성능 최적화 + QA | — | 전체 |

---

## 6. 주의사항 (코드 작성 시 반드시 준수)

### 6.1 백엔드

- `smp_hourly` 쿼리 시 `statement_timeout = '5000'` 필수 (FDW)
- SMP 데이터 없을 경우 `jeju_price: null` 반환, 클라이언트에서 `"—"` 처리
- `/flow` 엔드포인트는 경로 계산이 무거우므로 TTL 300s 이상 권장
- `JEJU_BBOX` 상수는 `geo.py`에서 import (하드코딩 금지)

### 6.2 TwinMap.tsx (Deck.gl 추가 시)

- `MapboxOverlay`는 `map.on("load")` 안에서 `safe()` 헬퍼로 초기화
- `deckOverlayRef.current.setProps()`는 rAF 루프에서 직접 호출 (useState 사용 금지 → 리렌더링 방지)
- Deck.gl WebGL context는 MapLibre와 별도 canvas에 렌더링됨 — 충돌 없음
- 기존 19개 레이어 ID 변경 금지 (클릭 핸들러에서 레이어 ID를 하드코딩으로 참조함)

### 6.3 Three.js (R3F)

- `SimulationModal`은 `fixed inset-0 z-50` — MapLibre canvas 위에 완전히 덮음
- `Canvas`의 `gl.antialias=true` + `shadows` 는 GPU 부하 — 저사양 폴백: `antialias=false`
- `useFrame` 내부에서 React setState 호출 금지 → ref만 업데이트
- 씬 언마운트 시 `useEffect` cleanup에서 Three.js dispose() 명시적 호출
- R3F `<Canvas>`는 독립 WebGL context → MapLibre/Deck.gl과 GPU 메모리 공유 없음
  단, VRAM 합산 주의 (MapLibre ~100MB + Deck.gl ~50MB + Three.js ~100MB = ~250MB)

### 6.4 twinStore.ts

- `simOpen` 상태는 `twinStore`에 둠 (`uiStore`는 메인 화면 전용)
- `flow` 데이터는 용량이 크므로 폴링 간격 60s (summary 60s와 동기화 가능)
- `smp` 폴링은 30s — FDW 데이터이므로 timeout 설정 필수

---

## 7. 파일별 변경 규모 예상

| 파일 | 변경 유형 | 예상 줄 수 |
|------|----------|-----------|
| `etl/setup_fdw.sql` | 추가 | +20줄 |
| `twin.py` | 추가 | +150줄 (3 엔드포인트) |
| `twinApi.ts` | 추가 | +60줄 (타입+fetch) |
| `twinStore.ts` | 수정 | +25줄 (상태 확장) |
| `TwinPanel.tsx` | 수정 | +80줄 (SmpCard + 버튼) |
| `TwinMap.tsx` | 수정 | +90줄 (Deck.gl 통합) |
| `package.json` | 수정 | +6줄 (패키지) |
| `SimulationModal.tsx` | 신규 | ~120줄 |
| `ThreeScene.tsx` | 신규 | ~200줄 |
| `SceneObjects.tsx` | 신규 | ~320줄 |
| `EnergyParticles.tsx` | 신규 | ~180줄 |
| `JejuTwinPage.tsx` | 수정 | +5줄 (SimulationModal 추가) |
| **합계** | | **~1,356줄** |

---

## 변경 이력

| 버전 | 날짜 | 내용 |
|------|------|------|
| v0.1 | 2026-04-27 | PoC 기본 구조 |
| v0.2 | 2026-06-12 | 에너지 흐름 + SMP + HVDC 방향 설계 |
| v0.3 | 2026-06-12 | A+B 결합 방식 확정 (Deck.gl + Three.js) |
| **v0.4** | **2026-06-12** | **코드베이스 전체 분석 후 구체적 구현 계획 작성** |
