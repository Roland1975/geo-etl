# tests/reg/ingest_and_divisions/test_GLOBAL_CFG_01_gtfs_dict_parsing.py
# VERSION ID: 02

from config.settings import load_config
from tests.base_test import BaseGeoETLTest


class TestGlobalCfg01GtfsDictParsing(BaseGeoETLTest):
    """[GLOBAL-CFG-1] Validates stringified dictionary and list evaluation via load_config."""

    def test_GLOBAL_CFG_01_dynamic_gtfs_dict_parsing(self) -> None:
        prod_cfg = load_config(ini_dir_name="ini", apply_override=False)
        gtfs_folders = prod_cfg["global.gtfs_folders"]
        assert isinstance(gtfs_folders, dict)
        assert set(gtfs_folders.keys()) == {"STIB", "TEC", "De Lijn", "SNCB"}
        assert gtfs_folders["STIB"] == "stib" and gtfs_folders["TEC"] == "tec"

        route_types = prod_cfg["global.transit_route_types"]
        assert isinstance(route_types, dict) and set(route_types.keys()) == {"0", "1", "2", "3"}
        assert route_types["0"]["mode"] == "tram" and route_types["2"]["mode"] == "rail"

        h3_res = prod_cfg["global.h3_resolutions"]
        assert isinstance(h3_res, list) and h3_res == [8, 9, 10]
        assert all(isinstance(r, int) for r in h3_res)