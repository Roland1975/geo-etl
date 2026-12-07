# tests/global_arc/scale_up/test_GLOBAL_ARC_48_spawn_pools_enforcement.py

import ast
from pathlib import Path

from core.base_mapreduce_processor import BaseMapReduceProcessor
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc48SpawnPoolsEnforcement(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-42] & [GLOBAL-ARC-48] Dynamic AST & SSOT Concurrency Pool Enforcement."""

    def test_GLOBAL_ARC_42_and_48_concurrency_executors_enforcement(self) -> None:
        base_content = "\n".join(
            read_code_without_comments(Path(p))
            for p in (
                "core/base_processor.py",
                "core/base_mapreduce_processor.py",
                "core/mixins/base_mapreduce/mixin_batch_concurrency.py",
                "core/mixins/base_mapreduce/mixin_thread_concurrency.py",
            )
        )
        assert "concurrent.futures.ThreadPoolExecutor" in base_content
        assert "concurrent.futures.ProcessPoolExecutor" in base_content
        assert 'multiprocessing.get_context("spawn")' in base_content
        worker_init_content = read_code_without_comments(
            Path("core/utils/execution/exec_valhalla_habitable_index.py")
        )
        assert "def init_polyfill_worker_threads" in worker_init_content
        assert "pa.set_cpu_count(1)" in worker_init_content and "pa.set_io_thread_count(1)" in worker_init_content

        for logic_file in sorted(Path("core").glob("logic_*.py")):
            tree = ast.parse(logic_file.read_text(encoding="utf-8"), filename=logic_file.as_posix())
            is_mr = any(
                isinstance(n, ast.ClassDef)
                and any(isinstance(b, ast.Name) and b.id == "BaseMapReduceProcessor" for b in n.bases)
                for n in ast.walk(tree)
            )
            if is_mr:
                stage_id = logic_file.stem.replace("logic_", "", 1)
                exec_file = Path(f"executors/exec_{stage_id}.py")
                combined = read_code_without_comments(logic_file) + (
                    "\n" + read_code_without_comments(exec_file) if exec_file.exists() else ""
                )
                assert any(c in combined for c in ("run_spawn_process_pool(", "run_thread_pool("))

        mr_proc = BaseMapReduceProcessor(self.db, config=self.config, load_spatial=False)
        items = list(range(5000))
        batches, max_w = mr_proc.compute_batches(
            items, is_io_bound=False, use_batch_limit=False, micro_batch_size=4
        )
        assert len(batches) == max_w * 4
        assert batches[0][0] == 0 and batches[1][0] == 1
        assert sum(len(b) for b in batches) == 5000

        pool_targets = [Path("main.py")]
        for folder in (Path("config"), Path("core"), Path("executors"), Path("tools")):
            if folder.exists():
                pool_targets.extend(sorted(folder.rglob("*.py")))
        bad_pool = self.tmp_path / "bad_pool.py"
        bad_pool.write_text(
            "from concurrent.futures import ProcessPoolExecutor\n"
            "import multiprocessing\n"
            "def f():\n"
            "    ProcessPoolExecutor(max_workers=2)\n"
            "    ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context('fork'))\n",
            encoding="utf-8",
        )
        pool_violations: list[str] = []
        neg_pool_violations: list[str] = []
        total_pools = 0
        for py_file in [*pool_targets, bad_pool]:
            if not py_file.exists():
                continue
            rel = py_file.as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            spawn_vars = {
                t.id
                for n in ast.walk(tree)
                if isinstance(n, ast.Assign)
                and isinstance(n.value, ast.Call)
                and isinstance(n.value.func, ast.Attribute)
                and n.value.func.attr == "get_context"
                and n.value.args
                and isinstance(n.value.args[0], ast.Constant)
                and n.value.args[0].value == "spawn"
                for t in n.targets
                if isinstance(t, ast.Name)
            }
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func.attr if isinstance(node.func, ast.Attribute) else (node.func.id if isinstance(node.func, ast.Name) else "")
                if fn != "ProcessPoolExecutor":
                    continue
                if py_file != bad_pool:
                    total_pools += 1
                mp_kw = next((kw.value for kw in node.keywords if kw.arg == "mp_context"), None)
                is_spawn = (
                    (isinstance(mp_kw, ast.Name) and mp_kw.id in spawn_vars)
                    or (
                        isinstance(mp_kw, ast.Call)
                        and isinstance(mp_kw.func, ast.Attribute)
                        and mp_kw.func.attr == "get_context"
                        and bool(mp_kw.args)
                        and isinstance(mp_kw.args[0], ast.Constant)
                        and mp_kw.args[0].value == "spawn"
                    )
                )
                if not is_spawn:
                    bucket = neg_pool_violations if py_file == bad_pool else pool_violations
                    bucket.append(f"{rel}:{node.lineno}: ProcessPoolExecutor without mp_context='spawn'")
        assert total_pools >= 2, f"[GLOBAL-ARC-48] Expected >= 2 ProcessPoolExecutor calls, got {total_pools}"
        assert len(neg_pool_violations) == 2, f"[GLOBAL-ARC-48] Negative ProcessPoolExecutor guard failed: {neg_pool_violations}"
        assert not pool_violations, "[GLOBAL-ARC-48] Unsafe ProcessPoolExecutor without spawn:\n" + "\n".join(pool_violations)
