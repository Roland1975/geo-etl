# tests/global_arc/scale_up/test_GLOBAL_ARC_42_asymmetric_worker_ram.py

from unittest.mock import MagicMock, patch

from core.engine import get_duckdb_connection
from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.utils.utils_execution import call_valhalla_matrix_batch, get_thread_valhalla_session
from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc42AsymmetricWorkerRam(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-42] & [GLOBAL-ARC-23] Validates asymmetric RAM/thread PRAGMAs, spill cleanup, and HTTP session closure."""

    def test_GLOBAL_ARC_42_asymmetric_worker_ram_and_threads(self) -> None:
        self.config["engine.mode"] = "disk"
        self.config["engine.temp_dir"] = (self.tmp_path / "spill").as_posix()
        self.config["global.cpu_max_workers"] = 28
        self.config["engine.max_memory_per_thread"] = "12GB"
        self.config["engine.max_memory_global"] = "64GB"

        conn_worker = get_duckdb_connection(self.config, context_id="polyfill_worker_0")
        worker_spill_dir = self.tmp_path / "spill" / "polyfill_worker_0"
        assert worker_spill_dir.exists()

        threads_w = conn_worker.execute("SELECT current_setting('threads')").fetchone()
        mem_w = conn_worker.execute("SELECT current_setting('memory_limit')").fetchone()
        assert threads_w is not None and int(threads_w[0]) == 1
        assert mem_w is not None and any(tok in str(mem_w[0]) for tok in ("1.8", "1.9", "2.0", "1907", "2000", "2048"))

        conn_worker.close()
        assert not worker_spill_dir.exists()

        conn_master = get_duckdb_connection(self.config, context_id="exec_polyfill_master")
        threads_m = conn_master.execute("SELECT current_setting('threads')").fetchone()
        assert threads_m is not None and int(threads_m[0]) == 28
        conn_master.close()

        s1 = get_thread_valhalla_session(pool_size=4)
        assert getattr(s1, "_closed", False) is False
        get_thread_valhalla_session(close_all=True)
        assert getattr(s1, "_closed", False) is True
        s2 = get_thread_valhalla_session(pool_size=4)
        assert s2 is not s1 and getattr(s2, "_closed", False) is False
        get_thread_valhalla_session(close_all=True)

        sub_cfg = dict(self.config)
        sub_cfg["engine.max_memory_global"] = "4GB"
        sub_cfg["engine.max_memory_per_thread"] = "2GB"
        sub_cfg["global.cpu_max_workers"] = 8
        with get_duckdb_connection(sub_cfg, context_id="sub1gb_worker_0") as conn_sub:
            mem_sub = conn_sub.execute("SELECT current_setting('memory_limit')").fetchone()
            assert mem_sub is not None and "MiB" in str(mem_sub[0])
            assert float(str(mem_sub[0]).split()[0]) <= 512.1

        bad_json_resp = MagicMock(status_code=200)
        bad_json_resp.json.side_effect = ValueError("corrupted json")
        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {"sources_to_targets": [[{"to_index": 0, "time": 42, "distance": 0.5}]]}
        seen_calls = []

        def _fake_mat_post(url: str, json: object = None, timeout: object = None) -> MagicMock:
            seen_calls.append((url, timeout))
            return bad_json_resp if len(seen_calls) == 1 else ok_resp

        with patch("requests.Session.post", side_effect=_fake_mat_post):
            rows = call_valhalla_matrix_batch(
                [" http://v1:8002/ ", "http://v2:8002/"], "pedestrian",
                [(1001, 4.35, 50.81)], [(1002, 4.36, 50.82)], 12, 10, 10,
            )
        get_thread_valhalla_session(close_all=True)
        assert rows == [(1001, 1002, "pedestrian", 42, 500)]
        assert seen_calls == [
            ("http://v1:8002/sources_to_targets", (5, 12)),
            ("http://v2:8002/sources_to_targets", (5, 12)),
        ]

        bad_probe_resp = MagicMock(status_code=200)
        bad_probe_resp.json.side_effect = ValueError("bad probe json")
        with patch("requests.Session.post", return_value=bad_probe_resp), \
                patch("core.logic_probe_regional_macro_routes.logger.warning") as mock_warn:
            probe_res = ProbeRegionalMacroRoutesProcessor._probe_single_parent_route(
                [" http://v1:8002/ ", "http://v2:8002/"], "2026-05-12T08:00",
                (9001, 4.35, 50.81), 50.84, 4.36, 10, 8.0, 500,
            )
        get_thread_valhalla_session(close_all=True)
        assert probe_res is None
        assert any("exhausted all 2 instance(s)" in str(c.args[0]) for c in mock_warn.call_args_list)