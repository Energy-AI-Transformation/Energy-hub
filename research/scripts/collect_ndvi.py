"""
Sentinel-2 L2A 기반 30m NDVI 연간 중앙값 합성 → ndvi_korea_30m.tif

소스: AWS Open Data (sentinel-cogs) — 인증 불필요
해상도: 30m (10m 원본을 30m로 리샘플)
밴드: B04(Red 10m) + B08(NIR 10m), SCL(20m) 구름 마스킹
기간: 2022년 전체

메모리 설계:
  MGRS 타일 단위로 처리 (한국 ~25개 타일, 각 100km×100km)
  타일당 최대 메모리 = n_scenes × 3660² × 4 bytes ≈ 20씬 × 54MB = ~1GB
  전체 RAM은 타일 하나씩만 점유 → 병목 없음

출력: research/data/raw/ndvi_korea_30m.tif (예상 ~400MB 압축)

실행:
    uv run python research/scripts/collect_ndvi.py
"""
import logging
import os
import sys
import tempfile
from pathlib import Path

import numpy as np

os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import KOREA_BBOX, DATA_RAW

NDVI_OUT  = DATA_RAW / "ndvi_korea_30m.tif"
TILE_CACHE = DATA_RAW / "ndvi_tile_cache"

STAC_URL    = "https://earth-search.aws.element84.com/v1"
COLLECTION  = "sentinel-2-l2a"
TARGET_YEAR = 2022
MAX_CLOUD   = 15   # % — 씬 검색 필터
OUT_RES     = 30   # 출력 해상도(m)

# SCL (Scene Classification Layer) 제외 클래스
# 0=NoData, 1=Saturated, 3=Shadow, 6=Water(선택), 8=Cloud Med, 9=Cloud High, 10=Thin Cirrus, 11=Snow
SCL_BAD = {0, 1, 3, 8, 9, 10, 11}


# ─────────────────────────────────────────────────────────────
# 1. STAC 검색
# ─────────────────────────────────────────────────────────────

def search_scenes() -> dict[str, list]:
    """MGRS 타일별로 씬 그룹핑."""
    from pystac_client import Client

    west, south, east, north = KOREA_BBOX
    client = Client.open(STAC_URL)

    results = client.search(
        collections=[COLLECTION],
        bbox=[west, south, east, north],
        datetime=f"{TARGET_YEAR}-01-01/{TARGET_YEAR}-12-31",
        query={"eo:cloud_cover": {"lt": MAX_CLOUD}},
        max_items=2000,
    )
    items = list(results.items())
    logger.info(f"검색된 씬: {len(items)}개 (구름 {MAX_CLOUD}% 미만)")

    # MGRS 타일별 그룹핑
    tile_groups: dict[str, list] = {}
    for item in items:
        tile = item.properties.get("grid:code", item.id.split("_")[1])
        tile_groups.setdefault(tile, []).append(item)

    logger.info(f"MGRS 타일 수: {len(tile_groups)}개")
    for tile, scenes in sorted(tile_groups.items()):
        logger.info(f"  {tile}: {len(scenes)}씬")

    return tile_groups


# ─────────────────────────────────────────────────────────────
# 2. 타일 단위 처리
# ─────────────────────────────────────────────────────────────

def process_tile(tile_id: str, items: list, cache_dir: Path) -> Path | None:
    """한 MGRS 타일의 연간 중앙값 NDVI GeoTIFF 생성."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import reproject, calculate_default_transform

    out_path = cache_dir / f"ndvi_{tile_id}.tif"
    if out_path.exists() and out_path.stat().st_size > 0:
        logger.info(f"  {tile_id}: 캐시 사용")
        return out_path

    logger.info(f"  {tile_id}: {len(items)}씬 처리 시작")

    ndvi_stack = []
    profile_ref = None

    for item in items:
        try:
            red_url = item.assets["red"].href
            nir_url = item.assets["nir"].href
            scl_url = item.assets.get("scl", item.assets.get("SCL", {item.assets.get("red"): None})).href \
                      if "scl" in item.assets else None

            with rasterio.open(red_url) as src_red, \
                 rasterio.open(nir_url) as src_nir:

                # 30m로 리샘플해서 읽기 (원본 10m → 1/3 크기)
                scale = 10 / OUT_RES
                out_h = int(src_red.height * scale)
                out_w = int(src_red.width * scale)

                red = src_red.read(
                    1, out_shape=(out_h, out_w),
                    resampling=Resampling.average,
                ).astype(np.float32)
                nir = src_nir.read(
                    1, out_shape=(out_h, out_w),
                    resampling=Resampling.average,
                ).astype(np.float32)

                if profile_ref is None:
                    transform_30m = src_red.transform * src_red.transform.scale(
                        src_red.width / out_w,
                        src_red.height / out_h,
                    )
                    profile_ref = {
                        "crs": src_red.crs,
                        "transform": transform_30m,
                        "height": out_h,
                        "width": out_w,
                    }

            # SCL 구름 마스킹
            valid = np.ones((out_h, out_w), dtype=bool)
            if scl_url:
                try:
                    with rasterio.open(scl_url) as src_scl:
                        scl_scale = src_scl.height / out_h
                        scl_h = int(src_scl.height / scl_scale) if scl_scale > 1 else out_h
                        scl_w = int(src_scl.width / scl_scale) if scl_scale > 1 else out_w
                        scl = src_scl.read(
                            1, out_shape=(out_h, out_w),
                            resampling=Resampling.nearest,
                        )
                    for bad_cls in SCL_BAD:
                        valid &= (scl != bad_cls)
                except Exception:
                    pass  # SCL 실패 시 마스킹 없이 진행

            # 반사율 변환 (S2 L2A: DN / 10000 = reflectance)
            red = red / 10000.0
            nir = nir / 10000.0

            # 유효 범위 필터
            valid &= (red > 0) & (red < 1.5) & (nir > 0) & (nir < 1.5)

            # NDVI 계산
            denom = nir + red
            ndvi = np.where(
                valid & (denom > 0.001),
                (nir - red) / denom,
                np.nan,
            ).astype(np.float32)

            ndvi_stack.append(ndvi)

        except Exception as e:
            logger.warning(f"    {item.id} 실패: {e}")
            continue

    if not ndvi_stack:
        logger.warning(f"  {tile_id}: 유효 씬 없음")
        return None

    # 연간 중앙값
    arr = np.stack(ndvi_stack, axis=0)
    ndvi_median = np.nanmedian(arr, axis=0).astype(np.float32)
    valid_pct = np.sum(~np.isnan(ndvi_median)) / ndvi_median.size * 100
    logger.info(f"  {tile_id}: 완료 ({len(ndvi_stack)}씬, 유효 {valid_pct:.0f}%)")

    # 저장
    if profile_ref is None:
        return None
    with rasterio.open(out_path, "w",
                       driver="GTiff", dtype="float32",
                       width=profile_ref["width"], height=profile_ref["height"],
                       count=1, crs=profile_ref["crs"],
                       transform=profile_ref["transform"],
                       nodata=-9999,
                       compress="deflate", tiled=True,
                       blockxsize=256, blockysize=256) as dst:
        out = np.where(np.isnan(ndvi_median), -9999, ndvi_median)
        dst.write(out, 1)

    return out_path


# ─────────────────────────────────────────────────────────────
# 3. 타일 모자이크 + EPSG:4326 변환
# ─────────────────────────────────────────────────────────────

def mosaic_tiles(tile_paths: list[Path], output_path: Path):
    """타일 파일들을 모자이크 → EPSG:4326 클리핑 저장."""
    import rasterio
    from rasterio.merge import merge
    from rasterio.warp import calculate_default_transform, reproject, Resampling

    west, south, east, north = KOREA_BBOX
    logger.info(f"모자이크: {len(tile_paths)}개 타일")

    # 모자이크 (각 타일은 UTM, 겹치는 부분은 중앙값 아닌 first 사용)
    srcs = [rasterio.open(p) for p in tile_paths]
    mosaic, mosaic_transform = merge(srcs, method="first", nodata=-9999)

    src_crs  = srcs[0].crs
    src_nodata = -9999
    for s in srcs:
        s.close()

    # EPSG:4326으로 재투영
    # 30m ≈ 0.00027° at Korea latitude
    out_res = 0.00027
    out_w = int((east - west) / out_res)
    out_h = int((north - south) / out_res)

    from rasterio.transform import from_bounds
    dst_transform = from_bounds(west, south, east, north, out_w, out_h)
    dst_crs = "EPSG:4326"

    dst_arr = np.full((1, out_h, out_w), -9999, dtype=np.float32)

    reproject(
        source=mosaic,
        destination=dst_arr,
        src_transform=mosaic_transform,
        src_crs=src_crs,
        src_nodata=src_nodata,
        dst_transform=dst_transform,
        dst_crs=dst_crs,
        dst_nodata=-9999,
        resampling=Resampling.bilinear,
    )

    # 최종 저장
    profile = {
        "driver": "GTiff",
        "dtype": "float32",
        "width": out_w,
        "height": out_h,
        "count": 1,
        "crs": dst_crs,
        "transform": dst_transform,
        "nodata": -9999,
        "compress": "deflate",
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    with rasterio.open(output_path, "w", **profile) as dst:
        dst.write(dst_arr)

    size_mb = output_path.stat().st_size / (1024 * 1024)
    valid   = dst_arr[0][dst_arr[0] != -9999]
    logger.info(f"최종 저장: {output_path} ({size_mb:.0f} MB)")
    logger.info(f"  크기: {out_w}×{out_h}px, NDVI [{valid.min():.3f}, {valid.max():.3f}]")


# ─────────────────────────────────────────────────────────────
# main
# ─────────────────────────────────────────────────────────────

N_WORKERS = 16  # 병렬 타일 처리 수 (RAM ~16GB, 네트워크 병목 고려)


def _process_tile_worker(args: tuple) -> str | None:
    """ProcessPoolExecutor용 래퍼 (pickle 가능한 최상위 함수)."""
    tile_id, items, cache_dir = args
    path = process_tile(tile_id, items, cache_dir)
    return str(path) if path else None


def main():
    if NDVI_OUT.exists() and NDVI_OUT.stat().st_size > 0:
        size_mb = NDVI_OUT.stat().st_size / (1024 * 1024)
        logger.info(f"NDVI 이미 존재: {NDVI_OUT} ({size_mb:.0f} MB)")
        return

    TILE_CACHE.mkdir(parents=True, exist_ok=True)

    # 1. 씬 검색
    tile_groups = search_scenes()

    # 2. 타일별 NDVI 합성 (병렬)
    from concurrent.futures import ProcessPoolExecutor, as_completed

    tasks = [(tid, items, TILE_CACHE) for tid, items in sorted(tile_groups.items())]
    tile_paths = []
    done = 0

    logger.info(f"병렬 처리 시작: {len(tasks)}타일, workers={N_WORKERS}")
    with ProcessPoolExecutor(max_workers=N_WORKERS) as executor:
        futures = {executor.submit(_process_tile_worker, t): t[0] for t in tasks}
        for future in as_completed(futures):
            tile_id = futures[future]
            done += 1
            try:
                result = future.result()
                if result:
                    tile_paths.append(Path(result))
                    logger.info(f"[{done}/{len(tasks)}] {tile_id} 완료")
                else:
                    logger.warning(f"[{done}/{len(tasks)}] {tile_id} 유효 씬 없음")
            except Exception as e:
                logger.error(f"[{done}/{len(tasks)}] {tile_id} 오류: {e}")

    if not tile_paths:
        logger.error("처리된 타일 없음")
        sys.exit(1)

    logger.info(f"처리 완료 타일: {len(tile_paths)}개")

    # 3. 모자이크 → 최종 출력
    mosaic_tiles(tile_paths, NDVI_OUT)
    logger.info("=== NDVI 수집 완료 ===")


if __name__ == "__main__":
    main()
