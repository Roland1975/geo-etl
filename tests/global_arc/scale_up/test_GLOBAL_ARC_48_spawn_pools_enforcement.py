# tests/global_arc/scale_up/test_GLOBAL_ARC_48_spawn_pools_enforcement.py

import ast
import os
from pathlib import Path
from typing import Any, List
from unittest.mock import MagicMock, patch
import pytest

from core.base_mapreduce_processor import BaseMapReduceProcessor
from core.utils.utils_execution import get_thread_valhalla_session, init_polyfill_worker_threads, terminate_spawn_pool_workers
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin
from core.mixins.infra_build_isochrones_res9.mixin_iso_fetcher import IsoFetcherMixin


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

        # [GLOBAL-ARC-48] terminate_spawn_pool_workers unit checks (absent, empty, graceful, stubborn kill)
        assert terminate_spawn_pool_workers(object()) == 0
        assert terminate_spawn_pool_workers(MagicMock(_processes={})) == 0
        p_grace = MagicMock()
        p_grace.is_alive.side_effect = [True, True, False]
        p_stubborn = MagicMock()
        p_stubborn.is_alive.return_value = True
        assert terminate_spawn_pool_workers(MagicMock(_processes={1: p_grace, 2: p_stubborn}), grace_sec=0.0) == 2
        p_grace.terminate.assert_called_once()
        p_grace.kill.assert_not_called()
        p_stubborn.terminate.assert_called_once()
        p_stubborn.kill.assert_called_once()

        # [GLOBAL-ARC-48] run_spawn_process_pool clamp, Fail-Fast, thread caps & terminate-before-shutdown order
        mr_cfg = dict(self.config, **{"global.cpu_max_workers": 4})
        mr_proc = BaseMapReduceProcessor(self.db, config=mr_cfg, load_spatial=False)
        for bad_w in (0, -2, True):
            with pytest.raises(ValueError, match="GLOBAL-ARC-48"):
                mr_proc.run_spawn_process_pool(lambda b, cid: cid, [[1]], max_workers=bad_w)

        events: List[str] = []
        pool_kwargs: List[dict[str, Any]] = []

        class _FakePool:
            def __init__(self, **kw: Any) -> None:
                assert os.environ.get("OPENBLAS_NUM_THREADS") == "1"
                pool_kwargs.append(kw); self._processes = {1: MagicMock()}
            def submit(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
                fut: MagicMock = MagicMock(); fut.result.side_effect = RuntimeError("boom_worker"); return fut
            def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
                events.append(f"shutdown:{wait}:{cancel_futures}")

        def _rec_term(p: Any) -> int:
            events.append("terminate"); return 1

        with patch("concurrent.futures.ProcessPoolExecutor", side_effect=lambda **kw: _FakePool(**kw)), \
                patch("concurrent.futures.as_completed", side_effect=lambda fs: list(fs)), \
                patch("core.mixins.base_mapreduce.mixin_batch_concurrency.terminate_spawn_pool_workers", side_effect=_rec_term):
            with pytest.raises(RuntimeError, match="GLOBAL-ARC-27"):
                mr_proc.run_spawn_process_pool(lambda b, cid: cid, [[1]], max_workers=16)
        assert pool_kwargs[0]["max_workers"] == 4 and pool_kwargs[0]["initializer"] is init_polyfill_worker_threads
        assert events == ["terminate", "shutdown:False:True"]

        # [GLOBAL-ARC-48] [REG-VAL-12] IsoFetcherMixin tuple timeout, polyfill clamp & terminate-before-shutdown
        seen_to: List[Any] = []
        ok_iso = MagicMock(status_code=200)
        ok_iso.json.return_value = {"features": []}

        def _fake_iso_post(u: str, json: Any = None, timeout: Any = None) -> MagicMock:
            seen_to.append(timeout); return ok_iso

        with patch("requests.Session.post", side_effect=_fake_iso_post):
            prof_stub = {"mode": "pedestrian", "costing": "pedestrian", "contours": [5], "denoise": 0.5, "generalize": 10, "costing_options": {}, "date_time_type": 0}
            IsoFetcherMixin._fetch_single_origin_wkb(["http://v1:8002"], (101, 50.8, 4.3), prof_stub, "2026-05-12T08:00", 30, 0)
            IsoFetcherMixin._fetch_single_origin_wkb(["http://v1:8002"], (101, 50.8, 4.3), prof_stub, "2026-05-12T08:00", 3, 0)
        get_thread_valhalla_session(close_all=True)
        assert seen_to == [(5, 30), (3, 3)]

        iso_events: List[str] = []
        iso_pool_kw: List[dict[str, Any]] = []

        class _FakeIsoPolyPool:
            def __init__(self, **kw: Any) -> None: iso_pool_kw.append(kw)
            def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None: iso_events.append(f"shutdown:{wait}:{cancel_futures}")

        class _DummyFetcher(IsoFetcherMixin):
            def build_tile_missing_origins(self, *args: Any, **kwargs: Any) -> dict[str, Any]: raise RuntimeError("boom_iso")

        def _rec_iso_term(p: Any) -> int:
            iso_events.append("terminate"); return 1

        iso_cfg = dict(mr_cfg, **{
            "global.valhalla_isochrone_api_urls": ["http://v1:8002"], "global.valhalla_isochrone_http_workers": 2,
            "global.valhalla_isochrone_polyfill_workers": 32, "global.valhalla_isochrone_timeout_sec": 30,
            "global.valhalla_isochrone_chunk_size": 10, "global.valhalla_isochrone_tile_pipeline": 1,
        })
        c_info = {"cache_layout": "h3_res6_v3", "gtfs_bundle_hash": "abc", "active_partition_kind": "isochrones_shared", "active_partition_hash": "def", "cache_dir": self.tmp_path}
        with patch("core.mixins.infra_build_isochrones_res9.mixin_iso_fetcher.ProcessPoolExecutor", side_effect=lambda **kw: _FakeIsoPolyPool(**kw)), \
                patch("core.mixins.infra_build_isochrones_res9.mixin_iso_fetcher.terminate_spawn_pool_workers", side_effect=_rec_iso_term):
            with pytest.raises(RuntimeError, match="GLOBAL-ARC-27"):
                _DummyFetcher().run_pipelined_isochrone_tiles(
                    iso_cfg, c_info, self.tmp_path, self.tmp_path / "tmp_c", ["861fa4047ffffff"],
                    [{"tier_id": "ped_r9", "mode": "pedestrian", "origin_res": 9, "target_res": 9, "contours": [5]}],
                    ["pedestrian"], {}, {}, None, None, False, True, "2026-05-12T08:00", lambda *a: 0,
                )
        assert iso_pool_kw[0]["max_workers"] == 4
        assert iso_events == ["terminate", "shutdown:False:True"]
