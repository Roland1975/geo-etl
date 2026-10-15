# tests/global_arc/test_GLOBAL_ARC_45_50_flat_telemetry.py
# VERSION ID: 01

from pathlib import Path
from tests.base_test import read_code_without_comments


def test_GLOBAL_ARC_41_50_contiguous_z_order_range_partitioning() -> None:
    """
    [GLOBAL-ARC-41] & [GLOBAL-ARC-50] Verifies that Alias 27 (Hull Smoothing) and Alias 30 (Metrics Map)
    partition work across contiguous Z-Order ranges of origin_h3_res10 (min_orig / max_orig)
    and never partition on parent_h3_res9.
    """
    for fpath in [Path("core/logic_27_smooth_isochrones.py"), Path("core/logic_30_compute_metrics.py")]:
        clean_content = read_code_without_comments(fpath)
        assert "origin_h3_res10 >=" in clean_content and "origin_h3_res10 <=" in clean_content, (
            f"[GLOBAL-ARC-50] {fpath.name} must filter batches using contiguous Z-Order range predicates on origin_h3_res10."
        )
        assert "parent_h3_res9 IN" not in clean_content, (
            f"[GLOBAL-ARC-41] {fpath.name} must not partition workers on target cell parent_h3_res9 (causes x6-x8 origin duplication)."
        )


def test_GLOBAL_ARC_45_no_unnest_in_isochrone_pipeline() -> None:
    """
    [GLOBAL-ARC-45] Strict Flat Relational Schema & Zero UNNEST on Isochrone pipeline (Aliases 25, 26, 27, 40).
    """
    checked_files = [
        Path("core/sql/step4_routing.sql"),
        Path("core/logic_25_build_isochrones.py"),
        Path("core/logic_26_polyfill_isochrones.py"),
        Path("core/logic_27_smooth_isochrones.py"),
        Path("core/logic_40_qa_hub.py")
    ]
    for fpath in checked_files:
        clean_content = read_code_without_comments(fpath, strip_sql_comments=True)
        assert "unnest(" not in clean_content.lower(), (
            f"[GLOBAL-ARC-45] Architectural Violation: Forbidden 'UNNEST' found in {fpath.name}."
        )


def test_GLOBAL_ARC_46_no_psutil_in_telemetry() -> None:
    """
    [GLOBAL-ARC-46] Real-Time Docker Socket Telemetry (Zero psutil).
    """
    checked_files = [
        Path("steps/utils_execution.py"),
        Path("core/utils_execution.py"),
        Path("main.py"),
        Path("core/base_processor.py"),
        Path("core/logic_10_build_entity_store.py"),
        Path("core/logic_25_build_isochrones.py"),
        Path("core/logic_26_polyfill_isochrones.py"),
        Path("core/logic_27_smooth_isochrones.py"),
        Path("core/logic_30_compute_metrics.py")
    ]
    for fpath in checked_files:
        clean_content = read_code_without_comments(fpath)
        assert "import psutil" not in clean_content, (
            f"[GLOBAL-ARC-46] Architectural Violation: 'psutil' import found in {fpath.name}. Use Docker socket telemetry exclusively."
        )