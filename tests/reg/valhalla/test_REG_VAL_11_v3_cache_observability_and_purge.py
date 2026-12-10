# tests/reg/valhalla/test_REG_VAL_11_v3_cache_observability_and_purge.py

from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
from typing import Any, Dict, Iterator, List
from unittest.mock import patch
import pyarrow.parquet as pq
import pytest

from config.settings import load_config
from core.mixins.infra_build_isochrones_res9.mixin_infra_manifest_publisher import InfraManifestPublisherMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.infra_pillars_guard import compute_infra_routing_cfg_hash
from core.utils.execution.exec_infra_locks import infra_swap_lock, valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_v3_layout import (
    format_h3_res6_v3_partition_filename,
    resolve_valhalla_v3_cache_paths,
    write_valhalla_v3_manifests_atomic,
)
from core.utils.time_capsule import build_lineage_manifest
from core.utils.utils_execution import compute_toi_required_h3_res6, list_h3_res6_partitions
from tests.base_test import BaseValhallaTest
from tools.build_transit_baseline import TransitBaselineTool


class TestRegVal11V3CacheObservabilityAndPurge(BaseValhallaTest):
    """[REG-VAL-11] & [GLOBAL-ARC-4] Validates h3_res6_v3 Stale_Hash observability, artifact checks, selective purge & cache_res6_hash parity."""

    def test_REG_VAL_11_v3_cache_observability_and_purge(self, capsys: pytest.CaptureFixture[str]) -> None:
        V = ParquetContractValidator()
        sb = self.tmp_path / "v3_obs_purge_sb"
        pbf_p = sb / "osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True)
        pbf_p.write_bytes(b"MOCK_V3_OBS_PURGE_PBF_" * 64)
        (sb / "gtfs").mkdir(parents=True, exist_ok=True)
        ov_ds_dir = sb / "overture/2026-11-18.0/uccle_churchill"
        ov_ds_dir.mkdir(parents=True, exist_ok=True)
        orig_h, tgt_h = "1111222233334444", "5555666677778888"
        ov_ds_man = ov_ds_dir / "dataset_manifest.json"
        ov_ds_man.write_text(json.dumps({"overture_origins_hash": orig_h, "overture_targets_hash": tgt_h}), encoding="utf-8")

        cfg: Dict[str, Any] = dict(load_config(apply_override=False))
        cfg.update({
            "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.gtfs_root_dir": (sb / "gtfs").as_posix(),
            "global.valhalla_tiles_base_dir": (sb / "valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (sb / "valhalla_cache").as_posix(),
            "global.infra_manifest_path": (sb / "manifests/infra_manifest.json").as_posix(),
            "global.gtfs_patched_base_dir": (sb / "gtfs_patched").as_posix(),
            "global.transit_baseline_dir": (sb / "transit_baseline").as_posix(),
            "global.overture_base_dir": (sb / "overture").as_posix(),
            "global.overture_release": "2026-11-18.0",
            "global.overture_source_dataset": "uccle_churchill",
            "global.active_gtfs_profile": "benelux_fr_de__gtfs_peak",
            "global.active_toi": "uccle_churchill",
        })
        rcfg_h = compute_infra_routing_cfg_hash(cfg)
        v3_pk = resolve_valhalla_v3_cache_paths(cfg)
        v3_off = resolve_valhalla_v3_cache_paths(dict(cfg, **{"global.active_gtfs_profile": "benelux_fr_de__gtfs_offpeak"}))
        osm_h, th, bh = str(v3_pk["osm_graph_hash"]), str(v3_pk["tiles_hash"]), str(v3_pk["gtfs_bundle_hash"])
        req_tiles = compute_toi_required_h3_res6(cfg, toi_slug="uccle_churchill")
        assert len(req_tiles) >= 2
        t0, t1 = req_tiles[0], req_tiles[1]
        active_tiles = req_tiles[:2]

        pyr_c = V.get_contract("valhalla_isochrones_pyramid")
        p_e11 = self.given_parquet("v3_e11", V.get_valhalla_edges_res11_cache_contract(), [{"origin_res11": 626707369213034495, "target_res11": 626707369213034496, "mode": "'pedestrian'", "tt_sec": 120.0, "dist_m": 150.0}], filename="e11.parquet")
        p_e11_v2 = self.given_parquet("v3_e11_2", V.get_valhalla_edges_res11_cache_contract(), [{"origin_res11": 626707369213034495, "target_res11": 626707369213034496, "mode": "'pedestrian'", "tt_sec": 120.0, "dist_m": 150.0}, {"origin_res11": 626707369213034495, "target_res11": 626707369213034497, "mode": "'auto'", "tt_sec": 90.0, "dist_m": 800.0}], filename="e11_v2.parquet")
        p_m9 = self.given_parquet("v3_m9", V.get_valhalla_macro_edges_res9_cache_contract(), [{"origin_res9": 617700169958293503, "target_res9": 617700169958293504, "mode": "'auto'", "tt_sec": 300.0, "dist_m": 2500.0}], filename="m9.parquet")
        p_pr9 = self.given_parquet("v3_pr9", V.get_valhalla_transit_probes_res9_cache_contract(), [{"parent_res9": 617700169958293503, "transit_tt_sec": 420.0, "auto_tt_sec": 310.0, "is_reachable": True, "probe_status": "'OK'", "transit_date": "'2026-12-10'"}], filename="pr9.parquet")
        p_sh = self.given_parquet("v3_sh", pyr_c, [{"origin_h3": 617700169958293503, "origin_res": 9, "target_h3": 617700169958293504, "target_res": 9, "mode": "'pedestrian'", "min_contour_min": 5}], filename="sh.parquet")
        p_tr = self.given_parquet("v3_tr", pyr_c, [{"origin_h3": 617700169958293503, "origin_res": 9, "target_h3": 617700169958293504, "target_res": 9, "mode": "'transit'", "min_contour_min": 15}], filename="tr.parquet")
        p_sent = self.given_parquet("v3_sent", pyr_c, [], filename="sent.parquet")

        for d in (Path(v3_pk["shared_isochrones_dir"]), Path(v3_pk["edges_res11_dir"]), Path(v3_pk["macro_edges_res9_dir"]), Path(v3_pk["transit_isochrones_dir"]), Path(v3_pk["transit_probes_res9_dir"]), Path(v3_off["transit_isochrones_dir"]), Path(v3_off["transit_probes_res9_dir"])):
            d.mkdir(parents=True, exist_ok=True)
        for idx, t in enumerate(active_tiles):
            (Path(v3_pk["shared_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t, "isochrones_shared", osm_h)).write_bytes(p_sh.read_bytes() if idx == 0 else p_sent.read_bytes())
            (Path(v3_pk["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(t, "edges_res11", osm_h)).write_bytes(p_e11.read_bytes())
            (Path(v3_pk["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(t, "macro_edges_res9", osm_h)).write_bytes(p_m9.read_bytes())
            (Path(v3_pk["transit_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t, "isochrones_transit", bh)).write_bytes(p_tr.read_bytes() if idx == 0 else p_sent.read_bytes())
            (Path(v3_pk["transit_probes_res9_dir"]) / format_h3_res6_v3_partition_filename(t, "transit_probes_res9", bh)).write_bytes(p_pr9.read_bytes())
        (Path(v3_off["transit_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t1, "isochrones_transit", str(v3_off["gtfs_bundle_hash"]))).write_bytes(p_tr.read_bytes())
        (Path(v3_off["transit_probes_res9_dir"]) / format_h3_res6_v3_partition_filename(t1, "transit_probes_res9", str(v3_off["gtfs_bundle_hash"]))).write_bytes(p_pr9.read_bytes())

        lin_h = {"overture_origins_hash": orig_h, "overture_targets_hash": tgt_h, "routing_cfg_hash": rcfg_h}
        t_pair_meta = {t0: {"status": "complete", "rows": 1, "sentinel": False}, t1: {"status": "complete", "rows": 1, "sentinel": False}}
        iso_pair_meta = {t0: {"status": "complete", "rows": 1, "sentinel": False}, t1: {"status": "complete", "rows": 0, "sentinel": True}}
        write_valhalla_v3_manifests_atomic(v3_pk, table_updates={
            "shared_isochrones": {"tiles": iso_pair_meta}, "edges_res11_cache": {"tiles": t_pair_meta},
            "macro_edges_res9_cache": {"tiles": t_pair_meta}, "transit_isochrones": {"tiles": iso_pair_meta},
            "transit_probes_res9_cache": {"tiles": t_pair_meta},
        }, lineage_hashes=lin_h)
        write_valhalla_v3_manifests_atomic(v3_off, table_updates={
            "transit_isochrones": {"tiles": {t1: {"status": "complete", "rows": 1, "sentinel": False}}},
            "transit_probes_res9_cache": {"tiles": {t1: {"status": "complete", "rows": 1, "sentinel": False}}},
        }, lineage_hashes=lin_h)

        # Block 1: render_infra_cache_status() Stale_Hash observability (nominal OK, targets drift, routing_cfg drift, missing tile INCOMPLETE)
        with patch("tools.mixins.build_transit_baseline.mixin_infra_cache_admin.compute_toi_required_h3_res6", return_value=active_tiles):
            capsys.readouterr()
            st_ok = TransitBaselineTool.render_infra_cache_status(cfg, profile_id="benelux_fr_de__gtfs_peak", toi_name="uccle_churchill")
            out_ok = capsys.readouterr().out
            assert st_ok["cache_layout"] == "h3_res6_v3" and st_ok["stale_hash_total"] == 0 and st_ok["complete_4_tables"] is True and st_ok["complete_4_tables_status"] == "OK"
            assert st_ok["osm_graph_hash"] == osm_h and st_ok["tiles_hash"] == th and st_ok["gtfs_bundle_hash"] == bh
            assert "Stale_Hash" in out_ok and "Complete_4_Tables=OK" in out_ok and all(h not in out_ok for h in ("osm_graph_hash=", "tiles_hash=", "gtfs_bundle_hash="))
            TransitBaselineTool(config=cfg).execute(config_override=cfg, infra_cache_status=True, profile_id="benelux_fr_de__gtfs_peak", toi_name="uccle_churchill", show_hashes=True)
            out_h = capsys.readouterr().out
            assert all(h in out_h for h in (f"osm_graph_hash={osm_h}", f"tiles_hash={th}", f"gtfs_bundle_hash={bh}"))

            ov_ds_man.write_text(json.dumps({"overture_origins_hash": orig_h, "overture_targets_hash": "deadbeefcafebabe"}), encoding="utf-8")
            st_drift = TransitBaselineTool.render_infra_cache_status(cfg, profile_id="benelux_fr_de__gtfs_peak", toi_name="uccle_churchill")
            out_drift = capsys.readouterr().out
            assert st_drift["complete_4_tables"] is False and st_drift["complete_4_tables_status"] == "STALE_HASH" and st_drift["stale_hash_total"] == 6
            assert "Complete_4_Tables=STALE_HASH" in out_drift
            for pk_t in ("edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache"):
                assert st_drift["tables"][pk_t]["stale_hash"] == 2 and st_drift["tables"][pk_t]["complete_n_of_n"] is False
            for iso_t in ("shared_isochrones", "transit_isochrones", "valhalla_isochrones_pyramid"):
                assert st_drift["tables"][iso_t]["stale_hash"] == 0

            ov_ds_man.write_text(json.dumps({"overture_origins_hash": orig_h, "overture_targets_hash": tgt_h}), encoding="utf-8")
            cfg_rcfg_drift = dict(cfg, **{"infra_build_routing_pillars.sparse_halo_ring_k": int(cfg["infra_build_routing_pillars.sparse_halo_ring_k"]) + 1})
            st_rcfg = TransitBaselineTool.render_infra_cache_status(cfg_rcfg_drift, profile_id="benelux_fr_de__gtfs_peak", toi_name="uccle_churchill")
            assert st_rcfg["complete_4_tables"] is False and st_rcfg["complete_4_tables_status"] == "STALE_HASH" and st_rcfg["stale_hash_total"] == 6

        with patch("tools.mixins.build_transit_baseline.mixin_infra_cache_admin.compute_toi_required_h3_res6", return_value=active_tiles + ["861fa4477ffffff"]):
            capsys.readouterr()
            st_inc = TransitBaselineTool.render_infra_cache_status(cfg, profile_id="benelux_fr_de__gtfs_peak", toi_name="uccle_churchill")
            out_inc = capsys.readouterr().out
            assert st_inc["complete_4_tables"] is False and st_inc["complete_4_tables_status"] == "INCOMPLETE"
            assert "Missing H3 Res 6 tiles: 1 (pass hashes=1 to list hashes)" in out_inc and "861fa4477ffffff" not in out_inc
            TransitBaselineTool.render_infra_cache_status(cfg, profile_id="benelux_fr_de__gtfs_peak", toi_name="uccle_churchill", show_hashes=True)
            assert "Missing H3 Res 6 tiles (1): 861fa4477ffffff" in capsys.readouterr().out
        repo_root = Path(__file__).resolve().parents[3]
        assert "--hashes" not in subprocess.run(["make", "-n", "infra-cache-status", "hashes=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--hashes" in subprocess.run(["make", "-n", "infra-cache-status", "hashes=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout

        # Block 2: verify_profile_cache_artifacts() on h3_res6_v3 (nominal + sentinel + Fail-Fast guards)
        v3_cdir = Path(v3_pk["cache_dir"])
        v_ok = TransitBaselineTool.verify_profile_cache_artifacts(v3_cdir, "benelux_fr_de__gtfs_peak", expected_tiles_hash=th, expected_bundle_hash=bh)
        assert v_ok["layout"] == "h3_res6_v3" and v_ok["partitions_count"] == 2 and v_ok["shared_partitions_count"] == 2 and v_ok["total_rows"] == 2
        tr_t0_p = Path(v3_pk["transit_isochrones_dir"]) / format_h3_res6_v3_partition_filename(t0, "isochrones_transit", bh)
        tr_t0_orig = tr_t0_p.read_bytes()
        pq.write_table(pq.read_table(p_tr.as_posix()), tr_t0_p.as_posix(), compression="snappy")
        with pytest.raises(ValueError, match=r"Non-ZSTD"): TransitBaselineTool.verify_profile_cache_artifacts(v3_cdir, "benelux_fr_de__gtfs_peak", th, bh)
        tr_t0_p.write_bytes(p_sent.read_bytes())
        with pytest.raises(ValueError, match=r"Empty isochrones"): TransitBaselineTool.verify_profile_cache_artifacts(v3_cdir, "benelux_fr_de__gtfs_peak", th, bh)
        tr_t0_p.write_bytes(tr_t0_orig)
        bad_prof = v3_cdir / "profiles" / f"empty_v3__{bh}"
        bad_prof.mkdir(parents=True, exist_ok=True)
        (bad_prof / "profile_cache_manifest.json").write_text(json.dumps({"cache_layout": "h3_res6_v3", "profile_id": "empty_v3", "tiles_hash": th, "gtfs_bundle_hash": bh, "tables": {}}), encoding="utf-8")
        with pytest.raises(FileNotFoundError, match=r"Missing target artifact"): TransitBaselineTool.verify_profile_cache_artifacts(v3_cdir, "empty_v3", th, bh)

        # Block 4: Exact v3 parity InfraManifestPublisherMixin <-> capsule_lineage.build_lineage_manifest()
        with patch("core.utils.time_capsule.capsule_lineage.compute_toi_required_h3_res6", return_value=active_tiles):
            im_p = InfraManifestPublisherMixin.publish_infra_manifest_atomic(cfg, th, "uccle_churchill", "INFRA_V3_PARITY", overture_lineage=lin_h)
            infra_doc = json.loads(im_p.read_text(encoding="utf-8"))
            assert infra_doc["cache_layout"] == "h3_res6_v3" and infra_doc["compiled_h3_res6_tiles"] == sorted(active_tiles)
            assert infra_doc["osm_graph_hash"] == osm_h and infra_doc["v3_tables_complete"]["edges_res11_cache"]["is_complete_n_of_n"] is True
            lin_doc = build_lineage_manifest(sb / "ISO_V3_PARITY", cfg, dag_name="iso")
            assert len(lin_doc) == 27 and lin_doc["schema_version"] == "lineage_v1"
            assert lin_doc["valhalla_graph_hash"] == infra_doc["valhalla_graph_hash"] and lin_doc["cache_res6_hash"] == infra_doc["cache_res6_hash"]
            assert lin_doc["osm_graph_hash"] == osm_h and lin_doc["routing_cfg_hash"] == rcfg_h and lin_doc["overture_origins_hash"] == orig_h and lin_doc["overture_targets_hash"] == tgt_h
            assert infra_doc["routing_cfg_hash"] == rcfg_h and infra_doc["overture_origins_hash"] == orig_h and infra_doc["overture_targets_hash"] == tgt_h
            for tk in ("build_id", "lot_id", "batch_id", "git_commit"):
                assert tk in infra_doc and tk in lin_doc
            e11_t0_p = Path(v3_pk["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(t0, "edges_res11", osm_h)
            e11_t0_p.write_bytes(p_e11_v2.read_bytes())
            lin_mut = build_lineage_manifest(sb / "ISO_V3_PARITY_MUT", cfg, dag_name="iso")
            assert lin_mut["cache_res6_hash"] != lin_doc["cache_res6_hash"]
            e11_t0_p.write_bytes(p_e11.read_bytes())

        # Block 3: purge_infra_cache_selective() on h3_res6_v3 (lock order, dry_run, table/tile/profile isolation, atomic manifests)
        dry_v3 = TransitBaselineTool.purge_infra_cache_selective(cfg, h3_res6_list=[t0], dry_run=True)
        assert dry_v3["dry_run"] is True and dry_v3["cache_layout"] == "h3_res6_v3" and dry_v3["osm_graph_hash"] == osm_h and dry_v3["removed_count"] == 5 and dry_v3["manifests_updated"] == []
        assert t0 in list_h3_res6_partitions(Path(v3_pk["edges_res11_dir"]))

        lock_order: List[str] = []

        @contextmanager
        def _trace_swap(lp: Path, exclusive: bool = True, timeout_sec: float = 0.0) -> Iterator[Path]:
            lock_order.append("swap")
            with infra_swap_lock(lp, exclusive=exclusive, timeout_sec=timeout_sec) as p: yield p

        @contextmanager
        def _trace_cache(cd: Path, timeout_sec: float = 0.0) -> Iterator[Path]:
            lock_order.append("cache")
            with valhalla_cache_write_lock(cd, timeout_sec=timeout_sec) as p: yield p

        with patch("tools.mixins.build_transit_baseline.mixin_infra_cache_purge.infra_swap_lock", side_effect=_trace_swap), \
             patch("tools.mixins.build_transit_baseline.mixin_infra_cache_purge.valhalla_cache_write_lock", side_effect=_trace_cache):
            p_e11_res = TransitBaselineTool.purge_infra_cache_selective(cfg, h3_res6_list=[t0], table_name="edges_res11_cache")
        assert lock_order == ["swap", "cache"] and p_e11_res["cache_layout"] == "h3_res6_v3" and p_e11_res["removed_count"] == 1
        assert t0 not in list_h3_res6_partitions(Path(v3_pk["edges_res11_dir"])) and t1 in list_h3_res6_partitions(Path(v3_pk["edges_res11_dir"]))
        assert t0 in list_h3_res6_partitions(Path(v3_pk["macro_edges_res9_dir"])) and t0 in list_h3_res6_partitions(Path(v3_pk["shared_isochrones_dir"]))
        cm_after = json.loads(Path(v3_pk["manifest_path"]).read_text(encoding="utf-8"))
        assert cm_after["tables"]["edges_res11_cache"]["complete_tiles_count"] == 1 and cm_after["tables"]["edges_res11_cache"]["is_complete_n_of_n"] is False
        assert cm_after["tables"]["macro_edges_res9_cache"]["is_complete_n_of_n"] is True
        im_after = json.loads(im_p.read_text(encoding="utf-8"))
        assert im_after["v3_tables_complete"]["edges_res11_cache"]["is_complete_n_of_n"] is False

        p_tr_res = TransitBaselineTool.purge_infra_cache_selective(cfg, h3_res6_list=[t0], profile_id="benelux_fr_de__gtfs_peak", table_name="transit_isochrones")
        assert p_tr_res["removed_count"] == 1 and t0 not in list_h3_res6_partitions(Path(v3_pk["transit_isochrones_dir"]))
        pm_pk_after = json.loads(Path(v3_pk["profile_manifest_path"]).read_text(encoding="utf-8"))
        assert pm_pk_after["tables"]["transit_isochrones"]["complete_tiles_count"] == 1 and pm_pk_after["tables"]["transit_isochrones"]["is_complete_n_of_n"] is False

        p_off_res = TransitBaselineTool.purge_infra_cache_selective(cfg, profile_id="benelux_fr_de__gtfs_offpeak")
        assert p_off_res["removed_count"] >= 2 and not Path(v3_off["profile_cache_dir"]).exists() and Path(v3_pk["profile_cache_dir"]).is_dir()
        assert "benelux_fr_de__gtfs_offpeak" not in json.loads(Path(v3_pk["manifest_path"]).read_text(encoding="utf-8"))["profiles"]
