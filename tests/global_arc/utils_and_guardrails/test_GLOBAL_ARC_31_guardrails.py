# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_guardrails.py

import ast
from pathlib import Path
import pytest

from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tests.global_arc.ssot_sync.mixin_ssot_sync import assert_mixins_dag_id_alignment
from tools.mixins.audit_workspace.mixin_line_header_auditor import LineHeaderAuditorMixin
from tools.sync_headers import validate_file_header


class TestGlobalArc31Guardrails(BaseGeoETLTest):
    """
    [GLOBAL-ARC-30], [GLOBAL-ARC-31], [GLOBAL-ARC-25] & [GLOBAL-ARC-28] Static Guardrails:
    1. Externalized INI ceilings: fractal_limits.max_lines_python, max_lines_yaml_spec, max_lines_conftest, and global.fractal_max_lines_*.
    2. Strict <dag_id> | base_* alignment and cross-stage mixin isolation via assert_mixins_dag_id_alignment(CONFIG).
    3. AST check: every test_*.py has strictly 1 'def test_*' inside a 'Test*' class; every prod mixin_*.py has 1 'class *Mixin', 0 top-level free functions, and 1 <= count(def) <= 4.
    4. Every Python package subdirectory in core/, executors/, tools/, tests/ has an __init__.py with 1-line header.
    5. Imposes 1-line header on config/csv/*.csv files (forbids obsolete VERSION ID headers).
    """

    def test_GLOBAL_ARC_31_fractal_and_header_guardrails(self) -> None:
        prod_cfg = self.get_prod_config()
        max_py = int(prod_cfg["fractal_limits.max_lines_python"])
        max_yaml_spec = int(prod_cfg["fractal_limits.max_lines_yaml_spec"])
        max_conftest = int(prod_cfg["fractal_limits.max_lines_conftest"])
        max_prod = min(max_py, int(prod_cfg["global.fractal_max_lines_prod"]))
        max_sql = min(max_py, int(prod_cfg["global.fractal_max_lines_sql_and_helpers"]))
        max_test = min(max_py, int(prod_cfg["global.fractal_max_lines_test"]))
        max_tools = min(max_py, int(prod_cfg["global.fractal_max_lines_tools"]))

        assert_mixins_dag_id_alignment(prod_cfg)

        prod_py = [Path("main.py")] + [
            p for d in ("config", "core", "executors", "tools") if Path(d).exists() for p in sorted(Path(d).rglob("*.py"))
        ]
        sql_files = sorted(Path("core/sql").rglob("*.sql"))
        all_test_py = sorted(Path("tests").rglob("*.py"))
        test_files = sorted(Path("tests").rglob("test_*.py"))
        mixin_roots = (Path("core/mixins"), Path("executors/mixins"), Path("tools/mixins"))
        prod_mixin_files = [
            p for r in mixin_roots if r.exists() for p in sorted(r.rglob("*.py")) if p.name != "__init__.py"
        ]
        all_mixin_files = sorted(Path("tests").rglob("mixin_*.py")) + prod_mixin_files

        violations = []
        if len(Path("tests/conftest.py").read_text(encoding="utf-8").splitlines()) > max_conftest:
            violations.append(f"tests/conftest.py: exceeds fractal_limits.max_lines_conftest={max_conftest}")

        for root_dir in (Path("tests"), Path("tests/global_arc"), Path("tests/reg"), Path("tests/tool")):
            violations.extend(f"{s.as_posix()}: stray test_*.py" for s in sorted(root_dir.glob("test_*.py")))

        for pkg_root in (Path("core"), Path("executors"), Path("tools"), Path("tests")):
            for sub in [pkg_root] + [d for d in sorted(pkg_root.rglob("*")) if d.is_dir() and not {"__pycache__", "sql", "templates"}.intersection(d.parts)]:
                if not (sub / "__init__.py").exists():
                    violations.append(f"{sub.as_posix()}: missing __init__.py")

        for fpath in prod_py:
            lim = max_tools if fpath.as_posix().startswith("tools/") else max_prod
            if fpath.exists() and len(fpath.read_text(encoding="utf-8").splitlines()) > lim:
                violations.append(f"{fpath.as_posix()}: exceeds line limit {lim}")

        for fpath in sql_files:
            if fpath.exists() and len(fpath.read_text(encoding="utf-8").splitlines()) > max_sql:
                violations.append(f"{fpath.as_posix()}: exceeds {max_sql}")

        for fpath in all_test_py:
            if fpath.exists() and len(fpath.read_text(encoding="utf-8").splitlines()) > max_test:
                violations.append(f"{fpath.as_posix()}: exceeds {max_test}")

        for tf in test_files:
            src = tf.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=tf.as_posix())
            t_defs = [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")]
            if len(t_defs) != 1:
                violations.append(f"{tf.as_posix()}: expected 1 'def test_*', found {len(t_defs)}")
            if not any(isinstance(n, ast.ClassDef) and n.name.startswith("Test") and any(isinstance(b, ast.Name) and b.id in ("BaseGeoETLTest", "BaseValhallaTest") for b in n.bases) for n in ast.walk(tree)):
                violations.append(f"{tf.as_posix()}: missing Test* class")

        for mf in prod_mixin_files:
            m_tree = ast.parse(mf.read_text(encoding="utf-8"), filename=mf.as_posix())
            top_cls = [n.name for n in m_tree.body if isinstance(n, ast.ClassDef) and n.name.endswith("Mixin")]
            top_fn = [n.name for n in m_tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            defs = [n.name for n in ast.walk(m_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if not mf.name.startswith("mixin_") or len(top_cls) != 1 or top_fn or not (1 <= len(defs) <= 4):
                violations.append(f"{mf.as_posix()}: invalid mixin AST")

        for mf in all_mixin_files:
            m_tree = ast.parse(mf.read_text(encoding="utf-8"), filename=mf.as_posix())
            if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_") for n in ast.walk(m_tree)):
                violations.append(f"{mf.as_posix()}: forbidden 'def test_*' in mixin")

        latest_ver = get_latest_doc_version()
        for spec_yf in sorted(Path(f"docs/{latest_ver}/yaml/specs").rglob("*.yaml")):
            if len(spec_yf.read_text(encoding="utf-8").splitlines()) > max_yaml_spec:
                violations.append(f"{spec_yf.as_posix()}: exceeds max_lines_yaml_spec={max_yaml_spec}")

        header_targets = (
            prod_py + all_test_py + sql_files + sorted(Path("makefiles").glob("*.mk"))
            + sorted(Path("config").rglob("*.yaml")) + sorted(Path("config/ini").glob("*.ini"))
            + sorted(Path("config/csv").glob("*.csv"))
            + sorted(Path("override").glob("*.ini")) + sorted(Path("tools/templates").glob("*.j2"))
            + sorted(Path("tools").glob("*.sh")) + sorted(Path("docs/guides").rglob("*.md"))
            + sorted(Path("docs/missions").glob("*.md"))
            + [Path(r) for r in ("Dockerfile", "Makefile", "docker-compose.yml", "requirements.txt", "README.md", "meta_prompt.yaml") if Path(r).exists()]
            + sorted(Path(f"docs/{latest_ver}/yaml").rglob("*.yaml"))
        )
        for fpath in header_targets:
            if fpath.exists():
                try:
                    validate_file_header(fpath.as_posix(), fpath.read_text(encoding="utf-8"))
                except ValueError as e:
                    violations.append(str(e))

        sim_g = self.tmp_path / "sim_nested_guides"
        nested_md = sim_g / "docs/guides/infra/nested_guide.md"
        nested_md.parent.mkdir(parents=True)
        nested_md.write_text("<!-- wrong/path.md -->\n# Nested\n", encoding="utf-8")
        _, _, bad_full = LineHeaderAuditorMixin.collect_line_and_header_issues(sim_g, [], max_prod, max_sql, max_test, max_tools, max_conftest, max_yaml_spec)
        _, bad_tgt = LineHeaderAuditorMixin.collect_targeted_line_and_header_issues(sim_g, [nested_md], {})
        assert any("docs/guides/infra/nested_guide.md" in e for e in bad_full) and any("docs/guides/infra/nested_guide.md" in e for e in bad_tgt)
        nested_md.write_text("<!-- docs/guides/infra/nested_guide.md -->\n# Nested\n", encoding="utf-8")
        _, _, ok_full = LineHeaderAuditorMixin.collect_line_and_header_issues(sim_g, [], max_prod, max_sql, max_test, max_tools, max_conftest, max_yaml_spec)
        _, ok_tgt = LineHeaderAuditorMixin.collect_targeted_line_and_header_issues(sim_g, [nested_md], {})
        assert ok_full == [] and ok_tgt == []

        if violations:
            pytest.fail("[GLOBAL-ARC-31] Guardrail violation:\n  - " + "\n  - ".join(violations))
