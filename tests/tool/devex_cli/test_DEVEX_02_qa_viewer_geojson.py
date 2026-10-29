# tests/tool/devex_cli/test_DEVEX_02_qa_viewer_geojson.py
# VERSION ID: 01

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.qa_viewer import h3_to_geojson


class TestDevex02QaViewerGeojson(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-02] Validates H3 to GeoJSON translation for the QA Viewer CLI."""

    def test_DEVEX_02_qa_viewer_geojson(self) -> None:
        h3_hex = "88184a56a3fffff"
        geojson = h3_to_geojson(h3_hex)

        assert geojson["type"] == "FeatureCollection"
        assert len(geojson["features"]) == 1
        assert geojson["features"][0]["properties"]["h3_index"] == h3_hex
        assert geojson["features"][0]["geometry"]["type"] == "Polygon"
        assert len(geojson["features"][0]["geometry"]["coordinates"][0]) >= 4