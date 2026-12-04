# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_canonical_footprint_cascade.py

from pathlib import Path
from typing import Dict, List
import pytest

from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.utils.utils_config import (
    load_ssot_csv_rows,
    resolve_active_csv_footprint,
    resolve_toi_context,
    verify_active_footprint_preflight,
)
from core.utils.utils_execution import compute_gtfs_bundle_fingerprint
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.toggle_aliases import generate_override_file


class TestGlobalArc30CanonicalFootprintCascade(DevexCliSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-30] Validates S1..S4 footprint cascade, I1..I9 Fail-Fast rejections, CLI guards & O_toi runtime isolation."""

    def test_GLOBAL_ARC_30_canonical_footprint_cascade_and_invariants(self) -> None:
        base_rows = load_ssot_csv_rows(Path("."))

        # S2: Real disk baseline (BE + LU + DE + NL + FR on Silver benelux_fr_de__osm) passes I1..I9 globally and per-TOI
        fp_s2 = resolve_active_csv_footprint(base_rows)
        assert fp_s2["issues"] == [] and fp_s2["active_countries"] == {"BE", "LU", "DE", "NL", "FR"}
        assert fp_s2["active_bundles"] == {"benelux_fr_de__osm"}
        assert fp_s2["active_operators"] == {"STIB", "TEC", "De Lijn", "SNCB", "Mobiliteit_LU", "SNCF_OpenData", "Grand_Est", "Ilevia", "DKBUS", "STIBUS", "Transvilles", "OVapi_NL", "DELFI_DE"}
        assert verify_active_footprint_preflight(self.config, toi_slug="brussels")["active_countries"] == {"BE"}
        assert verify_active_footprint_preflight(self.config, toi_slug="arlon_luxembourg")["active_countries"] == {"BE", "LU"}
        assert verify_active_footprint_preflight(self.config, toi_slug="luxembourg")["active_countries"] == {"LU"}
        assert verify_active_footprint_preflight(self.config, toi_slug="eupen_aachen")["active_countries"] == {"BE", "DE"}
        assert verify_active_footprint_preflight(self.config, toi_slug="antwerp_port")["active_countries"] == {"BE", "NL"}
        assert verify_active_footprint_preflight(self.config, toi_slug="westhoek_rural")["active_countries"] == {"BE", "FR"}
        assert verify_active_footprint_preflight(self.config, toi_slug="hainaut")["active_countries"] == {"BE", "FR"}
        assert verify_active_footprint_preflight(self.config, toi_slug="benelux_fr_de")["active_countries"] == {"BE", "FR", "NL", "LU", "DE"}

        # S1 (BE only), S3 (BE+LU+DE+FR), S4 (Benelux+DE) synthetic clean cascades
        s1: Dict[str, List[Dict[str, str]]] = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in s1["perimeters_toi_cfg.csv"]:
            if r["active_countries_pipe"] != "*|BE": r["enabled"] = "false"
        for r in s1["gtfs_sources_cfg.csv"]:
            if r["country_iso2"] != "BE": r["enabled"] = "false"
        for fn in ("routing_tuples_cfg.csv", "wide_isochrone_tuples_cfg.csv"):
            for r in s1[fn]:
                if r["entity_role"] == "TRANSIT_STOP" and r["primary_cat"] not in ("STIB", "TEC", "De Lijn", "SNCB"): r["enabled"] = "false"
        assert resolve_active_csv_footprint(s1)["issues"] == []
        assert resolve_active_csv_footprint(s1)["active_countries"] == {"BE"}

        s3: Dict[str, List[Dict[str, str]]] = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in s3["perimeters_toi_cfg.csv"]:
            if r["toi_slug"] in ("antwerp_port", "benelux_fr_de"): r["enabled"] = "false"
            if r["toi_slug"] == "lille_mouscron_crossborder": r["enabled"] = "true"
        for r in s3["osm_sources_cfg.csv"]:
            if r["osm_bundle_id"] == "be_fr_nord": r["enabled"] = "true"
        for r in s3["gtfs_profiles_cfg.csv"]:
            if r["profile_id"] == "be_fr_nord_peak_0800": r["enabled"] = "true"
        for r in s3["gtfs_sources_cfg.csv"]:
            if r["operator_name"] == "OVapi_NL": r["enabled"] = "false"
        for fn in ("routing_tuples_cfg.csv", "wide_isochrone_tuples_cfg.csv"):
            for r in s3[fn]:
                if r["primary_cat"] == "OVapi_NL": r["enabled"] = "false"
        assert resolve_active_csv_footprint(s3)["issues"] == []
        assert resolve_active_csv_footprint(s3)["active_countries"] == {"BE", "LU", "DE", "FR"}

        s4: Dict[str, List[Dict[str, str]]] = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in s4["perimeters_toi_cfg.csv"]: r["enabled"] = "true"
        for r in s4["osm_sources_cfg.csv"]:
            r["enabled"] = "true" if r["osm_bundle_id"] in ("benelux_fr_de__osm", "be_fr_nord", "be_nl_limburg", "be_de_aachen", "benelux_border_corridor") else "false"
        for r in s4["gtfs_profiles_cfg.csv"]:
            r["enabled"] = "true" if r["osm_bundle_id"] in ("benelux_fr_de__osm", "be_fr_nord", "be_nl_limburg", "be_de_aachen", "benelux_border_corridor") else "false"
        for r in s4["gtfs_sources_cfg.csv"]: r["enabled"] = "true"
        for fn in ("routing_tuples_cfg.csv", "wide_isochrone_tuples_cfg.csv"):
            for r in s4[fn]:
                if r["entity_role"] == "TRANSIT_STOP": r["enabled"] = "true"
        assert resolve_active_csv_footprint(s4)["issues"] == []
        assert resolve_active_csv_footprint(s4)["active_countries"] == {"BE", "LU", "FR", "NL", "DE"}

        s5: Dict[str, List[Dict[str, str]]] = {k: [dict(r) for r in v] for k, v in s4.items()}
        for r in s5["perimeters_toi_cfg.csv"]:
            if r["toi_slug"] == "benelux_border_corridor":
                r["osm_bundle_id"], r["default_gtfs_profile"] = "benelux_fr_de__osm", "benelux_fr_de__gtfs_peak"
        for r in s5["osm_sources_cfg.csv"]:
            r["enabled"] = "true" if r["osm_bundle_id"] in ("benelux_fr_de__osm", "be_fr_nord", "be_nl_limburg", "be_de_aachen") else "false"
        for r in s5["gtfs_profiles_cfg.csv"]:
            r["enabled"] = "true" if r["osm_bundle_id"] in ("benelux_fr_de__osm", "be_fr_nord", "be_nl_limburg", "be_de_aachen") else "false"
        assert resolve_active_csv_footprint(s5)["issues"] == []

        # Fail-Fast I1..I9 rejections
        bad_i1 = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in bad_i1["perimeters_toi_cfg.csv"]: r["enabled"] = "false"
        assert any("I1:" in e for e in resolve_active_csv_footprint(bad_i1)["issues"])

        bad_i2 = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in bad_i2["osm_sources_cfg.csv"]:
            if r["osm_source_id"] == "OSM_BENELUX_FR_DE": r["enabled"] = "false"
        assert any("I2:" in e for e in resolve_active_csv_footprint(bad_i2)["issues"])

        bad_i3 = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in bad_i3["osm_sources_cfg.csv"]:
            if r["osm_source_id"] == "OSM_BE_FR_NORD": r["enabled"] = "true"
        assert any("I3:" in e for e in resolve_active_csv_footprint(bad_i3)["issues"])

        bad_i4 = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in bad_i4["gtfs_profiles_cfg.csv"]:
            if r["profile_id"] == "benelux_fr_de__gtfs_peak": r["osm_bundle_id"] = "be_national"
        assert any("I4:" in e for e in resolve_active_csv_footprint(bad_i4)["issues"])

        bad_i5 = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in bad_i5["gtfs_sources_cfg.csv"]:
            if r["operator_name"] == "Mobiliteit_LU": r["enabled"] = "false"
        assert any("I5:" in e for e in resolve_active_csv_footprint(bad_i5)["issues"])

        bad_i6 = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in bad_i6["gtfs_sources_cfg.csv"]:
            if r["operator_name"] == "Mobiliteit_LU": r["valid_to"] = "2026-10-01"
        assert any("I6:" in e for e in resolve_active_csv_footprint(bad_i6)["issues"])
        assert any("I6:" in e for e in resolve_active_csv_footprint(bad_i6, toi_slug="brussels")["issues"])

        bad_i7 = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in bad_i7["routing_tuples_cfg.csv"]:
            if r["tuple_slug"] == "stop_sncf_opendata__stop_rail": r["enabled"] = "false"
        assert any("I7:" in e for e in resolve_active_csv_footprint(bad_i7)["issues"])

        bad_i8 = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        bad_i8["division_levels_cfg.csv"] = [r for r in bad_i8["division_levels_cfg.csv"] if not (r["country_iso2"] == "LU" and r["hierarchy_level"] == "5")]
        assert any("I8:" in e for e in resolve_active_csv_footprint(bad_i8)["issues"])

        bad_i9 = {k: [dict(r) for r in v] for k, v in base_rows.items()}
        for r in bad_i9["gtfs_profiles_cfg.csv"]:
            if r["profile_id"] == "be_fr_nord_peak_0800": r["enabled"] = "true"
        assert any("I9:" in e for e in resolve_active_csv_footprint(bad_i9)["issues"])

        # resolve_toi_context Fail-Fast on disabled perimeter (zero silent INI fallback)
        with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
            resolve_toi_context(self.config, toi_slug="lille_mouscron_crossborder", require_enabled=True)
        assert resolve_toi_context(self.config, toi_slug="lille_mouscron_crossborder", require_enabled=False) is not None

        # CLI make activate: emits active_gtfs_profile, rejects disabled TOI and incompatible profile
        ini_dir, runs_dir, _, _ = self.setup_mock_ini_environment()
        (ini_dir / "00_global.ini").write_text(
            "[global]\nactive_toi = brussels\nactive_countries = [\"*\", \"BE\"]\n"
            "perimeters_toi_cfg_csv = \"config/csv/perimeters_toi_cfg.csv\"\n"
            "gtfs_profiles_cfg_csv = \"config/csv/gtfs_profiles_cfg.csv\"\n"
            "gtfs_prune_polygons_cfg_csv = \"config/csv/gtfs_prune_polygons_cfg.csv\"\n"
            "toi_brussels = [4.22, 50.70, 4.52, 50.93]\ntoi_arlon_luxembourg = [5.75, 49.55, 6.22, 49.75]\n"
            "toi_lille_mouscron_crossborder = [2.95, 50.58, 3.30, 50.79]\n",
            encoding="utf-8",
        )
        (ini_dir / "ingest_overture_transit.ini").write_text(
            "[ingest_overture_transit]\nenabled = True\ndepends_on = []\noverture_release = 2026-10-21.0\noverture_source_dataset = brussels\n",
            encoding="utf-8",
        )
        ov_ok = generate_override_file({"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov_ok", toi_override="arlon_luxembourg", dataset_override="arlon_luxembourg", runs_base_dir=runs_dir)
        assert 'active_gtfs_profile = "benelux_fr_de__gtfs_peak"' in ov_ok.read_text(encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
            generate_override_file({"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov_dis", toi_override="lille_mouscron_crossborder", dataset_override="lille_mouscron_crossborder", runs_base_dir=runs_dir)
        with pytest.raises(ValueError, match=r"\[REG-GEN-DAT-01\]"):
            generate_override_file({"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov_badp", toi_override="brussels", dataset_override="brussels", gtfs_profile_override="be_crossborder_peak_0800", runs_base_dir=runs_dir)

        # Runtime O_toi isolation on toi=brussels (excludes Mobiliteit_LU) & GTFS bundle fingerprint preservation
        cfg_be = dict(self.config, **{"global.active_countries": ["*", "BE"], "global.active_gtfs_profile": "benelux_fr_de__gtfs_peak"})
        proc = PrepTargets0dPointProcessor(self.db, config=cfg_be)
        rt_be = proc.load_cfg_csv_to_temp_table("prep_targets_0d_point.routing_tuples_cfg_csv", "tmp_cfg_rt_be_iso")
        assert "stop_sncb__stop_rail" in rt_be and "stop_mobiliteit_lu__stop_rail" not in rt_be and "stop_delfi_de__stop_rail" not in rt_be
        assert "stop_sncf_opendata__stop_rail" not in rt_be and "stop_ovapi_nl__stop_rail" not in rt_be
        cnt_lu = self.db.execute("SELECT COUNT(*) FROM tmp_cfg_rt_be_iso WHERE primary_cat = 'Mobiliteit_LU' AND LOWER(TRIM(enabled)) = 'true'").fetchone()
        assert cnt_lu is not None and int(cnt_lu[0]) == 0
        h_be, _ = compute_gtfs_bundle_fingerprint(cfg_be, operators_resolved=[])
        assert len(h_be) == int(cfg_be["global.valhalla_cache_fingerprint_hex_len"])
        assert compute_gtfs_bundle_fingerprint(dict(cfg_be, **{"global.active_countries": ["*", "BE", "LU"]}), operators_resolved=[])[0] == h_be
