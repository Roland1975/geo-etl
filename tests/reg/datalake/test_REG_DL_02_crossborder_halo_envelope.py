# tests/reg/datalake/test_REG_DL_02_crossborder_halo_envelope.py

import csv
from pathlib import Path
from unittest.mock import patch
import h3

from core.logic_build_division_store import DivisionStoreProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.logic_overture_fetch_raw import OvertureFetchRawLogic
from core.logic_prep_origins_res11 import PrepOriginsRes11Processor
from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_geometry import compute_halo_bbox
from tests.base_test import BaseGeoETLTest


class TestRegDl02CrossborderHaloEnvelope(BaseGeoETLTest):
    """[REG-DL-02] Validates TOI + halo_buffer_km double envelope (fetch & Stages 00-31), dynamic central_hub, and SNCB/STIB neutralization."""

    def test_REG_DL_02_crossborder_halo_envelope(self) -> None:
        # 1. overture_fetch_raw BBOX resolution: halo expansion (+15 km), exact 0 km, and wider dataset preservation
        cfg_arlon = dict(self.config)
        cfg_arlon["global.active_toi"] = "arlon_luxembourg"
        cfg_arlon["global.halo_buffer_km"] = 15.0
        cfg_arlon["overture_fetch_raw.candidate_dataset"] = "arlon_luxembourg"
        p_arlon = OvertureFetchRawLogic(self.db, config=cfg_arlon)._resolve_fetch_params()
        assert p_arlon["bbox"] == compute_halo_bbox(cfg_arlon["global.toi_arlon_luxembourg"], 15.0)

        cfg_uccle = dict(self.config)
        cfg_uccle["global.active_toi"] = "uccle_churchill"
        cfg_uccle["global.halo_buffer_km"] = 0.0
        cfg_uccle["overture_fetch_raw.candidate_dataset"] = "uccle_churchill"
        p_uccle = OvertureFetchRawLogic(self.db, config=cfg_uccle)._resolve_fetch_params()
        assert p_uccle["bbox"] == [float(v) for v in cfg_uccle["global.toi_uccle_churchill"]]

        cfg_wide = dict(self.config)
        cfg_wide["global.active_toi"] = "arlon_luxembourg"
        cfg_wide["global.halo_buffer_km"] = 15.0
        cfg_wide["overture_fetch_raw.candidate_dataset"] = "belgium"
        p_wide = OvertureFetchRawLogic(self.db, config=cfg_wide)._resolve_fetch_params()
        assert p_wide["bbox"] == [float(v) for v in cfg_wide["global.toi_belgium"]]

        # 2. Double envelope TOI + 10.0 km across Stages 00, 10, 15, 30 & 31
        toi_strict = [5.75, 49.60, 5.90, 49.72]
        lon_in, lat_in = 5.82, 49.66
        lon_halo, lat_halo = 5.97, 49.66  # ~5 km east of TOI strict, inside +10 km halo
        cfg_halo = dict(self.config)
        cfg_halo["global.toi"] = toi_strict
        cfg_halo["global.halo_buffer_km"] = 10.0
        cfg_halo["global.metric_crs"] = "EPSG:3035"
        cfg_halo["global.default_country_iso2"] = "BE"
        cfg_halo["global.default_region_scope"] = "BE-WAL"
        cfg_halo["global.active_countries"] = ["*", "BE", "LU"]

        validator = ParquetContractValidator(metric_crs="EPSG:3035")
        ingest_contracts = {
            f"{c['theme']}_{c['type']}": c
            for c in ParquetContractValidator._load_yaml()["contracts"]
            if c.get("executor") == "exec_ingest_overture_transit"
        }
        place_ctr = ingest_contracts["places_place"]
        raw_places = self.given_parquet(
            "raw_places_halo",
            {"id": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')", "theme": "VARCHAR", "type": "VARCHAR", "version": "INTEGER",
             "names": "STRUCT(primary VARCHAR)", "categories": "STRUCT(primary VARCHAR, alternate VARCHAR[])", "confidence": "DOUBLE"},
            [
                {"id": "'p_in'", "geometry": f"ST_Point({lon_in}, {lat_in})::GEOMETRY('OGC:CRS84')", "theme": "'places'", "type": "'place'", "version": 1,
                 "names": "{'primary': 'Shop In'}", "categories": "{'primary': 'bakery', 'alternate': []::VARCHAR[]}", "confidence": 0.9},
                {"id": "'p_halo'", "geometry": f"ST_Point({lon_halo}, {lat_halo})::GEOMETRY('OGC:CRS84')", "theme": "'places'", "type": "'place'", "version": 1,
                 "names": "{'primary': 'Shop Halo'}", "categories": "{'primary': 'bakery', 'alternate': []::VARCHAR[]}", "confidence": 0.9},
            ],
        )
        out_places_00 = self.tmp_path / "places_00.parquet"
        cnt_00 = SemanticMappingProcessor(self.db, config=cfg_halo).process_raw_download(raw_places, out_places_00, place_ctr)
        assert cnt_00 == 2

        proc_10 = SpatialIndexingProcessor(self.db, toi_bbox=toi_strict, config=cfg_halo)
        proc_10.process_feature(f"read_parquet('{out_places_00.as_posix()}')", "out_places_10", "places", "place")
        assert self.db.execute("SELECT COUNT(*) FROM out_places_10 WHERE id IN ('p_in', 'p_halo')").fetchone() == (2,)

        div_area_cols = validator.get_contract("exec_ingest_overture_transit", "divisions", "division_area")
        self.given_table("in_div_areas_halo", div_area_cols, [
            {"id": "'div_halo_l4'", "geometry": f"ST_Multi(ST_Buffer(ST_Point({lon_halo}, {lat_halo}), 0.01))::GEOMETRY('OGC:CRS84')",
             "theme": "'divisions'", "type": "'division_area'", "misc": "{'division_id': 'div_halo_l4', 'subtype': 'locality', 'admin_level': 8, 'country': 'BE', 'region': 'BE-WAL', 'name': 'HaloTown', 'name_fr': 'HaloTown', 'name_nl': 'HaloTown', 'is_land': true, 'class': 'land'}"},
        ])
        proc_15 = DivisionStoreProcessor(self.db, toi_bbox=toi_strict, config=cfg_halo)
        lvl_tbls = {lvl: f"out_div_l{lvl}" for lvl in range(1, 6)}
        proc_15.process_divisions(None, "in_div_areas_halo", lvl_tbls, "out_div_bridge_halo")
        assert self.db.execute("SELECT COUNT(*) FROM out_div_l4 WHERE division_id = 'div_halo_l4'").fetchone() == (1,)

        c12_in = h3.str_to_int(h3.latlng_to_cell(lat_in, lon_in, 12))
        c11_in = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 11))
        c12_halo = h3.str_to_int(h3.latlng_to_cell(lat_halo, lon_halo, 12))
        c11_halo = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_halo), 11))
        mag_ctr = ParquetContractValidator.get_road_magnets_res12_contract(metric_crs="EPSG:3035")
        self.given_table("in_mags_halo", mag_ctr, [
            {"h3_res12": c12_in, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 8)),
             "segment_id": "'seg_in'", "road_class": "'residential'", "geometry": f"ST_Transform(ST_Point({lon_in}, {lat_in}), 'OGC:CRS84', 'EPSG:3035', true)::GEOMETRY('EPSG:3035')"},
            {"h3_res12": c12_halo, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_halo), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_halo), 8)),
             "segment_id": "'seg_halo'", "road_class": "'residential'", "geometry": f"ST_Transform(ST_Point({lon_halo}, {lat_halo}), 'OGC:CRS84', 'EPSG:3035', true)::GEOMETRY('EPSG:3035')"},
        ])
        PrepOriginsRes11Processor(self.db, config=cfg_halo).process_origins_res11(None, "in_mags_halo", "out_orig_halo", "out_map_halo")
        assert self.db.execute("SELECT list(origin_res11) FROM out_orig_halo").fetchone() == ([c11_in],)
        assert self.db.execute("SELECT list(h3_res12) FROM out_map_halo").fetchone() == ([c12_in],)

        feat_ctr = ParquetContractValidator.get_super_magnet_features_contract()
        self.given_table("in_feat_halo", feat_ctr, [
            {"entity_id": "'poi_in'", "entity_role": "'TRANSIT_STOP'", "tuple_slug": "'stop_sncb__stop_rail'", "primary_cat": "'SNCB'", "secondary_cat": "'stop_rail'", "h3_res12": c12_in, "h3_res11": c11_in, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 9)), "dist_facade_m": 2.0, "name_fr": "'Gare In'", "name_nl": "'Station In'"},
            {"entity_id": "'poi_halo'", "entity_role": "'TRANSIT_STOP'", "tuple_slug": "'stop_sncb__stop_rail'", "primary_cat": "'SNCB'", "secondary_cat": "'stop_rail'", "h3_res12": c12_halo, "h3_res11": c11_halo, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_halo), 9)), "dist_facade_m": 2.0, "name_fr": "'Gare Halo'", "name_nl": "'Station Halo'"},
        ])
        PrepTargets0dPointProcessor(self.db, config=cfg_halo).process_targets_0d_point("in_feat_halo", "out_orig_halo", "out_map_halo", "out_t0d_halo")
        t0d_rows = dict(self.db.execute("SELECT entity_id, is_colocated_origin_res11 FROM out_t0d_halo").fetchall())
        assert t0d_rows == {"poi_in": True, "poi_halo": False}

        cfg_zero = dict(cfg_halo)
        cfg_zero["global.halo_buffer_km"] = 0.0
        self.db.execute("DROP VIEW IF EXISTS tmp_empty_road_topo")
        PrepOriginsRes11Processor(self.db, config=cfg_zero).process_origins_res11(None, "in_mags_halo", "out_orig_zero", "out_map_zero")
        assert self.db.execute("SELECT COUNT(*) FROM out_orig_zero").fetchone() == (2,)

        # 3. Dynamic central_hub_lat/lon in Stage 36 (arlon_luxembourg vs unknown active_toi INI fallback)
        for toi_slug, exp_lat, exp_lon in (("arlon_luxembourg", 49.6116, 6.1319), ("custom_unknown_toi", 50.8456, 4.3571)):
            for v in ("tmp_empty_36_t0d", "tmp_empty_36_t1d", "tmp_empty_36_t2d_s1", "tmp_empty_36_t2d_sn", "v_macro_valhalla_raw"):
                self.db.execute(f"DROP VIEW IF EXISTS {v}")
            cfg_m = dict(cfg_halo)
            cfg_m["global.active_toi"] = toi_slug
            cfg_m["probe_regional_macro_routes.use_valhalla_cache"] = False
            cfg_m["probe_regional_macro_routes.export_ascii_reports"] = False
            with patch.object(ProbeRegionalMacroRoutesProcessor, "_call_valhalla_macro_batch", return_value=[]), \
                 patch.object(ProbeRegionalMacroRoutesProcessor, "_probe_single_parent_route", return_value=None) as mock_probe:
                ProbeRegionalMacroRoutesProcessor(self.db, config=cfg_m).process_regional_macro_routes(
                    "out_orig_halo", None, None, None, None, "out_macro_e", "out_macro_p"
                )
            assert mock_probe.call_count == 1
            assert (mock_probe.call_args.args[3], mock_probe.call_args.args[4]) == (exp_lat, exp_lon)

        # 4. Neutralization of 08_transit_route.yaml (SNCB bus vs CFL 104/108 rail) & facade_snapping_cfg.csv (UNKNOWN)
        route_ctr = ingest_contracts["transit_route"]
        raw_routes = self.given_parquet(
            "raw_routes_neutral",
            {"id": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')", "theme": "VARCHAR", "type": "VARCHAR", "version": "INTEGER",
             "misc": "STRUCT(operator VARCHAR, route_short_name VARCHAR, route_long_name VARCHAR, route_type VARCHAR)"},
            [
                {"id": "'r_sncb_bus'", "geometry": f"ST_GeomFromText('LINESTRING({lon_in} {lat_in}, {lon_in + 0.005} {lat_in})')::GEOMETRY('OGC:CRS84')",
                 "theme": "'transit'", "type": "'route'", "version": 1, "misc": "{'operator': 'SNCB', 'route_short_name': 'B1', 'route_long_name': 'Replacement Bus', 'route_type': '3'}"},
                {"id": "'r_cfl_104'", "geometry": f"ST_GeomFromText('LINESTRING({lon_in} {lat_in}, {lon_in + 0.005} {lat_in})')::GEOMETRY('OGC:CRS84')",
                 "theme": "'transit'", "type": "'route'", "version": 1, "misc": "{'operator': 'CFL', 'route_short_name': 'RE10', 'route_long_name': 'Luxembourg Rail', 'route_type': '104'}"},
                {"id": "'r_cfl_108'", "geometry": f"ST_GeomFromText('LINESTRING({lon_in} {lat_in}, {lon_in + 0.005} {lat_in})')::GEOMETRY('OGC:CRS84')",
                 "theme": "'transit'", "type": "'route'", "version": 1, "misc": "{'operator': 'CFL', 'route_short_name': 'RB', 'route_long_name': 'Rail Shuttle', 'route_type': '108'}"},
            ],
        )
        out_routes_00 = self.tmp_path / "routes_00.parquet"
        SemanticMappingProcessor(self.db, config=cfg_halo).process_raw_download(raw_routes, out_routes_00, route_ctr)
        rt_map = dict(self.db.execute(f"SELECT id, misc.route_type FROM read_parquet('{out_routes_00.as_posix()}')").fetchall())
        assert rt_map == {"r_sncb_bus": "route_bus", "r_cfl_104": "route_rail", "r_cfl_108": "route_rail"}

        csv_lines = [ln for ln in Path("config/csv/facade_snapping_cfg.csv").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        stop_rows = [r for r in csv.DictReader(csv_lines) if r["entity_role"] == "TRANSIT_STOP" and r["country_iso2"] == "*"]
        assert len(stop_rows) == 1 and stop_rows[0]["default_operator_fallback"] == "UNKNOWN"
