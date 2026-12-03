"""연구 파이프라인 공통 설정."""
import os
from pathlib import Path

# ── 경로 ──────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
RESEARCH_DIR = PROJECT_ROOT / "research"
DATA_RAW = RESEARCH_DIR / "data" / "raw"
DATA_PROCESSED = RESEARCH_DIR / "data" / "processed"
OUTPUTS_DIR = RESEARCH_DIR / "outputs"

# 디렉토리 자동 생성
for d in (DATA_RAW, DATA_PROCESSED, OUTPUTS_DIR):
    d.mkdir(parents=True, exist_ok=True)

# ── DB ────────────────────────────────────────────────
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5437"))
DB_NAME = os.getenv("DB_NAME", "energy_hub")
DB_USER = os.getenv("DB_USER", "energy_user")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_URL = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# ── 좌표계 ────────────────────────────────────────────
CRS_CALC = "EPSG:5179"   # 계산용 (Korea 2000 / Unified CS)
CRS_STORE = "EPSG:4326"  # 저장용 (WGS84)
SRID_CALC = 5179
SRID_STORE = 4326

# ── 격자 ──────────────────────────────────────────────
GRID_SIZE_M = 90  # 90m x 90m

# ── Korea bbox (WGS84) ────────────────────────────────
KOREA_BBOX = (124.0, 33.0, 132.0, 39.0)  # (west, south, east, north)

# ── OSM 도로 필터 ─────────────────────────────────────
HIGHWAY_FILTER = [
    "motorway", "motorway_link",
    "trunk", "trunk_link",
    "primary", "primary_link",
    "secondary", "secondary_link",
    "tertiary", "tertiary_link",
    "residential",
]

# ── 래스터 파일 경로 ──────────────────────────────────
DEM_RAW = DATA_RAW / "dem_korea.tif"
GHI_RAW = DATA_RAW / "ghi_korea_250m.tif"
NDVI_RAW = DATA_RAW / "ndvi_korea_30m.tif"
SLOPE_TIF = DATA_PROCESSED / "slope.tif"
ASPECT_TIF = DATA_PROCESSED / "aspect.tif"
ASPECT_COS_TIF = DATA_PROCESSED / "aspect_cos.tif"
ROADS_GPKG = DATA_PROCESSED / "roads.gpkg"
OSM_PBF = DATA_RAW / "south-korea-latest.osm.pbf"

# ── LULC 분류 ─────────────────────────────────────────
# 개발가능: 초지(410~430), 나지(500)
LULC_DEVELOPABLE = {"410", "420", "430", "500"}
# 시가화: 110~130
LULC_URBAN = {"110", "120", "130"}
# Hard mask — 수계·습지·해양
LULC_WATER = {"610", "620", "710", "720"}
# Hard mask — 산림
LULC_FOREST = {"310", "320", "330"}

# ── 도로 등급 필터 ────────────────────────────────────
# 주요 도로: 공사 차량·장비 진입 가능 등급 (secondary 이상)
MAJOR_ROAD_TYPES = (
    "motorway", "motorway_link",
    "trunk", "trunk_link",
    "primary", "primary_link",
    "secondary", "secondary_link",
)

# ── Hard mask 기준 ────────────────────────────────────
SLOPE_THRESHOLD = 30.0  # degree
