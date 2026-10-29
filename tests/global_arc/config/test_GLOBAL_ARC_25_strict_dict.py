# tests/global_arc/config/test_GLOBAL_ARC_25_strict_dict.py
# VERSION ID: 01

import pytest

from config.settings import StrictConfig
from tests.base_test import BaseGeoETLTest
from tests.global_arc.config.mixin_config import ConfigSuiteMixin


class TestGlobalArc25StrictDict(ConfigSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-25] Validates that missing keys raise KeyError and .get() raises AttributeError."""

    def test_GLOBAL_ARC_25_strict_config_fail_fast_and_forbid_get(self) -> None:
        config = StrictConfig({"existing.key": 42})
        assert config["existing.key"] == 42

        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*missing\.key"):
            _ = config["missing.key"]

        with pytest.raises(AttributeError, match=r"\[GLOBAL-ARC-25\].*Permissive \.get\(\) is strictly forbidden"):
            config.get("existing.key")