# tests/reg/valhalla/test_REG_VAL_05_toi_tightness_and_absent_kpis.py

from typing import Any, Dict, Tuple
import h3.api.basic_int as h3_int

from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.logic_compute_tt_matrix_res12 import ComputeTtMatrixRes12Processor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseValhallaTest


class TestRegVal05ToiTightnessAndAbsentKpis(BaseValhallaTest):
    """[REG-VAL-05] Verifies Stage 37/38 TOI tightness, sparse SEMI JOIN r11_parents, O(1) coverage probe and WARN vs FAIL qualification."""

    def test_REG_VAL_05_toi_tightness_and_absent_kpis(self) -> None:
        c12_toi = int(h3_int.latlng_to_cell(49.6830, 5.8160, 12))
        c12_halo = int(h3_int.latlng_to_cell(49.6832, 5.8162, 12))
        c12_iso = int(h3_int.latlng_to_cell(49.7000, 5.8500, 12))
        c12_tgt = int(h3_int.latlng_to_cell(49.6860, 5.8200, 12))
        c12_park = int(h3_int.latlng_to_cell(49.6880, 5.8220, 12))
        c11_toi, c10_toi, c9_shared, c8_shared = (int(h3_int.cell_to_parent(c12_toi, r)) for r in (11, 10, 9, 8))
        c11_halo, c10_halo, c9_halo = (int(h3_int.cell_to_parent(c12_halo, r)) for r in (11, 10, 9))
        c11_iso, c10_iso, c9_iso, c8_iso = (int(h3_int.cell_to_parent(c12_iso, r)) for r in (11, 10, 9, 8))
        c11_tgt = int(h3_int.cell_to_parent(c12_tgt, 11))
        c11_park = int(h3_int.cell_to_parent(c12_park, 11))
        assert c9_shared == c9_halo and c9_iso != c9_shared and c12_toi != c12_halo

        self.given_table(
            "mock_38t_idx",
            ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {
                    "magnet_id": f"'{hex(c12_toi)[2:]}'", "h3_res12": f"{c12_toi}::BIGINT", "h3_res11": f"{c11_toi}::BIGINT",
                    "h3_res10": f"{c10_toi}::BIGINT", "h3_res9": f"{c9_shared}::BIGINT", "h3_res8": f"{c8_shared}::BIGINT",
                    "anchor_res11_h3_res12": f"{c12_toi}::BIGINT", "anchor_res9_h3_res12": f"{c12_toi}::BIGINT",
                    "div_hash_id": "1::BIGINT", "segment_id": "'s1'", "road_class": "'residential'", "road_subclass": "'street'",
                    "geometry": "ST_Multi(ST_GeomFromText('POINT(4019000 2961000)'))::GEOMETRY('EPSG:3035')",
                },
                {
                    "magnet_id": f"'{hex(c12_halo)[2:]}'", "h3_res12": f"{c12_halo}::BIGINT", "h3_res11": f"{c11_halo}::BIGINT",
                    "h3_res10": f"{c10_halo}::BIGINT", "h3_res9": f"{c9_shared}::BIGINT", "h3_res8": f"{c8_shared}::BIGINT",
                    "anchor_res11_h3_res12": f"{c12_halo}::BIGINT", "anchor_res9_h3_res12": f"{c12_toi}::BIGINT",
                    "div_hash_id": "2::BIGINT", "segment_id": "'s2'", "road_class": "'residential'", "road_subclass": "'street'",
                    "geometry": "ST_Multi(ST_GeomFromText('POINT(4019050 2961050)'))::GEOMETRY('EPSG:3035')",
                },
                {
                    "magnet_id": f"'{hex(c12_iso)[2:]}'", "h3_res12": f"{c12_iso}::BIGINT", "h3_res11": f"{c11_iso}::BIGINT",
                    "h3_res10": f"{c10_iso}::BIGINT", "h3_res9": f"{c9_iso}::BIGINT", "h3_res8": f"{c8_iso}::BIGINT",
                    "anchor_res11_h3_res12": f"{c12_iso}::BIGINT", "anchor_res9_h3_res12": f"{c12_iso}::BIGINT",
                    "div_hash_id": "3::BIGINT", "segment_id": "'s3'", "road_class": "'residential'", "road_subclass": "'street'",
                    "geometry": "ST_Multi(ST_GeomFromText('POINT(4021000 2963000)'))::GEOMETRY('EPSG:3035')",
                },
            ],
        )
        self.given_table(
            "mock_38t_orig",
            ParquetContractValidator().get_contract("ov_origins_res11"),
            [
                {"origin_res11": f"{c11_toi}::BIGINT", "anchor_res12": f"{c12_toi}::BIGINT", "h3_res9": f"{c9_shared}::BIGINT", "h3_res8": f"{c8_shared}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "x_3812": "4019000.0", "y_3812": "2961000.0", "lon": "5.8160", "lat": "49.6830"},
                {"origin_res11": f"{c11_tgt}::BIGINT", "anchor_res12": f"{c12_tgt}::BIGINT", "h3_res9": f"{c9_shared}::BIGINT", "h3_res8": f"{c8_shared}::BIGINT", "road_class": "'primary'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "x_3812": "4019500.0", "y_3812": "2961500.0", "lon": "5.8200", "lat": "49.6860"},
                {"origin_res11": f"{c11_park}::BIGINT", "anchor_res12": f"{c12_park}::BIGINT", "h3_res9": f"{c9_shared}::BIGINT", "h3_res8": f"{c8_shared}::BIGINT", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "x_3812": "4019700.0", "y_3812": "2961700.0", "lon": "5.8220", "lat": "49.6880"},
            ],
        )
        self.given_table(
            "mock_38t_omap",
            ParquetContractValidator().get_contract("ov_origin_res12_to_res11_map"),
            [
                {"h3_res12": f"{c12_toi}::BIGINT", "origin_res11": f"{c11_toi}::BIGINT", "anchor_res12": f"{c12_toi}::BIGINT", "h3_res9": f"{c9_shared}::BIGINT", "h3_res8": f"{c8_shared}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
                {"h3_res12": f"{c12_iso}::BIGINT", "origin_res11": f"{c11_iso}::BIGINT", "anchor_res12": f"{c12_iso}::BIGINT", "h3_res9": f"{c9_iso}::BIGINT", "h3_res8": f"{c8_iso}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
            ],
        )
        self.given_table(
            "mock_38t_t0d",
            ParquetContractValidator.get_targets_0d_point_res11_contract(),
            [
                {"entity_id": "'stop_lu_rail_1'", "entity_role": "'TRANSIT_STOP'", "tuple_slug": "'stop_mobiliteit_lu__stop_rail'", "target_res11": f"{c11_tgt}::BIGINT", "target_res9": f"{c9_shared}::BIGINT", "target_res8": f"{c8_shared}::BIGINT", "x_3812": "4019500.0", "y_3812": "2961500.0", "lon": "5.8200", "lat": "49.6860"},
                {"entity_id": "'park_far_1'", "entity_role": "'LAND_USE'", "tuple_slug": "'lu_park__park'", "target_res11": f"{c11_park}::BIGINT", "target_res9": f"{c9_shared}::BIGINT", "target_res8": f"{c8_shared}::BIGINT", "x_3812": "4019700.0", "y_3812": "2961700.0", "lon": "5.8220", "lat": "49.6880"},
            ],
        )
        self.given_table(
            "mock_38t_edges",
            ParquetContractValidator.get_tt_edges_res12_contract(),
            [{"origin_res12": f"{c12_toi}::BIGINT", "target_res12": f"{c12_park}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "2400::SMALLINT", "network_dist_m": "3000"}],
        )
        self.given_table(
            "mock_38t_macro",
            ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(),
            [{"parent_res9": f"{c9_shared}::BIGINT", "target_res11": f"{c11_tgt}::BIGINT", "mode": "'auto'", "travel_time_sec": "120::INTEGER", "network_dist_m": "700"}],
        )
        self.given_table(
            "mock_38t_probes",
            ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(),
            [{"parent_res9": f"{c9_shared}::BIGINT", "hub_res11": f"{c11_toi}::BIGINT", "tt_transit_hub_s": "900::INTEGER", "tt_auto_hub_s": "600::INTEGER", "tc_vs_car_ratio": "1.5::DOUBLE", "d_auto_m": "5000"}],
        )

        self.config["global.metric_crs"] = "EPSG:3035"
        self.config["global.active_countries"] = ["*", "BE", "LU"]
        proc = ComputeTtMatrixRes12Processor(self.db, config=self.config)
        n_rows = proc._build_tt_matrix_res12(
            magnet_index_expr="mock_38t_idx",
            magnet_features_expr=None,
            hw_targets_expr=None,
            output_table_name="out_tt_toi_tight",
            origins_res11_expr="mock_38t_orig",
            origin_map_expr="mock_38t_omap",
            targets_0d_expr="mock_38t_t0d",
            macro_edges_expr="mock_38t_macro",
            probes_expr="mock_38t_probes",
            tt_edges_expr="mock_38t_edges",
        )
        assert n_rows == 2
        surviving = [int(r[0]) for r in self.db.execute("SELECT h3_res12 FROM out_tt_toi_tight ORDER BY h3_res12 ASC").fetchall()]
        assert surviving == sorted([c12_toi, c12_iso]) and c12_halo not in surviving
        assert self.db.execute(f"SELECT tt1_park_walk_s FROM out_tt_toi_tight WHERE h3_res12 = {c12_toi}").fetchone() == (2400,)
        assert self.db.execute(f"SELECT circuity_walk, gravity_food_walk, tt1_sncb_rail_auto_s FROM out_tt_toi_tight WHERE h3_res12 = {c12_iso}").fetchone() == (1.25, 0.0, None)
        assert proc._present_target_cat_keys is not None and "sncb_rail" in proc._present_target_cat_keys

        kpi_map: Dict[str, str] = {
            "tt1_bus_stop_walk_s": "stop_bus_any",
            "tt1_tram_stop_walk_s": "stop_tram_any",
            "tt1_metro_stop_walk_s": "stop_metro",
            "tt1_park_and_ride_auto_s": "park_and_ride",
        }
        present = {"stop_bus_any", "stop_tram_any"}
        row_ok: Tuple[Any, ...] = ("tt1_bus_stop_walk_s", "LEVEL_0_DISCRETE", "STRATUM_0_DISCRETE_POLE", "KTH_NEAREST_TT_S", "pedestrian", 0.0, 100.0, 60.0, 90.0, 120.0, 180.0, 240.0, 300.0, 420.0, 190.0)
        row_metro_null: Tuple[Any, ...] = ("tt1_metro_stop_walk_s", "LEVEL_0_DISCRETE", "STRATUM_0_DISCRETE_POLE", "KTH_NEAREST_TT_S", "pedestrian", 100.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        row_pr_null: Tuple[Any, ...] = ("tt1_park_and_ride_auto_s", "LEVEL_0_DISCRETE", "STRATUM_0_DISCRETE_POLE", "KTH_NEAREST_TT_S", "auto", 100.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        row_tram_null: Tuple[Any, ...] = ("tt1_tram_stop_walk_s", "LEVEL_0_DISCRETE", "STRATUM_0_DISCRETE_POLE", "KTH_NEAREST_TT_S", "pedestrian", 100.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

        rep_ok = proc.format_tt_kpis_ascii_report([row_ok], 0, 200, [], present_cat_keys=present, kpi_target_map=kpi_map)
        assert "| OK" in rep_ok and "dead_null_kpis=0 | absent_geo_kpis=0 (none)" in rep_ok

        rep_warn = proc.format_tt_kpis_ascii_report([row_ok, row_metro_null, row_pr_null], 0, 200, [], present_cat_keys=present, kpi_target_map=kpi_map)
        assert "| WARN" in rep_warn and "| FAIL" not in rep_warn
        assert "dead_null_kpis=0 | absent_geo_kpis=2 (tt1_metro_stop_walk_s, tt1_park_and_ride_auto_s)" in rep_warn

        rep_fail = proc.format_tt_kpis_ascii_report([row_ok, row_tram_null], 0, 200, [], present_cat_keys=present, kpi_target_map=kpi_map)
        assert "| FAIL" in rep_fail and "dead_null_kpis=1 | absent_geo_kpis=0 (none)" in rep_fail

        row_neg: Tuple[Any, ...] = ("tt1_bus_stop_walk_s", "LEVEL_0_DISCRETE", "STRATUM_0_DISCRETE_POLE", "KTH_NEAREST_TT_S", "pedestrian", 0.0, 100.0, -1.0, 90.0, 120.0, 180.0, 240.0, 300.0, 420.0, 190.0)
        rep_neg = proc.format_tt_kpis_ascii_report([row_neg], 0, 200, [], present_cat_keys=present, kpi_target_map=kpi_map)
        assert "| FAIL" in rep_neg and "neg_min_kpis=1" in rep_neg

        assert c11_halo != c11_toi and c11_halo != c11_iso
        self.given_table(
            "mock_37t_sparse",
            ParquetContractValidator.get_valhalla_edges_res11_cache_contract(),
            [
                {"origin_res11": f"{c11_toi}::BIGINT", "target_res11": f"{c11_park}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "2400::INTEGER", "network_dist_m": "3000"},
                {"origin_res11": f"{c11_iso}::BIGINT", "target_res11": f"{c11_park}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "600::INTEGER", "network_dist_m": "750"},
                {"origin_res11": f"{c11_toi}::BIGINT", "target_res11": f"{c11_tgt}::BIGINT", "mode": "'auto'", "travel_time_sec": "100::INTEGER", "network_dist_m": "600"},
                {"origin_res11": f"{c11_halo}::BIGINT", "target_res11": f"{c11_tgt}::BIGINT", "mode": "'auto'", "travel_time_sec": "90::INTEGER", "network_dist_m": "500"},
            ],
        )
        bp_dir_ok = self.tmp_path / "bp_audit_ok"
        bp_proc = BackpropTtEdgesRes12Processor(self.db, config=self.config)
        bp_reports = bp_proc.process_backprop_edges_res12(
            origins_res11_expr="mock_38t_orig",
            origin_map_expr="mock_38t_omap",
            targets_0d_expr="mock_38t_t0d",
            targets_1d_expr=None,
            targets_2d_s1_expr=None,
            targets_2d_sn_expr=None,
            sparse_edges_expr="mock_37t_sparse",
            macro_edges_expr="mock_38t_macro",
            out_edges_table="out_bp_toi_tight",
            reports_out_dir=bp_dir_ok,
        )
        assert len(bp_reports) == 1
        bp_origs = {int(r[0]) for r in self.db.execute("SELECT DISTINCT origin_res12 FROM out_bp_toi_tight").fetchall()}
        assert bp_origs == {c12_toi, c12_iso} and c12_halo not in bp_origs
        assert self.db.execute(
            f"SELECT travel_time_sec FROM out_bp_toi_tight WHERE origin_res12 = {c12_toi} AND target_res12 = {c12_park} AND mode = 'pedestrian'"
        ).fetchone() == (2400,)
        bp_auto_r11 = self.db.execute(
            f"SELECT edges_res11, uniq_origins_res12 FROM read_parquet('{(bp_dir_ok / 'reports' / 'audit_backprop_res12.parquet').as_posix()}') WHERE mode = 'auto'"
        ).fetchone()
        assert bp_auto_r11 == (1, 1)
        rep_bp_ok = bp_reports[0].read_text(encoding="utf-8")
        assert "canonical_origins_res12=2" in rep_bp_ok and "out_of_map_origins_by_mode=(none)" in rep_bp_ok
        assert "missing_origins_by_mode=(auto:1)" in rep_bp_ok and "auto=-1" not in rep_bp_ok and "| OK" in rep_bp_ok

        self.given_table(
            "mock_37t_overflow",
            ParquetContractValidator.get_tt_edges_res12_contract(),
            [
                {"origin_res12": f"{c12_toi}::BIGINT", "target_res12": f"{c12_tgt}::BIGINT", "mode": "'auto'", "travel_time_sec": "100::SMALLINT", "network_dist_m": "600"},
                {"origin_res12": f"{c12_halo}::BIGINT", "target_res12": f"{c12_tgt}::BIGINT", "mode": "'auto'", "travel_time_sec": "110::SMALLINT", "network_dist_m": "650"},
            ],
        )
        bp_proc.presorted_chunks_dir = None
        _, rep_bp_fail_path = bp_proc.generate_backprop_res12_audit_report(
            self.tmp_path / "bp_audit_fail", "mock_37t_overflow", origin_map_expr="mock_38t_omap"
        )
        rep_bp_fail = rep_bp_fail_path.read_text(encoding="utf-8")
        assert "out_of_map_origins_by_mode=(auto:+1)" in rep_bp_fail and "| FAIL" in rep_bp_fail
        bp_proc.cleanup()
