# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_audit_workspace_cli.py
# VERSION ID: 07

from pathlib import Path

from tests.base_test import BaseGeoETLTest
from tools.audit_fractal import run_fractal_audit
from tools.audit_workspace import AuditWorkspaceTool, EXPECTED_MIXIN_SUBDIRS, run_workspace_audit
from tools.export_codebase import sync_repo_tree


class TestGlobalArc31AuditWorkspaceCli(BaseGeoETLTest):
    """[GLOBAL-ARC-31] Validates tools/audit_workspace.py, tools/audit_fractal.py, AST repo_tree sync, and inline SQL / core/utils guardrails[cite: 1]."""

    def test_GLOBAL_ARC_31_audit_workspace_cli_and_stray_cleanup(self) -> None:
        sync_repo_tree()
        assert AuditWorkspaceTool.collect_repo_tree_drift_issues(Path(".")) == []
        assert AuditWorkspaceTool.collect_traceability_graph_issues(Path(".")) == []
        assert AuditWorkspaceTool.collect_ssot_7layers_alignment_issues(Path(".")) == []
        all_py = [Path("main.py")] + [
            p for d in ("config", "core", "executors", "tools", "tests") for p in sorted(Path(d).rglob("*.py"))
        ]
        assert AuditWorkspaceTool.collect_ast_unused_imports_issues(Path("."), all_py) == []
        assert run_workspace_audit(root_dir=Path("."), clean_stray=False) == 0

        over_rows = run_fractal_audit(root_dir=Path("."), include_all=False)
        assert over_rows == []

        sim_rows = run_fractal_audit(root_dir=Path("."), prod_sim=80, sql_sim=30, include_all=False)
        assert len(sim_rows) > 0 and all(r[6] == "OVER" for r in sim_rows)

        for sub in EXPECTED_MIXIN_SUBDIRS:
            sub_dir = self.tmp_path / sub
            sub_dir.mkdir(parents=True, exist_ok=True)
            (sub_dir / "__init__.py").write_text(
                f"# {sub}/__init__.py\n# VERSION ID: 01\n", encoding="utf-8"
            )

        valid_mixin = self.tmp_path / "core/mixins/base_processor/mixin_sample.py"
        valid_mixin.write_text(
            "# core/mixins/base_processor/mixin_sample.py\n"
            "# VERSION ID: 01\n\n"
            "class SampleMixin:\n"
            "    def sample_helper(self) -> int:\n"
            "        return 1\n",
            encoding="utf-8",
        )

        stray_flat = self.tmp_path / "tools/mixins/night_cli_runner.py"
        stray_flat.write_text(
            "# tools/mixins/night_cli_runner.py\n"
            "# VERSION ID: 01\n\n"
            "def legacy_fn() -> int:\n"
            "    return 0\n",
            encoding="utf-8",
        )

        assert run_workspace_audit(root_dir=self.tmp_path, clean_stray=False) == 1
        assert stray_flat.exists()

        assert run_workspace_audit(root_dir=self.tmp_path, clean_stray=True) == 0
        assert not stray_flat.exists()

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
            f"# core/bad_inline_sql.py\n# VERSION ID: 01\nSQL = '''\nSELECT\n  {cols_block}\nFROM tbl\n'''\n",
            encoding="utf-8",
        )
        _, sig_errs = AuditWorkspaceTool.collect_untagged_raises_and_defaults(self.tmp_path, [bad_sql_py])
        assert any("[INLINE SQL >= 20L]" in e for e in sig_errs)

        unused_imp_py = self.tmp_path / "core/unused_imp.py"
        unused_imp_py.write_text(
            "# core/unused_imp.py\n# VERSION ID: 01\nimport math\nfrom typing import Any, List\nx: List[int] = [1]\n",
            encoding="utf-8",
        )
        imp_errs = AuditWorkspaceTool.collect_ast_unused_imports_issues(self.tmp_path, [unused_imp_py])
        assert len(imp_errs) == 2 and any("math" in e for e in imp_errs) and any("Any" in e for e in imp_errs)