# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_infra_preflight_fail_fast.py

import json
import os
from pathlib import Path
import shutil
from typing import Any, Dict
from unittest.mock import patch
import h3.api.basic_int as h3_int
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_preflight_guard import _load_and_verify_infra_manifest, infra_read_lock, verify_infra_preflight
from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_isochrone_mask import resolve_isochrones_res9_mask_info
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths, write_valhalla_v3_manifests_atomic
import main as main_mod
from tests.base_test import BaseValhallaTest


class TestGlobalArc14InfraPreflightFailFast(BaseValhallaTest):
    """[GLOBAL-ARC-14], [GLOBAL-ARC-52], [REG-GTFS-01], [REG-VAL-06], [REG-VAL-11] & [REG-VAL-12] INFRA->ISO Fail-Fast pre-flight contract."""

    def test_GLOBAL_ARC_14_infra_preflight_fail_fast(self) -> None:
        cfg: Dict[str, Any] = dict(self.config)
        infra_root = self.tmp_path / "data" / "infra"
        osm_rel = str(cfg["global.osm_release"]).strip().strip('"').strip("'")
        gtfs_rel = str(cfg["global.gtfs_release"]).strip().strip('"').strip("'")
        cfg.update({
            "global.output_base_dir": (self.tmp_path / "data" / "runs").as_posix(),
            "global.export_parquet": False,
            "global.infra_manifest_path": (infra_root / "manifests" / "infra_manifest.json").as_posix(),
            "global.valhalla_tiles_base_dir": (infra_root / "valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (infra_root / "valhalla_cache").as_posix(),
            "global.transit_baseline_dir": (infra_root / "transit_baseline").as_posix(), "global.overture_base_dir": (self.tmp_path / "ov").as_posix(),
            "global.active_toi": "brussels",
            "enrich_gtfs_layer_res12.enabled": True,
            "route_valhalla_sparse_res11.enabled": True,
            "route_valhalla_sparse_res11.use_isochrones_prefilter": True,
            "build_wide_feature_table_res12.enabled": True,
            "build_wide_feature_table_res12.use_isochrones_res9_mask": True,
            "probe_regional_macro_routes.enabled": True,
        })

        ci = resolve_valhalla_cache_paths(cfg)
        live_hash, live_bundle, live_prof = str(ci["tiles_hash"]), str(ci["gtfs_bundle_hash"]), str(ci["profile_id"])
        assert ci["cache_layout"] in ("h3_res6_v1", "h3_res6_v2")
        ref_date, ref_time = str(ci["transit_reference_date"]), str(ci["transit_reference_time"])
        tiles_hash_dir = infra_root / "valhalla_tiles" / live_hash
        tiles_hash_dir.mkdir(parents=True, exist_ok=True)
        tm_p = tiles_hash_dir / "valhalla_tiles_manifest.json"
        tm_ok = json.dumps({"schema_version": "infra_v3", "tiles_hash": live_hash, "graph_hash": live_hash, "gtfs_bundle_hash": live_bundle})
        tm_p.write_text(tm_ok, encoding="utf-8")
        active_link = infra_root / "valhalla_tiles" / "active"
        os.symlink(live_hash, active_link)

        tb_dir = infra_root / "transit_baseline" / live_bundle
        tb_dir.mkdir(parents=True, exist_ok=True)
        stop_pq = self.given_parquet("mock_pf_stop", ParquetContractValidator.get_transit_stop_baseline_contract(), [{"id": "'STIB_1'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')"}], filename="pf_stop.parquet")
        route_pq = self.given_parquet("mock_pf_route", ParquetContractValidator.get_transit_route_baseline_contract(), [{"id": "'STIB_R1'", "geometry": "ST_GeomFromText('LINESTRING(4.35 50.81, 4.36 50.82)')"}], filename="pf_route.parquet")
        tb_stop, tb_route = tb_dir / "transit_stop_baseline.parquet", tb_dir / "transit_route_baseline.parquet"
        tb_stop.write_bytes(stop_pq.read_bytes())
        tb_route.write_bytes(route_pq.read_bytes())
        (tb_dir / "transit_baseline_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": live_bundle, "files": {"transit_stop_baseline.parquet": {"rows": 1, "size_bytes": tb_stop.stat().st_size}, "transit_route_baseline.parquet": {"rows": 1, "size_bytes": tb_route.stat().st_size}}}), encoding="utf-8")

        c9 = int(h3_int.latlng_to_cell(50.812, 4.355, 9))
        c8 = int(h3_int.cell_to_parent(c9, 8))
        iso_dir, prof_dir, iso_pq = ci["cache_dir"], ci["profile_cache_dir"], ci["isochrones_res9_path"]
        prof_dir.mkdir(parents=True, exist_ok=True)
        cm_p, pm_p = ci["manifest_path"], ci["profile_manifest_path"]
        cm_ok = json.dumps({"schema_version": "infra_v3", "tiles_hash": live_hash, "graph_fingerprint": live_hash, "gtfs_bundle_hash": live_bundle, "tables": {}})
        pm_ok = json.dumps({"schema_version": "infra_v3", "profile_id": live_prof, "tiles_hash": live_hash, "gtfs_bundle_hash": live_bundle, "transit_reference_date": ref_date, "transit_reference_time": ref_time, "tables": {}})
        cm_p.write_text(cm_ok, encoding="utf-8")
        pm_p.write_text(pm_ok, encoding="utf-8")
        iso_src = self.given_parquet("mock_pf_iso", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), [{"origin_h3": f"{c9}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"}], filename="pf_iso.parquet")
        iso_pq.write_bytes(iso_src.read_bytes())

        manifest_doc: Dict[str, Any] = {
            "schema_version": "infra_v3", "osm_bundle_id": str(ci["osm_bundle_id"]), "active_gtfs_profile": live_prof, "gtfs_bundle_hash": live_bundle,
            "tiles_hash": live_hash, "graph_hash": live_hash, "osm_release": osm_rel,
            "gtfs_release": gtfs_rel, "transit_reference_date": ref_date, "transit_reference_time": ref_time,
            "isochrones_coverage_tois": ["brussels"],
            "active_artifacts": {"transit_baseline": tb_dir.as_posix(), "valhalla_cache": iso_dir.as_posix(), "valhalla_profile_cache": prof_dir.as_posix()},
        }
        manifest_p = Path(cfg["global.infra_manifest_path"])
        manifest_p.parent.mkdir(parents=True, exist_ok=True)
        manifest_p.write_text(json.dumps(manifest_doc), encoding="utf-8")

        all_active = ["enrich_gtfs_layer_res12", "route_valhalla_sparse_res11", "probe_regional_macro_routes", "build_wide_feature_table_res12"]
        with patch("tools.build_transit_baseline.TransitBaselineTool.check_valhalla_multimodal_health", return_value={"ok": True}) as mock_hp:
            res = verify_infra_preflight(cfg, all_active)
            assert res == {"graph_hash": live_hash, "tiles_hash": live_hash, "gtfs_bundle_hash": live_bundle, "active_gtfs_profile": live_prof, "transit_checked": ["transit_stop", "transit_route"], "isochrones_checked": True, "valhalla_http_checked": True}
            assert mock_hp.call_count == 1
            cfg_sub = dict(cfg, **{"global.active_toi": "uccle_churchill"})
            assert verify_infra_preflight(cfg_sub, all_active)["isochrones_checked"] is True
            with infra_read_lock(cfg):
                with pytest.raises(TimeoutError, match=r"\[GLOBAL-ARC-52\]"):
                    with infra_swap_lock(resolve_infra_swap_lock_path(cfg), exclusive=True, timeout_sec=0.1):
                        pass
            try:
                with patch("main.freeze_run_artifacts"), patch("main.verify_overture_preflight"), patch("main.execute_dag_stages") as mock_exec:
                    main_mod.main(dag_name="iso", config=cfg)
                    assert mock_exec.call_count == 1
            finally:
                self.reset_telemetry_singletons()

            # Rupture #1: missing / malformed / wrong schema_version manifest + main.main() propagation
            manifest_p.unlink()
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[GLOBAL-ARC-25\]"):
                verify_infra_preflight(cfg, all_active)
            try:
                with patch("main.freeze_run_artifacts"), patch("main.execute_dag_stages"):
                    with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\].*\[GLOBAL-ARC-14\]"):
                        main_mod.main(dag_name="iso", config=cfg)
            finally:
                self.reset_telemetry_singletons()
            manifest_p.write_text("{bad json", encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[GLOBAL-ARC-25\]"):
                verify_infra_preflight(cfg, all_active)
            manifest_p.write_text(json.dumps(dict(manifest_doc, schema_version="infra_v2")), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[GLOBAL-ARC-25\]"):
                verify_infra_preflight(cfg, all_active)

            # Rupture #2: graph_hash drift, symlink, valhalla_tiles_manifest & cache_manifest
            manifest_p.write_text(json.dumps(dict(manifest_doc, graph_hash="deadbeef00000000")), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-VAL-10\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, all_active)
            manifest_p.write_text(json.dumps(manifest_doc), encoding="utf-8")
            active_link.unlink()
            with pytest.raises(ValueError, match=r"\[REG-VAL-10\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, all_active)
            os.symlink(live_hash, active_link)
            shutil.rmtree(tiles_hash_dir)
            with pytest.raises(ValueError, match=r"\[REG-VAL-10\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, all_active)
            tiles_hash_dir.mkdir(parents=True, exist_ok=True)
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-10\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, all_active)
            tm_p.write_text(json.dumps({"schema_version": "infra_v3", "tiles_hash": "badhash", "graph_hash": "badhash"}), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-10\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, all_active)
            tm_p.write_text(tm_ok, encoding="utf-8")
            cm_p.unlink()
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, all_active)
            cm_p.write_text(json.dumps({"schema_version": "infra_v3", "graph_fingerprint": "badfp"}), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
                verify_infra_preflight(cfg, all_active)
            cm_p.write_text(cm_ok, encoding="utf-8")

            # Rupture #3: missing/corrupted/SNAPPY transit baseline & zero unversioned fallback
            tb_man_p = tb_dir / "transit_baseline_manifest.json"
            tb_man_bak = tb_man_p.read_text(encoding="utf-8")
            tb_man_p.unlink()
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-GTFS-01\]"):
                verify_infra_preflight(cfg, all_active)
            tb_man_p.write_text(tb_man_bak, encoding="utf-8")
            tb_stop.unlink()
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-GTFS-01\]"):
                verify_infra_preflight(cfg, all_active)
            snappy_pq = self.given_parquet("mock_pf_snappy", ParquetContractValidator.get_transit_stop_baseline_contract(), [{"id": "'STIB_1'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')"}], filename="pf_snappy.parquet", compression="SNAPPY")
            tb_stop.write_bytes(snappy_pq.read_bytes())
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[GLOBAL-ARC-43\].*\[REG-GTFS-01\]"):
                verify_infra_preflight(cfg, all_active)
            tb_stop.write_bytes(b"corrupted_parquet_bytes")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-GTFS-01\]"):
                verify_infra_preflight(cfg, all_active)
            assert verify_infra_preflight(dict(cfg, **{"global.transit_stop": False, "global.transit_route": False}), all_active)["transit_checked"] == []
            tb_stop.write_bytes(stop_pq.read_bytes())

            # Rupture #4: missing isochrones, out-of-coverage TOI, low modal coverage + INI opt-out
            iso_pq.unlink()
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(cfg, all_active)
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                resolve_isochrones_res9_mask_info(self.db, cfg, ("pedestrian",), "mock_pf_orig", "h3_res9", "h3_res8")
            cfg_no_iso = dict(cfg, **{"route_valhalla_sparse_res11.use_isochrones_prefilter": False, "build_wide_feature_table_res12.use_isochrones_res9_mask": False})
            assert verify_infra_preflight(cfg_no_iso, all_active)["isochrones_checked"] is False
            iso_pq.write_bytes(iso_src.read_bytes())
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                verify_infra_preflight(dict(cfg, **{"global.active_toi": "namur"}), all_active)
            c9_far = int(h3_int.latlng_to_cell(50.466, 4.867, 9))
            self.given_table("mock_pf_orig", ParquetContractValidator().get_contract("ov_origins_res11"), [{"origin_res11": int(h3_int.cell_to_center_child(c9_far, 11)), "h3_res9": c9_far, "h3_res8": c8}])
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                resolve_isochrones_res9_mask_info(self.db, cfg, ("pedestrian",), "mock_pf_orig", "h3_res9", "h3_res8")
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
                resolve_isochrones_res9_mask_info(self.db, cfg, ("pedestrian", "bicycle"), "mock_pf_orig", "h3_res9", "h3_res8")

        # Rupture #5: Valhalla HTTP health failure when Stage 35/36 active, bypass when inactive
        with patch("tools.build_transit_baseline.TransitBaselineTool.check_valhalla_multimodal_health", side_effect=RuntimeError("[REG-VAL-06] down")):
            with pytest.raises(RuntimeError, match=r"\[REG-VAL-06\]"):
                verify_infra_preflight(cfg, ["route_valhalla_sparse_res11"])
            assert verify_infra_preflight(cfg, ["enrich_gtfs_layer_res12"])["valhalla_http_checked"] is False

        # Rupture #6: v3-only preflight (0 legacy v2 dir) + Fail-Fast osm_graph_hash / valhalla_v3_cache / missing v3 manifest
        v3p = resolve_valhalla_v3_cache_paths(cfg)
        write_valhalla_v3_manifests_atomic(v3p, {"shared_isochrones": {"tiles": {}}, "transit_isochrones": {"tiles": {}}})
        shutil.rmtree(ci["cache_dir"])
        v3_man = dict(manifest_doc, v3_cache_layout="h3_res6_v3", cache_layout="h3_res6_v3", osm_graph_hash=str(v3p["osm_graph_hash"]), active_artifacts={"transit_baseline": tb_dir.as_posix(), "valhalla_v3_cache": v3p["cache_dir"].as_posix(), "valhalla_v3_profile_cache": v3p["profile_cache_dir"].as_posix()})
        manifest_p.write_text(json.dumps(v3_man), encoding="utf-8")
        assert _load_and_verify_infra_manifest(cfg)[0]["osm_graph_hash"] == str(v3p["osm_graph_hash"])
        with patch("core.utils.dag.infra_preflight_guard.verify_infra_v3_pillars_preflight", return_value={"v3_pillars_verified": True, "osm_graph_hash": str(v3p["osm_graph_hash"]), "overture_origins_hash": "a" * 16, "overture_targets_hash": "b" * 16, "routing_cfg_hash": "c" * 16}):
            assert verify_infra_preflight(cfg, ["enrich_gtfs_layer_res12"])["v3_pillars_verified"] is True
        manifest_p.write_text(json.dumps(dict(v3_man, osm_graph_hash="deadbeef00000000")), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"): _load_and_verify_infra_manifest(cfg)
        manifest_p.write_text(json.dumps(dict(v3_man, active_artifacts=dict(v3_man["active_artifacts"], valhalla_v3_cache=(infra_root / "wrong_v3").as_posix()))), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"): _load_and_verify_infra_manifest(cfg)
        manifest_p.write_text(json.dumps(v3_man), encoding="utf-8")
        Path(v3p["manifest_path"]).unlink()
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"): _load_and_verify_infra_manifest(cfg)
