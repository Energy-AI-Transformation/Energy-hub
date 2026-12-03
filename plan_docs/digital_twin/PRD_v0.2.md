# Energy Hub — 제주 에너지 디지털 트윈 (PRD v0.2)

- **트랙**: digital_twin
- **작성일**: 2026-06-12
- **상태**: Draft (v0.2 — 진짜 디지털 트윈으로 업그레이드)
- **연관 트랙**: ui, backend (FastAPI v1), martin (벡터타일), SMP FDW
- **기반 문서**: PRD_v0.1.md (2026-04-27) — v0.1은 PoC 수준, v0.2는 완전한 디지털 트윈
- **목표 릴리스**: 2026-07 (M6 기준)

---

## 0. v0.1 vs v0.2 — 무엇이 달라지나

| 항목 | v0.1 (현재) | v0.2 (목표) |
|------|-------------|-------------|
| 입체감 | fill-extrusion 폴리곤 (단색 박스) | 3D 지형 + 발전소 유형별 실제 높이·색상 구분 |
| 에너지 흐름 | 없음 | **살아있는 애니메이션** — 발전소→변전소→HVDC 흐름 |
| 제주-육지 연결 | 없음 | HVDC 해저케이블 실시간 전력 방향(수출/수입) |
| SMP 가격 | 없음 | **실시간 제주 vs 육지 SMP 비교** + 색상 인코딩 |
| 발전소 종류 | PV + 풍력만 | solar/wind/LNG/diesel/biogas/hydro/oil/wave/battery **전부** |
| 직관성 | 데이터 읽어야 이해 | **누구든 3초 안에** 에너지가 어디서 어디로 흐르는지 파악 |

---

## 1. 목표 (Why)

제주도는 대한민국에서 유일하게 **섬 전력망**을 운영하는 지역으로,
육지와 HVDC 해저케이블 2회선으로 연결되어 있다.
태양광·풍력이 급증하면서 출력제한(Curtailment)과 SMP 변동이 자주 발생한다.

**v0.2 목표**: "제주 에너지 흐름이 실시간으로 보인다" — 발전소에서 전기가 만들어져
송전선→변전소→HVDC 케이블을 타고 육지로 이동하는 과정을 누구나 이해하는 시각화.

### 1.1 핵심 사용자 스토리

> *지도 화면을 열면, 제주 전역에 발전소들이 빛나고 있다.
> 풍력터빈에서 노란 불꽃이 반짝이고, 태양광 단지에서 주황빛이 퍼져나온다.
> 그 빛들이 송전선을 따라 흘러 변전소에 모이고, 서제주변환소에서
> 보라색 빛줄기가 해협을 가로질러 해남으로 뻗어간다.
> 우측 패널에는 "제주 → 육지 수출 중 · 347 MW" 라고 표시된다.*

---

## 2. 데이터 현황 (DB 검증 완료, 2026-06-12)

### 2.1 제주 발전소 전체 목록 (power_plant 테이블)

| 발전 유형 | 개수 | 대표 시설 |
|----------|------|----------|
| **solar** | 702 | Solar farm (전역 분산) |
| **wind** | 165 | 한경·김녕·행원 풍력 단지 |
| **diesel** | 8 | 남제주·성산 디젤 발전소 |
| **biogas** | 3 | 제주회천·한라산·축산 LFG |
| **biomass** | 2 | 제주토평·서광 바이오 |
| **hydro** | 2 | 제주고산·대산 소수력 |
| **oil** | 2 | 제주화력(LNG)·남제주화력 |
| **gas** | 1 | 한림복합화력 (105MW) |
| **wave** | 1 | 파력 발전소 |
| **battery** | 1 | ESS 배터리 (126.47, 33.46) |
| **합계** | **888** | |

추가: `pv_facility` 테이블에 전기사업허가 기준 **1,788개 PV 설비 (592 MW)**

### 2.2 전력 인프라 (제주 BBOX 기준)

| 유형 | 수 | 전압 |
|------|----|------|
| 변전소 | 13 | 154kV (11개) + 서제주변환소 250kV + 동제주 180kV |
| 154kV 가공선 | 다수 | 제주 섬 내 루프 |
| 154kV 지중선 | 다수 | 시내 구간 |
| **HVDC 해저케이블 ①** | 1 | 250kV — 서제주변환소 → 해남변환소 (육지) |
| **HVDC 해저케이블 ②** | 1 | 180kV — 동제주 → 완도 방향 |
| 150kV 케이블 | 1 | 보조 연계선 |

### 2.3 SMP 데이터 (pv-data-postgres FDW)

| 테이블 | 내용 | 사용처 |
|--------|------|--------|
| `smp_hourly` | 시간별 SMP — region: jeju/land/unified | 실시간 가격 비교 |
| `smp_realtime_jeju` | 제주 실시간 SMP (is_confirmed) | 현재 가격 표시 |
| `smp_weighted_avg` | 일/월별 가중평균 | 트렌드 차트 |

샘플: 2026-06-11 23:00 기준 jeju=116.01원/kWh, land=116.01원/kWh

---

## 3. 핵심 UX 컨셉 — "살아있는 에너지 흐름"

### 3.1 시각 언어 정의

```
[발전소 유형별 색상]
  태양광 (solar)   → 주황  #f0b90b  ☀ (오렌지-옐로우)
  풍력 (wind)      → 하늘  #00b8d9  🌀 (시안-블루)
  LNG/gas         → 빨강  #f6465d  🔥 (레드)
  디젤 (diesel)   → 회색  #9e9e9e  ⚡
  바이오 (biogas) → 초록  #0ecb81  🌿
  수력 (hydro)    → 파랑  #2962ff  💧
  ESS (battery)   → 보라  #a855f7  🔋
  파력 (wave)     → 하늘  #67e8f9  🌊

[에너지 흐름 화살표]
  제주 내 송전   → 흰 점선 이동 (속도 ∝ 전력량)
  HVDC 수출(→육지) → cyan 빛줄기, 왼→오 방향
  HVDC 수입(→제주) → amber 빛줄기, 오→왼 방향

[SMP 가격 배경]
  제주 SMP > 육지  → 지도 배경 미세 amber tint (수출 유리)
  제주 SMP < 육지  → 지도 배경 미세 blue tint (수입 중)
  제주 SMP = 육지  → 기본 (시장 균형)
```

### 3.2 화면 레이아웃

```
┌─────────────────────────────────────────────────────────────────┐
│ ←BACK   🏝 JEJU DIGITAL TWIN  ●LIVE  14:32        [DARK/LIGHT] │ ← TwinTopBar
├────────────────────────────────────────┬────────────────────────┤
│                                        │ ┌──── POWER NOW ─────┐ │
│                                        │ │ ☀ SOLAR   326 MW   │ │
│   [3D 제주 지형 + 발전소 아이콘]         │ │ 🌀 WIND   142 MW   │ │
│                                        │ │ 🔥 THERMAL 200 MW  │ │
│   ●●● = 풍력 (pulse 애니)              │ │ 🔋 BATTERY  0 MW   │ │
│   ◆◆◆ = 태양광 (glow)                │ │ ─────────────────  │ │
│   🔥  = LNG/화력 (flame)              │ │ TOTAL    668 MW    │ │
│                                        │ └────────────────────┘ │
│   ~~~~~~~~~~~~ HVDC ~~~~~~~~~~~~~       │ ┌──── SMP PRICE ─────┐ │
│   [animated cyan 빛줄기 → 해협 건너]    │ │ JEJU  116.01 원    │ │
│                                        │ │ LAND  116.01 원    │ │
│               육지 (해남)              │ │ ↔ DIFF  0.00 원    │ │
│                  ●                     │ └────────────────────┘ │
│                                        │ ┌──── HVDC LINK ─────┐ │
│                                        │ │ ① 서제주↔해남 250kV│ │
│                                        │ │   →수출 중  217 MW │ │
│                                        │ │ ② 동제주↔완도 180kV│ │
│                                        │ │   →수출 중  130 MW │ │
│                                        │ └────────────────────┘ │
│                                        │ ┌──── TODAY ─────────┐ │
│                                        │ │ [Recharts 시계열]   │ │
│                                        │ │ 풍력─ PV── SMP····  │ │
│                                        │ └────────────────────┘ │
│                                        │ LAYERS  ASSETS  PLANTS │
└────────────────────────────────────────┴────────────────────────┘
```

---

## 4. 기능 요구사항

### 4.1 지도 레이어

| ID | 레이어 | 구현 방식 | 데이터 소스 |
|----|--------|-----------|-------------|
| L-1 | **3D 지형** | MapLibre terrain3d (DEM) | 기존 terrain-tiles/ |
| L-2 | **태양광 발전소** | fill-extrusion (capacity 비례 높이) | pv_facility + power_plant/solar |
| L-3 | **풍력터빈** | fill-extrusion 8각 원기둥 (MW 비례 높이) | power_plant/wind |
| L-4 | **LNG/화력** | fill-extrusion 굴뚝형 (높이 고정 100m) | power_plant/gas,oil,diesel |
| L-5 | **바이오/수력/ESS** | circle 마커 (아이콘 구분) | power_plant/biogas,hydro,battery,wave |
| L-6 | **변전소** | fill-extrusion 박스 (18m) | substation |
| L-7 | **154kV 가공선** | fill-extrusion buffer 공중 파이프 (25~32m) | power_line/line |
| L-8 | **154kV 지중선** | fill-extrusion buffer 지하 파이프 (-8~-3m) | power_line/cable |
| L-9 | **HVDC ① 250kV** | fill-extrusion 해저 파이프 (두께 15m) | power_line/cable/250000 |
| L-10 | **HVDC ② 180kV** | fill-extrusion 해저 파이프 | power_line/cable/180000 |
| L-11 | **에너지 흐름 애니메이션** | MapLibre animated GeoJSON + requestAnimationFrame | 계산된 flow vectors |
| L-12 | **발전소 Pulse 원** | circle + opacity animation | 실시간 출력 데이터 |
| L-13 | **HVDC 방향 화살표** | symbol layer (arrow icon) | SMP 비교 결과 |
| L-14 | **행정경계** | line (제주 sigungu) | admin_boundary |

### 4.2 에너지 흐름 애니메이션 (핵심)

**방식**: MapLibre GeoJSON source를 `requestAnimationFrame`으로 매 프레임 갱신.
대시 오프셋(`line-dasharray`)을 이동시켜 흐르는 선 효과 구현.

```
발전소 → (점선 이동) → 인근 154kV 라인 → 변전소 → HVDC 변환소 → 해저케이블 → 육지
```

- **속도**: 발전량에 비례 (많이 발전할수록 빠르게 흐름)
- **색상**: 발전원 색상 → 변전소에서 혼합 → HVDC는 cyan/amber (수출/수입)
- **HVDC 방향**: SMP 비교로 판단
  - jeju SMP ≥ land SMP → 수출 (제주→육지, cyan 화살표)
  - jeju SMP < land SMP → 수입 (육지→제주, amber 화살표)

### 4.3 SMP 통합

| ID | 기능 | 데이터 | 폴링 |
|----|------|--------|------|
| S-1 | 현재 제주 SMP (원/kWh) | `smp_realtime_jeju` 최신 | 60s |
| S-2 | 현재 육지 SMP | `smp_hourly WHERE region='land'` 최신 | 60s |
| S-3 | 제주-육지 가격차 (Δ원) | 계산 | — |
| S-4 | HVDC 흐름 방향 추론 | SMP 차이 부호 | — |
| S-5 | 오늘 SMP 시계열 차트 | `smp_hourly` 24h | 120s |
| S-6 | 일별 가중평균 추이 | `smp_weighted_avg` 30d | 3600s |

### 4.4 발전소 유형별 3D 표현

```
[풍력터빈]
  타워:  8각 실린더, 반경 5~13m, 높이 78~150m (MW 비례)
  나셀:  타워 정상 두꺼운 디스크, 두께 12~22m
  색상:  흰색 타워 + 시안 나셀
  애니:  active일 때 나셀에 pulse glow (0.5s 주기)

[태양광 단지]
  패널:  capacity_kw × 6.7m² 면적 추정 → 정사각 footprint
  높이:  2.5m (패널 경사)
  색상:  #1a237e (어두운 남색, 반짝임 없음)
  glow:  status='정상가동' → 테두리 #f0b90b 0.8px glow

[LNG/화력]
  굴뚝:  원형 실린더 반경 8m, 높이 80~120m
  연기:  상단 circle glow (빨간색 #f6465d)

[변전소]
  박스:  40m × 40m 정사각, 높이 18m
  색상:  #f0b90b (amber)
  마크:  상단 작은 심볼 (substation 아이콘)

[HVDC 변환소 (서제주변환소)]
  박스:  60m × 60m, 높이 30m
  색상:  #a855f7 (보라, 특별 표시)
  레이블: "HVDC ①②" 표시

[ESS 배터리]
  박스:  10m × 20m, 높이 8m
  색상:  #6d28d9
  glow:  충방전 중 pulse
```

### 4.5 우측 패널 구성

```
┌─ POWER NOW ─────────────────────┐
│  ☀ SOLAR    326 MW  ████████ 38%│  ← 발전원별 바 차트
│  🌀 WIND    142 MW  ████ 17%    │
│  🔥 THERMAL 200 MW  █████ 23%   │
│  🔋 BATTERY   0 MW  0%          │
│  TOTAL 668 MW · 자급률 89%      │  ← 수요 대비 자급률
└─────────────────────────────────┘

┌─ SMP PRICE ─────────────────────┐
│  JEJU  ▲116.01 원/kWh           │
│  LAND  ▲116.01 원/kWh           │
│  DIFF  → 0.00 원   EQUAL        │  ← 방향 아이콘
│  [24h SMP 이중선 차트]           │
└─────────────────────────────────┘

┌─ HVDC 연계선 ───────────────────┐
│  ① 서제주변환소 ↔ 해남  250kV   │
│     현재: → 수출  217 MW ████   │  ← 애니 화살표
│  ② 동제주 ↔ 완도       180kV   │
│     현재: → 수출  130 MW ███    │
│  총 수출: 347 MW                │
└─────────────────────────────────┘

┌─ TODAY ─────────────────────────┐
│  [Recharts AreaChart]            │
│  풍력██  PV██  SMP곡선─          │
│  24시간 타임라인                  │
└─────────────────────────────────┘

┌─ ASSETS ────────────────────────┐
│  풍력터빈     165기              │
│  태양광 단지  702기 (허가 1,788개)│
│  LNG/화력      3기              │
│  디젤          8기              │
│  ESS/배터리    1기              │
│  변전소       13개              │
│  HVDC 케이블   2회선            │
└─────────────────────────────────┘

LAYERS  [x]풍력  [x]PV  [x]화력  [x]HVDC  [x]흐름
        [x]154kV [x]지중 [ ]행정경계
```

---

## 5. API 설계

### 5.1 신규 엔드포인트

| 엔드포인트 | 메서드 | 설명 | 캐시 |
|-----------|--------|------|------|
| `GET /api/v1/twin/jeju/summary` | GET | 발전량 + 자산수 (기존 개선) | 60s |
| `GET /api/v1/twin/jeju/timeseries` | GET | 24h 풍력+PV+SMP 시계열 | 120s |
| **`GET /api/v1/twin/jeju/smp`** | GET | 현재 SMP (jeju/land/diff + 방향) | 30s |
| **`GET /api/v1/twin/jeju/smp/timeseries`** | GET | 24h SMP jeju/land 시계열 | 60s |
| **`GET /api/v1/twin/jeju/hvdc`** | GET | HVDC 흐름 방향 + 추정 전력량 | 30s |
| **`GET /api/v1/twin/jeju/plants`** | GET | 모든 발전소 GeoJSON (유형별) | 300s |
| `GET /api/v1/twin/jeju/structures3d` | GET | 3D fill-extrusion GeoJSON (기존 개선) | 3600s |
| **`GET /api/v1/twin/jeju/flow`** | GET | 에너지 흐름 벡터 (GeoJSON) | 30s |

### 5.2 SMP FDW 연결 추가

`pv-data-postgres`의 SMP 테이블 3개를 FDW 외래 테이블로 추가:

```sql
-- etl/setup_fdw.sql 추가
CREATE FOREIGN TABLE IF NOT EXISTS smp_hourly (
    id integer, timestamp timestamp, region varchar, price double precision
) SERVER pv_data_server OPTIONS (schema_name 'public', table_name 'smp_hourly');

CREATE FOREIGN TABLE IF NOT EXISTS smp_realtime_jeju (
    id integer, timestamp timestamp, region varchar,
    price double precision, is_confirmed boolean
) SERVER pv_data_server OPTIONS (schema_name 'public', table_name 'smp_realtime_jeju');

CREATE FOREIGN TABLE IF NOT EXISTS smp_weighted_avg (
    id integer, period_type varchar, period date,
    region varchar, price_type varchar, weighted_avg double precision
) SERVER pv_data_server OPTIONS (schema_name 'public', table_name 'smp_weighted_avg');
```

### 5.3 HVDC 흐름 추론 로직

```python
# /twin/jeju/hvdc 엔드포인트 로직
jeju_price = smp_realtime_jeju.latest()
land_price = smp_hourly.latest(region='land')
diff = jeju_price - land_price

if diff > 5:      # 제주가 5원 이상 비쌈 → 이례적, 출력제한 가능성
    direction = "curtailment_risk"
elif diff > 0:    # 제주가 약간 비쌈
    direction = "export"    # 제주 → 육지 수출
elif diff < -5:   # 육지가 훨씬 비쌈 → 수입이 유리
    direction = "import"    # 육지 → 제주 수입
else:
    direction = "balanced"

# HVDC ① (250kV 서제주변환소): 제주 총발전 - 제주 내수 추정으로 계산
# 실제 HVDC 계측값은 FDW 미제공 → SMP+발전량으로 추정
```

---

## 6. 프론트엔드 구현 — 에너지 흐름 애니메이션

### 6.1 흐름 애니메이션 기술 선택

**방식 A (선택): MapLibre 대시 오프셋 애니메이션** — 의존성 없음, 기존 스택에 통합
```ts
// 매 프레임 dashOffset을 증가 → 선이 흐르는 것처럼 보임
let offset = 0;
function animate() {
  offset = (offset + 1) % 200;  // 속도: 발전량 비례
  map.setPaintProperty('flow-line', 'line-dasharray', [2, offset * 0.05]);
  requestAnimationFrame(animate);
}
```

**방식 B (선택적 추가): Moving Dots** — GeoJSON point를 라인을 따라 이동
```ts
// 발전소 → 변전소 경로를 따라 dot 이동
// turf.along()으로 프레임마다 위치 계산
import along from '@turf/along';
import lineLength from '@turf/length';
```

### 6.2 신규 컴포넌트 트리

```
/twin/jeju → JejuTwinPage
  ├── TwinTopBar         (← Back, LIVE 배지, 시계)
  ├── TwinMap3D          (MapLibre + 모든 레이어 + 애니메이션)
  │   ├── useTwinLayers  (레이어 초기화 훅)
  │   ├── useFlowAnimation (requestAnimationFrame 루프)
  │   └── useTwinCamera  (BBOX 락, flyTo 진입)
  └── TwinPanel
      ├── PowerNowCard   (발전원별 바 차트)
      ├── SmpCard        (SMP 비교 + 방향)
      ├── HvdcCard       (HVDC 방향 + 애니 화살표)
      ├── TodayChart     (Recharts AreaChart)
      ├── AssetCounts    (발전소 카운트)
      └── LayerToggles   (레이어 온/오프)
```

### 6.3 HVDC 방향 표시

```
수출 상태 (제주→육지):
  서제주변환소 ──────────────────────── 해남변환소
              ██████████████████████>  (cyan 빛줄기, 왼→오)

수입 상태 (육지→제주):
  서제주변환소 ──────────────────────── 해남변환소
              <██████████████████████  (amber 빛줄기, 오→왼)
```

---

## 7. 구현 로드맵

### Phase 1 — 기반 정비 (1주)

| 작업 | 파일 | 설명 |
|------|------|------|
| SMP FDW 외래 테이블 추가 | `etl/setup_fdw.sql` | smp_hourly, smp_realtime_jeju, smp_weighted_avg |
| SMP 엔드포인트 | `twin.py` | `/smp`, `/smp/timeseries` |
| HVDC 엔드포인트 | `twin.py` | `/hvdc` (방향 추론 포함) |
| 발전소 전체 GeoJSON | `twin.py` | `/plants` (유형별 컬러 포함) |
| TwinStore 확장 | `twinStore.ts` | smp, hvdc, plants 상태 추가 |

### Phase 2 — 3D 발전소 고도화 (1주)

| 작업 | 파일 | 설명 |
|------|------|------|
| structures3d 개선 | `twin.py` | LNG굴뚝·ESS·바이오·수력 추가 |
| 발전원별 색상 매핑 | `TwinMap3D.tsx` | 9가지 유형별 색상 |
| Pulse 애니메이션 | `useFlowAnimation.ts` | active 발전소 glow 효과 |
| 3D 지형 최적화 | `TwinMap3D.tsx` | terrain exaggeration=2.5, hillshade |

### Phase 3 — 에너지 흐름 애니메이션 (1주)

| 작업 | 파일 | 설명 |
|------|------|------|
| 흐름 선 레이어 | `TwinMap3D.tsx` | line-dasharray 애니 |
| Moving dots | `useFlowAnimation.ts` | turf.along 기반 |
| HVDC 방향 화살표 | `TwinMap3D.tsx` | symbol layer + rotate |
| SMP 배경 tint | `TwinMap3D.tsx` | fog color 조절 |

### Phase 4 — 패널 고도화 + SMP 차트 (1주)

| 작업 | 파일 | 설명 |
|------|------|------|
| PowerNowCard | `PowerNowCard.tsx` | 발전원별 바 차트 |
| SmpCard | `SmpCard.tsx` | 이중선 실시간 |
| HvdcCard | `HvdcCard.tsx` | 방향 인디케이터 |
| TodayChart 개선 | `TodayChart.tsx` | SMP 라인 추가 |

### Phase 5 — 제주-육지 연계 (0.5주)

| 작업 | 파일 | 설명 |
|------|------|------|
| 육지 랜드마크 표시 | `TwinMap3D.tsx` | 해남/완도 변환소 마커 |
| HVDC 케이블 전체 경로 | `TwinMap3D.tsx` | 해협 전체 표시 (현재 제주만) |
| 카메라 unlock 옵션 | `TwinMap3D.tsx` | 해협 줌아웃 시 육지까지 보기 |

**총 예상: 4.5주**

---

## 8. 비기능 요구사항

| 항목 | 목표 |
|------|------|
| 첫 렌더 LCP | ≤ 2.5s |
| 애니메이션 FPS | ≥ 30fps (Chrome, 1080p) |
| SMP 갱신 지연 | ≤ 90s (FDW 폴링 + Redis TTL) |
| GPU VRAM | ≤ 512MB (terrain + 3D 구조물) |
| 모바일 | 애니메이션 Off 폴백 (prefers-reduced-motion) |

---

## 9. 리스크

| 리스크 | 영향 | 대응 |
|--------|------|------|
| HVDC 실제 계측값 없음 | 방향·전력량 추론 오류 | SMP 기반 추론 + "추정값" 명시 UI |
| 888개 발전소 fill-extrusion 성능 | FPS 저하 | zoom < 11 시 cluster 모드 |
| FDW SMP 지연 (배치 수집) | 실시간성 부족 | `is_confirmed` 기준 최신값 사용 |
| turf 의존성 추가 | 번들 크기 증가 | turf/along만 tree-shake |
| 해저케이블 경로 부정확 | 시각적 오해 | 불확실한 구간 점선 처리 |

---

## 10. 성공 지표

- 지도 진입 후 **5초 이내** 에너지 흐름 애니메이션이 시작됨
- HVDC 수출/수입 방향이 SMP와 일치 (정합성 검증)
- 발전소 9개 유형 모두 색상/형태로 즉시 구분 가능
- SMP 제주-육지 가격 차이 **30초 이내** 갱신
- 비전공자가 화면을 보고 **30초 이내** 현재 제주 에너지 흐름 설명 가능

---

## 변경 이력

| 버전 | 날짜 | 내용 |
|------|------|------|
| v0.1 | 2026-04-27 | PoC — 기본 3D fill-extrusion, 풍력+PV 요약 |
| **v0.2** | **2026-06-12** | **전면 업그레이드** — 에너지 흐름 애니메이션, SMP 통합, HVDC 방향, 9종 발전소, 제주-육지 연계 |
