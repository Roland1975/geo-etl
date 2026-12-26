# tests/tool/devex_cli/test_TOOL_DEVEX_13_reproduce_hooks_and_cockpit.py

import ast
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from typing import Any, Dict
from unittest.mock import patch
import pytest
import yaml

import main as main_mod
from tests.base_test import BaseGeoETLTest
from tools.build_transit_baseline import TransitBaselineTool
from tools.mixins.reproduce_script import ReproduceExportsMixin
from tools.overture_admin import OvertureAdminTool
from tools.reproduce_script import ReproduceScriptTool


class TestToolDevex13ReproduceHooksAndCockpit(BaseGeoETLTest):
    """[TOOL-DEVEX-13] [TOOL-DEVEX-12] [GLOBAL-ARC-27] [GLOBAL-ARC-52] Validates post-run/promote hooks & Cockpit links."""

    def test_TOOL_DEVEX_13_reproduce_hooks_and_cockpit(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        ws = self.tmp_path / "hooks_ws"
        rel, ds, prof_id = "2026-11-18.0", "benelux_border_corridor", "benelux_fr_de__gtfs_peak"
        for sub in (f"data/in/overture/{rel}/{ds}", "data/in/overture/manifests", "data/infra/manifests/revisions", "data/infra/prepared/active", "data/runs/iso", "data/runs/infra", "data/runs/overture", "data/metrics", "data/batches", "tmp"):
            (ws / sub).mkdir(parents=True, exist_ok=True)
        (ws / "data/in/overture/manifests/overture_manifest.json").write_text(json.dumps({"schema_version": "overture_v3", "active_release": rel, "datasets": {ds: {"overture_origins_hash": "a" * 16, "overture_targets_hash": "b" * 16}}}), encoding="utf-8")
        (ws / f"data/in/overture/{rel}/{ds}/dataset_manifest.json").write_text(json.dumps({"release": rel, "dataset": ds, "schema_version": "overture_v3"}), encoding="utf-8")
        (ws / "data/infra/manifests/infra_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "revision_id": "REV_20261208_peak_aaaa", "active_gtfs_profile": prof_id, "osm_bundle_id": "benelux_fr_de__osm", "drop_date": "2026-12-04", "overture_release": rel, "overture_dataset": ds, "compiled_h3_res6_tiles": []}), encoding="utf-8")
        (ws / "data/infra/prepared/active/infra_prepared_manifest.json").write_text(json.dumps({"drop_id": "2026-12-04"}), encoding="utf-8")

        ws_cfg: Dict[str, Any] = {
            **self.config,
            "global.output_base_dir": "data/runs", "global.active_toi": "brussels", "global.metrics_dir": "data/metrics",
            "global.overture_base_dir": "data/in/overture", "global.overture_manifest_path": "data/in/overture/manifests/overture_manifest.json",
            "global.infra_manifest_path": "data/infra/manifests/infra_manifest.json", "global.infra_prepared_dir": "data/infra/prepared",
            "global.valhalla_cache_dir": "data/infra/valhalla_cache", "global.active_infra_drop": "2026-12-04",
            "global.temp_spill_dir": (ws / "tmp/duckdb_spill").as_posix(),
        }
        for k in list(ws_cfg.keys()):
            if k.endswith(".enabled"):
                ws_cfg[k] = False

        write_min_lineage: Any = lambda rd, cfg, version="", dag_name="iso", build_id="": (rd / "lineage_manifest.json").write_text(
            json.dumps({"schema_version": "lineage_v1", "run_id": rd.name, "dag_name": dag_name, "overture_release": rel, "overture_dataset": ds, "active_toi": "brussels", "profile": prof_id, "drop_date": "2026-12-04"}), encoding="utf-8"
        )
        base_mocks = ("verify_active_footprint_preflight", "verify_infra_preflight", "verify_overture_preflight", "verify_lineage_pinning", "execute_dag_stages", "export_infra_maps", "record_run_metrics")

        orig_cwd = Path.cwd()
        href_re = re.compile(r'href="([^"]+)"')
        try:
            os.chdir(ws)
            # 1. main.py post-run hooks across all 3 DAGs (overture, infra, iso) + order before Cockpit + relative links
            with ExitStack() as st:
                st.enter_context(patch.object(main_mod, "freeze_run_artifacts", side_effect=write_min_lineage))
                for fn in base_mocks:
                    st.enter_context(patch.object(main_mod, fn))
                for dag_n, pfx, det_kind in (("overture", "OVERTURE_", "ov_run"), ("infra", "INFRA_", "infra_run"), ("iso", "ISO_", "iso")):
                    main_mod.main(dag_name=dag_n, config=ws_cfg)
                    dag_runs = sorted((ws / "data/runs" / dag_n).glob(f"{pfx}*"))
                    assert len(dag_runs) == 1
                    rdir = dag_runs[0]
                    repro_p = rdir / "reproduce_e2e.sh"
                    assert repro_p.is_file() and (stat.S_IMODE(repro_p.stat().st_mode) & 0o755) == 0o755
                    assert not list(rdir.glob("*.tmp.*"))
                    assert subprocess.run(["bash", "-n", str(repro_p)], capture_output=True, text=True).returncode == 0
                    assert subprocess.run(["bash", str(repro_p), "--dry-run"], capture_output=True, text=True).returncode == 0

                    snap_dir = rdir / "reports/cockpit"
                    snap_html = (snap_dir / "index.html").read_text(encoding="utf-8")
                    assert '<a class="link-pill" href="../../reproduce_e2e.sh">reproduce_e2e.sh</a>' in snap_html
                    assert re.search(r"(?:https?|file)://", snap_html, re.IGNORECASE) is None
                    for th in href_re.findall(snap_html):
                        assert (snap_dir / th.split("?", 1)[0].split("#", 1)[0]).resolve().exists(), f"Broken snapshot href {th}"

                    det_p = ws / f"data/cockpit/details/{det_kind}_{rdir.name}.html"
                    det_html = det_p.read_text(encoding="utf-8")
                    assert f'<a class="link-pill" href="../../runs/{dag_n}/{rdir.name}/reproduce_e2e.sh">reproduce_e2e.sh</a>' in det_html
                    assert re.search(r"(?:https?|file)://", det_html, re.IGNORECASE) is None
                    for th in href_re.findall(det_html):
                        assert (det_p.parent / th.split("?", 1)[0].split("#", 1)[0]).resolve().exists(), f"Broken detail href {th}"

            # 2. Hermetic pytest guard in main.py (absolute output_base_dir OR active_toi == "test_toi")
            abs_cfg = {**ws_cfg, "global.output_base_dir": (self.tmp_path / "abs_runs").as_posix()}
            toi_cfg = {**ws_cfg, "global.active_toi": "test_toi"}
            with ExitStack() as st:
                st.enter_context(patch.object(main_mod, "freeze_run_artifacts"))
                for fn in base_mocks:
                    st.enter_context(patch.object(main_mod, fn))
                mock_repro = st.enter_context(patch.object(main_mod, "ReproduceScriptTool"))
                mock_cockpit = st.enter_context(patch.object(main_mod, "DatalakeCockpitTool"))
                main_mod.main(dag_name="iso", config=abs_cfg)
                main_mod.main(dag_name="iso", config=toi_cfg)
                assert mock_repro.call_count == 0 and mock_cockpit.call_count == 0

            # 3. Non-blocking resilience in main.py (ReproduceScriptTool fails -> warning [TOOL-DEVEX-13], Cockpit still renders without pill)
            fail_cfg = {**ws_cfg, "global.active_toi": "uccle_churchill"}
            before_iso = {p.name for p in (ws / "data/runs/iso").glob("ISO_*")}
            with ExitStack() as st:
                st.enter_context(patch.object(main_mod, "freeze_run_artifacts", side_effect=write_min_lineage))
                for fn in base_mocks:
                    st.enter_context(patch.object(main_mod, fn))
                st.enter_context(patch.object(ReproduceScriptTool, "execute", side_effect=RuntimeError("[TOOL-DEVEX-13] simulated failure")))
                mock_warn = st.enter_context(patch.object(main_mod.main_logger, "warning"))
                main_mod.main(dag_name="iso", config=fail_cfg)
                warn_msgs = [str(c.args[0]) for c in mock_warn.call_args_list if c.args]
                assert any("[TOOL-DEVEX-13]" in m and "simulated failure" in m for m in warn_msgs)
            new_iso_dirs = [p for p in (ws / "data/runs/iso").glob("ISO_*") if p.name not in before_iso]
            assert len(new_iso_dirs) == 1
            fail_snap = (new_iso_dirs[0] / "reports/cockpit/index.html").read_text(encoding="utf-8")
            assert not (new_iso_dirs[0] / "reproduce_e2e.sh").exists() and "reproduce_e2e.sh" not in fail_snap
        finally:
            os.chdir(orig_cwd)
            self.reset_telemetry_singletons()

        # 4. Post-promote hook in tools/overture_admin.py (producer_run_id + fallback name + non-blocking resilience)
        ov_prod = ws / f"data/runs/overture/OVERTURE_20261208T110000_{rel}_{ds}"
        ov_fb = ws / f"data/runs/overture/OVERTURE_20261208T120000_{rel}_brussels"
        for d_cap in (ov_prod, ov_fb):
            d_cap.mkdir(parents=True, exist_ok=True)
            (d_cap / "reproduce_e2e.sh").write_text("# stale\n", encoding="utf-8")
        (ws / f"data/in/overture/{rel}/{ds}/dataset_manifest.json").write_text(json.dumps({"release": rel, "dataset": ds, "producer_run_id": ov_prod.name}), encoding="utf-8")
        ov_admin = OvertureAdminTool(root_dir=ws, config=ws_cfg)
        with patch.object(OvertureAdminTool, "promote_overture_release", return_value={"action": "promote", "release": rel, "datasets": [ds, "brussels"]}):
            assert ov_admin.execute(overture_promote=True, release=rel)["action"] == "promote"
        for d_cap in (ov_prod, ov_fb):
            sp = d_cap / "reproduce_e2e.sh"
            assert sp.is_file() and "# stale" not in sp.read_text(encoding="utf-8") and (stat.S_IMODE(sp.stat().st_mode) & 0o755) == 0o755
            assert subprocess.run(["bash", "-n", str(sp)], capture_output=True, text=True).returncode == 0
        with (
            patch.object(OvertureAdminTool, "promote_overture_release", return_value={"action": "promote", "release": rel, "datasets": [ds]}),
            patch.object(ReproduceScriptTool, "refresh_after_promote", side_effect=RuntimeError("ov hook boom")),
            patch("tools.overture_admin.logger.warning") as ov_warn,
        ):
            assert ov_admin.execute(overture_promote=True, release=rel)["action"] == "promote"
            assert any("[TOOL-DEVEX-13]" in str(c.args[0]) for c in ov_warn.call_args_list if c.args)

        # 5. Post-promote hook in tools/build_transit_baseline.py (producer_run_id + profile_id fallback + non-blocking)
        inf_prod = ws / f"data/runs/infra/INFRA_20261208T110500_2026-12-04_{prof_id}_brussels"
        inf_fb = ws / "data/runs/infra/INFRA_20261208T120500_2026-12-04_custom_prof_brussels"
        for d_cap in (inf_prod, inf_fb):
            d_cap.mkdir(parents=True, exist_ok=True)
            (d_cap / "reproduce_e2e.sh").write_text("# stale\n", encoding="utf-8")
        (ws / "data/infra/manifests/revisions/REV_PROMO_1.json").write_text(json.dumps({"revision_id": "REV_PROMO_1", "producer_run_id": inf_prod.name}), encoding="utf-8")
        tb_tool = TransitBaselineTool(root_dir=ws, config=ws_cfg)
        for p_arg, rev_arg, exp_cap in ((prof_id, "REV_PROMO_1", inf_prod), ("custom_prof", "REV_NONE", inf_fb)):
            with patch.object(TransitBaselineTool, "promote_infra_profile", return_value={"profile_id": p_arg, "revision_id": rev_arg, "docker_recreated": False}):
                tb_tool.execute(infra_promote=p_arg)
            sp = exp_cap / "reproduce_e2e.sh"
            assert sp.is_file() and "# stale" not in sp.read_text(encoding="utf-8") and (stat.S_IMODE(sp.stat().st_mode) & 0o755) == 0o755
            assert subprocess.run(["bash", "-n", str(sp)], capture_output=True, text=True).returncode == 0
        with (
            patch.object(TransitBaselineTool, "promote_infra_profile", return_value={"profile_id": prof_id, "revision_id": "REV_PROMO_1", "docker_recreated": False}),
            patch.object(ReproduceScriptTool, "refresh_after_promote", side_effect=OSError("infra hook boom")),
            patch("tools.build_transit_baseline.logger.warning") as inf_warn,
        ):
            tb_tool.execute(infra_promote=prof_id)
            assert any("[TOOL-DEVEX-13]" in str(c.args[0]) for c in inf_warn.call_args_list if c.args)

        # 6. Fail-Fast refresh_after_promote & SSOT synchronization
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-13\] \[GLOBAL-ARC-27\]"):
            ReproduceScriptTool.refresh_after_promote(ws_cfg, ws, dag_name="iso", promote_result={})
        with pytest.raises(KeyError, match=r"global\.output_base_dir"):
            ReproduceScriptTool.refresh_after_promote({}, ws, dag_name="overture", promote_result={})
        assert ReproduceScriptTool.refresh_after_promote(ws_cfg, ws, dag_name="infra", promote_result={"profile_id": "no_match"}) == []

        meta_txt = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8")
        meta_doc = yaml.safe_load(meta_txt)
        assert len(meta_txt.splitlines()) <= 175 and len(meta_txt.encode("utf-8")) <= 20000 and (repo_root / "AGENTS.md").stat().st_size <= 7000
        assert "tests/tool/devex_cli/test_TOOL_DEVEX_13_reproduce_hooks_and_cockpit.py" in meta_doc["spec_routing_index"]["add_or_update_cli_tool_or_test"]["transverse_files"]
        for spec_p, tokens in (
            ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_13.yaml", ("refresh_after_promote", "test_TOOL_DEVEX_13_reproduce_hooks_and_cockpit.py", "reproduce_e2e.sh")),
            ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_12.yaml", ("reproduce_e2e.sh", "CockpitDetailPagesMixin", "TOOL-DEVEX-13")),
            ("docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_52.yaml", ("reproduce_e2e.sh", "TOOL-DEVEX-13", "overture_admin.py")),
        ):
            stxt = (repo_root / spec_p).read_text(encoding="utf-8")
            assert len(stxt.splitlines()) <= 45 and all(tok in stxt for tok in tokens)

        # 7. Reverse EXPORTS chaining (ReproduceExportsMixin AST + ISO->EXPORTS->Cockpit + fallback + Fail-Fast)
        exp_mt = ast.parse((repo_root / "tools/mixins/reproduce_script/mixin_reproduce_exports.py").read_text(encoding="utf-8"))
        exp_cls = [n for n in exp_mt.body if isinstance(n, ast.ClassDef)]
        assert issubclass(ReproduceScriptTool, ReproduceExportsMixin) and len(exp_cls) == 1 and exp_cls[0].bases == [] and sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(exp_mt)) == 2
        p_iso, exp_cap = ws / f"data/runs/iso/ISO_20261213T155142_{rel}_{ds}_benelux_fr_de", ws / f"data/runs/exports/EXP_20261213T160000_{rel}_{ds}_benelux_fr_de_v1.0"
        p_iso.mkdir(parents=True, exist_ok=True); exp_cap.mkdir(parents=True, exist_ok=True)
        (p_iso / "lineage_manifest.json").write_text(json.dumps({"dag_name": "iso", "run_id": p_iso.name, "overture_release": rel, "overture_dataset": ds, "overture_run_id": ov_prod.name, "active_toi": "benelux_fr_de", "profile": prof_id, "drop_date": "2026-12-04"}), encoding="utf-8")
        (exp_cap / "lineage_manifest.json").write_text(json.dumps({"dag_name": "exports", "run_id": exp_cap.name, "parent_iso_run_id": p_iso.name, "overture_release": rel, "overture_dataset": ds, "overture_run_id": ov_prod.name, "active_toi": "benelux_fr_de", "profile": prof_id, "drop_date": "2026-12-04"}), encoding="utf-8")
        repro_tool = ReproduceScriptTool(root_dir=ws, config={**ws_cfg, "global.overture_source_dataset": "uccle_churchill", "exp_build_canonical_packs.parent_iso_run": ""})
        res_exp = repro_tool.execute(run_id=exp_cap.name, dag_name="exports", out_path=exp_cap / "reproduce_e2e.sh")
        sc = res_exp["script"]
        assert res_exp["target_dag"] == "exports" and res_exp["dataset"] == ds and res_exp["provenance"]["overture"] == f"capsule:{ov_prod.name}"
        assert 'DATASET="${DATASET:-benelux_border_corridor}"' in sc
        assert 'make iso-activate stages="0-100"' in sc and "# PHASE 4: EXPORTS" in sc and sc.index("# PHASE 4: EXPORTS") < sc.index("# PHASE 5: Datalake Cockpit") and f'PARENT_ISO_RUN="${{PARENT_ISO_RUN:-{p_iso.name}}}"' in sc
        assert subprocess.run(["bash", "-n", str(exp_cap / "reproduce_e2e.sh")], capture_output=True, text=True).returncode == 0
        dry_all = subprocess.run(["bash", str(exp_cap / "reproduce_e2e.sh"), "--dry-run"], capture_output=True, text=True)
        dry_no_exp = subprocess.run(["bash", str(exp_cap / "reproduce_e2e.sh"), "--dry-run"], env={**os.environ, "RUN_EXPORTS": "0"}, capture_output=True, text=True)
        assert dry_all.returncode == 0 and "make exp-activate" in dry_all.stdout and "make exports" in dry_all.stdout and "make exports" not in dry_no_exp.stdout
        pins_v103 = ws / "data/pins/v1.03"
        pins_v103.mkdir(parents=True, exist_ok=True)
        os.symlink(f"../../runs/iso/{p_iso.name}", pins_v103 / "iso")
        os.symlink("v1.03", ws / "data/pins/latest")
        exp_pin = ws / f"data/runs/exports/EXP_20261213T160200_{rel}_{ds}_benelux_fr_de_v1.0"
        exp_pin.mkdir(parents=True, exist_ok=True)
        (exp_pin / "lineage_manifest.json").write_text(json.dumps({"dag_name": "exports", "run_id": exp_pin.name, "parent_iso_run_id": "pin:latest/iso", "overture_release": rel, "overture_dataset": ds, "active_toi": "benelux_fr_de"}), encoding="utf-8")
        pin_ctx = repro_tool.resolve_exports_capsule_chain(ws_cfg, ws, exp_ctx=repro_tool.resolve_capsule_lineage_chain(ws_cfg, ws, run_override=exp_pin.name, dag_name="exports"))
        assert pin_ctx["parent_iso_run_id"] == p_iso.name and pin_ctx["overture_run_id"] == ov_prod.name
        res_pin = repro_tool.execute(run_id=exp_pin.name, dag_name="exports", out_path=exp_pin / "reproduce_e2e.sh")
        assert res_pin["provenance"]["overture"] == f"capsule:{ov_prod.name}" and f'PARENT_ISO_RUN="${{PARENT_ISO_RUN:-{p_iso.name}}}"' in res_pin["script"]
        (ws / "data/in/overture/manifests/overture_manifest.json").write_text(json.dumps({"schema_version": "overture_v3", "active_release": rel, "datasets": {ds: {"derived_run_id": ov_prod.name}}}), encoding="utf-8")
        (p_iso / "lineage_manifest.json").write_text(json.dumps({"dag_name": "iso", "run_id": p_iso.name, "overture_release": rel, "overture_dataset": ds, "active_toi": "benelux_fr_de", "profile": prof_id, "drop_date": "2026-12-04"}), encoding="utf-8")
        assert repro_tool.resolve_capsule_lineage_chain(ws_cfg, ws, run_override="pin:latest/iso", dag_name="iso")["overture_run_id"] == ov_prod.name
        (p_iso / "lineage_manifest.json").unlink(); p_iso.rmdir()
        fb_ctx = repro_tool.resolve_exports_capsule_chain(ws_cfg, ws, exp_ctx=repro_tool.resolve_capsule_lineage_chain(ws_cfg, ws, run_override=exp_cap.name, dag_name="exports"))
        assert fb_ctx["overture_run_id"] == ov_prod.name and fb_ctx["parent_iso_run_id"] == p_iso.name
        res_fb = repro_tool.execute(run_id=exp_cap.name, dag_name="exports")
        assert res_fb["provenance"]["iso"] == f"parent_ref:{p_iso.name}" and res_fb["dataset"] == ds and 'make iso-activate stages="0-100"' in res_fb["script"]
        exp_leg = ws / "data/runs/exports/EXP_20261213T160400_legpin"
        exp_leg.mkdir(parents=True, exist_ok=True)
        (exp_leg / "lineage_manifest.json").write_text(json.dumps({"dag_name": "exports", "run_id": exp_leg.name, "parent_iso_run_id": "pin:legacy_baseline"}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-14\]"):
            repro_tool.execute(run_id=exp_leg.name, dag_name="exports")
        exp_bad = ws / "data/runs/exports/EXP_20261213T160500_noparent"
        exp_bad.mkdir(parents=True, exist_ok=True)
        (exp_bad / "lineage_manifest.json").write_text(json.dumps({"dag_name": "exports", "run_id": exp_bad.name}), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-13\] \[GLOBAL-ARC-27\]"):
            repro_tool.execute(run_id=exp_bad.name, dag_name="exports")
