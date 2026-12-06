# tests/reg/valhalla/test_REG_VAL_06_slug_prefix_and_macro_fallback.py

from pathlib import Path
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int
import pytest

from core.logic_infra_build_routing_pillars import InfraBuildRoutingPillarsProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_v3_layout import (
    format_h3_res6_v3_partition_filename,
    resolve_valhalla_v3_cache_paths,
)
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_backprop_tt_edges_res12 import run as run_backprop_tt_edges_res12
from executors.exec_compute_tt_matrix_res12 import run as run_compute_tt_matrix_res12
from executors.exec_prep_targets_0d_point import run as run_prep_targets_0d_point
from tests.base_test import BaseValhallaTest
from tools.build_transit_baseline import check_valhalla_multimodal_health


class TestRegVal06SlugPrefixAndMacroFallback(BaseValhallaTest):
    """[REG-VAL-06] Validates Zero-HTTP Stage 37-38 parking immunity, GTFS health guard & Stage 50 probe ratio clamping."""

    @patch("requests.Session.post")
    def test_REG_VAL_06_axis_dedup_macro_400_fallback_and_parking_exclusion(self, mock_post: MagicMock) -> None:
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        ov_root = self.tmp_path / "ov_v06"
        self.config["global.overture_base_dir"] = ov_root.as_posix()
        self.config["ingest_overture_transit.overture_release"] = "2026-11-18.0"
        self.config["ingest_overture_transit.overture_source_dataset"] = "brussels"
        ov_morph = ov_root / "2026-11-18.0" / "brussels" / "derived" / "morphology"
        ov_rt = ov_root / "2026-11-18.0" / "brussels" / "derived" / "routing"
        run_dir = self.tmp_path / "data" / "runs" / "ISO_VAL06_TEST"
        rm_dir, snap_dir, nuis_dir = [get_stage_run_dir(self.config, run_dir, s) for s in ("build_road_magnets_res12", "snap_facade_entities_res12", "compute_local_nuisances_res12")]
        daas_dir, gtfs_dir, pyr_dir = [get_stage_run_dir(self.config, run_dir, s) for s in ("build_daas_index_res12", "enrich_gtfs_layer_res12", "build_pyramid_poles_nms")]
        for d in (ov_morph, ov_rt, rm_dir, snap_dir, nuis_dir, daas_dir, gtfs_dir, pyr_dir):
            d.mkdir(parents=True, exist_ok=True)

        c12_a, c12_b = sorted((int(h3_int.latlng_to_cell(50.8120, 4.3550, 12)), int(h3_int.latlng_to_cell(50.8135, 4.3580, 12))))
        c11_a, c11_b = int(h3_int.cell_to_parent(c12_a, 11)), int(h3_int.cell_to_parent(c12_b, 11))
        c9, c8, c6 = int(h3_int.cell_to_parent(c12_a, 9)), int(h3_int.cell_to_parent(c12_a, 8)), int(h3_int.cell_to_parent(c12_a, 6))
        tile_hex = f"{c6:x}"
        self.config["global.pinned_res6_scope"] = tile_hex

        v3 = ParquetContractValidator(metric_crs="EPSG:3035")
        self.given_table("mock_v06_orig", v3.get_contract("ov_origins_res11"), [
            {"origin_res11": f"{c11_a}::BIGINT", "anchor_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "h3_res6": f"{c6}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "x_3812": "3924000.0", "y_3812": "3093000.0", "lon": "4.3550", "lat": "50.8120"},
            {"origin_res11": f"{c11_b}::BIGINT", "anchor_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "h3_res6": f"{c6}::BIGINT", "road_class": "'secondary'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "x_3812": "3924040.0", "y_3812": "3093030.0", "lon": "4.3580", "lat": "50.8135"},
        ])
        self.db.execute(f"COPY mock_v06_orig TO '{(ov_rt / 'ov_origins_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table("mock_v06_map", v3.get_contract("ov_origin_res12_to_res11_map"), [
            {"h3_res12": f"{c12_a}::BIGINT", "origin_res11": f"{c11_a}::BIGINT", "anchor_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "h3_res6": f"{c6}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
            {"h3_res12": f"{c12_b}::BIGINT", "origin_res11": f"{c11_b}::BIGINT", "anchor_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "h3_res6": f"{c6}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
        ])
        self.db.execute(f"COPY mock_v06_map TO '{(ov_rt / 'ov_origin_res12_to_res11_map.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table("mock_v06_t1d", v3.get_contract("ov_targets_1d_line_res11"), [
            {"entity_id": "'mw_axis_e19'", "tuple_slug": "'highway_motorway_axis'", "entry_strategy": "'TRUE_INTERSECTION_RES11'", "target_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "x_3812": "3924005.0", "y_3812": "3093005.0", "lon": "4.3551", "lat": "50.8121", "walk_s_m": "'0:0'", "bike_s_m": "'0:0'", "tc_s_m": "'0:0'", "auto_s_m": "'900:8000'"},
        ])
        self.db.execute(f"COPY mock_v06_t1d TO '{(ov_rt / 'ov_targets_1d_line_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        assert "QUALIFY row_number()" in Path("core/sql/overture_build_routing_targets/01_ov_origins_and_targets_0d_1d.sql").read_text(encoding="utf-8")

        self.given_table(
            "mock_v06_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'proxi_1'", "entity_role": "'POI'", "primary_cat": "'parking'", "secondary_cat": "'parking'", "tuple_slug": "'poi_parking__parking'", "name_fr": "'Proxiparking'", "magnet_id": f"'{hex(c12_a)[2:]}'", "magnet_ids": f"['{hex(c12_a)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'real_park_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "name_fr": "'Parc de Wolvendael'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'tram_stop_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_tram'", "tuple_slug": "'stop_stib__stop_tram'", "name_fr": "'Churchill'", "magnet_id": f"'{hex(c12_a)[2:]}'", "magnet_ids": f"['{hex(c12_a)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'tram_stop_2'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_tram'", "tuple_slug": "'stop_stib__stop_tram'", "name_fr": "'Wolvendael'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
            ],
        )
        self.db.execute(f"COPY mock_v06_feat TO '{(snap_dir / 'super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_v06_feat TO '{(ov_morph / 'ov_super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_v06_poles",
            ParquetContractValidator.get_elected_nms_poles_res11_contract(),
            [{
                "pole_id": f"'nms_n3_urban_core_hub__{c9}'", "pole_stratum_slug": "'nms_n3_urban_core_hub'",
                "routing_stratum": "'STRATUM_3_CATCHMENT_R9'", "level_id": "'LEVEL_3_RES9_RING3'",
                "h3_res": "9::SMALLINT", "pole_h3_cell": f"{c9}::BIGINT", "selection_regime": "'URBAN_ABS'",
                "target_res11": f"{c11_b}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT",
                "x_3812": "3924040.0", "y_3812": "3093030.0", "lon": "4.3580", "lat": "50.8135",
            }],
        )
        self.db.execute(f"COPY mock_v06_poles TO '{(pyr_dir / 'elected_nms_poles_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.config["prep_targets_0d_point.enable_sovereign_hygiene_filter"] = False
        run_prep_targets_0d_point(
            self.config, run_dir, "prep_targets_0d_point",
            {"enrich_gtfs_layer_res12": gtfs_dir, "build_pyramid_poles_nms": pyr_dir},
        )
        t0d_dir = get_stage_run_dir(self.config, run_dir, "prep_targets_0d_point")

        v3p = resolve_valhalla_v3_cache_paths(self.config)
        for dk in ("edges_res11_dir", "macro_edges_res9_dir", "transit_probes_res9_dir"):
            Path(v3p[dk]).mkdir(parents=True, exist_ok=True)
        p_sp = self.given_parquet(
            "v06_sp_v3", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(),
            [
                {"origin_res11": c11_a, "target_res11": c11_b, "mode": "'pedestrian'", "travel_time_sec": 240, "network_dist_m": 320},
                {"origin_res11": c11_a, "target_res11": c11_b, "mode": "'auto'", "travel_time_sec": 240, "network_dist_m": 320},
                {"origin_res11": c11_b, "target_res11": c11_a, "mode": "'pedestrian'", "travel_time_sec": 240, "network_dist_m": 320},
            ],
            filename="v06_sp_v3.parquet",
        )
        p_mc = self.given_parquet(
            "v06_mc_v3", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(),
            [{"parent_res9": c9, "target_res11": c11_b, "mode": "'auto'", "travel_time_sec": 240, "network_dist_m": 320}],
            filename="v06_mc_v3.parquet",
        )
        p_pr = self.given_parquet(
            "v06_pr_v3", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(),
            [{"parent_res9": c9, "hub_res11": c11_b, "tt_transit_hub_s": 1000, "tt_auto_hub_s": 540, "tc_vs_car_ratio": 1.85, "d_auto_m": 5400}],
            filename="v06_pr_v3.parquet",
        )
        (Path(v3p["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "edges_res11", str(v3p["osm_graph_hash"]))).write_bytes(p_sp.read_bytes())
        (Path(v3p["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "macro_edges_res9", str(v3p["osm_graph_hash"]))).write_bytes(p_mc.read_bytes())
        (Path(v3p["transit_probes_res9_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "transit_probes_res9", str(v3p["gtfs_bundle_hash"]))).write_bytes(p_pr.read_bytes())

        mock_post.side_effect = AssertionError("0 HTTP allowed in ISO Stages 37-38")
        deps_routing = {"prep_targets_0d_point": t0d_dir}
        run_backprop_tt_edges_res12(self.config, run_dir, "backprop_tt_edges_res12", deps_routing)
        bp_dir = get_stage_run_dir(self.config, run_dir, "backprop_tt_edges_res12")

        pt_a = "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"
        pt_b = "ST_Multi(ST_GeomFromText('POINT(3924040 3093030)'))::GEOMETRY('EPSG:3035')"
        self.given_table(
            "mock_v06_idx",
            ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {"magnet_id": f"'{hex(c12_a)[2:]}'", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res11_h3_res12": f"{c12_a}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "street_fr": "'Avenue Brugmann'", "road_class": "'residential'", "dist_park_perim_m": "10.0", "geometry": pt_a},
                {"magnet_id": f"'{hex(c12_b)[2:]}'", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res11_h3_res12": f"{c12_b}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "street_fr": "'Rue B'", "road_class": "'secondary'", "dist_park_perim_m": "10.0", "geometry": pt_b},
            ],
        )
        self.db.execute(f"COPY mock_v06_idx TO '{(daas_dir / 'super_magnet_index.parquet').as_posix()}' (FORMAT PARQUET)")

        run_compute_tt_matrix_res12(
            self.config, run_dir, "compute_tt_matrix_res12",
            {**deps_routing, "build_road_magnets_res12": rm_dir, "snap_facade_entities_res12": snap_dir, "compute_local_nuisances_res12": nuis_dir, "build_daas_index_res12": daas_dir, "backprop_tt_edges_res12": bp_dir},
        )
        tt_dir = get_stage_run_dir(self.config, run_dir, "compute_tt_matrix_res12")
        tt_row = self.db.execute(f"SELECT tt1_park_walk_s FROM read_parquet('{(tt_dir / 'res12_tt_matrix.parquet').as_posix()}') WHERE h3_res12 = {c12_a}").fetchone()
        assert tt_row == (240,) and mock_post.call_count == 0
        rep_38 = (tt_dir / "reports" / "01_report_centrality_kpis_and_barrier_anomalies.txt").read_text(encoding="utf-8")
        assert "Proxiparking" not in rep_38

        mock_pbf = self.tmp_path / "belgium.osm.pbf"
        mock_pbf.write_bytes(b"pbf")
        mock_gtfs = self.tmp_path / "gtfs"
        mock_gtfs.mkdir(parents=True, exist_ok=True)
        self.config["global.gtfs_root_dir"] = mock_gtfs.as_posix()
        mock_post.side_effect = None
        with pytest.raises(RuntimeError, match=r"\[REG-VAL-06\].*\[GLOBAL-ARC-27\]"):
            check_valhalla_multimodal_health(self.config, osm_pbf_path=mock_pbf)
        r_avail_ok = MagicMock(status_code=200)
        r_avail_ok.json.return_value = [{"istransit": True}]
        r_route_ok = MagicMock(status_code=200)
        r_route_ok.json.return_value = {"trip": {"summary": {"time": 420, "length": 3.5}}}
        mock_post.side_effect = [r_avail_ok, r_route_ok, r_avail_ok, r_route_ok]
        health_res = check_valhalla_multimodal_health(self.config, osm_pbf_path=mock_pbf)
        assert health_res["prereqs_ok"] is True and len(health_res["endpoints"]) == 2
        mock_post.side_effect = [r_avail_ok, MagicMock(status_code=400, text="unconnected")]
        with pytest.raises(RuntimeError, match=r"\[REG-VAL-06\].*\[GLOBAL-ARC-27\]"):
            check_valhalla_multimodal_health(self.config, osm_pbf_path=mock_pbf)

        # Verify Stage 50 Pass 4 03_transit_probes_iso60.sql clamps tt_transit_hub_s <= 50x * tt_auto_hub_s and <= max_stored_tt_sec
        sql_p4 = Path("core/sql/infra_build_routing_pillars/03_transit_probes_iso60.sql").read_text(encoding="utf-8")
        assert "CAST(tt_auto_hub_s AS INTEGER) * 50" in sql_p4
        finalize_sql = sql_p4.split("-- [PROBES_FINALIZE_START]", 1)[1]
        proc50 = InfraBuildRoutingPillarsProcessor(self.db, config=self.config)
        try:
            proc50.load_cfg_csv_to_temp_table("global.gtfs_route_types_cfg_csv", "tmp_cfg_gtfs_route_types_36")
            self.given_table("tmp_v06_t0d_tr", ParquetContractValidator.get_targets_0d_point_res11_contract(), [])
            self.given_table("tmp_infra_probe_parents", {"parent_res9": "BIGINT", "block_res8": "BIGINT", "origin_res11": "BIGINT", "is_auto_routable": "BOOLEAN", "n_child_res12": "SMALLINT", "x_3812": "DOUBLE", "y_3812": "DOUBLE", "lon": "DOUBLE", "lat": "DOUBLE"}, [{"parent_res9": c9, "block_res8": c8, "origin_res11": c11_a, "is_auto_routable": True, "n_child_res12": 1, "x_3812": 3924000.0, "y_3812": 3093000.0, "lon": 4.355, "lat": 50.812}])
            self.given_table("tmp_infra_probe_reps", {"parent_res9": "BIGINT", "block_res8": "BIGINT", "is_auto_routable": "BOOLEAN", "n_child_res12": "SMALLINT", "x_3812": "DOUBLE", "y_3812": "DOUBLE", "lon": "DOUBLE", "lat": "DOUBLE"}, [{"parent_res9": c9, "block_res8": c8, "is_auto_routable": True, "n_child_res12": 1, "x_3812": 3924000.0, "y_3812": 3093000.0, "lon": 4.355, "lat": 50.812}])
            self.given_table("tmp_infra_probe_plan", {"parent_res9": "BIGINT", "block_res8": "BIGINT", "lon": "DOUBLE", "lat": "DOUBLE", "hub_res11": "BIGINT", "hub_res9": "BIGINT", "hub_lon": "DOUBLE", "hub_lat": "DOUBLE", "macro_tt_auto_s": "INTEGER", "macro_d_auto_m": "INTEGER", "hub_in_iso_tc60": "BOOLEAN"}, [{"parent_res9": c9, "block_res8": c8, "lon": 4.355, "lat": 50.812, "hub_res11": c11_b, "hub_res9": c9, "hub_lon": 4.358, "hub_lat": 50.8135, "macro_tt_auto_s": 200, "macro_d_auto_m": 2000, "hub_in_iso_tc60": True}])
            self.given_table("tmp_infra_probe_http_res", {"parent_res9": "BIGINT", "hub_res11": "BIGINT", "http_tc_s": "INTEGER", "http_auto_s": "INTEGER", "http_d_auto_m": "INTEGER"}, [{"parent_res9": c9, "hub_res11": c11_b, "http_tc_s": 12000, "http_auto_s": 200, "http_d_auto_m": 2000}])
            self.db.execute(proc50.render_sql(finalize_sql, out_targets_0d_table="tmp_v06_t0d_tr", stop_access_grid_m=3000.0, offset_walk_mps=1.33, offset_auto_mps=9.70, max_stored_tt_sec=15000, probe_fallback_tt_sec=900, transit_fallback_walk_sec=300.0, transit_wait_penalty_sec=180.0, transit_tram_rail_speed_mps=6.5, transit_bus_speed_mps=4.8))
            assert self.db.execute("SELECT tt_transit_hub_s, tt_auto_hub_s, tc_vs_car_ratio FROM tmp_infra_wave_probes_final").fetchone() == (10000, 200, 50.0)
        finally:
            proc50.cleanup()
