# tests/global_arc/test_GLOBAL_ARC_45_50_flat_telemetry.py
# VERSION ID: 04

from pathlib import Path
from tests.base_test import read_code_without_comments


def test_GLOBAL_ARC_41_50_contiguous_z_order_range_partitioning() -> None:
    """
    [GLOBAL-ARC-41] & [GLOBAL-ARC-50] Verifies that smooth_isochrones and compute_metrics
    partition work across contiguous Z-Order ranges of origin_h3_cell (min_orig / max_orig)
    and never partition on parent_h3_cell.
    """
    for fpath in [Path("core/logic_smooth_isochrones.py"), Path("core/logic_compute_metrics.py")]:
        clean_content = read_code_without_comments(fpath)
        assert "origin_h3_cell >=" in clean_content and "origin_h3_cell <=" in clean_content, (
            f"[GLOBAL-ARC-50] {fpath.name} must filter batches using contiguous Z-Order range predicates on origin_h3_cell."
        )
        assert "parent_h3_cell IN" not in clean_content, (
            f"[GLOBAL-ARC-41] {fpath.name} must not partition workers on target cell parent_h3_cell (causes x6-x8 origin duplication)."
        )


def test_GLOBAL_ARC_45_no_unnest_in_isochrone_pipeline() -> None:
    """
    [GLOBAL-ARC-45] Strict Flat Relational Schema & Zero UNNEST on Isochrone pipeline
    (build_isochrones, polyfill_isochrones, smooth_isochrones).
    """
    checked_files = [
        Path("core/sql/build_isochrones_routing.sql"),
        Path("core/logic_build_isochrones.py"),
        Path("core/logic_polyfill_isochrones.py"),
        Path("core/logic_smooth_isochrones.py")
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
        Path("core/logic_build_entity_store.py"),
        Path("core/logic_build_entity_clipped_store.py"),
        Path("core/logic_build_isochrones.py"),
        Path("core/logic_polyfill_isochrones.py"),
        Path("core/logic_smooth_isochrones.py"),
        Path("core/logic_compute_metrics.py")
    ]
    for fpath in checked_files:
        clean_content = read_code_without_comments(fpath)
        assert "import psutil" not in clean_content, (
            f"[GLOBAL-ARC-46] Architectural Violation: 'psutil' import found in {fpath.name}. Use Docker socket telemetry exclusively."
        )