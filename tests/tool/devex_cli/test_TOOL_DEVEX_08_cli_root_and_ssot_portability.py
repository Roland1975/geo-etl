# tests/tool/devex_cli/test_TOOL_DEVEX_08_cli_root_and_ssot_portability.py

import contextlib, io, os, subprocess, sys
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import publish_minimal_ssot_snapshot
from tools.audit_fractal import AuditFractalTool, main as audit_fractal_main, run_fractal_audit
from tools.audit_workspace import AuditWorkspaceTool, run_workspace_audit
from tools.base_tool import BaseCLITool, resolve_ssot_dir
from tools.impact_graph import ImpactGraphTool, main as impact_graph_main
from tools.mixins.audit_workspace.mixin_stray_scanner import BASE_MIXIN_SUBDIRS
from tools.mixins.impact_graph.mixin_ssot_impact_resolver import SsotImpactResolverMixin
from tools.sync_headers import SyncHeadersTool, main as sync_headers_main


class TestToolDevex08CliRootAndSsotPortability(BaseGeoETLTest):
    """[TOOL-DEVEX-08] [GLOBAL-ARC-31] [GLOBAL-ARC-27] Validates external --root-dir/--ssot-dir portability and rules_path propagation."""

    def test_TOOL_DEVEX_08_cli_root_and_ssot_portability(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        ext_tag, ext_tag_code = "TOOL-" + "EXT-01", "TOOL-" + "EXT-02"
        ext_root = self.tmp_path / "ext_portability"
        ext_root.mkdir(parents=True)
        missing_dir = ext_root / "does_not_exist_xyz"

        def _run_cli(script_rel: str, *args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run([sys.executable, (repo_root / script_rel).as_posix(), *args], cwd=str(ext_root), env=clean_env, capture_output=True, text=True)

        # 1. Build a clean external Git repo and publish a real SSOT snapshot via PublishSsotTool
        sim_ssot_repo, snap_dir = publish_minimal_ssot_snapshot(
            ext_root,
            {
                "config/agent_harness_contract.yaml": "schema_version: '1.0'\n",
                "docs/ssot/yaml/specs/tool/TOOL_EXT_01.yaml": (
                    f'# docs/ssot/yaml/specs/tool/TOOL_EXT_01.yaml\nspecifications:\n'
                    f'  - id: "{ext_tag}"\n    perimeters: ["demo_stage"]\n    title: "External Spec Only"\n'
                    f'    description: "External snapshot spec"\n    implementation: "tools/ext_mod.py"\n    test_binding: "test_TOOL_EXT_01_demo.py"\n'
                    f'  - id: "{ext_tag_code}"\n    perimeters: ["DEVEX"]\n    title: "External Code Tag Spec"\n'
                    f'    description: "External snapshot spec referenced in code"\n    implementation: "tools/ext_mod.py"\n    test_binding: "test_TOOL_EXT_01_demo.py"\n'
                ),
                "docs/ssot/yaml/pipeline/demo_stage.yaml": '# docs/ssot/yaml/pipeline/demo_stage.yaml\nsteps:\n  - id: "demo_stage"\n    ini_keys:\n      - key: "demo_stage.sample_key"\n',
            },
            commit_msg="b999-lot292.2: sim_ssot_snapshot",
            src_name="sim_ssot_repo",
        )
        snap_docs_ssot = snap_dir / "docs/ssot"
        assert snap_docs_ssot.is_dir()

        # Pillar 1: resolve_ssot_dir & BaseCLITool(..., ssot_dir=...)
        assert resolve_ssot_dir(sim_ssot_repo) == sim_ssot_repo / "docs/ssot"
        assert resolve_ssot_dir(ext_root, ssot_dir=snap_docs_ssot) == snap_docs_ssot
        assert resolve_ssot_dir(ext_root, ssot_dir=snap_dir) == snap_docs_ssot
        base_snap = BaseCLITool(root_dir=ext_root, ssot_dir=snap_dir)
        assert base_snap.ssot_dir == snap_dir and base_snap.resolve_ssot_dir() == snap_docs_ssot
        base_direct = BaseCLITool(root_dir=ext_root, ssot_dir=snap_docs_ssot)
        assert base_direct.ssot_dir == snap_docs_ssot and base_direct.resolve_ssot_dir() == snap_docs_ssot
        base_default = BaseCLITool(root_dir=sim_ssot_repo)
        assert base_default.ssot_dir is None and base_default.resolve_ssot_dir() == sim_ssot_repo / "docs/ssot"
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-31\].*\[GLOBAL-ARC-27\]"):
            resolve_ssot_dir(ext_root, ssot_dir=missing_dir)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-31\].*\[GLOBAL-ARC-27\]"):
            BaseCLITool(root_dir=ext_root, ssot_dir=missing_dir)

        # Pillar 2: audit_workspace / StemAstAuditorMixin rules_path propagation & dynamic tot_sub
        ws_ext = ext_root / "ws_ext"
        (ws_ext / "config/ini").mkdir(parents=True, exist_ok=True)
        (ws_ext / "config/ini/global_dags.ini").write_text(
            '; config/ini/global_dags.ini\n; [GLOBAL-ARC-52]\n[dags]\nregistry = ["iso"]\ndefault_dag = iso\n'
            '[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\nrun_id_fields = ["toi"]\n'
            'requires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = false\nrequires_iso_parent_preflight = false\n'
            '[dag]\nexecution_order = []\n',
            encoding="utf-8",
        )
        custom_rules, bad_rules = ext_root / "custom_audit_rules.yaml", ext_root / "bad_audit_rules.yaml"
        custom_rules.write_text(
            "stray_scanner:\n  legacy_files_to_eliminate: []\n  tool_mixin_subdirs: ['tools/mixins/custom_ext']\n"
            "exception_sig:\n  forbidden_default_signatures: []\n  extra_contract_stems: []\n  extra_contract_executors: []\n"
            "csv_sovereignty:\n  transverse_consumers: {}\n  extra_files: {}\n  simple_fk_rules: []\n  enum_rules: []\n  bool_rules: []\n  fk_traceability_cols: {}\n",
            encoding="utf-8",
        )
        bad_rules.write_text("stray_scanner:\n  legacy_files_to_eliminate: []\n  tool_mixin_subdirs: 'invalid'\n", encoding="utf-8")
        assert "tools/mixins/custom_ext" in AuditWorkspaceTool.collect_stem_and_mixin_ast_issues(ws_ext, [], rules_path=custom_rules)[2]
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-31\].*\[GLOBAL-ARC-27\]"):
            AuditWorkspaceTool.collect_stem_and_mixin_ast_issues(ws_ext, [], rules_path=missing_dir / "r.yaml")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-31\].*\[GLOBAL-ARC-27\]"):
            AuditWorkspaceTool.collect_stem_and_mixin_ast_issues(ws_ext, [], rules_path=bad_rules)
        expected_dirs = (*BASE_MIXIN_SUBDIRS, "tools/mixins/custom_ext")
        for sub in expected_dirs:
            (ws_ext / sub).mkdir(parents=True, exist_ok=True)
            (ws_ext / sub / "__init__.py").write_text(f"# {sub}/__init__.py\n", encoding="utf-8")
        assert AuditWorkspaceTool.collect_stem_and_mixin_ast_issues(ws_ext, [], rules_path=custom_rules)[2] == []
        buf_ws = io.StringIO()
        with contextlib.redirect_stdout(buf_ws):
            rc_ws = run_workspace_audit(root_dir=ws_ext, rules_path=custom_rules)
        assert rc_ws == 0 and f"{len(expected_dirs)}/{len(expected_dirs)} subdirs" in buf_ws.getvalue()

        # Pillar 3: tools/audit_fractal.py --root-dir <ext> (Python + subprocess without PYTHONPATH)
        frac_ws = ext_root / "frac_ws"
        (frac_ws / "tools").mkdir(parents=True, exist_ok=True)
        (frac_ws / "tools/mini_tool.py").write_text("# tools/mini_tool.py\n" + "\n".join(f"X_{i} = {i}" for i in range(15)) + "\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            ok_rows = run_fractal_audit(root_dir=frac_ws, include_all=True)
            over_rows = run_fractal_audit(root_dir=frac_ws, tool_sim=5)
            assert audit_fractal_main(["--root-dir", frac_ws.as_posix()]) == 0
            assert audit_fractal_main(["--root-dir", frac_ws.as_posix(), "--tool", "5"]) == 1
        assert len(ok_rows) == 1 and ok_rows[0][6] == "OK" and len(over_rows) == 1 and over_rows[0][6] == "OVER"
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-31\].*\[GLOBAL-ARC-27\]"):
            AuditFractalTool(root_dir=missing_dir).execute()
        assert _run_cli("tools/audit_fractal.py", "--root-dir", frac_ws.as_posix()).returncode == 0
        assert _run_cli("tools/audit_fractal.py", "--root-dir", frac_ws.as_posix(), "--tool", "5").returncode == 1
        assert _run_cli("tools/audit_fractal.py", "--root-dir", missing_dir.as_posix()).returncode != 0

        # Pillar 4: tools/sync_headers.py --root-dir <ext> [--no-tree]
        hdr_ws = ext_root / "hdr_ws"
        (hdr_ws / "tools").mkdir(parents=True, exist_ok=True)
        hdr_file = hdr_ws / "tools/demo_hdr.py"
        hdr_file.write_text("# wrong/old_path.py\n# VERSION ID: 1.0\nVAL = 1\n", encoding="utf-8")
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-31\].*\[GLOBAL-ARC-27\]"):
            SyncHeadersTool(root_dir=missing_dir).execute(sync_tree=False)
        assert sync_headers_main(["--root-dir", hdr_ws.as_posix(), "--no-tree"]) == 0
        assert hdr_file.read_text(encoding="utf-8") == "# tools/demo_hdr.py\nVAL = 1\n" and not (hdr_ws / "tmp/repo_tree.txt").exists()
        hdr_file.write_text("# stale/path.py\n# VERSION ID: 2.0\nVAL = 2\n", encoding="utf-8")
        assert _run_cli("tools/sync_headers.py", "--root-dir", hdr_ws.as_posix()).returncode == 0
        assert _run_cli("tools/sync_headers.py", "--root-dir", missing_dir.as_posix()).returncode != 0
        assert hdr_file.read_text(encoding="utf-8") == "# tools/demo_hdr.py\nVAL = 2\n"
        assert (hdr_ws / "tmp/repo_tree.txt").is_file() and "tools/demo_hdr.py" in (hdr_ws / "tmp/repo_tree.txt").read_text(encoding="utf-8")

        # Pillar 5: tools/impact_graph.py --root-dir <ext_code> --ssot-dir <ext_snap> (zero docs/ in ext_code)
        ext_code = ext_root / "ext_code_only"
        for rel_p, body in (
            ("tools/ext_mod.py", f'# tools/ext_mod.py\n"""[{ext_tag_code}] Demo external module."""\n\ndef ext_symbol() -> str:\n    return "demo_stage.sample_key"\n'),
            ("tests/test_TOOL_EXT_01_demo.py", "# tests/test_TOOL_EXT_01_demo.py\nfrom tools.ext_mod import ext_symbol\ndef test_demo() -> None:\n    assert ext_symbol()\n"),
            ("config/ini/demo_stage.ini", "; config/ini/demo_stage.ini\n[demo_stage]\nsample_key = 42\n"),
        ):
            dst = ext_code / rel_p; dst.parent.mkdir(parents=True, exist_ok=True); dst.write_text(body, encoding="utf-8")
        assert not (ext_code / "docs").exists()
        tok = {"all_files": ["tools/ext_mod.py"], "stage_ids": ["demo_stage"], "tags": [ext_tag], "kind": "tag", "canonical": ext_tag}
        direct_ssot = SsotImpactResolverMixin.resolve_ssot_specs_and_pipeline(ext_code, "ssot", tok, ssot_dir=snap_dir)
        assert any(ext_tag in s and "TOOL_EXT_01.yaml" in s for s in direct_ssot["specs"]) and any("demo_stage.yaml" in p for p in direct_ssot["pipelines"])

        imp = ImpactGraphTool(root_dir=ext_code, ssot_dir=snap_dir)
        with contextlib.redirect_stdout(io.StringIO()):
            r_path, r_sym, r_tag_ext, r_ini = imp.execute(target="tools/ext_mod.py"), imp.execute(target="ext_symbol"), imp.execute(target=ext_tag), imp.execute(target="demo_stage.sample_key")
            impact_graph_main(["--root-dir", ext_code.as_posix(), "--ssot-dir", snap_dir.as_posix(), "--target", ext_tag])
        assert all(res["bytes"] <= 4096 for res in (r_path, r_sym, r_tag_ext, r_ini))
        assert r_path["target"]["kind"] == "path" and any(ext_tag in s for s in r_path["ssot"]["specs"])
        assert r_sym["target"]["kind"] == "symbol" and "tests/test_TOOL_EXT_01_demo.py" in r_sym["tests"]
        assert r_tag_ext["target"]["kind"] == "tag" and r_tag_ext["target"]["canonical"] == ext_tag and any("TOOL_EXT_01.yaml" in s for s in r_tag_ext["ssot"]["specs"]) and "tests/test_TOOL_EXT_01_demo.py" in r_tag_ext["tests"]
        assert r_ini["target"]["kind"] == "ini_key" and any("demo_stage.yaml" in p for p in r_ini["ssot"]["pipelines"])
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-08\].*\[GLOBAL-ARC-27\]"):
            ImpactGraphTool(root_dir=missing_dir, ssot_dir=snap_dir).execute(target="tools/ext_mod.py")
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-31\].*\[GLOBAL-ARC-27\]"):
            ImpactGraphTool(root_dir=ext_code, ssot_dir=missing_dir)

        cli_imp_ok = _run_cli("tools/impact_graph.py", "--root-dir", ext_code.as_posix(), "--ssot-dir", snap_dir.as_posix(), "--target", ext_tag)
        cli_imp_bad_root = _run_cli("tools/impact_graph.py", "--root-dir", missing_dir.as_posix(), "--ssot-dir", snap_dir.as_posix(), "--target", ext_tag)
        cli_imp_bad_ssot = _run_cli("tools/impact_graph.py", "--root-dir", ext_code.as_posix(), "--ssot-dir", missing_dir.as_posix(), "--target", ext_tag)
        assert cli_imp_ok.returncode == 0 and f"canonical={ext_tag}" in cli_imp_ok.stdout and cli_imp_bad_root.returncode != 0 and cli_imp_bad_ssot.returncode != 0
