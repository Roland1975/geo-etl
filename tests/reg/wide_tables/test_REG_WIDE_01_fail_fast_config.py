# tests/reg/wide_tables/test_REG_WIDE_01_fail_fast_config.py
# VERSION ID: 01

import pytest

from config.settings import StrictConfig
from core.parquet_contracts import ParquetContractValidator
from core.utils_stats import get_theme_dimensions
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide01FailFastConfig(WideTablesSuiteMixin, BaseGeoETLTest):
    """[REG-WIDE-01] & [GLOBAL-ARC-25] Validates Fail-Fast StrictConfig checks on missing accessibility_targets[cite: 1]."""

    def test_REG_WIDE_01_fail_fast_missing_config_keys(self) -> None:
        incomplete_cfg = StrictConfig(self.config)
        del incomplete_cfg["build_context_store_res10.accessibility_targets"]
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*accessibility_targets"):
            ParquetContractValidator.get_accessibility_flag_columns(incomplete_cfg)

        incomplete_stats_cfg = StrictConfig(self.config)
        del incomplete_stats_cfg["global.cube_theme_dimensions"]
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*cube_theme_dimensions"):
            get_theme_dimensions(incomplete_stats_cfg)