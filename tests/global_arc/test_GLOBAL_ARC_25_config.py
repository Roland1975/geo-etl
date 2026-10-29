# tests/global_arc/test_GLOBAL_ARC_25_config.py
# VERSION ID: 19

from pathlib import Path
import pytest

from config.settings import OVERTURE_SCHEMAS, StrictConfig, load_config
from executors.base_executor import BaseExecutor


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
    older_override.write_text("[build_entity_store]\nenabled = false\n", encoding="utf-8")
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

    frag_global.write_text("[engine]\nactive_profile = nonexistent_profile\n", encoding="utf-8")
    with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*nonexistent_profile"):
        load_config(ini_dir_name=tmp_path.as_posix(), override_dir_name=override_dir.as_posix())

    frag_global.write_text("[global]\nactive_toi = unknown_zone\n", encoding="utf-8")
    with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*global\.toi_unknown_zone"):
        load_config(ini_dir_name=tmp_path.as_posix(), override_dir_name=override_dir.as_posix())


def test_GLOBAL_CFG_02_base_executor_active_schemas_filtering(tmp_path: Path) -> None:
    """
    [GLOBAL-CFG-2] Granular Stage & Schema Activation.
    """
    config = StrictConfig({"global.toi_name": "test_toi"})
    for schema in OVERTURE_SCHEMAS:
        config[f"global.{schema}"] = False

    config["global.places_place"] = True
    config["global.buildings_building"] = True
    config["build_entity_store.buildings_building"] = False
    config["build_entity_store.addresses_address"] = True

    executor = BaseExecutor(config, tmp_path, "build_entity_store", {})
    assert executor.get_active_schemas() == ["addresses_address", "places_place"]