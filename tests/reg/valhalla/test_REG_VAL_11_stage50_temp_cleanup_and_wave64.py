# tests/reg/valhalla/test_REG_VAL_11_stage50_temp_cleanup_and_wave64.py

from pathlib import Path
from typing import Any, Dict, List, Set, Tuple
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int
import pytest

from config.settings import load_config
from core.logic_infra_build_routing_pillars import InfraBuildRoutingPillarsProcessor
from core.logic_infra_build_transit_probes import InfraBuildTransitProbesProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_pillars_guard import compute_infra_routing_cfg_hash
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths
from tests.base_test import BaseValhallaTest


class TestRegVal11Stage50TempCleanupAndWave64(BaseValhallaTest):
    """[REG-VAL-11] & [GLOBAL-ARC-43] Stage 50/55 DuckDB inter-pass/inter-wave temp cleanup, wave=64 INI & hash invariance."""

    def test_REG_VAL_11_stage50_temp_cleanup_and_wave64(self) -> None:
        # (1) Production INI defaults: Stage 50 (64, 32) & Stage 55 (64, 32)
        prod_cfg = load_config(apply_override=False)
        assert int(prod_cfg["infra_build_routing_pillars.h3_res6_wave_size"]) == 64
        assert int(prod_cfg["infra_build_routing_pillars.pillars_memory_limit_gb"]) == 32
        assert int(prod_cfg["infra_build_transit_probes.h3_res6_wave_size"]) == 64
        assert int(prod_cfg["infra_build_transit_probes.probes_memory_limit_gb"]) == 32

        # (2) routing_cfg_hash cryptographic invariance across wave_size/memory_limit & parity with Stage 50 loader
        cfg_32 = dict(prod_cfg, **{"infra_build_routing_pillars.h3_res6_wave_size": 32, "infra_build_routing_pillars.pillars_memory_limit_gb": 4})
        cfg_64 = dict(prod_cfg, **{"infra_build_routing_pillars.h3_res6_wave_size": 64, "infra_build_routing_pillars.pillars_memory_limit_gb": 32})
        h_32, h_64 = compute_infra_routing_cfg_hash(cfg_32), compute_infra_routing_cfg_hash(cfg_64)
        assert h_32 == h_64

        V = ParquetContractValidator()
        sb = self.tmp_path / "s50_cleanup_sb"
        pbf_p = sb / "osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True); pbf_p.write_bytes(b"STAGE50_CLEANUP_PBF_" * 64)
        (sb / "gtfs").mkdir(parents=True, exist_ok=True)
        cfg: Dict[str, Any] = dict(prod_cfg)
        cfg.update({
            "engine.temp_dir": (sb / "temp_spill").as_posix(), "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.gtfs_root_dir": (sb / "gtfs").as_posix(), "global.valhalla_cache_dir": (sb / "valhalla_cache").as_posix(),
            "global.active_toi": "brussels", "infra_build_routing_pillars.h3_res6_wave_size": 1,
            "infra_build_routing_pillars.valhalla_io_workers": 2, "infra_build_routing_pillars.isochrone_prefilter_ring_k": 0,
            "infra_build_transit_probes.h3_res6_wave_size": 1, "infra_build_transit_probes.valhalla_io_workers": 2,
        })
        v3_paths = resolve_valhalla_v3_cache_paths(cfg)
        proc = InfraBuildRoutingPillarsProcessor(self.db, config=cfg)
        proc55 = InfraBuildTransitProbesProcessor(self.db, config=cfg)
        assert proc.load_stage50_cfgs_and_sources()["routing_cfg_hash"] == compute_infra_routing_cfg_hash(cfg)
        cfg_64_sb = dict(cfg, **{"infra_build_routing_pillars.isochrone_prefilter_ring_k": prod_cfg["infra_build_routing_pillars.isochrone_prefilter_ring_k"]})
        assert InfraBuildRoutingPillarsProcessor(self.db, config=cfg_64_sb).load_stage50_cfgs_and_sources()["routing_cfg_hash"] == h_64

        # Build 2 active adjacent H3 Res 6 tiles (forces 2 waves at wave_size=1) + 1 empty sentinel tile
        o1_r11 = h3_int.latlng_to_cell(50.8466, 4.3528, 11)
        t1_r6 = h3_int.cell_to_parent(o1_r11, 6)
        nbrs_r6 = [c for c in sorted(h3_int.grid_disk(t1_r6, 1)) if c != t1_r6]
        t2_r6, sent_r6 = nbrs_r6[0], nbrs_r6[1]
        t1_hex, t2_hex, sent_hex = f"{t1_r6:x}", f"{t2_r6:x}", f"{sent_r6:x}"
        o2_r11 = sorted(h3_int.cell_to_children(t2_r6, 11))[0]
        o1_r9, o2_r9 = h3_int.cell_to_parent(o1_r11, 9), h3_int.cell_to_parent(o2_r11, 9)
        o1_r8, o2_r8 = h3_int.cell_to_parent(o1_r11, 8), h3_int.cell_to_parent(o2_r11, 8)
        hub_r9 = next(c for c in sorted(h3_int.grid_disk(o1_r9, 2)) if c not in set(h3_int.grid_disk(o1_r9, 1)))
        hub_r11 = sorted(h3_int.cell_to_children(hub_r9, 11))[0]
        near20_r11, far120_r11 = h3_int.latlng_to_cell(50.8466, 4.6300, 11), h3_int.latlng_to_cell(50.8466, 6.0500, 11)
        ox, oy = 3920000.0, 3090000.0

        def _mk_orig(o11: int, dx: float) -> Dict[str, Any]:
            lat, lon = h3_int.cell_to_latlng(o11)
            return {
                "origin_res11": o11, "anchor_res12": sorted(h3_int.cell_to_children(o11, 12))[0],
                "h3_res10": h3_int.cell_to_parent(o11, 10), "h3_res9": h3_int.cell_to_parent(o11, 9),
                "h3_res8": h3_int.cell_to_parent(o11, 8), "h3_res7": h3_int.cell_to_parent(o11, 7),
                "h3_res6": h3_int.cell_to_parent(o11, 6), "segment_id": "'seg'", "road_class": "'residential'",
                "flow_direction": "'TWOWAY'", "is_true_intersection": True, "n_child_res12": 2,
                "x_3812": ox + dx, "y_3812": oy, "lon": lon, "lat": lat,
            }

        p_orig = self.given_parquet("cln_orig", V.get_contract("ov_origins_res11"), [_mk_orig(o1_r11, 0.0), _mk_orig(o2_r11, 4000.0)], filename="ov_origins_res11.parquet")
        h_lat, h_lon = h3_int.cell_to_latlng(hub_r11)
        o1_lat, o1_lon = h3_int.cell_to_latlng(o1_r11)
        p_t0d = self.given_parquet(
            "cln_t0d", V.get_contract("targets_0d_overture_res11"),
            [
                {"entity_id": "'ph_1'", "entity_role": "'POI'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "label": "'Ph'", "target_res11": hub_r11, "target_res9": hub_r9, "target_res8": h3_int.cell_to_parent(hub_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 5.0, "x_3812": ox + 1200.0, "y_3812": oy, "lon": h_lon, "lat": h_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'600:2500'", "tc_s_m": "'1200:4500'", "auto_s_m": "'600:4500'"},
                {"entity_id": "'sncb_1'", "entity_role": "'POI'", "tuple_slug": "'stop_sncb__stop_rail'", "label": "'Gare'", "target_res11": hub_r11, "target_res9": hub_r9, "target_res8": h3_int.cell_to_parent(hub_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 0.0, "x_3812": ox + 1200.0, "y_3812": oy, "lon": h_lon, "lat": h_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'900:3500'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:6000'"},
                {"entity_id": "'sncb_20k'", "entity_role": "'POI'", "tuple_slug": "'stop_sncb__stop_rail'", "label": "'Gare20k'", "target_res11": near20_r11, "target_res9": h3_int.cell_to_parent(near20_r11, 9), "target_res8": h3_int.cell_to_parent(near20_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 0.0, "x_3812": ox + 20000.0, "y_3812": oy, "lon": 4.6300, "lat": 50.8466, "walk_s_m": "'900:1200'", "bike_s_m": "'900:3500'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:6000'"},
                {"entity_id": "'sncb_120k'", "entity_role": "'POI'", "tuple_slug": "'stop_sncb__stop_rail'", "label": "'Gare120k'", "target_res11": far120_r11, "target_res9": h3_int.cell_to_parent(far120_r11, 9), "target_res8": h3_int.cell_to_parent(far120_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 0.0, "x_3812": ox + 120000.0, "y_3812": oy, "lon": 6.0500, "lat": 50.8466, "walk_s_m": "'900:1200'", "bike_s_m": "'900:3500'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:6000'"},
            ],
            filename="targets_0d_overture_res11.parquet",
        )
        p_t1d = self.given_parquet("cln_t1d", V.get_contract("ov_targets_1d_line_res11"), [], filename="ov_targets_1d_line_res11.parquet")
        p_t2s1 = self.given_parquet("cln_t2s1", V.get_contract("ov_targets_2d_single_street"), [], filename="ov_targets_2d_single_street.parquet")
        p_t2sn = self.given_parquet("cln_t2sn", V.get_contract("ov_targets_2d_multi_street"), [], filename="ov_targets_2d_multi_street.parquet")
        p_ovnms = self.given_parquet(
            "cln_ovnms", V.get_contract("ov_elected_nms_poles_res11"),
            [{"pole_id": "'nms_n3_urban_core_hub__h1'", "pole_stratum_slug": "'nms_n3_urban_core_hub'", "routing_stratum": "'STRATUM_3_CATCHMENT_R9'", "level_id": "'N3'", "elected_cell_h3": hub_r9, "elected_h3_res": 9, "selection_regime": "'URBAN_ABS'", "r3_score_raw": 80.0, "r3_score_aff": 80.0, "r3_score_loco": 80.0, "entity_count_in_ring3": 80, "target_res11": hub_r11, "target_res9": hub_r9, "target_res8": h3_int.cell_to_parent(hub_r11, 8), "d_tgt_offset_m": 0.0, "x_3812": ox + 1200.0, "y_3812": oy, "lon": h_lon, "lat": h_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'900:3500'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:6000'", "knn_quota": 1, "knn_safety_margin": 1}],
            filename="ov_elected_nms_poles_res11.parquet",
        )
        p_n3 = self.given_parquet("cln_n3", V.get_contract("overture_n3_cell_masses_res9"), [{"h3_res9": o1_r9, "h3_res8": o1_r8, "h3_res6": t1_r6, "entity_cnt": 60, "local_raw": 60.0, "local_aff": 60.0, "local_loco": 60.0}], filename="overture_n3_cell_masses_res9.parquet")
        stop_rows = [
            {"id": f"'stib_{i}'", "geometry": f"ST_Multi(ST_GeomFromText('POINT({o1_lon:.6f} {o1_lat:.6f})'))", "theme": "'transit'", "type": "'stop'", "version": "1::INTEGER", "bbox": f"{{'xmin': {o1_lon}, 'ymin': {o1_lat}, 'xmax': {o1_lon}, 'ymax': {o1_lat}}}", "update_time": "'2026-12-04T08:00:00'", "misc": f"{{'operator': 'STIB', 'name': 'S{i}', 'stop_code': '{i}', 'route_type': 'stop_bus', 'route_types': ['stop_bus']::VARCHAR[]}}"}
            for i in range(8)
        ]
        p_stops = self.given_parquet("cln_stops", ParquetContractValidator.get_transit_stop_baseline_contract(), stop_rows, filename="transit_stop_baseline.parquet")

        pyr_c = V.get_contract("valhalla_isochrones_pyramid")
        p_sh_1 = self.given_parquet("cln_sh1", pyr_c, [{"origin_h3": o1_r8, "origin_res": 8, "target_h3": hub_r9, "target_res": 9, "mode": "'auto'", "min_contour_min": 10}], filename="sh1.parquet")
        p_sh_2 = self.given_parquet("cln_sh2", pyr_c, [{"origin_h3": o2_r8, "origin_res": 8, "target_h3": hub_r9, "target_res": 9, "mode": "'auto'", "min_contour_min": 15}], filename="sh2.parquet")
        p_tr_1 = self.given_parquet("cln_tr1", pyr_c, [{"origin_h3": o1_r9, "origin_res": 9, "target_h3": hub_r9, "target_res": 9, "mode": "'transit'", "min_contour_min": 20}], filename="tr1.parquet")
        p_tr_2 = self.given_parquet("cln_tr2", pyr_c, [{"origin_h3": o2_r9, "origin_res": 9, "target_h3": hub_r9, "target_res": 9, "mode": "'transit'", "min_contour_min": 30}], filename="tr2.parquet")
        Path(v3_paths["shared_isochrones_dir"]).mkdir(parents=True, exist_ok=True)
        Path(v3_paths["transit_isochrones_dir"]).mkdir(parents=True, exist_ok=True)
        (Path(v3_paths["shared_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t1_hex, "isochrones_shared", str(v3_paths["osm_graph_hash"]))).write_bytes(p_sh_1.read_bytes())
        (Path(v3_paths["shared_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t2_hex, "isochrones_shared", str(v3_paths["osm_graph_hash"]))).write_bytes(p_sh_2.read_bytes())
        (Path(v3_paths["transit_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t1_hex, "isochrones_transit", str(v3_paths["gtfs_bundle_hash"]))).write_bytes(p_tr_1.read_bytes())
        (Path(v3_paths["transit_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t2_hex, "isochrones_transit", str(v3_paths["gtfs_bundle_hash"]))).write_bytes(p_tr_2.read_bytes())

        ov_exprs = {"ov_origins_res11": f"read_parquet('{p_orig.as_posix()}')", "targets_0d_overture_res11": f"read_parquet('{p_t0d.as_posix()}')", "ov_targets_1d_line_res11": f"read_parquet('{p_t1d.as_posix()}')", "ov_targets_2d_single_street": f"read_parquet('{p_t2s1.as_posix()}')", "ov_targets_2d_multi_street": f"read_parquet('{p_t2sn.as_posix()}')", "ov_elected_nms_poles_res11": f"read_parquet('{p_ovnms.as_posix()}')", "overture_n3_cell_masses_res9": f"read_parquet('{p_n3.as_posix()}')"}
        out_tables = {"targets_0d_transit_res11": "t_cln_0d", "elected_nms_poles_infra_res11": "t_cln_nms"}
        lin_hashes = {"overture_origins_hash": "1234567890abcdef", "overture_targets_hash": "fedcba0987654321"}
        http_calls: List[str] = []

        def _fake_matrix(_u: Any, mode: str, srcs: List[Any], tgts: List[Tuple[int, float, float]], *_a: Any, **_kw: Any) -> List[Tuple[int, int, str, int, int]]:
            http_calls.append(f"matrix:{mode}")
            return [(int(s[0]), int(t[0]), mode, 200, 1500) for s in srcs for t in tgts if int(s[0]) != int(t[0])]

        def _fake_route(url: str, json: Dict[str, Any], timeout: Any = 30) -> MagicMock:  # noqa: A002
            http_calls.append(f"route:{json['costing']}")
            return MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 540, "length": 1.8}}})

        def _live_temp_objects() -> Set[str]:
            tbls = {str(r[0]) for r in self.db.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
            vws = {str(r[0]) for r in self.db.execute("SELECT view_name FROM duckdb_views() WHERE NOT internal").fetchall()}
            return tbls | vws

        forbidden_all = {
            "tmp_nms_k3_pairs", "tmp_ring3_expansion_pairs", "tmp_infra_nms_cell_masses", "tmp_infra_n3_ov_masses",
            "v_stage50_http_delta", "v_stage50_cand", "tmp_stage50_delta", "tmp_infra_wave_origins", "tmp_infra_halo_r6",
            "tmp_infra_iso_reach", "tmp_infra_macro_iso_reach", "tmp_infra_sparse_srcs_flat", "tmp_infra_sparse_tgts_flat",
            "tmp_infra_macro_srcs_flat", "tmp_infra_macro_tgts_flat", "tmp_infra_macro_parents", "tmp_infra_probe_iso_tc60",
            "tmp_infra_wave_macro_auto", "tmp_infra_probe_parents", "tmp_infra_probe_reps", "tmp_infra_probe_plan",
            "tmp_infra_probe_http_res", "tmp_infra_wave_probes_final", "tmp_infra_macro_all_targets",
            "tmp_infra_macro_radii", "tmp_infra_all_origins",
        }
        leak_prefixes = ("tmp_infra_", "tmp_ring3_", "tmp_stage50_", "tmp_iso_")

        # (3) Cold multi-wave run: Stage 50 then Stage 55 -> 0 leaked temp objects, permanent outputs & ASCII reports intact
        rep50, rep55 = sb / "run_cold_50", sb / "run_cold_55"
        with patch("core.logic_infra_build_routing_pillars.call_valhalla_matrix_batch", side_effect=_fake_matrix), \
             patch("requests.Session.post", side_effect=_fake_route):
            res50 = proc.process_build_routing_pillars(ov_exprs, f"read_parquet('{p_stops.as_posix()}')", out_tables, lin_hashes, required_tiles=[t1_hex, t2_hex, sent_hex], reports_out_dir=rep50)
            live50 = _live_temp_objects()
            assert not (live50 & forbidden_all) and not [n for n in live50 if n.startswith(leak_prefixes)]
            res55 = proc55.process_build_transit_probes(ov_exprs, "t_cln_0d", "t_cln_nms", lin_hashes, required_tiles=[t1_hex, t2_hex, sent_hex], reports_out_dir=rep55)
        live_cold = _live_temp_objects()
        assert not (live_cold & forbidden_all), f"Leaked Stage 50/55 objects after cold run: {sorted(live_cold & forbidden_all)}"
        assert not [n for n in live_cold if n.startswith(leak_prefixes)]
        assert int((self.db.execute("SELECT COUNT(*) FROM t_cln_0d").fetchone() or (0,))[0]) == 8 and int((self.db.execute("SELECT COUNT(*) FROM t_cln_nms").fetchone() or (0,))[0]) >= 1
        assert res50["sparse"]["complete_tiles"] == 3 and res55["probes"]["complete_tiles"] == 3
        assert (rep50 / "reports/01_report_infra_routing_pillars.txt").is_file() and "PROBE_COMPLETE_N_OF_N" in (rep50 / "reports/01_report_infra_routing_pillars.txt").read_text(encoding="utf-8")
        assert (rep55 / "reports/01_report_infra_transit_probes.txt").is_file() and "PROBE_TRANSIT_VS_AUTO_HUB_RATIO" in (rep55 / "reports/01_report_infra_transit_probes.txt").read_text(encoding="utf-8")

        # (4) Idempotent run (Stage 50 + Stage 55, 0 active waves, 0 HTTP): 0 leaked transient objects
        http_calls.clear()
        with patch("core.logic_infra_build_routing_pillars.call_valhalla_matrix_batch", side_effect=_fake_matrix), \
             patch("requests.Session.post", side_effect=_fake_route):
            res_i50 = proc.process_build_routing_pillars(ov_exprs, f"read_parquet('{p_stops.as_posix()}')", out_tables, lin_hashes, required_tiles=[t1_hex, t2_hex, sent_hex])
            res_i55 = proc55.process_build_transit_probes(ov_exprs, "t_cln_0d", "t_cln_nms", lin_hashes, required_tiles=[t1_hex, t2_hex, sent_hex])
        live_idemp = _live_temp_objects()
        assert len(http_calls) == 0 and res_i50["sparse"]["skipped_tiles"] == 3 and res_i55["probes"]["skipped_tiles"] == 3
        assert not (live_idemp & forbidden_all) and not [n for n in live_idemp if n.startswith(leak_prefixes)]

        # (5) try/finally resilience on exception in Stage 50 wave 50.2 (boom_50_2) & Stage 55 wave 55.1 (boom_55_1)
        proc_f = InfraBuildRoutingPillarsProcessor(self.db, config=dict(cfg, **{"infra_build_routing_pillars.force_rebuild_pillars": True}))
        wave502_objs = {"v_stage50_http_delta", "v_stage50_cand", "tmp_stage50_delta", "tmp_infra_wave_origins", "tmp_infra_halo_r6", "tmp_infra_iso_reach", "tmp_infra_sparse_srcs_flat", "tmp_infra_sparse_tgts_flat", "tmp_infra_macro_parents"}
        with patch("core.logic_infra_build_routing_pillars.call_valhalla_matrix_batch", side_effect=RuntimeError("boom_50_2")), \
             pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-27\]"):
            proc_f.process_build_routing_pillars(ov_exprs, f"read_parquet('{p_stops.as_posix()}')", out_tables, lin_hashes, required_tiles=[t1_hex, t2_hex])
        assert not (_live_temp_objects() & wave502_objs) and not any((sb / "temp_spill").iterdir())

        proc55_f = InfraBuildTransitProbesProcessor(self.db, config=dict(cfg, **{"infra_build_transit_probes.force_rebuild_transit_probes": True}))
        wave551_objs = {"tmp_infra_wave_origins", "tmp_infra_probe_iso_tc60", "tmp_infra_wave_macro_auto", "tmp_infra_probe_parents", "tmp_infra_probe_reps", "tmp_infra_probe_plan", "tmp_infra_probe_http_res", "tmp_infra_wave_probes_final", "tmp_infra_macro_all_targets", "tmp_infra_macro_radii", "tmp_infra_all_origins"}
        with patch("requests.Session.post", side_effect=RuntimeError("boom_55_1")), \
             pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-27\]"):
            proc55_f.process_build_transit_probes(ov_exprs, "t_cln_0d", "t_cln_nms", lin_hashes, required_tiles=[t1_hex, t2_hex])
        assert not (_live_temp_objects() & wave551_objs)

        # (6) Multi-tile wave_size=2 1-pass h3_res6 partitioning + 50.3 spatial bbox filter (20km kept, 120km excluded) + pre_partitioned=False compat
        proc_w2 = InfraBuildRoutingPillarsProcessor(self.db, config=dict(cfg, **{"infra_build_routing_pillars.h3_res6_wave_size": 2, "infra_build_routing_pillars.force_rebuild_pillars": True}))
        with patch("core.logic_infra_build_routing_pillars.call_valhalla_matrix_batch", side_effect=_fake_matrix):
            res_w2 = proc_w2.process_build_routing_pillars(ov_exprs, f"read_parquet('{p_stops.as_posix()}')", out_tables, lin_hashes, required_tiles=[t1_hex, t2_hex, sent_hex])
        assert res_w2["sparse"]["complete_tiles"] == 3 and res_w2["macro"]["complete_tiles"] == 3 and not any((sb / "temp_spill").iterdir())
        assert not (_live_temp_objects() & forbidden_all)
        oh = str(v3_paths["osm_graph_hash"])
        sp1 = Path(v3_paths["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(t1_hex, "edges_res11", oh)
        sp2 = Path(v3_paths["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(t2_hex, "edges_res11", oh)
        mc1 = Path(v3_paths["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(t1_hex, "macro_edges_res9", oh)
        mc2 = Path(v3_paths["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(t2_hex, "macro_edges_res9", oh)
        assert {h3_int.cell_to_parent(int(r[0]), 6) for r in self.db.execute(f"SELECT DISTINCT origin_res11 FROM read_parquet('{sp1.as_posix()}')").fetchall()} == {t1_r6}
        assert {h3_int.cell_to_parent(int(r[0]), 6) for r in self.db.execute(f"SELECT DISTINCT origin_res11 FROM read_parquet('{sp2.as_posix()}')").fetchall()} == {t2_r6}
        mc_tgts = {int(r[0]) for p in (mc1, mc2) for r in self.db.execute(f"SELECT DISTINCT target_res11 FROM read_parquet('{p.as_posix()}')").fetchall()}
        assert near20_r11 in mc_tgts and far120_r11 not in mc_tgts
        self.given_table("tmp_compat_delta", {"origin_res11": "BIGINT", "target_res11": "BIGINT", "mode": "VARCHAR", "travel_time_sec": "INTEGER", "network_dist_m": "INTEGER"}, [
            {"origin_res11": o1_r11, "target_res11": hub_r11, "mode": "'auto'", "travel_time_sec": 180, "network_dist_m": 1100},
            {"origin_res11": o2_r11, "target_res11": hub_r11, "mode": "'auto'", "travel_time_sec": 210, "network_dist_m": 1300},
        ])
        _, compat_p = proc_w2.upsert_v3_pillar_tile_atomic(v3_paths, "edges_res11", t1_hex, "origin_res11", "tmp_compat_delta", {**lin_hashes, "routing_cfg_hash": h_64}, force_rebuild=True, pre_partitioned=False)
        assert [int(r[0]) for r in self.db.execute(f"SELECT origin_res11 FROM read_parquet('{compat_p.as_posix()}')").fetchall()] == [o1_r11]
