# tests/tool/devex_cli/test_TOOL_DEVEX_12_cockpit_cli_and_hook.py

import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Any, Dict
from unittest.mock import patch
import yaml

import main as main_mod
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.datalake_cockpit import DatalakeCockpitTool
from tools.make_help import MakeHelpTool


class TestToolDevex12CockpitCliAndHook(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-12] [TOOL-DEVEX-01] [GLOBAL-ARC-46] [GLOBAL-ARC-52] Validates make cockpit CLI, main.py post-run hook & SSOT sync."""

    def test_TOOL_DEVEX_12_cockpit_cli_and_hook(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1. Makefile surface, .PHONY parity, make_help.py --check & dry-run matrix
        mk0_lines = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8").splitlines()
        phony_00 = [t for ln in mk0_lines if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
        assert "cockpit" in phony_00 and len(phony_00) == 34
        assert MakeHelpTool(root_dir=repo_root).validate_makefile_docs() == []

        help_std = subprocess.run(["make", "help"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        help_ex = subprocess.run(["make", "help", "examples=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "make cockpit" in help_std and "$ make cockpit" in help_ex

        dry_def = subprocess.run(["make", "-n", "cockpit"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/datalake_cockpit.py" in dry_def and '--out "data/cockpit"' in dry_def
        assert "--snapshot-run" not in dry_def and "--no-archive" not in dry_def and "--json-summary" not in dry_def

        dry_opts = subprocess.run(
            ["make", "-n", "cockpit", "out=tmp/cockpit_preview", "no_archive=1", "json=1"],
            cwd=str(repo_root), capture_output=True, text=True, check=True,
        ).stdout
        assert '--out "tmp/cockpit_preview"' in dry_opts and "--no-archive" in dry_opts and "--json-summary" in dry_opts

        dry_snap = subprocess.run(
            ["make", "-n", "cockpit", "run=ISO_DEMO"], cwd=str(repo_root), capture_output=True, text=True, check=True,
        ).stdout
        assert '--snapshot-run "ISO_DEMO"' in dry_snap and '--out "data/cockpit"' not in dry_snap

        dry_false = subprocess.run(
            ["make", "-n", "cockpit", "no_archive=0", "json=0"], cwd=str(repo_root), capture_output=True, text=True, check=True,
        ).stdout
        assert "--no-archive" not in dry_false and "--json-summary" not in dry_false

        # 2. Hermetic main.py post-run hook across all 3 DAGs (overture, infra, iso)
        ws = self.tmp_path / "cockpit_hook_ws"
        for sub in ("data/in/overture/manifests", "data/infra/manifests", "data/runs", "data/metrics", "data/batches", "tmp"):
            (ws / sub).mkdir(parents=True, exist_ok=True)
        (ws / "data/in/overture/manifests/overture_manifest.json").write_text(
            json.dumps({"schema_version": "overture_v3", "active_release": "2026-11-18.0", "datasets": {}}), encoding="utf-8",
        )
        (ws / "data/infra/manifests/infra_manifest.json").write_text(
            json.dumps({"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "revision_id": "REV_TEST", "active_gtfs_profile": "benelux_fr_de__gtfs_peak", "compiled_h3_res6_tiles": []}),
            encoding="utf-8",
        )

        ws_cfg: Dict[str, Any] = {
            **self.config,
            "global.output_base_dir": "data/runs",
            "global.active_toi": "brussels",
            "global.metrics_dir": "data/metrics",
            "global.overture_base_dir": "data/in/overture",
            "global.overture_manifest_path": "data/in/overture/manifests/overture_manifest.json",
            "global.infra_manifest_path": "data/infra/manifests/infra_manifest.json",
            "global.valhalla_cache_dir": "data/infra/valhalla_cache",
            "global.temp_spill_dir": (ws / "tmp/duckdb_spill").as_posix(),
        }
        for k in list(ws_cfg.keys()):
            if k.endswith(".enabled"):
                ws_cfg[k] = False

        write_min_lineage: Any = lambda rd, cfg, version="", dag_name="iso", build_id="": (
            rd / "lineage_manifest.json"
        ).write_text(
            json.dumps({
                "schema_version": "lineage_v1", "run_id": rd.name, "dag_name": dag_name,
                "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "active_toi": "brussels",
            }),
            encoding="utf-8",
        )

        orig_cwd = Path.cwd()
        href_re = re.compile(r'href="([^"]+)"')
        try:
            os.chdir(ws)
            with (
                patch.object(main_mod, "freeze_run_artifacts", side_effect=write_min_lineage),
                patch.object(main_mod, "verify_active_footprint_preflight"),
                patch.object(main_mod, "verify_infra_preflight"),
                patch.object(main_mod, "verify_overture_preflight"),
                patch.object(main_mod, "verify_lineage_pinning"),
                patch.object(main_mod, "execute_dag_stages"),
                patch.object(main_mod, "export_infra_maps"),
                patch.object(main_mod, "record_run_metrics"),
            ):
                for dag_n, pfx, page_name in (("overture", "OVERTURE_", "overture.html"), ("infra", "INFRA_", "infra.html"), ("iso", "ISO_", "iso.html")):
                    t0 = time.perf_counter()
                    main_mod.main(dag_name=dag_n, config=ws_cfg)
                    elapsed = time.perf_counter() - t0
                    assert elapsed < 2.0, f"Post-run cockpit hook for dag={dag_n} took {elapsed:.3f}s (>= 2.0s)"
                    dag_runs = sorted((ws / "data/runs" / dag_n).glob(f"{pfx}*"))
                    assert len(dag_runs) == 1
                    rdir = dag_runs[0]
                    exec_txt = rdir / f"execution_{rdir.name}.txt"
                    snap_dir = rdir / "reports/cockpit"
                    assert exec_txt.is_file() and (snap_dir / "index.html").is_file()
                    assert (snap_dir / "assets/cockpit.css").is_file() and (snap_dir / "assets/cockpit.js").is_file()
                    assert not (rdir / "html").exists(), f"Forbidden legacy html/ directory created in {rdir}"
                    snap_html = (snap_dir / "index.html").read_text(encoding="utf-8")
                    assert exec_txt.name in snap_html and re.search(r"(?:https?|file)://", snap_html, re.IGNORECASE) is None
                    for target_href in href_re.findall(snap_html):
                        path_only = target_href.split("?", 1)[0].split("#", 1)[0]
                        assert (snap_dir / path_only).resolve().exists(), f"Broken snapshot href '{target_href}'"
                    for portal_page in ("index.html", "overture.html", "infra.html", "iso.html", "e2e.html"):
                        p_html = (ws / "data/cockpit" / portal_page).read_text(encoding="utf-8")
                        assert re.search(r"(?:https?|file)://", p_html, re.IGNORECASE) is None
                    assert rdir.name in (ws / "data/cockpit/index.html").read_text(encoding="utf-8")
                    assert rdir.name in (ws / "data/cockpit" / page_name).read_text(encoding="utf-8")

            # 2bis. resolve_default_out_dir() honors default data/cockpit and global.data_dir override
            assert DatalakeCockpitTool(root_dir=ws, config=ws_cfg).resolve_default_out_dir() == ws / "data/cockpit"
            assert DatalakeCockpitTool(root_dir=ws, config={**ws_cfg, "global.data_dir": "custom_data"}).resolve_default_out_dir() == ws / "custom_data/cockpit"

            # 3. Hermetic pytest guard: never called when base_dir.is_absolute() OR active_toi == "test_toi"
            abs_cfg = {**ws_cfg, "global.output_base_dir": (self.tmp_path / "abs_runs").as_posix()}
            toi_cfg = {**ws_cfg, "global.active_toi": "test_toi"}
            with (
                patch.object(main_mod, "freeze_run_artifacts"),
                patch.object(main_mod, "verify_active_footprint_preflight"),
                patch.object(main_mod, "verify_infra_preflight"),
                patch.object(main_mod, "verify_overture_preflight"),
                patch.object(main_mod, "verify_lineage_pinning"),
                patch.object(main_mod, "execute_dag_stages"),
                patch.object(main_mod, "export_infra_maps"),
                patch.object(main_mod, "record_run_metrics"),
                patch.object(main_mod, "DatalakeCockpitTool") as mock_cockpit,
            ):
                main_mod.main(dag_name="iso", config=abs_cfg)
                main_mod.main(dag_name="iso", config=toi_cfg)
                assert mock_cockpit.call_count == 0

            # 4. Non-blocking resilience: cockpit failure logs WARNING [TOOL-DEVEX-12] and never aborts main()
            with (
                patch.object(main_mod, "freeze_run_artifacts", side_effect=write_min_lineage),
                patch.object(main_mod, "verify_active_footprint_preflight"),
                patch.object(main_mod, "verify_infra_preflight"),
                patch.object(main_mod, "verify_overture_preflight"),
                patch.object(main_mod, "verify_lineage_pinning"),
                patch.object(main_mod, "execute_dag_stages"),
                patch.object(main_mod, "export_infra_maps"),
                patch.object(main_mod, "record_run_metrics"),
                patch.object(DatalakeCockpitTool, "build_index", side_effect=RuntimeError("[TOOL-DEVEX-12] simulated cockpit failure")),
                patch.object(main_mod.main_logger, "warning") as mock_warn,
            ):
                main_mod.main(dag_name="iso", config=ws_cfg)
                warn_msgs = [str(c.args[0]) for c in mock_warn.call_args_list if c.args]
                assert any("[TOOL-DEVEX-12]" in m and "simulated cockpit failure" in m for m in warn_msgs)
        finally:
            os.chdir(orig_cwd)
            self.reset_telemetry_singletons()

        # 5. SSOT specs & meta_prompt.yaml synchronization
        meta_txt = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8")
        meta_lines = meta_txt.splitlines()
        meta_doc = yaml.safe_load(meta_txt)
        assert len(meta_lines) <= 240
        assert "TOOL-DEVEX-12" in meta_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]["specs"]
        assert "tools/datalake_cockpit.py" in meta_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]["transverse_files"]
        assert "make cockpit" in meta_doc["cli_investigation_routing"]["datalake_cockpit"] and "out=data/cockpit" in meta_doc["cli_investigation_routing"]["datalake_cockpit"]

        spec12_txt = (repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_12.yaml").read_text(encoding="utf-8")
        spec52_txt = (repo_root / "docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_52.yaml").read_text(encoding="utf-8")
        assert len(spec12_txt.splitlines()) <= 45 and "make cockpit" in spec12_txt and "CockpitLinkHelpersMixin" in spec12_txt and "CockpitE2eTimelineMixin" in spec12_txt and "data/cockpit" in spec12_txt and "test_TOOL_DEVEX_12_cockpit_cli_and_hook.py" in spec12_txt and "test_TOOL_DEVEX_12_cockpit_e2e_timeline.py" in spec12_txt
        assert len(spec52_txt.splitlines()) <= 45 and "TOOL-DEVEX-12" in spec52_txt and "make cockpit" in spec52_txt and "reports/cockpit/index.html" in spec52_txt and "data/cockpit/index.html" in spec52_txt
