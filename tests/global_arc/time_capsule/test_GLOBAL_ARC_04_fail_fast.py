# tests/global_arc/time_capsule/test_GLOBAL_ARC_04_fail_fast.py
# VERSION ID: 01

from unittest.mock import patch
import pytest

from main import freeze_run_artifacts
from tests.base_test import BaseGeoETLTest
from tests.global_arc.time_capsule.mixin_time_capsule import TimeCapsuleSuiteMixin


class TestGlobalArc04FailFast(TimeCapsuleSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-04] Validates that missing mandatory Time Capsule artifacts trigger a Fail-Fast FileNotFoundError."""

    def test_GLOBAL_ARC_04_time_capsule_fail_fast(self) -> None:
        run_dir = self.make_run_dir("ISO_TEST_FAIL")

        with patch("main.build_consolidated_yaml", return_value={}):
            with patch("main.ParquetContractValidator._load_yaml", return_value={}):
                with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-4\].*obligatoire"):
                    freeze_run_artifacts(run_dir, self.config, "v1.10")