"""
DEM → slope, aspect, aspect_cos GeoTIFF 생성.

rasterio + numpy로 경사도·향 계산 (gdaldem CLI 불필요).
지리좌표계(4326)이므로 위도 보정 적용.

실행:
    uv run python research/scripts/process_dem.py
"""
import logging
import sys

import numpy as np

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from config import DEM_RAW, SLOPE_TIF, ASPECT_TIF, ASPECT_COS_TIF


def compute_slope_aspect(dem_path: str, slope_path: str, aspect_path: str):
    """DEM에서 slope(°)와 aspect(°)를 계산.

    지리좌표계(WGS84)에서는 x,y 해상도가 degree이므로
    미터 변환 계수를 적용해야 한다.
    한국 위도 ~36°에서: 1° lat ≈ 111,120m, 1° lon ≈ 111,120 × cos(36°) ≈ 89,900m
    """
    import rasterio

    logger.info(f"DEM 읽기: {dem_path}")
    with rasterio.open(dem_path) as src:
        dem = src.read(1).astype(np.float64)
        profile = src.profile.copy()
        transform = src.transform
        nodata = src.nodata

    # 해상도 (degree)
    dx_deg = abs(transform.a)  # x 방향 해상도 (degree)
    dy_deg = abs(transform.e)  # y 방향 해상도 (degree)

    # 각 행의 위도 계산 → 미터 변환
    nrows, ncols = dem.shape
    # 각 행의 중심 위도
    row_indices = np.arange(nrows)
    lats = transform.f + (row_indices + 0.5) * transform.e  # transform.e는 음수
    lat_rad = np.radians(lats)

    # 미터 단위 격자 크기 (행별로 다름)
    dx_m = dx_deg * 111120 * np.cos(lat_rad)  # (nrows,)
    dy_m = dy_deg * 111120 * np.ones(nrows)    # (nrows,)

    # nodata 처리
    if nodata is not None:
        mask = dem == nodata
        dem[mask] = np.nan
    else:
        mask = np.isnan(dem)

    # 기울기 계산 (central difference, 가장자리는 forward/backward)
    # dz/dx, dz/dy
    dzdx = np.zeros_like(dem)
    dzdy = np.zeros_like(dem)

    # Central difference (내부)
    dzdx[:, 1:-1] = (dem[:, 2:] - dem[:, :-2]) / 2
    dzdx[:, 0] = dem[:, 1] - dem[:, 0]
    dzdx[:, -1] = dem[:, -1] - dem[:, -2]

    dzdy[1:-1, :] = (dem[:-2, :] - dem[2:, :]) / 2  # 주의: y축은 위에서 아래로
    dzdy[0, :] = dem[0, :] - dem[1, :]
    dzdy[-1, :] = dem[-2, :] - dem[-1, :]

    # 미터 단위로 변환 (행별 dx 적용)
    for i in range(nrows):
        dzdx[i, :] /= dx_m[i]
        dzdy[i, :] /= dy_m[i]

    # Slope (도)
    slope = np.degrees(np.arctan(np.sqrt(dzdx**2 + dzdy**2)))

    # Aspect (도, 북=0, 시계방향)
    aspect = np.degrees(np.arctan2(-dzdx, dzdy))
    aspect = np.where(aspect < 0, aspect + 360, aspect)

    # flat area (slope ≈ 0) → aspect = -1
    flat_mask = slope < 0.01
    aspect[flat_mask] = -1

    # nodata 처리
    slope[mask] = -9999
    aspect[mask] = -9999

    # 저장
    out_profile = profile.copy()
    out_profile.update(dtype="float32", nodata=-9999, compress="deflate")

    slope_f32 = slope.astype(np.float32)
    with rasterio.open(slope_path, "w", **out_profile) as dst:
        dst.write(slope_f32, 1)
    logger.info(f"slope 저장: {slope_path}")

    valid = slope_f32[slope_f32 != -9999]
    logger.info(f"  slope 범위: [{valid.min():.2f}, {valid.max():.2f}]°")

    aspect_f32 = aspect.astype(np.float32)
    with rasterio.open(aspect_path, "w", **out_profile) as dst:
        dst.write(aspect_f32, 1)
    logger.info(f"aspect 저장: {aspect_path}")


def compute_aspect_cos():
    """aspect.tif → cos(aspect - 180°) 변환 → aspect_cos.tif 저장.

    남향(180°) = cos(0) = 1.0 (최적)
    북향(0°/360°) = cos(-180°/180°) = -1.0 (최악)
    """
    import rasterio

    logger.info("aspect cos 변환 시작...")

    with rasterio.open(str(ASPECT_TIF)) as src:
        aspect = src.read(1).astype(np.float32)
        profile = src.profile.copy()

    # aspect=-1은 flat area, -9999는 nodata
    nodata_mask = aspect == -9999
    flat_mask = aspect == -1
    valid_mask = ~(nodata_mask | flat_mask)

    # cos 변환
    aspect_cos = np.zeros_like(aspect)
    aspect_cos[valid_mask] = np.cos(np.radians(aspect[valid_mask] - 180.0))
    aspect_cos[flat_mask] = 0.0   # flat → 중립
    aspect_cos[nodata_mask] = -9999

    # 저장
    profile.update(dtype="float32", nodata=-9999, compress="deflate")
    with rasterio.open(str(ASPECT_COS_TIF), "w", **profile) as dst:
        dst.write(aspect_cos, 1)

    valid_vals = aspect_cos[valid_mask]
    logger.info(f"aspect_cos 저장: {ASPECT_COS_TIF}")
    logger.info(f"  값 범위: [{valid_vals.min():.4f}, {valid_vals.max():.4f}]")


def main():
    if not DEM_RAW.exists():
        logger.error(f"DEM 파일 없음: {DEM_RAW}")
        logger.error("먼저 collect_dem.py를 실행하세요.")
        sys.exit(1)

    # 1. slope + aspect 계산
    if SLOPE_TIF.exists() and ASPECT_TIF.exists():
        logger.info(f"slope.tif, aspect.tif 이미 존재, 건너뜀")
    else:
        compute_slope_aspect(str(DEM_RAW), str(SLOPE_TIF), str(ASPECT_TIF))

    # 2. aspect cos 변환
    if ASPECT_COS_TIF.exists():
        logger.info(f"aspect_cos.tif 이미 존재, 건너뜀")
    else:
        compute_aspect_cos()

    logger.info("DEM 전처리 완료")


if __name__ == "__main__":
    main()
