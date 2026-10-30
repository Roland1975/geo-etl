# tests/tool/devex_cli/test_TOOL_DEVEX_01_export_validate.py
# VERSION ID: 03

import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.export_validate import export_validate, resolve_validation_run_dir


class TestToolDevex01ExportValidate(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates O(1) streaming, 2d/3d/4d truncation, and filtered export."""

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
        for sub in ("2d", "3d", "4d"):
            (s99 / sub).mkdir(parents=True)
        (s99 / "00_datamart_res8_cube_summary_res9.txt").write_text("CUBE SUMMARY RES 9\n", encoding="utf-8")
        (s99 / "report_compute_metrics.txt").write_text("REPORT COMPUTE METRICS\n", encoding="utf-8")
        (s99 / "report_build_context_store_res10.txt").write_text("REPORT CONTEXT RES 10\n", encoding="utf-8")
        (s99 / "2d" / "places_place_filter_entity_store.txt").write_text("2D PLACES REPORT\n", encoding="utf-8")
        (s99 / "3d" / "places_place_filter_entity_store.txt").write_text("3D PLACES REPORT\n", encoding="utf-8")
        long_4d = "\n".join(f"4D_LINE_{i}" for i in range(1, 12)) + "\n"
        (s99 / "4d" / "places_place_filter_entity_store.txt").write_text(long_4d, encoding="utf-8")

        self.config["global.export_validation_max_lines_subreports"] = 5
        bundle_default = export_validate(None, "", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config)
        default_txt = bundle_default.read_text(encoding="utf-8")
        assert "DAG ROUTING AUDIT HEADER" in default_txt and "EXECUTION LOG HEADER" in default_txt
        assert "SCHEMA STAGE 20" in default_txt and "SCHEMA STAGE 40" in default_txt and "SCHEMA STAGE 51" in default_txt
        assert "CUBE SUMMARY RES 9" in default_txt
        assert "2D PLACES REPORT" in default_txt and "3D PLACES REPORT" in default_txt
        assert "4D_LINE_5" in default_txt and "4D_LINE_6" not in default_txt
        assert "... [TRUNCATED AT 5 LINES (config: export_validation_max_lines_subreports=5)] ..." in default_txt

        self.config["global.export_validation_max_lines_subreports"] = 0
        bundle_unlim = export_validate(None, "", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config)
        assert "4D_LINE_11" in bundle_unlim.read_text(encoding="utf-8")

        bundle_filtered = export_validate(
            latest_run.name, "20,compute_metrics,2d/*", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config
        )
        filtered_txt = bundle_filtered.read_text(encoding="utf-8")
        assert "SCHEMA STAGE 20" in filtered_txt and "SCHEMA STAGE 40" in filtered_txt
        assert "REPORT COMPUTE METRICS" in filtered_txt and "2D PLACES REPORT" in filtered_txt
        assert "SCHEMA STAGE 51" not in filtered_txt and "3D PLACES REPORT" not in filtered_txt

        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            export_validate("ISO_NONEXISTENT", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config)