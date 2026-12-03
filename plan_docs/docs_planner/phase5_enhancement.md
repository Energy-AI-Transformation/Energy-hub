# Phase 5: 고도화 — 상세 계획

작성일: 2026-03-03
예상 소요: 지속적 (Phase 4 이후)
선행 조건: Phase 1~4 완료

---

## 1. 목표

Phase 1~4에서 구축한 Energy Hub 대시보드의 실시간성, 데이터 커버리지, 사용성을 향상시킨다.

---

## 2. 고도화 항목 목록

| ID | 항목 | 우선순위 | 복잡도 | 의존성 |
|----|------|----------|--------|--------|
| P5-1 | WebSocket 실시간 스트리밍 | P1 | 높음 | Phase 4 Nginx WS 프록시 |
| P5-2 | 기상청 관측소 데이터 추가 | P1 | 중간 | Phase 1 ETL 패턴 |
| P5-3 | IDW 보간 히트맵 레이어 | P2 | 높음 | P5-2 (더 많은 관측소) |
| P5-4 | 데이터 자동 수집 스케줄러 | P2 | 중간 | 기존 크롤러 |
| P5-5 | 다변수 비교 (Split View) | P2 | 중간 | Phase 3 MapView |
| P5-6 | 통계적 증강 (Track 4) 연동 | P3 | 높음 | 방법론 확정 필요 |
| P5-7 | 사용자 인증 (JWT) | P3 | 중간 | 필요시 |
| P5-8 | 시계열 DB 파티셔닝 | P3 | 낮음 | 데이터 증가 시 |
| P5-9 | 모바일 반응형 | P3 | 중간 | Phase 3 UI |

---

## 3. P5-1: WebSocket 실시간 스트리밍

### 3.1 현재 상태 (HTTP 폴링)

```
Client → setInterval(5min) → GET /api/v1/demand/current → 응답
Client → setInterval(5min) → GET /api/v1/map/points → 응답
```

- 지연: 최대 5분 (폴링 주기)
- 불필요한 트래픽: 데이터 변경 없어도 요청 발생
- 서버 부하: 모든 클라이언트가 동시에 폴링

### 3.2 목표 상태 (WebSocket)

```
Client → WS CONNECT /ws/v1/stream?topics=demand,weather
Server → push { topic: "demand", data: {...} }   // 데이터 변경 시만
Server → push { topic: "weather", data: {...} }
Client → WS CLOSE (탭 닫기)
```

### 3.3 백엔드 구현

```python
# api/v1/ws.py
from fastapi import WebSocket, WebSocketDisconnect
from typing import Set

class ConnectionManager:
    """WebSocket 연결 관리자"""

    def __init__(self):
        self.active_connections: dict[str, Set[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, topics: list[str]):
        await websocket.accept()
        for topic in topics:
            if topic not in self.active_connections:
                self.active_connections[topic] = set()
            self.active_connections[topic].add(websocket)

    def disconnect(self, websocket: WebSocket):
        for topic_connections in self.active_connections.values():
            topic_connections.discard(websocket)

    async def broadcast(self, topic: str, data: dict):
        connections = self.active_connections.get(topic, set())
        dead = set()
        for ws in connections:
            try:
                await ws.send_json({"topic": topic, "data": data, "ts": datetime.now().isoformat()})
            except Exception:
                dead.add(ws)
        connections -= dead

manager = ConnectionManager()

@router.websocket("/ws/v1/stream")
async def ws_stream(websocket: WebSocket, topics: str = "demand"):
    topic_list = [t.strip() for t in topics.split(",")]
    await manager.connect(websocket, topic_list)
    try:
        while True:
            # 클라이언트 ping/pong 또는 구독 변경 처리
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(websocket)
```

**고려사항**:

1. **데이터 소스 트리거**: 누가 `manager.broadcast()`를 호출하는가?
   - **방안 A**: 백그라운드 태스크가 DB를 주기적으로 폴링하여 변경 감지 시 broadcast
     ```python
     @app.on_event("startup")
     async def start_data_poller():
         asyncio.create_task(poll_demand_changes())

     async def poll_demand_changes():
         last_ts = None
         while True:
             latest = await get_latest_demand()
             if latest.timestamp != last_ts:
                 await manager.broadcast("demand", latest.dict())
                 last_ts = latest.timestamp
             await asyncio.sleep(30)  # 30초 간격 체크
     ```
   - **방안 B**: PostgreSQL LISTEN/NOTIFY로 DB 변경 이벤트 수신
     ```sql
     -- 트리거: demand_5min INSERT 시 NOTIFY
     CREATE OR REPLACE FUNCTION notify_demand_update()
     RETURNS trigger AS $$
     BEGIN
         PERFORM pg_notify('demand_update', row_to_json(NEW)::text);
         RETURN NEW;
     END;
     $$ LANGUAGE plpgsql;
     ```
   - **권장: 방안 A** (구현 간단, DB 트리거 의존 없음)

2. **Nginx WebSocket 프록시**: Phase 4에서 주석 처리한 설정을 활성화
   ```nginx
   location /ws/ {
       proxy_pass http://api_backend;
       proxy_http_version 1.1;
       proxy_set_header Upgrade $http_upgrade;
       proxy_set_header Connection "upgrade";
       proxy_read_timeout 3600s;
   }
   ```

3. **프론트엔드 전환**: `usePolling` → `useWebSocket` 훅 교체
   ```typescript
   function useWebSocket<T>(topics: string[]) {
       const [data, setData] = useState<Record<string, T>>({});
       const wsRef = useRef<WebSocket | null>(null);

       useEffect(() => {
           const ws = new WebSocket(`wss://${location.host}/ws/v1/stream?topics=${topics.join(",")}`);
           ws.onmessage = (e) => {
               const msg = JSON.parse(e.data);
               setData(prev => ({ ...prev, [msg.topic]: msg.data }));
           };
           ws.onclose = () => {
               // 재연결 로직 (지수 백오프)
               setTimeout(() => reconnect(), 1000);
           };
           wsRef.current = ws;
           return () => ws.close();
       }, [topics.join(",")]);

       return data;
   }
   ```

4. **하위 호환**: 기존 REST API는 유지 → WebSocket 미지원 환경에서 폴링 fallback

---

## 4. P5-2: 기상청 관측소 데이터 추가

### 4.1 현재 한계

- 19개 열수요 관측소만 보유 (수도권 편중)
- 전남, 전북, 강원, 경북 등 커버리지 부족

### 4.2 추가 데이터 소스

| 소스 | API | 관측소 수 | 항목 |
|------|-----|-----------|------|
| 기상청 ASOS (종관) | data.go.kr 기상API | ~96개 | 기온, 풍속, 풍향, 강수, 습도, 일사량 |
| 기상청 AWS (자동) | data.go.kr 기상API | ~600개 | 기온, 풍속, 강수 |
| 기상자원지도 | kier.re.kr | 격자 | 일사량, 풍속 (250m 격자) |

**고려사항**:
- ASOS 96개소로 전국 커버리지 대폭 향상 (현재 19개 → 115개)
- 일사량(solar radiation) 데이터: PV 발전량 추정의 핵심 입력값
- API 키 발급 필요 (data.go.kr 공공데이터포털)

### 4.3 DB 스키마 확장

```sql
-- weather_station 테이블에 station_type 활용
INSERT INTO weather_station (name, address, geom, station_type)
VALUES ('서울', '서울특별시 종로구 ...', ST_MakePoint(126.9575, 37.5713), 'kma_asos');

-- 기상 데이터 테이블 확장 (기존 weather_station_1h 재사용)
-- station_name이 weather_station.name과 FK 관계이므로 자연스럽게 확장
```

### 4.4 크롤러 추가

```python
# generator_next/crawlers/kma_asos_crawler.py
# 기상청 ASOS API 크롤러
# - 1시간 단위 관측 데이터
# - weather_station_1h 테이블에 적재
# - 기존 heat_demand와 동일한 스키마로 정규화
```

---

## 5. P5-3: IDW 보간 히트맵 레이어

### 5.1 개요

19개(+96개 ASOS) 관측소 포인트 데이터를 전국 면적 데이터로 보간하여 히트맵으로 시각화한다.

### 5.2 구현 방안

**방안 A: 서버 사이드 보간**
```python
# 백엔드에서 IDW 계산 후 래스터 또는 격자 GeoJSON 반환
from scipy.interpolate import Rbf  # 또는 직접 IDW 구현

def idw_interpolate(stations, values, grid_points, power=2):
    """Inverse Distance Weighting"""
    result = np.zeros(len(grid_points))
    for i, point in enumerate(grid_points):
        dists = np.sqrt(np.sum((stations - point) ** 2, axis=1))
        if np.min(dists) < 1e-10:
            result[i] = values[np.argmin(dists)]
        else:
            weights = 1.0 / dists ** power
            result[i] = np.sum(weights * values) / np.sum(weights)
    return result
```

**방안 B: 클라이언트 사이드 보간**
- MapLibre의 `heatmap` 레이어로 관측소 포인트를 히트맵화
- 간단하지만 정확한 보간은 아님 (커널 밀도 추정 ≠ IDW)

**권장: Phase 5-3 초기에는 방안 B (MapLibre heatmap), 이후 방안 A로 전환**

### 5.3 MapLibre 히트맵 레이어

```typescript
map.addLayer({
    id: "weather-heatmap",
    type: "heatmap",
    source: "weather-stations",
    paint: {
        "heatmap-weight": ["interpolate", ["linear"], ["get", "value"], 0, 0, 40, 1],
        "heatmap-intensity": 1,
        "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 5, 60, 10, 30],
        "heatmap-opacity": 0.6,
    },
});
```

---

## 6. P5-4: 데이터 자동 수집 스케줄러

### 6.1 현재 상태

- 크롤러는 수동 실행 (`uv run python ...`)
- 데이터 수집 주기 정의 없음

### 6.2 스케줄링 방안

| 방안 | 장점 | 단점 |
|------|------|------|
| cron + 스크립트 | 간단, 외부 의존 없음 | 모니터링 어려움 |
| APScheduler (Python) | 앱 내 통합, 유연한 스케줄 | 앱 재시작 시 스케줄 초기화 |
| Celery + Redis | 분산, 재시도, 모니터링 | 인프라 추가 (Redis) |

**권장: cron + Docker** (현재 단일 서버 환경에 적합)

```bash
# /etc/cron.d/energy-hub-crawlers
# 매일 06:00 PV 데이터 수집
0 6 * * * root cd /mnt/nvme/Energy-hub && uv run python generator_next/crawlers/data_go_kr_solar_download_playwright.py --headless >> /var/log/energy-hub/crawler.log 2>&1

# 매시간 기상 데이터 수집 (P5-2 구현 후)
0 * * * * root cd /mnt/nvme/Energy-hub && uv run python generator_next/crawlers/kma_asos_crawler.py >> /var/log/energy-hub/weather.log 2>&1

# 매일 04:00 전처리 + DB 적재
0 4 * * * root cd /mnt/nvme/Energy-hub && uv run python generator_next/preprocessing/preprocess.py >> /var/log/energy-hub/preprocess.log 2>&1

# 매일 05:00 MV 리프레시
0 5 * * * root docker exec energy_hub_db psql -U energy_user -d energy_hub -c "REFRESH MATERIALIZED VIEW CONCURRENTLY mv_sigungu_summary;" >> /var/log/energy-hub/mv_refresh.log 2>&1
```

**고려사항**:
- 크롤러 실행 → 전처리 → DB 적재 → MV 리프레시 순서 보장 (시간 간격으로 충분)
- 실패 시 알림: 로그 모니터링 또는 간단한 Slack webhook

---

## 7. P5-5: 다변수 비교 (Split View)

### 7.1 UI 디자인

```
┌─────────────────────────────────────────────────────┐
│  ControlBar: [비교 모드 ON] 좌: [PV ▼] 우: [풍속 ▼] │
├────────────────────────┬────────────────────────────┤
│   좌측 지도              │   우측 지도                │
│   PV 설비용량            │   풍속                     │
│   (마커 모드)            │   (관측소 모드)             │
├────────────────────────┴────────────────────────────┤
│  StatusBar                                           │
└─────────────────────────────────────────────────────┘
```

### 7.2 구현 방안

```typescript
// MapLibre GL Compare 패턴
// 동일 컨테이너에 2개 Map 인스턴스 → 뷰포트 동기화

const [mapA, mapB] = [useRef<Map>(null), useRef<Map>(null)];

// 뷰포트 동기화
mapA.current.on("move", () => {
    const center = mapA.current.getCenter();
    const zoom = mapA.current.getZoom();
    mapB.current.jumpTo({ center, zoom });
});
```

**고려사항**:
- 두 Map 인스턴스의 WebGL 컨텍스트 → GPU 메모리 2배
- 모바일에서는 비활성화 (리소스 부족)
- 비교 모드 토글로 활성화/비활성화

---

## 8. P5-8: 시계열 DB 파티셔닝

### 8.1 적용 시점 판단

| 테이블 | 현재 행 수 | 연간 증가 예상 | 파티셔닝 필요 시점 |
|--------|------------|----------------|---------------------|
| demand_5min | 1.27M | ~1M/년 | 5M+ (~2029년) |
| weather_station_1h | 5.69M | ~0.8M/년 | 이미 임계치 근접 |
| heat_demand | 0.5M | ~0.5M/년 | 2M+ (~2029년) |

**권장**: `weather_station_1h`은 Phase 5 초기에 파티셔닝 적용

### 8.2 파티셔닝 전환

```sql
-- 1. 기존 테이블 리네임
ALTER TABLE weather_station_1h RENAME TO weather_station_1h_old;

-- 2. 파티션 테이블 생성
CREATE TABLE weather_station_1h (
    id              SERIAL,
    timestamp       TIMESTAMPTZ NOT NULL,
    station_name    VARCHAR(50) NOT NULL,
    temperature     DOUBLE PRECISION,
    humidity        DOUBLE PRECISION,
    demand_avg      DOUBLE PRECISION,
    is_holiday      BOOLEAN,
    day_type        SMALLINT,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (id, timestamp)
) PARTITION BY RANGE (timestamp);

-- 3. 연도별 파티션 생성
CREATE TABLE weather_station_1h_2024 PARTITION OF weather_station_1h
    FOR VALUES FROM ('2024-01-01') TO ('2025-01-01');
CREATE TABLE weather_station_1h_2025 PARTITION OF weather_station_1h
    FOR VALUES FROM ('2025-01-01') TO ('2026-01-01');
CREATE TABLE weather_station_1h_2026 PARTITION OF weather_station_1h
    FOR VALUES FROM ('2026-01-01') TO ('2027-01-01');

-- 4. 데이터 이전
INSERT INTO weather_station_1h
SELECT * FROM weather_station_1h_old;

-- 5. 인덱스 재생성 (각 파티션에 자동 생성됨)
CREATE INDEX ON weather_station_1h(station_name, timestamp DESC);

-- 6. 검증 후 기존 테이블 삭제
DROP TABLE weather_station_1h_old;
```

**고려사항**:
- 파티셔닝 전환 중 다운타임: 5.69M행 INSERT에 수 분 소요
- 파티션 키가 PRIMARY KEY에 포함되어야 함 (`id, timestamp` 복합)
- 향후 연도 파티션은 cron으로 자동 생성 (연말에 다음 연도 파티션 추가)

---

## 9. 완료 기준 (Phase 5 전체)

- [ ] P5-1: WebSocket 실시간 수요 push (5분 → 30초 지연)
- [ ] P5-1: `useWebSocket` 훅 + 폴링 fallback
- [ ] P5-2: 기상청 ASOS 96개 관측소 크롤러 + DB 적재
- [ ] P5-3: MapLibre heatmap 레이어 (관측소 기반 보간)
- [ ] P5-4: cron 기반 자동 수집 스케줄 설정
- [ ] P5-5: Split View 비교 모드 UI
- [ ] P5-8: weather_station_1h 파티셔닝 적용 (필요 시)

---

## 10. Phase 5 이후 (Roadmap)

| 항목 | 설명 | 시기 |
|------|------|------|
| Track 4 통계적 증강 | RPS × PV 데이터 결합, 발전량 추정 모델 | 방법론 확정 후 |
| 사용자 인증 | JWT + 역할 기반 접근 제어 | 외부 사용자 접근 시 |
| 알림 시스템 | 수요 예비율 < 10% 시 알림 | 운영 안정화 후 |
| 데이터 내보내기 | CSV/Excel 다운로드 기능 | 분석가 요청 시 |
| 다국어 지원 | 영문 UI 전환 | 국제 협력 시 |
