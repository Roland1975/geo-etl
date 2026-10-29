# tests/reg/ingest_and_divisions/test_GLOBAL_CFG_01_gtfs_dict_parsing.py
# VERSION ID: 01

import ast
from tests.base_test import BaseGeoETLTest


class TestGlobalCfg01GtfsDictParsing(BaseGeoETLTest):
    """[GLOBAL-CFG-1] Validates stringified dictionary evaluation for gtfs_folders."""

    def test_GLOBAL_CFG_01_dynamic_gtfs_dict_parsing(self) -> None:
        ini_string = '{"STIB": "stib", "TEC": "tec"}'
        parsed_dict = ast.literal_eval(ini_string)

        assert isinstance(parsed_dict, dict)
        assert "TEC" in parsed_dict and parsed_dict["TEC"] == "tec"