# tests/global_arc/time_capsule/mixin_time_capsule.py
# VERSION ID: 03

from pathlib import Path
from typing import Tuple, Dict, Any

from tests.base_test import BaseGeoETLTest


class TimeCapsuleSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-4] & [GLOBAL-ARC-28] Shared fixtures for Time Capsule tests."""

    EXPECTED_HTML_FILES = (
        "pipeline.html",
        "specs.html",
        "parquet_contracts.html",
        "configuration.html",
        "README.html",
        *tuple(f"{g.stem}.html" for g in sorted(Path("docs/guides").glob("*.md"))),
    )

    def make_run_dir(self, name: str = "ISO_TEST") -> Path:
        run_dir = self.tmp_path / "runs" / name
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir

    @staticmethod
    def mock_yaml_payloads() -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
        return (
            {"document": {"title": "Test Pipeline"}, "steps": []},
            {"document": {"title": "Test Specs"}, "specifications": []},
            {"document": {"title": "Test Contracts"}, "contracts": []},
        )
