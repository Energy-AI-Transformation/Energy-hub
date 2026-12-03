# 연구 데이터 파이프라인 PRD v0.1
## 공간 복원 연구용 데이터 수집·적재·활용 계획

---

## 1. 개요

공간 복원 연구(research_v5.md)의 ML 모델 학습에 필요한 GIS 공변량 데이터를 수집하고,
지도 레이어로도 활용 가능한 데이터는 energy-hub-db에 적재한다.

---

## 2. 데이터 목록 및 분류

### 2.1 신규 수집 필요 데이터

| 데이터 | 소스 | 취득 방법 | 용도 |
|--------|------|----------|------|
| **GHI 래스터** | Global Solar Atlas (World Bank/Solargis) | 웹 수동 다운로드 | 공변량: ghi |
| **DEM 래스터** | 국토지리정보원 5m 또는 SRTM 30m | 스크립트 또는 수동 | 공변량: slope, aspect, elevation |
| **OSM 도로** | Geofabrik Korea OSM dump | 스크립트 자동 다운로드 | 공변량: dist_road, road_density_1km + 지도 레이어 |

### 2.2 에너지허브 DB 기존 데이터 (재활용)

| 테이블 | 용도 |
|--------|------|
| `public.landcover` | 공변량: lulc_class, developable_ratio, urban_ratio, dist_urban |
| `public.power_line` | 공변량: dist_powerline |
| `public.substation` | 공변량: dist_substation |
| `public.pv_facility` | 타깃: y_g_obs (격자별 관측 PV 수) |
| `public.admin_boundary` | 격자-시군구 조인 (region_id 부여) |

---

## 3. 저장 위치

```
research/
  data/
    raw/                  # 원본 파일 — .gitignore 대상
      ghi_korea_250m.tif  # Global Solar Atlas GeoTIFF
      dem_korea_5m.tif    # 국토지리정보원 DEM (또는 srtm_30m.tif)
      korea_roads.osm.pbf # Geofabrik OSM dump
    processed/            # 전처리 중간 결과
      slope.tif
      aspect.tif
      roads.gpkg          # GeoPackage (OSM 도로 추출)
  outputs/
    grid_500m.parquet     # 격자 기하 + region_id
    grid_master.parquet   # 최종 공변량 테이블 (ML 입력)
  scripts/                # 수집·전처리 스크립트
```

**DB 적재 대상:**

| 데이터 | 테이블 | 비고 |
|--------|--------|------|
| OSM 도로 | `public.road` | 지도 레이어 + ST_Distance 계산 |
| (나머지) | 파일만 관리 | GHI, DEM은 래스터 파일로 충분 |

---

## 4. 파이프라인 흐름

```
[수집 단계] — Docker 불필요
  Global Solar Atlas → research/data/raw/ghi_korea_250m.tif
  국토지리정보원 DEM  → research/data/raw/dem_korea_5m.tif
  Geofabrik OSM     → research/data/raw/korea_roads.osm.pbf

[전처리 단계] — Docker 불필요
  dem.tif → gdaldem → slope.tif, aspect.tif
  korea_roads.osm.pbf → osmium → roads.gpkg

[DB 적재 단계] — energy-hub-db 필요 (port 5437)
  roads.gpkg → ogr2ogr / psycopg2 → public.road

[격자 공변량 생성] — energy-hub-db 필요
  500m 격자 생성 (EPSG:5186)
  + ghi/slope/aspect/elevation → rasterstats zonal_stats → 파일
  + lulc, dist_urban → public.landcover 쿼리
  + dist_powerline → public.power_line ST_Distance
  + dist_substation → public.substation ST_Distance
  + dist_road → public.road ST_Distance
  + y_g_obs → public.pv_facility 집계
  → grid_master.parquet

[ML 학습] — Docker 불필요
  grid_master.parquet → CatBoost/XGBoost/RF
```

---

## 5. 스크립트 목록 (research/scripts/)

| 스크립트 | Docker | 역할 |
|----------|--------|------|
| `collect_roads.py` | ❌ | Geofabrik OSM 다운로드 + osmium 도로 추출 |
| `load_roads.py` | ✅ | roads.gpkg → public.road 적재 |
| `process_dem.py` | ❌ | DEM → slope/aspect GeoTIFF 생성 |
| `build_grid.py` | ✅ | 500m 격자 생성 + region_id 조인 → grid_500m.parquet |
| `build_covariates.py` | ✅ | 모든 공변량 집계 → grid_master.parquet |

GHI (Global Solar Atlas)는 수동 다운로드 — API 미지원으로 스크립트 없음.

---

## 6. DB 스키마: public.road

OSM 도로 레이어. 기존 `public.power_line`, `public.substation`과 동급.

```sql
CREATE TABLE public.road (
    id          BIGSERIAL PRIMARY KEY,
    osm_id      BIGINT,
    highway     TEXT,          -- motorway, trunk, primary, secondary, tertiary, unclassified, residential
    name        TEXT,
    geom        GEOMETRY(LINESTRING, 4326),
    CONSTRAINT road_geom_check CHECK (ST_IsValid(geom))
);
CREATE INDEX road_geom_gist ON public.road USING GIST (geom);
CREATE INDEX road_highway_idx ON public.road (highway);
```

**포함 등급**: motorway, trunk, primary, secondary, tertiary, unclassified, residential
(footway, cycleway, path 등 비차량 도로 제외)

---

## 7. 지도 레이어: road

Martin이 `public.road` 자동 발견 → MVT 벡터타일 서빙.
MapView.tsx에 power_line과 동일한 방식으로 추가.

| 속성 | 값 |
|------|-----|
| source-layer | `road` |
| zoom 범위 | ≥ 8 |
| 스타일 | highway 등급별 두께·색상 |
| 토글 | LayerToggle에 추가 |

---

## 8. 미결 사항

1. **DEM 해상도 확정**: 국토지리정보원 5m vs SRTM 30m — 파일 크기 vs 정밀도
2. **도로 등급 필터**: residential 포함 여부 (dist_road 계산 범위)
3. **격자 좌표계**: EPSG:5186 (Korea 2000 Central Belt) 확정

---

*작성일: 2026-03-17 | v0.1 최초 작성*
