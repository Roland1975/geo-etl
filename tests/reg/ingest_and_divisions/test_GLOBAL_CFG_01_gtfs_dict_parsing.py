# tests/reg/ingest_and_divisions/test_GLOBAL_CFG_01_gtfs_dict_parsing.py

import re

from config.settings import load_config
from core.utils.utils_execution import load_valhalla_routing_profiles_csv, resolve_active_gtfs_profile
from tests.base_test import BaseGeoETLTest
from tools.build_transit_baseline import load_gtfs_route_types_cfg, load_gtfs_sources_cfg


class TestGlobalCfg01GtfsDictParsing(BaseGeoETLTest):
    """[GLOBAL-CFG-1] Validates sovereign GTFS/Valhalla CSV loaders and INI list/scalar parsing via load_config."""

    def test_GLOBAL_CFG_01_dynamic_gtfs_dict_parsing(self) -> None:
        prod_cfg = load_config(ini_dir_name="ini", apply_override=False)
        for legacy_k in ("global.gtfs_folders", "global.transit_route_types", "global.routing_profiles", "global.valhalla_isochrone_profiles"):
            assert legacy_k not in prod_cfg

        sources = load_gtfs_sources_cfg(prod_cfg)
        assert len(sources) == 13
        enabled_sources = [r for r in sources if r["enabled"] == "true"]
        assert len(enabled_sources) == 13
        assert {r["operator_name"] for r in enabled_sources} == {"STIB", "TEC", "De Lijn", "SNCB", "Mobiliteit_LU", "SNCF_OpenData", "Grand_Est", "Ilevia", "DKBUS", "STIBUS", "Transvilles", "OVapi_NL", "DELFI_DE"}
        assert {r["country_iso2"] for r in enabled_sources} == {"BE", "LU", "DE", "NL", "FR"}
        assert {r["operator_name"]: r["folder_name"] for r in enabled_sources}["STIB"] == "stib"
        active_drop = str(prod_cfg["global.active_infra_drop"]).strip().strip('"')
        active_profile = resolve_active_gtfs_profile(prod_cfg)
        ref_date = str(active_profile["transit_reference_date"])
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", active_drop)
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", ref_date)
        assert all(
            r["operator_release_tag"] == active_drop and r["fallback_release_tag"] == "NONE"
            and r["valid_from"] <= ref_date <= r["valid_to"] and r["prune_polygon_scope"] == "INHERIT"
            for r in enabled_sources
        )

        route_types = load_gtfs_route_types_cfg(prod_cfg)
        rt_by_code = {r["gtfs_route_type_code"]: r for r in route_types}
        assert len(rt_by_code) == 12
        assert rt_by_code["0"]["mode"] == "tram" and rt_by_code["2"]["mode"] == "rail" and rt_by_code["100"]["mode"] == "rail"

        profiles = load_valhalla_routing_profiles_csv(prod_cfg)
        p_by_mode = {p["mode"]: p for p in profiles}
        assert set(p_by_mode.keys()) == {"pedestrian", "bicycle", "transit", "auto"}
        assert p_by_mode["transit"]["is_matrix_routable"] is False and p_by_mode["transit"]["date_time_type"] == 1
        assert p_by_mode["auto"]["costing_options"] == {"auto": {"top_speed": 120}}

        assert prod_cfg["global.valhalla_isochrone_allowed_origin_res"] == [7, 8, 9, 10]
        assert prod_cfg["global.valhalla_negative_cache_error_codes"] == [171, 442]
        assert prod_cfg["global.valhalla_isochrone_allowed_origin_res"] == [7, 8, 9, 10]
        assert prod_cfg["global.valhalla_isochrone_allowed_target_res"] == [8, 9, 10]
        assert prod_cfg["global.valhalla_cache_schema_version"] == "cache_v1"
        for purged_k in (
            "global.transit_reference_date", "global.transit_reference_time", "global.gtfs_prune_polygon_wkt",
            "global.gtfs_min_stops_per_trip", "global.gtfs_calendar_patch_start_date",
            "global.gtfs_calendar_patch_end_date", "global.gtfs_base_dir",
        ):
            assert purged_k not in prod_cfg
        assert active_profile["gtfs_min_stops_per_trip"] == 2
