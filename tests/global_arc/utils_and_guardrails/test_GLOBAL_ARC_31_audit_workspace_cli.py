# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_audit_workspace_cli.py

import contextlib, io, os, subprocess, sys, tempfile
from pathlib import Path
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tools.audit_fractal import run_fractal_audit
from tools.audit_workspace import AuditWorkspaceTool, EXPECTED_MIXIN_SUBDIRS, LEGACY_FILES_TO_ELIMINATE, main as audit_workspace_main, run_workspace_audit
from tools.mixins.audit_fractal import WorkspaceScannerMixin
from tools.mixins.audit_workspace import FORBIDDEN_DEFAULT_SIGNATURES


class TestGlobalArc31AuditWorkspaceCli(BaseGeoETLTest):
    """[GLOBAL-ARC-31] Validates tools/audit_workspace.py, tools/audit_fractal.py, AST repo_tree sync, and inline SQL / core/utils guardrails."""

    def test_GLOBAL_ARC_31_audit_workspace_cli_and_stray_cleanup(self) -> None:
        assert run_workspace_audit(root_dir=Path("."), files_filter=["tools/audit_workspace.py", "tools/audit_fractal.py", "core/base_processor.py", "core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql"]) == 0
        assert AuditWorkspaceTool.collect_stray_files(Path("."), clean_stray=False)[0] == []
        assert AuditWorkspaceTool.collect_repo_tree_drift_issues(Path(".")) == []
        assert AuditWorkspaceTool.collect_ini_hygiene_issues(Path("."), int(self.config["global.fractal_max_lines_ini"])) == []
        assert AuditWorkspaceTool.collect_doc_coherence_issues(Path(".")) == []
        over_rows = run_fractal_audit(root_dir=Path("."), include_all=False, files_filter=["core/base_processor.py", "tools/audit_workspace.py", "core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql"])
        assert len(over_rows) == 3 and all(r[6] == "OK" for r in over_rows)

        sim_rows = run_fractal_audit(root_dir=Path("."), prod_sim=80, sql_sim=30, include_all=False, files_filter=["core/base_processor.py", "core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql"])
        assert len(sim_rows) > 0 and all(r[6] == "OVER" for r in sim_rows)

        for sub in EXPECTED_MIXIN_SUBDIRS:
            sub_dir = self.tmp_path / sub
            sub_dir.mkdir(parents=True, exist_ok=True)
            (sub_dir / "__init__.py").write_text(f"# {sub}/__init__.py\n", encoding="utf-8")

        valid_mixin = self.tmp_path / "core/mixins/base_processor/mixin_sample.py"
        valid_mixin.write_text("# core/mixins/base_processor/mixin_sample.py\n\nclass SampleMixin:\n    def sample_helper(self) -> int:\n        return 1\n", encoding="utf-8")
        stray_flat = self.tmp_path / "tools/mixins/stray_flat_mixin.py"
        stray_flat.write_text("# tools/mixins/stray_flat_mixin.py\n\ndef legacy_fn() -> int:\n    return 0\n", encoding="utf-8")

        assert run_workspace_audit(root_dir=self.tmp_path, clean_stray=False) == 1
        assert stray_flat.exists()

        buf_build = io.StringIO()
        with contextlib.redirect_stdout(buf_build):
            assert run_workspace_audit(root_dir=self.tmp_path, clean_stray=True) == 0
        assert not stray_flat.exists()
        assert "(Build: " in buf_build.getvalue() and "(Version:" not in buf_build.getvalue()

        (self.tmp_path / "tmp").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "tmp/repo_tree.txt").write_text(
            "================================================================================\n"
            "[PROJECT DIRECTORY TREE]\n"
            "================================================================================\n"
            "ghost_file.py [10 / 350]\n",
            encoding="utf-8",
        )
        drift_errs = AuditWorkspaceTool.collect_repo_tree_drift_issues(self.tmp_path)
        assert len(drift_errs) == 1 and "out of sync with disk" in drift_errs[0]
        assert run_workspace_audit(root_dir=self.tmp_path, clean_stray=False) == 1
        (self.tmp_path / "tmp/repo_tree.txt").unlink()

        bad_sql_py = self.tmp_path / "core/bad_inline_sql.py"
        cols_block = ",\n  ".join(f"col_{i}" for i in range(22))
        bad_sql_py.write_text(
            f"# core/bad_inline_sql.py\nSQL = '''\nSELECT\n  {cols_block}\nFROM tbl\n'''\n",
            encoding="utf-8",
        )
        _, sig_errs = AuditWorkspaceTool.collect_untagged_raises_and_defaults(self.tmp_path, [bad_sql_py])
        assert any("[INLINE SQL >= 20L]" in e for e in sig_errs)

        unused_imp_py = self.tmp_path / "core/unused_imp.py"
        unused_imp_py.write_text(
            "# core/unused_imp.py\nimport math\nfrom typing import Any, List\nx: List[int] = [1]\n",
            encoding="utf-8",
        )
        imp_errs = AuditWorkspaceTool.collect_ast_unused_imports_issues(self.tmp_path, [unused_imp_py])
        assert len(imp_errs) == 2 and any("math" in e for e in imp_errs) and any("Any" in e for e in imp_errs)

        # Targeted --files / main() mode checks
        assert run_workspace_audit(root_dir=self.tmp_path, files_filter=["core/mixins/base_processor/mixin_sample.py"]) == 0
        assert audit_workspace_main(["--files", "tools/audit_workspace.py"]) == 0
        assert run_workspace_audit(root_dir=self.tmp_path, files_filter=["core/unused_imp.py"]) == 1
        assert run_workspace_audit(root_dir=self.tmp_path, files_filter=["core/bad_inline_sql.py"]) == 1

        untagged_py = self.tmp_path / "core/untagged_err.py"
        untagged_py.write_text("# core/untagged_err.py\n\ndef fail_now() -> None:\n    raise ValueError('untagged')\n", encoding="utf-8")
        assert run_workspace_audit(root_dir=self.tmp_path, files_filter=["core/untagged_err.py"]) == 1

        bad_hdr_py = self.tmp_path / "core/bad_hdr.py"
        bad_hdr_py.write_text("# wrong/header.py\nx = 1\n", encoding="utf-8")
        assert run_workspace_audit(root_dir=self.tmp_path, files_filter=["core/bad_hdr.py"]) == 1

        (self.tmp_path / "config/ini").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "config/ini/bad_ini.ini").write_text("; config/ini/bad_ini.ini\n[sec]\nkey = 1\n", encoding="utf-8")
        (self.tmp_path / "config/ini/good_ini.ini").write_text("; config/ini/good_ini.ini\n; [GLOBAL-ARC-25]\n; ISO_20261212T125842_ignored\n[sec]\nparent_iso_run = pin:baseline_benelux_fr_de\n", encoding="utf-8")
        buf_ini = io.StringIO()
        with contextlib.redirect_stdout(buf_ini):
            assert run_workspace_audit(root_dir=self.tmp_path, files_filter=["config/ini/bad_ini.ini"]) == 1
        assert "[INI HYGIENE]" in buf_ini.getvalue() and run_workspace_audit(root_dir=self.tmp_path, files_filter=["config/ini/good_ini.ini"]) == 0
        assert not any("good_ini.ini" in e for e in AuditWorkspaceTool.collect_ini_hygiene_issues(self.tmp_path, 140))
        for bad_rid in ("ISO_20261212T125842_2026-11-18.0_benelux_border_corridor_benelux_fr_de", "INFRA_20261220T164242_be", "OVERTURE_20261220T164242_x", "EXP_20261221T000011_v1.01"):
            (self.tmp_path / "config/ini/bad_rid.ini").write_text(f"; config/ini/bad_rid.ini\n; [GLOBAL-ARC-25]\n[sec]\nref = {bad_rid}\n", encoding="utf-8")
            assert any("bad_rid.ini:4:" in e and "hardcoded timestamped run_id" in e for e in AuditWorkspaceTool.collect_ini_hygiene_issues(self.tmp_path, 140))
            buf_rid = io.StringIO()
            with contextlib.redirect_stdout(buf_rid):
                assert run_workspace_audit(root_dir=self.tmp_path, files_filter=["config/ini/bad_rid.ini"]) == 1
            assert "[INI HYGIENE]" in buf_rid.getvalue()

        (self.tmp_path / "config/contracts").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "config/contracts/bad_syntax.yaml").write_text("# config/contracts/bad_syntax.yaml\na: [1, 2\n", encoding="utf-8")
        (self.tmp_path / "config/contracts/good_syntax.yaml").write_text("# config/contracts/good_syntax.yaml\na:\n  - 1\n", encoding="utf-8")
        buf_yaml = io.StringIO()
        with contextlib.redirect_stdout(buf_yaml):
            assert run_workspace_audit(root_dir=self.tmp_path, files_filter=["config/contracts/bad_syntax.yaml"]) == 1
        assert "[YAML SYNTAX]" in buf_yaml.getvalue()
        assert run_workspace_audit(root_dir=self.tmp_path, files_filter=["config/contracts/good_syntax.yaml"]) == 0

        # SSOT 7-layer exemption for future punctual missions (050-999) and docs/missions/_archive/
        sim_root = self.tmp_path / "ssot_sim"
        for rel_d in ("config/ini", "docs/v1.61/yaml/specs/tool", "docs/v1.61/yaml/pipeline", "docs/missions/_archive", "docs/guides", "core"):
            (sim_root / rel_d).mkdir(parents=True, exist_ok=True)
        (sim_root / "Makefile").write_text("# Makefile\n", encoding="utf-8")
        (sim_root / "config/ini/00_global.ini").write_text(
            "; config/ini/00_global.ini\n[dags]\nregistry = [\"iso\"]\ndefault_dag = iso\n"
            "[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\nrun_id_fields = [\"toi\"]\nrequires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = false\nrequires_iso_parent_preflight = false\n"
            "[dag]\nexecution_order = []\n",
            encoding="utf-8",
        )
        (sim_root / "docs/v1.61/yaml/specs/tool/TOOL_DEVEX_01.yaml").write_text(
            "# docs/v1.61/yaml/specs/tool/TOOL_DEVEX_01.yaml\nspecifications:\n  - id: \"TOOL-DEVEX-01\"\n"
            "    perimeters: [\"DEVEX\"]\n    title: \"T\"\n    description: \"D\"\n    implementation: \"I\"\n    test_binding: \"test.py\"\n",
            encoding="utf-8",
        )
        fake_tag = "[" + "TOOL-DEVEX-" + "99]"
        (sim_root / "docs/missions/055_future_mission.md").write_text(f"<!-- docs/missions/055_future_mission.md -->\nFuture {fake_tag}\n", encoding="utf-8")
        (sim_root / "docs/missions/007_generic_mission.md").write_text(f"<!-- docs/missions/007_generic_mission.md -->\nBad {fake_tag}\n", encoding="utf-8")
        (sim_root / "docs/missions/_archive/007_archived.md").write_text(f"<!-- docs/missions/_archive/007_archived.md -->\nArchived {fake_tag}\n", encoding="utf-8")
        (sim_root / "docs/guides/01_guide.md").write_text(f"<!-- docs/guides/01_guide.md -->\nBad {fake_tag}\n", encoding="utf-8")
        (sim_root / "core/sample.py").write_text(f"# core/sample.py\n# {fake_tag}\n", encoding="utf-8")

        ssot_errs = AuditWorkspaceTool.collect_ssot_7layers_alignment_issues(sim_root)
        assert not any("055_future_mission.md" in e for e in ssot_errs)
        assert not any("007_archived.md" in e for e in ssot_errs)
        assert any("007_generic_mission.md" in e and fake_tag in e for e in ssot_errs)
        assert any("01_guide.md" in e and fake_tag in e for e in ssot_errs)
        assert any("core/sample.py" in e and fake_tag in e for e in ssot_errs)

        # Dual-read docs/ssot/ verification
        assert WorkspaceScannerMixin.classify_fractal_category("docs/ssot/yaml/specs/tool/X.yaml") == "YAML_SPEC"
        ssot_sim = self.tmp_path / "ssot_dual_sim"
        for rel_d in ("config/ini", "docs/ssot/yaml/specs/tool", "docs/ssot/yaml/pipeline", "core"):
            (ssot_sim / rel_d).mkdir(parents=True, exist_ok=True)
        (ssot_sim / "Makefile").write_text("# Makefile\n", encoding="utf-8")
        (ssot_sim / "config/ini/global_dags.ini").write_text(
            "; config/ini/global_dags.ini\n; [GLOBAL-ARC-52]\n[dags]\nregistry = [\"iso\"]\ndefault_dag = iso\n"
            "[dags.iso]\nprefix = ISO\norder_key = dag.execution_order\nrun_id_fields = [\"toi\"]\nrequires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = false\nrequires_iso_parent_preflight = false\n"
            "[dag]\nexecution_order = []\n",
            encoding="utf-8",
        )
        p_init = ssot_sim / "docs/ssot/prompt_initio.txt"
        p_spec = ssot_sim / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_01.yaml"
        p_init.write_text("# docs/ssot/prompt_initio.txt\nOK\n", encoding="utf-8")
        p_spec.write_text(
            "# docs/ssot/yaml/specs/tool/TOOL_DEVEX_01.yaml\nspecifications:\n  - id: \"TOOL-DEVEX-01\"\n"
            "    perimeters: [\"DEVEX\"]\n    title: \"T\"\n    description: \"D\"\n    implementation: \"I\"\n    test_binding: \"test.py\"\n",
            encoding="utf-8",
        )
        (ssot_sim / "core/sample.py").write_text(f"# core/sample.py\n# {fake_tag}\n", encoding="utf-8")
        t_line_e, t_hdr_e = AuditWorkspaceTool.collect_targeted_line_and_header_issues(ssot_sim, [p_init, p_spec], {"YAML_SPEC": 45})
        assert not t_line_e and not t_hdr_e
        assert any("core/sample.py" in e and fake_tag in e for e in AuditWorkspaceTool.collect_ssot_7layers_alignment_issues(ssot_sim))
        assert any("core/sample.py" in e and fake_tag in e for e in AuditWorkspaceTool.collect_traceability_graph_issues(ssot_sim))

        audit_rules = yaml.safe_load(Path("config/audit_rules.yaml").read_text(encoding="utf-8"))
        assert LEGACY_FILES_TO_ELIMINATE == tuple(audit_rules["stray_scanner"]["legacy_files_to_eliminate"]) and len(LEGACY_FILES_TO_ELIMINATE) > 0
        assert set(audit_rules["stray_scanner"]["tool_mixin_subdirs"]).issubset(set(EXPECTED_MIXIN_SUBDIRS))
        assert len(FORBIDDEN_DEFAULT_SIGNATURES) == len(audit_rules["exception_sig"]["forbidden_default_signatures"]) and len(FORBIDDEN_DEFAULT_SIGNATURES) > 0

        # Portable root_dir / rules_path outside cwd=/app for StrayScanner, ExceptionSig & CLI
        repo_root = Path(__file__).resolve().parents[3]
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        with tempfile.TemporaryDirectory() as ext_tmp:
            ext_ws = Path(ext_tmp)
            for sub in ("config", "core"): (ext_ws / sub).mkdir(parents=True, exist_ok=True)
            (ext_ws / "core/custom_stray.py").write_text("# core/custom_stray.py\nX = 1\n", encoding="utf-8")
            (ext_ws / "core/custom_sig.py").write_text("# core/custom_sig.py\n\ndef custom_fn(bad_arg: int = 1) -> int:\n    return bad_arg\n", encoding="utf-8")
            loc_r = ext_ws / "config/audit_rules.yaml"
            loc_r.write_text(
                "stray_scanner:\n  legacy_files_to_eliminate: ['core/custom_stray.py']\n  tool_mixin_subdirs: ['tools/mixins/custom_pkg']\n"
                "exception_sig:\n  forbidden_default_signatures:\n    - {file: 'core/custom_sig.py', func: 'custom_fn', args: ['bad_arg']}\n"
                "  extra_contract_stems: ['custom_stem']\n  extra_contract_executors: ['custom_exec']\n"
                "csv_sovereignty:\n  transverse_consumers: {}\n  extra_files: {}\n  simple_fk_rules: []\n  enum_rules: []\n  bool_rules: []\n  fk_traceability_cols: {}\n",
                encoding="utf-8",
            )
            alt_r = ext_ws / "alt_rules.yaml"
            alt_r.write_text(
                "stray_scanner:\n  legacy_files_to_eliminate: []\n  tool_mixin_subdirs: ['tools/mixins/alt_pkg']\n"
                "exception_sig:\n  forbidden_default_signatures: []\n  extra_contract_stems: []\n  extra_contract_executors: []\n"
                "csv_sovereignty:\n  transverse_consumers: {}\n  extra_files: {}\n  simple_fk_rules: []\n  enum_rules: []\n  bool_rules: []\n  fk_traceability_cols: {}\n",
                encoding="utf-8",
            )
            bad_r = ext_ws / "bad_rules.yaml"
            bad_r.write_text("stray_scanner:\n  legacy_files_to_eliminate: 'bad'\n  tool_mixin_subdirs: []\nexception_sig:\n  forbidden_default_signatures: 'bad'\n  extra_contract_stems: []\n  extra_contract_executors: []\n", encoding="utf-8")
            stray_loc, _ = AuditWorkspaceTool.collect_stray_files(ext_ws)
            assert [p.relative_to(ext_ws).as_posix() for p in stray_loc] == ["core/custom_stray.py"]
            assert AuditWorkspaceTool.collect_stray_files(ext_ws, rules_path=alt_r)[0] == []
            assert "tools/mixins/custom_pkg" in AuditWorkspaceTool.resolve_expected_mixin_subdirs(self.config, root_dir=ext_ws)
            assert "tools/mixins/alt_pkg" in AuditWorkspaceTool.resolve_expected_mixin_subdirs(self.config, root_dir=ext_ws, rules_path=alt_r)
            _, sig_loc = AuditWorkspaceTool.collect_untagged_raises_and_defaults(ext_ws, [ext_ws / "core/custom_sig.py"])
            assert any("custom_fn(bad_arg)" in e for e in sig_loc)
            assert AuditWorkspaceTool.collect_untagged_raises_and_defaults(ext_ws, [ext_ws / "core/custom_sig.py"], rules_path=alt_r) == ([], [])
            with contextlib.redirect_stdout(io.StringIO()):
                assert run_workspace_audit(root_dir=ext_ws, files_filter=["core/custom_sig.py"]) == 1
                assert run_workspace_audit(root_dir=ext_ws, files_filter=["core/custom_sig.py"], rules_path=alt_r) == 0
                assert audit_workspace_main(["--root-dir", ext_ws.as_posix(), "--rules-path", alt_r.as_posix(), "--files", "core/custom_sig.py"]) == 0
            cli_aw = subprocess.run([sys.executable, (repo_root / "tools/audit_workspace.py").as_posix(), "--root-dir", ext_ws.as_posix(), "--rules-path", alt_r.as_posix(), "--files", "core/custom_sig.py"], cwd=ext_tmp, env=clean_env, capture_output=True, text=True)
            assert cli_aw.returncode == 0
            for call in (
                lambda: AuditWorkspaceTool.collect_stray_files(ext_ws, rules_path=ext_ws / "missing.yaml"),
                lambda: AuditWorkspaceTool.resolve_expected_mixin_subdirs(self.config, root_dir=ext_ws, rules_path=ext_ws / "missing.yaml"),
                lambda: AuditWorkspaceTool.collect_untagged_raises_and_defaults(ext_ws, [], rules_path=ext_ws / "missing.yaml"),
                lambda: AuditWorkspaceTool.collect_traceability_graph_issues(ext_ws, rules_path=ext_ws / "missing.yaml"),
            ):
                with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-31\]"): call()
            for call in (
                lambda: AuditWorkspaceTool.collect_stray_files(ext_ws, rules_path=bad_r),
                lambda: AuditWorkspaceTool.collect_untagged_raises_and_defaults(ext_ws, [], rules_path=bad_r),
                lambda: AuditWorkspaceTool.collect_traceability_graph_issues(ext_ws, rules_path=bad_r),
            ):
                with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-31\]"): call()