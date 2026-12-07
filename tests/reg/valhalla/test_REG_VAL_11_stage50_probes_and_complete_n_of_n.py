# tests/reg/valhalla/test_REG_VAL_11_stage50_probes_and_complete_n_of_n.py

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq

from config.settings import load_config
from core.logic_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Processor
from core.logic_infra_build_routing_pillars import InfraBuildRoutingPillarsProcessor
from core.logic_infra_build_transit_probes import InfraBuildTransitProbesProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths, write_valhalla_v3_manifests_atomic
from executors.exec_infra_build_routing_pillars import InfraBuildRoutingPillarsExecutor
from tests.base_test import BaseValhallaTest
from tools.build_transit_baseline import TransitBaselineTool


class TestRegVal11Stage50ProbesAndCompleteNOfN(BaseValhallaTest):
    """[REG-VAL-06], [REG-VAL-11], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-50] & [GLOBAL-ARC-52] Stage 50/55 split probes, Complete=N/N & manifest."""

    def test_REG_VAL_11_stage50_probes_and_complete_n_of_n(self) -> None:
        V = ParquetContractValidator()
        cfg: Dict[str, Any] = dict(load_config(apply_override=False))
        sb = self.tmp_path / "s50_p45_sb"
        pbf_p = sb / "osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True); pbf_p.write_bytes(b"STAGE50_P45_MOCK_PBF_" * 64)
        (sb / "gtfs").mkdir(parents=True, exist_ok=True)
        cfg.update({
            "global.valhalla_osm_pbf_path": pbf_p.as_posix(), "global.gtfs_root_dir": (sb / "gtfs").as_posix(),
            "global.valhalla_cache_dir": (sb / "valhalla_cache").as_posix(), "global.infra_manifest_path": (sb / "manifests/infra_manifest.json").as_posix(),
            "global.infra_maps_dir": (sb / "maps").as_posix(), "global.overture_base_dir": (sb / "overture").as_posix(),
            "global.active_toi": "uccle_churchill", "global.active_gtfs_profile": "benelux_fr_de__gtfs_peak",
            "infra_build_routing_pillars.h3_res6_wave_size": 4, "infra_build_routing_pillars.valhalla_io_workers": 2,
            "infra_build_routing_pillars.isochrone_prefilter_ring_k": 0, "infra_build_isochrones_res9.prune_obsolete_cache": False,
            "infra_build_transit_probes.h3_res6_wave_size": 4, "infra_build_transit_probes.valhalla_io_workers": 2,
            "infra_build_transit_probes.prune_obsolete_cache": False,
        })
        v3_peak = resolve_valhalla_v3_cache_paths(cfg)
        cfg_off = dict(cfg, **{"global.active_gtfs_profile": "benelux_fr_de__gtfs_offpeak"})
        v3_off = resolve_valhalla_v3_cache_paths(cfg_off)

        # Build 3 distinct block_res8 inside 1 active H3 Res 6 tile (Blocks A, B, C) + 1 offshore sentinel tile
        o_r11_a1 = h3_int.latlng_to_cell(50.8126, 4.3547, 11)
        t_r6 = h3_int.cell_to_parent(o_r11_a1, 6); t_hex = f"{t_r6:x}"
        sent_r6 = next(c for c in sorted(h3_int.grid_disk(t_r6, 1)) if c != t_r6); sent_hex = f"{sent_r6:x}"
        r8_children = sorted(h3_int.cell_to_children(t_r6, 8))
        blk_a, blk_b, blk_c = r8_children[0], r8_children[1], r8_children[2]
        r9_a1, r9_a2 = sorted(h3_int.cell_to_children(blk_a, 9))[:2]
        r9_b, r9_c = sorted(h3_int.cell_to_children(blk_b, 9))[0], sorted(h3_int.cell_to_children(blk_c, 9))[0]
        o_a1, o_a2 = sorted(h3_int.cell_to_children(r9_a1, 11))[0], sorted(h3_int.cell_to_children(r9_a2, 11))[0]
        o_b, o_c = sorted(h3_int.cell_to_children(r9_b, 11))[0], sorted(h3_int.cell_to_children(r9_c, 11))[0]
        hub_r9 = sorted(h3_int.cell_to_children(r8_children[3], 9))[0]
        hub_r11 = sorted(h3_int.cell_to_children(hub_r9, 11))[0]
        ox, oy = 3920000.0, 3090000.0

        def _orig_row(o11: int, dx: float, n_r12: int) -> Dict[str, Any]:
            lat, lon = h3_int.cell_to_latlng(o11)
            return {
                "origin_res11": o11, "anchor_res12": sorted(h3_int.cell_to_children(o11, 12))[0],
                "h3_res10": h3_int.cell_to_parent(o11, 10), "h3_res9": h3_int.cell_to_parent(o11, 9),
                "h3_res8": h3_int.cell_to_parent(o11, 8), "h3_res7": h3_int.cell_to_parent(o11, 7),
                "h3_res6": t_r6, "segment_id": "'s1'", "road_class": "'residential'", "flow_direction": "'TWOWAY'",
                "is_true_intersection": True, "n_child_res12": n_r12, "x_3812": ox + dx, "y_3812": oy, "lon": lon, "lat": lat,
            }

        p_orig = self.given_parquet(
            "p45_orig", V.get_contract("ov_origins_res11"),
            [_orig_row(o_a1, 0.0, 5), _orig_row(o_a2, 120.0, 2), _orig_row(o_b, 300.0, 3), _orig_row(o_c, 600.0, 3)],
            filename="ov_origins_res11.parquet",
        )
        h_lat, h_lon = h3_int.cell_to_latlng(hub_r11)
        p_t0d = self.given_parquet(
            "p45_t0d", V.get_contract("targets_0d_overture_res11"),
            [{"entity_id": "'sncb_1'", "entity_role": "'POI'", "tuple_slug": "'stop_sncb__stop_rail'", "label": "'Gare'", "target_res11": hub_r11, "target_res9": hub_r9, "target_res8": h3_int.cell_to_parent(hub_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 0.0, "x_3812": ox + 3000.0, "y_3812": oy, "lon": h_lon, "lat": h_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'900:3500'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:6000'"}],
            filename="targets_0d_overture_res11.parquet",
        )
        p_t1d = self.given_parquet("p45_t1d", V.get_contract("ov_targets_1d_line_res11"), [], filename="ov_targets_1d_line_res11.parquet")
        p_t2s1 = self.given_parquet("p45_t2s1", V.get_contract("ov_targets_2d_single_street"), [], filename="ov_targets_2d_single_street.parquet")
        p_t2sn = self.given_parquet("p45_t2sn", V.get_contract("ov_targets_2d_multi_street"), [], filename="ov_targets_2d_multi_street.parquet")
        p_ov_nms = self.given_parquet(
            "p45_ovnms", V.get_contract("ov_elected_nms_poles_res11"),
            [{"pole_id": "'nms_n3_urban_core_hub__hub1'", "pole_stratum_slug": "'nms_n3_urban_core_hub'", "routing_stratum": "'STRATUM_3_CATCHMENT_R9'", "level_id": "'N3'", "elected_cell_h3": hub_r9, "elected_h3_res": 9, "selection_regime": "'URBAN_ABS'", "r3_score_raw": 80.0, "r3_score_aff": 80.0, "r3_score_loco": 80.0, "entity_count_in_ring3": 80, "target_res11": hub_r11, "target_res9": hub_r9, "target_res8": h3_int.cell_to_parent(hub_r11, 8), "d_tgt_offset_m": 0.0, "x_3812": ox + 3000.0, "y_3812": oy, "lon": h_lon, "lat": h_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'900:3500'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:6000'", "knn_quota": 1, "knn_safety_margin": 1}],
            filename="ov_elected_nms_poles_res11.parquet",
        )
        p_n3 = self.given_parquet("p45_n3", V.get_contract("overture_n3_cell_masses_res9"), [], filename="overture_n3_cell_masses_res9.parquet")
        p_stops = self.given_parquet(
            "p45_stops", ParquetContractValidator.get_transit_stop_baseline_contract(),
            [{"id": "'stib_1'", "geometry": f"ST_Multi(ST_GeomFromText('POINT({h_lon:.6f} {h_lat:.6f})'))", "theme": "'transit'", "type": "'stop'", "version": "1::INTEGER", "bbox": f"{{'xmin': {h_lon}, 'ymin': {h_lat}, 'xmax': {h_lon}, 'ymax': {h_lat}}}", "update_time": "'2026-12-04T08:00:00'", "misc": "{'operator': 'STIB', 'name': 'Stop0', 'stop_code': '1', 'route_type': 'stop_bus', 'route_types': ['stop_bus']::VARCHAR[]}"}],
            filename="transit_stop_baseline.parquet",
        )

        # Seed pyramid isochrones (shared + transit): ONLY r9_a1 and r9_c have hub_r9 in iso_transit(<=60m); r9_b is NOT in iso60!
        pyr_c = V.get_contract("valhalla_isochrones_pyramid")
        p_sh_iso = self.given_parquet("p45_sh_iso", pyr_c, [{"origin_h3": blk_a, "origin_res": 8, "target_h3": hub_r9, "target_res": 9, "mode": "'auto'", "min_contour_min": 10}], filename="sh_iso.parquet")
        p_tr_iso = self.given_parquet(
            "p45_tr_iso", pyr_c,
            [{"origin_h3": r9_a1, "origin_res": 9, "target_h3": hub_r9, "target_res": 9, "mode": "'transit'", "min_contour_min": 25}, {"origin_h3": r9_c, "origin_res": 9, "target_h3": hub_r9, "target_res": 9, "mode": "'transit'", "min_contour_min": 40}],
            filename="tr_iso.parquet",
        )
        p_empty_pyr = self.given_parquet("p45_emp_pyr", pyr_c, [], filename="emp_pyr.parquet")
        for vp in (v3_peak, v3_off):
            Path(vp["shared_isochrones_dir"]).mkdir(parents=True, exist_ok=True)
            Path(vp["transit_isochrones_dir"]).mkdir(parents=True, exist_ok=True)
            (Path(vp["shared_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t_hex, "isochrones_shared", str(vp["osm_graph_hash"]))).write_bytes(p_sh_iso.read_bytes())
            (Path(vp["shared_isochrones_dir"]) / format_h3_res6_v3_partition_filename(sent_hex, "isochrones_shared", str(vp["osm_graph_hash"]))).write_bytes(p_empty_pyr.read_bytes())
            (Path(vp["transit_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t_hex, "isochrones_transit", str(vp["gtfs_bundle_hash"]))).write_bytes(p_tr_iso.read_bytes())
            (Path(vp["transit_isochrones_dir"]) / format_h3_res6_v3_partition_filename(sent_hex, "isochrones_transit", str(vp["gtfs_bundle_hash"]))).write_bytes(p_empty_pyr.read_bytes())
            write_valhalla_v3_manifests_atomic(vp, table_updates={
                "shared_isochrones": {"dir": "shared_isochrones", "tiles": {t_hex: {"status": "complete", "rows": 1, "sentinel": False}, sent_hex: {"status": "complete", "rows": 0, "sentinel": True}}},
                "transit_isochrones": {"dir": "transit_isochrones", "tiles": {t_hex: {"status": "complete", "rows": 2, "sentinel": False}, sent_hex: {"status": "complete", "rows": 0, "sentinel": True}}},
            })

        route_calls: List[Tuple[str, float, float]] = []
        lat_c, _ = h3_int.cell_to_latlng(r9_c)

        def _fake_matrix(_u: Any, mode: str, srcs: List[Any], tgts: List[Tuple[int, float, float]], *_a: Any, **_kw: Any) -> List[Tuple[int, int, str, int, int]]:
            return [(int(s[0]), int(t[0]), mode, (100 if int(s[0]) == r9_c else 240), 3000) for s in srcs for t in tgts if int(s[0]) != int(t[0])]

        def _fake_route_post(url: str, json: Dict[str, Any], timeout: Any = 30) -> MagicMock:  # noqa: A002
            costing, loc = str(json["costing"]), json["locations"][0]
            route_calls.append((costing, float(loc["lat"]), float(loc["lon"])))
            t_val = 25000 if abs(float(loc["lat"]) - lat_c) < 1e-4 else 650
            return MagicMock(status_code=200, json=lambda v=t_val: {"trip": {"summary": {"time": v, "length": 3.0}}})

        ov_exprs = {"ov_origins_res11": f"read_parquet('{p_orig.as_posix()}')", "targets_0d_overture_res11": f"read_parquet('{p_t0d.as_posix()}')", "ov_targets_1d_line_res11": f"read_parquet('{p_t1d.as_posix()}')", "ov_targets_2d_single_street": f"read_parquet('{p_t2s1.as_posix()}')", "ov_targets_2d_multi_street": f"read_parquet('{p_t2sn.as_posix()}')", "ov_elected_nms_poles_res11": f"read_parquet('{p_ov_nms.as_posix()}')", "overture_n3_cell_masses_res9": f"read_parquet('{p_n3.as_posix()}')"}
        out_tables = {"targets_0d_transit_res11": "t_p45_0d", "elected_nms_poles_infra_res11": "t_p45_nms"}
        lin_hashes = {"overture_origins_hash": "aaaa1111bbbb2222", "overture_targets_hash": "cccc3333dddd4444"}
        rep50, rep55 = sb / "run_s50", sb / "run_s55"

        with patch("core.logic_infra_build_routing_pillars.call_valhalla_matrix_batch", side_effect=_fake_matrix), \
             patch("requests.Session.post", side_effect=_fake_route_post):
            proc50 = InfraBuildRoutingPillarsProcessor(self.db, config=cfg)
            res50 = proc50.process_build_routing_pillars(ov_exprs, f"read_parquet('{p_stops.as_posix()}')", out_tables, lin_hashes, required_tiles=[t_hex, sent_hex], reports_out_dir=rep50)
            assert "probes" not in res50 and len(route_calls) == 0 and "PROBE_COMPLETE_N_OF_N" in (rep50 / "reports/01_report_infra_routing_pillars.txt").read_text(encoding="utf-8")
            proc55 = InfraBuildTransitProbesProcessor(self.db, config=cfg)
            res55 = proc55.process_build_transit_probes(ov_exprs, "t_p45_0d", "t_p45_nms", lin_hashes, required_tiles=[t_hex, sent_hex], reports_out_dir=rep55)

        # (a)-(b) Verify 0 auto /route calls (100% reused from macro_edges_res9_cache!), 2 multimodal calls (A & C; B short-circuited), fan-out A1==A2, C clamped <=7200 & ratio<=50x
        assert all(c[0] == "multimodal" for c in route_calls) and len(route_calls) == 2
        assert res55["probes"]["macro_auto_reused"] == 3 and res55["probes"]["iso60_shortcircuited"] == 1
        assert res55["probes"]["extreme_ratio_cnt"] == 0 and res55["probes"]["max_tt_transit_s"] <= 7200.0
        pr_tile = Path(v3_peak["transit_probes_res9_dir"]) / format_h3_res6_v3_partition_filename(t_hex, "transit_probes_res9", str(v3_peak["gtfs_bundle_hash"]))
        pr_sent = Path(v3_peak["transit_probes_res9_dir"]) / format_h3_res6_v3_partition_filename(sent_hex, "transit_probes_res9", str(v3_peak["gtfs_bundle_hash"]))
        assert pr_tile.is_file() and pr_sent.is_file() and pq.read_metadata(pr_sent.as_posix()).num_rows == 0
        pr_map = {int(r[0]): (int(r[1]), int(r[2]), int(r[3]), float(r[4]), int(r[5])) for r in self.db.execute(f"SELECT parent_res9, hub_res11, tt_transit_hub_s, tt_auto_hub_s, tc_vs_car_ratio, d_auto_m FROM read_parquet('{pr_tile.as_posix()}')").fetchall()}
        assert set(pr_map.keys()) == {r9_a1, r9_a2, r9_b, r9_c}
        assert pr_map[r9_a1] == pr_map[r9_a2] and pr_map[r9_a1][1] == 650 and pr_map[r9_a1][2] == 240
        assert pr_map[r9_b][1] <= 7200 and pr_map[r9_b][3] <= 50.0 and pr_map[r9_c][1] <= 5000 and pr_map[r9_c][3] <= 50.0
        assert "PROBE_TRANSIT_VS_AUTO_HUB_RATIO" in (rep55 / "reports/01_report_infra_transit_probes.txt").read_text(encoding="utf-8")

        # (a2) Intrinsic grain invariant across active_toi + hub_res11=0 fallback (900s, ratio=1.0)
        p_empty_t0d = self.given_parquet("p45_emp_t0d", V.get_contract("targets_0d_overture_res11"), [], filename="emp_t0d.parquet")
        p_empty_nms = self.given_parquet("p45_emp_nms", V.get_contract("ov_elected_nms_poles_res11"), [], filename="emp_nms.parquet")
        cfg_nohub = dict(cfg, **{"global.active_toi": "brussels", "infra_build_transit_probes.force_rebuild_transit_probes": True})
        with patch("requests.Session.post", side_effect=_fake_route_post):
            InfraBuildTransitProbesProcessor(self.db, config=cfg_nohub).process_build_transit_probes(dict(ov_exprs, targets_0d_overture_res11=f"read_parquet('{p_empty_t0d.as_posix()}')", ov_elected_nms_poles_res11=f"read_parquet('{p_empty_nms.as_posix()}')"), "t_p45_0d", "t_p45_nms", lin_hashes, required_tiles=[t_hex])
        nohub_rows = self.db.execute(f"SELECT hub_res11, tt_transit_hub_s, tt_auto_hub_s, tc_vs_car_ratio FROM read_parquet('{pr_tile.as_posix()}')").fetchall()
        assert len(nohub_rows) == 4 and all(r == (0, 900, 900, 1.0) for r in nohub_rows)

        # (c) Re-run Stage 55 with hubs, verify idempotence (0 HTTP on 2nd run), sentinel Complete=2/2 & peak vs offpeak isolation
        with patch("requests.Session.post", side_effect=_fake_route_post):
            InfraBuildTransitProbesProcessor(self.db, config=dict(cfg, **{"infra_build_transit_probes.force_rebuild_transit_probes": True})).process_build_transit_probes(ov_exprs, "t_p45_0d", "t_p45_nms", lin_hashes, required_tiles=[t_hex, sent_hex])
            route_calls.clear()
            res_idemp = proc55.process_build_transit_probes(ov_exprs, "t_p45_0d", "t_p45_nms", lin_hashes, required_tiles=[t_hex, sent_hex])
            assert len(route_calls) == 0 and res_idemp["probes"]["skipped_tiles"] == 2
            res_off = InfraBuildTransitProbesProcessor(self.db, config=cfg_off).process_build_transit_probes(ov_exprs, "t_p45_0d", "t_p45_nms", lin_hashes, required_tiles=[t_hex, sent_hex])
        assert res_off["probes"]["complete_tiles"] == 2 and (Path(v3_off["transit_probes_res9_dir"]) / format_h3_res6_v3_partition_filename(t_hex, "transit_probes_res9", str(v3_off["gtfs_bundle_hash"]))).is_file()
        pm_pk = json.loads(Path(v3_peak["profile_manifest_path"]).read_text(encoding="utf-8"))
        assert pm_pk["tables"]["transit_probes_res9_cache"]["is_complete_n_of_n"] is True and pm_pk["tables"]["transit_probes_res9_cache"]["tiles"][sent_hex]["sentinel"] is True

        # (d) make infra-cache-status (render_infra_cache_status) on h3_res6_v3 -> Complete = 2/2 across 4 tables
        with patch("tools.mixins.build_transit_baseline.mixin_infra_cache_admin.compute_toi_required_h3_res6", return_value=[t_hex, sent_hex]):
            st_v3 = TransitBaselineTool.render_infra_cache_status(cfg, profile_id="benelux_fr_de__gtfs_peak", toi_name="uccle_churchill")
        assert st_v3["cache_layout"] == "h3_res6_v3" and st_v3["complete_4_tables"] is True and st_v3["stale_hash_total"] == 0
        for tk in ("edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache", "valhalla_isochrones_pyramid", "shared_isochrones", "transit_isochrones"):
            assert st_v3["tables"][tk]["complete"] == 2 and st_v3["tables"][tk]["complete_n_of_n"] is True and st_v3["tables"][tk]["stale_hash"] == 0

        # (e) Stage 55 atomic infra_manifest.json publish + Stage 40 & Stage 50 deference
        pub = proc55.publish_stage50_infra_manifest(v3_peak, res55["lineage_hashes"], "INFRA_TEST_RUN_55", "2026-11-18.0", "brussels", stage_id="infra_build_transit_probes")
        im_p = Path(pub["infra_manifest_path"]); im_doc = json.loads(im_p.read_text(encoding="utf-8"))
        for req_k in ("overture_release", "overture_dataset", "overture_origins_hash", "overture_targets_hash", "routing_cfg_hash", "osm_graph_hash", "v3_tables_complete"):
            assert req_k in im_doc
        assert im_doc["overture_release"] == "2026-11-18.0" and im_doc["overture_dataset"] == "brussels" and im_doc["cache_layout"] == "h3_res6_v3"
        assert im_doc["compiled_h3_res6_tiles"] == sorted([t_hex, sent_hex]) and im_doc["v3_tables_complete"]["transit_probes_res9_cache"]["is_complete_n_of_n"] is True
        assert (im_p.parent / "profiles" / "benelux_fr_de__gtfs_peak.json").is_file() and list((im_p.parent / "revisions").glob("REV_*.json"))
        s40_proc = InfraBuildIsochronesRes9Processor(self.db, config=cfg)
        with patch("core.logic_infra_build_isochrones_res9.compute_toi_required_h3_res6", return_value=[t_hex, sent_hex]), \
             patch.object(s40_proc, "_inspect_pyramid_coverage", return_value=([], [t_hex, sent_hex], [sent_hex], 2.5, True)):
            s40_res = s40_proc.process_build_isochrones_res9(sb / "run_s40", sb / "out_s40", cache_layout="h3_res6_v3", publish_manifest=False)
        assert s40_res["infra_manifest_path"] == "deferred_to_stage50" and s40_res["status"] == "skipped_idempotent"
        assert "deferred_to_stage55" in Path(InfraBuildRoutingPillarsExecutor.__module__.replace(".", "/") + ".py").read_text(encoding="utf-8")
