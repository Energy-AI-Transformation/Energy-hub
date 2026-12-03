# 연구 데이터 파이프라인 진행 기록 v8

> **작성일**: 2026-03-18
> **기반 문서**: daily_2026-03-17_progress.md

---

## 1. 완료된 작업 (v7 이후 추가분)

### Phase A~C: 환경 설정 + 데이터 수집 + 래스터 전처리 ✅ (v7에서 완료)

### Phase D-1: 도로 DB 적재 ✅ (2026-03-18)

- `load_roads.py` → `public.road` 테이블 614,326건 적재 완료
- **신규 컬럼 추가**: ref(노선번호), tunnel, bridge, lanes, surface, layer
- Martin 자동 발견 → 벡터타일 서빙 확인
- `collect_roads.py`에서 OSM 태그 추가 추출: `ref`, `tunnel`, `bridge`, `lanes`, `surface`, `layer`

**도로 속성 보유 현황 (614,326건 중):**

| 속성 | 값 있는 건수 | 비율 |
|------|-------------|------|
| highway | 614,326 | 100% |
| name | 확인 필요 | — |
| ref (노선번호) | 99,875 | 16% |
| tunnel | 확인 필요 | — |
| bridge | 확인 필요 | — |
| lanes (차선) | 82,371 | 13% |
| surface (노면) | 확인 필요 | — |
| layer (레벨) | 69,427 | 11% |

> **TODO (2026-03-19)**: DB 접속하여 각 속성별 정확한 보유 건수 및 분포 확인

### Terrain 타일 생성 + 서빙 ✅ (2026-03-18)

- `generate_terrain_tiles.py` 실행 완료
- DEM(208MB) → terrain-rgb PNG 타일 16,713개 (671MB)
- zoom 6~12 (zoom 0~5는 리샘플링 병목 + 3D 효과 무의미하여 제외)
- nginx `/tiles/terrain/` 정적 서빙 확인 (200 OK)
- MapView.tsx 로컬 DEM terrain 연결 완료

| 줌 | 격자 | 타일 수 | 해상도 |
|----|------|---------|--------|
| 6 | 2×3 | 6 | ~150km |
| 7 | 3×5 | 15 | ~75km |
| 8 | 6×10 | 60 | ~38km |
| 9 | 11×19 | 209 | ~19km |
| 10 | 22×37 | 814 | ~10km |
| 11 | 43×73 | 3,139 | ~5km |
| 12 | 86×145 | 12,470 | ~2.5km |

### UI 개선 ✅ (2026-03-18)

**3D Terrain 강조:**
- exaggeration: 1.2 → 2.5 (지형 높낮이 과장 강화)
- hillshade 레이어 추가 (경사면 음영, 315° 조명)
- 3D 토글 off 시 hillshade도 함께 숨김

**도로 등급별 토글:**
- uiStore에 `roadTypes` 추가 (motorway/trunk/primary/secondary/tertiary/residential)
- LayerToggle에 도로 서브 토글 UI (`┗ 고속 국도 지방 2차 3차 주거`)
- MapView에서 `setFilter`로 등급별 필터링

**도로 등급별 색상:**

| 등급 | 색상 |
|------|------|
| 고속도로 (motorway) | #e57373 (빨강) |
| 국도 (trunk) | #ffb74d (주황) |
| 지방도 (primary) | #fff176 (노랑) |
| 2차 (secondary) | #81d4fa (하늘) |
| 3차 (tertiary) | #80cbc4 (민트) |
| 주거 (residential) | #ce93d8 (보라) |

**도로 클릭 팝업:**
- 도로명, 등급, 노선번호, 터널, 교량, 차선, 노면, 레벨 표시
- NaN 값 필터링 처리

---

## 2. 미완료 작업

### 즉시 (2026-03-19)

#### T1. 도로 데이터 품질 검증
- DB 접속하여 각 속성(name, ref, tunnel, bridge, lanes, surface, layer)별 정확한 보유 건수 확인
- highway 등급별 속성 보유율 교차 분석 (고속도로는 ref 비율이 높을 것)
- tunnel=yes, bridge=yes 건수 확인 및 공간 분포 확인
- NaN 문자열 → NULL 변환 고려 (pandas의 None → 'NaN' 문제)

#### T2. DB 관리 효율화 방안 검토
- 현재: psycopg2 + pandas iterrows → 느린 적재
- 검토 대안:
  - `COPY` 명령 사용 (CSV → PostgreSQL 직접 적재, 10~50배 빠름)
  - `ogr2ogr` CLI (GPKG → PostGIS 직접, 단 Docker 내 GDAL 필요)
  - SQLAlchemy bulk insert + GeoAlchemy2
  - DB 마이그레이션 도구 (Alembic) 도입 여부
- 목표: 60만건 적재 시간 2분 → 30초 이내

### 단기 (이번 주)

#### T3. Phase D-2: 500m 격자 생성
```bash
uv run python research/scripts/build_grid.py
```
- admin_boundary union → EPSG:5179 격자 → sig_cd 할당 → PV spatial join
- 출력: `research.grid_500m` 테이블 + `outputs/grid_500m.parquet`

#### T4. GHI 수동 다운로드
- Global Solar Atlas: https://globalsolaratlas.info/download/south-korea
- 저장: `research/data/raw/ghi_korea_250m.tif`
- Phase E 전에 완료 필요 (없으면 ghi 컬럼 NULL)

#### T5. Phase E: 공변량 계산 (~60-90분)
```bash
uv run python research/scripts/build_covariates.py
```
- 래스터: GHI, elevation, slope, aspect_cos
- 거리: dist_road/powerline/substation/urban
- 버퍼: road_density_1km, developable_ratio_1km, urban_ratio_1km
- LULC: lulc_class, developable_ratio
- Hard mask: mask_water, mask_steep, mask_restricted_lulc
- 출력: `research.grid_master` + `outputs/grid_master.parquet`

### 중기 (다음 주)

#### T6. ML 모델 학습
- grid_master.parquet → CatBoost/XGBoost/RF
- 격자별 PV 입지 점수 산정
- 시군구 총량 제약 하 multinomial allocation

#### T7. MapTiler vs 로컬 DEM 비교 평가
- 3D terrain 품질 비교 (산악지형, 해안, 도심)
- 로딩 속도 비교
- MapTiler API 키 의존성 제거 가능 여부 판단

---

## 3. 현재 파일 구조 (업데이트)

```
research/
  scripts/
    config.py                  ✅ 공통 설정
    collect_dem.py             ✅ SRTM 30m 다운로드
    collect_roads.py           ✅ Geofabrik PBF + pyosmium 도로 추출 (v2: +ref,tunnel,bridge,lanes,surface,layer)
    process_dem.py             ✅ slope, aspect, aspect_cos 계산
    load_roads.py              ✅ roads → public.road DB 적재 (v2: 11컬럼)
    build_grid.py              ✅ 500m 격자 생성 (미실행)
    build_covariates.py        ✅ 공변량 계산 → grid_master (미실행)
    generate_terrain_tiles.py  ✅ DEM → terrain-rgb 타일 (실행 완료)
  data/
    raw/
      dem_korea.tif            ✅ 208 MB
      south-korea-latest.osm.pbf  ✅ 260 MB
      ghi_korea_250m.tif       ⏳ 수동 다운로드 필요
    processed/
      roads.gpkg               ✅ 189 MB (614,326건, v2)
      slope.tif                ✅
      aspect.tif               ✅
      aspect_cos.tif           ✅
src/
  terrain-tiles/               ✅ 671 MB (16,713개 PNG, zoom 6~12)
  frontend/src/
    components/map/MapView.tsx    ✅ 로컬 DEM terrain + hillshade + 도로 클릭 팝업
    components/controls/LayerToggle.tsx  ✅ 도로 등급별 서브 토글
    stores/uiStore.ts             ✅ roadTypes 추가
  nginx/nginx.conf              ✅ /tiles/terrain/ 정적 서빙
  docker-compose.yml            ✅ terrain-tiles 볼륨 마운트
```

---

## 4. 기술 결정 사항 (v7 대비 추가)

| 항목 | 결정 | 사유 |
|------|------|------|
| Terrain 타일 zoom 범위 | 6~12 (0~5 제외) | zoom 0~5: 리샘플링 병목 (58분 0개), 3D 효과 무의미 |
| Terrain exaggeration | 2.5 (기존 1.2) | 사용자 요청: 경사/고도 시각적 강조 |
| Hillshade 추가 | 315° 조명, exaggeration 0.6 | 경사면 음영으로 지형 가독성 향상 |
| 도로 테이블 위치 | public.road (research.road 아님) | Martin 자동 발견 + 벡터타일 서빙 위해 public 스키마 필수 |
| 도로 NaN 처리 | 프론트엔드에서 필터링 | pandas None → 'NaN' 문자열 이슈, DB 수준 정리는 T1에서 검토 |

---

*작성일: 2026-03-18 | v8 — DEM terrain + 도로 확장 완료*
