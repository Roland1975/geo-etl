# tests/tool/devex_cli/test_TOOL_DEVEX_12_cockpit_html_portal.py

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Dict
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.utils.time_capsule.capsule_lineage import compute_cache_res6_hash
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.datalake_cockpit import DatalakeCockpitTool
import tools.mixins.datalake_cockpit as cockpit_pkg
from tools.mixins.datalake_cockpit import (
    CANONICAL_9_HASH_KEYS, CockpitDetailPagesMixin, CockpitE2eTimelineMixin,
    CockpitHtmlRenderer, CockpitLayoutAssetsMixin, CockpitLinkHelpersMixin, CockpitOverviewPagesMixin, CockpitReleasePinsMixin,
)


class TestToolDevex12CockpitHtmlPortal(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-12] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Hermetic test for CockpitHtmlRenderer offline multi-page portal."""

    def test_TOOL_DEVEX_12_cockpit_html_portal(self) -> None:
        for sym in (CockpitHtmlRenderer, CockpitReleasePinsMixin, CockpitE2eTimelineMixin, CockpitLayoutAssetsMixin, CockpitLinkHelpersMixin, CockpitOverviewPagesMixin, CockpitDetailPagesMixin):
            assert sym in DatalakeCockpitTool.__mro__
            assert sym.__name__ in cockpit_pkg.__all__

        ws = self.tmp_path / "cockpit_portal_ws"
        ov_base, inf_base, runs_base, met_dir, bat_dir = ws / "data/in/overture", ws / "data/infra", ws / "data/runs", ws / "data/metrics", ws / "data/batches"
        for d in (ov_base / "manifests/revisions", inf_base / "manifests/revisions", runs_base / "iso/_archive", runs_base / "infra", runs_base / "overture", met_dir, bat_dir):
            d.mkdir(parents=True, exist_ok=True)

        rel, orig_c, tgt_c, orig_b, tgt_b = "2026-11-18.0", "1111aaaa2222bbbb", "3333cccc4444dddd", "5555eeee6666ffff", "7777aaaa8888bbbb"
        os.symlink(rel, ov_base / "active")
        for ds, oh, th, has_om in (("benelux_border_corridor", orig_c, tgt_c, False), ("brussels", orig_b, tgt_b, True)):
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
            if has_om:
                (ds_d / "derived/routing/origins_manifest.json").write_text(json.dumps({"manifest_schema": "overture_origins_v1", "generated_at_utc": "2026-12-07T18:00:00Z", "artifacts": {"ov_origins_res11": {"row_count": 30, "size_bytes": 1024}}}), encoding="utf-8")
        ov_man: Dict[str, Any] = {"schema_version": "overture_v3", "active_release": rel, "revision_id": "OVERTURE_REV_20261207T184652_2026-11-18.0", "updated_at_utc": "2026-12-07T18:46:52+00:00", "datasets": {"benelux_border_corridor": {"overture_origins_hash": orig_c, "overture_targets_hash": tgt_c, "total_rows": 43932092}, "brussels": {"overture_origins_hash": orig_b, "overture_targets_hash": tgt_b, "total_rows": 1827047}}}
        (ov_base / "manifests/overture_manifest.json").write_text(json.dumps(ov_man), encoding="utf-8")
        (ov_base / "manifests/revisions/OVERTURE_REV_20261207T184652_2026-11-18.0.json").write_text(json.dumps(ov_man), encoding="utf-8")

        osm_h, tiles_h, gtfs_h, vg_h, rcfg_h, pbf_h = "09449c397ccd57fb", "d7a0bf68012b31a3", "be50315176832636", "3a3484ca8377ac43", "51ca5a78b9d4dbff", "a" * 64
        prof_id, t1, t2 = "benelux_fr_de__gtfs_peak", "861fa4407ffffff", "861fa440fffffff"
        v3_cdir = inf_base / f"valhalla_cache/benelux_fr_de__osm__{osm_h}"
        v3_pdir = v3_cdir / f"profiles/{prof_id}__{gtfs_h}"
        tbl_dirs = {"edges_res11_cache": v3_cdir / "shared_routing/edges_res11_cache", "macro_edges_res9_cache": v3_cdir / "shared_routing/macro_edges_res9_cache", "shared_isochrones": v3_cdir / "shared_isochrones", "transit_isochrones": v3_pdir / "transit_isochrones", "transit_probes_res9_cache": v3_pdir / "transit_probes_res9_cache"}
        tile_stats: Dict[str, Dict[str, Dict[str, Any]]] = {k: {} for k in tbl_dirs}
        for tn, tdir in tbl_dirs.items():
            tdir.mkdir(parents=True, exist_ok=True)
            for th_hex, n_rows, is_sent in ((t1, 3, False), (t2, 0, True)):
                pq_p = tdir / f"h3_res6={th_hex}.parquet"
                pq.write_table(pa.table({"x": pa.array(list(range(n_rows)), type=pa.int64())}), pq_p.as_posix(), compression="ZSTD")
                ent: Dict[str, Any] = {"filename": pq_p.name, "rows": n_rows, "size_bytes": int(pq_p.stat().st_size), "sentinel": is_sent, "status": "complete"}
                if tn in ("edges_res11_cache", "macro_edges_res9_cache", "transit_probes_res9_cache"):
                    ent.update({"overture_origins_hash": orig_c, "overture_targets_hash": tgt_c, "routing_cfg_hash": rcfg_h})
                tile_stats[tn][th_hex] = ent
        exp_t1_h = compute_cache_res6_hash(tiles_h, gtfs_h, prof_id, [t1], tbl_dirs)
        exp_all_h = compute_cache_res6_hash(tiles_h, gtfs_h, prof_id, [t1, t2], tbl_dirs)
        (v3_cdir / "cache_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "osm_graph_hash": osm_h, "tiles_hash": tiles_h, "gtfs_bundle_hash": gtfs_h, "routing_cfg_hash": rcfg_h, "overture_origins_hash": orig_c, "overture_targets_hash": tgt_c, "tables": {k: {"tiles": tile_stats[k]} for k in ("edges_res11_cache", "macro_edges_res9_cache", "shared_isochrones")}}), encoding="utf-8")
        (v3_pdir / "profile_cache_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "profile_id": prof_id, "osm_graph_hash": osm_h, "tiles_hash": tiles_h, "gtfs_bundle_hash": gtfs_h, "routing_cfg_hash": rcfg_h, "overture_origins_hash": orig_c, "overture_targets_hash": tgt_c, "tables": {k: {"tiles": tile_stats[k]} for k in ("transit_isochrones", "transit_probes_res9_cache")}}), encoding="utf-8")

        inf_run = "INFRA_20261207T203201_2026-12-04_benelux_fr_de__gtfs_peak_brussels"
        inf_rev = f"REV_20261207T203225_{prof_id}_{tiles_h}"
        inf_man = {"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "revision_id": inf_rev, "producer_run_id": inf_run, "active_gtfs_profile": prof_id, "osm_bundle_id": "benelux_fr_de__osm", "drop_date": "2026-12-04", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "overture_origins_hash": orig_c, "overture_targets_hash": tgt_c, "routing_cfg_hash": rcfg_h, "osm_pbf_hash": pbf_h, "osm_graph_hash": osm_h, "gtfs_bundle_hash": gtfs_h, "tiles_hash": tiles_h, "valhalla_graph_hash": vg_h, "cache_res6_hash": exp_all_h, "compiled_h3_res6_tiles": [t1, t2], "active_artifacts": {"valhalla_v3_cache": v3_cdir.relative_to(ws).as_posix(), "valhalla_v3_profile_cache": v3_pdir.relative_to(ws).as_posix()}}
        (inf_base / "manifests/infra_manifest.json").write_text(json.dumps(inf_man), encoding="utf-8")
        (inf_base / f"manifests/revisions/{inf_rev}.json").write_text(json.dumps(inf_man), encoding="utf-8")

        iso_ok = "ISO_20261207T225415_2026-11-18.0_benelux_border_corridor_brussels"
        iso_old = "ISO_20261207T220251_2026-11-18.0_benelux_border_corridor_brussels"
        ov_run = "OVERTURE_20261207T184000_2026-11-18.0_benelux_border_corridor"
        iso_ok_dir = runs_base / "iso" / iso_ok
        (iso_ok_dir / "reports").mkdir(parents=True)
        (iso_ok_dir / "execution_iso.txt").write_text("ok\n", encoding="utf-8")
        (iso_ok_dir / "reproduce_e2e.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
        (iso_ok_dir / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "run_id": iso_ok, "dag_name": "iso", "created_at_utc": "2026-12-07T22:54:15+00:00", "build_id": "b335-lot185.2", "lot_id": "lot185.2", "batch_id": "ISO_20261207_222631_lot185.2", "git_commit": "4a184b63", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "active_toi": "brussels", "profile": prof_id, "res6_scope": [t1], "overture_origins_hash": orig_c, "overture_targets_hash": tgt_c, "routing_cfg_hash": rcfg_h, "osm_pbf_hash": pbf_h, "osm_graph_hash": osm_h, "gtfs_bundle_hash": gtfs_h, "tiles_hash": tiles_h, "valhalla_graph_hash": vg_h, "cache_res6_hash": exp_t1_h}), encoding="utf-8")
        (runs_base / "iso/_archive" / iso_old).mkdir(parents=True)
        (runs_base / "iso/_archive" / iso_old / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "run_id": iso_old, "dag_name": "iso", "created_at_utc": "2026-12-07T22:02:51+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "active_toi": "brussels", "profile": prof_id, "res6_scope": [t1], "osm_pbf_hash": pbf_h, "gtfs_bundle_hash": gtfs_h, "tiles_hash": tiles_h, "valhalla_graph_hash": vg_h, "cache_res6_hash": exp_t1_h}), encoding="utf-8")
        (runs_base / "infra" / inf_run).mkdir(parents=True)
        (runs_base / "infra" / inf_run / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "run_id": inf_run, "dag_name": "infra", "created_at_utc": "2026-12-07T20:32:01+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "profile": prof_id, "res6_scope": [t1, t2], "overture_origins_hash": orig_c, "overture_targets_hash": tgt_c, "routing_cfg_hash": rcfg_h, "osm_pbf_hash": pbf_h, "osm_graph_hash": osm_h, "gtfs_bundle_hash": gtfs_h, "tiles_hash": tiles_h, "valhalla_graph_hash": vg_h, "cache_res6_hash": exp_all_h}), encoding="utf-8")
        (runs_base / "overture" / ov_run).mkdir(parents=True)
        (runs_base / "overture" / ov_run / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "run_id": ov_run, "dag_name": "overture", "created_at_utc": "2026-12-07T18:40:00+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "overture_origins_hash": orig_c, "overture_targets_hash": tgt_c}), encoding="utf-8")

        pq.write_table(pa.table({"run_id": [iso_ok, iso_old], "ts_utc": ["2026-12-07T22:54:15+00:00", "2026-12-07T22:02:51+00:00"], "status": ["SUCCESS", "SUCCESS"], "wall_duration_s": [137.4, 138.1], "max_rss_mb": [1024.0, 1020.0], "valhalla_max_rss_mb": [0.0, 0.0], "disk_output_mb": [305.4, 305.3], "res6_tiles_count": [1, 1], "res12_cells_count": [363337, 363337]}), (met_dir / "run_metrics.parquet").as_posix())
        pq.write_table(pa.table({"batch_id": ["ISO_20261207_222631_lot185.2"], "lot": [185], "lot_minor": [2], "build_id": ["b335-lot185.2"], "status": ["DONE"], "started_at": ["2026-12-07 22:26:31"], "ended_at": ["2026-12-07 22:59:00"], "commit_sha": ["4a184b63"], "batch_path": ["data/batches/ISO_20261207_222631_lot185.2"]}), (bat_dir / "batch_queue.parquet").as_posix())
        rep_p = bat_dir / "ISO_20261207_222631_lot185.2/01__000_step/final_report.md"
        rep_p.parent.mkdir(parents=True, exist_ok=True)
        rep_p.write_text(f"Produced {iso_ok}\n", encoding="utf-8")

        cfg = {"global.output_base_dir": "data/runs", "global.metrics_dir": "data/metrics", "global.overture_base_dir": "data/in/overture", "global.overture_manifest_path": "data/in/overture/manifests/overture_manifest.json", "global.infra_manifest_path": "data/infra/manifests/infra_manifest.json", "global.valhalla_cache_dir": "data/infra/valhalla_cache"}
        tool = DatalakeCockpitTool(root_dir=ws, config=cfg)

        # Read-only default must perform zero atomic disk writes
        with patch("os.replace", wraps=os.replace) as rep_ro:
            ro_idx = tool.execute(out_dir=None, snapshot_run=None)
            assert rep_ro.call_count == 0 and "rendered_portal" not in ro_idx

        # Full portal rendering under data/cockpit + atomic os.replace + orphan details/*.html/.tmp.* pruning & idempotence
        out_dir = ws / "data/cockpit"
        (out_dir / "details").mkdir(parents=True, exist_ok=True)
        (out_dir / "details/iso_ORPHAN.html").write_text("stale", encoding="utf-8")
        (out_dir / "details/iso_ORPHAN.html.tmp.99999").write_text("tmp", encoding="utf-8")
        with patch("os.replace", wraps=os.replace) as rep_mock:
            idx = tool.execute(out_dir=out_dir)
            assert rep_mock.call_count >= 10
        assert idx["rendered_portal"]["mode"] == "portal" and idx["rendered_portal"]["overview_pages"] == 5 and idx["rendered_portal"]["pruned_detail_pages"] == 2
        assert not (out_dir / "details/iso_ORPHAN.html").exists() and not (out_dir / "details/iso_ORPHAN.html.tmp.99999").exists() and not list(out_dir.rglob("*.tmp.*"))
        assert tool.execute(out_dir=out_dir)["rendered_portal"]["pruned_detail_pages"] == 0

        ov_ds_rel = tool.detail_page_relpath("ov_ds", f"{rel}/benelux_border_corridor")
        ov_run_rel = tool.detail_page_relpath("ov_run", ov_run)
        ir_rel = tool.detail_page_relpath("infra_rev", inf_rev)
        irun_rel = tool.detail_page_relpath("infra_run", inf_run)
        iso_ok_rel = tool.detail_page_relpath("iso", iso_ok)
        iso_old_rel = tool.detail_page_relpath("iso", iso_old)
        for req_rel in ("assets/cockpit.css", "assets/cockpit.js", "index.html", "overture.html", "infra.html", "iso.html", "e2e.html", ov_ds_rel, ov_run_rel, ir_rel, irun_rel, iso_ok_rel, iso_old_rel):
            assert (out_dir / req_rel).is_file(), f"Missing generated portal file: {req_rel}"

        # Zero http(s):// and zero file:// across all generated files + 100% valid relative hrefs (files, dirs & ?q=)
        href_re = re.compile(r'href="([^"]+)"')
        for gen_f in sorted(out_dir.rglob("*")):
            if gen_f.is_file() and gen_f.suffix in (".html", ".css", ".js"):
                txt = gen_f.read_text(encoding="utf-8")
                assert re.search(r"(?:https?|file)://", txt, re.IGNORECASE) is None, f"Forbidden URL scheme in {gen_f}"
                if gen_f.suffix == ".html":
                    for target_href in href_re.findall(txt):
                        path_only = target_href.split("?", 1)[0].split("#", 1)[0]
                        assert (gen_f.parent / path_only).resolve().exists(), f"Broken href '{target_href}' in {gen_f}"

        # Theme toggle, ?q= filter init, archives, clickable cells/9-key/ISO->INFRA+OVERTURE & relative disk links
        css_txt, js_txt = (out_dir / "assets/cockpit.css").read_text(encoding="utf-8"), (out_dir / "assets/cockpit.js").read_text(encoding="utf-8")
        idx_txt, ov_txt = (out_dir / "index.html").read_text(encoding="utf-8"), (out_dir / "overture.html").read_text(encoding="utf-8")
        inf_txt, iso_txt = (out_dir / "infra.html").read_text(encoding="utf-8"), (out_dir / "iso.html").read_text(encoding="utf-8")
        assert 'data-theme="light"' in css_txt
        assert "localStorage" in js_txt and "geo_etl_cockpit_theme" in js_txt and "theme-toggle" in js_txt and "URLSearchParams" in js_txt
        assert 'id="theme-toggle"' in iso_txt and 'id="toggle-archive"' in iso_txt and "data-filter-search" in iso_txt and 'data-filter-col="coherence"' in iso_txt
        assert 'data-archived="true"' in iso_txt and 'data-archived="false"' in iso_txt
        assert f'href="{ov_ds_rel}"><code>{orig_c}</code></a>' in idx_txt and f'href="{ir_rel}"><code>{tiles_h}</code></a>' in idx_txt
        assert "infra.html?q=benelux_border_corridor" in ov_txt and "iso.html?q=benelux_border_corridor" in ov_txt
        assert f'href="{ov_ds_rel}">benelux_border_corridor</a>' in inf_txt
        assert f'href="{ir_rel}"><code>{inf_rev}</code></a>' in iso_txt and f'href="{irun_rel}"><code>{inf_run}</code></a>' in iso_txt and 'href="iso.html?q=ALIGNED"' in iso_txt

        ov_ds_txt, ir_txt = (out_dir / ov_ds_rel).read_text(encoding="utf-8"), (out_dir / ir_rel).read_text(encoding="utf-8")
        iso_ok_txt, iso_old_txt = (out_dir / iso_ok_rel).read_text(encoding="utf-8"), (out_dir / iso_old_rel).read_text(encoding="utf-8")
        assert Path(ir_rel).name in ov_ds_txt and Path(iso_ok_rel).name in ov_ds_txt and "ABSENT/LEGACY" in ov_ds_txt and "../iso.html?q=benelux_border_corridor" in ov_ds_txt
        assert Path(ov_ds_rel).name in ir_txt and Path(irun_rel).name in ir_txt and Path(iso_ok_rel).name in ir_txt
        assert Path(ov_ds_rel).name in iso_ok_txt and Path(ir_rel).name in iso_ok_txt and Path(irun_rel).name in iso_ok_txt and "Upstream INFRA (Rev / Run)" in iso_ok_txt
        assert f'href="{Path(ov_ds_rel).name}"><code>{orig_c}</code></a>' in iso_ok_txt and f'href="{Path(ir_rel).name}"><code>{tiles_h}</code></a>' in iso_ok_txt
        for hk in CANONICAL_9_HASH_KEYS:
            assert hk in iso_ok_txt
        assert "MATCH" in iso_ok_txt and "MISSING" in iso_old_txt and "H3 Res 6" in iso_ok_txt
        assert "Direct Relative Disk Links" in iso_ok_txt and "lineage_manifest.json" in iso_ok_txt and "final_report.md" in iso_ok_txt
        assert f'href="../../runs/iso/{iso_ok}/reproduce_e2e.sh">reproduce_e2e.sh</a>' in iso_ok_txt and "reproduce_e2e.sh" not in iso_old_txt

        # CLI --snapshot-run without PYTHONPATH + Fail-Fast on unknown run_id + unknown detail kind + file:// sanitization
        no_py_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        proc = subprocess.run([sys.executable, "tools/datalake_cockpit.py", "--root-dir", str(ws), "--snapshot-run", iso_ok, "--json-summary"], env=no_py_env, capture_output=True, text=True)
        assert proc.returncode == 0, f"Snapshot CLI failed: {proc.stdout}{proc.stderr}"
        payload = json.loads(proc.stdout)
        assert payload["rendered_portal"]["mode"] == "snapshot" and "pruned_detail_pages" not in payload["rendered_portal"] and (out_dir / "index.html").is_file()
        snap_dir = iso_ok_dir / "reports/cockpit"
        assert (snap_dir / "index.html").is_file() and (snap_dir / "assets/cockpit.css").is_file() and (snap_dir / "assets/cockpit.js").is_file()
        assert not (iso_ok_dir / "html").exists()
        snap_txt = (snap_dir / "index.html").read_text(encoding="utf-8")
        assert re.search(r"(?:https?|file)://", snap_txt, re.IGNORECASE) is None and 'href="../../reproduce_e2e.sh">reproduce_e2e.sh</a>' in snap_txt
        for target_href in href_re.findall(snap_txt):
            path_only = target_href.split("?", 1)[0].split("#", 1)[0]
            assert (snap_dir / path_only).resolve().exists(), f"Broken snapshot href '{target_href}'"

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-12\]"):
            tool.execute(snapshot_run="ISO_DOES_NOT_EXIST")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-12\]"):
            tool.detail_page_relpath("invalid_kind", "x")
        san_p = tool.write_text_atomic(self.tmp_path / "san.html", "https://cdn.example/x http://a/b file:///app/x")
        san_txt = san_p.read_text(encoding="utf-8")
        assert re.search(r"(?:https?|file)://", san_txt, re.IGNORECASE) is None

        # Symlink-safe rel_fs_href parity (simulating /app/data -> external disk mount + trailing slash on dirs)
        ext_disk = self.tmp_path / "external_disk/geo_data"
        (ext_disk / "in/overture/manifests").mkdir(parents=True, exist_ok=True)
        ext_man = ext_disk / "in/overture/manifests/overture_manifest.json"
        ext_man.write_text("{}", encoding="utf-8")
        sym_ws = self.tmp_path / "sym_app"
        (sym_ws / "tmp/cockpit_preview").mkdir(parents=True, exist_ok=True)
        os.symlink(ext_disk, sym_ws / "data")
        (sym_ws / "data/cockpit").mkdir(parents=True, exist_ok=True)
        assert tool.rel_fs_href(sym_ws / "data/cockpit/overture.html", sym_ws / "data/in/overture/manifests/overture_manifest.json") == "../in/overture/manifests/overture_manifest.json"
        assert tool.rel_fs_href(sym_ws / "tmp/cockpit_preview/overture.html", sym_ws / "data/in/overture/manifests/overture_manifest.json") == "../../data/in/overture/manifests/overture_manifest.json"
        assert tool.rel_fs_href(sym_ws / "data/cockpit/index.html", sym_ws / "data/in/overture/manifests") == "../in/overture/manifests/"
        assert "final_report.md" in idx_txt and any(b.get("report_path") for b in idx["batches"])

        # EXP_* capsule detail page, non-pruning, index/e2e links & capsule-first OVERTURE_*/derived/ resolution
        exp_run = "EXP_20261207T233000_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.02"
        exp_dir = runs_base / "exports" / exp_run
        (exp_dir / "release_v1.02").mkdir(parents=True)
        (exp_dir / "MASTER_CATALOG_AND_PRICING_MATRIX.md").write_text("# Master Catalog\n", encoding="utf-8")
        (exp_dir / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "run_id": exp_run, "dag_name": "exports", "created_at_utc": "2026-12-07T23:30:00+00:00", "overture_release": rel, "overture_dataset": "benelux_border_corridor", "active_toi": "benelux_fr_de", "parent_iso_run_id": iso_ok, "overture_run_id": ov_run, "catalog_version": "v1.02", "build_id": "b335-lot185.2", "lot_id": "lot185.2"}), encoding="utf-8")
        ov_cap_der = runs_base / "overture" / ov_run / "derived"
        for sub, fn in (("divisions", "divisions_manifest.json"), ("profiles", "profiles_manifest.json"), ("morphology", "road_network_manifest.json"), ("morphology", "morphology_manifest.json"), ("routing", "routing_manifest.json")):
            mp_c = ov_cap_der / sub / fn
            mp_c.parent.mkdir(parents=True, exist_ok=True)
            mp_c.write_text(json.dumps({"manifest_schema": f"overture_{sub}_v1", "artifacts": {"ov_origins_res11": {"row_count": 77, "size_bytes": 1024}}}), encoding="utf-8")
        ov_man["datasets"]["benelux_border_corridor"]["derived_run_id"] = ov_run
        (ov_base / "manifests/overture_manifest.json").write_text(json.dumps(ov_man), encoding="utf-8")
        idx2 = tool.execute(out_dir=out_dir)
        exp_rel = tool.detail_page_relpath("exp_run", exp_run)
        assert (out_dir / exp_rel).is_file() and idx2["rendered_portal"]["pruned_detail_pages"] == 0
        assert idx2["overture"]["active_datasets"]["benelux_border_corridor"]["derived_run_id"] == ov_run
        assert f"runs/overture/{ov_run}/derived/divisions/divisions_manifest.json" in idx2["overture"]["active_datasets"]["benelux_border_corridor"]["derived_manifests"]["divisions"]["path"]
        exp_det_txt, idx2_txt, e2e2_txt, ov_ds2_txt = [(out_dir / p).read_text(encoding="utf-8") for p in (exp_rel, "index.html", "e2e.html", ov_ds_rel)]
        assert "Parent ISO Run" in exp_det_txt and Path(iso_ok_rel).name in exp_det_txt and "MASTER_CATALOG_AND_PRICING_MATRIX.md" in exp_det_txt and "release_v1.02" in exp_det_txt
        assert f'href="{exp_rel}"' in idx2_txt and "exp=1" in idx2_txt and f'href="{exp_rel}"' in e2e2_txt and "dataset_manifest.json" in ov_ds2_txt
        for gen_f in sorted(out_dir.rglob("*.html")):
            for target_href in href_re.findall(gen_f.read_text(encoding="utf-8")):
                assert (gen_f.parent / target_href.split("?", 1)[0].split("#", 1)[0]).resolve().exists(), f"Broken href '{target_href}' in {gen_f}"
