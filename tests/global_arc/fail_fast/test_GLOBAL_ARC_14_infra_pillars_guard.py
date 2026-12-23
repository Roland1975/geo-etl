# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_infra_pillars_guard.py

import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List
from unittest.mock import patch
import h3.api.basic_int as h3_int
import pytest

from core.logic_infra_build_routing_pillars import InfraBuildRoutingPillarsProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_pillars_guard import compute_infra_routing_cfg_hash, resolve_infra_v3_table_expr, verify_infra_v3_pillars_preflight
from core.utils.utils_dag_routing import resolve_overture_v3_routing_path
from core.utils.dag.infra_preflight_guard import verify_infra_preflight
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths, write_valhalla_v3_manifests_atomic
from tests.base_test import BaseValhallaTest


class TestGlobalArc14InfraPillarsGuard(BaseValhallaTest):
    """[GLOBAL-ARC-14], [GLOBAL-ARC-43], [REG-VAL-11] & [REG-VAL-12] O(1) INFRA v3 pillars preflight & 0-HTTP ISO guard."""

    def test_GLOBAL_ARC_14_infra_pillars_guard(self, caplog: pytest.LogCaptureFixture) -> None:
        cfg: Dict[str, Any] = dict(self.config)
        infra_root, ov_root = self.tmp_path / "data" / "infra", self.tmp_path / "data" / "in" / "overture"
        osm_rel, gtfs_rel, ov_rel = str(cfg["global.osm_release"]).strip().strip('"').strip("'"), str(cfg["global.gtfs_release"]).strip().strip('"').strip("'"), "2026-11-18.0"
        cfg.update({
            "global.active_toi": "uccle_churchill", "global.overture_release": ov_rel, "global.overture_source_dataset": "brussels",
            "global.output_base_dir": (self.tmp_path / "data" / "runs").as_posix(),
            "global.infra_manifest_path": (infra_root / "manifests" / "infra_manifest.json").as_posix(),
            "global.valhalla_tiles_base_dir": (infra_root / "valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (infra_root / "valhalla_cache").as_posix(),
            "global.transit_baseline_dir": (infra_root / "transit_baseline").as_posix(),
            "global.overture_base_dir": ov_root.as_posix(), "global.overture_manifest_path": (ov_root / "overture_manifest.json").as_posix(),
            "route_valhalla_sparse_res11.use_isochrones_prefilter": True, "build_wide_feature_table_res12.use_isochrones_res9_mask": True,
        })

        # 1) compute_infra_routing_cfg_hash determinism, Stage 50 parity & sensitivity (INI + CSV)
        live_rcfg = compute_infra_routing_cfg_hash(cfg)
        assert re.match(r"^[0-9a-f]{16}$", live_rcfg) and compute_infra_routing_cfg_hash(cfg) == live_rcfg
        assert live_rcfg == InfraBuildRoutingPillarsProcessor(self.db, config=cfg).load_stage50_cfgs_and_sources()["routing_cfg_hash"]
        assert compute_infra_routing_cfg_hash(dict(cfg, **{"infra_build_routing_pillars.sparse_halo_ring_k": 9})) != live_rcfg
        mod_csv = self.tmp_path / "road_magnets_mod.csv"
        mod_csv.write_text(Path("config/csv/road_magnets_cfg.csv").read_text(encoding="utf-8") + "\n# tail\nservice_test,BE,true,false,99,20,1.0,false,false,false,false,1.0,1.0,1.0,1.0,test\n", encoding="utf-8")
        assert compute_infra_routing_cfg_hash(dict(cfg, **{"infra_build_routing_pillars.road_magnets_cfg_csv": mod_csv.as_posix()})) != live_rcfg

        # 2) Build complete h3_res6_v3 sandbox (uccle_churchill = 3 tiles, tile[2] = ZSTD 0-row sentinel)
        ci, v3p = resolve_valhalla_cache_paths(cfg), resolve_valhalla_v3_cache_paths(cfg)
        live_tiles, live_bundle, live_prof, live_osm = str(ci["tiles_hash"]), str(ci["gtfs_bundle_hash"]), str(ci["profile_id"]), str(v3p["osm_graph_hash"])
        req_tiles: List[str] = compute_toi_required_h3_res6(cfg, toi_slug="uccle_churchill")
        assert len(req_tiles) == 3

        tiles_dir = infra_root / "valhalla_tiles" / live_tiles
        tiles_dir.mkdir(parents=True, exist_ok=True)
        (tiles_dir / "valhalla_tiles_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": live_tiles, "graph_hash": live_tiles, "gtfs_bundle_hash": live_bundle}), encoding="utf-8")
        os.symlink(live_tiles, infra_root / "valhalla_tiles" / "active")
        ci["profile_cache_dir"].mkdir(parents=True, exist_ok=True)
        ci["manifest_path"].write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": live_tiles, "graph_fingerprint": live_tiles, "gtfs_bundle_hash": live_bundle, "tables": {}}), encoding="utf-8")
        ci["profile_manifest_path"].write_text(json.dumps({"schema_version": "infra_v3", "profile_id": live_prof, "tiles_hash": live_tiles, "gtfs_bundle_hash": live_bundle, "transit_reference_date": ci["transit_reference_date"], "transit_reference_time": ci["transit_reference_time"], "tables": {}}), encoding="utf-8")

        orig_h, tgt_h = "1111222233334444", "5555666677778888"
        ov_ds_dir = ov_root / ov_rel / "brussels"
        ov_ds_dir.mkdir(parents=True, exist_ok=True)
        ov_cap = self.tmp_path / "data" / "runs" / "overture" / f"OVERTURE_20261222T120000_{ov_rel}_brussels"
        (ov_cap / "derived" / "routing").mkdir(parents=True, exist_ok=True)
        ov_man_p = Path(cfg["global.overture_manifest_path"])
        ov_man_p.parent.mkdir(parents=True, exist_ok=True)
        ov_man_p.write_text(json.dumps({"schema_version": "overture_v3", "active_release": ov_rel, "datasets": {"brussels": {"schema_version": "overture_v3", "derived_run_id": ov_cap.name}}}), encoding="utf-8")
        ov_ds_man = ov_ds_dir / "dataset_manifest.json"
        ov_ds_man.write_text(json.dumps({"schema_version": "overture_v3", "overture_origins_hash": orig_h, "overture_targets_hash": tgt_h}), encoding="utf-8")

        c11 = int(h3_int.latlng_to_cell(50.812, 4.355, 11))
        c9 = int(h3_int.cell_to_parent(c11, 9))
        p_sp = self.given_parquet("v3_sp", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), [{"origin_res11": c11, "target_res11": c11, "mode": "'pedestrian'", "travel_time_sec": 60, "network_dist_m": 80}], filename="v3_sp.parquet")
        p_sp0 = self.given_parquet("v3_sp0", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), [], filename="v3_sp0.parquet")
        p_sp_snap = self.given_parquet("v3_sp_snap", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), [{"origin_res11": c11, "target_res11": c11, "mode": "'pedestrian'", "travel_time_sec": 60, "network_dist_m": 80}], filename="v3_sp_snap.parquet", compression="SNAPPY")
        p_mc = self.given_parquet("v3_mc", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), [{"parent_res9": c9, "target_res11": c11, "mode": "'auto'", "travel_time_sec": 120, "network_dist_m": 800}], filename="v3_mc.parquet")
        p_mc0 = self.given_parquet("v3_mc0", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), [], filename="v3_mc0.parquet")
        p_pr = self.given_parquet("v3_pr", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), [{"parent_res9": c9, "hub_res11": c11, "tt_transit_hub_s": 400, "tt_auto_hub_s": 200, "tc_vs_car_ratio": 2.0, "d_auto_m": 1500}], filename="v3_pr.parquet")
        p_pr0 = self.given_parquet("v3_pr0", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), [], filename="v3_pr0.parquet")
        p_is = self.given_parquet("v3_is", ParquetContractValidator().get_contract("valhalla_isochrones_pyramid"), [{"origin_h3": c9, "origin_res": 9, "target_h3": c9, "target_res": 9, "mode": "'pedestrian'", "min_contour_min": 5}], filename="v3_is.parquet")
        p_is0 = self.given_parquet("v3_is0", ParquetContractValidator().get_contract("valhalla_isochrones_pyramid"), [], filename="v3_is0.parquet")

        t_specs = (
            ("edges_res11_cache", "edges_res11", Path(v3p["edges_res11_dir"]), live_osm, p_sp, p_sp0, True),
            ("macro_edges_res9_cache", "macro_edges_res9", Path(v3p["macro_edges_res9_dir"]), live_osm, p_mc, p_mc0, True),
            ("transit_probes_res9_cache", "transit_probes_res9", Path(v3p["transit_probes_res9_dir"]), live_bundle, p_pr, p_pr0, True),
            ("shared_isochrones", "isochrones_shared", Path(v3p["shared_isochrones_dir"]), live_osm, p_is, p_is0, False),
            ("transit_isochrones", "isochrones_transit", Path(v3p["transit_isochrones_dir"]), live_bundle, p_is, p_is0, False),
        )
        tbl_updates: Dict[str, Any] = {}
        lin = {"overture_origins_hash": orig_h, "overture_targets_hash": tgt_h, "routing_cfg_hash": live_rcfg}
        for tname, fkind, tdir, hsh, src_ok, src_0, with_hashes in t_specs:
            tdir.mkdir(parents=True, exist_ok=True); tmap: Dict[str, Any] = {}
            for idx, tile_hex in enumerate(req_tiles):
                is_sent = idx == 2
                dst = tdir / format_h3_res6_v3_partition_filename(tile_hex, fkind, hsh)
                dst.write_bytes((src_0 if is_sent else src_ok).read_bytes())
                tmap[tile_hex] = {"status": "complete", "rows": 0 if is_sent else 1, "size_bytes": dst.stat().st_size, "sentinel": is_sent, "overture_origins_hash": orig_h if with_hashes else "", "overture_targets_hash": tgt_h if with_hashes else "", "routing_cfg_hash": live_rcfg if with_hashes else ""}
            tbl_updates[tname] = {"tiles": tmap}
        write_valhalla_v3_manifests_atomic(v3p, table_updates=tbl_updates, lineage_hashes=lin)

        manifest_doc: Dict[str, Any] = {
            "schema_version": "infra_v3", "osm_bundle_id": str(ci["osm_bundle_id"]), "active_gtfs_profile": live_prof,
            "gtfs_bundle_hash": live_bundle, "tiles_hash": live_tiles, "graph_hash": live_tiles,
            "osm_graph_hash": live_osm, "v3_cache_layout": "h3_res6_v3",
            "overture_origins_hash": orig_h, "overture_targets_hash": tgt_h, "routing_cfg_hash": live_rcfg,
            "osm_release": osm_rel, "gtfs_release": gtfs_rel,
            "transit_reference_date": ci["transit_reference_date"], "transit_reference_time": ci["transit_reference_time"],
            "active_artifacts": {"valhalla_cache": ci["cache_dir"].as_posix(), "valhalla_profile_cache": ci["profile_cache_dir"].as_posix(), "valhalla_v3_cache": v3p["cache_dir"].as_posix(), "valhalla_v3_profile_cache": v3p["profile_cache_dir"].as_posix()},
        }
        man_p = Path(cfg["global.infra_manifest_path"])
        man_p.parent.mkdir(parents=True, exist_ok=True)
        man_p.write_text(json.dumps(manifest_doc), encoding="utf-8")

        # 3) Nominal 0-HTTP ISO v3 preflight (no legacy v2 dir required) & 5-table check without infra_targets
        iso_stages = ["route_valhalla_sparse_res11", "probe_regional_macro_routes", "backprop_tt_edges_res12", "compute_tt_matrix_res12", "build_wide_feature_table_res12"]
        with patch("tools.build_transit_baseline.TransitBaselineTool.check_valhalla_multimodal_health", side_effect=AssertionError("Valhalla HTTP forbidden in ISO v3")):
            res = verify_infra_preflight(cfg, iso_stages)
            assert res["valhalla_http_checked"] is False and res["v3_pillars_verified"] is True and res["isochrones_checked"] is True
            assert res["osm_graph_hash"] == live_osm and res["routing_cfg_hash"] == live_rcfg and res["overture_origins_hash"] == orig_h and res["overture_targets_hash"] == tgt_h
        res_p = verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        assert res_p["infra_targets_checked"] == 0 and res_p["tables_checked"] == ["edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache", "shared_isochrones", "transit_isochrones"]

        # 4) Fail-Fast O(1) rejections & v2 retro-compatibility
        v2_man = {k: v for k, v in manifest_doc.items() if k != "v3_cache_layout"}
        v2_res = verify_infra_v3_pillars_preflight(cfg, v2_man, iso_stages, require_v3=False)
        assert v2_res["v3_pillars_verified"] is False and v2_res["infra_targets_checked"] == 0
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            verify_infra_v3_pillars_preflight(cfg, v2_man, iso_stages, require_v3=True)

        sp_tile0 = Path(v3p["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(req_tiles[0], "edges_res11", live_osm)
        sp_tile2 = Path(v3p["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(req_tiles[2], "edges_res11", live_osm)
        sp_tile0_bak = sp_tile0.read_bytes()
        sp_tile0.unlink()
        with pytest.raises(FileNotFoundError, match=r'\[GLOBAL-ARC-14\].*\[REG-VAL-11\].*stages="40-55"'):
            verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        sp_tile0.write_bytes(b"corrupt_bytes")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        sp_tile0.write_bytes(p_sp_snap.read_bytes())
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[GLOBAL-ARC-43\].*\[REG-VAL-11\]"):
            verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        sp_tile0.write_bytes(sp_tile0_bak)

        cm_p = Path(v3p["manifest_path"])
        cm_bak = cm_p.read_text(encoding="utf-8")
        assert sp_tile2.is_file()
        for tile_i, patch_d in ((0, {"status": "partial"}), (2, {"sentinel": False, "rows": 5}), (0, {"routing_cfg_hash": "0000000000000000"})):
            cm_d = json.loads(cm_bak); cm_d["tables"]["edges_res11_cache"]["tiles"][req_tiles[tile_i]].update(patch_d)
            cm_p.write_text(json.dumps(cm_d), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
                verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        cm_p.write_text(cm_bak, encoding="utf-8")

        for drift_k, drift_v in (("osm_graph_hash", "deadbeef00000000"), ("routing_cfg_hash", "0000000000000000"), ("overture_origins_hash", "aaaaaaaaaaaaaaaa"), ("overture_targets_hash", "bbbbbbbbbbbbbbbb")):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
                verify_infra_v3_pillars_preflight(cfg, dict(manifest_doc, **{drift_k: drift_v}), iso_stages)
        ov_ds_bak = ov_ds_man.read_text(encoding="utf-8")
        ov_ds_man.write_text(json.dumps({"schema_version": "overture_v3", "overture_origins_hash": "ffffffffffffffff", "overture_targets_hash": tgt_h}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        # Capsule-first precedence: overture_manifest.json hashes supersede stale legacy dataset_manifest.json
        ov_man_bak = ov_man_p.read_text(encoding="utf-8")
        ov_man_p.write_text(json.dumps({"schema_version": "overture_v3", "active_release": ov_rel, "datasets": {"brussels": {"schema_version": "overture_v3", "derived_run_id": ov_cap.name, "overture_origins_hash": orig_h, "overture_targets_hash": tgt_h}}}), encoding="utf-8")
        assert verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)["overture_origins_hash"] == orig_h
        ov_man_p.write_text(json.dumps({"schema_version": "overture_v3", "active_release": ov_rel, "datasets": {"brussels": {"schema_version": "overture_v3", "derived_run_id": ov_cap.name, "overture_origins_hash": "eeeeeeeeeeeeeeee", "overture_targets_hash": tgt_h}}}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        ov_man_p.write_text(ov_man_bak, encoding="utf-8")
        ov_ds_man.write_text(ov_ds_bak, encoding="utf-8")

        # 5) resolve_infra_v3_table_expr, resolve_overture_v3_routing_path & O(1) infra_targets preflight + messages
        sp_expr, sp_paths = resolve_infra_v3_table_expr(cfg, "edges_res11_cache")
        assert sp_expr is not None and "hive_partitioning=false" in sp_expr and len(sp_paths) == 3
        pin_expr, pin_paths = resolve_infra_v3_table_expr(dict(cfg, **{"global.pinned_res6_scope": req_tiles[0]}), "edges_res11_cache")
        assert pin_expr is not None and len(pin_paths) == 1
        assert resolve_infra_v3_table_expr(cfg, "targets_0d_transit_res11") == (None, [])
        tr_p, pol_p = Path(v3p["targets_0d_transit_path"]), Path(v3p["elected_nms_poles_infra_path"])
        tr_p.parent.mkdir(parents=True, exist_ok=True)
        tr_p.write_bytes(p_sp.read_bytes()); pol_p.write_bytes(p_sp.read_bytes())
        tr_expr, tr_paths = resolve_infra_v3_table_expr(cfg, "targets_0d_transit_res11")
        assert tr_expr is not None and "hive_partitioning=false" in tr_expr and tr_paths == [tr_p]
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            resolve_infra_v3_table_expr(cfg, "unknown_v3_table")
        ov_orig_p = ov_cap / "derived" / "routing" / "ov_origins_res11.parquet"
        ov_orig_p.write_bytes(p_sp.read_bytes())
        assert resolve_overture_v3_routing_path(cfg, "ov_origins_res11.parquet") == ov_orig_p and resolve_overture_v3_routing_path(cfg, "missing_file.parquet") is None
        assert not (ov_ds_dir / "derived").exists()

        pm_p = Path(v3p["profile_manifest_path"])
        pm_d = json.loads(pm_p.read_text(encoding="utf-8"))
        pm_d["tables"]["infra_targets"] = {
            "targets_0d_transit_res11": {"filename": tr_p.name, "rows": 1, "size_bytes": tr_p.stat().st_size},
            "elected_nms_poles_infra_res11": {"filename": pol_p.name, "rows": 1, "size_bytes": pol_p.stat().st_size},
        }
        pm_p.write_text(json.dumps(pm_d), encoding="utf-8")
        with caplog.at_level(logging.INFO, logger="core.utils.dag.infra_pillars_guard"):
            res_it = verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        assert res_it["infra_targets_checked"] == 2 and "across 5 tables" in caplog.text and "infra_targets=2" in caplog.text
        tr_p.write_bytes(p_sp0.read_bytes())
        pm_d["tables"]["infra_targets"]["targets_0d_transit_res11"].update({"rows": 0, "size_bytes": tr_p.stat().st_size})
        pm_p.write_text(json.dumps(pm_d), encoding="utf-8")
        assert verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)["infra_targets_checked"] == 2
        tr_p.unlink()
        with pytest.raises(FileNotFoundError, match=r'\[GLOBAL-ARC-14\].*\[REG-VAL-11\].*stages="40-55"'):
            verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        for bad_bytes, r_val, sz_delta, err_re in (
            (p_sp.read_bytes(), 1, 1, r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"),
            (p_sp.read_bytes(), 99, 0, r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"),
            (b"corrupt_it", 1, 0, r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"),
            (p_sp_snap.read_bytes(), 1, 0, r"\[GLOBAL-ARC-14\].*\[GLOBAL-ARC-43\].*\[REG-VAL-11\]"),
        ):
            tr_p.write_bytes(bad_bytes)
            pm_d["tables"]["infra_targets"]["targets_0d_transit_res11"].update({"rows": r_val, "size_bytes": tr_p.stat().st_size + sz_delta})
            pm_p.write_text(json.dumps(pm_d), encoding="utf-8")
            with pytest.raises(ValueError, match=err_re):
                verify_infra_v3_pillars_preflight(cfg, manifest_doc, iso_stages)
        assert 'stages="40-45"' in Path("core/utils/dag/infra_preflight_guard.py").read_text(encoding="utf-8")
