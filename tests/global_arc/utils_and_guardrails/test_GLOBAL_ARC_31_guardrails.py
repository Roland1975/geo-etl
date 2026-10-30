# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_guardrails.py
# VERSION ID: 12

import ast
from pathlib import Path
import pytest

from config.settings import CONFIG
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tools.sync_headers import validate_file_header


class TestGlobalArc31Guardrails(BaseGeoETLTest):
    """
    [GLOBAL-ARC-31], [GLOBAL-ARC-25], [GLOBAL-ARC-28] & [DECOUPLED_MICRO_VERSIONING] Static Guardrails:
    1. Production Python files <= global.fractal_max_lines_prod; tools/*.py <= 100; SQL & test helpers <= global.fractal_max_lines_sql_and_helpers;
       Test micro-files (test_*.py) <= global.fractal_max_lines_test.
    2. Zero test_*.py at roots of tests/, tests/global_arc/, tests/reg/, tests/tool/; zero flat .py at roots of */mixins/.
    3. AST check: every test_*.py has strictly 1 'def test_*' inside a 'Test*' class; every prod mixin_*.py has 1 'class *Mixin', 0 top-level free functions, and 1 <= count(def) <= 2.
    4. AST check: zero 'def test_*' inside any mixin module.
    5. Every Python package subdirectory in core/, executors/, tools/, tests/ has an __init__.py with 2-line header.
    """

    def test_GLOBAL_ARC_31_fractal_and_header_guardrails(self) -> None:
        max_prod = int(CONFIG["global.fractal_max_lines_prod"])
        max_sql_helper = int(CONFIG["global.fractal_max_lines_sql_and_helpers"])
        max_test = int(CONFIG["global.fractal_max_lines_test"])
        max_tools = int(CONFIG["global.fractal_max_lines_tools"]) if "global.fractal_max_lines_tools" in CONFIG else 100

        prod_py = [Path("main.py")] + [
            p for d in ("config", "core", "executors", "tools") if Path(d).exists() for p in sorted(Path(d).rglob("*.py"))
        ]
        sql_files = sorted(Path("core/sql").glob("*.sql"))
        all_test_py = sorted(Path("tests").rglob("*.py"))
        test_files = sorted(Path("tests").rglob("test_*.py"))
        mixin_roots = (Path("core/mixins"), Path("executors/mixins"), Path("tools/mixins"))
        prod_mixin_files = [
            p for r in mixin_roots if r.exists() for p in sorted(r.rglob("*.py")) if p.name != "__init__.py"
        ]
        all_mixin_files = sorted(Path("tests").rglob("mixin_*.py")) + prod_mixin_files

        violations = []
        for root_dir in (Path("tests"), Path("tests/global_arc"), Path("tests/reg"), Path("tests/tool")):
            for stray in sorted(root_dir.glob("test_*.py")):
                violations.append(f"{stray.as_posix()}: test_*.py must reside inside a suite subdirectory")

        for m_root in mixin_roots:
            for flat_mixin in sorted(m_root.glob("*.py")):
                if flat_mixin.name != "__init__.py":
                    violations.append(f"{flat_mixin.as_posix()}: flat mixin at root of {m_root.as_posix()} is forbidden")

        for pkg_root in (Path("core"), Path("executors"), Path("tools"), Path("tests")):
            for sub in [pkg_root] + [d for d in sorted(pkg_root.rglob("*")) if d.is_dir() and "__pycache__" not in d.parts and d.name not in ("sql", "templates")]:
                if not (sub / "__init__.py").exists():
                    violations.append(f"{sub.as_posix()}: missing __init__.py")

        for fpath in prod_py:
            if fpath.exists():
                lim = max_tools if fpath.as_posix().startswith("tools/") else max_prod
                if len(fpath.read_text(encoding="utf-8").splitlines()) > lim:
                    violations.append(f"{fpath.as_posix()}: exceeds line limit {lim}")

        for fpath in sql_files + [p for p in all_test_py if not p.name.startswith("test_")]:
            if fpath.exists() and len(fpath.read_text(encoding="utf-8").splitlines()) > max_sql_helper:
                violations.append(f"{fpath.as_posix()}: exceeds global.fractal_max_lines_sql_and_helpers={max_sql_helper}")

        for tf in test_files:
            src = tf.read_text(encoding="utf-8")
            if len(src.splitlines()) > max_test:
                violations.append(f"{tf.as_posix()}: exceeds global.fractal_max_lines_test={max_test}")
            tree = ast.parse(src, filename=tf.as_posix())
            test_defs = [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")]
            if len(test_defs) != 1:
                violations.append(f"{tf.as_posix()}: expected strictly 1 'def test_*', found {len(test_defs)}")
            has_valid_cls = any(
                isinstance(n, ast.ClassDef) and n.name.startswith("Test")
                and any(isinstance(b, ast.Name) and b.id in ("BaseGeoETLTest", "BaseValhallaTest") for b in n.bases)
                for n in ast.walk(tree)
            )
            if not has_valid_cls:
                violations.append(f"{tf.as_posix()}: missing class Test*(..., BaseGeoETLTest/BaseValhallaTest)")

        for mf in prod_mixin_files:
            if not mf.name.startswith("mixin_"):
                violations.append(f"{mf.as_posix()}: mixin filename must start with 'mixin_'")
            m_tree = ast.parse(mf.read_text(encoding="utf-8"), filename=mf.as_posix())
            top_cls = [n.name for n in m_tree.body if isinstance(n, ast.ClassDef) and n.name.endswith("Mixin")]
            top_fn = [n.name for n in m_tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if len(top_cls) != 1 or top_fn:
                violations.append(f"{mf.as_posix()}: expected 1 top-level 'class *Mixin' and 0 free functions (cls={top_cls}, fn={top_fn})")
            defs = [n.name for n in ast.walk(m_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if not (1 <= len(defs) <= 2):
                violations.append(f"{mf.as_posix()}: expected 1 <= count(def) <= 2, found {len(defs)} ({defs})")

        for mf in all_mixin_files:
            m_tree = ast.parse(mf.read_text(encoding="utf-8"), filename=mf.as_posix())
            bad_defs = [n.name for n in ast.walk(m_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")]
            if bad_defs:
                violations.append(f"{mf.as_posix()}: forbidden 'def test_*' in mixin ({bad_defs})")

        latest_ver = get_latest_doc_version()
        header_targets = (
            prod_py + all_test_py + sql_files + sorted(Path("makefiles").glob("*.mk"))
            + sorted(Path("config").rglob("*.yaml")) + sorted(Path("config/ini").glob("*.ini"))
            + sorted(Path("override").glob("*.ini")) + sorted(Path("tools/templates").glob("*.j2"))
            + sorted(Path("tools").glob("*.sh")) + sorted(Path("docs/guides").glob("*.md"))
            + [Path(r) for r in ("Dockerfile", "Makefile", "docker-compose.yml", "requirements.txt", "README.md", "meta_prompt.yaml") if Path(r).exists()]
        )
        if Path(f"docs/{latest_ver}/prompt_initio.txt").exists():
            header_targets.append(Path(f"docs/{latest_ver}/prompt_initio.txt"))
        if Path(f"docs/{latest_ver}/yaml").exists():
            header_targets.extend(sorted(Path(f"docs/{latest_ver}/yaml").rglob("*.yaml")))

        for fpath in header_targets:
            if fpath.exists():
                try:
                    validate_file_header(fpath.as_posix(), fpath.read_text(encoding="utf-8"))
                except ValueError as e:
                    violations.append(str(e))

        if violations:
            pytest.fail("[GLOBAL-ARC-31] AST, fractal or header guardrail violation:\n  - " + "\n  - ".join(violations))