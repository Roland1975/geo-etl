# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_25_max_threads.py
# VERSION ID: 02

import pytest

from config.settings import StrictConfig
from core.utils.utils_execution import get_max_threads
from tests.base_test import BaseGeoETLTest


class TestGlobalArc25MaxThreads(BaseGeoETLTest):
    """[GLOBAL-ARC-25] Ensures get_max_threads raises a KeyError natively when global.max_threads is missing."""

    def test_GLOBAL_ARC_25_get_max_threads_fail_fast(self) -> None:
        config = StrictConfig()
        with pytest.raises(KeyError, match="GLOBAL-ARC-25"):
            get_max_threads(config)

        config["global.max_threads"] = 8
        assert get_max_threads(config) == 8