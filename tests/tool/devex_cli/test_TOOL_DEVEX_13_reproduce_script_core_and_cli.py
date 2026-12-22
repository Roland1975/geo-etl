# tests/tool/devex_cli/test_TOOL_DEVEX_13_reproduce_script_core_and_cli.py

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import Any, Dict, Set
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tools.make_help import EXCLUDED_DEPRECATED_AND_ALIASES, MAKEFILE_SECTIONS, MakeHelpTool
from tools.reproduce_script import ReproduceScriptTool


class TestToolDevex13ReproduceScriptCoreAndCli(BaseGeoETLTest):
    """[TOOL-DEVEX-13] [TOOL-DEVEX-01] [TOOL-DEVEX-05] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Validates E2E reproduce script engine & CLI."""

    def test_TOOL_DEVEX_13_reproduce_script_core_and_cli(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]

        # 1. Makefile surface, .PHONY parity (41), make_help.py --check & autonomous CLI without PYTHONPATH
        mk0_lines = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8").splitlines()
        phony_00 = [t for ln in mk0_lines if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
        assert "reproduce-script" in phony_00 and len(phony_00) == 40
        assert MakeHelpTool(root_dir=repo_root).validate_makefile_docs() == []

        all_phony: Set[str] = {
            t for rel, _title in MAKEFILE_SECTIONS
            for ln in (repo_root / rel).read_text(encoding="utf-8").splitlines()
            if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()
        }
        dry_base = subprocess.run(["make", "-n", "reproduce-script"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/reproduce_script.py" in dry_base
        dry_full = subprocess.run(
            ["make", "-n", "reproduce-script", "toi=brussels", "release=auto", "drop=auto", "fetch_overture=1", "fetch_osm=1", "fetch_gtfs=0", "out=tmp/x.sh", "json=1"],
            cwd=str(repo_root), capture_output=True, text=True, check=True,
        ).stdout
        for tok in ('--toi "brussels"', '--release "auto"', '--drop "auto"', '--fetch-overture "1"', '--fetch-osm "1"', '--fetch-gtfs "0"', '--out "tmp/x.sh"', "--json"):
            assert tok in dry_full

        no_pypath = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        r_help = subprocess.run([sys.executable, "tools/reproduce_script.py", "--help"], cwd=str(repo_root), env=no_pypath, capture_output=True, text=True)
        assert r_help.returncode == 0 and "--resolve-release" in r_help.stdout and "--resolve-drop" in r_help.stdout
        r_drop = subprocess.run([sys.executable, "tools/reproduce_script.py", "--resolve-drop"], cwd=str(repo_root), env=no_pypath, capture_output=True, text=True)
        assert r_drop.returncode == 0 and re.match(r"^\d{4}-\d{2}-\d{2}$", r_drop.stdout.strip())

        # 2. Forward mode: brussels + auto + fetch_overture/osm -> atomic 0o755, bash -n, --help, --dry-run, .PHONY parity & ordering
        fwd_out = self.tmp_path / "fwd/reproduce_brussels.sh"
        tool_repo = ReproduceScriptTool(root_dir=repo_root, config=self.config)
        res_fwd = tool_repo.execute(toi="brussels", release="auto", drop_date="auto", fetch_overture=True, fetch_osm=True, fetch_gtfs=False, out_path=fwd_out)
        assert res_fwd["mode"] == "forward" and res_fwd["dataset"] == "brussels" and fwd_out.is_file()
        assert (stat.S_IMODE(fwd_out.stat().st_mode) & 0o755) == 0o755
        assert not list(fwd_out.parent.glob("*.tmp.*"))
        assert subprocess.run(["bash", "-n", str(fwd_out)], capture_output=True, text=True).returncode == 0
        h_out = subprocess.run(["bash", str(fwd_out), "--help"], capture_output=True, text=True)
        assert h_out.returncode == 0 and "--dry-run" in h_out.stdout and "--execute" in h_out.stdout
        assert subprocess.run(["bash", str(fwd_out), "--bad-flag"], capture_output=True, text=True).returncode == 2
        d_out = subprocess.run(["bash", str(fwd_out), "--dry-run"], capture_output=True, text=True, check=True).stdout
        assert "--resolve-release" in d_out and "--resolve-drop" in d_out
        emitted_targets = re.findall(r"\[DRY-RUN\] make ([a-zA-Z0-9_-]+)", d_out)
        assert emitted_targets and set(emitted_targets).issubset(all_phony)
        assert not (set(emitted_targets) & set(EXCLUDED_DEPRECATED_AND_ALIASES))
        assert d_out.index("make overture-diff") < d_out.index("make overture-promote")
        assert "sync_ini=0" in d_out and "make sources-fetch target_drop=auto only=osm" in d_out
        assert d_out.count("[DRY-RUN] make valhalla-restart") == 2
        vr1 = d_out.index("[DRY-RUN] make valhalla-restart")
        vr2 = d_out.index("[DRY-RUN] make valhalla-restart", vr1 + 1)
        assert vr1 < d_out.index("make infra-activate stages=40-55") < vr2 < d_out.index("make infra-promote") < d_out.index("make valhalla-stop") < d_out.index("make etl")
        assert "make infra-check offline=1" in d_out and "make cockpit" in d_out
        slice_vars = ("RUN_OVERTURE", "RUN_INFRA_0_30", "RUN_INFRA_40_55", "RUN_INFRA_PROMOTE", "RUN_ISO", "RUN_COCKPIT", "INFRA_STAGES_40_55")
        assert all(v in res_fwd["script"] and v in h_out.stdout for v in slice_vars)
        d_s2a = subprocess.run(["bash", str(fwd_out), "--dry-run"], env={**os.environ, "RUN_INFRA_PROMOTE": "0", "RUN_ISO": "0", "RUN_COCKPIT": "0", "INFRA_STAGES_40_55": "40-45"}, capture_output=True, text=True, check=True).stdout
        assert all(t in d_s2a for t in ("make overture", "make infra-prepare", "make valhalla-restart", "stages=40-45")) and all(t not in d_s2a for t in ("make infra-promote", "make valhalla-stop", "make etl", "make cockpit"))
        d_s2b = subprocess.run(["bash", str(fwd_out), "--dry-run"], env={**os.environ, "RUN_OVERTURE": "0", "RUN_INFRA_0_30": "0", "INFRA_STAGES_40_55": "50-55"}, capture_output=True, text=True, check=True).stdout
        assert all(t not in d_s2b for t in ("make overture", "make sources-discover", "make infra-prepare", "stages=0-30")) and all(t in d_s2b for t in ("make valhalla-restart", "stages=50-55", "make infra-promote", "make valhalla-stop", "make etl", "make cockpit"))
        d_no40 = subprocess.run(["bash", str(fwd_out), "--dry-run"], env={**os.environ, "RUN_INFRA_40_55": "0"}, capture_output=True, text=True, check=True).stdout
        assert d_no40.count("[DRY-RUN] make valhalla-restart") == 1 and "stages=40-55" not in d_no40
        assert d_no40.index("make valhalla-restart") < d_no40.index("make infra-promote")
        d_no40_np = subprocess.run(["bash", str(fwd_out), "--dry-run"], env={**os.environ, "RUN_INFRA_40_55": "0", "RUN_INFRA_PROMOTE": "0"}, capture_output=True, text=True, check=True).stdout
        assert "make valhalla-restart" not in d_no40_np and "make infra-promote" not in d_no40_np

        # 3. Runtime auto resolvers (STAC + offline fallback + UTC + manifest/prepared/config + Fail-Fast)
        ws = self.tmp_path / "ws_repro"
        for sub in ("data/in/overture/manifests", "data/infra/manifests/revisions", "data/infra/prepared/active", "data/runs/iso/_archive", "data/runs/infra", "data/runs/overture"):
            (ws / sub).mkdir(parents=True, exist_ok=True)
        ws_cfg: Dict[str, Any] = {
            **self.config,
            "global.output_base_dir": "data/runs", "global.overture_base_dir": "data/in/overture",
            "global.overture_manifest_path": "data/in/overture/manifests/overture_manifest.json",
            "global.infra_manifest_path": "data/infra/manifests/infra_manifest.json",
            "global.infra_prepared_dir": "data/infra/prepared", "global.active_infra_drop": "2026-11-26",
        }
        assert ReproduceScriptTool.resolve_runtime_auto_release(ws_cfg, ws, fetch_overture=True, stac_releases_fn=lambda: ["2026-10-21.0", "2026-12-18.0"]) == "2026-12-18.0"
        assert ReproduceScriptTool.resolve_runtime_auto_release(ws_cfg, ws, fetch_overture=True, stac_releases_fn=lambda: (["2026-10-21.0", "2026-11-18.0"], "2026-11-18.0")) == "2026-11-18.0"
        assert ReproduceScriptTool.resolve_runtime_auto_release(ws_cfg, ws, fetch_overture=True, stac_releases_fn=lambda: (["2026-10-21.0", "2026-12-18.0"], "")) == "2026-12-18.0"
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-13\]"):
            ReproduceScriptTool.resolve_runtime_auto_release(ws_cfg, ws, fetch_overture=True, stac_releases_fn=lambda: [])
        with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-13\]"):
            ReproduceScriptTool.resolve_runtime_auto_release(ws_cfg, ws, fetch_overture=True, stac_releases_fn=lambda: ([], ""))
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-13\]"):
            ReproduceScriptTool.resolve_runtime_auto_release(ws_cfg, ws, fetch_overture=False)
        (ws / "data/in/overture/2026-11-18.0/benelux_border_corridor").mkdir(parents=True, exist_ok=True)
        assert ReproduceScriptTool.resolve_runtime_auto_release(ws_cfg, ws, fetch_overture=False) == "2026-11-18.0"
        (ws / "data/in/overture/2026-12-01.0").mkdir(parents=True, exist_ok=True)
        (ws / "data/in/overture/active").symlink_to(ws / "data/in/overture/2026-12-01.0")
        assert ReproduceScriptTool.resolve_runtime_auto_release(ws_cfg, ws, fetch_overture=False) == "2026-12-01.0"
        (ws / "data/in/overture/manifests/overture_manifest.json").write_text(json.dumps({"active_release": "2026-11-18.0", "datasets": {}}), encoding="utf-8")
        assert ReproduceScriptTool.resolve_runtime_auto_release(ws_cfg, ws, fetch_overture=False) == "2026-11-18.0"

        assert ReproduceScriptTool.resolve_runtime_auto_drop(ws_cfg, ws, fetch_osm=True, utc_now_fn=lambda: datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)) == "2026-12-09"
        assert ReproduceScriptTool.resolve_runtime_auto_drop(ws_cfg, ws) == "2026-11-26"
        (ws / "data/infra/prepared/active/infra_prepared_manifest.json").write_text(json.dumps({"drop_id": "2026-12-02"}), encoding="utf-8")
        assert ReproduceScriptTool.resolve_runtime_auto_drop(ws_cfg, ws) == "2026-12-02"
        (ws / "data/infra/manifests/infra_manifest.json").write_text(json.dumps({"drop_date": "2026-12-04", "active_gtfs_profile": "benelux_fr_de__gtfs_peak", "osm_bundle_id": "benelux_fr_de__osm", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor"}), encoding="utf-8")
        assert ReproduceScriptTool.resolve_runtime_auto_drop(ws_cfg, ws) == "2026-12-04"
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-13\]"):
            ReproduceScriptTool.resolve_runtime_auto_drop({**ws_cfg, "global.active_infra_drop": "", "global.infra_manifest_path": "missing.json", "global.infra_prepared_dir": "missing_prep"}, ws)

        # 4. Reverse mode: active & _archive/ ISO with purged OVERTURE+INFRA parents, INFRA 40-55 vs 0-55, OVERTURE lean_mode
        (ws / "data/in/overture/2026-11-18.0/benelux_border_corridor/dataset_manifest.json").write_text(json.dumps({"producer_run_id": "OVERTURE_PURGED", "lean_mode": True}), encoding="utf-8")
        (ws / "data/infra/manifests/revisions/REV_20261204_peak_aaaa1111.json").write_text(json.dumps({"revision_id": "REV_20261204_peak_aaaa1111", "tiles_hash": "aaaa1111", "gtfs_bundle_hash": "bbbb2222", "producer_run_id": "INFRA_PURGED", "drop_date": "2026-12-04", "active_gtfs_profile": "benelux_fr_de__gtfs_peak", "osm_bundle_id": "benelux_fr_de__osm", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor"}), encoding="utf-8")
        iso_arch = ws / "data/runs/iso/_archive/ISO_20261208T100000_2026-11-18.0_benelux_border_corridor_brussels"
        iso_arch.mkdir(parents=True, exist_ok=True)
        (iso_arch / "lineage_manifest.json").write_text(json.dumps({"dag_name": "iso", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "active_toi": "brussels", "tiles_hash": "aaaa1111", "gtfs_bundle_hash": "bbbb2222", "pinned_baseline_run": "ISO_REF", "pinned_res6_scope": ["861fa4407ffffff"]}), encoding="utf-8")
        (iso_arch / "ISO_20261208100000_override.ini").write_text("[global]\nactive_toi = brussels\n", encoding="utf-8")

        ws_tool = ReproduceScriptTool(root_dir=ws, config=ws_cfg)
        fwd_ws = ws_tool.execute(toi="brussels", release="auto", drop_date="auto", fetch_overture=True, fetch_osm=True, fetch_gtfs=False, out_path=ws / "tmp_fwd.sh")
        assert f"# Generator Cmd : make reproduce-script toi=brussels dataset=brussels profile={fwd_ws['profile']} release=auto drop=auto fetch_overture=1 fetch_osm=1 fetch_gtfs=0 out=tmp_fwd.sh\n" in fwd_ws["script"]
        fwd_no_out = ws_tool.execute(toi="brussels", release="auto", drop_date="auto", fetch_overture=True, fetch_osm=False, fetch_gtfs=False, out_path=None)
        assert f"# Generator Cmd : make reproduce-script toi=brussels dataset=brussels profile={fwd_no_out['profile']} release=auto drop=auto fetch_overture=1 fetch_osm=0 fetch_gtfs=0\n" in fwd_no_out["script"]

        rev_iso = ws_tool.execute(run_id=iso_arch.name, out_path=ws / "tmp_rev_iso.sh")
        assert f"# Generator Cmd : make reproduce-script run={iso_arch.name} dag=iso out=tmp_rev_iso.sh\n" in rev_iso["script"]
        ext_dir = self.tmp_path / "ext_datadisk"
        ext_dir.mkdir(parents=True, exist_ok=True)
        (ws / "sym_data").symlink_to(ext_dir)
        rev_sym = ws_tool.execute(run_id=iso_arch.name, out_path=ws / "sym_data/reproduce_e2e.sh")
        assert f"# Generator Cmd : make reproduce-script run={iso_arch.name} dag=iso out=sym_data/reproduce_e2e.sh\n" in rev_sym["script"]
        rev_iso_no_out = ws_tool.execute(run_id=iso_arch.name, out_path=None)
        assert f"# Generator Cmd : make reproduce-script run={iso_arch.name} dag=iso\n" in rev_iso_no_out["script"]
        assert rev_iso["mode"] == "reverse" and rev_iso["provenance"]["overture"] == "active_overture_manifest"
        assert rev_iso["provenance"]["infra"] == "infra_revision:REV_20261204_peak_aaaa1111" and rev_iso["provenance"]["iso"] == f"capsule:{iso_arch.name}"
        assert subprocess.run(["bash", "-n", str(ws / "tmp_rev_iso.sh")], capture_output=True, text=True).returncode == 0
        iso_dry = subprocess.run(["bash", str(ws / "tmp_rev_iso.sh"), "--dry-run"], capture_output=True, text=True, check=True).stdout
        assert "lean=1" in iso_dry and "baseline_run=ISO_REF" in iso_dry and "res6_scope=861fa4407ffffff" in iso_dry and "make etl" in iso_dry

        inf_40 = ws / "data/runs/infra/INFRA_20261207T200000_2026-12-04_benelux_fr_de__gtfs_peak_brussels"
        inf_40.mkdir(parents=True, exist_ok=True)
        (inf_40 / "lineage_manifest.json").write_text(json.dumps({"dag_name": "infra", "drop_date": "2026-12-04", "profile": "benelux_fr_de__gtfs_peak", "active_toi": "brussels", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor"}), encoding="utf-8")
        (inf_40 / "INFRA_20261207200000_override.ini").write_text("[infra_audit_drop]\nenabled = false\n[infra_prep_gtfs]\nenabled = false\n[infra_build_transit_baseline]\nenabled = false\n[infra_build_valhalla_graph]\nenabled = false\n[infra_swap_and_healthcheck]\nenabled = false\n[infra_build_isochrones_res9]\nenabled = true\n[infra_build_transit_isochrones]\nenabled = true\n[infra_build_routing_pillars]\nenabled = true\n[infra_build_transit_probes]\nenabled = true\n", encoding="utf-8")
        res_inf40 = ws_tool.execute(run_id=inf_40.name, out_path=ws / "tmp_inf40.sh")
        d_inf40 = subprocess.run(["bash", str(ws / "tmp_inf40.sh"), "--dry-run"], capture_output=True, text=True, check=True).stdout
        assert "make valhalla-restart" in d_inf40 and "stages=40-55" in d_inf40 and "stages=0-30" not in d_inf40 and "make etl" not in d_inf40 and res_inf40["target_dag"] == "infra"

        inf_full = ws / "data/runs/infra/INFRA_20261206T200000_2026-12-04_benelux_fr_de__gtfs_peak_brussels"
        inf_full.mkdir(parents=True, exist_ok=True)
        (inf_full / "INFRA_20261206200000_override.ini").write_text("[global]\nactive_toi = brussels\n", encoding="utf-8")
        ws_tool.execute(run_id=inf_full.name, out_path=ws / "tmp_inffull.sh")
        d_inffull = subprocess.run(["bash", str(ws / "tmp_inffull.sh"), "--dry-run"], capture_output=True, text=True, check=True).stdout
        assert "stages=0-30" in d_inffull and "stages=40-55" in d_inffull and "make valhalla-restart" in d_inffull

        ov_cap = ws / "data/runs/overture/OVERTURE_20261207T180000_2026-11-18.0_brussels"
        ov_cap.mkdir(parents=True, exist_ok=True)
        (ov_cap / "OVERTURE_20261207180000_override.ini").write_text("[overture_fetch_raw]\ncandidate_release = 2026-11-18.0\ncandidate_dataset = brussels\nlean_mode = True\nenabled = true\n", encoding="utf-8")
        res_ov = ws_tool.execute(run_id=ov_cap.name, out_path=ws / "tmp_ov.sh")
        d_ov = subprocess.run(["bash", str(ws / "tmp_ov.sh"), "--dry-run"], capture_output=True, text=True, check=True).stdout
        assert res_ov["target_dag"] == "overture" and "lean=1" in d_ov and "make infra" not in d_ov and "make etl" not in d_ov and "make cockpit" in d_ov

        ov_part = ws / "data/runs/overture/OVERTURE_20261207T182654_2026-11-18.0_brussels"
        ov_part.mkdir(parents=True, exist_ok=True)
        part_ini = "\n".join(
            f"[{s}]\nenabled = {'true' if s in ('overture_build_road_network', 'overture_build_morphology_store') else 'false'}\n"
            for s in ("overture_fetch_raw", "overture_validate_contracts", "overture_diff_and_audit", "overture_build_division_store", "overture_profile_territory_rules", "overture_build_road_network", "overture_build_morphology_store", "overture_build_habitable_origins", "overture_build_routing_targets")
        )
        (ov_part / "OVERTURE_20261207182654_override.ini").write_text(part_ini + "[global]\noverture_release = 2026-11-18.0\noverture_source_dataset = brussels\n", encoding="utf-8")
        ws_tool.execute(run_id=ov_part.name, out_path=ws / "tmp_ov_part.sh")
        d_ov_def = subprocess.run(["bash", str(ws / "tmp_ov_part.sh"), "--dry-run"], capture_output=True, text=True, check=True).stdout
        assert "make overture-activate stages=48,50" in d_ov_def and "skip_schema_check=1" in d_ov_def
        d_ov_fetch = subprocess.run(["bash", str(ws / "tmp_ov_part.sh"), "--dry-run"], env={**os.environ, "FETCH_OVERTURE": "1"}, capture_output=True, text=True, check=True).stdout
        assert "make overture-schema-check" in d_ov_fetch and "make overture-activate stages=0-60" in d_ov_fetch and "stages=48,50" not in d_ov_fetch

        # 5. Negative Fail-Fast tests (BBOX truncation, disabled TOI, unknown run, missing config key) & SSOT
        with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\] \[TOOL-DEVEX-05\]"):
            tool_repo.execute(toi="brussels", dataset="uccle_churchill")
        with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
            tool_repo.execute(toi="benelux_border_corridor")
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-13\] \[GLOBAL-ARC-27\]"):
            ws_tool.execute(run_id="ISO_DOES_NOT_EXIST_9999")
        with pytest.raises(KeyError, match=r"global\.output_base_dir"):
            ReproduceScriptTool.resolve_capsule_lineage_chain({}, ws, run_override="ISO_X")
        with pytest.raises(KeyError, match=r"global\.perimeters_toi_cfg_csv"):
            ReproduceScriptTool.resolve_forward_context({}, ws, toi="brussels")

        meta_txt = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8")
        meta_doc = yaml.safe_load(meta_txt)
        assert len(meta_txt.encode("utf-8")) <= 20000 and len(meta_txt.splitlines()) <= 175 and (repo_root / "AGENTS.md").stat().st_size <= 8000
        assert any(r["id"] == "OPS_E2E_REPRODUCE_HARNESS" for r in meta_doc["ai_directives"]["methodology_and_memory_limits"])
        assert "reproduce_e2e_forward.sh" in (repo_root / "docs/prompts/run_write.txt").read_text(encoding="utf-8")
        assert "TOOL-DEVEX-13" in meta_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]["specs"]
        assert "make reproduce-script" in meta_doc["cli_investigation_routing"]["reproduce_script"]
        spec13 = (repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_13.yaml").read_text(encoding="utf-8")
        assert len(spec13.splitlines()) <= 45 and "TOOL-DEVEX-13" in spec13 and "ReproduceScriptTool" in spec13
