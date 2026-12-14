# tests/reg/exports/test_REG_EXP_01_commercial_exports_invariants.py

import json
import os
from pathlib import Path
import shutil
import pytest
import yaml

from config.settings import load_config
from core.mixins.exp_assemble_portal_kits_and_map import ASSET_SVG_FILENAMES, BANNED_VIOLET_HEX_CODES, VIOLET_FREE_PALETTE
from tools.mixins.sandbox_validator import EXPECTED_ASSET_SVGS
from core.utils.config.exports_catalog_loader import (
    ANNUAL_EUR_PRICE_RE, CARTO_TITLE_RE, COMMERCIAL_COLUMNS_CSV, COMMERCIAL_PORTAL_ROUTING_CSV,
    COMMERCIAL_TERRITORIES_CSV, DATABRICKS_FORBIDDEN_RAW_SKUS, DATABRICKS_TITLE_PREFIXES,
    VALID_COMMERCIAL_BLOCKS, VALID_COMMERCIAL_DTYPES, VALID_COMMERCIAL_LICENSES,
    VALID_COMMERCIAL_TIERS, VALID_COMMERCIAL_VERTICALS, VALID_TERRITORY_ISO2,
)
from core.utils.dag.dag_registry import get_dag_spec
from core.utils.utils_config import (
    load_commercial_columns_cfg, load_commercial_portal_routing_cfg,
    load_commercial_territories_cfg, validate_commercial_exports_catalog,
)
from tests.base_test import BaseGeoETLTest
from tools.mixins.clean_datalake.mixin_clean_whitelist import CleanWhitelistMixin


class TestRegExp01CommercialExportsInvariants(BaseGeoETLTest):
    """[REG-EXP-01] Static & Fail-Fast invariants for commercial exports charter, AGENTS.md, 3 SSOT CSVs & loader."""

    def test_REG_EXP_01_commercial_exports_invariants(self) -> None:
        root = Path(".")
        charter_p = root / "docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md"
        agents_p = root / "AGENTS.md"
        spec_p = root / "docs/ssot/yaml/specs/reg/REG_EXP_01.yaml"
        meta_p = root / "meta_prompt.yaml"
        assert charter_p.is_file() and agents_p.is_file() and spec_p.is_file() and meta_p.is_file()

        charter_txt = charter_p.read_text(encoding="utf-8")
        assert charter_txt.splitlines()[0] == "# docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md"
        assert "ightarrow" not in charter_txt.replace(r"\rightarrow", "")
        for sec_hdr in ("## 1. ", "## 2. ", "## 3. ", "## 4. ", "## 5. ", "## 6. ", "## 7. "):
            assert sec_hdr in charter_txt, f"Missing charter section '{sec_hdr}'"

        agents_txt = agents_p.read_text(encoding="utf-8")
        assert agents_txt.splitlines()[0] == "# AGENTS.md"
        for tok in ("[DAG: exports — Règles Métier & Portails]", "benelux_fr_de", "TEST_ONLY", "AWS S3", "INT32", "INT64", "OGC:CRS84", "PUBLISH_PLAYBOOK_", "commercial_portal_routing_cfg.csv", "commercial_territories_cfg.csv", "commercial_columns_cfg.csv", "COMMERCIAL_EXPORTS_CHARTER.md", "45 SVGs", "44 PNGs", "05_map_", "Image #1..#N"):
            assert tok in agents_txt, f"Missing AGENTS.md token: {tok}"

        spec_lines = spec_p.read_text(encoding="utf-8").splitlines()
        assert len(spec_lines) <= 45 and yaml.safe_load("\n".join(spec_lines))["specifications"][0]["id"] == "REG-EXP-01"
        meta_raw = meta_p.read_bytes()
        meta_txt = meta_raw.decode("utf-8")
        assert len(meta_raw) <= 32000 and len(meta_txt.splitlines()) <= 220 and "REG-EXP-01" in meta_txt

        # Positive validation via facade core.utils.utils_config
        summary = validate_commercial_exports_catalog(root)
        territories = load_commercial_territories_cfg(root)
        routes = load_commercial_portal_routing_cfg(root)
        columns = load_commercial_columns_cfg(root)
        assert summary["territories_count"] == len(territories) == 10 and "hainaut_namur_ardennes_crossborder" in territories
        assert summary["datarade_public_count"] == 3 and summary["routes_count"] == 27 and summary["columns_count"] >= 100 and {"dr_eurometropole_v6_crossborder", "dr_hainaut_ardennes_v6_crossborder"}.issubset(routes)
        assert all(t["country_iso2"] in VALID_TERRITORY_ISO2 for t in territories.values())
        assert not any(k.startswith(("nl_national", "de_national")) for k in territories)
        assert all(not r["allow_mcd_eu"] for r in routes.values() if r["target_portal"] == "snowflake")
        assert not any(r["sku_id"] in DATABRICKS_FORBIDDEN_RAW_SKUS for r in routes.values() if r["target_portal"] == "databricks")
        assert all(any(r["portal_title_template"].startswith(p) for p in DATABRICKS_TITLE_PREFIXES) for r in routes.values() if r["target_portal"] == "databricks")
        assert all(CARTO_TITLE_RE.match(r["portal_title_template"]) for r in routes.values() if r["target_portal"] == "carto")
        assert all(ANNUAL_EUR_PRICE_RE.search(r["portal_pricing_hint"]) for r in routes.values()) and "/ purchase" not in (root / COMMERCIAL_PORTAL_ROUTING_CSV).read_text(encoding="utf-8").lower()
        assert routes["dr_lu_cb_public"]["portal_pricing_hint"] == "Starts at EUR 4900 / yr" and routes["dr_be_public"]["portal_pricing_hint"] == "Starts at EUR 6900 / yr" and routes["dr_corridor_public"]["portal_pricing_hint"] == "Starts at EUR 9900 / yr"
        pb_raw = (root / "config/templates/exports/playbooks_and_legal_templates.yaml").read_text(encoding="utf-8")
        pb_yaml = yaml.safe_load(pb_raw)
        assert "/ purchase" not in pb_raw.lower() and {"master", "portal", "sku_descriptions"}.issubset(pb_yaml["pricing_matrices"])
        assert pb_yaml["pricing_matrices"]["master"]["filename"] == "MASTER_CATALOG_AND_PRICING_MATRIX.md" and pb_yaml["pricing_matrices"]["portal"]["filename"] == "PORTAL_OFFERS_AND_PRICING_MATRIX.md"
        assert {c["block_id"] for c in columns.values()} == VALID_COMMERCIAL_BLOCKS
        assert {c["tier_min"] for c in columns.values()} == VALID_COMMERCIAL_TIERS
        assert {v for c in columns.values() for v in c["verticals"]} == VALID_COMMERCIAL_VERTICALS
        assert {c["public_dtype"] for c in columns.values()}.issubset(VALID_COMMERCIAL_DTYPES)
        assert {c["license_tag"] for c in columns.values()}.issubset(VALID_COMMERCIAL_LICENSES)

        banned_crs_a, banned_crs_b = "EPSG" + ":4326", "EPSG" + ":3812"
        for rel_csv in (COMMERCIAL_TERRITORIES_CSV, COMMERCIAL_PORTAL_ROUTING_CSV, COMMERCIAL_COLUMNS_CSV):
            raw_csv = (root / rel_csv).read_text(encoding="utf-8")
            assert banned_crs_a not in raw_csv and banned_crs_b not in raw_csv

        # Negative Fail-Fast tests on isolated copies under self.tmp_path
        base_sim = self.tmp_path / "sim_base"
        (base_sim / "config/csv").mkdir(parents=True)
        for rel_csv in (COMMERCIAL_TERRITORIES_CSV, COMMERCIAL_PORTAL_ROUTING_CSV, COMMERCIAL_COLUMNS_CSV):
            shutil.copy2(root / rel_csv, base_sim / rel_csv)
        assert validate_commercial_exports_catalog(base_sim)["territories_count"] == 10

        # 1) Broken territory FK & non-sample sample_territory_slug
        s1 = self.tmp_path / "sim_fk_terr"
        shutil.copytree(base_sim, s1)
        p_rt = s1 / COMMERCIAL_PORTAL_ROUTING_CSV
        p_rt.write_text(p_rt.read_text(encoding="utf-8").replace(",be_national,", ",ghost_territory,", 1), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
            validate_commercial_exports_catalog(s1)

        s1b = self.tmp_path / "sim_fk_sample"
        shutil.copytree(base_sim, s1b)
        p_rt = s1b / COMMERCIAL_PORTAL_ROUTING_CSV
        p_rt.write_text(p_rt.read_text(encoding="utf-8").replace(",sample_brussels_uccle,true,", ",be_national,true,", 1), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
            validate_commercial_exports_catalog(s1b)

        # 2) Forbidden NL/DE national pack & invalid country_iso2
        for name, old, new in (
            ("sim_nl_nat", "lu_national,Luxembourg National (All 12 Cantons),NATIONAL,FULL_NATIONAL,LU,", "nl_national,Netherlands National,NATIONAL,FULL_NATIONAL,NL,"),
            ("sim_bad_iso2", "be_national,Belgium National (All 3 Regions),NATIONAL,FULL_NATIONAL,BE,", "be_national,Belgium National (All 3 Regions),NATIONAL,FULL_NATIONAL,BE|LU,"),
        ):
            sn = self.tmp_path / name
            shutil.copytree(base_sim, sn)
            pt = sn / COMMERCIAL_TERRITORIES_CSV
            pt.write_text(pt.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
                validate_commercial_exports_catalog(sn)

        # 3) Banned CRS literal injected into commercial CSV
        s3 = self.tmp_path / "sim_crs"
        shutil.copytree(base_sim, s3)
        pt = s3 / COMMERCIAL_TERRITORIES_CSV
        pt.write_text(pt.read_text(encoding="utf-8") + f"# bad {banned_crs_a}\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
            validate_commercial_exports_catalog(s3)

        # 4) Banned dtypes (UINT16, INT8, INT16, SMALLINT) & forbidden internal columns (div_hash_id, x_3812, sncb_rail)
        for idx, (old, new) in enumerate((
            (",INTEGER,MEDIAN,CDLA_2_0,", ",UINT16,MEDIAN,CDLA_2_0,"),
            (",INTEGER,MEDIAN,CDLA_2_0,", ",INT8,MEDIAN,CDLA_2_0,"),
            (",INTEGER,MEDIAN,CDLA_2_0,", ",INT16,MEDIAN,CDLA_2_0,"),
            (",INTEGER,MEDIAN,CDLA_2_0,", ",SMALLINT,MEDIAN,CDLA_2_0,"),
            ("postcode,B1_SPINE,", "div_hash_id,B1_SPINE,"),
            ("postcode,B1_SPINE,", "x_3812,B1_SPINE,"),
            ("tt1_rail_station_walk_s,B5_GTFS_PEAK_TT,", "tt1_sncb_rail_walk_s,B5_GTFS_PEAK_TT,"),
        )):
            sc = self.tmp_path / f"sim_col_{idx}"
            shutil.copytree(base_sim, sc)
            pc = sc / COMMERCIAL_COLUMNS_CSV
            pc.write_text(pc.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
                validate_commercial_exports_catalog(sc)

        # 5) Portal & annual pricing rule violations (MCD, PUBLIC_LISTING, raw SKU, prefix, CARTO title, /purchase, non-annual, hierarchy, FREE_SAMPLE)
        for idx, (old, new) in enumerate((
            (",false,parquet_res12,CUSTOM_EULA_SNOWFLAKE.md,", ",true,parquet_res12,CUSTOM_EULA_SNOWFLAKE.md,"),
            ("dr_be_v1_proptech,be_national,V1_PROPTECH_RESIDENTIAL,datarade,PRIVATE_OFFER,", "dr_be_v1_proptech,be_national,V1_PROPTECH_RESIDENTIAL,datarade,PUBLIC_LISTING,"),
            ("dbx_be_b4_poles,be_national,B4_N1_N2_N3,databricks,", "dbx_be_b4_poles,be_national,B1_SPINE,databricks,"),
            (",Belgium Urban Hierarchy N1-N2-N3 Gravity & Pole Accessibility (H3 Res 12 Delta),", ",European Urban Hierarchy N1-N2-N3 Gravity & Pole Accessibility (H3 Res 12 Delta),"),
            (",Housing - Belgium (H3 Resolution 9),", ",Belgium Housing Data H3 Res 9,"),
            ("Starts at EUR 4900 / yr", "Starts at EUR 4900 / purchase"),
            ("Premium Data Annual Subscription (EUR 4900 / yr)", "Premium data (Quarterly Subscription)"),
            ("Starts at EUR 4500 / yr", "Starts at EUR 7500 / yr"),
            ("EUR 24000 / yr", "EUR 14900 / yr"),
            ("Free Sample Preview (EUR 0 / yr)", "Free Sample Preview (EUR 100 / yr)"),
        )):
            sp = self.tmp_path / f"sim_portal_{idx}"
            shutil.copytree(base_sim, sp)
            pr = sp / COMMERCIAL_PORTAL_ROUTING_CSV
            pr.write_text(pr.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
                validate_commercial_exports_catalog(sp)

        # 6) GEO_SANDBOX_TEST_GUIDE.md presence & normative tokens
        guide_p = root / "docs/guides/GEO_SANDBOX_TEST_GUIDE.md"
        assert guide_p.is_file()
        guide_txt = guide_p.read_text(encoding="utf-8")
        assert guide_txt.splitlines()[0] == "# docs/guides/GEO_SANDBOX_TEST_GUIDE.md"
        for gtok in ("sandbox_validation_report.json", "portals", "internal_qa", "global_status", "command_inventory", "REG-EXP-04", "--portals", "--gates", "--sample-only", "--skip-spark", "1600x900", "ET.fromstring", "45", "44", "05_map_", "pixel-diff", "unrouted_rollup_res8"):
            assert gtok in guide_txt, f"Missing GEO_SANDBOX_TEST_GUIDE.md token: {gtok}"
        assert EXPECTED_ASSET_SVGS == ASSET_SVG_FILENAMES and len(EXPECTED_ASSET_SVGS) == 6
        assert {"01_layers_res12.svg", "05_map_samples.svg", "06_build_vs_buy.svg"}.issubset(set(EXPECTED_ASSET_SVGS)) and not any(s.startswith(("05a_", "05b_", "05c_")) for s in EXPECTED_ASSET_SVGS)

        # 7) Zero banned violet hex codes in Stage 30 templates & code
        banned_v = {h.upper() for h in BANNED_VIOLET_HEX_CODES}
        assert len(VIOLET_FREE_PALETTE) == 10 and VIOLET_FREE_PALETTE[:2] == ("#1E40AF", "#2563EB") and not (banned_v & {h.upper() for h in VIOLET_FREE_PALETTE})
        s30_files = [*sorted((root / "config/templates/exports").glob("*.yaml")), *sorted((root / "core/mixins/exp_assemble_portal_kits_and_map").glob("*.py")), root / "core/logic_exp_assemble_portal_kits_and_map.py"]
        for fp in s30_files:
            lines = [ln for ln in fp.read_text(encoding="utf-8").splitlines() if not (fp.name == "mixin_lots_interactive_svg.py" and "BANNED_VIOLET_HEX_CODES" in ln)]
            body_up = "\n".join(lines).upper()
            assert not any(hx in body_up for hx in banned_v), f"Banned violet hex in {fp.as_posix()}"

        # 8) Symmetric EXP_* run_id_fields including global.overture_source_dataset
        base_cfg = load_config(apply_override=False)
        exp_fields, iso_fields = get_dag_spec(base_cfg, "exports")["run_id_fields"], get_dag_spec(base_cfg, "iso")["run_id_fields"]
        assert exp_fields == ["global.overture_release", "global.overture_source_dataset", "global.active_toi", "exp_build_canonical_packs.catalog_version"]
        assert "global.overture_source_dataset" in iso_fields and "global.overture_source_dataset" in exp_fields

        # 9) Whitelist protection of data/exports/active + parent ISO run in CleanWhitelistMixin
        sim_d = self.tmp_path / "sim_clean_active/data"
        exp_rel = sim_d / "runs/exports/EXP_SIM_V1/release_v1.0"
        exp_rel.mkdir(parents=True)
        (sim_d / "runs/exports/EXP_SIM_V1/lineage_manifest.json").write_text(json.dumps({"parent_iso_run_id": "ISO_SIM_PARENT"}), encoding="utf-8")
        (sim_d / "exports").mkdir(parents=True)
        os.symlink("../runs/exports/EXP_SIM_V1/release_v1.0", sim_d / "exports/active")
        wl_paths = {"data_dir": sim_d, "data_root": sim_d.resolve(), "runs_dir": sim_d / "runs", "ov_manifest": sim_d / "in/overture/manifests/overture_manifest.json", "ov_base": sim_d / "in/overture", "inf_manifest": sim_d / "infra/manifests/infra_manifest.json", "vtiles_dir": sim_d / "infra/valhalla_tiles", "prep_drops_dir": sim_d / "infra/prepared", "active_drop": "", "maps_dir": sim_d / "infra/maps", "metrics_dir": sim_d / "metrics"}
        wl, _pp, _bp = CleanWhitelistMixin()._collect_whitelist(wl_paths, set(), set())
        assert "EXP_SIM_V1" in wl["runs"] and "ISO_SIM_PARENT" in wl["runs"]
