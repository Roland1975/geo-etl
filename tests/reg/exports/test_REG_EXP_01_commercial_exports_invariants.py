# tests/reg/exports/test_REG_EXP_01_commercial_exports_invariants.py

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
        for tok in ("[DAG: exports — Règles Métier & Portails]", "benelux_fr_de", "TEST_ONLY", "AWS S3", "INT32", "INT64", "OGC:CRS84", "PUBLISH_PLAYBOOK_", "commercial_portal_routing_cfg.csv", "commercial_territories_cfg.csv", "commercial_columns_cfg.csv", "COMMERCIAL_EXPORTS_CHARTER.md", "15 SVGs", "56 PNGs", "05_map_", "Image #1..#N", "docs/portal/index.html", "s3_upload_manifest.json", "artifact_role", "qa_companion_txt", "19500/13900/9900 EUR / yr", "01..06", "BUSINESS_USE_CASES_AND_SQL.md", "datarade_business_sql_templates.yaml", "business_sql_preview_rows", "forbidden_legacy_portal_routes_dir", "forbidden_legacy_portal_routes_link", "CONCAVE_HULL_BUFFER_M", "Exact H3 Res 6 Union", "16", "QA_MISSING_ADMIN", "docs/portal/assets/", "concave_hull", "forbidden_legacy_business_sql_dir", "50", "42", "1200x560", "quick_alternative_sql", "quick_alternative_business_value", "metric_col", "DataradeSqlSvgMapsMixin", "copy-sql-btn", "DataradeSqlBasemapMixin", "clipPath", "angle-list", "svg_missing_clip_path", "bv_qa_jargon_leak", "brussels_lux_leak", "mono_country_xborder_leak", "exp-docs", "This demonstrates", "sample_weight", "22 px", "invalid_showcase_digest_blocks", "MINIMAP_MIN_HALF_SPAN_M", "unknown_country_iso2", "null_rail_tc_s", "free_sample_raw_tt1_angle", "public_raw_tt1_angle", "null_free_sample_cell", "sample_arlon_lux_border", "unit", "description", "31", "19", "DATA_DICTIONARY.csv", "poles_hierarchy_ref", "DataradeInteractiveMapMixin", "interactive_map.js", "sql_minimap_bbox_overrides", "map_view", "tbl-wrap", "OpenFreeMap"):
            assert tok in agents_txt, f"Missing AGENTS.md token: {tok}"
        for ctok in ("15", "16", "56 PNGs", "docs/portal/index.html", "s3_upload_manifest.json", "artifact_role", "qa_companion_txt", "19500", "13900", "9900", "BUSINESS_USE_CASES_AND_SQL.md", "datarade_business_sql_templates.yaml", "business_sql_preview_rows", "forbidden_legacy_portal_routes_dir", "forbidden_legacy_portal_routes_link", "CONCAVE_HULL_BUFFER_M", "H3 Res 6", "QA_MISSING_ADMIN", "docs/portal/assets/", "concave_hull", "forbidden_legacy_business_sql_dir", "50", "42", "1200x560", "quick_alternative_sql", "quick_alternative_business_value", "metric_col", "DataradeSqlSvgMapsMixin", "Copy SQL", "DataradeSqlBasemapMixin", "clipPath", "angle-list", "22 px", "brussels_lux_leak", "mono_country_xborder_leak", "exp-docs", "This demonstrates", "sample_weight", "invalid_showcase_digest_blocks", "MINIMAP_MIN_HALF_SPAN_M", "unknown_country_iso2", "null_rail_tc_s", "free_sample_raw_tt1_angle", "public_raw_tt1_angle", "null_free_sample_cell", "sample_arlon_lux_border", "unit", "description", "31", "19", "DATA_DICTIONARY.csv", "poles_hierarchy_ref", "DataradeInteractiveMapMixin", "interactive_map.js", "sql_minimap_bbox_overrides", "map_view", "tbl-wrap", "OpenFreeMap"):
            assert ctok in charter_txt, f"Missing COMMERCIAL_EXPORTS_CHARTER.md token: {ctok}"

        spec_lines = spec_p.read_text(encoding="utf-8").splitlines()
        assert len(spec_lines) <= 45 and yaml.safe_load("\n".join(spec_lines))["specifications"][0]["id"] == "REG-EXP-01"
        meta_raw = meta_p.read_bytes()
        meta_txt = meta_raw.decode("utf-8")
        assert len(meta_raw) <= 32000 and len(meta_txt.splitlines()) <= 220 and all(t in meta_txt for t in ("REG-EXP-01", "BUSINESS_USE_CASES_AND_SQL.md", "datarade_business_sql_templates.yaml", "16 req", "forbidden_legacy_portal_routes_dir", "CONCAVE_HULL_BUFFER_M=300m", "QA_MISSING_ADMIN", "docs/portal/assets/", "concave_hull", "56 PNGs", "forbidden_legacy_business_sql_dir", "50", "42", "1200x560", "quick_alternative_sql", "quick_alternative_business_value", "DataradeSqlSvgMapsMixin", "DataradeSqlBasemapMixin", "clipPath", "angle-list", "brussels_lux_leak", "mono_country_xborder_leak", "exp-docs", "This demonstrates", "sample_weight", "22 px", "invalid_showcase_digest_blocks", "MINIMAP_MIN_HALF_SPAN_M", "unknown_country_iso2", "null_rail_tc_s", "free_sample_raw_tt1_angle", "public_raw_tt1_angle", "null_free_sample_cell", "sample_arlon_lux_border", "unit", "description", "31", "19", "DATA_DICTIONARY.csv", "poles_hierarchy_ref", "DataradeInteractiveMapMixin", "interactive_map.js", "sql_minimap_bbox_overrides", "map_view", "tbl-wrap", "OpenFreeMap")) and (root / "config/templates/exports/datarade_business_sql_templates.yaml").is_file()

        # Positive validation via facade core.utils.utils_config
        summary = validate_commercial_exports_catalog(root)
        territories = load_commercial_territories_cfg(root)
        routes = load_commercial_portal_routing_cfg(root)
        columns = load_commercial_columns_cfg(root)
        assert summary["territories_count"] == len(territories) == 10 and "hainaut_namur_ardennes_crossborder" in territories
        assert summary["active_portals"] == ["datarade"] and summary["routes_count"] == 13 and summary["columns_count"] >= 100
        assert (summary["datarade_public_count"], summary["datarade_private_count"], summary["datarade_free_samples_count"]) == (3, 8, 2)
        assert sum(1 for r in routes.values() if not r["enabled"] and r["target_portal"] != "datarade") == 16
        assert {"dr_eurometropole_v6_crossborder", "dr_hainaut_ardennes_v6_crossborder", "dr_sample_brussels_free", "dr_sample_arlon_lux_border"}.issubset(routes)
        assert all(t["country_iso2"] in VALID_TERRITORY_ISO2 for t in territories.values())
        assert not any(k.startswith(("nl_national", "de_national")) for k in territories)
        assert all(not r["allow_mcd_eu"] for r in routes.values() if r["target_portal"] == "snowflake")
        assert not any(r["sku_id"] in DATABRICKS_FORBIDDEN_RAW_SKUS for r in routes.values() if r["target_portal"] == "databricks")
        assert all(any(r["portal_title_template"].startswith(p) for p in DATABRICKS_TITLE_PREFIXES) for r in routes.values() if r["target_portal"] == "databricks")
        assert all(CARTO_TITLE_RE.match(r["portal_title_template"]) for r in routes.values() if r["target_portal"] == "carto")
        assert all(ANNUAL_EUR_PRICE_RE.search(r["portal_pricing_hint"]) for r in routes.values()) and "/ purchase" not in (root / COMMERCIAL_PORTAL_ROUTING_CSV).read_text(encoding="utf-8").lower()
        exp_dr_prices = {
            "dr_corridor_public": "Starts at EUR 19500 / yr", "dr_be_public": "Starts at EUR 13900 / yr", "dr_lu_cb_public": "Starts at EUR 9900 / yr",
            "dr_corridor_v3_mobility": "Starts at EUR 13900 / yr", "dr_corridor_v6_crossborder": "Starts at EUR 11900 / yr",
            "dr_be_v2_retail": "Starts at EUR 9800 / yr", "dr_be_v1_proptech": "Starts at EUR 8900 / yr", "dr_be_v4_insurance": "Starts at EUR 8400 / yr",
            "dr_scheldt_v5_logistics": "Starts at EUR 7800 / yr", "dr_eurometropole_v6_crossborder": "Starts at EUR 6900 / yr",
            "dr_hainaut_ardennes_v6_crossborder": "Starts at EUR 6900 / yr", "dr_sample_brussels_free": "EUR 0 / yr", "dr_sample_arlon_lux_border": "EUR 0 / yr",
        }
        assert all(routes[rid]["enabled"] and routes[rid]["portal_pricing_hint"] == p for rid, p in exp_dr_prices.items())
        exp_dr_titles = {"dr_corridor_public": "Benelux & Border Regions: GTFS Multimodal Mobility, Buildings & POI Data (H3)", "dr_be_public": "Belgium National: GTFS Multimodal Accessibility, Buildings & POI Data (H3)", "dr_lu_cb_public": "Luxembourg & Greater Region: Cross-Border GTFS Mobility & Urban Data (H3)", "dr_sample_brussels_free": "Free Sample — Brussels (Uccle & Ixelles): 10m Mobility & Urban Data", "dr_sample_arlon_lux_border": "Free Sample — Luxembourg-Belgium Border: 10m Cross-Border Mobility Data"}
        assert all(routes[rid]["portal_title_template"] == t and "3d" not in routes[rid]["portal_title_template"].lower() for rid, t in exp_dr_titles.items()) and all("GTFS" in routes[rid]["portal_title_template"] for rid in ("dr_corridor_public", "dr_be_public", "dr_lu_cb_public")) and "corridor" not in territories["benelux_fr_de_corridor"]["display_name"].lower() and "6.75E" in territories["benelux_fr_de_corridor"]["bounds_caveat_note"]
        pb_raw = (root / "config/templates/exports/playbooks_and_legal_templates.yaml").read_text(encoding="utf-8")
        pb_yaml = yaml.safe_load(pb_raw)
        assert "/ purchase" not in pb_raw.lower() and {"master", "portal", "sku_descriptions"}.issubset(pb_yaml["pricing_matrices"])
        assert pb_yaml["pricing_matrices"]["master"]["filename"] == "MASTER_CATALOG_AND_PRICING_MATRIX.md" and pb_yaml["pricing_matrices"]["portal"]["filename"] == "PORTAL_OFFERS_AND_PRICING_MATRIX.md"
        assert {c["block_id"] for c in columns.values()} == VALID_COMMERCIAL_BLOCKS
        assert {c["tier_min"] for c in columns.values()} == VALID_COMMERCIAL_TIERS
        assert {v for c in columns.values() for v in c["verticals"]} == VALID_COMMERCIAL_VERTICALS
        assert {c["public_dtype"] for c in columns.values()}.issubset(VALID_COMMERCIAL_DTYPES)
        assert {c["license_tag"] for c in columns.values()}.issubset(VALID_COMMERCIAL_LICENSES)
        assert all(c["unit"] and c["description"] for c in columns.values())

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
        p_rt.write_text(p_rt.read_text(encoding="utf-8").replace("dr_be_public,be_national,", "dr_be_public,ghost_territory,", 1), encoding="utf-8")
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

        # 5) Mono-portal Datarade & annual pricing rule violations (reactivated snowflake, PUBLIC_LISTING, missing V5/sample, /purchase, non-annual, hierarchy, FREE_SAMPLE, EULA)
        for idx, (old, new) in enumerate((
            ("CUSTOM_EULA_SNOWFLAKE.md,sample_brussels_uccle,false,", "CUSTOM_EULA_SNOWFLAKE.md,sample_brussels_uccle,true,"),
            ("dr_be_v1_proptech,be_national,V1_PROPTECH_RESIDENTIAL,datarade,PRIVATE_OFFER,", "dr_be_v1_proptech,be_national,V1_PROPTECH_RESIDENTIAL,datarade,PUBLIC_LISTING,"),
            ("Starts at EUR 7800 / yr,false,parquet_res12|geoparquet_res9|gpkg_res9|csv_res9,DIRECT_B2B_EULA_TEMPLATE.md,sample_brussels_uccle,true,", "Starts at EUR 7800 / yr,false,parquet_res12|geoparquet_res9|gpkg_res9|csv_res9,DIRECT_B2B_EULA_TEMPLATE.md,sample_brussels_uccle,false,"),
            ("EUR 0 / yr,false,parquet_res12|geoparquet_res9|gpkg_res9|csv_res9,DIRECT_B2B_EULA_TEMPLATE.md,sample_brussels_uccle,true,", "EUR 0 / yr,false,parquet_res12|geoparquet_res9|gpkg_res9|csv_res9,DIRECT_B2B_EULA_TEMPLATE.md,sample_brussels_uccle,false,"),
            ("Starts at EUR 9900 / yr", "Starts at EUR 9900 / purchase"),
            ("Starts at EUR 9800 / yr", "Starts at EUR 9800 / quarter"),
            ("Starts at EUR 8900 / yr", "Starts at EUR 14500 / yr"),
            (",EUR 0 / yr,", ",EUR 100 / yr,"),
            (",EUR 0 / yr,", ",Starts at EUR 0 / yr,"),
            ("DIRECT_B2B_EULA_TEMPLATE.md", "CUSTOM_EULA_SNOWFLAKE.md"),
            ("dr_be_v4_insurance,be_national,V4_INSURANCE_CLIMATE_ENV,datarade,PRIVATE_OFFER,", "dr_be_v4_insurance,be_national,V4_INSURANCE_CLIMATE_ENV,datarade,BYOC_TEMPLATE,"),
        )):
            sp = self.tmp_path / f"sim_portal_{idx}"
            shutil.copytree(base_sim, sp)
            pr = sp / COMMERCIAL_PORTAL_ROUTING_CSV
            pr.write_text(pr.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
                validate_commercial_exports_catalog(sp)

        # 6) geo_sandbox_test_guide.md presence & normative tokens
        guide_p = root / "docs/guides/qa_and_exports/geo_sandbox_test_guide.md"
        assert guide_p.is_file()
        guide_txt = guide_p.read_text(encoding="utf-8")
        assert guide_txt.splitlines()[0] == "# docs/guides/qa_and_exports/geo_sandbox_test_guide.md"
        for gtok in ("sandbox_validation_report.json", "portals", "internal_qa", "global_status", "command_inventory", "REG-EXP-04", "--portals", "--gates", "--sample-only", "--skip-spark", "1600x900", "ET.fromstring", "15", "16", "56 PNGs", "05_map_", "pixel-diff", "unrouted_rollup_res8", "flat_portal", "s3_upload_manifest.json", "artifact_role", "qa_companion_txt", "docs/portal/index.html", "BUSINESS_USE_CASES_AND_SQL.md", "datarade_business_sql_templates.yaml", "SandboxBusinessSqlMixin", "forbidden_legacy_portal_routes_dir", "forbidden_legacy_portal_routes_link", "CONCAVE_HULL_BUFFER_M", "QA_MISSING_ADMIN", "missing_route_html_links", "missing_route_html_target", "docs/portal/assets/", "concave_hull", "forbidden_legacy_business_sql_dir", "50", "42", "1200x560", "quick_alternative_sql", "quick_alternative_business_value", "copy-sql-btn", "DataradeSqlSvgMapsMixin", "DataradeSqlBasemapMixin", "svg_missing_clip_path", "svg_raw_h3_preview_label", "bv_qa_jargon_leak", "missing_html_angle_list", "raw_backtick_in_html_card", "brussels_lux_leak", "mono_country_xborder_leak", "missing_private_sample_link", "exp-docs", "This demonstrates", "sample_weight", "22 px", "invalid_showcase_digest_blocks", "MINIMAP_MIN_HALF_SPAN_M", "unknown_country_iso2", "null_rail_tc_s", "free_sample_raw_tt1_angle", "public_raw_tt1_angle", "null_free_sample_cell", "sample_arlon_lux_border", "unit", "description", "31", "19", "DATA_DICTIONARY.csv", "poles_hierarchy_ref", "missing_level4_sql_card_id", "missing_level5_sql_anchor_link", "broken_level5_sql_anchor_link", "missing_dict_columns", "empty_dict_unit_or_desc", "internal_pack_sku_in_dict", "incomplete_res9_dictionary", "DataradeInteractiveMapMixin", "interactive_map.js", "sql_minimap_bbox_overrides", "map_view", "tbl-wrap", "unexpected_private_imap_shell", "raw_backtick_js"):
            assert gtok in guide_txt, f"Missing geo_sandbox_test_guide.md token: {gtok}"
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

        # 9) Autonomous portal kits & exclusive pin governance (0 legacy data/exports/active references)
        wl_txt = (root / "tools/mixins/clean_datalake/mixin_clean_whitelist.py").read_text(encoding="utf-8")
        for rel_doc, doc_txt in (("AGENTS.md", agents_txt), ("COMMERCIAL_EXPORTS_CHARTER.md", charter_txt), ("geo_sandbox_test_guide.md", guide_txt), ("mixin_clean_whitelist.py", wl_txt)):
            assert "data/exports/active" not in doc_txt, f"Legacy data/exports/active reference found in {rel_doc}"
        for rel_doc, doc_txt in (("AGENTS.md", agents_txt), ("COMMERCIAL_EXPORTS_CHARTER.md", charter_txt), ("meta_prompt.yaml", meta_txt), ("geo_sandbox_test_guide.md", guide_txt)):
            assert "docs/business_sql/" not in doc_txt and "docs/portal/routes/" not in doc_txt, f"Legacy docs/business_sql/ or docs/portal/routes/ reference found in {rel_doc}"
        for tok in ("MASTER_CATALOG_AND_PRICING_MATRIX.md", "PORTAL_OFFERS_AND_PRICING_MATRIX.md", "EUR", "/ yr", "data/pins/exports/commercial_v1_0"):
            assert tok in agents_txt, f"Missing AGENTS.md autonomous governance token: {tok}"
        for gtok in ("PORTAL_OFFERS_AND_PRICING_MATRIX.md", "external_data_ref", "missing_autonomous_data_dir", "forbidden_shared_data_dir", "CERTIFIED_COMMERCIAL", "BLOCKED_TEST_ONLY", "verify_commercial_certification_guard"):
            assert gtok in guide_txt, f"Missing geo_sandbox_test_guide.md autonomous governance token: {gtok}"
