# tests/reg/valhalla/test_REG_VAL_05_tt_matrix_res12.py

import json
from pathlib import Path
from unittest.mock import MagicMock, patch
import h3
import pyarrow.parquet as pq

from core.base_processor import BaseProcessor
from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.mixins.backprop_tt_edges_res12 import BackpropRes12AuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_overture_derived import resolve_overture_derived_root
from core.utils.dag.infra_pillars_guard import resolve_infra_v3_table_expr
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
        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        daas_dir.mkdir(parents=True, exist_ok=True)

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
        ov_base_dir = resolve_overture_derived_root(self.config, release="2026-11-18.0", dataset="brussels")
        ov_rt, ov_morph = ov_base_dir / "routing", ov_base_dir / "morphology"
        assert self.db.execute(f"SELECT flow_direction, d_orig_offset_m FROM read_parquet('{(ov_rt / 'ov_origin_res12_to_res11_map.parquet').as_posix()}') WHERE h3_res12 = {c12_b}").fetchone() == ("ONEWAY_FWD", 10.0)

        h3_common = {"magnet_id": f"'{hex(c12_a)[2:]}'", "magnet_ids": f"['{hex(c12_a)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT"}
        self.given_table(
            "mock_mag_feat", ParquetContractValidator().get_contract("ov_super_magnet_features"),
            [
                {**h3_common, "entity_id": "'park_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'"},
                {**h3_common, "entity_id": "'groc_1'", "entity_role": "'POI'", "primary_cat": "'food_and_beverage_store'", "secondary_cat": "'grocery_store'", "tuple_slug": "'poi_food_and_beverage_store__grocery_store'", "name_fr": "'Delhaize Proxy'"},
                {**h3_common, "entity_id": "'sncb_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'SNCB'", "secondary_cat": "'stop_rail'", "tuple_slug": "'stop_sncb__stop_rail'"},
                {**h3_common, "entity_id": "'tram_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_tram'", "tuple_slug": "'stop_stib__stop_tram'"},
                {**h3_common, "entity_id": "'bus_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_bus'", "tuple_slug": "'stop_stib__stop_bus'"},
            ],
        )
        gtfs_dir = get_stage_run_dir(self.config, run_dir, "enrich_gtfs_layer_res12")
        gtfs_dir.mkdir(parents=True, exist_ok=True)
        self.db.execute(f"COPY mock_mag_feat TO '{(ov_morph / 'ov_super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")
        run_build_pyramid_poles_nms(self.config, run_dir, "build_pyramid_poles_nms", {"enrich_gtfs_layer_res12": gtfs_dir, "build_daas_index_res12": daas_dir})
        pyr_dir = get_stage_run_dir(self.config, run_dir, "build_pyramid_poles_nms")

        mock_post.side_effect = AssertionError("0 HTTP allowed in ISO Stages 37-38")
        self.config["backprop_tt_edges_res12.z_order_window_size"] = 1
        self.config["compute_tt_matrix_res12.z_order_window_size"] = 1
        self.verify_routing_stages_35_to_37(run_dir)
        deps_38 = {
            "build_daas_index_res12": daas_dir, "build_pyramid_poles_nms": pyr_dir,
            **{s: get_stage_run_dir(self.config, run_dir, s) for s in ("prep_targets_0d_point", "backprop_tt_edges_res12")},
        }
        run_compute_tt_matrix_res12(self.config, run_dir, "compute_tt_matrix_res12", deps_38)
        tt_dir = get_stage_run_dir(self.config, run_dir, "compute_tt_matrix_res12")
        tt_pq, audit_pq, rep_txt = tt_dir / "res12_tt_matrix.parquet", tt_dir / "reports/audit_tt_matrix_kpis.parquet", tt_dir / "reports/01_report_centrality_kpis_and_barrier_anomalies.txt"
        assert tt_pq.exists() and audit_pq.exists() and rep_txt.exists()
        rep_content = rep_txt.read_text(encoding="utf-8")
        assert all(tok in rep_content for tok in ("SUMMARY_BY_LEVEL_STRATUM_AND_RATIO_FAMILY", "FULL_DAAS_KPIS_DISTRIBUTION_TABLE", "PROBE_TT_MONOTONICITY_AND_BARRIER_TOP5", "PROBE_TT_ORDER_VIOLATION", "PROBE_BARRIER_ENCLAVE_TOP5", "min <= p10 <= p25 <= p50 <= p75 <= p90 <= max"))
        assert {"p25_val", "p75_val"}.issubset({str(r[0]) for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()})
        rep_37 = (deps_38["backprop_tt_edges_res12"] / "reports/01_report_backprop_res12_and_modes.txt").read_text(encoding="utf-8")
        assert "PROBE_RES12_ORIGIN_COVERAGE_AND_TT_ORDER" in rep_37 and "duplicate_edges=0" in rep_37
        bp_pq, bp_aud = (deps_38["backprop_tt_edges_res12"] / "res12_tt_edges.parquet").as_posix(), (deps_38["backprop_tt_edges_res12"] / "reports/audit_backprop_res12.parquet").as_posix()
        aud_q = self.db.execute(f"SELECT mode, uniq_origins_res12, uniq_targets_res12, min_tt_s, p10_tt_s, p25_tt_s, p50_tt_s, p75_tt_s, p90_tt_s, max_tt_s FROM read_parquet('{bp_aud}') ORDER BY 1").fetchall()
        ref_q = self.db.execute(f"SELECT mode, COUNT(DISTINCT origin_res12)::BIGINT, COUNT(DISTINCT target_res12)::BIGINT, MIN(travel_time_sec)::INTEGER, ROUND(QUANTILE_CONT(travel_time_sec, 0.10), 1)::DOUBLE, ROUND(QUANTILE_CONT(travel_time_sec, 0.25), 1)::DOUBLE, ROUND(MEDIAN(travel_time_sec), 1)::DOUBLE, ROUND(QUANTILE_CONT(travel_time_sec, 0.75), 1)::DOUBLE, ROUND(QUANTILE_CONT(travel_time_sec, 0.90), 1)::DOUBLE, MAX(travel_time_sec)::INTEGER FROM read_parquet('{bp_pq}') GROUP BY 1 ORDER BY 1").fetchall()
        assert aud_q == ref_q and BackpropRes12AuditMixin._compute_exact_hist_quantiles([(10, 2), (20, 3), (50, 5)]) == (10, 10.0, 20.0, 35.0, 50.0, 50.0, 50)
        assert ParquetContractValidator.validate_file(self.db, tt_pq, ParquetContractValidator.get_tt_matrix_res12_contract(), require_misc=False)
        row = self.db.execute(f"SELECT COUNT(*), MIN(tt1_park_walk_s) <= MIN(tt2_park_walk_s), MIN(delta_tt3_tt1_park_walk_s) >= 0, MIN(tt1_park_transit_s) <= MIN(tt1_park_walk_s), MIN(tt1_tram_stop_walk_s) >= 0, MIN(disp_ratio_hospital_auto) >= 1.0, MIN(modal_tc_vs_auto_sncb_rail) > 0, MIN(barrier_ratio_park_walk) >= 1.0, MIN(barrier_ratio_campus_walk) >= 1.0, MIN(barrier_ratio_n1_retail_walk) >= 1.0, MIN(gravity_scale_ratio_n1_n2) >= 0.0, MAX(gravity_food_walk) > 0, MIN(tc_vs_car_ratio) FROM read_parquet('{tt_pq.as_posix()}')").fetchone()
        assert row == (2, True, True, True, True, True, True, True, True, True, True, True, 1.0)
        assert mock_post.call_count == 0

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

        sql_30 = Path("core/sql/overture_build_routing_targets/01_ov_origins_and_targets_0d_1d.sql").read_text(encoding="utf-8")
        sql_37_1 = Path("core/sql/backprop_tt_edges_res12/01_prepare_backprop_targets.sql").read_text(encoding="utf-8")
        sql_37 = Path("core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql").read_text(encoding="utf-8")
        mixin_37 = Path("core/mixins/backprop_tt_edges_res12/mixin_backprop_res12_audit.py").read_text(encoding="utf-8")
        sql_25 = Path("core/sql/build_pyramid_poles_nms/02_nms_election_and_origin_attach.sql").read_text(encoding="utf-8")
        sql_38_2 = Path("core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql").read_text(encoding="utf-8")
        sql_38 = Path("core/sql/compute_tt_matrix_res12/03_tt_matrix_pivot.sql").read_text(encoding="utf-8")
        assert "oneway_offset_penalty_factor" not in sql_30 and "e.mode IN ('auto', 'bicycle')" not in sql_37 and sql_37.count("WHEN e.mode = 'auto'") == 2
        assert "{o11_lo}" in sql_37 and "{o11_hi}" in sql_37 and "ORDER BY a.origin_res12 ASC" in sql_37 and "d0_targets" in sql_37 and "s.travel_time_sec >= 0" in sql_37 and "m.travel_time_sec >= 0" in sql_37
        assert "s.travel_time_sec >= 0" in sql_37_1 and "me.travel_time_sec >= 0" in sql_38_2
        assert "COUNT(DISTINCT (origin_res12" not in mixin_37 and "QUANTILE_CONT" not in mixin_37 and "LAG(origin_res12)" in mixin_37 and "_audit_presorted_chunks" in mixin_37
        mixin_38 = Path("core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py").read_text(encoding="utf-8")
        stream_src = mixin_38.split("def _stream_windowed_pivot_disk", 1)[1].split("def _run_windowed_tt_matrix_pivot", 1)[0]
        assert "read_parquet" not in stream_src and "range(0, len(active_kpis), 10)" in mixin_38
        assert "h3_to_parent_macro(o.origin_res11, 7) = h3_to_parent_macro(e.cell_h3, 7)" in sql_25 and "rural_max_origins_res8" in sql_25 and "is_rural_block" in sql_25
        assert sql_38.count("cat_key IN ('edu_higher_university', 'hospital') AND rk = 1") == 2 and sql_38.count("cat_key IN ('major_park', 'nms_n2_leisure_green_culture') AND rk = 1") == 2
        assert "COALESCE(p.n3_uc_tc1, {fb_modal_num})" in sql_38 and "COALESCE(p.ho_tc1, {fb_modal_num})" in sql_38 and "{fb_mw_au1}" in sql_38 and "{fb_disp_num}" in sql_38 and "{fb_modal_den}" in sql_38

        custom_spill = self.tmp_path / "custom_spill_dir"
        proc_spill = BaseProcessor(self.db, config={**self.config, "engine.temp_dir": custom_spill.as_posix()}, load_spatial=False)
        ws_root, ws_chunks = proc_spill.create_temp_workspace("spill_check")
        assert ws_root.parent == custom_spill and ws_chunks.is_dir()
        proc_spill.cleanup()
        assert not ws_root.exists()

        cfg_no_tc = {**self.config, "backprop_tt_edges_res12.enable_transit_synthesis": False, "backprop_tt_edges_res12.h3_res6_wave_size": 1}
        sp_pq, _ = resolve_infra_v3_table_expr(self.config, "edges_res11_cache")
        mc_pq, _ = resolve_infra_v3_table_expr(self.config, "macro_edges_res9_cache")
        bp_args = (f"read_parquet('{(ov_rt / 'ov_origins_res11.parquet').as_posix()}')", f"read_parquet('{(ov_rt / 'ov_origin_res12_to_res11_map.parquet').as_posix()}')", f"read_parquet('{(deps_38['prep_targets_0d_point'] / 'targets_0d_point_res11.parquet').as_posix()}')", None, None, None, sp_pq, mc_pq)
        bp_proc = BackpropTtEdgesRes12Processor(self.db, config=cfg_no_tc)
        bp_proc.process_backprop_edges_res12(*bp_args, "tmp_bp_no_tc_test")
        assert bp_proc.presorted_chunks_dir is not None
        rows_w1 = self.db.execute("SELECT * FROM tmp_bp_no_tc_test ORDER BY 1, 2, 3").fetchall()
        bp_proc.cleanup()
        self.db.execute("DROP VIEW IF EXISTS tmp_empty_37_t1d; DROP VIEW IF EXISTS tmp_empty_37_t2d_s1; DROP VIEW IF EXISTS tmp_empty_37_t2d_sn")
        bp_proc2 = BackpropTtEdgesRes12Processor(self.db, config={**cfg_no_tc, "backprop_tt_edges_res12.h3_res6_wave_size": 64})
        bp_proc2.process_backprop_edges_res12(*bp_args, "tmp_bp_no_tc_test64")
        assert self.db.execute("SELECT * FROM tmp_bp_no_tc_test64 ORDER BY 1, 2, 3").fetchall() == rows_w1
        bp_proc2.cleanup()
        modes_no_tc = {str(r[2]) for r in rows_w1}
        assert "transit" not in modes_no_tc and "pedestrian" in modes_no_tc

        # E2E V3 direct-read in Stages 37-38 (0 HTTP, INFRA v3 H3 Res 6 partitions with -1 negative cache + no d=0 + OVERTURE v3 capsule derived/routing/)
        tile_hex, ov_rel = f"{c6:x}", "2026-11-18.0"
        v3_cache_root, ov_root, v3_runs = self.tmp_path / "v3_cache", self.tmp_path / "v3_overture", self.tmp_path / "v3_runs"
        ov_v3_cap = v3_runs / "overture" / f"OVERTURE_20261222T120001_{ov_rel}_brussels"
        ov_v3_man = ov_root / "manifests" / "overture_manifest.json"
        ov_v3_man.parent.mkdir(parents=True, exist_ok=True)
        ov_v3_man.write_text(json.dumps({"schema_version": "overture_v3", "active_release": ov_rel, "datasets": {"brussels": {"schema_version": "overture_v3", "derived_run_id": ov_v3_cap.name}}}), encoding="utf-8")
        cfg_v3 = {**self.config, "global.valhalla_cache_dir": v3_cache_root.as_posix(), "global.overture_base_dir": ov_root.as_posix(), "global.output_base_dir": v3_runs.as_posix(), "global.overture_manifest_path": ov_v3_man.as_posix(), "global.overture_release": ov_rel, "global.overture_source_dataset": "brussels", "global.active_toi": "uccle_churchill", "global.pinned_res6_scope": tile_hex}
        v3p = resolve_valhalla_v3_cache_paths(cfg_v3)
        for dk in ("edges_res11_dir", "macro_edges_res9_dir", "transit_probes_res9_dir"): Path(v3p[dk]).mkdir(parents=True, exist_ok=True)
        p_sp_v3 = self.given_parquet("v3_e2e_sp", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), [{"origin_res11": c11_a, "target_res11": c11_a, "mode": "'pedestrian'", "travel_time_sec": -1, "network_dist_m": -1}, {"origin_res11": c11_a, "target_res11": c11_a, "mode": "'auto'", "travel_time_sec": -1, "network_dist_m": -1}], filename="v3_e2e_sp.parquet")
        p_mc_v3 = self.given_parquet("v3_e2e_mc", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), [{"parent_res9": c9, "target_res11": c11_a, "mode": "'auto'", "travel_time_sec": -1, "network_dist_m": -1}], filename="v3_e2e_mc.parquet")
        p_pr_v3 = self.given_parquet("v3_e2e_pr", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), [{"parent_res9": c9, "hub_res11": c11_a, "tt_transit_hub_s": 500, "tt_auto_hub_s": 200, "tc_vs_car_ratio": 2.5, "d_auto_m": 2000}], filename="v3_e2e_pr.parquet")
        (Path(v3p["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "edges_res11", str(v3p["osm_graph_hash"]))).write_bytes(p_sp_v3.read_bytes())
        (Path(v3p["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "macro_edges_res9", str(v3p["osm_graph_hash"]))).write_bytes(p_mc_v3.read_bytes())
        (Path(v3p["transit_probes_res9_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "transit_probes_res9", str(v3p["gtfs_bundle_hash"]))).write_bytes(p_pr_v3.read_bytes())
        ov_rt_dir = ov_v3_cap / "derived" / "routing"
        ov_rt_dir.mkdir(parents=True, exist_ok=True)
        for src_p, dst_name in (
            (ov_rt / "ov_origins_res11.parquet", "ov_origins_res11.parquet"), (ov_rt / "ov_origin_res12_to_res11_map.parquet", "ov_origin_res12_to_res11_map.parquet"),
            (deps_38["prep_targets_0d_point"] / "targets_0d_point_res11.parquet", "targets_0d_overture_res11.parquet"), (ov_rt / "ov_targets_1d_line_res11.parquet", "ov_targets_1d_line_res11.parquet"),
            (ov_rt / "ov_targets_2d_single_street.parquet", "ov_targets_2d_single_street.parquet"), (ov_rt / "ov_targets_2d_multi_street.parquet", "ov_targets_2d_multi_street.parquet"),
            (pyr_dir / "elected_nms_poles_res11.parquet", "ov_elected_nms_poles_res11.parquet"),
        ):
            (ov_rt_dir / dst_name).write_bytes(src_p.read_bytes())
        assert not (ov_root / ov_rel / "brussels" / "derived").exists()
        mock_post.side_effect = AssertionError("0 HTTP allowed in V3 direct-read Stages 37-38")
        run_v3 = self.tmp_path / "data" / "runs" / "ISO_TT_RES12_V3_DIRECT"
        run_backprop_tt_edges_res12(cfg_v3, run_v3, "backprop_tt_edges_res12", {})
        bp_v3_dir = get_stage_run_dir(cfg_v3, run_v3, "backprop_tt_edges_res12")
        bp_v3_pq = bp_v3_dir / "res12_tt_edges.parquet"
        assert ParquetContractValidator.validate_file(self.db, bp_v3_pq, ParquetContractValidator.get_tt_edges_res12_contract(), require_misc=False)
        bp_v3_stats = self.db.execute(f"SELECT COUNT(*), MIN(travel_time_sec), COUNT(*) FILTER (WHERE origin_res12 = {c12_a} AND target_res12 = {c12_a} AND travel_time_sec = 0) FROM read_parquet('{bp_v3_pq.as_posix()}')").fetchone()
        assert bp_v3_stats is not None and bp_v3_stats[0] > 0 and bp_v3_stats[1] == 0 and bp_v3_stats[2] >= 1
        run_compute_tt_matrix_res12(cfg_v3, run_v3, "compute_tt_matrix_res12", {"build_daas_index_res12": daas_dir, "backprop_tt_edges_res12": bp_v3_dir})
        tt_v3_pq = get_stage_run_dir(cfg_v3, run_v3, "compute_tt_matrix_res12") / "res12_tt_matrix.parquet"
        assert ParquetContractValidator.validate_file(self.db, tt_v3_pq, ParquetContractValidator.get_tt_matrix_res12_contract(), require_misc=False)
        assert len(self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{tt_v3_pq.as_posix()}')").fetchall()) == 75
        assert self.db.execute(f"SELECT COUNT(*), MIN(tc_vs_car_ratio), MAX(tc_vs_car_ratio) FROM read_parquet('{tt_v3_pq.as_posix()}')").fetchone() == (2, 2.5, 2.5)

        # Stage 37 1-pass presorted audit: intra-chunk + boundary duplicate detection (duplicate_edges=2, FAIL) & exact parity
        dup_dir, dup_out = self.tmp_path / "bp_dup_chunks", self.tmp_path / "bp_dup_out"
        dup_dir.mkdir(parents=True, exist_ok=True)
        e_ctr = ParquetContractValidator.get_tt_edges_res12_contract()
        c0 = self.given_parquet("bp_dup_c0", e_ctr, [
            {"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{c12_a}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "10::SMALLINT", "network_dist_m": "10"},
            {"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{c12_a}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "10::SMALLINT", "network_dist_m": "10"},
            {"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{c12_b}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "30::SMALLINT", "network_dist_m": "30"},
        ], filename="chunk_00000.parquet")
        c1 = self.given_parquet("bp_dup_c1", e_ctr, [
            {"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{c12_b}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "30::SMALLINT", "network_dist_m": "30"},
            {"origin_res12": f"{c12_b}::BIGINT", "target_res12": f"{c12_b}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "50::SMALLINT", "network_dist_m": "50"},
        ], filename="chunk_00001.parquet")
        (dup_dir / "chunk_00000.parquet").write_bytes(c0.read_bytes())
        (dup_dir / "chunk_00001.parquet").write_bytes(c1.read_bytes())
        bp_dup = BackpropTtEdgesRes12Processor(self.db, config=self.config)
        bp_dup.presorted_chunks_dir = dup_dir
        dup_pq, dup_txt = bp_dup.generate_backprop_res12_audit_report(dup_out, "tmp_unused_tbl", origin_map_expr=None)
        dup_rep = dup_txt.read_text(encoding="utf-8")
        assert "duplicate_edges=2 / total_edges=5" in dup_rep and "| FAIL" in dup_rep
        assert self.db.execute(f"SELECT mode, edges_res12, uniq_targets_res12, min_tt_s, p50_tt_s, max_tt_s FROM read_parquet('{dup_pq.as_posix()}')").fetchall() == [("pedestrian", 5, 2, 10, 30.0, 50)]
