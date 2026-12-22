# tests/tool/devex_cli/test_TOOL_DEVEX_12_cockpit_index_and_coherence.py

import json
import os
import subprocess
import sys
from typing import Any, Dict, Tuple
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.time_capsule.capsule_lineage import compute_cache_res6_hash
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.audit_workspace import EXPECTED_MIXIN_SUBDIRS
from tools.base_tool import BaseCLITool
from tools.datalake_cockpit import DatalakeCockpitTool
from tools.mixins.datalake_cockpit import (
    CockpitCoherenceMixin,
    CockpitRunsIndexerMixin,
    CockpitStoreScannerMixin,
)


class TestToolDevex12CockpitIndexAndCoherence(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-12] Hermetic test for DatalakeCockpitTool O(1) scanner, retro batch mapper & 9-key triangle coherence."""

    def test_TOOL_DEVEX_12_cockpit_index_and_coherence(self) -> None:
        assert "tools/mixins/datalake_cockpit" in EXPECTED_MIXIN_SUBDIRS
        assert issubclass(DatalakeCockpitTool, BaseCLITool)
        for mx in (CockpitStoreScannerMixin, CockpitRunsIndexerMixin, CockpitCoherenceMixin):
            assert mx in DatalakeCockpitTool.__mro__

        ws = self.tmp_path / "cockpit_ws"
        ov_base = ws / "data/in/overture"
        inf_base = ws / "data/infra"
        runs_base = ws / "data/runs"
        met_dir = ws / "data/metrics"
        bat_dir = ws / "data/batches"
        for d in (ov_base / "manifests/revisions", inf_base / "manifests/revisions", runs_base / "iso/_archive", runs_base / "infra", runs_base / "overture", met_dir, bat_dir / "_archive"):
            d.mkdir(parents=True, exist_ok=True)

        rel, orig_h_c, tgt_h_c, orig_h_b, tgt_h_b = "2026-11-18.0", "1111aaaa2222bbbb", "3333cccc4444dddd", "5555eeee6666ffff", "7777aaaa8888bbbb"
        os.symlink(rel, ov_base / "active")
        for ds, oh, th, has_origins_man in (("benelux_border_corridor", orig_h_c, tgt_h_c, False), ("brussels", orig_h_b, tgt_h_b, True)):
            ds_d = ov_base / rel / ds
            ds_d.mkdir(parents=True, exist_ok=True)
            (ds_d / "dataset_manifest.json").write_text(json.dumps({"release": rel, "dataset": ds, "schema_version": "overture_v3", "overture_origins_hash": oh, "overture_targets_hash": th, "diff_severity": "INFO", "files": {"places_place": {"rows": 100}}}), encoding="utf-8")
            for sub, fn, arts in (
                ("divisions", "divisions_manifest.json", {"L1_country": {"row_count": 5, "size_bytes": 1024}}),
                ("profiles", "profiles_manifest.json", {"poi_brand_catalog_full": {"row_count": 50, "size_bytes": 2048}}),
                ("morphology", "road_network_manifest.json", {"ov_road_topology_res12": {"row_count": 80, "size_bytes": 4096}}),
                ("morphology", "morphology_manifest.json", {"ov_super_magnet_features": {"row_count": 90, "size_bytes": 8192}}),
                ("routing", "routing_manifest.json", {"ov_origins_res11": {"row_count": 30, "size_bytes": 1024}, "targets_0d_overture_res11": {"row_count": 20, "size_bytes": 512}}),
            ):
                p = ds_d / "derived" / sub / fn
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({"manifest_schema": f"overture_{sub}_v1", "generated_at_utc": "2026-12-07T18:00:00Z", "artifacts": arts, "derived_csvs": {"c1": {"row_count": 1}} if sub == "profiles" else {}}), encoding="utf-8")
            if has_origins_man:
                (ds_d / "derived/routing/origins_manifest.json").write_text(json.dumps({"manifest_schema": "overture_origins_v1", "generated_at_utc": "2026-12-07T18:00:00Z", "artifacts": {"ov_origins_res11": {"row_count": 30, "size_bytes": 1024}}}), encoding="utf-8")

        ov_man = {"schema_version": "overture_v3", "active_release": rel, "revision_id": "OVERTURE_REV_20261207T184652_2026-11-18.0", "updated_at_utc": "2026-12-07T18:46:52+00:00", "datasets": {"benelux_border_corridor": {"overture_origins_hash": orig_h_c, "overture_targets_hash": tgt_h_c, "total_rows": 43932092, "producer_run_id": "OVERTURE_20261207T175000_2026-11-18.0_benelux_border_corridor"}, "brussels": {"overture_origins_hash": orig_h_b, "overture_targets_hash": tgt_h_b, "total_rows": 1827047}}}
        (ov_base / "manifests/overture_manifest.json").write_text(json.dumps(ov_man), encoding="utf-8")
        (ov_base / "manifests/revisions/OVERTURE_REV_20261207T184652_2026-11-18.0.json").write_text(json.dumps(ov_man), encoding="utf-8")

        # INFRA v3 h3_res6_v3 real micro Parquet partitions for exact cache_res6_hash parity
        osm_h, tiles_h, gtfs_h, vg_h, rcfg_h, pbf_h = "09449c397ccd57fb", "d7a0bf68012b31a3", "be50315176832636", "3a3484ca8377ac43", "51ca5a78b9d4dbff", "a" * 64
        prof_id, t1, t2 = "benelux_fr_de__gtfs_peak", "861fa4407ffffff", "861fa440fffffff"
        v3_cdir = inf_base / f"valhalla_cache/benelux_fr_de__osm__{osm_h}"
        v3_pdir = v3_cdir / f"profiles/{prof_id}__{gtfs_h}"
        tbl_dirs = {
            "edges_res11_cache": v3_cdir / "shared_routing" / "edges_res11_cache", "macro_edges_res9_cache": v3_cdir / "shared_routing" / "macro_edges_res9_cache",
            "shared_isochrones": v3_cdir / "shared_isochrones", "transit_isochrones": v3_pdir / "transit_isochrones",
            "transit_probes_res9_cache": v3_pdir / "transit_probes_res9_cache",
        }
        tile_stats: Dict[str, Dict[str, Dict[str, Any]]] = {k: {} for k in tbl_dirs}
        for tn, tdir in tbl_dirs.items():
            tdir.mkdir(parents=True, exist_ok=True)
            for th_hex, n_rows, is_sent in ((t1, 3, False), (t2, 0, True)):
                pq_p = tdir / f"h3_res6={th_hex}.parquet"
                pq.write_table(pa.table({"x": pa.array(list(range(n_rows)), type=pa.int64())}), pq_p.as_posix(), compression="ZSTD")
                entry: Dict[str, Any] = {"filename": pq_p.name, "rows": n_rows, "size_bytes": int(pq_p.stat().st_size), "sentinel": is_sent, "status": "complete"}
                if tn in ("edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache"):
                    entry.update({"overture_origins_hash": orig_h_c, "overture_targets_hash": tgt_h_c, "routing_cfg_hash": rcfg_h})
                tile_stats[tn][th_hex] = entry

        expected_t1_hash = compute_cache_res6_hash(tiles_h, gtfs_h, prof_id, [t1], tbl_dirs)
        expected_all_hash = compute_cache_res6_hash(tiles_h, gtfs_h, prof_id, [t1, t2], tbl_dirs)

        cm_path = v3_cdir / "cache_manifest.json"
        pm_path = v3_pdir / "profile_cache_manifest.json"
        cm_doc: Dict[str, Any] = {"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "osm_graph_hash": osm_h, "tiles_hash": tiles_h, "gtfs_bundle_hash": gtfs_h, "routing_cfg_hash": rcfg_h, "overture_origins_hash": orig_h_c, "overture_targets_hash": tgt_h_c, "tables": {k: {"tiles": tile_stats[k]} for k in ("edges_res11_cache", "macro_edges_res9_cache", "shared_isochrones")}}
        pm_doc = {"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "profile_id": prof_id, "osm_graph_hash": osm_h, "tiles_hash": tiles_h, "gtfs_bundle_hash": gtfs_h, "routing_cfg_hash": rcfg_h, "overture_origins_hash": orig_h_c, "overture_targets_hash": tgt_h_c, "tables": {k: {"tiles": tile_stats[k]} for k in ("transit_isochrones", "transit_probes_res9_cache")}}
        cm_path.write_text(json.dumps(cm_doc), encoding="utf-8")
        pm_path.write_text(json.dumps(pm_doc), encoding="utf-8")
        # Residual 0/0 sibling profile manifests sorted before & after active gtfs_bundle_hash must not overwrite active profile
        for stale_gtfs in ("0000000000000000", "ff99999999999999"):
            stale_dir = v3_cdir / f"profiles/{prof_id}__{stale_gtfs}"
            stale_dir.mkdir(parents=True, exist_ok=True)
            stale_pm = {**pm_doc, "gtfs_bundle_hash": stale_gtfs, "tables": {"transit_isochrones": {"tiles": {}}, "transit_probes_res9_cache": {"tiles": {}}}}
            (stale_dir / "profile_cache_manifest.json").write_text(json.dumps(stale_pm), encoding="utf-8")

        inf_run_id = "INFRA_20261207T203201_2026-12-04_benelux_fr_de__gtfs_peak_brussels"
        inf_rev_id = f"REV_20261207T203225_{prof_id}_{tiles_h}"
        inf_man = {"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "revision_id": inf_rev_id, "producer_run_id": inf_run_id, "active_gtfs_profile": prof_id, "osm_bundle_id": "benelux_fr_de__osm", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "overture_origins_hash": orig_h_c, "overture_targets_hash": tgt_h_c, "routing_cfg_hash": rcfg_h, "osm_pbf_hash": pbf_h, "osm_graph_hash": osm_h, "gtfs_bundle_hash": gtfs_h, "tiles_hash": tiles_h, "valhalla_graph_hash": vg_h, "cache_res6_hash": expected_all_hash, "compiled_h3_res6_tiles": [t1, t2], "isochrones_coverage_tois": ["brussels"], "active_artifacts": {"valhalla_v3_cache": v3_cdir.relative_to(ws).as_posix(), "valhalla_v3_profile_cache": v3_pdir.relative_to(ws).as_posix()}}
        (inf_base / "manifests/infra_manifest.json").write_text(json.dumps(inf_man), encoding="utf-8")
        (inf_base / f"manifests/revisions/{inf_rev_id}.json").write_text(json.dumps(inf_man), encoding="utf-8")

        # Capsules: aligned active ISO, archived drifted ISO (report anti-FP), window-mapped INFRA, OVERTURE (native + 5 fallback cases)
        iso_ok = "ISO_20261207T225415_2026-11-18.0_benelux_border_corridor_brussels"
        iso_old = "ISO_20261207T220251_2026-11-18.0_benelux_border_corridor_brussels"
        ov_run = "OVERTURE_20261207T184000_2026-11-18.0_benelux_border_corridor"
        ov_fb_a = "OVERTURE_20261207T175000_2026-11-18.0_benelux_border_corridor"
        ov_fb_b = "OVERTURE_20261207T175930_2026-11-18.0_benelux_border_corridor"
        ov_fail = "OVERTURE_20261207T175940_2026-11-18.0_benelux_border_corridor"
        ov_mis = "OVERTURE_20261207T175945_2026-11-18.0_benelux_border_corridor"
        ov_out = "OVERTURE_20261207T120000_2026-11-18.0_benelux_border_corridor"
        (runs_base / "iso" / iso_ok).mkdir(parents=True)
        (runs_base / "iso" / iso_ok / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "run_id": iso_ok, "dag_name": "iso", "created_at_utc": "2026-12-07T22:54:15+00:00", "build_id": "b335-lot185.2", "lot_id": "lot185.2", "batch_id": "ISO_20261207_222631_lot185.2", "git_commit": "4a184b63", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "active_toi": "brussels", "profile": prof_id, "res6_scope": [t1], "overture_origins_hash": orig_h_c, "overture_targets_hash": tgt_h_c, "routing_cfg_hash": rcfg_h, "osm_pbf_hash": pbf_h, "osm_graph_hash": osm_h, "gtfs_bundle_hash": gtfs_h, "tiles_hash": tiles_h, "valhalla_graph_hash": vg_h, "cache_res6_hash": expected_t1_hash}), encoding="utf-8")
        (runs_base / "iso/_archive" / iso_old).mkdir(parents=True)
        (runs_base / "iso/_archive" / iso_old / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "run_id": iso_old, "dag_name": "iso", "created_at_utc": "2026-12-07T22:02:51+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "active_toi": "brussels", "profile": prof_id, "res6_scope": [t1], "osm_pbf_hash": pbf_h, "gtfs_bundle_hash": gtfs_h, "tiles_hash": tiles_h, "valhalla_graph_hash": vg_h, "cache_res6_hash": expected_t1_hash}), encoding="utf-8")
        (runs_base / "infra" / inf_run_id).mkdir(parents=True)
        (runs_base / "infra" / inf_run_id / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "run_id": inf_run_id, "dag_name": "infra", "created_at_utc": "2026-12-07T20:32:01+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "profile": prof_id, "res6_scope": [t1, t2], "overture_origins_hash": orig_h_c, "overture_targets_hash": tgt_h_c, "routing_cfg_hash": rcfg_h, "osm_pbf_hash": pbf_h, "osm_graph_hash": osm_h, "gtfs_bundle_hash": gtfs_h, "tiles_hash": tiles_h, "valhalla_graph_hash": vg_h, "cache_res6_hash": expected_all_hash}), encoding="utf-8")
        for ov_id, lin_p in (
            (ov_run, {"schema_version": "lineage_v1", "run_id": ov_run, "dag_name": "overture", "created_at_utc": "2026-12-07T18:40:00+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "overture_origins_hash": orig_h_c, "overture_targets_hash": tgt_h_c}),
            (ov_fb_a, {"schema_version": "lineage_v1", "run_id": ov_fb_a, "dag_name": "overture", "created_at_utc": "2026-12-07T10:00:00+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor"}),
            (ov_fb_b, None),
            (ov_fail, {"schema_version": "lineage_v1", "run_id": ov_fail, "dag_name": "overture", "created_at_utc": "2026-12-07T17:59:40+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor"}),
            (ov_mis, {"schema_version": "lineage_v1", "run_id": ov_mis, "dag_name": "overture", "created_at_utc": "2026-12-07T17:59:45+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "overture_origins_hash": "bad0bad0bad0bad0"}),
            (ov_out, {"schema_version": "lineage_v1", "run_id": ov_out, "dag_name": "overture", "created_at_utc": "2026-12-07T12:00:00+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor"}),
        ):
            (runs_base / "overture" / ov_id).mkdir(parents=True)
            if lin_p is not None: (runs_base / "overture" / ov_id / "lineage_manifest.json").write_text(json.dumps(lin_p), encoding="utf-8")

        pq.write_table(pa.table({"run_id": [iso_ok, iso_old, ov_fb_b, ov_fail, ov_mis, ov_out], "ts_utc": ["2026-12-07T22:54:15+00:00", "2026-12-07T22:02:51+00:00", "2026-12-07T17:59:30+00:00", "2026-12-07T17:59:40+00:00", "2026-12-07T17:59:45+00:00", "2026-12-07T12:00:00+00:00"], "status": ["SUCCESS", "SUCCESS", "SUCCESS", "FAILED", "SUCCESS", "SUCCESS"], "wall_duration_s": [137.4, 138.1, 60.0, 60.0, 60.0, 60.0], "max_rss_mb": [1024.0, 1020.0, 2000.0, 2000.0, 2000.0, 2000.0], "valhalla_max_rss_mb": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0], "disk_output_mb": [305.4, 305.3, 10.0, 10.0, 10.0, 10.0], "res6_tiles_count": [1, 1, 1, 1, 1, 1], "res12_cells_count": [363337, 363337, 0, 0, 0, 0]}), (met_dir / "run_metrics.parquet").as_posix())
        pq.write_table(pa.table({"batch_id": ["ISO_20261207_202000_lot183.9", "ISO_20261207_211542_lot184.4", "ISO_20261207_222631_lot185.2"], "lot": [183, 184, 185], "lot_minor": [9, 4, 2], "build_id": ["b327-lot183.9", "b332-lot184.4", "b335-lot185.2"], "status": ["DONE", "DONE", "DONE"], "started_at": ["2026-12-07 20:20:00", "2026-12-07 21:15:42", "2026-12-07 22:26:31"], "ended_at": ["2026-12-07 20:55:00", "2026-12-07 22:10:00", "2026-12-07 22:59:00"], "commit_sha": ["e2528ab4", "7097f2b0", "4a184b63"], "batch_path": ["data/batches/ISO_20261207_202000_lot183.9", "data/batches/ISO_20261207_211542_lot184.4", "data/batches/ISO_20261207_222631_lot185.2"]}), (bat_dir / "batch_queue.parquet").as_posix())
        # Anti-false-positive: lot185.2 final_report mentions compare=iso_old, while lot184.4 owns iso_old
        for b_id, body in (("ISO_20261207_211542_lot184.4", f"Produced {iso_old}"), ("ISO_20261207_222631_lot185.2", f"Produced {iso_ok} compare={iso_old}")):
            rp = bat_dir / b_id / "01__000_step/final_report.md"
            rp.parent.mkdir(parents=True, exist_ok=True)
            rp.write_text(body, encoding="utf-8")

        cfg = {"global.output_base_dir": "data/runs", "global.metrics_dir": "data/metrics", "global.overture_base_dir": "data/in/overture", "global.overture_manifest_path": "data/in/overture/manifests/overture_manifest.json", "global.infra_manifest_path": "data/infra/manifests/infra_manifest.json", "global.valhalla_cache_dir": "data/infra/valhalla_cache"}
        tool = DatalakeCockpitTool(root_dir=ws, config=cfg)
        with patch("pyarrow.parquet.read_metadata", side_effect=AssertionError("pq.read_metadata must NOT be called")):
            idx = tool.build_index(include_archive=True)
            assert idx["infra"]["complete_4_tables_status"] == "OK"
            assert idx["infra"]["tables"]["transit_isochrones"]["complete"] == 2
            assert idx["infra"]["tables"]["transit_probes_res9_cache"]["complete"] == 2
            assert idx["infra"]["tables"]["valhalla_isochrones_pyramid"]["complete"] == 2
            assert idx["infra"]["tile_meta_index"][prof_id]["gtfs_bundle_hash"] == gtfs_h
            assert idx["infra"]["tile_meta_index"][prof_id]["table_dirs"]["transit_isochrones"].endswith(f"/{prof_id}__{gtfs_h}/transit_isochrones")
            assert idx["infra"]["tile_meta_index"][prof_id]["table_dirs"]["transit_probes_res9_cache"].endswith(f"/{prof_id}__{gtfs_h}/transit_probes_res9_cache")
            memo: Dict[Tuple[str, str, str, Tuple[str, ...]], str] = {}
            h_first = tool.compute_toi_scoped_cache_res6_hash(idx["infra"], [t1], prof_id, memo)
            assert h_first == expected_t1_hash and len(memo) == 1
            assert tool.compute_toi_scoped_cache_res6_hash(idx["infra"], [t1], prof_id, memo) == expected_t1_hash and len(memo) == 1
            assert tool.compute_toi_scoped_cache_res6_hash(idx["infra"], [t1], prof_id, {}) == expected_t1_hash

        # Overture ABSENT/LEGACY vs 6/6 OK
        assert idx["overture"]["symlink_target"] == rel and len(idx["overture"]["revisions"]) == 1
        assert idx["overture"]["active_datasets"]["benelux_border_corridor"]["derived_manifests"]["origins"]["status"] == "ABSENT/LEGACY"
        assert idx["overture"]["active_datasets"]["benelux_border_corridor"]["present_count"] == 5 and idx["overture"]["active_datasets"]["benelux_border_corridor"]["legacy_absent_count"] == 1
        assert idx["overture"]["active_datasets"]["brussels"]["derived_manifests"]["origins"]["status"] == "OK" and idx["overture"]["active_datasets"]["brussels"]["present_count"] == 6

        # Infra v3 + Triangle ALIGNED + Runs + Anti-FP retro mapping + 1-N graph + shared_routing table_dirs & disk fallback
        t_dirs_idx = idx["infra"]["tile_meta_index"][prof_id]["table_dirs"]
        assert t_dirs_idx["edges_res11_cache"].endswith("/shared_routing/edges_res11_cache")
        assert t_dirs_idx["macro_edges_res9_cache"].endswith("/shared_routing/macro_edges_res9_cache")
        assert idx["infra"]["stale_hash_total"] == 0 and idx["infra"]["complete_4_tables_status"] == "OK"
        assert idx["infra"]["tables"]["edges_res11_cache"]["sentinels"] == 1 and idx["infra"]["tables"]["valhalla_isochrones_pyramid"]["covered"] == 2
        assert idx["triangle"]["triangle_status"] == "ALIGNED"
        by_run = {r["run_id"]: r for r in idx["runs"]}
        assert by_run[iso_ok]["coherence_status"] == "ALIGNED" and by_run[iso_ok]["traceability_source"] == "native"
        assert by_run[iso_old]["coherence_status"] == "DRIFTED" and by_run[iso_old]["is_archived"] is True and by_run[iso_old]["lot_id"] == "lot184.4" and by_run[iso_old]["traceability_source"] == "batch_report"
        assert by_run[inf_run_id]["coherence_status"] == "ALIGNED" and by_run[inf_run_id]["lot_id"] == "lot183.9" and by_run[inf_run_id]["traceability_source"] == "batch_window"
        assert by_run[ov_run]["coherence_status"] == "ALIGNED" and by_run[ov_run]["coherence"]["applicable_count"] == 2 and by_run[ov_run]["coherence"]["lineage_fallback_source"] == ""
        # OVERTURE deterministic fallback (Crit A producer_run_id, Crit B inferred run_id + derived_manifests window, detail provenance, anti-FP FAILED/MISMATCH/outside)
        assert by_run[ov_fb_a]["coherence_status"] == "ALIGNED" and by_run[ov_fb_a]["coherence"]["lineage_fallback_source"] == "active_overture_manifest" and not by_run[ov_fb_a]["hashes"]["overture_origins_hash"]
        assert by_run[ov_fb_b]["coherence_status"] == "ALIGNED" and by_run[ov_fb_b]["overture_release"] == rel and by_run[ov_fb_b]["overture_dataset"] == "benelux_border_corridor" and by_run[ov_fb_b]["coherence"]["lineage_fallback_source"] == "active_overture_manifest"
        det_p = tool.render_run_detail_page(by_run[ov_fb_a], idx, ws / "det_ov_a.html", ws, depth=1)
        assert "active_overture_manifest" in det_p.read_text(encoding="utf-8")
        for neg_id in (ov_fail, ov_mis, ov_out):
            assert by_run[neg_id]["coherence_status"] == "DRIFTED" and by_run[neg_id]["coherence"]["lineage_fallback_source"] == ""
        rel_g = idx["relations"]
        assert iso_ok in rel_g["ov_to_iso_runs"][f"{rel}/benelux_border_corridor"] and iso_ok in rel_g["infra_rev_to_iso_runs"][inf_rev_id] and iso_ok in rel_g["infra_run_to_iso_runs"][inf_run_id]
        assert inf_rev_id in rel_g["iso_run_to_upstream"][iso_ok]["infra_revision_ids"] and ov_run in rel_g["iso_run_to_upstream"][iso_ok]["overture_run_ids"]
        assert iso_ok in rel_g["lot_to_runs"]["lot185.2"] and iso_old in rel_g["lot_to_runs"]["lot184.4"]

        # Disk-fallback parity when t1 is absent from cache_manifest.json but present under shared_routing/edges_res11_cache/
        saved_t1 = cm_doc["tables"]["edges_res11_cache"]["tiles"].pop(t1)
        cm_path.write_text(json.dumps(cm_doc), encoding="utf-8")
        idx_fb = tool.build_index(include_archive=False)
        assert tool.compute_toi_scoped_cache_res6_hash(idx_fb["infra"], [t1], prof_id, {}) == expected_t1_hash
        cm_doc["tables"]["edges_res11_cache"]["tiles"][t1] = saved_t1

        # Mutate 1 pillar tile hash -> Stale_Hash == 1 & TRIANGLE_DRIFT
        cm_doc["tables"]["edges_res11_cache"]["tiles"][t1]["overture_targets_hash"] = "deadbeef00001111"
        cm_path.write_text(json.dumps(cm_doc), encoding="utf-8")
        with patch("pyarrow.parquet.read_metadata", side_effect=AssertionError("pq.read_metadata must NOT be called")):
            idx_drift = tool.build_index(include_archive=False)
        assert idx_drift["infra"]["stale_hash_total"] == 1 and idx_drift["infra"]["complete_4_tables_status"] == "STALE_HASH"
        assert idx_drift["triangle"]["triangle_status"] == "TRIANGLE_DRIFT"
        assert all(r["coherence_status"] == "TRIANGLE_DRIFT" for r in idx_drift["runs"]) and idx_drift["summary"]["runs_archived"] == 0

        # CLI --help & --json-summary without PYTHONPATH
        no_py_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        for cli_args in (["--help"], ["--root-dir", str(ws), "--no-archive", "--json-summary"]):
            proc = subprocess.run([sys.executable, "tools/datalake_cockpit.py", *cli_args], env=no_py_env, capture_output=True, text=True)
            assert proc.returncode == 0, f"CLI {cli_args} failed: {proc.stdout}{proc.stderr}"
            if "--json-summary" in cli_args:
                assert json.loads(proc.stdout)["triangle"]["triangle_status"] == "TRIANGLE_DRIFT"
