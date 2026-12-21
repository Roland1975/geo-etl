# tests/global_arc/config/test_GLOBAL_CFG_01_dynamic_loading.py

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

        # [GLOBAL-CFG-1] Per-DAG [dags.<dag>].engine_profile resolution, override precedence & Fail-Fast
        dag_ini_dir = self.tmp_path / "dag_profiles_ini"
        dag_ov_dir = self.tmp_path / "dag_profiles_ov"
        dag_ini_dir.mkdir(parents=True, exist_ok=True)
        dag_ov_dir.mkdir(parents=True, exist_ok=True)
        (dag_ini_dir / "global_dags.ini").write_text(
            "[dags]\n"
            'registry = ["iso", "infra", "overture", "exports", "fallback_dag", "broken_dag"]\n'
            "default_dag = iso\n"
            "[dags.iso]\nprefix = ISO\nengine_profile = iso_aggressive\n"
            "[dags.infra]\nprefix = INFRA\nengine_profile = infra_aggressive\n"
            "[dags.overture]\nprefix = OVERTURE\nengine_profile = overture_aggressive\n"
            "[dags.exports]\nprefix = EXP\nengine_profile = exports_aggressive\n"
            "[dags.fallback_dag]\nprefix = FBK\n"
            "[dags.broken_dag]\nprefix = BRK\nengine_profile = missing_dag_profile\n"
            "[engine]\nmode = disk\nactive_profile = very_aggressive\n"
            "[engine.profiles]\n"
            'fair = {"cpu_max_workers": 2, "io_max_workers": 4, "spatial_batch_size_cpu": 10, "spatial_batch_size_io": 10, "parquet_row_group_size": 100000, "max_memory_per_thread": "1GB", "max_memory_global": "4GB"}\n'
            'very_aggressive = {"cpu_max_workers": 30, "io_max_workers": 128, "spatial_batch_size_cpu": 10000, "spatial_batch_size_io": 500, "parquet_row_group_size": 100000, "max_memory_per_thread": "3GB", "max_memory_global": "72GB"}\n'
            'overture_aggressive = {"cpu_max_workers": 28, "io_max_workers": 16, "spatial_batch_size_cpu": 10000, "spatial_batch_size_io": 200, "parquet_row_group_size": 100000, "max_memory_per_thread": "3GB", "max_memory_global": "96GB"}\n'
            'infra_aggressive = {"cpu_max_workers": 16, "io_max_workers": 32, "spatial_batch_size_cpu": 5000, "spatial_batch_size_io": 500, "parquet_row_group_size": 100000, "max_memory_per_thread": "2GB", "max_memory_global": "44GB"}\n'
            'iso_aggressive = {"cpu_max_workers": 24, "io_max_workers": 16, "spatial_batch_size_cpu": 10000, "spatial_batch_size_io": 200, "parquet_row_group_size": 100000, "max_memory_per_thread": "2GB", "max_memory_global": "56GB"}\n'
            'exports_aggressive = {"cpu_max_workers": 16, "io_max_workers": 16, "spatial_batch_size_cpu": 5000, "spatial_batch_size_io": 200, "parquet_row_group_size": 100000, "max_memory_per_thread": "2GB", "max_memory_global": "44GB"}\n',
            encoding="utf-8",
        )
        expected_profiles = {
            None: ("iso_aggressive", "56GB", "2GB", 24, 16),
            "iso": ("iso_aggressive", "56GB", "2GB", 24, 16),
            "infra": ("infra_aggressive", "44GB", "2GB", 16, 32),
            "overture": ("overture_aggressive", "96GB", "3GB", 28, 16),
            "exports": ("exports_aggressive", "44GB", "2GB", 16, 16),
            "fallback_dag": ("very_aggressive", "72GB", "3GB", 30, 128),
        }
        for d_name, (exp_prof, exp_mem, exp_pt, exp_cpu, exp_io) in expected_profiles.items():
            d_cfg = load_config(ini_dir_name=dag_ini_dir.as_posix(), override_dir_name=dag_ov_dir.as_posix(), dag_name=d_name)
            assert d_cfg["engine.active_profile"] == exp_prof
            assert d_cfg["engine.max_memory_global"] == exp_mem
            assert d_cfg["engine.max_memory_per_thread"] == exp_pt
            assert d_cfg["global.cpu_max_workers"] == exp_cpu
            assert d_cfg["global.io_max_workers"] == exp_io

        # Override without [engine] active_profile keeps per-DAG profile
        (dag_ov_dir / "ISO_20261221090000_override.ini").write_text("[build_wide_feature_table_res12]\nenabled = true\n", encoding="utf-8")
        cfg_stage_only = load_config(ini_dir_name=dag_ini_dir.as_posix(), override_dir_name=dag_ov_dir.as_posix(), dag_name="iso")
        assert cfg_stage_only["engine.active_profile"] == "iso_aggressive"
        assert cfg_stage_only["engine.max_memory_global"] == "56GB"

        # Explicit override [engine] active_profile wins even when reaffirming base INI value
        (dag_ov_dir / "ISO_20261221100000_override.ini").write_text("[engine]\nactive_profile = very_aggressive\n", encoding="utf-8")
        cfg_reaffirm = load_config(ini_dir_name=dag_ini_dir.as_posix(), override_dir_name=dag_ov_dir.as_posix(), dag_name="iso")
        assert cfg_reaffirm["engine.active_profile"] == "very_aggressive"
        assert cfg_reaffirm["engine.max_memory_global"] == "72GB"
        assert cfg_reaffirm["global.cpu_max_workers"] == 30

        # test_override.ini [engine] active_profile = fair takes precedence over default_dag profile
        test_ov_dir = self.tmp_path / "dag_profiles_test_ov"
        test_ov_dir.mkdir(parents=True, exist_ok=True)
        (test_ov_dir / "test_override.ini").write_text("[engine]\nactive_profile = fair\n", encoding="utf-8")
        cfg_test_ov = load_config(ini_dir_name=dag_ini_dir.as_posix(), override_dir_name=test_ov_dir.as_posix())
        assert cfg_test_ov["engine.active_profile"] == "fair"
        assert cfg_test_ov["engine.max_memory_global"] == "4GB"
        assert cfg_test_ov["global.cpu_max_workers"] == 2

        # Fail-Fast when [dags.<dag>].engine_profile references an unknown profile
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*missing_dag_profile"):
            load_config(ini_dir_name=dag_ini_dir.as_posix(), override_dir_name=dag_ov_dir.as_posix(), dag_name="broken_dag")