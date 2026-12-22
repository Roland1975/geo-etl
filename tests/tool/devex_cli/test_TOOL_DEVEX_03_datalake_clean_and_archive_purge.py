# tests/tool/devex_cli/test_TOOL_DEVEX_03_datalake_clean_and_archive_purge.py

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict
import pytest

from tests.base_test import BaseGeoETLTest
from tools.clean_datalake import CleanDatalakeTool, main as clean_main
from tools.make_help import MakeHelpTool


class TestToolDevex03DatalakeCleanAndArchivePurge(BaseGeoETLTest):
    """[TOOL-DEVEX-03] [GLOBAL-ARC-27] [GLOBAL-ARC-52] Hermetic validation of CleanDatalakeTool, V3 whitelist, confinement & Makefile CLI."""

    def test_TOOL_DEVEX_03_datalake_clean_and_archive_purge(self) -> None:
        sb = self.tmp_path / "dl_clean_sb"
        real_data = sb / "real_datadisk"
        real_data.mkdir(parents=True)
        data_link = sb / "data"
        os.symlink(real_data, data_link)

        # 1) Build realistic V3 Data Lake layout behind a root symlink (mirroring /app/data -> /datadisk/geo-etl-data)
        ov_base = data_link / "in/overture"
        for d in (
            ov_base / "2026-11-18.0/brussels", ov_base / "2026-10-21.0/brussels",
            ov_base / ".staging/2026-11-18.0", ov_base / "manifests/releases", ov_base / "manifests/revisions",
            data_link / "in/drops/2026-12-04", data_link / "in/drops/2026-11-26",
            data_link / "infra/prepared/2026-12-04", data_link / "infra/prepared/2026-11-26",
            data_link / "infra/valhalla_cache/benelux_fr_de__osm__09449c397ccd57fb",
            data_link / "infra/valhalla_cache/benelux_fr_de__osm__09449c397ccd57fb/profiles/benelux_fr_de__gtfs_peak__be50315176832636",
            data_link / "infra/valhalla_cache/benelux_fr_de__osm__09449c397ccd57fb/profiles/benelux_fr_de__gtfs_peak__deadbeef88888888",
            data_link / "infra/valhalla_cache/benelux_fr_de__osm__d7a0bf68012b31a3",
            data_link / "infra/valhalla_cache/benelux_fr_de__osm__dae097261af7ed04/profiles/benelux_fr_de__gtfs_peak__obsolete11111111",
            data_link / "infra/valhalla_tiles/d7a0bf68012b31a3", data_link / "infra/valhalla_tiles/dae097261af7ed04",
            data_link / "infra/gtfs_patched/be50315176832636", data_link / "infra/gtfs_patched/8badb9008e84bdf4",
            data_link / "infra/transit_baseline/be50315176832636", data_link / "infra/transit_baseline/8badb9008e84bdf4",
            data_link / "infra/manifests/profiles", data_link / "infra/manifests/revisions", data_link / "infra/maps",
            data_link / "runs/iso/ISO_KEEP", data_link / "runs/iso/ISO_OLD", data_link / "runs/iso/_archive/ISO_ARCH",
            data_link / "runs/infra/INFRA_PROD", data_link / "runs/infra/INFRA_OLD",
            data_link / "runs/overture/OV_KEEP", data_link / "runs/overture/OV_OLD",
            data_link / "runs/run_disk", data_link / "runs/run_mem",
            data_link / "batches/ISO_20261208_active_lot187.2", data_link / "batches/_archive/ISO_20261101_old",
            data_link / "metrics", data_link / "cockpit", data_link / "temp_spill",
        ):
            d.mkdir(parents=True, exist_ok=True)
            (d / "payload.bin").write_bytes(b"x" * 2048)

        os.symlink("2026-11-18.0", ov_base / "active")
        os.symlink("d7a0bf68012b31a3", data_link / "infra/valhalla_tiles/active")
        os.symlink("2026-12-04", data_link / "infra/prepared/active")
        (ov_base / "manifests/overture_manifest.json").write_text(json.dumps({
            "active_release": "2026-11-18.0",
            "revision_id": "OVERTURE_REV_NEW",
            "previous_revision_id": "OVERTURE_REV_PREV",
        }), encoding="utf-8")
        for rname in ("2026-11-18.0.json", "2026-10-21.0.json"):
            (ov_base / "manifests/releases" / rname).write_text("{}", encoding="utf-8")
        for rname in ("OVERTURE_REV_NEW.json", "OVERTURE_REV_PREV.json", "OVERTURE_REV_OLD.json"):
            (ov_base / "manifests/revisions" / rname).write_text("{}", encoding="utf-8")

        inf_doc = {
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "v3_cache_layout": "h3_res6_v3",
            "osm_bundle_id": "benelux_fr_de__osm", "osm_graph_hash": "09449c397ccd57fb",
            "tiles_hash": "d7a0bf68012b31a3", "graph_hash": "d7a0bf68012b31a3", "gtfs_bundle_hash": "be50315176832636",
            "revision_id": "REV_ACT", "previous_revision_id": "REV_PREV", "producer_run_id": "INFRA_PROD",
            "active_artifacts": {
                "valhalla_cache": "data/infra/valhalla_cache/benelux_fr_de__osm__d7a0bf68012b31a3",
                "valhalla_v3_cache": "data/infra/valhalla_cache/benelux_fr_de__osm__09449c397ccd57fb",
                "valhalla_tiles": "data/infra/valhalla_tiles/d7a0bf68012b31a3",
                "gtfs_patched": "data/infra/gtfs_patched/be50315176832636",
                "transit_baseline": "data/infra/transit_baseline/be50315176832636",
            },
        }
        (data_link / "infra/manifests/infra_manifest.json").write_text(json.dumps(inf_doc), encoding="utf-8")
        (data_link / "infra/manifests/profiles/peak.json").write_text(json.dumps(inf_doc), encoding="utf-8")
        for rname in ("REV_ACT.json", "REV_PREV.json", "REV_CORRIDOR.json", "REV_OLD.json", "REV_MIGRATION_OLD.json"):
            (data_link / "infra/manifests/revisions" / rname).write_text(json.dumps(inf_doc), encoding="utf-8")
        for bfile in ("batch_queue.parquet", "batch_active.pid", "batch_worker.log"):
            (data_link / "batches" / bfile).write_bytes(b"active-batch-meta")
        prof_act_dir = data_link / "infra/valhalla_cache/benelux_fr_de__osm__09449c397ccd57fb/profiles/benelux_fr_de__gtfs_peak__be50315176832636"
        prof_obs_dir = data_link / "infra/valhalla_cache/benelux_fr_de__osm__09449c397ccd57fb/profiles/benelux_fr_de__gtfs_peak__deadbeef88888888"
        (prof_act_dir / "profile_cache_manifest.json").write_text(json.dumps({"gtfs_bundle_hash": "be50315176832636"}), encoding="utf-8")
        (prof_obs_dir / "profile_cache_manifest.json").write_text(json.dumps({"gtfs_bundle_hash": "deadbeef88888888"}), encoding="utf-8")

        cfg: Dict[str, Any] = dict(self.config)
        cfg["global.output_base_dir"] = (data_link / "runs").as_posix()
        cfg["global.overture_base_dir"] = ov_base.as_posix()
        cfg["global.overture_manifest_path"] = (ov_base / "manifests/overture_manifest.json").as_posix()
        cfg["global.infra_manifest_path"] = (data_link / "infra/manifests/infra_manifest.json").as_posix()
        cfg["global.valhalla_cache_dir"] = (data_link / "infra/valhalla_cache").as_posix()
        cfg["global.valhalla_tiles_base_dir"] = (data_link / "infra/valhalla_tiles").as_posix()
        cfg["global.gtfs_patched_base_dir"] = (data_link / "infra/gtfs_patched").as_posix()
        cfg["global.transit_baseline_dir"] = (data_link / "infra/transit_baseline").as_posix()
        cfg["global.infra_raw_drops_dir"] = (data_link / "in/drops").as_posix()
        cfg["global.infra_prepared_dir"] = (data_link / "infra/prepared").as_posix()
        cfg["global.infra_maps_dir"] = (data_link / "infra/maps").as_posix()
        cfg["global.metrics_dir"] = (data_link / "metrics").as_posix()
        cfg["global.active_infra_drop"] = "2026-12-04"

        tool = CleanDatalakeTool(root_dir=sb, config=cfg)

        # 2) Safe default dry-run: 0 disk mutation, no lock created, archives & old drops skipped without flags
        dry = tool.execute(keep_runs="ISO_KEEP,OV_KEEP", keep_infra_revs="REV_CORRIDOR.json")
        assert dry["mode"] == "dry_run" and dry["deleted_count"] == 0 and dry["candidates_count"] > 0
        assert dry["infra_valhalla_profile_cache_count"] == 1 and dry["beta_pins_count"] == 0 and dry["pins_index_refreshed"] is False
        assert "archives" not in dry["by_category"] and "old_drops" not in dry["by_category"]
        assert not (ov_base / ".overture_swap.lock").exists() and not (data_link / "infra/.infra_swap.lock").exists()
        assert (data_link / "runs/iso/ISO_OLD").is_dir() and (data_link / "in/drops/2026-11-26").is_dir()

        # Verify CLI --json output in dry-run via main()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = clean_main(["--data-dir", data_link.as_posix(), "--keep-runs", "ISO_KEEP,OV_KEEP", "--json"])
        assert rc == 0 and json.loads(buf.getvalue())["mode"] == "dry_run"

        # 3) Full apply purge with archives + old drops + explicit keep lists
        applied = tool.execute(
            apply=True, include_archives=True, purge_old_drops=True,
            keep_runs=["ISO_KEEP", "OV_KEEP"], keep_infra_revs=["REV_CORRIDOR"],
        )
        assert applied["mode"] == "apply" and applied["deleted_count"] == applied["candidates_count"] and applied["freed_bytes"] > 0
        assert applied["infra_valhalla_profile_cache_count"] == 1 and applied["by_category"]["infra_valhalla_profile_cache"]["deleted"] == 1

        # Purged obsolete artifacts (including legacy v2 cache d7a0bf68012b31a3 despite active_artifacts.valhalla_cache & orphan profile cache!)
        for gone in (
            ov_base / "2026-10-21.0", ov_base / "manifests/releases/2026-10-21.0.json",
            ov_base / "manifests/revisions/OVERTURE_REV_OLD.json", ov_base / ".staging/2026-11-18.0",
            prof_obs_dir,
            data_link / "infra/valhalla_cache/benelux_fr_de__osm__d7a0bf68012b31a3",
            data_link / "infra/valhalla_cache/benelux_fr_de__osm__dae097261af7ed04",
            data_link / "infra/valhalla_tiles/dae097261af7ed04",
            data_link / "infra/gtfs_patched/8badb9008e84bdf4", data_link / "infra/transit_baseline/8badb9008e84bdf4",
            data_link / "infra/manifests/revisions/REV_OLD.json", data_link / "infra/manifests/revisions/REV_MIGRATION_OLD.json",
            data_link / "in/drops/2026-11-26", data_link / "infra/prepared/2026-11-26",
            data_link / "runs/iso/ISO_OLD", data_link / "runs/infra/INFRA_OLD", data_link / "runs/overture/OV_OLD",
            data_link / "runs/run_disk", data_link / "runs/run_mem",
            data_link / "runs/iso/_archive/ISO_ARCH", data_link / "batches/_archive/ISO_20261101_old",
        ):
            assert not gone.exists(), f"[TOOL-DEVEX-03] Expected purged path still exists: {gone}"

        # Strictly protected V3 whitelist & operational files
        for kept in (
            ov_base / "2026-11-18.0", ov_base / "active", ov_base / "manifests/overture_manifest.json",
            ov_base / "manifests/releases/2026-11-18.0.json", ov_base / "manifests/revisions/OVERTURE_REV_NEW.json",
            ov_base / "manifests/revisions/OVERTURE_REV_PREV.json",
            data_link / "infra/valhalla_cache/benelux_fr_de__osm__09449c397ccd57fb", prof_act_dir,
            data_link / "infra/valhalla_tiles/d7a0bf68012b31a3", data_link / "infra/valhalla_tiles/active",
            data_link / "infra/gtfs_patched/be50315176832636", data_link / "infra/transit_baseline/be50315176832636",
            data_link / "infra/manifests/infra_manifest.json", data_link / "infra/manifests/profiles/peak.json",
            data_link / "infra/manifests/revisions/REV_ACT.json", data_link / "infra/manifests/revisions/REV_PREV.json",
            data_link / "infra/manifests/revisions/REV_CORRIDOR.json", data_link / "infra/maps/payload.bin",
            data_link / "in/drops/2026-12-04", data_link / "infra/prepared/2026-12-04", data_link / "infra/prepared/active",
            data_link / "runs/iso/ISO_KEEP", data_link / "runs/infra/INFRA_PROD", data_link / "runs/overture/OV_KEEP",
            data_link / "batches/ISO_20261208_active_lot187.2", data_link / "batches/batch_queue.parquet",
            data_link / "batches/batch_active.pid", data_link / "batches/batch_worker.log",
            data_link / "metrics/payload.bin", data_link / "cockpit/payload.bin", data_link / "temp_spill/payload.bin",
        ):
            assert kept.exists() or kept.is_symlink(), f"[TOOL-DEVEX-03] Protected path missing: {kept}"

        # 4) Second-pass idempotence (0 candidates, 0 deletions)
        idem = tool.execute(
            apply=True, include_archives=True, purge_old_drops=True,
            keep_runs=["ISO_KEEP", "OV_KEEP"], keep_infra_revs=["REV_CORRIDOR"],
        )
        assert idem["candidates_count"] == 0 and idem["deleted_count"] == 0 and idem["reclaimable_bytes"] == 0 and idem["infra_valhalla_profile_cache_count"] == 0

        # 5) Fail-Fast confinement rejection outside data_dir and on symlink targets (0 deletions)
        outside_dir = sb / "outside_escape/2025-01-01.0"
        outside_dir.mkdir(parents=True)
        (outside_dir / "keep.txt").write_text("safe", encoding="utf-8")
        esc_cfg = dict(cfg)
        esc_cfg["global.overture_base_dir"] = outside_dir.parent.as_posix()
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-03\].*\[GLOBAL-ARC-27\]"):
            CleanDatalakeTool(root_dir=sb, config=esc_cfg).execute(apply=True)
        assert (outside_dir / "keep.txt").is_file()
        sym_escape = data_link / "runs/iso/sym_escape"
        os.symlink(outside_dir, sym_escape)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-03\].*\[GLOBAL-ARC-27\]"):
            CleanDatalakeTool._assert_confined(sym_escape, data_link.resolve())

        # 6) Standalone CLI --help without PYTHONPATH, Makefile dry-runs & MakeHelpTool check
        repo_root = Path(__file__).resolve().parents[3]
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        help_res = subprocess.run([sys.executable, "tools/clean_datalake.py", "--help"], cwd=str(repo_root), env=clean_env, capture_output=True, text=True, check=True)
        assert "--apply" in help_res.stdout and "--include-archives" in help_res.stdout and "--purge-old-drops" in help_res.stdout and "--keep-betas" in help_res.stdout
        mk_dry = subprocess.run(["make", "-n", "datalake-clean", "apply=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/clean_datalake.py" in mk_dry and "--dry-run" in mk_dry and "--apply" not in mk_dry
        mk_apply = subprocess.run(
            ["make", "-n", "datalake-clean", "apply=1", "include_archives=1", "purge_old_drops=1", "keep_runs=R1", "keep_infra_revs=V1", "keep_betas=v1.04_beta001", "json=1"],
            cwd=str(repo_root), capture_output=True, text=True, check=True,
        ).stdout
        for flag in ("--apply", "--include-archives", "--purge-old-drops", '--keep-runs "R1"', '--keep-infra-revs "V1"', '--keep-betas "v1.04_beta001"', "--json"):
            assert flag in mk_apply
        assert MakeHelpTool(root_dir=repo_root).validate_makefile_docs() == []
