# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_mixin_mro_integrity.py

import ast
import importlib
import inspect
from pathlib import Path
from typing import Dict, List, Set, Type
import pytest

from core.base_processor import BaseProcessor
from core.mixins.base_processor import SchemaIntrospectionMixin
from core.utils.utils_dag_routing import resolve_overture_derived_divisions_dir
from tests.base_test import BaseGeoETLTest
from tools.audit_workspace import AuditWorkspaceTool, run_workspace_audit
from tools.base_tool import BaseCLITool


class TestGlobalArc31MixinMroIntegrity(BaseGeoETLTest):
    """
    [GLOBAL-ARC-31] & [GLOBAL-ARC-24] Verifies:
    1. Zero NotImplementedError stubs in mixins,
    2. Orthogonal micro-mixins (zero sibling inheritance inside mixin_*.py to prevent C3 MRO conflicts),
    3. Zero ': Callable' attribute shadowing in tools/mixins/,
    4. Active rejection of non-orthogonal mixins by AuditWorkspaceTool._audit_single_mixin_ast,
    5. Valid C3 MRO linearization on all Core Processors and CLI Tools.
    """

    def test_GLOBAL_ARC_31_no_mro_stub_shadowing_and_orthogonal_mixins(self) -> None:
        mixin_files = [
            p for r in (Path("core/mixins"), Path("executors/mixins"), Path("tools/mixins"))
            for p in sorted(r.rglob("*.py")) if p.name != "__init__.py"
        ]
        pkg_classes: Dict[Path, Set[str]] = {}
        for mf in mixin_files:
            t = ast.parse(mf.read_text(encoding="utf-8"))
            pkg_classes.setdefault(mf.parent, set()).update(
                n.name for n in t.body if isinstance(n, ast.ClassDef)
            )

        violations = []
        for mf in mixin_files:
            rel = mf.as_posix()
            siblings = pkg_classes.get(mf.parent, set())
            violations.extend(AuditWorkspaceTool._audit_single_mixin_ast(mf, rel, siblings))
            tree = ast.parse(mf.read_text(encoding="utf-8"), filename=rel)
            for walk_node in ast.walk(tree):
                if isinstance(walk_node, ast.Raise) and walk_node.exc is not None:
                    exc_name = (
                        walk_node.exc.id if isinstance(walk_node.exc, ast.Name)
                        else (walk_node.exc.func.id if isinstance(walk_node.exc, ast.Call) and isinstance(walk_node.exc.func, ast.Name) else "")
                    )
                    if exc_name == "NotImplementedError":
                        violations.append(f"{rel}:{walk_node.lineno}: forbidden NotImplementedError stub")

        bad_mixin = self.tmp_path / "mixin_bad.py"
        bad_mixin.write_text(
            "from typing import Callable\n"
            "class BadMixin(SiblingMixin):\n"
            "    helper: Callable[..., int]\n"
            "    def run(self) -> int:\n"
            "        return 1\n",
            encoding="utf-8",
        )
        neg_errs = AuditWorkspaceTool._audit_single_mixin_ast(
            bad_mixin, "tools/mixins/dummy/mixin_bad.py", {"BadMixin", "SiblingMixin"}
        )
        assert any("forbidden sibling mixin inheritance" in e for e in neg_errs)
        assert any("tools micro-mixin must have 0 base classes" in e for e in neg_errs)
        assert any("forbidden ': Callable' attribute" in e for e in neg_errs)

        bad_nested_mixin = self.tmp_path / "mixin_nested.py"
        bad_nested_mixin.write_text(
            "class NestedMixin:\n    def outer(self) -> int:\n        def _inner() -> int: return 1\n"
            "        async def _async_inner() -> int: return 2\n        return _inner()\n",
            encoding="utf-8",
        )
        nested_mixin_errs = AuditWorkspaceTool._audit_single_mixin_ast(
            bad_nested_mixin, "tools/mixins/dummy/mixin_nested.py", {"NestedMixin"}
        )
        assert any("forbidden nested def/async def" in e and "_inner:" in e and "_async_inner:" in e for e in nested_mixin_errs)

        sim_root = self.tmp_path / "nested_util_sim"
        bad_util = sim_root / "core/utils/sample_pkg/bad_nested_util.py"
        bad_util.parent.mkdir(parents=True, exist_ok=True)
        bad_util.write_text(
            "# core/utils/sample_pkg/bad_nested_util.py\ndef outer() -> int:\n"
            "    def _inner() -> int: return 1\n    async def _async_inner() -> int: return 2\n    return _inner()\n",
            encoding="utf-8",
        )
        _, _, _, _, util_ast_errs = AuditWorkspaceTool.collect_stem_and_mixin_ast_issues(sim_root, [bad_util])
        assert any("forbidden nested def/async def" in e and "_inner:" in e and "_async_inner:" in e for e in util_ast_errs)
        assert run_workspace_audit(root_dir=sim_root, files_filter=["core/utils/sample_pkg/bad_nested_util.py"]) == 1

        perf_tree = ast.parse(Path("core/utils/execution/exec_perf_logger.py").read_text(encoding="utf-8"))
        perf_defs = [n.name for n in ast.walk(perf_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        perf_nested = [c.name for fn in ast.walk(perf_tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(perf_defs) == 4 and not perf_nested and "_heartbeat_loop" in perf_defs

        assert resolve_overture_derived_divisions_dir(None, self.tmp_path) is None
        assert resolve_overture_derived_divisions_dir({"global.overture_base_dir": "ov"}, self.tmp_path) is None
        ov_div_dir = self.tmp_path / "ov_lake" / "2026-10-21.0" / "brussels" / "derived" / "divisions"
        ov_cfg = {"global.overture_base_dir": "ov_lake", "ingest_overture_transit.overture_release": "2026-10-21.0", "ingest_overture_transit.overture_source_dataset": "brussels"}
        assert resolve_overture_derived_divisions_dir(ov_cfg, self.tmp_path) is None
        ov_div_dir.mkdir(parents=True, exist_ok=True)
        assert resolve_overture_derived_divisions_dir(ov_cfg, self.tmp_path) == ov_div_dir

        proc_classes: List[Type[BaseProcessor]] = []
        for lf in sorted(Path("core").glob("logic_*.py")):
            mod = importlib.import_module(f"core.{lf.stem}")
            for _, obj in inspect.getmembers(mod, inspect.isclass):
                if obj.__module__ == mod.__name__ and issubclass(obj, BaseProcessor) and obj is not BaseProcessor:
                    proc_classes.append(obj)
        assert len(proc_classes) >= 31, f"[GLOBAL-ARC-31] Expected >= 31 processors, discovered {len(proc_classes)}"
        assert "InfraAuditDropProcessor" in {c.__name__ for c in proc_classes}
        for proc_cls in proc_classes:
            assert proc_cls.get_relation_columns is SchemaIntrospectionMixin.get_relation_columns
            assert proc_cls.resolve_entity_id_expr is SchemaIntrospectionMixin.resolve_entity_id_expr
            assert proc_cls.create_empty_contract_relation is SchemaIntrospectionMixin.create_empty_contract_relation

        tool_classes: List[Type[BaseCLITool]] = []
        for tf in sorted(Path("tools").glob("*.py")):
            if tf.name in ("__init__.py", "base_tool.py"):
                continue
            mod = importlib.import_module(f"tools.{tf.stem}")
            for _, obj in inspect.getmembers(mod, inspect.isclass):
                if obj.__module__ == mod.__name__ and issubclass(obj, BaseCLITool) and obj is not BaseCLITool:
                    tool_classes.append(obj)
        assert len(tool_classes) >= 30, f"[GLOBAL-ARC-31] Expected >= 30 CLI tools, discovered {len(tool_classes)}"
        assert {
            "CapsuleAuditTool",
            "CapsuleWidgetTool",
            "DiscoverSourcesTool",
            "ExportInfraMapsTool",
            "MakeHelpTool",
            "MetricsForecastTool",
            "MigrateRunsLayoutTool",
        }.issubset({c.__name__ for c in tool_classes})
        for tool_cls in tool_classes:
            assert issubclass(tool_cls, BaseCLITool) and len(tool_cls.__mro__) >= 3

        mypy_ini = Path("mypy.ini")
        assert mypy_ini.is_file(), "[GLOBAL-ARC-24] Missing mypy.ini at repository root."
        mypy_txt = mypy_ini.read_text(encoding="utf-8")
        assert "check_untyped_defs = True" in mypy_txt and "strict_optional = True" in mypy_txt
        for internal_pkg in ("config", "core", "executors", "tests", "tools"):
            assert f"[mypy-{internal_pkg}" not in mypy_txt, f"[GLOBAL-ARC-24] Internal package '{internal_pkg}' must not be ignored in mypy.ini."
        qa_txt = Path("tools/check_qa.py").read_text(encoding="utf-8")
        assert '"-m", "mypy", "config", "core", "executors", "tests", "tools", "main.py"' in qa_txt, (
            "[GLOBAL-ARC-24] tools/check_qa.py must invoke mypy on all 6 targets (config, core, executors, tests, tools, main.py)."
        )

        if violations:
            pytest.fail("[GLOBAL-ARC-31] Mixin MRO or orthogonality violation:\n" + "\n".join(violations))
