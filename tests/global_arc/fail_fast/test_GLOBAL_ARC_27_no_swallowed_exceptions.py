# tests/global_arc/fail_fast/test_GLOBAL_ARC_27_no_swallowed_exceptions.py

import ast
from pathlib import Path
import pytest

from tests.base_test import BaseGeoETLTest
from tools.audit_workspace import AuditWorkspaceTool


class TestGlobalArc27NoSwallowedExceptions(BaseGeoETLTest):
    """[GLOBAL-ARC-27] AST Meta-Test forbidding silent catches, bare 'raise e', and untagged exceptions."""

    def test_GLOBAL_ARC_27_no_swallowed_exceptions_in_executors_and_processors(self) -> None:
        target_files = [Path("main.py")]
        for folder in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if folder.exists():
                target_files.extend(sorted(folder.rglob("*.py")))

        assert len(target_files) > 0, "No production Python files found for AST inspection."

        broad_probe_func_whitelist = {
            ("core/logic_infra_swap_and_healthcheck.py", "process_swap_and_healthcheck"),
            ("tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py", "check_valhalla_multimodal_health"),
        }
        bad_except = self.tmp_path / "bad_except.py"
        bad_except.write_text(
            "def f():\n"
            "    try:\n"
            "        x = 1\n"
            "    except KeyError:\n"
            "        raise KeyError('[GLOBAL-ARC-27] unchained')\n"
            "def g(flag):\n"
            "    try:\n"
            "        x = 1\n"
            "    except Exception:\n"
            "        if flag:\n"
            "            pass\n"
            "def h():\n"
            "    try:\n"
            "        x = 1\n"
            "    except Exception:\n"
            "        return None\n",
            encoding="utf-8",
        )
        violations: list[str] = []
        neg_except_violations: list[str] = []
        for py_file in [*target_files, bad_except]:
            if not py_file.exists():
                continue
            rel = py_file.as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            parent_map = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
            for node in ast.walk(tree):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                bucket = neg_except_violations if py_file == bad_except else violations
                cur = parent_map.get(node)
                fn_name = "<module>"
                while cur is not None:
                    if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        fn_name = cur.name
                        break
                    cur = parent_map.get(cur)
                for stmt in node.body:
                    for sub in ast.walk(stmt):
                        if isinstance(sub, ast.Raise) and sub.exc is not None and sub.cause is None:
                            bucket.append(f"{rel}:{sub.lineno}: raise without 'from' in except handler ({fn_name})")
                is_broad = (
                    node.type is None
                    or (isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException"))
                    or (
                        isinstance(node.type, ast.Tuple)
                        and any(isinstance(el, ast.Name) and el.id in ("Exception", "BaseException") for el in node.type.elts)
                    )
                )
                if is_broad:
                    has_silent = any(isinstance(s, (ast.Pass, ast.Continue)) for stmt in node.body for s in ast.walk(stmt))
                    if has_silent:
                        bucket.append(f"{rel}:{node.lineno}: broad except with pass/continue ({fn_name})")
                    elif (rel, fn_name) not in broad_probe_func_whitelist and not any(
                        isinstance(s, ast.Raise) for stmt in node.body for s in ast.walk(stmt)
                    ):
                        bucket.append(f"{rel}:{node.lineno}: broad except without raise ({fn_name})")

        assert len(neg_except_violations) == 3, f"[GLOBAL-ARC-27] Negative AST except guard failed: {neg_except_violations}"

        raise_err, sig_err = AuditWorkspaceTool.collect_untagged_raises_and_defaults(Path("."), target_files)
        violations.extend(raise_err)
        violations.extend(sig_err)

        bad_py = self.tmp_path / "bad_raise.py"
        bad_py.write_text(
            "def f():\n"
            "    try:\n"
            "        pass\n"
            "    except Exception as e:\n"
            "        raise e\n"
            "def g(items):\n"
            "    raise ValueError('untagged error')\n"
            "def h(items):\n"
            "    raise ValueError(f'bad {items[0]}')\n",
            encoding="utf-8",
        )
        neg_raise, _ = AuditWorkspaceTool.collect_untagged_raises_and_defaults(self.tmp_path, [bad_py])
        assert len(neg_raise) == 3

        if violations:
            pytest.fail(
                "[GLOBAL-ARC-27] Exception or signature guardrail violation in production code:\n"
                + "\n".join(violations)
            )