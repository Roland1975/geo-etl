# tests/tool/devex_cli/mixin_devex_cli.py

from pathlib import Path
from typing import Any, List, Tuple

from tests.base_test import BaseGeoETLTest


class DevexCliSuiteMixin(BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-35] Shared fixtures for DevEx CLI override and validation export tests."""

    EXECUTION_ORDER: List[Any] = [
        {"idx": 0, "id": "ingest_overture_transit"},
        {"idx": 12, "id": "filter_entity_store"},
    ]

    def setup_mock_ini_environment(self) -> Tuple[Path, Path, str, str]:
        ini_dir = self.tmp_path / "ini"
        ini_dir.mkdir(parents=True, exist_ok=True)
        runs_dir = self.tmp_path / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)

        (ini_dir / "00_global.ini").write_text(
            "[global]\n"
            "active_toi = uccle_commune\n"
            "toi_uccle_commune = [4.3100, 50.7600, 4.4000, 50.8300]\n"
            "halo_buffer_km = 0.0\n"
            "output_base_dir = data/runs\n",
            encoding="utf-8",
        )
        ingest_raw = (
            "[ingest_overture_transit]\n"
            "enabled = True\n"
            "depends_on = []\n"
            "overture_release = 2026-10-21.0\n"
            "overture_source_dataset = uccle_commune\n"
        )
        (ini_dir / "ingest_overture_transit.ini").write_text(ingest_raw, encoding="utf-8")

        filter_raw = (
            "[filter_entity_store]\n"
            "enabled = True\n"
            'depends_on = ["ingest_overture_transit"]\n'
            "load_ingest_overture_transit_current_run = True\n"
            "fallback_ingest_overture_transit_dir = data/in/ingest_overture_transit_stable\n"
            "fallback_dir = data/in/filter_entity_store_stable\n"
        )
        (ini_dir / "filter_entity_store.ini").write_text(filter_raw, encoding="utf-8")
        return ini_dir, runs_dir, ingest_raw, filter_raw