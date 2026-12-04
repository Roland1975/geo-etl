# tests/reg/ingest_and_divisions/test_REG_GEN_DAT_01_gtfs_profiles_and_polygons.py

import re
from unittest.mock import patch
import pytest

from core.utils.utils_execution import (
    compute_gtfs_bundle_fingerprint,
    load_gtfs_profiles_cfg,
    load_gtfs_prune_polygons_cfg,
    resolve_active_gtfs_profile,
)
from tests.base_test import BaseGeoETLTest
from tools.mixins.audit_workspace.mixin_csv_sovereignty_auditor import CsvSovereigntyAuditorMixin


class TestRegGenDat01GtfsProfilesAndPolygons(BaseGeoETLTest):
    """[REG-GEN-DAT-01] Verifies declarative GTFS pruning polygons, temporal profiles, transitional INI parity & bundle hash."""

    def test_REG_GEN_DAT_01_gtfs_profiles_and_polygons(self) -> None:
        # 1) Load real SSOT CSV tables & verify BE_NATIONAL SHA-256 strict parity with legacy INI WKT
        polygons = load_gtfs_prune_polygons_cfg(self.config)
        profiles = load_gtfs_profiles_cfg(self.config)
        assert set(polygons.keys()) == {"BE_NATIONAL", "BE_CROSSBORDER_HALO"}
        assert set(profiles.keys()) == {
            "weekday_peak_0800",
            "weekday_offpeak_1400",
            "weekend_sat_1100",
            "be_crossborder_peak_0800",
            "be_fr_nord_peak_0800",
            "be_nl_limburg_peak_0800",
            "be_de_aachen_peak_0800",
            "benelux_corridor_peak_0800",
            "benelux_fr_de__gtfs_peak",
            "benelux_fr_de__gtfs_offpeak",
        }
        assert profiles["weekday_peak_0800"]["osm_bundle_id"] == "be_national"
        assert profiles["be_crossborder_peak_0800"]["osm_bundle_id"] == "be_lu_crossborder"
        assert profiles["weekend_sat_1100"]["enabled"] is False
        assert profiles["benelux_fr_de__gtfs_peak"]["osm_bundle_id"] == "benelux_fr_de__osm"
        assert profiles["be_fr_nord_peak_0800"]["enabled"] is False
        assert profiles["be_fr_nord_peak_0800"]["osm_bundle_id"] == "be_fr_nord"
        expected_sha = "5f8be33aff03c6dbb6bef280e145c5de9d5d017ecea8d25b0bd5f05503910197"
        assert polygons["BE_NATIONAL"]["polygon_wkt_sha256"] == expected_sha

        peak_ref_date = str(profiles["benelux_fr_de__gtfs_peak"]["transit_reference_date"])
        offpeak_ref_date = str(profiles["benelux_fr_de__gtfs_offpeak"]["transit_reference_date"])
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", peak_ref_date) and peak_ref_date == offpeak_ref_date

        # 2) Active profile resolution & transit_reference_datetime enrichment
        active = resolve_active_gtfs_profile(self.config)
        assert active["profile_id"] == "benelux_fr_de__gtfs_peak"
        assert active["transit_reference_datetime"] == f"{peak_ref_date}T08:00"
        assert active["prune_polygon_scope"] == "BE_CROSSBORDER_HALO"
        assert active["polygon_wkt_sha256"] == polygons["BE_CROSSBORDER_HALO"]["polygon_wkt_sha256"]
        with pytest.raises(ValueError, match="REG-GEN-DAT-01"):
            resolve_active_gtfs_profile(self.config, profile_id_override="weekend_sat_1100")

        # 3) Temporal invariance of compute_gtfs_bundle_fingerprint (time excluded, date/window included)
        h_peak, m_peak = compute_gtfs_bundle_fingerprint(self.config, profile_id_override="benelux_fr_de__gtfs_peak")
        h_offpeak, m_offpeak = compute_gtfs_bundle_fingerprint(self.config, profile_id_override="benelux_fr_de__gtfs_offpeak")
        assert h_peak == h_offpeak and m_peak == m_offpeak
        assert "transit_reference_time" not in m_peak and m_peak["transit_reference_date"] == peak_ref_date

        # 3b) Traced WARNING [REG-GTFS-01] on operator resolution fallback to gtfs_release
        empty_gtfs = self.tmp_path / "empty_gtfs_root"
        (empty_gtfs / "active" / "gtfs_normalized").mkdir(parents=True, exist_ok=True)
        cfg_fb = dict(self.config, **{"global.infra_prepared_dir": empty_gtfs.as_posix()})
        with patch("core.utils.execution.exec_gtfs_profiles.logger.warning") as m_warn:
            _, m_fb = compute_gtfs_bundle_fingerprint(cfg_fb, profile_id_override="benelux_fr_de__gtfs_peak")
            assert m_warn.called and "[REG-GTFS-01]" in str(m_warn.call_args.args[0])
            assert "gtfs_release" in m_fb and "operators_resolved" not in m_fb

        # 4) Active Silver offpeak profile & Fail-Fast rejections on unknown/disabled/out-of-country profiles
        off_prof = resolve_active_gtfs_profile(self.config, profile_id_override="benelux_fr_de__gtfs_offpeak")
        assert off_prof["profile_id"] == "benelux_fr_de__gtfs_offpeak"
        assert off_prof["transit_reference_date"] == peak_ref_date
        assert off_prof["prune_polygon_scope"] == "BE_CROSSBORDER_HALO"
        assert off_prof["enabled"] is True
        assert profiles["weekday_peak_0800"]["enabled"] is False
        assert profiles["be_crossborder_peak_0800"]["enabled"] is False

        with pytest.raises(KeyError, match="REG-GEN-DAT-01"):
            resolve_active_gtfs_profile(self.config, profile_id_override="ghost_profile")

        cfg_country = dict(self.config)
        cfg_country["global.active_countries"] = ["FR"]
        assert resolve_active_gtfs_profile(cfg_country)["profile_id"] == "benelux_fr_de__gtfs_peak"
        h_ref, m_ref = compute_gtfs_bundle_fingerprint(dict(self.config, **{"global.active_countries": ["*", "BE"]}), operators_resolved=[])
        for c_list in (["*", "BE", "LU"], ["*", "LU"], ["FR"]):
            h_alt, m_alt = compute_gtfs_bundle_fingerprint(dict(self.config, **{"global.active_countries": c_list}), operators_resolved=[])
            assert h_alt == h_ref and m_alt == m_ref

        for purged_k in (
            "global.transit_reference_date", "global.transit_reference_time", "global.gtfs_prune_polygon_wkt",
            "global.gtfs_min_stops_per_trip", "global.gtfs_calendar_patch_start_date",
            "global.gtfs_calendar_patch_end_date", "global.gtfs_base_dir", "global.gtfs_root_dir",
        ):
            assert purged_k not in self.config

        # 5) Corrupted temporary CSVs validation (polygons & profiles)
        valid_poly_hdr = "prune_polygon_scope,country_iso2,polygon_wkt,description,enabled,contract_ref,code_entrypoint\n"
        valid_poly_row = 'BE_NATIONAL,BE,"POLYGON((2.4 51.1, 6.5 51.1, 6.5 49.4, 2.4 49.4, 2.4 51.1))",BE box,true,NONE,NONE\n'
        valid_prof_hdr = "profile_id,country_iso2,transit_reference_date,transit_reference_time,prune_polygon_scope,gtfs_min_stops_per_trip,calendar_patch_start_date,calendar_patch_end_date,stop_times_window,osm_bundle_id,enabled,contract_ref,code_entrypoint\n"

        poly_csv = self.tmp_path / "poly.csv"
        prof_csv = self.tmp_path / "prof.csv"
        cfg_tmp = dict(self.config)
        cfg_tmp["global.gtfs_prune_polygons_cfg_csv"] = poly_csv.as_posix()
        cfg_tmp["global.gtfs_profiles_cfg_csv"] = prof_csv.as_posix()

        bad_poly_rows = [
            'BE_NATIONAL,BE,"POINT(4.35 50.85)",not poly,true,NONE,NONE\n',
            valid_poly_row + valid_poly_row,
            'BE_NATIONAL,bel,"POLYGON((2.4 51.1, 6.5 51.1, 6.5 49.4, 2.4 49.4, 2.4 51.1))",bad iso,true,NONE,NONE\n',
        ]
        for bad_body in bad_poly_rows:
            poly_csv.write_text(valid_poly_hdr + bad_body, encoding="utf-8")
            with pytest.raises(ValueError, match="REG-GEN-DAT-01"):
                load_gtfs_prune_polygons_cfg(cfg_tmp)

        poly_csv.write_text(valid_poly_hdr + valid_poly_row, encoding="utf-8")
        bad_prof_rows = [
            "p1,BE,2026-99-99,08:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\n",
            "p1,BE,2026-10-13,25:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\n",
            "p1,BE,2026-10-13,08:00,BE_NATIONAL,1,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\n",
            "p1,BE,2026-10-13,08:00,BE_NATIONAL,2,20301231,20250101,ALL_DAY,be_national,true,NONE,NONE\n",
            "p1,BE,2026-10-13,08:00,BE_NATIONAL,2,20250101,20301231,14:00-08:00,be_national,true,NONE,NONE\n",
            "p1,BE,2026-10-13,08:00,GHOST_SCOPE,2,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\n",
            "p1,BE,2026-10-13,08:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\n"
            "p1,BE,2026-10-14,08:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\n",
            "p1,bel,2026-10-13,08:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\n",
            "p1,BE,2026-10-13,08:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,BAD-BUNDLE,true,NONE,NONE\n",
        ]
        for bad_body in bad_prof_rows:
            prof_csv.write_text(valid_prof_hdr + bad_body, encoding="utf-8")
            with pytest.raises(ValueError, match="REG-GEN-DAT-01"):
                load_gtfs_profiles_cfg(cfg_tmp)

        prof_csv.write_text(
            valid_prof_hdr + "disabled_prof,BE,2026-10-13,08:00,BE_NATIONAL,2,20250101,20301231,ALL_DAY,be_national,false,NONE,NONE\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="REG-GEN-DAT-01"):
            resolve_active_gtfs_profile(cfg_tmp, profile_id_override="disabled_prof")

        # 6) CsvSovereigntyAuditorMixin broken FK gtfs_profiles_cfg.prune_polygon_scope -> gtfs_prune_polygons_cfg
        sim = self.tmp_path / "sim_gtfs_fk"
        (sim / "config/csv").mkdir(parents=True)
        (sim / "config/csv/gtfs_prune_polygons_cfg.csv").write_text(valid_poly_hdr + valid_poly_row, encoding="utf-8")
        (sim / "config/csv/gtfs_profiles_cfg.csv").write_text(
            valid_prof_hdr + "p1,BE,2026-10-13,08:00,GHOST_SCOPE,2,20250101,20301231,ALL_DAY,be_national,true,NONE,NONE\n",
            encoding="utf-8",
        )
        fk_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim)
        assert any("gtfs_profiles_cfg.prune_polygon_scope -> gtfs_prune_polygons_cfg" in e for e in fk_errs), f"Got {fk_errs}"
