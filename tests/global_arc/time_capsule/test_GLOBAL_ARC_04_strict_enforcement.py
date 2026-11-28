# tests/global_arc/time_capsule/test_GLOBAL_ARC_04_strict_enforcement.py

from pathlib import Path
import re
from unittest.mock import patch
import pytest
import yaml

from core.utils.dag.dag_registry import resolve_stage_dag
from main import freeze_run_artifacts, get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tests.global_arc.time_capsule.mixin_time_capsule import TimeCapsuleSuiteMixin
from tools.generate_docs import generate_html_docs


class TestGlobalArc04StrictEnforcement(TimeCapsuleSuiteMixin, BaseGeoETLTest):
    """
    [GLOBAL-ARC-4], [GLOBAL-ARC-25], [GLOBAL-ARC-35] & [GLOBAL-ARC-52] Validates that 3 YAMLs,
    consolidated run_dir/csv/*_cfg.csv with non-destructive stage overrides, Multi-DAG HTML grouping
    (ISO_* and INFRA_*), and all HTMLs/MDs are frozen.
    """

    def test_GLOBAL_ARC_04_time_capsule_strict_enforcement(self) -> None:
        run_dir = self.make_run_dir("ISO_TEST")
        latest_ver = get_latest_doc_version()
        mock_pipeline, mock_specs, mock_contracts = self.mock_yaml_payloads()

        ssot_csv = Path("config/csv/ingest_overture_transit_cfg.csv")
        assert ssot_csv.exists(), "SSOT config/csv/ingest_overture_transit_cfg.csv must exist."
        original_ssot_text = ssot_csv.read_text(encoding="utf-8")

        self.config["ingest_overture_transit.ingest_overture_transit_cfg_csv"] = ssot_csv.as_posix()
        self.config["ingest_overture_transit.override.transit_route"] = {"hygiene_rule_enum": "NONE"}
        self.config["ingest_overture_transit.override.divisions_division"] = {"enabled": False}
        self.config["global.pct_format_sample"] = "%Y-%m-%d %H:%M"

        with patch("main.build_consolidated_yaml", side_effect=[mock_pipeline, mock_specs]):
            with patch("main.ParquetContractValidator._load_yaml", return_value=mock_contracts):
                freeze_run_artifacts(run_dir, self.config, latest_ver)
        assert "%Y-%m-%d %H:%M" in (run_dir / "settings.ini").read_text(encoding="utf-8")

        yaml_dir = run_dir / "yaml"
        assert (yaml_dir / "pipeline.yaml").exists()
        assert (yaml_dir / "specs.yaml").exists()
        assert (yaml_dir / "parquet_contracts.yaml").exists()

        frozen_csv = run_dir / "csv" / "ingest_overture_transit_cfg.csv"
        assert frozen_csv.exists()
        assert self.config["ingest_overture_transit.ingest_overture_transit_cfg_csv"] == frozen_csv.as_posix()

        frozen_text = frozen_csv.read_text(encoding="utf-8")
        assert "# [BUSINESS RULES & ENUMS DICTIONARY]" in frozen_text
        assert "transit_route,transit,route,GTFS_BASELINE,true,1:N_RAIL_SEG,FORCE_MULTI_CRS84,CLIP_AND_INTERSECTS_TOI,NONE," in frozen_text
        assert "divisions_division,divisions,division,OVERTURE_RAW,false," in frozen_text
        assert ssot_csv.read_text(encoding="utf-8") == original_ssot_text

        audit_txt = (run_dir / "dag_routing_audit.txt").read_text(encoding="utf-8")
        assert "CONSOLIDATED TIME CAPSULE CSV CONFIGS" in audit_txt
        assert "ingest_overture_transit.override.transit_route" in audit_txt

        guide_files = sorted(Path("docs/guides").glob("*.md"))
        assert 7 <= len(guide_files) <= 26, f"Expected between 7 and 26 guides, found {len(guide_files)}"
        assert [int(g.name[:2]) for g in guide_files] == list(range(1, len(guide_files) + 1))

        html_dir = run_dir / "html"
        for expected_html in self.EXPECTED_HTML_FILES:
            assert (html_dir / expected_html).exists(), f"Missing {expected_html} in Time Capsule html/"
        for g in guide_files:
            assert re.match(r"^(0[1-9]|1[0-9]|2[0-6])_[a-z0-9_]+\.md$", g.name), f"Invalid guide name: {g.name}"
            assert (html_dir / f"{g.stem}.html").exists(), f"Missing HTML for {g.name}"
            assert (run_dir / "md" / g.name).exists(), f"Missing frozen Markdown for {g.name}"

        readme_html = (html_dir / "README.html").read_text(encoding="utf-8")
        assert "01_bare_metal_and_dood.html" in readme_html
        assert "<table" in readme_html

        bad_cfg = dict(self.config)
        bad_cfg["ingest_overture_transit.ingest_overture_transit_cfg_csv"] = ssot_csv.as_posix()
        bad_cfg["ingest_overture_transit.override.unknown_schema"] = {"enabled": False}
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*unknown_schema"):
            freeze_run_artifacts(self.make_run_dir("ISO_BAD_ROW"), bad_cfg, latest_ver)

        bad_col_cfg = dict(self.config)
        bad_col_cfg["ingest_overture_transit.ingest_overture_transit_cfg_csv"] = ssot_csv.as_posix()
        bad_col_cfg["ingest_overture_transit.override.transit_route"] = {"non_existent_col": "NONE"}
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*non_existent_col"):
            freeze_run_artifacts(self.make_run_dir("ISO_BAD_COL"), bad_col_cfg, latest_ver)

        # Multi-DAG INFRA_* Time Capsule freeze verification
        infra_run_dir = self.make_run_dir("INFRA_TEST")
        infra_cfg = dict(self.config)
        infra_cfg["ingest_overture_transit.ingest_overture_transit_cfg_csv"] = ssot_csv.as_posix()
        infra_cfg.pop("ingest_overture_transit.override.transit_route", None)
        infra_cfg.pop("ingest_overture_transit.override.divisions_division", None)
        multi_dag_pipeline = {
            "document": {"title": "GEO ETL Pipeline", "description": "Multi-DAG Test"},
            "steps": [
                {
                    "id": "pre_flight",
                    "dag": "global",
                    "title": "Pre-Flight",
                    "ini_keys": [{"key": "dags.registry", "tag": "[GLOBAL-ARC-52]", "description": "Registry"}],
                    "tasks": [],
                },
                {
                    "id": "ingest_overture_transit",
                    "dag": "iso",
                    "title": "ISO 00",
                    "ini_keys": [{"key": "ingest_overture_transit.enabled", "tag": "[GLOBAL-CFG-2]", "description": "Toggle"}],
                    "tasks": [],
                },
                {
                    "id": "infra_prep_gtfs",
                    "dag": "infra",
                    "title": "INFRA 00",
                    "ini_keys": [{"key": "infra_prep_gtfs.enabled", "tag": "[GLOBAL-CFG-2]", "description": "Toggle"}],
                    "tasks": [],
                },
            ],
        }
        with patch("main.build_consolidated_yaml", side_effect=[multi_dag_pipeline, mock_specs]):
            with patch("main.ParquetContractValidator._load_yaml", return_value=mock_contracts):
                freeze_run_artifacts(infra_run_dir, infra_cfg, latest_ver, dag_name="infra")

        infra_audit_txt = (infra_run_dir / "dag_routing_audit.txt").read_text(encoding="utf-8")
        assert "Active DAG: infra (INFRA)" in infra_audit_txt
        infra_pipe_yaml = yaml.safe_load((infra_run_dir / "yaml" / "pipeline.yaml").read_text(encoding="utf-8"))
        assert infra_pipe_yaml["document"]["active_dag"] == "infra"
        assert infra_pipe_yaml["document"]["dag_prefix"] == "INFRA"
        for expected_html in self.EXPECTED_HTML_FILES:
            assert (infra_run_dir / "html" / expected_html).exists()
        for html_name in ("pipeline.html", "configuration.html"):
            html_txt = (infra_run_dir / "html" / html_name).read_text(encoding="utf-8")
            assert 'id="dag-global"' in html_txt
            assert 'id="dag-iso"' in html_txt
            assert 'id="dag-infra"' in html_txt
            assert 'id="dag-infra" class="dag-section active-dag"' in html_txt
            assert "ACTIVE CAPSULE DAG" in html_txt

        # Standalone mode on real docs/<latest_ver>/yaml/pipeline/ with INFRA_* auto-detection
        standalone_infra_dir = self.tmp_path / "INFRA_STANDALONE_TEST"
        generate_html_docs(standalone_infra_dir, latest_ver, refresh_yaml=True)
        standalone_pipe = yaml.safe_load(
            (standalone_infra_dir / "yaml" / "pipeline.yaml").read_text(encoding="utf-8")
        )
        assert standalone_pipe["document"]["active_dag"] == "infra"
        assert standalone_pipe["document"]["dag_prefix"] == "INFRA"
        steps = standalone_pipe["steps"]
        assert steps[0]["id"] == "pre_flight" and steps[0]["dag"] == "global"
        iso_steps = [s for s in steps if s.get("dag") == "iso"]
        infra_steps = [s for s in steps if s.get("dag") == "infra"]
        overture_steps = [s for s in steps if s.get("dag") == "overture"]
        assert len(iso_steps) == 20 and len(infra_steps) == 6 and len(overture_steps) == 4
        for st in iso_steps + infra_steps + overture_steps:
            assert st["dag"] == resolve_stage_dag(self.config, st["id"])
        for html_name in ("pipeline.html", "configuration.html"):
            st_html = (standalone_infra_dir / "html" / html_name).read_text(encoding="utf-8")
            assert 'id="dag-global"' in st_html
            assert 'id="dag-iso"' in st_html
            assert 'id="dag-infra" class="dag-section active-dag"' in st_html
            assert 'id="dag-overture"' in st_html
        contracts_html = (standalone_infra_dir / "html" / "parquet_contracts.html").read_text(encoding="utf-8")
        assert "Inherits all columns from executor" in contracts_html
        assert "Hérite de toutes les colonnes" not in contracts_html
        specs_html = (standalone_infra_dir / "html" / "specs.html").read_text(encoding="utf-8")
        for active_tax in ("REG-GTFS", "REG-SUPER", "REG-WIDE", "TOOL-DEVEX"):
            assert f"applyCustomFilter('id', '{active_tax}')" in specs_html, f"Missing active taxonomy button '{active_tax}' in specs.html"
        for obsolete_tax in ("UI-PORTAL", "REG-QA"):
            assert f"applyCustomFilter('id', '{obsolete_tax}')" not in specs_html, f"Obsolete taxonomy button '{obsolete_tax}' still in specs.html"
