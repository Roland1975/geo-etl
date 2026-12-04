# tests/global_arc/ssot_sync/mixin_ssot_sync.py

import ast
from pathlib import Path
from typing import Any, Dict, List, Set
import pytest
import yaml

from core.utils.utils_dag_routing import get_all_dag_stage_ids
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tools.mixins.audit_workspace.mixin_csv_footprint_auditor import CsvFootprintAuditorMixin

ALLOWED_BASE_MIXIN_DIRS: Set[str] = {
    "base_processor",
    "base_mapreduce",
    "base_executor",
}


def assert_mixins_dag_id_alignment(config: Dict[str, Any]) -> None:
    """
    [GLOBAL-ARC-30], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] Enforces strict <dag_id> | base_* alignment
    and cross-stage import isolation across core/mixins/ and executors/mixins/.
    """
    valid_dag_ids = get_all_dag_stage_ids(config)
    allowed_dirs = valid_dag_ids | ALLOWED_BASE_MIXIN_DIRS
    violations: List[str] = []

    for m_root in (Path("core/mixins"), Path("executors/mixins")):
        if not m_root.exists():
            continue
        for flat_py in sorted(m_root.glob("*.py")):
            if flat_py.name != "__init__.py":
                violations.append(f"{flat_py.as_posix()}: flat mixin at root is forbidden")
        for sub in sorted(m_root.iterdir()):
            if sub.is_dir() and sub.name != "__pycache__" and sub.name not in allowed_dirs:
                violations.append(
                    f"{sub.as_posix()}: mixin directory '{sub.name}' not in dag.execution_order or base_*"
                )

    sql_root = Path("core/sql")
    if sql_root.exists():
        for flat_sql in sorted(sql_root.glob("*.sql")):
            violations.append(f"{flat_sql.as_posix()}: flat SQL file at root is forbidden")
        for sub_sql in sorted(sql_root.iterdir()):
            if sub_sql.is_dir() and sub_sql.name not in valid_dag_ids:
                violations.append(f"{sub_sql.as_posix()}: SQL directory '{sub_sql.name}' not in dag.execution_order")

    stage_files = (
        sorted(Path("core").glob("logic_*.py"))
        + sorted(Path("executors").glob("exec_*.py"))
        + [
            p
            for r in (Path("core/mixins"), Path("executors/mixins"))
            if r.exists()
            for p in sorted(r.rglob("*.py"))
        ]
    )
    for py_file in stage_files:
        if py_file.name.startswith("logic_"):
            owner_id = py_file.stem.removeprefix("logic_")
        elif py_file.name.startswith("exec_"):
            owner_id = py_file.stem.removeprefix("exec_")
        elif len(py_file.parts) >= 3 and py_file.parts[1] == "mixins":
            owner_id = py_file.parts[2]
        else:
            continue

        if owner_id not in valid_dag_ids:
            continue

        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=py_file.as_posix())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith(("core.mixins.", "executors.mixins.")):
                    parts = node.module.split(".")
                    if len(parts) >= 3:
                        target_pkg = parts[2]
                        if target_pkg not in ({owner_id} | ALLOWED_BASE_MIXIN_DIRS):
                            violations.append(
                                f"{py_file.as_posix()}:{node.lineno}: cross-stage mixin import "
                                f"'{node.module}' from stage '{owner_id}'"
                            )

    if violations:
        pytest.fail(
            "[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Mixin <dag_id> alignment violation:\n  - "
            + "\n  - ".join(violations)
        )


class SsotSyncSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-30] Shared helpers for SSOT YAML syntax, test_binding, INI, and perimeters synchronization."""

    @staticmethod
    def latest_specs_dir() -> Path:
        return Path(f"docs/{get_latest_doc_version()}/yaml/specs")

    @staticmethod
    def latest_pipeline_dir() -> Path:
        return Path(f"docs/{get_latest_doc_version()}/yaml/pipeline")

    @classmethod
    def load_all_spec_perimeters(cls) -> Dict[str, Set[str]]:
        specs_dir = cls.latest_specs_dir()
        perimeters_map: Dict[str, Set[str]] = {}
        for yf in sorted(specs_dir.rglob("*.yaml")):
            data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
            for spec in data.get("specifications", []):
                spec_id = str(spec.get("id", ""))
                if spec_id:
                    perimeters_map[spec_id] = {
                        str(p) for p in spec.get("perimeters", []) if str(p) not in ("GLOBAL", "pre_flight")
                    }
        return perimeters_map

    def verify_dynamic_csv_footprint_scenarios(self) -> None:
        """[GLOBAL-ARC-30] Validates enabled=true dynamic footprint, BE/BE+LU/FR-disabled PBF coherence, and Sens A/B transit FK."""
        rows_be: Dict[str, List[Dict[str, str]]] = {
            "perimeters_toi_cfg.csv": [
                {"toi_slug": "brussels", "active_countries_pipe": "*|BE", "osm_bundle_id": "be_national", "default_gtfs_profile": "weekday_peak_0800", "enabled": "true"},
                {"toi_slug": "lille_cb", "active_countries_pipe": "*|BE|FR", "osm_bundle_id": "be_fr_nord", "default_gtfs_profile": "be_crossborder_peak_0800", "enabled": "false"},
            ],
            "osm_sources_cfg.csv": [
                {"osm_source_id": "OSM_BE", "osm_bundle_id": "be_national", "country_iso2": "BE", "enabled": "true"},
            ],
            "gtfs_sources_cfg.csv": [
                {"operator_name": "SNCB", "country_iso2": "BE", "enabled": "true"},
                {"operator_name": "SNCF_TER_HDF", "country_iso2": "FR", "enabled": "false"},
            ],
            "routing_tuples_cfg.csv": [
                {"tuple_slug": "stop_sncb__stop_rail", "entity_role": "TRANSIT_STOP", "primary_cat": "SNCB", "enabled": "true"},
                {"tuple_slug": "stop_sncf__stop_rail", "entity_role": "TRANSIT_STOP", "primary_cat": "SNCF", "enabled": "false"},
            ],
            "wide_isochrone_tuples_cfg.csv": [
                {"tuple_slug": "stop_sncb__stop_rail", "entity_role": "TRANSIT_STOP", "primary_cat": "SNCB", "enabled": "true"},
                {"tuple_slug": "stop_sncf__stop_rail", "entity_role": "TRANSIT_STOP", "primary_cat": "SNCF", "enabled": "false"},
            ],
        }
        fp_be = CsvFootprintAuditorMixin.resolve_active_csv_footprint(rows_be)
        assert fp_be["active_countries"] == {"BE"} and fp_be["active_bundles"] == {"be_national"} and fp_be["active_operators"] == {"SNCB"}
        assert CsvFootprintAuditorMixin.collect_active_footprint_issues(rows_be) == []

        # BE+LU active with FR disabled (no FR PBF -> 0 false positives)
        rows_belu = {k: [dict(r) for r in v] for k, v in rows_be.items()}
        rows_belu["perimeters_toi_cfg.csv"].append({"toi_slug": "arlon_lu", "active_countries_pipe": "*|BE|LU", "osm_bundle_id": "be_lu_cb", "default_gtfs_profile": "be_crossborder_peak_0800", "enabled": "true"})
        rows_belu["osm_sources_cfg.csv"].extend([
            {"osm_source_id": "OSM_BELU_BE", "osm_bundle_id": "be_lu_cb", "country_iso2": "BE", "enabled": "true"},
            {"osm_source_id": "OSM_BELU_LU", "osm_bundle_id": "be_lu_cb", "country_iso2": "LU", "enabled": "true"},
        ])
        rows_belu["gtfs_sources_cfg.csv"].append({"operator_name": "Mobiliteit_LU", "country_iso2": "LU", "enabled": "true"})
        rows_belu["routing_tuples_cfg.csv"].append({"tuple_slug": "stop_mobiliteit_lu__stop_rail", "entity_role": "TRANSIT_STOP", "primary_cat": "Mobiliteit_LU", "enabled": "true"})
        rows_belu["wide_isochrone_tuples_cfg.csv"].append({"tuple_slug": "stop_mobiliteit_lu__stop_rail", "entity_role": "TRANSIT_STOP", "primary_cat": "Mobiliteit_LU", "enabled": "true"})
        assert CsvFootprintAuditorMixin.resolve_active_csv_footprint(rows_belu)["active_countries"] == {"BE", "LU"}
        assert CsvFootprintAuditorMixin.collect_active_footprint_issues(rows_belu) == []

        # Missing enabled PBF on active BE+LU perimeter -> rejected
        rows_bad_pbf = {k: [dict(r) for r in v] for k, v in rows_belu.items()}
        rows_bad_pbf["osm_sources_cfg.csv"][-1]["enabled"] = "false"
        pbf_errs = CsvFootprintAuditorMixin.collect_active_footprint_issues(rows_bad_pbf)
        assert any("missing enabled PBF countries" in e and "LU" in e for e in pbf_errs)

        # Sens B: enabled=true TRANSIT_STOP referencing absent/disabled operator + parity mismatch -> rejected
        rows_sens_b = {k: [dict(r) for r in v] for k, v in rows_be.items()}
        rows_sens_b["routing_tuples_cfg.csv"][1]["enabled"] = "true"
        sens_b_errs = CsvFootprintAuditorMixin.collect_active_footprint_issues(rows_sens_b)
        assert any("routing_tuples_cfg.csv TRANSIT_STOP (enabled=true)" in e and "stop_sncf__stop_rail" in e for e in sens_b_errs)
        assert any("enabled parity mismatch" in e for e in sens_b_errs)
