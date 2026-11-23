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

        executor = BaseExecutor(disk_cfg, self.tmp_path / "run_init_fail", "prep_origins_res11", {})
        with pytest.raises(RuntimeError, match="simulated init crash"):
            with executor.managed_processor(_ExplodingProcessor, context_id="fail_ctx"):
                pass
        assert "fail_ctx" not in tracker.active_connections
        assert not (spill_root / "fail_ctx").exists()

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