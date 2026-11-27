# tests/tool/devex_cli/test_TOOL_DEVEX_05_activate_toi_dataset_bounds.py

import math
from pathlib import Path
import pytest

from config.settings import load_config
from core.utils.utils_geometry import compute_halo_bbox
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.mixins.batch_scheduler.mixin_batch_runs import BatchRunsMixin
from tools.toggle_aliases import generate_override_file


class TestToolDevex05ActivateToiDatasetBounds(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-05], [GLOBAL-CFG-2] & [GLOBAL-DEF-TOI] Validates spatial BBOX inclusion guardrail (toi <= dataset) and automatic dataset deduction in make activate."""

    def test_TOOL_DEVEX_05_activate_toi_dataset_bbox_inclusion_guard(self) -> None:
        ini_dir, runs_dir, _, _ = self.setup_mock_ini_environment()
        (ini_dir / "00_global.ini").write_text(
            "[global]\n"
            "active_toi = uccle_churchill\n"
            "halo_buffer_km = 0.0\n"
            "toi_uccle_churchill = [4.3400, 50.8080, 4.3750, 50.8180]\n"
            "toi_uccle_commune = [4.3100, 50.7600, 4.4000, 50.8300]\n"
            "toi_brussels = [4.2200, 50.7000, 4.5200, 50.9300]\n"
            "toi_arlon = [5.6750, 49.6150, 5.9250, 49.7500]\n",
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

        # Halo envelope mathematics: 0.0 km exact parity, 15.0 km analytical expansion, negative rejected
        bru_bbox = [4.2200, 50.7000, 4.5200, 50.9300]
        assert compute_halo_bbox(bru_bbox, 0.0) == bru_bbox
        arlon_lu = [5.7500, 49.5500, 6.2200, 49.7500]
        halo_15 = compute_halo_bbox(arlon_lu, 15.0)
        d_lat_exp = 15.0 / 111.132
        d_lon_exp = 15.0 / (111.320 * math.cos(math.radians(0.5 * (49.5500 + 49.7500))))
        assert halo_15 == pytest.approx([5.7500 - d_lon_exp, 49.5500 - d_lat_exp, 6.2200 + d_lon_exp, 49.7500 + d_lat_exp])
        with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
            compute_halo_bbox(arlon_lu, -1.0)

        # Cross-border halo guard (toi + 15.0 km <= dataset) & perimeter propagation
        (ini_dir / "02_crossborder_perimeters.ini").write_text(
            "[global]\n"
            'perimeters_toi_cfg_csv = "config/csv/perimeters_toi_cfg.csv"\n'
            'metric_crs = "EPSG:3812"\n'
            "halo_buffer_km = 0.0\n"
            'active_osm_bundle = "be_national"\n'
            "toi_arlon_luxembourg = [5.7500, 49.5500, 6.2200, 49.7500]\n"
            "toi_benelux_border_corridor = [1.8000, 49.3000, 6.9500, 51.8000]\n",
            encoding="utf-8",
        )
        (ini_dir / "probe_regional_macro_routes.ini").write_text(
            "[probe_regional_macro_routes]\nenabled = True\ndepends_on = []\ncentral_hub_lat = 50.8456\ncentral_hub_lon = 4.3571\n",
            encoding="utf-8",
        )
        cb_order = [{"idx": 0, "id": "ingest_overture_transit"}, {"idx": 36, "id": "probe_regional_macro_routes"}]
        with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
            generate_override_file(
                {"ingest_overture_transit"},
                cb_order,
                ini_dir_name=ini_dir.as_posix(),
                override_dir=self.tmp_path / "ov_err_arlon_halo",
                toi_override="arlon_luxembourg",
                dataset_override="arlon",
                runs_base_dir=runs_dir,
            )

        for ds_ok in ("arlon_luxembourg", "benelux_border_corridor"):
            ov_cb_dir = self.tmp_path / f"ov_cb_ok_{ds_ok}"
            generate_override_file(
                {"ingest_overture_transit", "probe_regional_macro_routes"},
                cb_order,
                ini_dir_name=ini_dir.as_posix(),
                override_dir=ov_cb_dir,
                toi_override="arlon_luxembourg",
                dataset_override=ds_ok,
                runs_base_dir=runs_dir,
            )
            merged_cb = load_config(ini_dir_name=ini_dir.as_posix(), override_dir_name=ov_cb_dir.as_posix(), apply_override=True)
            assert merged_cb["ingest_overture_transit.overture_source_dataset"] == ds_ok
            assert merged_cb["global.metric_crs"] == "EPSG:3035"
            assert merged_cb["global.halo_buffer_km"] == 15.0
            assert merged_cb["global.active_countries"] == ["*", "BE", "LU"]
            assert merged_cb["global.default_region_scope"] == "BE-WAL"
            assert merged_cb["global.active_osm_bundle"] == "benelux_fr_de__osm"
            assert merged_cb["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_peak"
            assert merged_cb["global.valhalla_health_probe_origin_lat"] == 49.6808
            assert merged_cb["probe_regional_macro_routes.central_hub_lat"] == 49.6116

        # Dynamic cross-border run triplet extraction without hardcoded KNOWN_TOI_SLUGS
        cb_run = Path("ISO_20261125T200000_2026-10-21.0_benelux_border_corridor_arlon_luxembourg")
        assert BatchRunsMixin.extract_run_triplet(cb_run) == ("2026-10-21.0", "benelux_border_corridor", "arlon_luxembourg")

        # Macro-regional datalake dataset via global.overture_datalake_bbox (parity with logic_overture_fetch_raw)
        cb_ini_base = (ini_dir / "02_crossborder_perimeters.ini").read_text(encoding="utf-8")
        (ini_dir / "02_crossborder_perimeters.ini").write_text(
            cb_ini_base + "overture_datalake_bbox = [1.8000, 49.3000, 6.9500, 51.8000]\n", encoding="utf-8"
        )
        for toi_dl in ("brussels", "arlon_luxembourg"):
            ov_dl = generate_override_file(
                {"ingest_overture_transit"}, cb_order, ini_dir_name=ini_dir.as_posix(),
                override_dir=self.tmp_path / f"ov_dl_{toi_dl}", toi_override=toi_dl, dataset_override="datalake", runs_base_dir=runs_dir,
            )
            assert "overture_source_dataset = datalake" in ov_dl.read_text(encoding="utf-8")
        (ini_dir / "02_crossborder_perimeters.ini").write_text(
            cb_ini_base + "overture_datalake_bbox = [4.2000, 50.7000, 4.5500, 50.9500]\n", encoding="utf-8"
        )
        with pytest.raises(ValueError, match=r"\[GLOBAL-CFG-2\].*\[TOOL-DEVEX-05\]"):
            generate_override_file(
                {"ingest_overture_transit"}, cb_order, ini_dir_name=ini_dir.as_posix(),
                override_dir=self.tmp_path / "ov_dl_err", toi_override="arlon_luxembourg", dataset_override="datalake", runs_base_dir=runs_dir,
            )
