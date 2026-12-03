# 연구 데이터 파이프라인 구현 진행 기록 v7

> **작성일**: 2026-03-17
> **기반 문서**: research_v5.md (공변량 정의), daily_2026-03-17_datapipeline.md (파이프라인 설계)

---

## 1. 완료된 작업

### Phase A: 환경 설정 ✅

**pyproject.toml 의존성 추가 완료:**
```
geopandas, rasterio, rasterstats, pyproj, fiona, osmnx, osmium,
elevation, sqlalchemy, geoalchemy2, scikit-learn, catboost, xgboost, Pillow
```

- `pyrosm` → 빌드 실패 (pyrobuf 호환성) → `osmium` (pyosmium)으로 대체
- `elevation` 패키지 → GDAL CLI 의존 → 직접 구현으로 대체
- GDAL CLI (`gdal-bin`) 미설치 (sudo 불가) → rasterio/numpy 순수 Python으로 모든 래스터 처리

**공통 설정 (`research/scripts/config.py`) 작성 완료:**
- DB 접속, 경로, CRS(5179/4326), 격자 크기(500m), Korea bbox, highway 필터, LULC 분류 코드

### Phase B: 데이터 수집 ✅

| 스크립트 | 출력 | 크기 | 상태 |
|---------|------|------|------|
| `collect_dem.py` | `data/raw/dem_korea.tif` | 208 MB | ✅ 완료 |
| `collect_roads.py` | `data/raw/south-korea-latest.osm.pbf` | 260 MB | ✅ 완료 |
| `collect_roads.py` | `data/processed/roads.gpkg` | 184 MB | ✅ 완료 |
| **(수동)** | `data/raw/ghi_korea_250m.tif` | — | ⏳ 미완료 |

**DEM 상세:**
- 소스: AWS Open Data SRTM GL1 (30m, 1 arc-second)
- 48개 HGT 타일 다운로드 → rasterio.merge 모자이크
- 크기: 28,808 × 21,606 pixels
- bbox: (124.0, 33.0) ~ (132.0, 39.0) — 전국 250개 시군구 포함 확인
- 고도 범위: -3,433 ~ 1,936 m

**도로 상세:**
- 소스: Geofabrik South Korea OSM PBF → pyosmium 파싱
- 3,584,509 way 중 614,326건 필터링
- highway 분포: residential 351K > tertiary 78K > secondary 48K > primary 33K > trunk 23K > motorway 20K

**GHI 미완료:**
- Global Solar Atlas에서 수동 다운로드 필요
- URL: https://globalsolaratlas.info/download/south-korea
- 파일명: `GHI_LTAy_AvgDailyTotals_GlobalSolarAtlas-v2.x_250m.tif` (또는 유사)
- 저장 위치: `research/data/raw/ghi_korea_250m.tif`

### Phase C: 래스터 전처리 ✅

| 스크립트 | 출력 | 상태 |
|---------|------|------|
| `process_dem.py` | `data/processed/slope.tif` | ✅ 완료 |
| `process_dem.py` | `data/processed/aspect.tif` | ✅ 완료 |
| `process_dem.py` | `data/processed/aspect_cos.tif` | ✅ 완료 |

- slope 범위: 0.00° ~ 80.18° (정상)
- aspect_cos 범위: -1.0 ~ 1.0 (남향=1, 북향=-1)
- GDAL CLI 없이 rasterio + numpy로 구현 (central difference + 위도 보정)

### 부가: Terrain-RGB 타일 서빙 준비 ✅ (스크립트만)

MapTiler 3D terrain API 대체를 위한 로컬 terrain-rgb 타일 서빙 준비:

| 파일 | 수정 내용 | 상태 |
|------|----------|------|
| `research/scripts/generate_terrain_tiles.py` | DEM → Mapbox terrain-rgb PNG 타일 생성 | ✅ 작성 |
| `src/nginx/nginx.conf` | `/tiles/terrain/` location 추가 | ✅ 수정 |
| `src/docker-compose.yml` | terrain-tiles 볼륨 마운트 | ✅ 수정 |
| `src/frontend/.../MapView.tsx` | MapTiler URL → 로컬 URL | ✅ 수정 |

**타일 생성은 아직 실행하지 않음** (약 16,700개 타일, ~327MB 예상, zoom 0~12)

---

## 2. 미완료 작업 (재개 시 순서대로)

### Phase D: DB 적재 + 격자 생성 ⏳

```bash
# D-1. 도로 DB 적재 (~3분)
uv run python research/scripts/load_roads.py

# D-2. 500m 격자 생성 (~10분)
uv run python research/scripts/build_grid.py
```

- `load_roads.py`: roads.gpkg → `research.road` 테이블 (614K행, GIST 인덱스)
- `build_grid.py`: admin_boundary union → 5179 격자 → sig_cd 할당 → PV spatial join → `research.grid_500m`

### Phase E: 공변량 계산 ⏳ (핵심, ~60-90분)

```bash
uv run python research/scripts/build_covariates.py
```

- 래스터 공변량: GHI, elevation, slope, aspect_cos (rasterstats zonal_stats)
- 거리 공변량: dist_road/powerline/substation/urban (PostGIS KNN)
- 버퍼 비율: road_density_1km, developable_ratio_1km, urban_ratio_1km
- LULC: lulc_class, developable_ratio
- Hard mask: mask_water, mask_steep, mask_restricted_lulc, mask_hard
- 로그 변환: log_dist_*
- 출력: `research.grid_master` 테이블 + `outputs/grid_master.parquet`

### GHI 수동 다운로드 ⏳

Phase E 전에 완료 필요. 없으면 ghi 컬럼이 NULL로 처리됨.

### Terrain 타일 생성 ⏳ (연구와 독립)

```bash
uv run python research/scripts/generate_terrain_tiles.py
cd src/ && docker compose up -d --force-recreate nginx
```

---

## 3. 현재 파일 구조

```
research/
  scripts/
    __init__.py
    config.py                  ✅ 공통 설정
    collect_dem.py             ✅ SRTM 30m 다운로드
    collect_roads.py           ✅ Geofabrik PBF + pyosmium 도로 추출
    process_dem.py             ✅ slope, aspect, aspect_cos 계산
    load_roads.py              ✅ roads → research.road DB 적재
    build_grid.py              ✅ 500m 격자 생성
    build_covariates.py        ✅ 공변량 계산 → grid_master
    generate_terrain_tiles.py  ✅ DEM → terrain-rgb 타일
  data/
    raw/
      dem_korea.tif            ✅ 208 MB (SRTM 30m)
      south-korea-latest.osm.pbf  ✅ 260 MB
      srtm_cache/              ✅ 48개 HGT 파일 캐시
      srtm_tif/                ✅ 48개 GeoTIFF 캐시
      ghi_korea_250m.tif       ⏳ 수동 다운로드 필요
    processed/
      roads.gpkg               ✅ 184 MB (614,326건)
      slope.tif                ✅ (0~80°)
      aspect.tif               ✅
      aspect_cos.tif           ✅ (-1~1)
  outputs/
    dem_preview.png            ✅ DEM 시각화
    dem_overview.png           ✅ 4패널 시각화
    grid_500m.parquet          ⏳ build_grid.py 실행 후 생성
    grid_master.parquet        ⏳ build_covariates.py 실행 후 생성
```

---

## 4. 기술 결정 사항 (v6 대비 변경)

| 항목 | v6 계획 | 실제 구현 | 사유 |
|------|---------|----------|------|
| DEM 소스 | SRTM (elevation 패키지) | AWS Skadi SRTM GL1 직접 다운로드 | elevation 패키지가 GDAL CLI 의존 |
| DEM 해상도 | 30m | 30m (1 arc-second) | 계획대로 |
| OSM 파싱 | pyrosm | pyosmium | pyrosm 빌드 실패 |
| slope/aspect | gdaldem CLI | rasterio + numpy | GDAL CLI 미설치 |
| 좌표계 | EPSG:5179 | EPSG:5179 | 계획대로 |
| 격자 크기 | 500m | 500m | 계획대로 |

---

## 5. 검증 체크리스트 (Phase E 완료 후)

- [ ] grid_master 행 수 ≈ 400,000
- [ ] 250개 시군구 모두 격자에 포함
- [ ] GHI 범위: 2.5~6.0 kWh/m²/day (GHI 파일 있을 경우)
- [ ] slope 범위: 0~90°
- [ ] SUM(y_g_obs) ≈ pv_facility 좌표 보유 수 (119,558)
- [ ] mask_hard = mask_water × mask_steep × mask_restricted_lulc
- [ ] 모든 거리 ≥ 0, dist_road 중앙값 < 5km
- [ ] NULL 비율 점검 (해안 셀 제외)
