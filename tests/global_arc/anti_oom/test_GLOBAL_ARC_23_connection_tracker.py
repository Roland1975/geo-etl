# tests/global_arc/anti_oom/test_GLOBAL_ARC_23_connection_tracker.py

import ast
from pathlib import Path
from typing import Any
import pytest

from core.base_processor import BaseProcessor
from core.engine import ConnectionTracker, get_duckdb_connection
from executors.base_executor import BaseExecutor
from tests.base_test import BaseGeoETLTest


class TestGlobalArc23ConnectionTracker(BaseGeoETLTest):
    """[GLOBAL-ARC-23] Validates ConnectionTracker, idempotent close/context manager, init rollback and executor audit decoupling."""

    def test_GLOBAL_ARC_23_connection_tracker(self) -> None:
        tracker = ConnectionTracker()
        tracker.active_connections.clear()

        cfg = dict(self.config)
        cfg["engine.mode"] = "memory"
        conn = get_duckdb_connection(cfg, "test_ctx")
        assert "test_ctx" in tracker.active_connections
        conn.close()
        conn.close()  # idempotent close()
        assert "test_ctx" not in tracker.active_connections

        with get_duckdb_connection(cfg, "test_ctx_mgr") as ctx_conn:
            assert "test_ctx_mgr" in tracker.active_connections
            assert ctx_conn.execute("SELECT 1").fetchone() == (1,)
        assert "test_ctx_mgr" not in tracker.active_connections

        spill_root = self.tmp_path / "spill_init_fail"
        disk_cfg = dict(self.config)
        disk_cfg["engine.mode"] = "disk"
        disk_cfg["engine.temp_dir"] = spill_root.as_posix()

        class _ExplodingProcessor(BaseProcessor):
            def __init__(self, conn_arg: Any, **kwargs: Any) -> None:
                raise RuntimeError("[GLOBAL-ARC-23] simulated init crash")

        executor = BaseExecutor(disk_cfg, self.tmp_path / "run_init_fail", "prep_targets_0d_point", {})
        with pytest.raises(RuntimeError, match="simulated init crash"):
            with executor.managed_processor(_ExplodingProcessor, context_id="fail_ctx"):
                pass
        assert "fail_ctx" not in tracker.active_connections
        assert not (spill_root / "fail_ctx").exists()

        c1: Any = get_duckdb_connection(disk_cfg, "dup_disk_ctx")
        c2: Any = get_duckdb_connection(disk_cfg, "dup_disk_ctx")
        assert c1._temp_dir is not None and c2._temp_dir is not None
        assert c1._temp_dir != c2._temp_dir and c1._temp_dir.exists() and c2._temp_dir.exists()
        assert "dup_disk_ctx" in tracker.active_connections
        c1.close()
        assert "dup_disk_ctx" in tracker.active_connections
        assert not c1._temp_dir.exists() and c2._temp_dir.exists()
        c2.close()
        assert "dup_disk_ctx" not in tracker.active_connections
        assert not c2._temp_dir.exists()

        nested_violations = []
        for exec_file in sorted(Path("executors").glob("exec_*.py")):
            tree = ast.parse(exec_file.read_text(encoding="utf-8"), filename=exec_file.as_posix())
            for node in ast.walk(tree):
                if not isinstance(node, ast.With):
                    continue
                is_mp = any(
                    isinstance(item.context_expr, ast.Call)
                    and isinstance(item.context_expr.func, ast.Attribute)
                    and item.context_expr.func.attr == "managed_processor"
                    for item in node.items
                )
                if is_mp:
                    for sub in ast.walk(node):
                        if (
                            isinstance(sub, ast.Call)
                            and isinstance(sub.func, ast.Attribute)
                            and sub.func.attr == "finalize_audits"
                        ):
                            nested_violations.append(f"{exec_file.as_posix()}:{sub.lineno}")
        assert not nested_violations, f"[GLOBAL-ARC-23] finalize_audits nested inside managed_processor: {nested_violations}"

        reg_targets = [Path("main.py")]
        for folder in (Path("core"), Path("executors"), Path("tools")):
            if folder.exists():
                reg_targets.extend(sorted(folder.rglob("*.py")))
        bad_reg = self.tmp_path / "bad_register.py"
        bad_reg.write_text(
            "def f(conn, tbl):\n"
            "    conn.register('v_leak', tbl)\n"
            "    conn.execute('SELECT 1')\n"
            "    conn.unregister('v_leak')\n",
            encoding="utf-8",
        )
        reg_violations: list[str] = []
        neg_violations: list[str] = []
        for py_file in [*reg_targets, bad_reg]:
            rel = py_file.as_posix()
            if rel == "core/engine.py" or not py_file.exists():
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            blocks = []
            for node in ast.walk(tree):
                for attr in ("body", "orelse", "finalbody"):
                    seq = getattr(node, attr, None)
                    if isinstance(seq, list):
                        blocks.append(seq)
            for stmts in blocks:
                for idx, stmt in enumerate(stmts):
                    if not (
                        isinstance(stmt, ast.Expr)
                        and isinstance(stmt.value, ast.Call)
                        and isinstance(stmt.value.func, ast.Attribute)
                        and stmt.value.func.attr == "register"
                        and len(stmt.value.args) >= 2
                    ):
                        continue
                    reg_arg = stmt.value.args[0]
                    reg_name = reg_arg.value if isinstance(reg_arg, ast.Constant) and isinstance(reg_arg.value, str) else None
                    nxt = stmts[idx + 1] if idx + 1 < len(stmts) else None
                    has_finally_unreg = False
                    if isinstance(nxt, ast.Try) and nxt.finalbody:
                        for sub in ast.walk(ast.Module(body=nxt.finalbody, type_ignores=[])):
                            if (
                                isinstance(sub, ast.Call)
                                and isinstance(sub.func, ast.Attribute)
                                and sub.func.attr == "unregister"
                                and sub.args
                            ):
                                u_arg = sub.args[0]
                                u_name = u_arg.value if isinstance(u_arg, ast.Constant) and isinstance(u_arg.value, str) else None
                                if reg_name is None or u_name == reg_name:
                                    has_finally_unreg = True
                                    break
                    if not has_finally_unreg:
                        bucket = neg_violations if py_file == bad_reg else reg_violations
                        bucket.append(f"{rel}:{stmt.lineno}: .register({reg_name!r}) not immediately guarded by try/finally .unregister()")
        assert len(neg_violations) == 1, f"[GLOBAL-ARC-23] Negative AST register guard failed: {neg_violations}"
        assert not reg_violations, "[GLOBAL-ARC-23] Unconfined DuckDB .register() without try/finally .unregister():\n" + "\n".join(reg_violations)