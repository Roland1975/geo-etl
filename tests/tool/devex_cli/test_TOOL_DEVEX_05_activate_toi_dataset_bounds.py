# tests/tool/devex_cli/test_TOOL_DEVEX_05_activate_toi_dataset_bounds.py
# VERSION ID: 02

import pytest

from config.settings import load_config
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.toggle_aliases import generate_override_file


class TestToolDevex05ActivateToiDatasetBounds(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-05] & [GLOBAL-CFG-2] Validates spatial BBOX inclusion guardrail (toi <= dataset) and automatic dataset deduction in make activate."""

    def test_TOOL_DEVEX_05_activate_toi_dataset_bbox_inclusion_guard(self) -> None:
        ini_dir, runs_dir, _, _ = self.setup_mock_ini_environment()
        (ini_dir / "00_global.ini").write_text(
            "[global]\n"
            "active_toi = uccle_churchill\n"
            "toi_uccle_churchill = [4.3400, 50.8080, 4.3750, 50.8180]\n"
            "toi_uccle_commune = [4.3100, 50.7600, 4.4000, 50.8300]\n"
            "toi_brussels = [4.2200, 50.7000, 4.5200, 50.9300]\n",
            encoding="utf-8",
        )
        (ini_dir / "ingest_overture_transit.ini").write_text(
            "[ingest_overture_transit]\n"
            "enabled = True\n"
            "depends_on = []\n"
            "overture_release = 2026-10-21.0\n"
            "overture_source_dataset = uccle_churchill\n",
            encoding="utf-8",
        )

        with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
            generate_override_file(
                {"ingest_overture_transit"},
                self.EXECUTION_ORDER,
                ini_dir_name=ini_dir.as_posix(),
                override_dir=self.tmp_path / "ov_err_bru",
                toi_override="brussels",
                dataset_override="uccle_churchill",
                runs_base_dir=runs_dir,
            )

        with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
            generate_override_file(
                {"ingest_overture_transit"},
                self.EXECUTION_ORDER,
                ini_dir_name=ini_dir.as_posix(),
                override_dir=self.tmp_path / "ov_err_uc",
                toi_override="uccle_commune",
                dataset_override="uccle_churchill",
                runs_base_dir=runs_dir,
            )

        ov_bru_explicit_dir = self.tmp_path / "ov_bru_explicit"
        ov_bru_explicit = generate_override_file(
            {"ingest_overture_transit"},
            self.EXECUTION_ORDER,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_bru_explicit_dir,
            toi_override="brussels",
            dataset_override="brussels",
            runs_base_dir=runs_dir,
        )
        txt_explicit = ov_bru_explicit.read_text(encoding="utf-8")
        assert "active_toi = brussels" in txt_explicit
        assert "overture_source_dataset = brussels" in txt_explicit

        ov_bru_auto_dir = self.tmp_path / "ov_bru_auto"
        ov_bru_auto = generate_override_file(
            {"ingest_overture_transit"},
            self.EXECUTION_ORDER,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_bru_auto_dir,
            toi_override="brussels",
            dataset_override=None,
            runs_base_dir=runs_dir,
        )
        txt_auto = ov_bru_auto.read_text(encoding="utf-8")
        assert "active_toi = brussels" in txt_auto
        assert "overture_source_dataset = brussels" in txt_auto
        merged_auto = load_config(
            ini_dir_name=ini_dir.as_posix(),
            override_dir_name=ov_bru_auto_dir.as_posix(),
            apply_override=True,
        )
        assert merged_auto["global.active_toi"] == "brussels"
        assert merged_auto["ingest_overture_transit.overture_source_dataset"] == "brussels"

        ov_sub_dir = self.tmp_path / "ov_sub_in_bru"
        ov_sub = generate_override_file(
            {"ingest_overture_transit"},
            self.EXECUTION_ORDER,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=ov_sub_dir,
            toi_override="uccle_churchill",
            dataset_override="brussels",
            runs_base_dir=runs_dir,
        )
        txt_sub = ov_sub.read_text(encoding="utf-8")
        assert "active_toi = uccle_churchill" in txt_sub
        assert "overture_source_dataset = brussels" in txt_sub

        with pytest.raises(KeyError, match=r"\[GLOBAL-CFG-2\] \[TOOL-DEVEX-05\]"):
            generate_override_file(
                {"ingest_overture_transit"},
                self.EXECUTION_ORDER,
                ini_dir_name=ini_dir.as_posix(),
                override_dir=self.tmp_path / "ov_err_unknown_ds",
                toi_override="uccle_churchill",
                dataset_override="unknown_dataset_xyz",
                runs_base_dir=runs_dir,
            )
