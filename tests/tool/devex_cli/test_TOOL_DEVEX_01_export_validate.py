# tests/tool/devex_cli/test_TOOL_DEVEX_01_export_validate.py
# VERSION ID: 02

import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.export_validate import export_validate, resolve_validation_run_dir


class TestToolDevex01ExportValidate(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates default and filtered validation bundle export."""

    def test_TOOL_DEVEX_01_export_validate_default_and_filtered(self) -> None:
        runs_dir = self.tmp_path / "data" / "runs"
        out_dir = self.tmp_path / "tmp"

        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            resolve_validation_run_dir(None, runs_base_dir=runs_dir)

        old_run = runs_dir / "ISO_20261027T100000_2026-10-21.0_brussels_brussels"
        latest_run = runs_dir / "ISO_20261028T230000_2026-10-21.0_brussels_brussels"
        old_run.mkdir(parents=True)
        latest_run.mkdir(parents=True)

        (latest_run / "dag_routing_audit.txt").write_text("DAG ROUTING AUDIT HEADER\n", encoding="utf-8")
        (latest_run / f"execution_{latest_run.name}.log").write_text("EXECUTION LOG HEADER\n", encoding="utf-8")

        for s_name, label in (
            ("20_build_feature_store", "STAGE 20"),
            ("40_compute_metrics", "STAGE 40"),
            ("51_build_context_store_res10", "STAGE 51"),
        ):
            s_dir = latest_run / s_name
            s_dir.mkdir(parents=True)
            stg_id = s_name.split("_", 1)[1]
            (s_dir / f"audit_schema_{stg_id}.txt").write_text(f"SCHEMA {label}\n", encoding="utf-8")
            (s_dir / f"audit_samples_{stg_id}.txt").write_text(f"SAMPLES {label}\n", encoding="utf-8")

        s99 = latest_run / "99_reduce_res8_reports"
        (s99 / "2d").mkdir(parents=True)
        (s99 / "00_datamart_res8_cube_summary_res9.txt").write_text("CUBE SUMMARY RES 9\n", encoding="utf-8")
        (s99 / "report_compute_metrics.txt").write_text("REPORT COMPUTE METRICS\n", encoding="utf-8")
        (s99 / "report_build_context_store_res10.txt").write_text("REPORT CONTEXT RES 10\n", encoding="utf-8")
        (s99 / "2d" / "places_place_filter_entity_store.txt").write_text("2D PLACES REPORT\n", encoding="utf-8")

        bundle_default = export_validate(None, "", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config)
        default_txt = bundle_default.read_text(encoding="utf-8")
        assert "DAG ROUTING AUDIT HEADER" in default_txt and "EXECUTION LOG HEADER" in default_txt
        assert "SCHEMA STAGE 20" in default_txt and "SCHEMA STAGE 40" in default_txt and "SCHEMA STAGE 51" in default_txt
        assert "CUBE SUMMARY RES 9" in default_txt and "2D PLACES REPORT" not in default_txt

        bundle_filtered = export_validate(
            latest_run.name, "20,compute_metrics,2d/*", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config
        )
        filtered_txt = bundle_filtered.read_text(encoding="utf-8")
        assert "SCHEMA STAGE 20" in filtered_txt and "SCHEMA STAGE 40" in filtered_txt
        assert "REPORT COMPUTE METRICS" in filtered_txt and "2D PLACES REPORT" in filtered_txt
        assert "SCHEMA STAGE 51" not in filtered_txt and "REPORT CONTEXT RES 10" not in filtered_txt

        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            export_validate("ISO_NONEXISTENT", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config)