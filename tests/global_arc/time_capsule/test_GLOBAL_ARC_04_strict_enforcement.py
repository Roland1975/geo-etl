# tests/global_arc/time_capsule/test_GLOBAL_ARC_04_strict_enforcement.py
# VERSION ID: 04

from pathlib import Path
from unittest.mock import patch
import pytest

from main import freeze_run_artifacts
from tests.base_test import BaseGeoETLTest
from tests.global_arc.time_capsule.mixin_time_capsule import TimeCapsuleSuiteMixin


class TestGlobalArc04StrictEnforcement(TimeCapsuleSuiteMixin, BaseGeoETLTest):
    """
    [GLOBAL-ARC-04], [GLOBAL-ARC-25] & [GLOBAL-ARC-35] Validates that 3 YAMLs, consolidated
    run_dir/csv/*_cfg.csv with non-destructive stage overrides, and all HTMLs are frozen.
    """

    def test_GLOBAL_ARC_04_time_capsule_strict_enforcement(self) -> None:
        run_dir = self.make_run_dir("ISO_TEST")
        mock_pipeline, mock_specs, mock_contracts = self.mock_yaml_payloads()

        ssot_csv = Path("config/csv/ingest_overture_transit_cfg.csv")
        assert ssot_csv.exists(), "SSOT config/csv/ingest_overture_transit_cfg.csv must exist."
        original_ssot_text = ssot_csv.read_text(encoding="utf-8")

        self.config["ingest_overture_transit.schemas_cfg_csv"] = ssot_csv.as_posix()
        self.config["ingest_overture_transit.override.transit_route"] = {"hygiene_rule_enum": "NONE"}
        self.config["ingest_overture_transit.override.divisions_division"] = {"enabled": False}

        with patch("main.build_consolidated_yaml", side_effect=[mock_pipeline, mock_specs]):
            with patch("main.ParquetContractValidator._load_yaml", return_value=mock_contracts):
                freeze_run_artifacts(run_dir, self.config, "v1.47")

        yaml_dir = run_dir / "yaml"
        assert (yaml_dir / "pipeline.yaml").exists()
        assert (yaml_dir / "specs.yaml").exists()
        assert (yaml_dir / "parquet_contracts.yaml").exists()

        frozen_csv = run_dir / "csv" / "ingest_overture_transit_cfg.csv"
        assert frozen_csv.exists()
        assert self.config["ingest_overture_transit.schemas_cfg_csv"] == frozen_csv.as_posix()

        frozen_text = frozen_csv.read_text(encoding="utf-8")
        assert "# [BUSINESS RULES & ENUMS DICTIONARY]" in frozen_text
        assert "transit_route,transit,route,GTFS_BASELINE,true,1:N_RAIL_SEG,FORCE_MULTI_CRS84,CLIP_AND_INTERSECTS_TOI,NONE," in frozen_text
        assert "divisions_division,divisions,division,OVERTURE_RAW,false," in frozen_text
        assert ssot_csv.read_text(encoding="utf-8") == original_ssot_text

        audit_txt = (run_dir / "dag_routing_audit.txt").read_text(encoding="utf-8")
        assert "CONSOLIDATED TIME CAPSULE CSV CONFIGS" in audit_txt
        assert "ingest_overture_transit.override.transit_route" in audit_txt

        html_dir = run_dir / "html"
        for expected_html in self.EXPECTED_HTML_FILES:
            assert (html_dir / expected_html).exists(), f"Missing {expected_html} in Time Capsule html/"

        readme_html = (html_dir / "README.html").read_text(encoding="utf-8")
        assert "01_bare_metal_and_dood.html" in readme_html
        assert "<table" in readme_html

        bad_cfg = dict(self.config)
        bad_cfg["ingest_overture_transit.schemas_cfg_csv"] = ssot_csv.as_posix()
        bad_cfg["ingest_overture_transit.override.unknown_schema"] = {"enabled": False}
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*unknown_schema"):
            freeze_run_artifacts(self.make_run_dir("ISO_BAD_ROW"), bad_cfg, "v1.47")

        bad_col_cfg = dict(self.config)
        bad_col_cfg["ingest_overture_transit.schemas_cfg_csv"] = ssot_csv.as_posix()
        bad_col_cfg["ingest_overture_transit.override.transit_route"] = {"non_existent_col": "NONE"}
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*non_existent_col"):
            freeze_run_artifacts(self.make_run_dir("ISO_BAD_COL"), bad_col_cfg, "v1.47")
