# tests/global_arc/scale_up/test_GLOBAL_ARC_46_no_psutil_telemetry.py
# VERSION ID: 05

from pathlib import Path

from core.telemetry_docker import format_dual_docker_telemetry, reset_docker_peaks
from core.utils.utils_execution import heartbeat_monitor
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc46NoPsutilTelemetry(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-46] Real-Time Docker Socket Telemetry, Peak RAM/CPU Tracking & Heartbeat."""

    def test_GLOBAL_ARC_46_no_psutil_in_telemetry(self) -> None:
        checked_files = [
            Path("core/utils/utils_execution.py"),
            Path("core/utils/utils_dag_routing.py"),
            Path("main.py"),
            Path("core/base_processor.py"),
            Path("core/logic_build_entity_store.py"),
            Path("core/logic_build_entity_clipped_store.py"),
            Path("core/logic_build_super_magnet_store.py"),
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
        assert "(peak:" in telemetry_str and "geo-etl:" in telemetry_str and "valhalla:" in telemetry_str
        with heartbeat_monitor("unit_test_stage", "test_ctx", interval_sec=60.0):
            pass
