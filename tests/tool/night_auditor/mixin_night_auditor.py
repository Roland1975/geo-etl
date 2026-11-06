# tests/tool/night_auditor/mixin_night_auditor.py
# VERSION ID: 04

from pathlib import Path
from typing import Tuple

from config.settings import CONFIG
from core.utils.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest


class NightAuditorSuiteMixin(BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-4] Shared fixtures for Headless Night Auditor and Night Inbox tests."""

    def setup_mock_run_for_night_audit(self, run_name: str = "ISO_20261016T220000") -> Tuple[Path, Path]:
        runs_dir = self.tmp_path / "data" / "runs"
        latest_run = runs_dir / run_name
        latest_run.mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "meta_prompt.yaml").write_text("# meta_prompt\n", encoding="utf-8")
        (latest_run / "dag_routing_audit.txt").write_text("ACTIVE DAG AUDIT\n", encoding="utf-8")
        (latest_run / f"execution_{latest_run.name}.log").write_text(
            "INFO | 📊 [ctx] stage | geo-etl: 12.0% CPU\n", encoding="utf-8"
        )

        s_sem = get_stage_run_dir(CONFIG, latest_run, "ingest_overture_transit")
        s_sem.mkdir(parents=True, exist_ok=True)
        (s_sem / "audit_ingest_overture_transit.yaml").write_text("places_place:\n  total_rows: 42\n", encoding="utf-8")

        s_mag = get_stage_run_dir(CONFIG, latest_run, "build_super_magnet_store")
        (s_mag / "reports").mkdir(parents=True, exist_ok=True)
        (s_mag / "reports" / "01_report_tuples_subtype_class.txt").write_text("REPORT 01 TUPLES\n", encoding="utf-8")

        s_spat = get_stage_run_dir(CONFIG, latest_run, "compute_tt_matrix_res12")
        s_spat.mkdir(parents=True, exist_ok=True)
        (s_spat / "audit_compute_tt_matrix_res12.yaml").write_text("matrix: []\n", encoding="utf-8")
        (s_spat / "audit_schema_compute_tt_matrix_res12.txt").write_text("=== GEO ETL AUDIT REPORT ===\n", encoding="utf-8")
        (s_spat / "audit_samples_compute_tt_matrix_res12.txt").write_text("=== GEO ETL SAMPLES REPORT ===\n", encoding="utf-8")
        return runs_dir, latest_run
