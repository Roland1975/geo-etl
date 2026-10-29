# tests/global_arc/config/mixin_config.py
# VERSION ID: 01

from pathlib import Path
from typing import Tuple

from tests.base_test import BaseGeoETLTest


class ConfigSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-25] & [GLOBAL-CFG-1] Shared INI fragment and override builders for configuration tests."""

    def setup_ini_and_override_dirs(self) -> Tuple[Path, Path, Path]:
        frag_global = self.tmp_path / "00_global.ini"
        frag_stage = self.tmp_path / "10_build_entity_store.ini"
        override_dir = self.tmp_path / "override"
        override_dir.mkdir(parents=True, exist_ok=True)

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
            encoding="utf-8",
        )
        frag_stage.write_text(
            "[build_entity_store]\n"
            "enabled = True\n"
            "load_ingest_overture_transit_current_run = True\n",
            encoding="utf-8",
        )
        return frag_global, frag_stage, override_dir

    @staticmethod
    def has_inline_comment(line: str) -> bool:
        in_single = False
        in_double = False
        for ch in line:
            if ch == "'" and not in_double:
                in_single = not in_single
            elif ch == '"' and not in_single:
                in_double = not in_double
            elif ch in (";", "#") and not in_single and not in_double:
                return True
        return False