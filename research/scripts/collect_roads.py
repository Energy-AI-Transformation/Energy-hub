"""
Geofabrik OSM PBF 다운로드 + pyosmium으로 도로 추출.

pyosmium으로 PBF를 직접 파싱하여 highway 태그 필터링 후
GeoPackage로 저장한다.

실행:
    uv run python research/scripts/collect_roads.py
"""
import logging
import sys
import urllib.request

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from config import OSM_PBF, ROADS_GPKG, HIGHWAY_FILTER


GEOFABRIK_URL = "https://download.geofabrik.de/asia/south-korea-latest.osm.pbf"


def download_pbf():
    """Geofabrik에서 한국 OSM PBF 다운로드."""
    if OSM_PBF.exists():
        size_mb = OSM_PBF.stat().st_size / (1024 * 1024)
        logger.info(f"PBF 파일 이미 존재: {OSM_PBF} ({size_mb:.1f} MB)")
        return

    logger.info(f"PBF 다운로드 시작: {GEOFABRIK_URL}")

    def _progress(block_num, block_size, total_size):
        downloaded = block_num * block_size
        if total_size > 0 and block_num % 500 == 0:
            pct = min(100, downloaded * 100 / total_size)
            logger.info(f"  다운로드: {pct:.1f}% ({downloaded / 1024 / 1024:.1f} MB)")

    urllib.request.urlretrieve(GEOFABRIK_URL, str(OSM_PBF), reporthook=_progress)
    size_mb = OSM_PBF.stat().st_size / (1024 * 1024)
    logger.info(f"PBF 다운로드 완료: {size_mb:.1f} MB")


def extract_roads():
    """pyosmium으로 PBF에서 도로 추출 → GeoPackage 저장."""
    import osmium
    import geopandas as gpd
    from shapely.geometry import LineString

    if ROADS_GPKG.exists():
        size_mb = ROADS_GPKG.stat().st_size / (1024 * 1024)
        logger.info(f"도로 GPKG 이미 존재: {ROADS_GPKG} ({size_mb:.1f} MB)")
        return

    if not OSM_PBF.exists():
        logger.error(f"PBF 파일 없음: {OSM_PBF}")
        sys.exit(1)

    highway_set = set(HIGHWAY_FILTER)
    logger.info(f"pyosmium으로 도로 추출 시작...")
    logger.info(f"  highway 필터: {HIGHWAY_FILTER}")

    # pyosmium Handler로 도로 추출
    class RoadHandler(osmium.SimpleHandler):
        def __init__(self):
            super().__init__()
            self.roads = []
            self.count = 0

        def way(self, w):
            self.count += 1
            hw = w.tags.get("highway")
            if hw not in highway_set:
                return

            # 노드 좌표 추출 (location이 있는 경우만)
            try:
                coords = [(n.lon, n.lat) for n in w.nodes if n.location.valid()]
            except osmium.InvalidLocationError:
                return

            if len(coords) < 2:
                return

            self.roads.append({
                "osm_id": w.id,
                "highway": hw,
                "name": w.tags.get("name"),
                "ref": w.tags.get("ref"),
                "tunnel": w.tags.get("tunnel"),
                "bridge": w.tags.get("bridge"),
                "lanes": w.tags.get("lanes"),
                "surface": w.tags.get("surface"),
                "layer": w.tags.get("layer"),
                "geometry": LineString(coords),
            })

            if len(self.roads) % 50000 == 0:
                logger.info(f"  도로 {len(self.roads):,}건 추출 (way {self.count:,}건 처리)")

    handler = RoadHandler()
    # locations=True: 노드 좌표를 자동으로 way에 연결
    handler.apply_file(str(OSM_PBF), locations=True)

    logger.info(f"총 way 처리: {handler.count:,}건")
    logger.info(f"필터링된 도로: {len(handler.roads):,}건")

    if not handler.roads:
        logger.error("추출된 도로가 없습니다!")
        sys.exit(1)

    # GeoDataFrame → GeoPackage
    logger.info("GeoPackage 저장 중...")
    gdf = gpd.GeoDataFrame(handler.roads, crs="EPSG:4326")
    gdf.to_file(str(ROADS_GPKG), driver="GPKG")

    size_mb = ROADS_GPKG.stat().st_size / (1024 * 1024)
    logger.info(f"도로 GPKG 저장 완료: {ROADS_GPKG} ({size_mb:.1f} MB)")

    # 요약
    logger.info("도로 유형별 건수:")
    for hw, cnt in gdf["highway"].value_counts().items():
        logger.info(f"  {hw}: {cnt:,}")


def main():
    download_pbf()
    extract_roads()
    logger.info("도로 데이터 수집 완료")


if __name__ == "__main__":
    main()
