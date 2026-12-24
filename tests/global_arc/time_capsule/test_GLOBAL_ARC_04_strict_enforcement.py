# tests/global_arc/time_capsule/test_GLOBAL_ARC_04_strict_enforcement.py

import json
import os
from pathlib import Path
import re
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from core.utils.dag.dag_registry import resolve_stage_dag
from main import freeze_run_artifacts, get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tests.global_arc.time_capsule.mixin_time_capsule import TimeCapsuleSuiteMixin
from tools.batch_scheduler import BatchSchedulerTool
from tools.generate_docs import generate_capsule_docs
from tools.inspect_capsule import InspectCapsuleTool, _CAPSULE_REQUIRED_ARTIFACTS
from tools.overture_admin import OvertureAdminTool


class TestGlobalArc04StrictEnforcement(TimeCapsuleSuiteMixin, BaseGeoETLTest):
    """
    [GLOBAL-ARC-4], [GLOBAL-ARC-25], [GLOBAL-ARC-35] & [GLOBAL-ARC-52] Validates that 3 YAMLs,
    consolidated run_dir/csv/*_cfg.csv with non-destructive stage overrides, Multi-DAG metadata
    (ISO_* and INFRA_*), and YAML/CSV/MD freeze with zero html/ directory are enforced.
    """

    def test_GLOBAL_ARC_04_time_capsule_strict_enforcement(self) -> None:
        run_dir = self.make_run_dir("ISO_TEST")
        latest_ver = get_latest_doc_version()
        assert latest_ver == "ssot"
        mock_pipeline, mock_specs, mock_contracts = self.mock_yaml_payloads()

        ssot_csv = Path("config/csv/ingest_overture_transit_cfg.csv")
        assert ssot_csv.exists(), "SSOT config/csv/ingest_overture_transit_cfg.csv must exist."
        original_ssot_text = ssot_csv.read_text(encoding="utf-8")

        self.config["global.ingest_overture_transit_cfg_csv"] = ssot_csv.as_posix()
        self.config["global.override.transit_route"] = {"enabled": False}
        self.config["global.override.divisions_division"] = {"enabled": False}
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
        assert self.config["global.ingest_overture_transit_cfg_csv"] == frozen_csv.as_posix()

        frozen_text = frozen_csv.read_text(encoding="utf-8")
        assert "# [BUSINESS RULES & ENUMS DICTIONARY]" in frozen_text
        assert "transit_route,transit,route,GTFS_BASELINE,false," in frozen_text
        assert "divisions_division,divisions,division,OVERTURE_RAW,false," in frozen_text
        assert ssot_csv.read_text(encoding="utf-8") == original_ssot_text

        audit_txt = (run_dir / "dag_routing_audit.txt").read_text(encoding="utf-8")
        assert "CONSOLIDATED TIME CAPSULE CSV CONFIGS" in audit_txt
        assert "global.override.transit_route" in audit_txt

        guide_files = sorted(Path("docs/guides").rglob("*.md"))
        allowed_cats = {"infra", "theory", "ssot_csv", "pipeline_iso", "qa_and_exports", "devex_batch"}
        assert len(guide_files) == 30 and list(Path("docs/guides").glob("*.md")) == []
        assert {p.name for p in Path("docs/guides").iterdir() if p.is_dir()} == allowed_cats

        assert not (run_dir / "html").exists()
        assert list(run_dir.rglob("*.html")) == []
        for expected_md in self.EXPECTED_MD_FILES:
            assert (run_dir / "md" / expected_md).is_file(), f"Missing {expected_md} in Time Capsule md/"
        for g in guide_files:
            rel_parts = g.relative_to(Path("docs/guides")).parts
            assert len(rel_parts) == 2 and rel_parts[0] in allowed_cats and re.match(r"^[a-z][a-z0-9_]*\.md$", g.name), f"Invalid guide path: {g}"
            assert (run_dir / "md" / g.relative_to(Path("docs/guides"))).is_file(), f"Missing frozen Markdown for {g}"
        assert "docs/guides/infra/bare_metal_and_dood.md" in (run_dir / "md" / "README.md").read_text(encoding="utf-8")

        assert not any(a.startswith("html/") for a in _CAPSULE_REQUIRED_ARTIFACTS) and "md/README.md" in _CAPSULE_REQUIRED_ARTIFACTS
        _, cap_alerts = InspectCapsuleTool(root_dir=self.tmp_path, config=self.config).inspect_parquets_and_reports(run_dir)
        assert not any("[WARN-CAPSULE-ARTIFACT-MISSING]" in a for a in cap_alerts)

        bad_cfg = dict(self.config)
        bad_cfg["global.ingest_overture_transit_cfg_csv"] = ssot_csv.as_posix()
        bad_cfg["global.override.unknown_schema"] = {"enabled": False}
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*unknown_schema"):
            freeze_run_artifacts(self.make_run_dir("ISO_BAD_ROW"), bad_cfg, latest_ver)

        bad_col_cfg = dict(self.config)
        bad_col_cfg["global.ingest_overture_transit_cfg_csv"] = ssot_csv.as_posix()
        bad_col_cfg["global.override.transit_route"] = {"non_existent_col": "NONE"}
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*non_existent_col"):
            freeze_run_artifacts(self.make_run_dir("ISO_BAD_COL"), bad_col_cfg, latest_ver)

        # Multi-DAG INFRA_* Time Capsule freeze verification
        infra_run_dir = self.make_run_dir("INFRA_TEST")
        infra_cfg = dict(self.config)
        infra_cfg["global.ingest_overture_transit_cfg_csv"] = ssot_csv.as_posix()
        infra_cfg.pop("global.override.transit_route", None)
        infra_cfg.pop("global.override.divisions_division", None)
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
        assert not (infra_run_dir / "html").exists() and not list(infra_run_dir.rglob("*.html"))
        for expected_md in self.EXPECTED_MD_FILES:
            assert (infra_run_dir / "md" / expected_md).is_file()

        # Real (unmocked) Multi-DAG freeze on docs/ssot/yaml/ with build_id and zero HTML generation
        real_infra_dir = self.make_run_dir("INFRA_REAL_TEST")
        real_infra_cfg = dict(infra_cfg)
        real_infra_cfg["global.ingest_overture_transit_cfg_csv"] = ssot_csv.as_posix()
        freeze_run_artifacts(real_infra_dir, real_infra_cfg, latest_ver, dag_name="infra")
        real_pipe = yaml.safe_load((real_infra_dir / "yaml" / "pipeline.yaml").read_text(encoding="utf-8"))
        assert real_pipe["document"]["active_dag"] == "infra"
        assert real_pipe["document"]["dag_prefix"] == "INFRA"
        build_id = str(real_pipe["document"]["build_id"])
        assert re.match(r"^b\d+-lot\d+\.\d+$", build_id), f"Invalid build_id format: {build_id}"
        lineage = json.loads((real_infra_dir / "lineage_manifest.json").read_text(encoding="utf-8"))
        assert lineage["build_id"] == build_id and len(lineage) == 28
        for tk in ("lot_id", "batch_id", "git_commit", "overture_run_id", "osm_graph_hash", "overture_origins_hash", "overture_targets_hash", "routing_cfg_hash"):
            assert tk in lineage
        b_dir = self.tmp_path / "data/batches/ISO_20261207_222631_lot185.1"
        b_dir.mkdir(parents=True, exist_ok=True)
        run_sh = BatchSchedulerTool(root_dir=self.tmp_path).render_run_batch_script(b_dir, "v1.62", [])
        assert 'export GEO_ETL_BATCH_ID="${BATCH_ID}"' in run_sh.read_text(encoding="utf-8")
        ov_root = self.tmp_path / "ov_trace"
        ov_ds = ov_root / "2026-11-18.0" / "brussels"
        ov_ds.mkdir(parents=True, exist_ok=True)
        ov_csv = self.tmp_path / "ov_min_cfg.csv"
        ov_csv.write_text("schema_key,theme,type,source_kind,enabled,contract_ref,description\naddresses_address,addresses,address,OVERTURE_RAW,true,01,addr\n", encoding="utf-8")
        pq.write_table(pa.table({"id": ["x1"]}), ov_ds / "raw_addresses_address_brussels.parquet", compression="SNAPPY")
        (ov_ds / "dataset_manifest.json").write_text(json.dumps({"schema_version": "overture_v1", "contract_compatible": True, "diff_severity": "INFO"}), encoding="utf-8")
        ov_cfg = dict(self.config, **{"global.overture_base_dir": ov_root.as_posix(), "global.overture_manifest_path": (ov_root / "manifests/overture_manifest.json").as_posix(), "global.ingest_overture_transit_cfg_csv": ov_csv.as_posix()})
        mock_der = {"schema_version": "overture_v3", "sections": {"derived_routing": {}}, "overture_origins_hash": "1111222233334444", "overture_targets_hash": "5555666677778888"}
        with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "b334-lot185.1", "GEO_ETL_BATCH_ID": "ISO_20261207_222631_lot185.1"}), patch("tools.mixins.overture_admin.mixin_overture_lifecycle.inspect_and_collect_overture_derived", return_value=mock_der):
            OvertureAdminTool.promote_overture_release(ov_cfg, "2026-11-18.0", dataset_filter="brussels")
        ov_man = json.loads((ov_root / "manifests/overture_manifest.json").read_text(encoding="utf-8"))
        ov_ds_doc = json.loads((ov_ds / "dataset_manifest.json").read_text(encoding="utf-8"))
        for doc in (ov_man, ov_man["datasets"]["brussels"], ov_ds_doc):
            assert doc["build_id"] == "b334-lot185.1" and doc["lot_id"] == "lot185.1" and doc["batch_id"] == "ISO_20261207_222631_lot185.1" and "git_commit" in doc
        steps = real_pipe["steps"]
        assert steps[0]["id"] == "pre_flight" and steps[0]["dag"] == "global"
        iso_steps = [s for s in steps if s.get("dag") == "iso"]
        infra_steps = [s for s in steps if s.get("dag") == "infra"]
        overture_steps = [s for s in steps if s.get("dag") == "overture"]
        assert len(iso_steps) == 7 and len(infra_steps) >= 7 and len(overture_steps) >= 8
        for st in iso_steps + infra_steps + overture_steps:
            assert st["dag"] == resolve_stage_dag(self.config, st["id"])
        assert not (real_infra_dir / "html").exists()
        frozen_readme = (real_infra_dir / "md" / "README.md").read_text(encoding="utf-8")
        assert "`25` Stages" in frozen_readme
        assert len(guide_files) == 30 and all(f"docs/guides/{g.relative_to(Path('docs/guides')).as_posix()}" in frozen_readme for g in guide_files)
        nested_root = self.tmp_path / "nested_guides_repo"
        (nested_root / "docs/guides/infra").mkdir(parents=True)
        (nested_root / "README.md").write_text("# Nested README\n", encoding="utf-8")
        (nested_root / "docs/guides/infra/sample_nested.md").write_text("<!-- docs/guides/infra/sample_nested.md -->\n", encoding="utf-8")
        (nested_root / "config").symlink_to(Path("config").resolve())
        (nested_root / "docs/ssot").symlink_to(Path("docs/ssot").resolve())
        nested_run = self.make_run_dir("ISO_NESTED").resolve()
        nested_cfg = dict(infra_cfg, **{"global.ingest_overture_transit_cfg_csv": ssot_csv.as_posix()})
        orig_cwd = Path.cwd()
        try:
            os.chdir(nested_root)
            with patch("main.build_consolidated_yaml", side_effect=[mock_pipeline, mock_specs]), patch("main.ParquetContractValidator._load_yaml", return_value=mock_contracts):
                freeze_run_artifacts(nested_run, nested_cfg, latest_ver)
        finally:
            os.chdir(orig_cwd)
        assert (nested_run / "md/infra/sample_nested.md").is_file() and not (nested_run / "md/sample_nested.md").exists()
        (nested_run / "md/infra/sample_nested.md").unlink()
        generate_capsule_docs(nested_run, root_dir=nested_root, refresh_yaml=False)
        assert (nested_run / "md/infra/sample_nested.md").is_file() and not (nested_run / "md/sample_nested.md").exists()
