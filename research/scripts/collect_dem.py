"""
SRTM GL1 30m (1 arc-second) DEM 자동 다운로드 + rasterio 모자이크.

AWS Open Data에서 호스팅하는 SRTM 30m HGT 타일을 다운로드하고
rasterio.merge로 한국 전역 DEM을 합성한다.
GDAL CLI 도구 없이 순수 Python으로 동작.

타일: 1°×1° HGT 파일, 3601×3601 pixels (30m 해상도)
한국 bbox: (124,33)~(132,39) → lat 33~38, lon 124~131 → 48타일

실행:
    uv run python research/scripts/collect_dem.py
"""
import gzip
import logging
import sys
from pathlib import Path

import numpy as np
import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import KOREA_BBOX, DEM_RAW, DATA_RAW

# AWS Open Data — SRTM 30m (Mapzen Terrain Tiles)
# 로그인 불필요, 무료
SKADI_BASE = "https://elevation-tiles-prod.s3.amazonaws.com/skadi"


def tile_name(lat: int, lon: int) -> str:
    """SRTM 타일명 생성. 예: N33E124"""
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{ns}{abs(lat):02d}{ew}{abs(lon):03d}"


def download_hgt(lat: int, lon: int, cache_dir: Path) -> Path | None:
    """AWS Skadi에서 HGT.gz 다운로드 + 압축 해제."""
    name = tile_name(lat, lon)
    hgt_path = cache_dir / f"{name}.hgt"

    if hgt_path.exists() and hgt_path.stat().st_size > 0:
        return hgt_path

    folder = f"{name[:3]}"  # N33, N34, ...
    url = f"{SKADI_BASE}/{folder}/{name}.hgt.gz"

    try:
        resp = requests.get(url, timeout=60)
        if resp.status_code == 404:
            # 해양 타일 — 데이터 없음
            logger.debug(f"  {name}: 404 (해양)")
            return None
        resp.raise_for_status()
    except Exception as e:
        logger.warning(f"  {name} 다운로드 실패: {e}")
        return None

    # gzip 해제
    data = gzip.decompress(resp.content)
    hgt_path.write_bytes(data)

    size_mb = hgt_path.stat().st_size / (1024 * 1024)
    logger.info(f"  {name}.hgt ({size_mb:.1f} MB)")
    return hgt_path


def hgt_to_tif(hgt_path: Path, lat: int, lon: int, tif_dir: Path) -> Path:
    """HGT → GeoTIFF 변환 (rasterio)."""
    import rasterio
    from rasterio.transform import from_bounds

    tif_path = tif_dir / f"{hgt_path.stem}.tif"
    if tif_path.exists() and tif_path.stat().st_size > 0:
        return tif_path

    raw = np.fromfile(str(hgt_path), dtype=">i2")  # big-endian int16

    # 1 arc-second: 3601×3601, 3 arc-second: 1201×1201
    size = int(np.sqrt(raw.size))
    if size * size != raw.size:
        logger.warning(f"  {hgt_path.name}: 크기 불일치 ({raw.size})")
        return None
    dem = raw.reshape((size, size)).astype(np.int16)

    # HGT는 상단=north, 좌하단이 타일 원점
    transform = from_bounds(lon, lat, lon + 1, lat + 1, size, size)

    profile = {
        "driver": "GTiff",
        "dtype": "int16",
        "width": size,
        "height": size,
        "count": 1,
        "crs": "EPSG:4326",
        "transform": transform,
        "nodata": -32768,
        "compress": "deflate",
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }

    # SRTM void = -32768
    dem[dem == -32768] = -32768

    with rasterio.open(str(tif_path), "w", **profile) as dst:
        dst.write(dem, 1)

    return tif_path


def merge_tiles(tif_paths: list[Path], output_path: Path):
    """rasterio.merge로 타일 모자이크 + bbox 클리핑."""
    import rasterio
    from rasterio.merge import merge

    logger.info(f"타일 {len(tif_paths)}개 모자이크...")

    datasets = [rasterio.open(str(p)) for p in tif_paths]
    mosaic, mosaic_transform = merge(datasets, bounds=KOREA_BBOX)

    profile = datasets[0].profile.copy()
    profile.update(
        height=mosaic.shape[1],
        width=mosaic.shape[2],
        transform=mosaic_transform,
        count=1,
        dtype=mosaic.dtype,
        compress="deflate",
        tiled=True,
        blockxsize=256,
        blockysize=256,
    )

    with rasterio.open(str(output_path), "w", **profile) as dst:
        dst.write(mosaic)

    for ds in datasets:
        ds.close()

    size_mb = output_path.stat().st_size / (1024 * 1024)
    logger.info(f"DEM 모자이크 저장: {output_path} ({size_mb:.1f} MB)")

    with rasterio.open(str(output_path)) as src:
        logger.info(f"  크기: {src.width} × {src.height}")
        logger.info(f"  CRS: {src.crs}")
        logger.info(f"  해상도: {src.res[0] * 111120:.1f}m (적도 기준)")
        logger.info(f"  bounds: {src.bounds}")
        data = src.read(1)
        valid = data[data != -32768]
        logger.info(f"  고도 범위: [{valid.min()}, {valid.max()}] m")


def main():
    if DEM_RAW.exists() and DEM_RAW.stat().st_size > 100_000:
        size_mb = DEM_RAW.stat().st_size / (1024 * 1024)
        logger.info(f"DEM 파일 이미 존재: {DEM_RAW} ({size_mb:.1f} MB)")
        return

    west, south, east, north = KOREA_BBOX
    lat_range = range(int(south), int(north))      # 33~38
    lon_range = range(int(west), int(east))         # 124~131
    n_tiles = len(lat_range) * len(lon_range)

    logger.info(f"SRTM GL1 30m 다운로드 시작: {n_tiles}타일 (lat {lat_range}, lon {lon_range})")

    cache_dir = DATA_RAW / "srtm_cache"
    tif_dir = DATA_RAW / "srtm_tif"
    cache_dir.mkdir(exist_ok=True)
    tif_dir.mkdir(exist_ok=True)

    # 1. HGT 다운로드
    hgt_paths = []
    for lat in lat_range:
        for lon in lon_range:
            path = download_hgt(lat, lon, cache_dir)
            if path:
                hgt_paths.append((path, lat, lon))

    logger.info(f"다운로드 완료: {len(hgt_paths)}/{n_tiles} 타일 (나머지는 해양)")

    # 2. HGT → GeoTIFF 변환
    tif_paths = []
    for hgt_path, lat, lon in hgt_paths:
        tif_path = hgt_to_tif(hgt_path, lat, lon, tif_dir)
        if tif_path:
            tif_paths.append(tif_path)

    logger.info(f"GeoTIFF 변환 완료: {len(tif_paths)}개")

    # 3. 모자이크
    merge_tiles(tif_paths, DEM_RAW)
    logger.info("DEM 수집 완료 (SRTM 30m)")


if __name__ == "__main__":
    main()
