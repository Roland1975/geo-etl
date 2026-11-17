# tests/global_arc/scale_up/test_GLOBAL_ARC_46_no_psutil_telemetry.py
# VERSION ID: 07

from pathlib import Path

from core.telemetry_docker import format_dual_docker_telemetry, reset_docker_peaks
from core.utils.utils_execution import ProgressTracker, heartbeat_monitor
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc46NoPsutilTelemetry(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-46] Real-Time Docker Socket Telemetry, Sliding-Window Cores, ProgressTracker & 5s Heartbeat."""

    def test_GLOBAL_ARC_46_no_psutil_in_telemetry(self) -> None:
        checked_files = [
            Path("core/utils/utils_execution.py"),
            Path("core/utils/utils_dag_routing.py"),
            Path("main.py"),
            Path("core/base_processor.py"),
            Path("core/logic_build_entity_store.py"),
            Path("core/logic_build_entity_clipped_store.py"),
            Path("core/logic_snap_facade_entities_res12.py"),
            Path("core/logic_compute_local_nuisances_res12.py"),
            Path("core/logic_build_daas_index_res12.py"),
            Path("core/logic_compute_tt_matrix_res12.py"),
            Path("core/logic_build_wide_feature_table_res12.py"),
        ]
        for fpath in checked_files:
            clean_content = read_code_without_comments(fpath)
            assert "import psutil" not in clean_content, (
                f"[GLOBAL-ARC-46] Architectural Violation: 'psutil' import found in {fpath.name}."
            )

        reset_docker_peaks()
        telemetry_str = format_dual_docker_telemetry()
        assert "c, peak:" in telemetry_str and "geo-etl:" in telemetry_str and "valhalla:" in telemetry_str

        tracker = ProgressTracker(total=6, in_flight=2, unit="blk")
        tracker.step(3)
        prog_str = tracker.format_progress()
        assert "Done: 3/6 (50.0%)" in prog_str and "In-flight: 2" in prog_str and "ETA:" in prog_str

        dc_txt = Path("docker-compose.yml").read_text(encoding="utf-8")
        assert "MALLOC_ARENA_MAX=2" in dc_txt and "GLIBC_TUNABLES=" in dc_txt

        with heartbeat_monitor("unit_test_stage", "test_ctx", interval_sec=60.0, tracker=tracker):
            pass
