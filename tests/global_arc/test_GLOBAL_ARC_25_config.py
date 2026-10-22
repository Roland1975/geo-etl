# tests/global_arc/test_GLOBAL_ARC_25_config.py
# VERSION ID: 18

import re
import pytest
from unittest.mock import patch, MagicMock
from pathlib import Path

from config.settings import StrictConfig, load_config, OVERTURE_SCHEMAS
from executors.base_executor import BaseExecutor
from executors.exec_build_feature_store import run as run_feature_store
from tests.base_test import read_code_without_comments


def test_GLOBAL_ARC_25_strict_config_fail_fast_and_forbid_get() -> None:
    """
    [GLOBAL-ARC-25] Strict Configuration Enforcement.
    Validates that missing keys raise a Fail-Fast KeyError and permissive .get() raises an AttributeError.
    """
    config = StrictConfig({"existing.key": 42})
    assert config["existing.key"] == 42

    with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*missing\.key"):
        _ = config["missing.key"]

    with pytest.raises(AttributeError, match=r"\[GLOBAL-ARC-25\].*Permissive \.get\(\) is strictly forbidden"):
        config.get("existing.key")


def test_GLOBAL_CFG_01_and_DEF_TOI_dynamic_loading(tmp_path: Path) -> None:
    """
    [GLOBAL-CFG-1], [GLOBAL-DEF-TOI] & [GLOBAL-ARC-35] Dynamic Configuration Mapping,
    Bounding Box Injection & Non-Destructive Override Resolution (reverse=True).
    Validates multi-fragment INI merging, active hardware profile injection, dynamic TOI resolution,
    descending override/*.ini application, and Fail-Fast KeyErrors on invalid references.
    """
    frag_global = tmp_path / "00_global.ini"
    frag_stage = tmp_path / "10_build_entity_store.ini"
    override_dir = tmp_path / "override"
    override_dir.mkdir()

    frag_global.write_text(
        "[engine]\n"
        "mode = disk\n"
        "active_profile = fair\n\n"
        "[engine.profiles]\n"
        'fair = {"cpu_max_workers": 12, "io_max_workers": 48, "spatial_batch_size_cpu": 2500, '
        '"spatial_batch_size_io": 200, "parquet_row_group_size": 100000, '
        '"max_memory_per_thread": "1GB", "max_memory_global": "14GB"}\n\n'
        "[global]\n"
        "active_toi = uccle_churchill\n"
        "toi_uccle_churchill = [4.3400, 50.8080, 4.3750, 50.8180]\n",
        encoding="utf-8"
    )
    frag_stage.write_text(
        "[build_entity_store]\n"
        "enabled = True\n"
        "load_ingest_overture_transit_current_run = True\n",
        encoding="utf-8"
    )

    cfg = load_config(ini_dir_name=tmp_path.as_posix(), override_dir_name=override_dir.as_posix())

    assert cfg["build_entity_store.enabled"] is True
    assert cfg["global.cpu_max_workers"] == 12
    assert cfg["global.io_max_workers"] == 48
    assert cfg["global.spatial_batch_size_cpu"] == 2500
    assert cfg["global.spatial_batch_size_io"] == 200
    assert cfg["global.parquet_row_group_size"] == 100000
    assert cfg["engine.max_memory_per_thread"] == "1GB"
    assert cfg["engine.max_memory_global"] == "14GB"
    assert cfg["global.toi_name"] == "uccle_churchill"
    assert cfg["global.toi"] == [4.3400, 50.8080, 4.3750, 50.8180]

    older_override = override_dir / "ISO_20261015090000_override.ini"
    older_override.write_text(
        "[build_entity_store]\n"
        "enabled = false\n",
        encoding="utf-8"
    )
    newer_override = override_dir / "ISO_20261015100000_override.ini"
    newer_override.write_text(
        "[build_entity_store]\n"
        "enabled = true\n"
        "load_ingest_overture_transit_current_run = false\n"
        "fallback_ingest_overture_transit_run_id = ISO_20261014T080000\n",
        encoding="utf-8"
    )

    cfg_overridden = load_config(ini_dir_name=tmp_path.as_posix(), override_dir_name=override_dir.as_posix())
    assert cfg_overridden["build_entity_store.enabled"] is True
    assert cfg_overridden["build_entity_store.load_ingest_overture_transit_current_run"] is False
    assert cfg_overridden["build_entity_store.fallback_ingest_overture_transit_run_id"] == "ISO_20261014T080000"

    frag_global.write_text(
        "[engine]\n"
        "active_profile = nonexistent_profile\n",
        encoding="utf-8"
    )
    with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*nonexistent_profile"):
        load_config(ini_dir_name=tmp_path.as_posix(), override_dir_name=override_dir.as_posix())

    frag_global.write_text(
        "[global]\n"
        "active_toi = unknown_zone\n",
        encoding="utf-8"
    )
    with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*global\.toi_unknown_zone"):
        load_config(ini_dir_name=tmp_path.as_posix(), override_dir_name=override_dir.as_posix())


def test_GLOBAL_CFG_02_base_executor_active_schemas_filtering(tmp_path: Path) -> None:
    """
    [GLOBAL-CFG-2] Granular Stage & Schema Activation.
    Validates that BaseExecutor.get_active_schemas() evaluates stage-level overrides
    and falls back to global.<schema> boolean toggles.
    """
    config = StrictConfig({"global.toi_name": "test_toi"})
    for schema in OVERTURE_SCHEMAS:
        config[f"global.{schema}"] = False

    config["global.places_place"] = True
    config["global.buildings_building"] = True
    config["build_entity_store.buildings_building"] = False
    config["build_entity_store.addresses_address"] = True

    executor = BaseExecutor(config, tmp_path, "build_entity_store", {})
    active_schemas = executor.get_active_schemas()

    assert active_schemas == ["addresses_address", "places_place"]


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