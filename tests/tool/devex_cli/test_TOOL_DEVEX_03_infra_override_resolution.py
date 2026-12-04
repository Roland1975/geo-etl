# tests/tool/devex_cli/test_TOOL_DEVEX_03_infra_override_resolution.py

import logging
from pathlib import Path
import re
import shutil
import subprocess
from unittest.mock import patch
import pytest

from config.settings import load_config
from tests.base_test import BaseGeoETLTest
from tools.build_transit_baseline import TransitBaselineTool
from tools.mixins.build_transit_baseline.mixin_gtfs_pruner import GtfsPrunerMixin


class TestToolDevex03InfraOverrideResolution(BaseGeoETLTest):
    """[TOOL-DEVEX-03], [GLOBAL-ARC-52], [REG-VAL-06] & [GLOBAL-ARC-32] INFRA override parity, clean-overrides & Silver GTFS case fallback."""

    def test_TOOL_DEVEX_03_infra_override_resolution_and_silver_case_fallback(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        sb = self.tmp_path / "infra_ov_sb"
        shutil.copytree(Path("config/ini"), sb / "config/ini")
        ov_dir = sb / "override"
        ov_dir.mkdir(parents=True, exist_ok=True)
        (ov_dir / ".gitkeep").write_text("", encoding="utf-8")

        # 1) Without INFRA_* override (even with an ISO_* override present): BASE_INI_ONLY
        (ov_dir / "ISO_20261126235959_override.ini").write_text(
            '[global]\nactive_toi = brussels\nactive_gtfs_profile = "weekday_peak_0800"\nactive_osm_bundle = "be_national"\n',
            encoding="utf-8",
        )
        caplog.set_level(logging.INFO)
        caplog.clear()
        tool_base = TransitBaselineTool(root_dir=sb)
        assert tool_base.config["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_peak"
        assert tool_base.config["global.active_osm_bundle"] == "benelux_fr_de__osm"
        expected_osm_release = str(load_config(ini_dir_name="ini", apply_override=False)["global.osm_release"])
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", expected_osm_release)
        assert tool_base.config["global.osm_release"] == expected_osm_release
        assert any(
            "[GLOBAL-ARC-52]" in r.message and "[REG-VAL-06]" in r.message and "override=BASE_INI_ONLY" in r.message
            for r in caplog.records
        )

        # 2) Two INFRA_* overrides + newer ISO_* override -> strictly resolves latest INFRA_*
        ov_old = ov_dir / "INFRA_20261125000000_override.ini"
        ov_new = ov_dir / "INFRA_20261126120000_override.ini"
        ov_old.write_text(
            '[global]\nactive_toi = arlon\nactive_gtfs_profile = "benelux_fr_de__gtfs_peak"\n',
            encoding="utf-8",
        )
        ov_new.write_text(
            '[global]\nactive_toi = arlon_luxembourg\nactive_gtfs_profile = "benelux_fr_de__gtfs_offpeak"\n',
            encoding="utf-8",
        )
        caplog.clear()
        tool_ov = TransitBaselineTool(root_dir=sb)
        assert tool_ov.config["global.active_toi"] == "arlon_luxembourg"
        assert tool_ov.config["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_offpeak"
        assert any(
            "[GLOBAL-ARC-52]" in r.message
            and "[REG-VAL-06]" in r.message
            and f"override={ov_new.resolve().as_posix()}" in r.message
            for r in caplog.records
        )

        # Verify execute(infra_check=True) forwards the INFRA-merged config to run_infra_check
        with patch.object(TransitBaselineTool, "run_infra_check", return_value={"ok": True}) as mock_check:
            tool_ov.execute(infra_check=True)
            assert mock_check.call_count == 1
            passed_cfg = mock_check.call_args.args[0]
            assert passed_cfg["global.active_toi"] == "arlon_luxembourg"
            assert passed_cfg["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_offpeak"

        # 3) Verify make -n clean-overrides command and preservation of override/.gitkeep
        proc = subprocess.run(
            ["make", "-n", "clean-overrides"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "rm -f override/*_override.ini" in proc.stdout
        assert Path("override/.gitkeep").is_file()

        # 4) Verify Silver lowercase GTFS folder fallback (Mobiliteit_LU -> mobiliteit_lu)
        gtfs_src = sb / "gtfs_normalized"
        lu_lower = gtfs_src / "mobiliteit_lu"
        lu_lower.mkdir(parents=True, exist_ok=True)
        (lu_lower / "stops.txt").write_text("stop_id,stop_name,stop_lat,stop_lon\nL1,Lux,49.61,6.13\n", encoding="utf-8")
        staging_dir = sb / "gtfs_staging"
        GtfsPrunerMixin._unzip_and_set_permissions(gtfs_src, {"Mobiliteit_LU": "Mobiliteit_LU"}, target_dir=staging_dir)
        assert (staging_dir / "Mobiliteit_LU" / "stops.txt").is_file()
