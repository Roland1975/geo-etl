# tests/global_arc/anti_oom/test_GLOBAL_ARC_23_connection_tracker.py
# VERSION ID: 01

from core.engine import ConnectionTracker, get_duckdb_connection
from tests.base_test import BaseGeoETLTest


class TestGlobalArc23ConnectionTracker(BaseGeoETLTest):
    """[GLOBAL-ARC-23] Validates that the ConnectionTracker singleton registers and unregisters connections."""

    def test_GLOBAL_ARC_23_connection_tracker(self) -> None:
        tracker = ConnectionTracker()
        tracker.active_connections.clear()

        cfg = {
            "engine.mode": "memory",
            "engine.temp_dir": "data/temp_spill",
            "engine.max_memory_per_thread": "4GB",
            "engine.max_memory_global": "4GB",
        }
        conn = get_duckdb_connection(cfg, "test_ctx")
        assert "test_ctx" in tracker.active_connections
        conn.close()
        assert "test_ctx" not in tracker.active_connections