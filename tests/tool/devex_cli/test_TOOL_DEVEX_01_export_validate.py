# tests/tool/devex_cli/test_TOOL_DEVEX_01_export_validate.py

import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.export_validate import export_validate, resolve_validation_run_dir


class TestToolDevex01ExportValidate(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates O(1) streaming, direct ASCII reports, and filtered export."""

    def test_TOOL_DEVEX_01_export_validate_default_and_filtered(self) -> None:
        runs_dir = self.tmp_path / "data" / "runs"
        out_dir = self.tmp_path / "tmp"

        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            resolve_validation_run_dir(None, runs_base_dir=runs_dir)

        old_run = runs_dir / "ISO_20261027T100000_2026-10-21.0_brussels_brussels"
        latest_run = runs_dir / "ISO_20261028T230000_2026-10-21.0_brussels_brussels"
        old_run.mkdir(parents=True)
        latest_run.mkdir(parents=True)

        (old_run / f"execution_{old_run.name}.log").write_text("LEGACY EXECUTION LOG HEADER\n", encoding="utf-8")
        (latest_run / "dag_routing_audit.txt").write_text("DAG ROUTING AUDIT HEADER\n", encoding="utf-8")
        (latest_run / f"execution_{latest_run.name}.txt").write_text("EXECUTION SUMMARY TXT HEADER\n", encoding="utf-8")

        for s_name, label in (
            ("18_build_road_magnets_res12", "STAGE 18"),
            ("35_compute_tt_matrix_res12", "STAGE 35"),
            ("52_build_wide_feature_table_res12", "STAGE 52"),
        ):
            s_dir = latest_run / s_name
            s_dir.mkdir(parents=True)
            stg_id = s_name.split("_", 1)[1]
            (s_dir / f"audit_schema_{stg_id}.txt").write_text(f"SCHEMA {label}\n", encoding="utf-8")
            (s_dir / f"audit_samples_{stg_id}.txt").write_text(f"SAMPLES {label}\n", encoding="utf-8")

        rep_dir = latest_run / "18_build_road_magnets_res12" / "reports"
        sub_2d_dir = rep_dir / "2d"
        sub_2d_dir.mkdir(parents=True)
        (rep_dir / "01_report_tuples_subtype_class.txt").write_text("REPORT 01 TUPLES\n", encoding="utf-8")
        (rep_dir / "02_report_magnet_distributions_and_empty_shells.txt").write_text("REPORT 02 DIST\n", encoding="utf-8")
        (sub_2d_dir / "sub_2d_matrix.txt").write_text("L1\nL2\nL3\nL4\nL5\n", encoding="utf-8")
        self.config["global.export_validation_max_lines_subreports"] = 2

        bundle_default = export_validate(None, "", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config)
        default_txt = bundle_default.read_text(encoding="utf-8")
        assert "DAG ROUTING AUDIT HEADER" in default_txt and "EXECUTION SUMMARY TXT HEADER" in default_txt
        assert "SCHEMA STAGE 18" in default_txt and "SCHEMA STAGE 35" in default_txt and "SCHEMA STAGE 52" in default_txt
        assert "REPORT 01 TUPLES" in default_txt and "REPORT 02 DIST" in default_txt
        assert "reports/2d/sub_2d_matrix.txt" in default_txt and "TRUNCATED AT 2 LINES" in default_txt and "L5" not in default_txt

        bundle_legacy = export_validate(old_run.name, "", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config)
        assert "LEGACY EXECUTION LOG HEADER" in bundle_legacy.read_text(encoding="utf-8")

        bundle_filtered = export_validate(
            latest_run.name, "18,compute_tt_matrix_res12", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config
        )
        filtered_txt = bundle_filtered.read_text(encoding="utf-8")
        assert "SCHEMA STAGE 18" in filtered_txt and "SCHEMA STAGE 35" in filtered_txt
        assert "REPORT 01 TUPLES" in filtered_txt and "TRUNCATED AT 2 LINES" in filtered_txt
        assert "SCHEMA STAGE 52" not in filtered_txt

        bundle_glob = export_validate(
            latest_run.name, "*02_report*", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config
        )
        glob_txt = bundle_glob.read_text(encoding="utf-8")
        assert "REPORT 02 DIST" in glob_txt and "REPORT 01 TUPLES" not in glob_txt

        infra_run = runs_dir / "INFRA_20261101T120000_2026-09-09_20261002_brussels"
        infra_run.mkdir(parents=True)
        assert resolve_validation_run_dir(None, runs_base_dir=runs_dir, dag_name="infra", config=self.config) == infra_run
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\]"):
            resolve_validation_run_dir(latest_run.name, runs_base_dir=runs_dir, dag_name="invalid_dag", config=self.config)

        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
            export_validate("ISO_NONEXISTENT", runs_base_dir=runs_dir, out_dir=out_dir, config=self.config)

        bad_cfg = dict(self.config)
        bad_cfg["global.export_validation_max_lines_subreports"] = -1
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-01\]"):
            export_validate(latest_run.name, "", runs_base_dir=runs_dir, out_dir=out_dir, config=bad_cfg)
