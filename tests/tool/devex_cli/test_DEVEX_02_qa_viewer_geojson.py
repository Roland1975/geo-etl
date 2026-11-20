# tests/tool/devex_cli/test_DEVEX_02_qa_viewer_geojson.py
# VERSION ID: 02

import json
from unittest.mock import patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.qa_viewer import h3_to_geojson, open_geojson_io, parse_geojson_payload


class TestDevex02QaViewerGeojson(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-02] Validates H3 to GeoJSON translation for the QA Viewer CLI."""

    def test_DEVEX_02_qa_viewer_geojson(self) -> None:
        h3_hex = "88184a56a3fffff"
        h3_dec = str(int(h3_hex, 16))
        geojson = h3_to_geojson(h3_hex)
        geojson_0x = h3_to_geojson(f"0x{h3_hex}")
        geojson_dec = h3_to_geojson(h3_dec)

        assert geojson["type"] == "FeatureCollection"
        assert len(geojson["features"]) == 1
        assert geojson["features"][0]["properties"]["h3_index"] == h3_hex
        assert geojson["features"][0]["geometry"]["type"] == "Polygon"
        assert len(geojson["features"][0]["geometry"]["coordinates"][0]) >= 4
        assert geojson_0x == geojson and geojson_dec == geojson

        parsed = parse_geojson_payload(json.dumps(geojson))
        assert parsed == geojson

        with patch("tools.qa_viewer.webbrowser.open") as mock_open:
            open_geojson_io(geojson)
            assert mock_open.call_count == 1
            assert "http://geojson.io/#data=data:application/json," in mock_open.call_args[0][0]

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-02\]"):
            h3_to_geojson("invalid_h3_xyz")

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-02\]"):
            h3_to_geojson("   ")

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-02\]"):
            parse_geojson_payload("{malformed json")

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-02\]"):
            parse_geojson_payload('{"no_type_key": 1}')