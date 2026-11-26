# tests/global_arc/scale_up/test_GLOBAL_ARC_48_spawn_pools_enforcement.py

import ast
from pathlib import Path
from unittest.mock import patch

from core.base_mapreduce_processor import BaseMapReduceProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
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

        cfg_cap = dict(self.config)
        cfg_cap["global.cpu_max_workers"] = 2
        cfg_cap["build_entity_store.lpt_waves_per_worker"] = 4
        self.given_table(
            "mock_arc48_blds",
            ParquetContractValidator.get_master_schema_contract([9, 10]),
            [{"id": "'b1'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((4.355 50.815, 4.356 50.815, 4.356 50.816, 4.355 50.816, 4.355 50.815)))')", "theme": "'buildings'", "type": "'building'"}],
        )
        idx_proc = SpatialIndexingProcessor(self.db, toi_bbox=[4.34, 50.80, 4.37, 50.83], h3_resolutions=[9, 10], config=cfg_cap)
        captured_mw = []
        fake_chunks = self.tmp_path / "arc48_chunks"
        fake_chunks.mkdir(parents=True, exist_ok=True)
        fake_pq = self.tmp_path / "arc48_prepped.parquet"
        fake_pq.write_bytes(b"")
        with (
            patch.object(idx_proc, "prepare_batch_spill_parquet", return_value=(fake_pq, fake_chunks, "mock_arc48_blds", [[i] for i in range(8)], 8)),
            patch.object(idx_proc, "run_spawn_process_pool", side_effect=lambda *a, **kw: captured_mw.append(kw.get("max_workers"))),
            patch.object(idx_proc, "create_chunks_view", side_effect=lambda v, *_a, **_kw: self.given_table(v, ParquetContractValidator.get_master_schema_contract([9, 10]), [{"id": "'b1'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((149000 165000, 149020 165000, 149020 165020, 149000 165020, 149000 165000)))')", "theme": "'buildings'", "type": "'building'"}])),
        ):
            idx_proc.process_feature("mock_arc48_blds", "out_arc48_blds", "buildings", "building", stream_view=True)
        assert captured_mw == [2], f"[GLOBAL-ARC-48] Expected max_workers bounded to cpu_max_workers=2, got {captured_mw}"

        self.given_table(
            "mock_arc48_places",
            ParquetContractValidator.get_master_schema_contract([9, 10]),
            [{"id": "'p1'", "geometry": "ST_GeomFromText('MULTIPOINT((4.355 50.815))')", "theme": "'places'", "type": "'place'"}],
        )
        with (
            patch.object(idx_proc, "prepare_batch_spill_parquet", side_effect=AssertionError("POINT fast-path must not spill")),
            patch.object(idx_proc, "run_spawn_process_pool", side_effect=AssertionError("POINT fast-path must not spawn")),
        ):
            idx_proc.process_feature("mock_arc48_places", "out_arc48_places", "places", "place", stream_view=False)
        self.assert_count("out_arc48_places", 1)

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
