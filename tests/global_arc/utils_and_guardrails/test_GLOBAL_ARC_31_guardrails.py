# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_guardrails.py
# VERSION ID: 06

import ast
from pathlib import Path
import pytest

from core.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tools.sync_headers import validate_file_header


class TestGlobalArc31Guardrails(BaseGeoETLTest):
    """
    [GLOBAL-ARC-31], [GLOBAL-ARC-28] & [DECOUPLED_MICRO_VERSIONING] Static Guardrails:
    1. Production Python & SQL files <= 210 lines; Test micro-files (test_*.py) <= 115 lines.
    2. Zero test_*.py files directly at the roots of tests/, tests/global_arc/, tests/reg/, or tests/tool/.
    3. AST check: every test_*.py has strictly 1 'def test_*' inside a 'Test*' class inheriting BaseGeoETLTest/BaseValhallaTest.
    4. AST check: zero 'def test_*' inside any mixin_*.py module.
    5. 2-line header compliance across all exportable files.
    """

    def test_GLOBAL_ARC_31_fractal_and_header_guardrails(self) -> None:
        prod_py = [Path("main.py")] + [
            p for d in ("config", "core", "executors", "steps", "tools") if Path(d).exists() for p in sorted(Path(d).glob("*.py"))
        ]
        sql_files = sorted(Path("core/sql").glob("*.sql"))
        all_test_py = sorted(Path("tests").rglob("*.py"))
        test_files = sorted(Path("tests").rglob("test_*.py"))
        mixin_files = sorted(Path("tests").rglob("mixin_*.py"))

        violations = []
        for root_dir in (Path("tests"), Path("tests/global_arc"), Path("tests/reg"), Path("tests/tool")):
            for stray in sorted(root_dir.glob("test_*.py")):
                violations.append(f"{stray.as_posix()}: test_*.py must reside inside a suite subdirectory")

        for fpath in prod_py + sql_files + all_test_py:
            if fpath.exists() and len(fpath.read_text(encoding="utf-8").splitlines()) > 210:
                violations.append(f"{fpath.as_posix()}: exceeds 210 lines")

        for tf in test_files:
            src = tf.read_text(encoding="utf-8")
            line_cnt = len(src.splitlines())
            if line_cnt > 115:
                violations.append(f"{tf.as_posix()}: {line_cnt} lines (exceeds test micro-file ceiling of 115)")
            tree = ast.parse(src, filename=tf.as_posix())
            test_defs = [
                n.name for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
            ]
            if len(test_defs) != 1:
                violations.append(f"{tf.as_posix()}: expected strictly 1 'def test_*', found {len(test_defs)} ({test_defs})")
            has_valid_cls = any(
                isinstance(n, ast.ClassDef) and n.name.startswith("Test")
                and any(isinstance(b, ast.Name) and b.id in ("BaseGeoETLTest", "BaseValhallaTest") for b in n.bases)
                for n in ast.walk(tree)
            )
            if not has_valid_cls:
                violations.append(f"{tf.as_posix()}: missing class Test*(..., BaseGeoETLTest/BaseValhallaTest)")

        for mf in mixin_files:
            m_tree = ast.parse(mf.read_text(encoding="utf-8"), filename=mf.as_posix())
            bad_defs = [
                n.name for n in ast.walk(m_tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
            ]
            if bad_defs:
                violations.append(f"{mf.as_posix()}: forbidden 'def test_*' in mixin ({bad_defs})")

        latest_ver = get_latest_doc_version()
        header_targets = (
            prod_py + all_test_py + sql_files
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