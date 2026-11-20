# tests/global_arc/scale_up/test_GLOBAL_ARC_42_asymmetric_worker_ram.py
# VERSION ID: 02

from core.engine import get_duckdb_connection
from core.utils.utils_execution import get_thread_valhalla_session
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