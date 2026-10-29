# tests/global_arc/test_GLOBAL_ARC_25_strict_compliance.py
# VERSION ID: 01

import re
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from config.settings import OVERTURE_SCHEMAS, StrictConfig
from executors.exec_build_feature_store import run as run_feature_store
from tests.base_test import read_code_without_comments


def test_GLOBAL_ARC_25_no_permissive_config_get_in_codebase() -> None:
    """
    [GLOBAL-ARC-25] Static Meta-Test: Permissive config.get(), inputs_dict.get(),
    and Silent Conditional Fallbacks Prohibition.
    Scans core/, executors/, steps/, and tools/ to guarantee zero calls to config.get(),
    self.config.get(), self.inputs_dict.get(), or silent conditional fallbacks on mandatory INI keys.
    """
    forbidden_re = re.compile(
        r"\b(?:self\.)?config\.get\s*\("
        r"|\bCONFIG\.get\s*\("
        r"|\b(?:self\.)?inputs_dict\.get\s*\("
        r"|\bDEFAULT_INCLUDED_SCHEMAS\b"
        r"|\bDEFAULT_THEME_DIMS\b"
        r"|\bDEFAULT_ACCESSIBILITY_TARGETS\b"
        r"|if\s+['\"](?:global\.active_h3_resolution|global\.origin_anchor_h3_resolution|"
        r"build_isochrones\.habitable_roads_classes|compute_metrics\.included_schemas|"
        r"global\.cube_theme_dimensions|global\.transit_route_types)['\"]\s+in\s+(?:self\.)?config"
    )
    target_dirs = [Path("core"), Path("executors"), Path("steps"), Path("tools")]
    violations = []

    for d in target_dirs:
        if not d.exists():
            continue
        for py_file in sorted(d.rglob("*.py")):
            clean_code = read_code_without_comments(py_file)
            for idx, line in enumerate(clean_code.splitlines(), start=1):
                if forbidden_re.search(line):
                    violations.append(f"{py_file.as_posix()}:{idx}: {line.strip()}")

    if violations:
        pytest.fail(
            "[GLOBAL-ARC-25] Permissive .get() or silent fallback detected in production modules:\n"
            + "\n".join(violations)
        )


@patch("executors.exec_build_feature_store.trigger_continuous_audits")
@patch("pathlib.Path.glob")
@patch("executors.base_executor.get_duckdb_connection")
def test_GLOBAL_ARC_25_strict_config_compliance(
    mock_conn: MagicMock,
    mock_glob: MagicMock,
    mock_trigger_audits: MagicMock,
    tmp_path: Path
) -> None:
    """
    [GLOBAL-ARC-25] Strict Config Compliance.
    Validates that the DAG executor complies with StrictConfig and forbids .get().
    """
    config = StrictConfig()
    config["engine.mode"] = "memory"
    config["build_feature_store.enabled"] = True
    config["global.toi"] = [4.34, 50.808, 4.375, 50.818]
    config["global.toi_name"] = "test"
    config["global.export_parquet"] = False
    config["global.max_threads"] = 4
    config["global.h3_resolutions"] = [8, 9, 10]
    config["global.active_h3_resolution"] = 9
    config["global.cube_theme_dimensions"] = {
        "addresses_address": ["misc.postcode", "misc.street"]
    }
    config["build_feature_store.target_resolutions"] = [9, 10]

    for schema in OVERTURE_SCHEMAS:
        config[f"build_feature_store.{schema}"] = False
    config["build_feature_store.addresses_address"] = True

    mock_glob.return_value = [MagicMock(as_posix=lambda: "dummy.parquet", stem="dummy")]
    mock_conn.return_value.execute.return_value.fetchone.return_value = [b"fake_wkb", "GEOMETRY"]

    inputs_dict = {"filter_entity_store": tmp_path / "filter_entity_store"}
    run_feature_store(config, tmp_path, "build_feature_store", inputs_dict)