# tests/tool/test_TOOL_DEVEX_01_export_validate.py
# VERSION ID: 01

from pathlib import Path
import pytest

from tests.conftest import get_mock_config
from tools.export_validate import export_validate, resolve_validation_run_dir


def test_TOOL_DEVEX_01_export_validate_default_and_filtered(tmp_path: Path) -> None:
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates `tools/export_validate.py`:
    1. Fails fast with FileNotFoundError when no ISO_* run directory exists or an unknown run is specified.
    2. Automatically resolves the latest ISO_* run when `run` is omitted.
    3. Default mode (`incl=""`) embeds dag_routing_audit.txt, execution_*.log, all */audit_schema_*.txt,
       */audit_samples_*.txt, 00_datamart_res8_cube_summary_res*.txt, and root report_*.txt while
       excluding 2d/, 3d/, 4d/ subdirectories.
    4. Filtered mode (`incl="20,40,2d/*"`) surgically embeds only requested stages/globs while keeping
       dag_routing_audit.txt and execution_*.log at the top.
    """
    runs_dir = tmp_path / "data" / "runs"
    out_dir = tmp_path / "tmp"
    cfg = get_mock_config()

    with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
        resolve_validation_run_dir(None, runs_base_dir=runs_dir)

    old_run = runs_dir / "ISO_20261027T100000_2026-10-21.0_brussels_brussels"
    latest_run = runs_dir / "ISO_20261028T230000_2026-10-21.0_brussels_brussels"
    old_run.mkdir(parents=True)
    latest_run.mkdir(parents=True)

    (latest_run / "dag_routing_audit.txt").write_text("DAG ROUTING AUDIT HEADER\n", encoding="utf-8")
    (latest_run / f"execution_{latest_run.name}.log").write_text("EXECUTION LOG HEADER\n", encoding="utf-8")

    s20 = latest_run / "20_build_feature_store"
    s20.mkdir(parents=True)
    (s20 / "audit_schema_build_feature_store.txt").write_text("SCHEMA STAGE 20\n", encoding="utf-8")
    (s20 / "audit_samples_build_feature_store.txt").write_text("SAMPLES STAGE 20\n", encoding="utf-8")

    s40 = latest_run / "40_compute_metrics"
    s40.mkdir(parents=True)
    (s40 / "audit_schema_compute_metrics.txt").write_text("SCHEMA STAGE 40\n", encoding="utf-8")
    (s40 / "audit_samples_compute_metrics.txt").write_text("SAMPLES STAGE 40\n", encoding="utf-8")

    s51 = latest_run / "51_build_context_store_res10"
    s51.mkdir(parents=True)
    (s51 / "audit_schema_build_context_store_res10.txt").write_text("SCHEMA STAGE 51\n", encoding="utf-8")

    s99 = latest_run / "99_reduce_res8_reports"
    (s99 / "2d").mkdir(parents=True)
    (s99 / "00_datamart_res8_cube_summary_res9.txt").write_text("CUBE SUMMARY RES 9\n", encoding="utf-8")
    (s99 / "report_compute_metrics.txt").write_text("REPORT COMPUTE METRICS\n", encoding="utf-8")
    (s99 / "report_build_context_store_res10.txt").write_text("REPORT CONTEXT RES 10\n", encoding="utf-8")
    (s99 / "2d" / "places_place_filter_entity_store.txt").write_text("2D PLACES REPORT\n", encoding="utf-8")

    bundle_default = export_validate(
        run_override=None,
        incl_str="",
        runs_base_dir=runs_dir,
        out_dir=out_dir,
        config=cfg
    )
    assert bundle_default == out_dir / f"validation_{latest_run.name}.txt"
    default_txt = bundle_default.read_text(encoding="utf-8")

    assert "DAG ROUTING AUDIT HEADER" in default_txt
    assert "EXECUTION LOG HEADER" in default_txt
    assert "SCHEMA STAGE 20" in default_txt
    assert "SCHEMA STAGE 40" in default_txt
    assert "SCHEMA STAGE 51" in default_txt
    assert "CUBE SUMMARY RES 9" in default_txt
    assert "REPORT COMPUTE METRICS" in default_txt
    assert "2D PLACES REPORT" not in default_txt, "2d/ sub-reports must be excluded by default."

    bundle_filtered = export_validate(
        run_override=latest_run.name,
        incl_str="20,compute_metrics,2d/*",
        runs_base_dir=runs_dir,
        out_dir=out_dir,
        config=cfg
    )
    filtered_txt = bundle_filtered.read_text(encoding="utf-8")

    assert "DAG ROUTING AUDIT HEADER" in filtered_txt
    assert "EXECUTION LOG HEADER" in filtered_txt
    assert "SCHEMA STAGE 20" in filtered_txt
    assert "SCHEMA STAGE 40" in filtered_txt
    assert "REPORT COMPUTE METRICS" in filtered_txt
    assert "2D PLACES REPORT" in filtered_txt
    assert "SCHEMA STAGE 51" not in filtered_txt
    assert "REPORT CONTEXT RES 10" not in filtered_txt

    with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
        export_validate(run_override="ISO_NONEXISTENT", runs_base_dir=runs_dir, out_dir=out_dir, config=cfg)