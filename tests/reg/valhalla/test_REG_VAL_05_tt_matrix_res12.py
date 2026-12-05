# tests/reg/valhalla/test_REG_VAL_05_tt_matrix_res12.py

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
import h3
import pyarrow.parquet as pq

from core.base_processor import BaseProcessor
from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.mixins.backprop_tt_edges_res12 import BackpropRes12AuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_backprop_tt_edges_res12 import run as run_backprop_tt_edges_res12
from executors.exec_build_pyramid_poles_nms import run as run_build_pyramid_poles_nms
from executors.exec_compute_tt_matrix_res12 import run as run_compute_tt_matrix_res12
from executors.mixins.base_executor import ExportAndAuditMixin
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal05TtMatrixRes12(ValhallaSuiteMixin, BaseValhallaTest):
    """[REG-VAL-05], [REG-VAL-08], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-44], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Stages 25, 30..38 (memory + disk + INFRA/OVERTURE v3 direct-read)."""

    @patch("requests.Session.post")
    def test_REG_VAL_05_hierarchical_res12_tt_matrix_computation(self, mock_post: MagicMock) -> None:
        self.config["global.export_parquet"], self.config["global.metric_crs"] = True, "EPSG:3035"
        run_dir = self.tmp_path / "data" / "runs" / "ISO_TT_RES12_TEST"
        rm_dir, snap_dir, nuis_dir, daas_dir = (get_stage_run_dir(self.config, run_dir, s) for s in ("build_road_magnets_res12", "snap_facade_entities_res12", "compute_local_nuisances_res12", "build_daas_index_res12"))
        for d in (rm_dir, snap_dir, nuis_dir, daas_dir): d.mkdir(parents=True, exist_ok=True)

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        c12_a, c12_b = sorted(r if isinstance(r, int) else int(r, 16) for r in (lat_fn(50.8120, 4.3550, 12), lat_fn(50.8124, 4.3556, 12)))
        c11_a, c10_a, c9, c8, c6 = (r if isinstance(r, int) else int(r, 16) for r in (parent_fn(hex(c12_a)[2:], res) for res in (11, 10, 9, 8, 6)))
        pt_a, pt_b = "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')", "ST_Multi(ST_GeomFromText('POINT(3924010 3093000)'))::GEOMETRY('EPSG:3035')"

        self.given_table(
            "mock_mag_idx", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {"magnet_id": f"'{hex(c12_a)[2:]}'", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res10": f"{c10_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res11_h3_res12": f"{c12_a}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "street_fr": "'Rue A'", "road_class": "'residential'", "dist_motorway_track_m": "1200.0", "dist_primary_track_m": "300.0", "dist_park_perim_m": "20.0", "dist_campus_perim_m": "40.0", "geometry": pt_a},
                {"magnet_id": f"'{hex(c12_b)[2:]}'", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res10": f"{c10_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res11_h3_res12": f"{c12_a}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "street_fr": "'Rue B'", "road_class": "'secondary'", "dist_motorway_track_m": "1100.0", "dist_primary_track_m": "250.0", "dist_park_perim_m": "25.0", "dist_campus_perim_m": "50.0", "geometry": pt_b},
            ],
        )
        self.db.execute(f"COPY mock_mag_idx TO '{(daas_dir / 'super_magnet_index.parquet').as_posix()}' (FORMAT PARQUET)")
        self.verify_prep_stages_30_to_34(run_dir, c12_a, c12_b, c9, c8)
        orig_dir = get_stage_run_dir(self.config, run_dir, "prep_origins_res11")
        assert self.db.execute(f"SELECT flow_direction, d_orig_offset_m FROM read_parquet('{(orig_dir / 'origin_res12_to_res11_map.parquet').as_posix()}') WHERE h3_res12 = {c12_b}").fetchone() == ("ONEWAY_FWD", 10.0)

        h3_common = {"magnet_id": f"'{hex(c12_a)[2:]}'", "magnet_ids": f"['{hex(c12_a)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT"}
        self.given_table(
            "mock_mag_feat", ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {**h3_common, "entity_id": "'park_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'"},
                {**h3_common, "entity_id": "'groc_1'", "entity_role": "'POI'", "primary_cat": "'food_and_beverage_store'", "secondary_cat": "'grocery_store'", "tuple_slug": "'poi_food_and_beverage_store__grocery_store'", "name_fr": "'Delhaize Proxy'"},
                {**h3_common, "entity_id": "'sncb_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'SNCB'", "secondary_cat": "'stop_rail'", "tuple_slug": "'stop_sncb__stop_rail'"},
                {**h3_common, "entity_id": "'tram_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_tram'", "tuple_slug": "'stop_stib__stop_tram'"},
                {**h3_common, "entity_id": "'bus_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_bus'", "tuple_slug": "'stop_stib__stop_bus'"},
            ],
        )
        self.db.execute(f"COPY mock_mag_feat TO '{(snap_dir / 'super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")
        run_build_pyramid_poles_nms(self.config, run_dir, "build_pyramid_poles_nms", {"snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir, "prep_origins_res11": orig_dir})
        pyr_dir = get_stage_run_dir(self.config, run_dir, "build_pyramid_poles_nms")

        source_counts, called_hosts = [], set()
        def _side_effect(url: str, json: Any = None, timeout: int = 30) -> MagicMock:
            called_hosts.add(url.split("/")[2])
            resp = MagicMock(status_code=200)
            if url.endswith("/sources_to_targets") and isinstance(json, dict):
                n_s, n_t = len(json.get("sources", [])), len(json.get("targets", []))
                source_counts.append(n_s)
                resp.json.return_value = {"sources_to_targets": [[{"to_index": ti, "time": 120 + si * 10 + ti * 5, "distance": 0.15} for ti in range(n_t)] for si in range(n_s)]}
            else:
                resp.json.return_value = {"trip": {"summary": {"time": 600}}}
            return resp

        mock_post.side_effect = _side_effect
        self.config["backprop_tt_edges_res12.z_order_window_size"] = 1
        self.config["compute_tt_matrix_res12.z_order_window_size"] = 1
        self.verify_routing_stages_35_to_37(run_dir)
        deps_38 = {
            "build_road_magnets_res12": rm_dir, "snap_facade_entities_res12": snap_dir, "compute_local_nuisances_res12": nuis_dir,
            "build_daas_index_res12": daas_dir, "prep_origins_res11": orig_dir, "build_pyramid_poles_nms": pyr_dir,
            **{s: get_stage_run_dir(self.config, run_dir, s) for s in ("prep_targets_0d_point", "prep_targets_1d_line", "prep_targets_2d_single_street", "prep_targets_2d_multi_street", "probe_regional_macro_routes", "backprop_tt_edges_res12")},
        }
        run_compute_tt_matrix_res12(self.config, run_dir, "compute_tt_matrix_res12", deps_38)
        tt_dir = get_stage_run_dir(self.config, run_dir, "compute_tt_matrix_res12")
        tt_pq, audit_pq, rep_txt = tt_dir / "res12_tt_matrix.parquet", tt_dir / "reports/audit_tt_matrix_kpis.parquet", tt_dir / "reports/01_report_centrality_kpis_and_barrier_anomalies.txt"
        assert tt_pq.exists() and audit_pq.exists() and rep_txt.exists()
        rep_content = rep_txt.read_text(encoding="utf-8")
        assert all(tok in rep_content for tok in ("SUMMARY_BY_LEVEL_STRATUM_AND_RATIO_FAMILY", "FULL_DAAS_KPIS_DISTRIBUTION_TABLE", "PROBE_TT_MONOTONICITY_AND_BARRIER_TOP5", "PROBE_TT_ORDER_VIOLATION", "PROBE_BARRIER_ENCLAVE_TOP5", "min <= p10 <= p25 <= p50 <= p75 <= p90 <= max"))
        assert {"p25_val", "p75_val"}.issubset({str(r[0]) for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()})
        assert "PROBE_MACRO_RES9_COVERAGE" in (deps_38["probe_regional_macro_routes"] / "reports/01_report_macro_routes_and_transit_probes.txt").read_text(encoding="utf-8")
        rep_37 = (deps_38["backprop_tt_edges_res12"] / "reports/01_report_backprop_res12_and_modes.txt").read_text(encoding="utf-8")
        assert "PROBE_RES12_ORIGIN_COVERAGE_AND_TT_ORDER" in rep_37 and "duplicate_edges=0" in rep_37
        bp_pq, bp_aud = (deps_38["backprop_tt_edges_res12"] / "res12_tt_edges.parquet").as_posix(), (deps_38["backprop_tt_edges_res12"] / "reports/audit_backprop_res12.parquet").as_posix()
        aud_q = self.db.execute(f"SELECT mode, min_tt_s, p10_tt_s, p25_tt_s, p50_tt_s, p75_tt_s, p90_tt_s, max_tt_s FROM read_parquet('{bp_aud}') ORDER BY 1").fetchall()
        ref_q = self.db.execute(f"SELECT mode, MIN(travel_time_sec)::INTEGER, ROUND(QUANTILE_CONT(travel_time_sec, 0.10), 1)::DOUBLE, ROUND(QUANTILE_CONT(travel_time_sec, 0.25), 1)::DOUBLE, ROUND(MEDIAN(travel_time_sec), 1)::DOUBLE, ROUND(QUANTILE_CONT(travel_time_sec, 0.75), 1)::DOUBLE, ROUND(QUANTILE_CONT(travel_time_sec, 0.90), 1)::DOUBLE, MAX(travel_time_sec)::INTEGER FROM read_parquet('{bp_pq}') GROUP BY 1 ORDER BY 1").fetchall()
        assert aud_q == ref_q and BackpropRes12AuditMixin._compute_exact_hist_quantiles([(10, 2), (20, 3), (50, 5)]) == (10, 10.0, 20.0, 35.0, 50.0, 50.0, 50)
        assert ParquetContractValidator.validate_file(self.db, tt_pq, ParquetContractValidator.get_tt_matrix_res12_contract(), require_misc=False)
        row = self.db.execute(f"SELECT COUNT(*), MIN(tt1_park_walk_s) <= MIN(tt2_park_walk_s), MIN(delta_tt3_tt1_park_walk_s) >= 0, MIN(tt1_park_transit_s) <= MIN(tt1_park_walk_s), MIN(tt1_tram_stop_walk_s) >= 0, MIN(disp_ratio_hospital_auto) >= 1.0, MIN(modal_tc_vs_auto_sncb_rail) > 0, MIN(barrier_ratio_park_walk) >= 1.0, MIN(barrier_ratio_campus_walk) >= 1.0, MIN(barrier_ratio_n1_retail_walk) >= 1.0, MIN(gravity_scale_ratio_n1_n2) >= 0.0, MAX(gravity_food_walk) > 0, MIN(tc_vs_car_ratio) FROM read_parquet('{tt_pq.as_posix()}')").fetchone()
        assert row == (2, True, True, True, True, True, True, True, True, True, True, True, 1.0)
        assert source_counts and all(c >= 1 for c in source_counts) and {"mock", "mock-2"}.issubset(called_hosts)

        # Stage 38 disk streaming (presorted_chunks_dir) & bit-for-bit parity with memory mode
        disk_tmp, run_dir_disk = self.tmp_path / "disk_tmp_38", self.tmp_path / "data" / "runs" / "ISO_TT_RES12_DISK"
        cfg_disk = {**self.config, "engine.mode": "disk", "compute_tt_matrix_res12.z_order_window_size": 1, "engine.temp_dir": disk_tmp.as_posix()}
        orig_merge = ExportAndAuditMixin._stream_merge_presorted_chunks
        with patch.object(ExportAndAuditMixin, "_stream_merge_presorted_chunks", autospec=True, side_effect=orig_merge) as spy_38:
            run_compute_tt_matrix_res12(cfg_disk, run_dir_disk, "compute_tt_matrix_res12", deps_38)
            assert spy_38.call_count == 1 and [p.name for p in spy_38.call_args_list[0].args[1]] == ["chunk_00000.parquet", "chunk_00001.parquet"]
        disk_tt_dir = get_stage_run_dir(cfg_disk, run_dir_disk, "compute_tt_matrix_res12")
        disk_tt_pq, disk_aud_pq, disk_rep = disk_tt_dir / "res12_tt_matrix.parquet", disk_tt_dir / "reports/audit_tt_matrix_kpis.parquet", disk_tt_dir / "reports/01_report_centrality_kpis_and_barrier_anomalies.txt"
        assert ParquetContractValidator.validate_file(self.db, disk_tt_pq, ParquetContractValidator.get_tt_matrix_res12_contract(), require_misc=False)
        d_meta = pq.read_metadata(disk_tt_pq.as_posix())
        assert d_meta.num_row_groups >= 1 and all(d_meta.row_group(i).column(0).compression == "ZSTD" for i in range(d_meta.num_row_groups))
        for pq_a, pq_b in ((tt_pq, disk_tt_pq), (audit_pq, disk_aud_pq)):
            assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT * FROM read_parquet('{pq_a.as_posix()}') EXCEPT SELECT * FROM read_parquet('{pq_b.as_posix()}'))").fetchone() == (0,)
            assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT * FROM read_parquet('{pq_b.as_posix()}') EXCEPT SELECT * FROM read_parquet('{pq_a.as_posix()}'))").fetchone() == (0,)
        assert disk_rep.read_text(encoding="utf-8") == rep_content and list(disk_tmp.glob("tt_mat_r12_chunks*")) == []

        sql_30 = Path("core/sql/prep_origins_res11/01_origins_and_res12_map.sql").read_text(encoding="utf-8")
        sql_37_1 = Path("core/sql/backprop_tt_edges_res12/01_prepare_backprop_targets.sql").read_text(encoding="utf-8")
        sql_37 = Path("core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql").read_text(encoding="utf-8")
        mixin_37 = Path("core/mixins/backprop_tt_edges_res12/mixin_backprop_res12_audit.py").read_text(encoding="utf-8")
        sql_25 = Path("core/sql/build_pyramid_poles_nms/02_nms_election_and_origin_attach.sql").read_text(encoding="utf-8")
        sql_35 = Path("core/sql/route_valhalla_sparse_res11/01_unify_targets_and_blocks.sql").read_text(encoding="utf-8")
        mixin_35 = Path("core/mixins/route_valhalla_sparse_res11/mixin_valhalla_sparse_audit.py").read_text(encoding="utf-8")
        sql_36_1 = Path("core/sql/probe_regional_macro_routes/01_macro_parents_and_targets.sql").read_text(encoding="utf-8")
        sql_36_2 = Path("core/sql/probe_regional_macro_routes/02_finalize_macro_edges.sql").read_text(encoding="utf-8")
        sql_38_2 = Path("core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql").read_text(encoding="utf-8")
        sql_38 = Path("core/sql/compute_tt_matrix_res12/03_tt_matrix_pivot.sql").read_text(encoding="utf-8")
        assert "oneway_offset_penalty_factor" not in sql_30 and "e.mode IN ('auto', 'bicycle')" not in sql_37 and sql_37.count("WHEN e.mode = 'auto'") == 2
        assert "{o11_lo}" in sql_37 and "{o11_hi}" in sql_37 and "ORDER BY a.origin_res12 ASC" in sql_37 and "d0_targets" in sql_37 and "s.travel_time_sec >= 0" in sql_37 and "m.travel_time_sec >= 0" in sql_37
        assert "s.travel_time_sec >= 0" in sql_37_1 and "me.travel_time_sec >= 0" in sql_38_2
        assert "COUNT(DISTINCT (origin_res12" not in mixin_37 and "QUANTILE_CONT" not in mixin_37 and "LAG(origin_res12)" in mixin_37
        assert "h3_to_parent_macro(o.origin_res11, 7) = h3_to_parent_macro(e.cell_h3, 7)" in sql_25 and "rural_max_origins_res8" in sql_25 and "is_rural_block" in sql_25
        assert "tmp_sparse_blk_knn_cands" in sql_35 and "SQRT({max_auto_d2})" in sql_35 and "u.gx = bc.gx AND u.gy = bc.gy" in sql_35 and "is_rare_grp" not in sql_35
        assert "{max_walk_d2}" in sql_35 and "{max_bike_d2}" in sql_35 and "{max_auto_d2}" in sql_35 and "CROSS JOIN tmp_unified_entity_targets" not in mixin_35
        assert "CROSS JOIN tmp_macro_entity_targets" not in sql_36_1 and "{b8_lo}" in sql_36_1 and "{b8_hi}" in sql_36_1 and "{max_walk_d2}" in sql_36_1 and "{max_bike_d2}" in sql_36_1
        assert "LEFT JOIN {targets_0d_expr} t ON starts_with(t.tuple_slug, 'stop_')" not in sql_36_2 and "stops_grid" in sql_36_2 and "parents_grid" in sql_36_2
        assert sql_38.count("cat_key IN ('edu_higher_university', 'hospital') AND rk = 1") == 2 and sql_38.count("cat_key IN ('major_park', 'nms_n2_leisure_green_culture') AND rk = 1") == 2
        assert "COALESCE(p.n3_uc_tc1, {fb_modal_num})" in sql_38 and "COALESCE(p.ho_tc1, {fb_modal_num})" in sql_38 and "{fb_mw_au1}" in sql_38 and "{fb_disp_num}" in sql_38 and "{fb_modal_den}" in sql_38

        custom_spill = self.tmp_path / "custom_spill_dir"
        proc_spill = BaseProcessor(self.db, config={**self.config, "engine.temp_dir": custom_spill.as_posix()}, load_spatial=False)
        ws_root, ws_chunks = proc_spill.create_temp_workspace("spill_check")
        assert ws_root.parent == custom_spill and ws_chunks.is_dir()
        proc_spill.cleanup()
        assert not ws_root.exists()

        cfg_no_tc = {**self.config, "backprop_tt_edges_res12.enable_transit_synthesis": False, "route_valhalla_sparse_res11.h3_res6_wave_size": 1}
        sp_pq = f"read_parquet('{(get_stage_run_dir(self.config, run_dir, 'route_valhalla_sparse_res11') / 'sparse_edges_res11.parquet').as_posix()}')"
        bp_args = (f"read_parquet('{(orig_dir / 'origins_res11.parquet').as_posix()}')", f"read_parquet('{(orig_dir / 'origin_res12_to_res11_map.parquet').as_posix()}')", f"read_parquet('{(deps_38['prep_targets_0d_point'] / 'targets_0d_point_res11.parquet').as_posix()}')", None, None, None, sp_pq, f"read_parquet('{(deps_38['probe_regional_macro_routes'] / 'macro_edges_res9.parquet').as_posix()}')")
        bp_proc = BackpropTtEdgesRes12Processor(self.db, config=cfg_no_tc)
        bp_proc.process_backprop_edges_res12(*bp_args, "tmp_bp_no_tc_test")
        assert bp_proc.presorted_chunks_dir is not None
        rows_w1 = self.db.execute("SELECT * FROM tmp_bp_no_tc_test ORDER BY 1, 2, 3").fetchall()
        bp_proc.cleanup()
        self.db.execute("DROP VIEW IF EXISTS tmp_empty_37_t1d; DROP VIEW IF EXISTS tmp_empty_37_t2d_s1; DROP VIEW IF EXISTS tmp_empty_37_t2d_sn")
        bp_proc2 = BackpropTtEdgesRes12Processor(self.db, config={**cfg_no_tc, "route_valhalla_sparse_res11.h3_res6_wave_size": 64})
        bp_proc2.process_backprop_edges_res12(*bp_args, "tmp_bp_no_tc_test64")
        assert self.db.execute("SELECT * FROM tmp_bp_no_tc_test64 ORDER BY 1, 2, 3").fetchall() == rows_w1
        bp_proc2.cleanup()
        modes_no_tc = {str(r[2]) for r in rows_w1}
        assert "transit" not in modes_no_tc and "pedestrian" in modes_no_tc

        # E2E V3 direct-read in Stages 37-38 (0 HTTP, INFRA v3 H3 Res 6 partitions with -1 negative cache + no d=0 + OVERTURE v3 derived/routing/)
        tile_hex, ov_rel = f"{c6:x}", "2026-11-18.0"
        v3_cache_root, ov_root = self.tmp_path / "v3_cache", self.tmp_path / "v3_overture"
        cfg_v3 = {**self.config, "global.valhalla_cache_dir": v3_cache_root.as_posix(), "global.overture_base_dir": ov_root.as_posix(), "ingest_overture_transit.overture_release": ov_rel, "ingest_overture_transit.overture_source_dataset": "brussels", "global.active_toi": "uccle_churchill", "global.pinned_res6_scope": tile_hex}
        v3p = resolve_valhalla_v3_cache_paths(cfg_v3)
        for dk in ("edges_res11_dir", "macro_edges_res9_dir", "transit_probes_res9_dir"): Path(v3p[dk]).mkdir(parents=True, exist_ok=True)
        p_sp_v3 = self.given_parquet("v3_e2e_sp", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), [{"origin_res11": c11_a, "target_res11": c11_a, "mode": "'pedestrian'", "travel_time_sec": -1, "network_dist_m": -1}, {"origin_res11": c11_a, "target_res11": c11_a, "mode": "'auto'", "travel_time_sec": -1, "network_dist_m": -1}], filename="v3_e2e_sp.parquet")
        p_mc_v3 = self.given_parquet("v3_e2e_mc", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), [{"parent_res9": c9, "target_res11": c11_a, "mode": "'auto'", "travel_time_sec": -1, "network_dist_m": -1}], filename="v3_e2e_mc.parquet")
        p_pr_v3 = self.given_parquet("v3_e2e_pr", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), [{"parent_res9": c9, "hub_res11": c11_a, "tt_transit_hub_s": 500, "tt_auto_hub_s": 200, "tc_vs_car_ratio": 2.5, "d_auto_m": 2000}], filename="v3_e2e_pr.parquet")
        (Path(v3p["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "edges_res11", str(v3p["osm_graph_hash"]))).write_bytes(p_sp_v3.read_bytes())
        (Path(v3p["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "macro_edges_res9", str(v3p["osm_graph_hash"]))).write_bytes(p_mc_v3.read_bytes())
        (Path(v3p["transit_probes_res9_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "transit_probes_res9", str(v3p["gtfs_bundle_hash"]))).write_bytes(p_pr_v3.read_bytes())
        ov_rt_dir = ov_root / ov_rel / "brussels" / "derived" / "routing"
        ov_rt_dir.mkdir(parents=True, exist_ok=True)
        for src_p, dst_name in (
            (orig_dir / "origins_res11.parquet", "ov_origins_res11.parquet"), (orig_dir / "origin_res12_to_res11_map.parquet", "ov_origin_res12_to_res11_map.parquet"),
            (deps_38["prep_targets_0d_point"] / "targets_0d_point_res11.parquet", "targets_0d_overture_res11.parquet"), (deps_38["prep_targets_1d_line"] / "targets_1d_line_res11.parquet", "ov_targets_1d_line_res11.parquet"),
            (deps_38["prep_targets_2d_single_street"] / "targets_2d_single_street.parquet", "ov_targets_2d_single_street.parquet"), (deps_38["prep_targets_2d_multi_street"] / "targets_2d_multi_street.parquet", "ov_targets_2d_multi_street.parquet"),
            (pyr_dir / "elected_nms_poles_res11.parquet", "ov_elected_nms_poles_res11.parquet"),
        ):
            (ov_rt_dir / dst_name).write_bytes(src_p.read_bytes())
        mock_post.side_effect = AssertionError("0 HTTP allowed in V3 direct-read Stages 37-38")
        run_v3 = self.tmp_path / "data" / "runs" / "ISO_TT_RES12_V3_DIRECT"
        run_backprop_tt_edges_res12(cfg_v3, run_v3, "backprop_tt_edges_res12", {})
        bp_v3_dir = get_stage_run_dir(cfg_v3, run_v3, "backprop_tt_edges_res12")
        bp_v3_pq = bp_v3_dir / "res12_tt_edges.parquet"
        assert ParquetContractValidator.validate_file(self.db, bp_v3_pq, ParquetContractValidator.get_tt_edges_res12_contract(), require_misc=False)
        bp_v3_stats = self.db.execute(f"SELECT COUNT(*), MIN(travel_time_sec), COUNT(*) FILTER (WHERE origin_res12 = {c12_a} AND target_res12 = {c12_a} AND travel_time_sec = 0) FROM read_parquet('{bp_v3_pq.as_posix()}')").fetchone()
        assert bp_v3_stats is not None and bp_v3_stats[0] > 0 and bp_v3_stats[1] == 0 and bp_v3_stats[2] >= 1
        run_compute_tt_matrix_res12(cfg_v3, run_v3, "compute_tt_matrix_res12", {"build_road_magnets_res12": rm_dir, "snap_facade_entities_res12": snap_dir, "compute_local_nuisances_res12": nuis_dir, "build_daas_index_res12": daas_dir, "backprop_tt_edges_res12": bp_v3_dir})
        tt_v3_pq = get_stage_run_dir(cfg_v3, run_v3, "compute_tt_matrix_res12") / "res12_tt_matrix.parquet"
        assert ParquetContractValidator.validate_file(self.db, tt_v3_pq, ParquetContractValidator.get_tt_matrix_res12_contract(), require_misc=False)
        assert len(self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{tt_v3_pq.as_posix()}')").fetchall()) == 75
        assert self.db.execute(f"SELECT COUNT(*), MIN(tc_vs_car_ratio), MAX(tc_vs_car_ratio) FROM read_parquet('{tt_v3_pq.as_posix()}')").fetchone() == (2, 2.5, 2.5)
