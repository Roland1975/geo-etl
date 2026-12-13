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
            "overture_release = 2026-10-21.0\n"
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
        assert merged_auto["global.overture_source_dataset"] == "brussels"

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
            'metric_crs = "EPSG:3035"\n'
            "halo_buffer_km = 0.0\n"
            'active_osm_bundle = "be_national"\n'
            "toi_arlon_luxembourg = [5.7500, 49.5500, 6.2200, 49.7500]\n"
            "toi_benelux_border_corridor = [1.8000, 49.3000, 6.9500, 51.8000]\n",
            encoding="utf-8",
        )
        cb_order = [{"idx": 0, "id": "ingest_overture_transit"}]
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
            ov_cb = generate_override_file(
                {"ingest_overture_transit"},
                cb_order,
                ini_dir_name=ini_dir.as_posix(),
                override_dir=ov_cb_dir,
                toi_override="arlon_luxembourg",
                dataset_override=ds_ok,
                runs_base_dir=runs_dir,
            )
            merged_cb = load_config(ini_dir_name=ini_dir.as_posix(), override_dir_name=ov_cb_dir.as_posix(), apply_override=True)
            assert merged_cb["global.overture_source_dataset"] == ds_ok
            assert merged_cb["global.metric_crs"] == "EPSG:3035"
            assert merged_cb["global.halo_buffer_km"] == 15.0
            assert merged_cb["global.active_countries"] == ["*", "BE", "LU"]
            assert merged_cb["global.default_region_scope"] == "BE-WAL"
            assert merged_cb["global.active_osm_bundle"] == "benelux_fr_de__osm"
            assert merged_cb["global.active_gtfs_profile"] == "benelux_fr_de__gtfs_peak"
            assert merged_cb["global.valhalla_health_probe_origin_lat"] == 49.6808
            ov_cb_txt = ov_cb.read_text(encoding="utf-8")
            assert "[probe_regional_macro_routes]" not in ov_cb_txt and "[ingest_overture_transit]" not in ov_cb_txt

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
        # 4-field EXPORTS run_id_fields (incl. catalog_version=v1.0) fallback resolution on stages 30-40
        exp_ini = '[dags]\nregistry = ["iso", "exports"]\ndefault_dag = iso\n[exports_dag]\nexecution_order = [{"idx": 10, "id": "exp_build_canonical_packs"}, {"idx": 30, "id": "exp_assemble_portal_kits_and_map"}]\n[dags.exports]\nprefix = EXP\norder_key = exports_dag.execution_order\nrun_id_fields = ["global.overture_release", "global.overture_source_dataset", "global.active_toi", "exp_build_canonical_packs.catalog_version"]\nrequires_infra_preflight = false\nrequires_overture_preflight = false\nrequires_footprint_preflight = false\nrequires_iso_parent_preflight = true\n[exp_build_canonical_packs]\nenabled = True\ndepends_on = []\ncatalog_version = "v1.0"\n[exp_assemble_portal_kits_and_map]\nenabled = True\ndepends_on = ["exp_build_canonical_packs"]\nload_exp_build_canonical_packs_current_run = True\n'
        (ini_dir / "03_exports.ini").write_text(exp_ini, encoding="utf-8")
        exp_prev = runs_dir / "exports" / "EXP_20261213T200022_2026-10-21.0_benelux_border_corridor_arlon_luxembourg_v1.0"
        (exp_prev / "10_exp_build_canonical_packs").mkdir(parents=True, exist_ok=True)
        (exp_prev / "release_v1.0" / "data").mkdir(parents=True, exist_ok=True)
        (exp_prev / "release_v1.0" / "data" / "p.parquet").write_bytes(b"PAR1")
        ov_exp_txt = generate_override_file({"exp_assemble_portal_kits_and_map"}, [{"idx": 10, "id": "exp_build_canonical_packs"}, {"idx": 30, "id": "exp_assemble_portal_kits_and_map"}], ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov_exp_30", toi_override="arlon_luxembourg", dataset_override="benelux_border_corridor", runs_base_dir=runs_dir, dag_name="exports").read_text(encoding="utf-8")
        assert exp_prev.name in ov_exp_txt and "load_exp_build_canonical_packs_current_run = false" in ov_exp_txt
