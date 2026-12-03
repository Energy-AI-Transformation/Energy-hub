"""
DEM GeoTIFF → Mapbox terrain-rgb 인코딩 XYZ 타일 생성 스크립트.

Mapbox terrain-rgb 인코딩:
  height = -10000 + ((R * 256 * 256 + G * 256 + B) * 0.1)
  역변환: value = (height + 10000) / 0.1
          R = floor(value / (256*256))
          G = floor((value - R*256*256) / 256)
          B = floor(value - R*256*256 - G*256)

사용법:
  uv run python research/scripts/generate_terrain_tiles.py

입력: research/data/raw/dem_korea.tif (SRTM 30m, EPSG:4326)
출력: src/terrain-tiles/{z}/{x}/{y}.png (512x512 terrain-rgb PNG)
"""

import math
import os
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import transform_bounds
from PIL import Image

# ── 설정 ──────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEM_PATH = PROJECT_ROOT / "research" / "data" / "raw" / "dem_korea.tif"
OUTPUT_DIR = PROJECT_ROOT / "src" / "terrain-tiles"

TILE_SIZE = 512       # 타일 크기 (픽셀)
MIN_ZOOM = 6          # 최소 줌 레벨 (0~5는 영역이 너무 넓어 리샘플링 병목 + 3D 효과 무의미)
MAX_ZOOM = 12         # 최대 줌 레벨

# 한국 영역 바운딩박스 (여유 포함)
KOREA_BOUNDS = (124.5, 33.0, 132.0, 43.0)  # (west, south, east, north)


def lon_to_tile_x(lon: float, zoom: int) -> int:
    """경도 → 타일 X 좌표"""
    return int((lon + 180.0) / 360.0 * (1 << zoom))


def lat_to_tile_y(lat: float, zoom: int) -> int:
    """위도 → 타일 Y 좌표 (TMS가 아닌 슬리피맵 좌표계)"""
    lat_rad = math.radians(lat)
    n = 1 << zoom
    return int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)


def tile_bounds(x: int, y: int, z: int) -> tuple[float, float, float, float]:
    """타일 (x, y, z) → (west, south, east, north) 경위도 범위"""
    n = 1 << z
    west = x / n * 360.0 - 180.0
    east = (x + 1) / n * 360.0 - 180.0
    north_rad = math.atan(math.sinh(math.pi * (1 - 2 * y / n)))
    south_rad = math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / n)))
    north = math.degrees(north_rad)
    south = math.degrees(south_rad)
    return (west, south, east, north)


def height_to_terrain_rgb(height: np.ndarray) -> np.ndarray:
    """
    DEM 고도값 배열 → terrain-rgb (R, G, B) 배열 변환.

    Mapbox terrain-rgb 인코딩:
      value = (height + 10000) / 0.1
      R = floor(value / 65536)
      G = floor((value % 65536) / 256)
      B = floor(value % 256)

    Args:
        height: (H, W) float 배열, nodata는 NaN

    Returns:
        (H, W, 3) uint8 배열 (R, G, B)
    """
    # nodata (NaN) → 해수면(0m)으로 처리
    h = np.where(np.isnan(height), 0.0, height)
    # 음수 고도 처리 (해저 지형 등)
    h = np.clip(h, -10000, 1667721.5)

    value = ((h + 10000) / 0.1).astype(np.int64)
    value = np.clip(value, 0, 256 ** 3 - 1)

    r = (value // 65536).astype(np.uint8)
    g = ((value % 65536) // 256).astype(np.uint8)
    b = (value % 256).astype(np.uint8)

    return np.stack([r, g, b], axis=-1)


def read_dem_for_tile(
    src: rasterio.DatasetReader,
    west: float, south: float, east: float, north: float,
    tile_size: int = TILE_SIZE,
) -> np.ndarray | None:
    """
    DEM 래스터에서 지정 범위를 읽어 tile_size x tile_size 로 리샘플링.

    DEM 범위를 벗어나면 None 반환 (빈 타일).
    """
    # DEM의 경위도 범위 확인
    dem_bounds = src.bounds
    # 타일이 DEM 범위와 전혀 겹치지 않으면 스킵
    if (east <= dem_bounds.left or west >= dem_bounds.right or
            north <= dem_bounds.bottom or south >= dem_bounds.top):
        return None

    # 타일 범위 → DEM 픽셀 좌표 (window)
    from rasterio.windows import from_bounds
    try:
        window = from_bounds(west, south, east, north, src.transform)
    except Exception:
        return None

    # 읽기 (리샘플링으로 tile_size에 맞춤)
    try:
        data = src.read(
            1,
            window=window,
            out_shape=(tile_size, tile_size),
            resampling=Resampling.bilinear,
            boundless=True,  # DEM 경계 밖은 nodata로 채움
            fill_value=src.nodata if src.nodata is not None else 0,
        )
    except Exception as e:
        print(f"  [WARN] read 실패: {e}")
        return None

    # nodata 처리
    if src.nodata is not None:
        data = np.where(data == src.nodata, np.nan, data.astype(np.float64))
    else:
        data = data.astype(np.float64)

    return data


def generate_tiles():
    """전체 타일 생성 메인 루프"""
    if not DEM_PATH.exists():
        print(f"[ERROR] DEM 파일 없음: {DEM_PATH}")
        sys.exit(1)

    print(f"[INFO] DEM 파일: {DEM_PATH}")
    print(f"[INFO] 출력 디렉토리: {OUTPUT_DIR}")
    print(f"[INFO] 줌 레벨: {MIN_ZOOM}~{MAX_ZOOM}, 타일 크기: {TILE_SIZE}px")
    print(f"[INFO] 한국 영역: {KOREA_BOUNDS}")
    print()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with rasterio.open(DEM_PATH) as src:
        print(f"[INFO] DEM CRS: {src.crs}")
        print(f"[INFO] DEM 크기: {src.width}x{src.height}")
        print(f"[INFO] DEM 범위: {src.bounds}")
        print(f"[INFO] DEM nodata: {src.nodata}")
        print()

        total_tiles = 0
        generated_tiles = 0
        skipped_tiles = 0

        for z in range(MIN_ZOOM, MAX_ZOOM + 1):
            # 한국 영역에 해당하는 타일 범위 계산
            x_min = lon_to_tile_x(KOREA_BOUNDS[0], z)
            x_max = lon_to_tile_x(KOREA_BOUNDS[2], z)
            y_min = lat_to_tile_y(KOREA_BOUNDS[3], z)  # 북쪽이 y_min
            y_max = lat_to_tile_y(KOREA_BOUNDS[1], z)  # 남쪽이 y_max

            # 범위 보정
            max_tile = (1 << z) - 1
            x_min = max(0, x_min)
            x_max = min(max_tile, x_max)
            y_min = max(0, y_min)
            y_max = min(max_tile, y_max)

            zoom_count = (x_max - x_min + 1) * (y_max - y_min + 1)
            total_tiles += zoom_count
            zoom_generated = 0

            print(f"[ZOOM {z:2d}] 타일 범위: x={x_min}~{x_max}, y={y_min}~{y_max} ({zoom_count}개)")

            # 줌 레벨 디렉토리 생성
            zoom_dir = OUTPUT_DIR / str(z)
            zoom_dir.mkdir(exist_ok=True)

            for x in range(x_min, x_max + 1):
                x_dir = zoom_dir / str(x)
                x_dir.mkdir(exist_ok=True)

                for y in range(y_min, y_max + 1):
                    tile_path = x_dir / f"{y}.png"

                    # 이미 생성된 타일 스킵
                    if tile_path.exists():
                        skipped_tiles += 1
                        zoom_generated += 1
                        continue

                    # 타일 경위도 범위
                    west, south, east, north = tile_bounds(x, y, z)

                    # DEM 데이터 읽기
                    dem_data = read_dem_for_tile(src, west, south, east, north)

                    if dem_data is None:
                        # DEM 범위 밖 → 해수면(0m) 타일 생성
                        dem_data = np.zeros((TILE_SIZE, TILE_SIZE), dtype=np.float64)

                    # terrain-rgb 인코딩
                    rgb = height_to_terrain_rgb(dem_data)

                    # PNG 저장
                    img = Image.fromarray(rgb, mode="RGB")
                    img.save(str(tile_path), format="PNG", optimize=True)

                    zoom_generated += 1
                    generated_tiles += 1

            print(f"         → 생성: {zoom_generated}개")

        print()
        print(f"[DONE] 총 {total_tiles}개 타일 중 {generated_tiles}개 생성, {skipped_tiles}개 스킵 (이미 존재)")
        print(f"[DONE] 출력: {OUTPUT_DIR}")


if __name__ == "__main__":
    generate_tiles()
