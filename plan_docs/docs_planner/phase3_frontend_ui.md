# Phase 3: 프론트엔드 UI — 상세 계획

작성일: 2026-03-03
예상 소요: 1주
선행 조건: Phase 2 (백엔드 API) 핵심 엔드포인트 완료

---

## 1. 목표

기존 PV 전용 React + MapLibre GL JS 프론트엔드를 **에너지 통합 대시보드**로 확장한다. 사용자가 변수·시간·집계 모드를 선택하면 지도가 동적으로 반응하는 인터랙티브 UI를 구현한다.

---

## 2. 현재 상태 분석

### 2.1 기존 컴포넌트 맵 (667줄 MapView.tsx 포함)

```
App.tsx
├── TopBar                          → Energy Hub 브랜딩으로 교체
├── ErrorBanner                     → 유지
└── MainLayout
    ├── MapView.tsx (667줄)          → 리팩토링 필요 (가장 큰 작업)
    │   ├── LayerToggle.tsx          → 확장 (다변수 레이어 토글)
    │   └── (내장 로직)
    └── SidePanel.tsx
        ├── DashboardSummary.tsx     → 통합 통계로 확장
        ├── SearchPanel.tsx          → 다변수 검색으로 확장
        └── DetailPanel.tsx          → 기상 정보 추가
```

### 2.2 기존 Zustand 스토어

| 스토어 | 상태 | 변경 필요 |
|--------|------|-----------|
| `mapStore` | viewport, selectedId, highlightedId, bbox | + selectedType 추가 |
| `uiStore` | panelMode, dbError, layers | layers 구조 대폭 변경 |
| `searchStore` | query, filters, pagination, results | + variable 필터 추가 |

### 2.3 기존 API 클라이언트

| 파일 | 엔드포인트 | 변경 |
|------|-----------|------|
| `api/facilities.ts` | `/api/facilities/*` | → `/api/v1/map/points`, `/api/v1/site/*` |
| `api/infra.ts` | `/api/substations/bbox`, `/api/power-lines/bbox` | → `/api/v1/map/layers/infra` |
| `api/stats.ts` | `/api/stats` | → `/api/v1/stats/summary` |
| (신규) | — | `/api/v1/demand/*`, `/api/v1/weather/*`, `/api/v1/map/choropleth` |

---

## 3. 신규 컴포넌트 트리

```
App.tsx
├── TopBar.tsx                            (수정) 브랜딩 + 자동갱신 토글
├── ErrorBanner.tsx                       (유지)
└── MainLayout.tsx                        (수정) 3영역 레이아웃
    ├── ControlBar.tsx                    ✨ 신규: 상단 컨트롤 바
    │   ├── VariableSelect.tsx            ✨ 변수 드롭다운
    │   ├── TimeSelect.tsx               ✨ 날짜·시간 선택기
    │   ├── AggModeToggle.tsx            ✨ 집계 모드 라디오
    │   ├── LegendBar.tsx                ✨ 동적 범례
    │   └── LayerMenuButton.tsx          ✨ 레이어 팝오버 트리거
    ├── MapContainer.tsx                  (리팩토링) 지도 래퍼
    │   ├── MapView.tsx                   (리팩토링) 핵심 지도 로직
    │   ├── LayerPanel.tsx               (확장) 확장된 레이어 패널
    │   └── MapTooltip.tsx               ✨ 통합 툴팁 컴포넌트
    ├── DetailPanel.tsx                   (확장) 우측 상세 패널
    │   ├── SiteMeta.tsx                 ✨ 사이트 메타정보
    │   ├── CurrentSummary.tsx           ✨ 현재값 요약 (PV/Wind/Demand)
    │   ├── MiniTimeseries.tsx           ✨ 시계열 차트
    │   └── WeatherInfo.tsx              ✨ 기상 정보
    └── StatusBar.tsx                     ✨ 신규: 하단 상태 바
```

---

## 4. 컴포넌트 상세 설계

### 4.1 ControlBar (상단 컨트롤 바)

**위치**: 지도 위, 전체 너비
**높이**: 56px (모바일: 48px)

#### VariableSelect

```typescript
// 변수 목록 (Phase 2 API의 variable 파라미터와 1:1 대응)
const VARIABLES = [
  { value: "pv_capacity", label: "PV 설비용량", unit: "kW", palette: "YlOrRd" },
  { value: "pv_count", label: "PV 설비수", unit: "개", palette: "Greens" },
  { value: "wind_speed", label: "풍속", unit: "m/s", palette: "Blues" },
  { value: "temperature", label: "기온", unit: "℃", palette: "RdBu_r" },
  { value: "humidity", label: "습도", unit: "%", palette: "GnBu" },
  { value: "demand", label: "전력수요", unit: "MW", palette: "Oranges" },
  { value: "rps_gelec", label: "RPS 발전량", unit: "GWh", palette: "Viridis" },
] as const;
```

**고려사항**:
- 변수 변경 시 지도 소스 데이터 + 레이어 스타일 + 범례 모두 업데이트 필요
- 변수에 따라 **렌더링 모드** 자동 전환:
  - `pv_capacity`, `pv_count` → 마커 + 클러스터 (zoom 의존)
  - `wind_speed`, `temperature`, `humidity` → 관측소 마커 (19개, 반경 원 옵션)
  - `rps_gelec`, `rps_ratio` → 코로플레스 (시군구 폴리곤 채우기)
  - `demand` → 하단 바 수치만 (지도에 별도 표시 없음, 또는 전국 단일 히트맵)

#### TimeSelect

```typescript
interface TimeSelectProps {
  value: Date;              // 현재 선택된 시각
  onChange: (d: Date) => void;
  resolution: "5min" | "1h";  // 변수에 따라 자동 결정
}
```

**고려사항**:
- `demand` 변수: 5분 해상도 → 시간 선택기에 5분 단위 표시
- 나머지 변수: 1시간 해상도 → 시간 선택기에 1시간 단위 표시
- **기본값**: 현재 시각 라운드다운 (예: 14:37 → 14:00)
- 날짜 선택: 캘린더 팝업 (라이브러리: `react-datepicker` 또는 네이티브 `<input type="datetime-local">`)
- **의존성 최소화 원칙**: 네이티브 `datetime-local` 먼저 사용, 커스터마이징 필요 시 `react-datepicker` 추가

#### AggModeToggle

```typescript
type AggMode = "current" | "daily_sum" | "daily_avg";
```

**고려사항**:
- 변수별 유효한 집계 모드 필터링:
  - `pv_capacity`, `pv_count` → `current`만 (시계열 데이터 아님)
  - `wind_speed`, `temperature` → `current`, `daily_avg`
  - `demand` → `current`, `daily_sum`, `daily_avg`
- 유효하지 않은 모드는 disabled 처리

#### LegendBar

```typescript
interface LegendBarProps {
  palette: string;          // 컬러팔레트 이름
  min: number;
  max: number;
  unit: string;
}
```

**고려사항**:
- min/max는 API 응답의 `legend` 객체에서 가져옴 (동적)
- 컬러 렌더링: CSS `linear-gradient` 또는 Canvas (5~7 스톱 컬러)
- 팔레트 구현: MapLibre의 `interpolate` expression과 동일한 색상 배열 사용

### 4.2 MapView 리팩토링

**현재 문제점**:
- 667줄의 단일 컴포넌트에 모든 레이어 로직이 밀집
- PV 전용 하드코딩 (레이어 ID, 색상, 이벤트 핸들러)
- 8개 `useEffect` 훅이 복잡하게 얽힘

**리팩토링 전략**:

```typescript
// 레이어 설정을 데이터 구동 방식으로 전환
interface LayerConfig {
  id: string;
  sourceId: string;
  type: "circle" | "fill" | "line" | "symbol";
  variable: string;              // 어떤 변수일 때 표시
  renderMode: "marker" | "choropleth" | "station";
  paint: maplibregl.CirclePaint | maplibregl.FillPaint | maplibregl.LinePaint;
  visibility: "visible" | "none";
  minzoom?: number;
  maxzoom?: number;
  clusterConfig?: ClusterConfig;
}
```

**관련 훅 분리**:

```
hooks/
├── useMapInit.ts          # 지도 초기화 (1회)
├── useMapLayers.ts        # 레이어 추가/제거/업데이트
├── useMapData.ts          # 데이터 fetch → source setData
├── useMapInteraction.ts   # 클릭/호버/팝업
├── useMapViewport.ts      # bbox/zoom 추적
└── usePolling.ts          # HTTP 폴링 (5분 간격)
```

**고려사항**:
- 기존 `useFacilities` 훅을 `useMapData`로 일반화
- 변수 변경 시: 기존 소스 데이터를 새 데이터로 교체 (소스 ID 재사용)
- 클러스터/코로플레스/마커 전환 시: 레이어 visibility 토글
- MapLibre의 `setData`는 GeoJSON 전체 교체 → 대용량 PV 데이터에서 지연 가능
  - 대안: 작은 데이터(관측소 19개)는 setData, 큰 데이터(PV)는 Vector Tile 고려 (Phase 5)

#### 변수별 렌더링 모드 분기

```typescript
function getLayerConfig(variable: string, zoom: number): LayerConfig[] {
  switch (variable) {
    case "pv_capacity":
    case "pv_count":
      return zoom < 10
        ? [clusterLayer(variable)]     // 시군구 원형 집계
        : [markerLayer(variable)];     // 개별 마커 (컬러 = 값)

    case "wind_speed":
    case "temperature":
    case "humidity":
      return [
        stationMarkerLayer(variable),  // 19개 관측소 큰 원
        stationLabelLayer(variable),   // 값 라벨
        // (선택) radiusCircleLayer(variable)  // 반경 원 (Phase 5)
      ];

    case "rps_gelec":
    case "rps_ratio":
      return [choroplethLayer(variable)];  // 시군구 폴리곤 채우기

    case "demand":
      return [];  // 지도에 마커 없음, 하단 바에만 표시
  }
}
```

#### 코로플레스 렌더링

```typescript
// MapLibre fill-layer로 시군구 폴리곤 색상 채우기
map.addLayer({
  id: "choropleth-fill",
  type: "fill",
  source: "admin-boundaries",    // admin_boundary GeoJSON
  paint: {
    "fill-color": [
      "interpolate", ["linear"],
      ["get", "value"],
      0, "#f7fcf5",
      50, "#74c476",
      100, "#00441b",
    ],
    "fill-opacity": 0.7,
  },
});
```

**고려사항**:
- 행정경계 GeoJSON (732KB)은 한 번만 로드 후 캐시
- choropleth 값은 `/api/v1/map/choropleth`에서 별도 fetch
- 값을 geometry properties에 merge:
  ```typescript
  // boundary GeoJSON + choropleth 값 머지
  const mergedFeatures = boundaries.features.map(f => ({
    ...f,
    properties: {
      ...f.properties,
      value: choroplethMap.get(f.properties.code) ?? 0,
    },
  }));
  ```

### 4.3 DetailPanel (우측 상세 패널)

**기존 315줄 → 4개 서브 컴포넌트로 분리**

#### SiteMeta.tsx — 사이트 메타정보

```typescript
interface SiteMetaProps {
  site: SiteDetail;   // /api/v1/site/{id} 응답
}
// 표시: 이름, ID, 좌표, 상태, 설비용량, 설치연도
```

#### CurrentSummary.tsx — 현재값 요약

```typescript
interface CurrentSummaryProps {
  pv_capacity: number | null;    // kW
  wind_speed: number | null;     // m/s (최근접 관측소)
  demand: number | null;         // MW (전국)
}
```

**고려사항**:
- PV 사이트 선택 시: PV 자체 용량 + 최근접 관측소 기상 + 전국 수요
- 관측소 선택 시: 관측소 기상 데이터 + 전국 수요
- 데이터가 없는 항목은 `—` 표시

#### MiniTimeseries.tsx — 시계열 차트

```typescript
interface MiniTimeseriesProps {
  siteId: number;
  variable: string;     // 현재 선택된 변수
  hours: number;        // 기본 24
}
```

**고려사항**:
- **차트 라이브러리 선택**:
  - Recharts: React 네이티브, 번들 크기 ~40KB gzip, 충분한 기능
  - Chart.js + react-chartjs-2: 범용적이지만 번들 크기 더 큼
  - **권장: Recharts** (이미 React 생태계, SVG 기반, 반응형)
- `package.json`에 `recharts` 추가 필요
- 차트 높이: 150px (패널 내 제한된 공간)
- 변수별 Y축 단위: kW, m/s, ℃, %, MW
- 시계열 데이터가 없으면 "데이터 없음" 플레이스홀더

```tsx
<ResponsiveContainer width="100%" height={150}>
  <LineChart data={timeseriesData}>
    <XAxis dataKey="timestamp" tickFormatter={formatTime} />
    <YAxis unit={currentVariable.unit} />
    <Tooltip />
    <Line type="monotone" dataKey="value" stroke="#3b82f6" dot={false} />
  </LineChart>
</ResponsiveContainer>
```

#### WeatherInfo.tsx — 기상 정보

```typescript
interface WeatherInfoProps {
  stationName: string;
  distanceM: number;
  temperature: number | null;
  humidity: number | null;
  windSpeed: number | null;
  windDirection: number | null;
  rain1h: number | null;
}
```

**고려사항**:
- "가장 가까운 관측소: 화성 (2.3km)" 형태로 표시
- 풍향은 도(°) → 방위 텍스트 변환 (0→N, 90→E, 180→S, 270→W)
- 아이콘: Tailwind CSS + 간단한 SVG (외부 아이콘 라이브러리 최소화)

### 4.4 StatusBar (하단 상태 바)

```typescript
function StatusBar() {
  const { data, lastUpdated } = usePolling("/api/v1/demand/current", 5 * 60 * 1000);

  return (
    <div className="h-8 bg-gray-900 text-gray-300 text-sm flex items-center px-4 gap-6">
      <span>전국 수요: <strong>{data?.current_demand?.toLocaleString()} MW</strong></span>
      <span>공급예비율: <strong>{data?.reserve_rate?.toFixed(1)}%</strong></span>
      <span className="ml-auto text-gray-500">
        최종 갱신: {lastUpdated?.toLocaleTimeString("ko-KR")}
      </span>
    </div>
  );
}
```

**고려사항**:
- 높이 32px, 하단 고정
- 수요 데이터 없을 시: "데이터 대기 중..." 표시
- 공급예비율 < 10% → 빨간색 경고 표시
- 폴링 실패 시: "연결 확인 중..." + 재시도

### 4.5 usePolling 훅

```typescript
function usePolling<T>(url: string, intervalMs: number = 5 * 60 * 1000) {
  const [data, setData] = useState<T | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    const controller = new AbortController();

    const poll = async () => {
      try {
        const res = await fetch(url, { signal: controller.signal });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        if (mounted) {
          setData(json);
          setLastUpdated(new Date());
          setError(null);
        }
      } catch (err) {
        if (mounted && err.name !== "AbortError") {
          setError(err.message);
        }
      }
    };

    poll();  // 즉시 1회 호출
    const timer = setInterval(poll, intervalMs);

    return () => {
      mounted = false;
      controller.abort();
      clearInterval(timer);
    };
  }, [url, intervalMs]);

  return { data, lastUpdated, error };
}
```

**고려사항**:
- AbortController로 언마운트 시 정리
- **향후 WebSocket 전환 시**: 같은 인터페이스(`{ data, lastUpdated, error }`)를 유지하는 `useWebSocket` 훅으로 교체 → 컴포넌트 변경 없음
- 탭 비활성화 시 폴링 중지:
  ```typescript
  useEffect(() => {
    const onVisibility = () => {
      if (document.hidden) clearInterval(timer);
      else { poll(); timer = setInterval(poll, intervalMs); }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, []);
  ```

---

## 5. Zustand 스토어 재설계

### 5.1 mapStore (확장)

```typescript
interface MapState {
  // 기존
  viewport: { center: [number, number]; zoom: number };
  bbox: [number, number, number, number] | null;
  selectedId: number | null;
  highlightedId: number | null;

  // 신규
  selectedType: "pv" | "station" | null;   // 선택된 마커의 타입
  variable: Variable;                       // 현재 표시 변수
  timestamp: Date;                          // 선택된 시각
  aggMode: AggMode;                         // 집계 모드

  // 액션
  setVariable: (v: Variable) => void;
  setTimestamp: (t: Date) => void;
  setAggMode: (m: AggMode) => void;
  selectSite: (id: number, type: "pv" | "station") => void;
  clearSelection: () => void;
}
```

### 5.2 uiStore (확장)

```typescript
interface UiState {
  // 기존
  panelMode: "search" | "detail";
  dbError: boolean;

  // 수정: 레이어 구조 변경
  layers: {
    // PV 상태별
    pvActive: boolean;
    pvStopped: boolean;
    pvRetired: boolean;
    // 인프라
    substation: boolean;
    powerline: boolean;
    // 경계
    boundary: boolean;
    // 관측소
    weatherStation: boolean;
    // 코로플레스
    choropleth: boolean;
  };

  // 신규
  autoRefresh: boolean;         // 자동 갱신 토글
  autoRefreshInterval: number;  // 밀리초 (기본: 300000 = 5분)
}
```

### 5.3 searchStore (확장)

```typescript
interface SearchState {
  // 기존
  query: string;
  page: number;
  results: SearchResult[];
  total: number;
  loading: boolean;

  // 수정: 필터 확장
  filters: {
    status: string[];           // ["정상가동", "가동중단", "폐기"]
    capRange: [number, number]; // kW
    yearRange: [number, number];
    // 신규
    searchType: "pv" | "station" | "all";  // 검색 대상 타입
  };
}
```

---

## 6. API 클라이언트 재구성

```
api/
├── client.ts              # 공통 fetch 래퍼 (에러 핸들링, 인터셉터)
├── mapApi.ts              # /api/v1/map/* (points, choropleth, layers)
├── siteApi.ts             # /api/v1/site/* (detail, timeseries, weather)
├── demandApi.ts           # /api/v1/demand/* (current, timeseries)
├── weatherApi.ts          # /api/v1/weather/* (stations)
├── statsApi.ts            # /api/v1/stats/* (summary)
└── types.ts               # API 응답 타입 정의
```

**고려사항**:
- 기존 `apiFetch` 래퍼를 `client.ts`로 이동
- 응답 타입을 TypeScript interface로 정의하여 타입 안전성 확보
- Vite 프록시 설정은 기존 유지 (`/api/*` → `http://backend:8000`)

---

## 7. 의존성 추가

```json
// package.json에 추가
{
  "dependencies": {
    "recharts": "^2.15.0"        // 시계열 차트
    // react-datepicker는 필요시 추가 (네이티브 datetime-local 우선)
  }
}
```

**고려사항**:
- Recharts: ~40KB gzipped, 번들 크기 수용 가능
- 불필요한 의존성 최소화 원칙:
  - 아이콘: Tailwind CSS + 직접 SVG (heroicons/lucide 불필요)
  - 날짜: 네이티브 Date API + `Intl` (date-fns/dayjs 불필요)
  - 컬러 팔레트: 직접 배열 정의 (d3-scale 불필요)

---

## 8. 반응형 레이아웃

### 데스크톱 (>= 1024px)

```
┌────────────────────────────────────────────────────────────────┐
│  ControlBar (상단 56px)                                         │
├──────────────────────────────────┬─────────────────────────────┤
│  MapView (60%, 나머지 높이)       │  DetailPanel (40%, 나머지 높이) │
├──────────────────────────────────┴─────────────────────────────┤
│  StatusBar (하단 32px)                                          │
└────────────────────────────────────────────────────────────────┘
```

### 태블릿 (768px ~ 1023px)

```
┌────────────────────────────────┐
│  ControlBar (상단 48px)         │
├────────────────────────────────┤
│  MapView (100%, 60vh)          │
├────────────────────────────────┤
│  DetailPanel (100%, 40vh)      │  ← 하단으로 이동 (시트 형태)
├────────────────────────────────┤
│  StatusBar (하단 32px)          │
└────────────────────────────────┘
```

**고려사항**:
- Tailwind CSS breakpoint: `lg:` (1024px) 기준 레이아웃 전환
- DetailPanel 태블릿 모드: 하단 슬라이드업 시트 (drag handle)
- 모바일 (<768px): Phase 5에서 대응 (현재 데스크톱 우선)

---

## 9. 성능 고려사항

| 항목 | 현재 | 개선 방안 |
|------|------|-----------|
| 초기 로드 | 지도 타일 + PV 전체 | 변수 기본값만 로드, 나머지 lazy |
| PV 마커 114K개 | GeoJSON setData | bbox 제한 + zoom 클러스터링 (기존 로직 유지) |
| 행정경계 732KB | API 매번 호출 | 브라우저 캐시 (Cache-Control: 1h) + 메모리 캐시 |
| 코로플레스 값 | — | 값만 fetch (geometry 캐시 재사용) |
| 시계열 차트 | — | 24포인트 = 가벼움, lazy load (패널 열릴 때만) |
| 폴링 5분 | — | 탭 비활성화 시 중지, `visibilitychange` |
| 번들 크기 | ~250KB (현재) | Recharts tree-shaking, dynamic import |

**코드 스플리팅**:
```typescript
// DetailPanel 내 차트는 동적 임포트
const MiniTimeseries = lazy(() => import("./MiniTimeseries"));

// 사용
<Suspense fallback={<ChartSkeleton />}>
  <MiniTimeseries siteId={selectedId} variable={variable} />
</Suspense>
```

---

## 10. 접근성 (Accessibility)

| 항목 | 구현 |
|------|------|
| 키보드 내비게이션 | ControlBar: Tab 이동, Enter 선택 |
| 스크린 리더 | `aria-label` on 지도 컨트롤, 범례, 토글 |
| 색각 이상 | 컬러 + 패턴/크기 이중 인코딩 (마커 크기도 값 반영) |
| 포커스 관리 | 패널 전환 시 첫 번째 포커스 가능 요소로 이동 |

---

## 11. 단계별 구현 순서 (Phase 3 내부)

```
Week 3 Day 1-2: 기반 구조
  ├── Zustand 스토어 확장
  ├── API 클라이언트 재구성 (v1 엔드포인트)
  ├── ControlBar 컴포넌트 (변수·시간·집계)
  └── StatusBar + usePolling 훅

Week 3 Day 3-4: 지도 리팩토링
  ├── MapView 훅 분리 (useMapLayers, useMapData, useMapInteraction)
  ├── 변수별 렌더링 분기 (마커/코로플레스/관측소)
  ├── LegendBar 동적 업데이트
  └── LayerPanel 확장

Week 3 Day 5: 상세 패널 + 통합
  ├── SiteMeta + CurrentSummary
  ├── MiniTimeseries (Recharts)
  ├── WeatherInfo
  └── 전체 통합 테스트 + 반응형 확인
```

---

## 12. 완료 기준

- [ ] ControlBar: 변수 7종 선택 → 지도 자동 업데이트
- [ ] ControlBar: 시간 선택 → timestamp 파라미터로 API 호출
- [ ] ControlBar: 집계 모드 전환 → 유효 모드만 활성화
- [ ] LegendBar: 변수별 동적 min/max + 컬러 팔레트
- [ ] MapView: PV 마커 모드 (zoom 분기 유지)
- [ ] MapView: 관측소 마커 모드 (19개 포인트 + 값 라벨)
- [ ] MapView: 코로플레스 모드 (시군구 폴리곤 채우기)
- [ ] DetailPanel: 4개 서브 컴포넌트 (SiteMeta, CurrentSummary, MiniTimeseries, WeatherInfo)
- [ ] MiniTimeseries: Recharts 24h 라인 차트
- [ ] WeatherInfo: 최근접 관측소 기상 표시
- [ ] StatusBar: 전국 수요 + 예비율 + 5분 폴링
- [ ] usePolling: 탭 비활성화 시 중지
- [ ] 반응형: 데스크톱 (1024px+) + 태블릿 (768px+) 레이아웃
- [ ] 초기 로드 < 3초 (Lighthouse 측정)
