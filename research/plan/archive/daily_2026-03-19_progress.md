# 연구 데이터 파이프라인 진행 기록 v9

> **작성일**: 2026-03-19
> **기반 문서**: daily_2026-03-18_progress.md

---

## 1. 완료된 작업 (v8 이후 추가분)

### T1. 도로 데이터 품질 검증 ✅ (2026-03-19)

**NaN 문자열 → NULL 변환 완료 (614,326건)**

pandas iterrows 적재 시 None → 'NaN' 문자열로 저장된 문제 해결:
```sql
UPDATE road SET
  name    = NULLIF(name, 'NaN'),
  ref     = NULLIF(ref, 'NaN'),
  tunnel  = NULLIF(tunnel, 'NaN'),
  bridge  = NULLIF(bridge, 'NaN'),
  lanes   = NULLIF(lanes, 'NaN'),
  surface = NULLIF(surface, 'NaN'),
  layer   = NULLIF(layer, 'NaN');
```

**속성별 실제 보유율 (NULL 처리 후):**

| 속성 | 보유 건수 | 비율 |
|------|----------|------|
| highway | 614,326 | 100% |
| name | 320,792 | 52.2% |
| ref | 99,875 | 16.3% |
| bridge | 60,376 | 9.8% |
| lanes | 82,371 | 13.4% |
| surface | 92,534 | 15.1% |
| layer | 69,427 | 11.3% |
| tunnel | 9,850 | 1.6% |

**등급별 특징:**
- motorway: name 99.7%, ref 99.6%, lanes 95.6% — 속성 완전
- residential: name 44.6%, ref 0.1%, lanes 2.9% — 속성 부족 (정상)

### T4. GHI 데이터 수집 ✅ (2026-03-19)

- **소스**: Global Solar Atlas v2 (수동 다운로드)
- **파일**: `GHI.tif` (Average Daily Total, LTAy)
- **해상도**: 250m
- **저장 위치**: `research/data/raw/ghi_korea_250m.tif` (4.2MB)
- **선택 근거**: AVERAGE DAILY TOTAL (kWh/m²/day) — 입지 적합성 평가 표준

**다운로드 패키지 내 파일 목록 (참고):**

| 파일 | 의미 | 선택 |
|------|------|------|
| GHI.tif | Global Horizontal Irradiation | ✅ 채택 |
| DNI.tif | Direct Normal Irradiation | CSP용 |
| DIF.tif | Diffuse Horizontal Irradiation | — |
| GTI.tif | Global Tilted Irradiation | 경사면 기준 |
| OPTA.tif | Optimal Tilt Angle | — |
| PVOUT.tif | PV Output | 변수 중복 우려 |
| TEMP.tif | Temperature | — |

### 불필요 파일 정리 ✅ (2026-03-19)

| 삭제 항목 | 크기 | 이유 |
|----------|------|------|
| `Republic-of-Korea_.../` (원본 폴더) | 26MB | GHI 복사 완료 |
| `research/data/raw/srtm_cache/` | 1.6GB | DEM 생성 후 불필요한 임시 캐시 |
| `research/data/raw/srtm_tif/` | 210MB | 중간 산출물 |
| **합계** | **~1.8GB 회수** | |

### T3. 500m 격자 생성 ✅ (2026-03-19)

```bash
uv run python research/scripts/build_grid.py
```

**버그 수정 2건:**
1. `admin_boundary` 잘못된 지오메트리 → `buffer(0)`으로 수정 (TopologyException)
2. geopandas sjoin 결과 컬럼명 `index_right` → 동적 탐색으로 수정 (버전 호환)

**결과:**

| 항목 | 값 |
|------|-----|
| 총 격자 수 | 400,911셀 |
| 시군구 수 | 250개 (전수) |
| PV 관측 합계 (y_g_obs) | 114,052건 |
| 소요 시간 | 약 204초 (~3.4분) |
| DB 테이블 | `research.grid_500m` |
| parquet | `research/outputs/grid_500m.parquet` (8.2MB) |

**의존성 추가:**
```bash
uv add pyarrow  # parquet 저장용
```

**격자 설계 결정 — 경계 처리:**
- 격자가 시군구 경계에 걸치는 경우 **중심점 기준**으로 sig_cd 할당
- 방법 1(클리핑): 폴리곤-폴리곤 intersection, 면적 가중 재계산 필요 → 과도한 계산 비용
- 방법 2(완전 포함만): 경계 격자 제외 → 커버리지 손실
- **결정: 중심점 방식 유지** — 공간 연구 논문 표준, augmentation 목적 달성에 충분

---

## 2. 현재 파일 구조 (업데이트)

```
research/
  scripts/
    config.py                  ✅
    collect_dem.py             ✅
    collect_roads.py           ✅ (v2: +ref,tunnel,bridge,lanes,surface,layer)
    process_dem.py             ✅
    load_roads.py              ✅ (v2: 11컬럼, NaN→NULL은 별도 SQL)
    build_grid.py              ✅ 실행 완료 (buffer(0) + sjoin 컬럼명 수정)
    build_covariates.py        ⏳ 미실행
    generate_terrain_tiles.py  ✅
  data/
    raw/
      dem_korea.tif            ✅ 208MB
      ghi_korea_250m.tif       ✅ 4.2MB (신규)
      south-korea-latest.osm.pbf ✅ 260MB
      srtm_cache/              🗑 삭제 (-1.6GB)
      srtm_tif/                🗑 삭제 (-210MB)
    processed/
      roads.gpkg               ✅ 189MB
      slope.tif                ✅
      aspect.tif               ✅
      aspect_cos.tif           ✅
  outputs/
    grid_500m.parquet          ✅ 8.2MB (신규)
```

---

## 3. DB 현황 (research 스키마)

| 테이블 | 행 수 | 상태 |
|--------|-------|------|
| `research.grid_500m` | 400,911 | ✅ 적재 완료 |
| `research.grid_master` | — | ⏳ build_covariates.py 실행 후 생성 |

---

## 4. 미완료 작업

### 즉시

#### T5. Phase E: 공변량 계산 (~60-90분)
```bash
uv run python research/scripts/build_covariates.py
```
- 래스터: GHI(✅), elevation, slope, aspect_cos
- 거리: dist_road/powerline/substation/urban
- 버퍼: road_density_1km, developable_ratio_1km, urban_ratio_1km
- LULC: lulc_class, developable_ratio
- Hard mask: mask_water, mask_steep, mask_restricted_lulc
- 출력: `research.grid_master` + `outputs/grid_master.parquet`

### 중기

#### T6. ML 모델 학습
- grid_master.parquet → CatBoost/XGBoost/RF
- 격자별 PV 입지 점수 산정
- 시군구 총량 제약 하 multinomial allocation

---

## 5. 기술 결정 사항 (v8 대비 추가)

| 항목 | 결정 | 사유 |
|------|------|------|
| GHI 소스 | Global Solar Atlas 수동 다운로드 | 250m 고해상도, NASA POWER(55km)보다 정밀 |
| GHI 변수 | AVERAGE DAILY TOTAL (kWh/m²/day) | 연평균 일사량 — 입지 적합성 표준 |
| 격자 경계 처리 | 중심점 기준 sig_cd 할당 유지 | 클리핑 대비 계산 비용 과다, 논문 표준 |
| pyarrow | 의존성 추가 | parquet 저장 필요 |

---

*작성일: 2026-03-19 | v9 — 도로 품질 검증 + GHI 수집 + 500m 격자 생성 완료*
