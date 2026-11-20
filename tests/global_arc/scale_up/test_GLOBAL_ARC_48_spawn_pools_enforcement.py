# tests/global_arc/scale_up/test_GLOBAL_ARC_48_spawn_pools_enforcement.py
# VERSION ID: 06

import ast
from pathlib import Path

from core.base_mapreduce_processor import BaseMapReduceProcessor
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc48SpawnPoolsEnforcement(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-42] & [GLOBAL-ARC-48] Dynamic AST & SSOT Concurrency Pool Enforcement[cite: 1]."""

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
        assert "pa.set_cpu_count(1)" in base_content and "pa.set_io_thread_count(1)" in base_content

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

        arc_48_stages = self.get_spec_perimeters("GLOBAL-ARC-48")
        assert len(arc_48_stages) >= 2
        for stage_id in arc_48_stages:
            clean_content = read_code_without_comments(Path(f"core/logic_{stage_id}.py"))
            assert "BaseMapReduceProcessor" in clean_content
            assert "self.run_spawn_process_pool(" in clean_content
            assert "init_worker_connection(" in clean_content
            assert "def _process_chunk" in clean_content and "self._process_chunk" in clean_content

        mr_proc = BaseMapReduceProcessor(self.db, config=self.config, load_spatial=False)
        items = list(range(5000))
        batches, max_w = mr_proc.compute_batches(
            items, is_io_bound=False, use_batch_limit=False, micro_batch_size=4
        )
        assert len(batches) == max_w * 4
        assert batches[0][0] == 0 and batches[1][0] == 1
        assert sum(len(b) for b in batches) == 5000
