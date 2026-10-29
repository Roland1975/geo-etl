# tests/global_arc/config/test_GLOBAL_CFG_01_dynamic_loading.py
# VERSION ID: 01

import pytest

from config.settings import load_config
from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalCfg01DynamicLoading(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-CFG-1], [GLOBAL-DEF-TOI] & [GLOBAL-ARC-35] Dynamic INI loading, TOI & non-destructive overrides."""

    def test_GLOBAL_CFG_01_and_DEF_TOI_dynamic_loading(self) -> None:
        frag_global, _, override_dir = self.setup_ini_and_override_dirs()
        cfg = load_config(ini_dir_name=self.tmp_path.as_posix(), override_dir_name=override_dir.as_posix())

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

        (override_dir / "ISO_20261015090000_override.ini").write_text(
            "[build_entity_store]\nenabled = false\n", encoding="utf-8"
        )
        (override_dir / "ISO_20261015100000_override.ini").write_text(
            "[build_entity_store]\n"
            "enabled = true\n"
            "load_ingest_overture_transit_current_run = false\n"
            "fallback_ingest_overture_transit_run_id = ISO_20261014T080000\n",
            encoding="utf-8",
        )

        cfg_ov = load_config(ini_dir_name=self.tmp_path.as_posix(), override_dir_name=override_dir.as_posix())
        assert cfg_ov["build_entity_store.enabled"] is True
        assert cfg_ov["build_entity_store.load_ingest_overture_transit_current_run"] is False
        assert cfg_ov["build_entity_store.fallback_ingest_overture_transit_run_id"] == "ISO_20261014T080000"

        frag_global.write_text("[engine]\nactive_profile = nonexistent_profile\n", encoding="utf-8")
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*nonexistent_profile"):
            load_config(ini_dir_name=self.tmp_path.as_posix(), override_dir_name=override_dir.as_posix())

        frag_global.write_text("[global]\nactive_toi = unknown_zone\n", encoding="utf-8")
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*global\.toi_unknown_zone"):
            load_config(ini_dir_name=self.tmp_path.as_posix(), override_dir_name=override_dir.as_posix())