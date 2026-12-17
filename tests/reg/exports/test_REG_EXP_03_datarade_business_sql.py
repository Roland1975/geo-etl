# tests/reg/exports/test_REG_EXP_03_datarade_business_sql.py

import ast, copy, hashlib, html, json, os, re
from pathlib import Path
from typing import Any, List
import pytest, yaml

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    BANNED_VIOLET_HEX_CODES, BUSINESS_SQL_DOC_FILENAME, DATARADE_PACK_THEME_MAP, DATARADE_SKU_FLAT_PACKS,
    PORTAL_ASSETS_SUBDIR, ROLLUP_RES9_THEME_SLUG, THEME_TO_CONTRACT_ID,
)
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS
from tests.base_test import BaseGeoETLTest
from tests.reg.exports.mixin_exports import ExportsSuiteMixin

_BANNED_CRS_STR = "EPSG" + ":4326"
_SQL_FENCE_RE = re.compile(r"```sql\n(.*?)\n```", re.DOTALL)
_UNRESOLVED_PH_RE = re.compile(r"\{[A-Za-z0-9_]+\}")
_SAMPLE_LEAK_RE = re.compile(r"\b(?:arlon|luxembourg(?:ish)?|be-lu|uccle|ixelles|brussels|stib|cfl|rgtr)\b", re.IGNORECASE)


class TestRegExp03DataradeBusinessSql(ExportsSuiteMixin, BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] [GLOBAL-ARC-27] [GLOBAL-ARC-31] 15+9 multi-table / 50-SQL / 42-SVG Datarade B2B SQL & DuckDB execution."""

    def test_REG_EXP_03_datarade_business_sql(self) -> None:
        # 1) AST & fractal checks on mixin_datarade_business_sql.py (<= 295 L, 1 class, 0 base, 4 defs, 0 nested/free def, 0 violet/CRS)
        mixin_p = Path("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_business_sql.py")
        src = mixin_p.read_text(encoding="utf-8")
        assert len(src.splitlines()) <= 295 and _BANNED_CRS_STR not in src.upper()
        assert not any(hx.upper() in src.upper() for hx in BANNED_VIOLET_HEX_CODES)
        tree = ast.parse(src)
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "DataradeBusinessSqlMixin" and not cls_nodes[0].bases
        meth_nodes = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
        assert len(meth_nodes) == 4 and not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        assert all(not any(isinstance(sub, ast.FunctionDef) for sub in ast.walk(m) if sub is not m) for m in meth_nodes)
        assert len(THEME_TO_CONTRACT_ID) == 8 and ROLLUP_RES9_THEME_SLUG in THEME_TO_CONTRACT_ID and PORTAL_ASSETS_SUBDIR == "portal/assets"

        # 2) Validate real SSOT 15-model ML-ready multi-table YAML catalog (6/3/1 topology, 7..14 L, 0 04_urban_poles_ref on PRO_FULL & FREE_SAMPLE dissociation)
        tpl = yaml.safe_load(Path("config/templates/exports/datarade_business_sql_templates.yaml").read_text(encoding="utf-8"))
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        stats = proc.validate_business_sql_templates(tpl)
        assert stats == {"skus_count": 8, "active_tables_count": 0, "table_queries_count": 0, "multi_table_queries_count": 15, "alt_queries_count": 9, "total_queries_count": 24, "territory_contexts_count": 8}
        for sku_k, sc in tpl["skus"].items():
            assert sc["tables"] == {}
            for e in sc["multi_table"]:
                for sq in [str(e["sql"]), *([str(e["quick_alternative_sql"])] if "quick_alternative_sql" in e else [])]:
                    assert 7 <= len([ln for ln in sq.splitlines() if ln.strip()]) <= 14 and all(bad not in sq.upper() for bad in ("R9_ADM", "SELECT * FROM (", "ROW_NUMBER", "QUALIFY", "SPLIT_PART(", "NULLIF(TRIM(", "COALESCE(", "::DOUBLE"))
                assert str(e["business_value"]).startswith("This demonstrates") and (sku_k != "PRO_FULL" or "04_urban_poles_ref" not in e["required_tables"])
        fs = tpl["skus"]["FREE_SAMPLE"]
        fs_layers = {t for e in fs["multi_table"] for t in e["required_tables"]}
        assert fs_layers == {"01_address_grid_res12", "02_buildings_street_res12", "03_commerce_poi_res12", "04_urban_poles_res12", "05_transit_mobility_res12", "06_neighborhood_res9"}
        fs_blob = "\n".join([str(fs["sku_label"]), str(fs["decision_focus"]), *(f"{e['question']}\n{e['business_value']}\n{e['technical_qa_proof']}\n{e['sql']}\n{e['quick_alternative_question']}\n{e['quick_alternative_business_value']}\n{e['quick_alternative_sql']}\n" + "\n".join(e["sector_angles"].values()) for e in fs["multi_table"])])
        assert not _SAMPLE_LEAK_RE.search(fs_blob) and "Cross-Border" not in fs["multi_table"][0]["sector_angles"] and "anti-leakage" not in str(tpl["territory_context"]["sample_brussels_uccle"]).lower()
        by_id = {str(e["id"]): e for sc in tpl["skus"].values() for e in sc["multi_table"]}
        verbatim_exp = {"sample_m1": ("buildings_sum", "33fa61d29370bef6"), "sample_m2": ("total_pois", "29e67b0f5fe0a2cf"), "sample_m3": ("local_poi_cnt_sum", "d85a36726950f231"), "sample_m4": ("avg_calm_ratio", "82e611f1bbed578c"), "sample_m5": ("min_motorway_drive_s", "95a83bb808f7ded4"), "sample_m6": ("sample_weight", "063d6aa942bb4ce9")}
        for sid, (exp_mc, exp_h) in verbatim_exp.items():
            e = by_id[sid]
            got_v = (e["metric_col"], e["question"], e["business_value"], e["quick_alternative_question"], e["quick_alternative_business_value"], " ".join(str(e["sql"]).split()), " ".join(str(e["quick_alternative_sql"]).split()))
            assert e["metric_col"] == exp_mc and hashlib.sha256("\n".join(got_v).encode("utf-8")).hexdigest()[:16] == exp_h, f"Verbatim drift on {sid}"
        assert by_id["pro_full_m2"]["metric_col"] == "total_pois" and "SUM(p.local_poi_cnt) >= 10" in str(by_id["pro_full_m2"]["sql"]) and "avg_hub_walk_s" in str(by_id["pro_full_m2"]["sql"]) and "medical_specialist_ratio" not in str(by_id["pro_full_m2"]["sql"]) and "SUM(b.local_house_cnt) >= 10" in str(by_id["sample_m1"]["quick_alternative_sql"]) and "ORDER BY avg_stops_30m_transit DESC, houses_sum DESC" in str(by_id["sample_m1"]["quick_alternative_sql"]) and "SUM(p.local_poi_cnt) >= 10" in str(by_id["sample_m2"]["quick_alternative_sql"]) and "n_buildings_sum >= 100" in str(by_id["sample_m3"]["quick_alternative_sql"]) and "max_gtfs_countries" in str(by_id["sample_m3"]["sql"]) and "tt1_rail_station_walk_s <= 900" in str(by_id["sample_m4"]["quick_alternative_sql"]) and "min_rail_tram_walk_s" in str(by_id["sample_m4"]["quick_alternative_sql"]) and "ORDER BY avg_canopy DESC, min_park_straight_m ASC, min_rail_tram_walk_s ASC" in str(by_id["sample_m4"]["quick_alternative_sql"]) and "avg_non_res_share" in str(by_id["sample_m5"]["sql"]) and "ORDER BY min_motorway_drive_s ASC, min_ev_drive_s ASC, total_blds DESC" in str(by_id["sample_m5"]["sql"]) and "metric_unit" not in by_id["sample_m5"] and "ORDER BY avg_quiet_motorway_ratio DESC, min_motorway_drive_s ASC" in str(by_id["sample_m5"]["quick_alternative_sql"]) and "tt1_rail_station_bike_s" in str(by_id["sample_m6"]["sql"]) and all("medical_specialist_ratio" not in str(by_id["sample_m2"][k]) for k in ("sql", "quick_alternative_sql")) and all(re.search(r"SELECT\s+DISTINCT\s+ON\s*\([^)]+\)\s+s\.h3_res12,", str(by_id["sample_m6"][k])) and "s.street_name IS NOT NULL" in str(by_id["sample_m6"][k]) for k in ("sql", "quick_alternative_sql")) and all("UNKNOWN" not in str(e[k]) for e in fs["multi_table"] for k in ("sql", "quick_alternative_sql"))
        pf = tpl["skus"]["PRO_FULL"]; pf_prose = "\n".join([str(pf["sku_label"]), str(pf["decision_focus"]), *(f"{e['question']}\n{e['business_value']}\n{e['quick_alternative_question']}\n{e['quick_alternative_business_value']}\n" + "\n".join(e["sector_angles"].values()) for e in pf["multi_table"])])
        assert all(tok in str(by_id["pro_full_m1"]["sql"]) for tok in ("DISTINCT ON", ">= 0.80", "<= 900")) and all(tok in str(by_id["pro_full_m1"]["quick_alternative_sql"]) for tok in ("walk_circuity_ratio", "tt1_rail_station_walk_s", "tt1_rail_station_bike_s", "tt1_rail_station_transit_s", "tt1_rail_station_auto_s")) and all(tok in str(by_id["pro_full_m3"]["sql"]) for tok in ("cat_public_transit_10m_ped_cnt > 0", "max_gtfs_ops", "max_gtfs_countries")) and all(tok in str(by_id["pro_full_m3"]["quick_alternative_sql"]) for tok in ("max_gtfs_ops", "max_gtfs_countries")) and all("ENCLAVE_BARRIER" not in f"{e['sql']}\n{e['quick_alternative_sql']}".upper() for e in pf["multi_table"]) and not re.search(r"\b(?:tt1_[a-z0-9_]+|3d|corridor)\b", pf_prose, re.IGNORECASE)

        # 3) Build enriched contractual fixture covering 50/50 DuckDB queries (QA_MISSING_ADMIN on UNKNOWN, low-FAR Rue Villa, >=14 transit stops, 16-col poles_ref)
        rel_dir, c_root, r_root, _ = self.build_datarade_10t_fixture("bs", include_no_rail=True)

        # 4) Run Stage 30 & verify purge of legacy portal/routes/, 50 SQL / 42 SVGs, 42 showcase blocks, 13 HTML links & mono-country isolation
        (rel_dir / "datarade/docs/portal/routes").mkdir(parents=True, exist_ok=True); (rel_dir / "datarade/docs/portal/routes/stale.md").write_text("legacy", encoding="utf-8")
        lin_meta = {"parent_iso_run_id": "ISO_REF", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"}
        res = proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir, reports_out_dir=self.tmp_path / "s30_out", run_reports_dir=self.tmp_path / "run_rep", lineage_meta=lin_meta, root_dir=Path("."))
        p_dir, biz_doc = rel_dir / "datarade", rel_dir / "datarade" / "docs" / BUSINESS_SQL_DOC_FILENAME
        assert res["datarade_business_sql_doc"] == biz_doc and biz_doc.is_file() and res["summary_metrics"]["business_sql_queries_count"] == 50 and res["summary_metrics"]["business_sql_minimap_svgs_count"] == 42 and "business_sql_split_files_count" not in res["summary_metrics"] and "datarade_business_sql_route_docs" not in res
        idx_txt = biz_doc.read_text(encoding="utf-8")
        assert _BANNED_CRS_STR not in idx_txt.upper() and not _UNRESOLVED_PH_RE.search(idx_txt) and "portal/routes/" not in idx_txt and not (p_dir / "docs/business_sql").exists() and not (p_dir / "docs/portal/routes").exists()
        assert "[datarade_business_sql_templates.yaml](datarade_business_sql_templates.yaml)" in idx_txt and "[HTML Catalog Portal](portal/index.html)" in idx_txt and len(_SQL_FENCE_RE.findall(idx_txt)) == 42 and len(re.findall(r"!\[Visual Preview — [^\]]+\]\(portal/assets/[^)]+\.svg\)", idx_txt)) == 42
        assert "## Showcase Questions & Value Matrix (21 Queries)" in idx_txt and "## Showcase SQL & Top-10 Previews (42 Blocks)" in idx_txt and len(re.findall(r"(?m)^\| --- \|", idx_txt)) == 42 and all(bad not in idx_txt for bad in ("| UNKNOWN |", "Rue UnknownMax", "0.109999", "1.259999")) and "SELECT * FROM (" not in idx_txt.upper()
        dr_routes, cat_map = res["portal_scopes"]["datarade"]["routes"], {"PUBLIC_LISTING": "public", "PRIVATE_OFFER": "private", "FREE_SAMPLE": "free_sample"}
        html_links = re.findall(r"\[`([^`]+)`\]\((portal/[^/\s]+/(?:public|private|free_sample)/[^/\s]+/index\.html)\)", idx_txt)
        assert len(html_links) == 13 and all(f"[`{r['route_id']}`](portal/{r['territory_slug']}/{cat_map[str(r['exposure_mode'])]}/{r['sku_id']}/index.html)" in idx_txt and (p_dir / "docs" / f"portal/{r['territory_slug']}/{cat_map[str(r['exposure_mode'])]}/{r['sku_id']}/index.html").is_file() for r in dr_routes)
        bru_secs = re.findall(r"(?ms)^###\s+\[dr_sample_brussels_free\]\s+(\S+)\s+—\s+([^\n]+)\n(.*?)(?=^###\s+\[|\Z)", idx_txt); bru_txt = "\n".join(f"{t}\n{b}" for _, t, b in bru_secs)
        assert len(bru_secs) == 12 and "luxembourg" not in bru_txt.lower() and "cross-border" not in bru_txt.lower() and "sample_weight" in bru_txt and "calm_street_ratio" in bru_txt and bru_txt.count("_alt.svg)") == 6 and by_id["sample_m1"]["quick_alternative_business_value"] in bru_txt and by_id["sample_m1"]["quick_alternative_business_value"] != by_id["sample_m1"]["business_value"]
        assert '<div class="tbl-wrap sql-preview-wrap"><table class="sql-preview-tbl">' in (p_dir / "docs/portal/sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html").read_text(encoding="utf-8") and "Rue NoRail" not in (p_dir / "docs/portal/be_national/private/V1_PROPTECH_RESIDENTIAL/index.html").read_text(encoding="utf-8") and "Rue NoRail" not in idx_txt.split("### [dr_corridor_public] pro_full_m1")[1].split("### [dr_corridor_public] pro_full_m2")[0]
        for mf_p, rel_pfx in ((p_dir / "manifests/release_manifest.json", "docs/"), (rel_dir / "manifests/release_manifest.json", "datarade/docs/")):
            roles = {f["path"]: f["artifact_role"] for f in json.loads(mf_p.read_text(encoding="utf-8"))["files"]}
            assert roles[f"{rel_pfx}{BUSINESS_SQL_DOC_FILENAME}"] == "portal_kit_doc" and not any("portal/routes/" in k for k in roles)

        # 5) Real DuckDB execution of 50/50 SQL blocks (42 MD showcase + 8 private HTML L4) & native PRO_FULL quick_alternative_* HTML check
        showcase_sqls = [(r_id, _SQL_FENCE_RE.findall(body)[0]) for r_id, _, body in re.findall(r"(?ms)^###\s+\[([^\]]+)\]\s+\S+\s+—\s+([^\n]+)\n(.*?)(?=^###\s+\[|\Z)", idx_txt)]
        priv_sqls = [(str(r["route_id"]), html.unescape(m)) for r in dr_routes if r["exposure_mode"] == "PRIVATE_OFFER" for m in re.findall(r'<pre class="sql-block"><code>(.*?)</code></pre>', (p_dir / "docs/portal" / str(r["territory_slug"]) / "private" / str(r["sku_id"]) / "index.html").read_text(encoding="utf-8"), re.DOTALL)]
        route_sqls = [*showcase_sqls, *priv_sqls]; assert len(showcase_sqls) == 42 and len(priv_sqls) == 8 and len(route_sqls) == 50
        arlon_be_lu_ok, prev_cwd = False, Path.cwd()
        try:
            os.chdir(p_dir)
            for idx, (rid, sql_q) in enumerate(route_sqls, start=1):
                q_s, q_u = sql_q.strip(), sql_q.strip().upper()
                assert q_s.endswith("LIMIT 10;") and "JOIN" in q_u and 7 <= len([ln for ln in q_s.splitlines() if ln.strip()]) <= 14
                assert all(bad not in q_u for bad in ("R9_ADM", "SELECT * FROM (", "ROW_NUMBER", "QUALIFY", "SPLIT_PART(", "NULLIF(TRIM(", "COALESCE(", "::DOUBLE"))
                cur = self.db.execute(q_s)
                cols, rows = [d[0] for d in (cur.description or [])], cur.fetchall()
                assert 1 <= len(rows) <= 10 and (cols[0] not in ("h3_res12", "h3_res9_hex") or "sample_weight" in cols), f"Query #{idx} ({rid}) invalid cols={cols} rows={len(rows)}"
                if "country_iso2" in cols:
                    assert all(r[cols.index("country_iso2")] != "UNKNOWN" for r in rows)
                if "GROUP BY 1, 2, 3" in q_u and cols[:3] == ["country_iso2", "municipality_name", "street_name"]:
                    assert len({(r[0], r[1], r[2]) for r in rows}) == len(rows)
                if "avg_rail_tc_s" in cols:
                    assert all(r[cols.index("avg_rail_tc_s")] is not None and float(r[cols.index("avg_rail_tc_s")]) <= 1800.0 for r in rows)
                if rid == "dr_be_v1_proptech" and "tt1_rail_station_transit_s" in cols:
                    assert all(r[cols.index("tt1_rail_station_transit_s")] is not None and float(r[cols.index("tt1_rail_station_transit_s")]) <= 1800.0 for r in rows)
                r0 = dict(zip(cols, rows[0]))
                assert any((k in r0 and r0[k] is not None) for k in ("h3_res12", "h3_res9_hex", "rep_h3_res12")) or ("pole_lat" in r0 and "pole_lon" in r0 and r0["pole_lat"] is not None) or ("centroid_lat" in r0 and "centroid_lon" in r0 and r0["centroid_lat"] is not None)
                if rid == "dr_sample_arlon_lux_border" and "country_iso2" in cols and "sample_weight" in cols and {"BE", "LU"}.issubset({r[cols.index("country_iso2")] for r in rows}):
                    arlon_be_lu_ok = True
        finally:
            os.chdir(prev_cwd)
        assert arlon_be_lu_ok
        pf_html = (p_dir / "docs/portal/be_national/public/PRO_FULL/index.html").read_text(encoding="utf-8"); assert pf_html.count('<div class="sql-alt">') == 3 and all(by_id[f"pro_full_m{i}"]["quick_alternative_business_value"] in pf_html for i in (1, 2, 3))

        # 6) Negative Fail-Fast [REG-EXP-03] template guards (7..14 L, 'This demonstrates', forbidden SQL syntax & preview_rows < 1 / bool)
        muts: List[Any] = [
            lambda c: c["territory_context"].clear(),
            lambda c: c["territory_context"].__setitem__("sample_brussels_uccle", "Cross-border Arlon Luxembourg slice."),
            lambda c: c["skus"].pop("PRO_FULL"),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"].pop(),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"].pop(),
            lambda c: c["skus"]["PRO_FULL"]["tables"].__setitem__("02_buildings_street_res12", [copy.deepcopy(c["skus"]["PRO_FULL"]["multi_table"][0])]),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1]["required_tables"].append("04_urban_poles_ref"),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].pop("metric_col"),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("business_value", "This demonstrates GeoParquet schema QA for evaluators."),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("business_value", "Highlights prime urban housing streets without prefix."),
            lambda c: c["skus"]["FREE_SAMPLE"].__setitem__("sku_label", "Free Sample Uccle & Arlon"),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0]["sector_angles"].__setitem__("Cross-Border", "Border footprint."),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", "SELECT p.country_iso2, p.local_poi_cnt, p.h3_res12 FROM read_parquet('{tbl_03_commerce_poi_res12}') p JOIN read_parquet('{tbl_04_urban_poles_res12}') u USING (h3_res12) WHERE p.country_iso2 != 'UNKNOWN' LIMIT {preview_limit};"),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][1]["sql"]).replace("p.municipality_name", "split_part(p.municipality_name, ' - ', 1)")),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][1]["sql"]).replace("p.brand_affluence_score", "p.brand_affluence_score::DOUBLE")),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][1]["sql"]).replace("ORDER BY", "QUALIFY ROW_NUMBER() OVER (ORDER BY p.h3_res12) = 1\nORDER BY")),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][1]["sql"]).replace("p.country_iso2 != 'UNKNOWN' AND ", "")),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][0]["sql"]).replace(" AND t.tt1_rail_station_transit_s IS NOT NULL", "")),
            lambda c: c["skus"]["V1_PROPTECH_RESIDENTIAL"]["multi_table"][0].__setitem__("sql", "SELECT * FROM (\n" + str(c["skus"]["V1_PROPTECH_RESIDENTIAL"]["multi_table"][0]["sql"]).replace("LIMIT {preview_limit};", ")\nLIMIT {preview_limit};")),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].pop("quick_alternative_sql"),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_sql", "SELECT s.country_iso2, s.h3_res12 FROM read_parquet('{tbl_01_address_grid_res12}') s JOIN read_parquet('{tbl_02_buildings_street_res12}') b USING (h3_res12) WHERE s.qa_status_code = 'OK' LIMIT {preview_limit};"),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_sql", "\n".join(["SELECT", "s.country_iso2,", "s.street_name,", "s.h3_res12", "FROM read_parquet('{tbl_01_address_grid_res12}') s", "WHERE s.qa_status_code = 'OK'", "LIMIT {preview_limit};"])),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_sql", str(c["skus"]["FREE_SAMPLE"]["multi_table"][0]["quick_alternative_sql"]).replace("{tbl_05_transit_mobility_res12}", "{tbl_05_transit_travel_times_res12}")),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_question", "Which Arlon residential streets have houses?"),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][3]["sector_angles"].__setitem__("Mobility", "Walk to stop (tt1_bus_stop_walk_s)."), lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("business_value", "This demonstrates 3D building density."), lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0]["sector_angles"].__setitem__("PropTech", "Ranks 3D residential streets."), lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_business_value", "This demonstrates schema QA audit."), lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_business_value", "Missing prefix on alt value."), lambda c: c["skus"]["V1_PROPTECH_RESIDENTIAL"]["multi_table"][0].__setitem__("quick_alternative_business_value", "This demonstrates orphan alt value."), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0]["sector_angles"].__setitem__("Mobility", "Rail time (tt1_rail_station_transit_s)."), lambda c: c["skus"]["PRO_FULL"].__setitem__("sku_label", "Pro Full 3D Morphology"), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("business_value", "This demonstrates 3D density."), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][0]["sql"]).replace("= 'OK'", "IN ('OK', 'ENCLAVE_BARRIER')")), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].pop("quick_alternative_sql"), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].pop("quick_alternative_business_value"),
        ]
        for mut in muts:
            bad_tpl = copy.deepcopy(tpl); mut(bad_tpl)
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"): proc.validate_business_sql_templates(bad_tpl)
        for bad_lim in (0, -1, True):
            bad_proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=dict(cfg_s30, **{"exp_assemble_portal_kits_and_map.business_sql_preview_rows": bad_lim}))
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"): bad_proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=self.tmp_path / f"bad_{bad_lim}", root_dir=Path("."))
        assert set(DATARADE_SKU_FLAT_PACKS.keys()) == set(tpl["skus"].keys()) and len(DATARADE_PACK_THEME_MAP) == 7 and all(not any(pat.search(c) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS) for c in ("h3_res12", "h3_res9", "pole_target_res9"))
