# tests/reg/exports/test_REG_EXP_04_sandbox_business_sql_gate.py

import ast, html, json
from pathlib import Path
from typing import Any, List, Tuple
import geopandas as gpd, pyarrow as pa, pyarrow.parquet as pq, pyproj, pytest
from shapely.geometry import Polygon

from core.engine import ConnectionTracker, get_duckdb_connection
from tests.base_test import BaseGeoETLTest
from tools.mixins.sandbox_validator import BUSINESS_SQL_DOC_REL, PORTAL_EXCLUSIVE_FILENAMES, PORTAL_REQUIRED_KIT_FILES
from tools.sandbox_validator import SandboxValidatorTool

_BANNED_CRS_TOK = "EPSG" + ":4326"
_SVG_MM_OK = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 560" width="1200" height="560"><defs><clipPath id="c1"><rect x="16" y="82" width="780" height="462"/></clipPath></defs><rect width="1200" height="560" fill="#F8FAFC"/><g clip-path="url(#c1)"><circle cx="200" cy="200" r="7" fill="#2563EB"/></g><text font-family="DejaVu Sans">dr_sample_brussels_free</text><text font-family="DejaVu Sans">Question</text><text font-family="DejaVu Sans">Top Preview Locations</text><text font-family="DejaVu Sans">1. Top 1</text></svg>\n'
_PRIV_HTML_LINKS = '<a href="../../../sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html">B</a><a href="../../../sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html">A</a>'


class TestRegExp04SandboxBusinessSqlGate(BaseGeoETLTest):
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Real DuckDB gate for unified Datarade SQL, 1200x560 SVGs & PRO_FULL alt."""

    def test_REG_EXP_04_sandbox_business_sql_gate(self) -> None:
        # 1) AST, fractal & GLOBAL-ARC-23 compliance on SandboxBusinessSqlMixin and constants
        mx_src = Path("tools/mixins/sandbox_validator/mixin_sandbox_business_sql.py").read_text(encoding="utf-8")
        assert len(mx_src.splitlines()) <= 210 and "duckdb.connect(" not in mx_src
        mx_tree = ast.parse(mx_src)
        cls_nodes = [n for n in mx_tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "SandboxBusinessSqlMixin" and not cls_nodes[0].bases
        all_defs = [n for n in ast.walk(mx_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert 3 <= len(all_defs) <= 4 and len([n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]) == len(all_defs)
        assert BUSINESS_SQL_DOC_REL in PORTAL_REQUIRED_KIT_FILES["datarade"] and "docs/datarade_business_sql_templates.yaml" in PORTAL_REQUIRED_KIT_FILES["datarade"] and len(PORTAL_REQUIRED_KIT_FILES["datarade"]) == 16
        assert "BUSINESS_USE_CASES_AND_SQL.md" in PORTAL_EXCLUSIVE_FILENAMES["datarade"] and "datarade_business_sql_templates.yaml" in PORTAL_EXCLUSIVE_FILENAMES["datarade"] and len(PORTAL_EXCLUSIVE_FILENAMES["datarade"]) == 6

        # 2) core.engine.get_duckdb_connection(..., load_spatial=False) & ConnectionTracker lifecycle
        tracker, ctx_id = ConnectionTracker(), "test_reg_exp_04_no_spatial"
        with get_duckdb_connection({"engine.mode": "memory"}, context_id=ctx_id, load_spatial=False) as conn:
            assert ctx_id in tracker.active_connections and conn.execute("SELECT 42").fetchone() == (42,)
        assert ctx_id not in tracker.active_connections

        # 3) Build Datarade fixture covering FREE_SAMPLE (6+6), PUBLIC_LISTING (3+0..3), PRIVATE_OFFER (1/0) — unified MD + HTML L4/L5
        pdir = self.tmp_path / "release_v1.0/datarade"
        d_sample, d_pub = pdir / "data/free_sample/sample_brussels_uccle/FREE_SAMPLE", pdir / "data/public/be_national/PRO_FULL"; d_sample.mkdir(parents=True, exist_ok=True); d_pub.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({"h3_res12": pa.array([101, 102, 103], type=pa.int64()), "n_buildings": pa.array([2, 5, 8], type=pa.int32()), "qa_status_code": pa.array(["OK", "OK", "ENCLAVE_BARRIER"], type=pa.string())}), (d_sample / "sample_01_address_grid_res12.parquet").as_posix())
        pq.write_table(pa.table({"h3_res12": pa.array([101, 102], type=pa.int64()), "local_poi_cnt": pa.array([3, 7], type=pa.int32())}), (d_pub / "be_02_buildings_street_res12_part01.parquet").as_posix())
        pq.write_table(pa.table({"h3_res12": pa.array([103, 104], type=pa.int64()), "local_poi_cnt": pa.array([9, 1], type=pa.int32())}), (d_pub / "be_02_buildings_street_res12_part02.parquet").as_posix())
        crs84 = pyproj.CRS.from_user_input("OGC:CRS84")
        polys = [Polygon([(4.35, 50.81), (4.36, 50.81), (4.36, 50.82), (4.35, 50.82)]), Polygon([(4.36, 50.81), (4.37, 50.81), (4.37, 50.82), (4.36, 50.82)])]
        gdf = gpd.GeoDataFrame({"h3_res9": pa.array([10, 20], type=pa.int64()).to_pandas(), "h3_res9_hex": ["89a", "89b"], "n_buildings_sum": pa.array([4, 9], type=pa.int32()).to_pandas()}, geometry=polys, crs=crs84)
        gpq_p = d_sample / "sample_06_neighborhood_res9.geoparquet"
        gdf.to_parquet(gpq_p.as_posix(), schema_version="1.1.0", write_covering_bbox=True)
        gtbl = pq.read_table(gpq_p.as_posix()); gmd = dict(gtbl.schema.metadata or {}); gobj = json.loads(gmd[b"geo"].decode("utf-8"))
        gobj["columns"]["geometry"]["crs"] = crs84.to_json_dict(); gmd[b"geo"] = json.dumps(gobj).encode("utf-8")
        pq.write_table(gtbl.replace_schema_metadata(gmd), gpq_p.as_posix())

        s_pq, p_pq = "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet", "data/public/be_national/PRO_FULL/be_02_buildings_street_res12_part*.parquet"
        g_pq = "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_06_neighborhood_res9.geoparquet"
        qs_s: List[Tuple[str, str]] = [(f"m{i}", f"SELECT a.h3_res12, a.n_buildings, p.local_poi_cnt FROM read_parquet('{s_pq}') a JOIN read_parquet('{p_pq}') p ON a.h3_res12 = p.h3_res12 WHERE a.n_buildings >= {i - 1} ORDER BY p.local_poi_cnt DESC LIMIT {i};") for i in range(1, 6)] + [("m6", f"SELECT g.h3_res9_hex, g.n_buildings_sum, COUNT(*) AS n_c FROM read_parquet('{g_pq}') g CROSS JOIN read_parquet('{s_pq}') a GROUP BY 1, 2 ORDER BY 2 DESC LIMIT 2;")]
        qs_s_alt: List[Tuple[str, str]] = [(f"m{i}_alt", f"SELECT a.h3_res12, a.n_buildings FROM read_parquet('{s_pq}') a JOIN read_parquet('{p_pq}') p ON a.h3_res12 = p.h3_res12 WHERE a.n_buildings >= {i - 1} ORDER BY a.n_buildings ASC LIMIT {i};") for i in range(1, 6)] + [("m6_alt", f"SELECT a.h3_res12 FROM read_parquet('{s_pq}') a JOIN read_parquet('{p_pq}') p ON a.h3_res12 = p.h3_res12 WHERE 1 = 0 LIMIT 2;")]
        qs_p: List[Tuple[str, str]] = [(f"pm{i}", f"SELECT a.h3_res12, p.local_poi_cnt FROM read_parquet('{s_pq}') a INNER JOIN read_parquet('{p_pq}') p ON a.h3_res12 = p.h3_res12 WHERE p.local_poi_cnt >= {i} ORDER BY p.local_poi_cnt DESC LIMIT {i + 1};") for i in range(1, 4)]
        q_pm1_alt = f"SELECT a.h3_res12 FROM read_parquet('{s_pq}') a JOIN read_parquet('{p_pq}') p ON a.h3_res12 = p.h3_res12 WHERE 1 = 0 LIMIT 1;"
        q_v1, q_no_join = f"SELECT a.h3_res12, p.local_poi_cnt FROM read_parquet('{s_pq}') a JOIN read_parquet('{p_pq}') p ON a.h3_res12 = p.h3_res12 WHERE a.n_buildings >= 2 LIMIT 2;", f"SELECT h3_res12, local_poi_cnt FROM read_parquet('{p_pq}') LIMIT 2;"

        md_p, assets_dir = pdir / BUSINESS_SQL_DOC_REL, pdir / "docs/portal/assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        for rid, pairs in (("dr_sample_brussels_free", [*qs_s, *qs_s_alt]), ("dr_be_public", qs_p)):
            for qid, _ in pairs: (assets_dir / f"{rid}_{qid}.svg").write_text(_SVG_MM_OK, encoding="utf-8")
        mk_blk: Any = lambda rid, qid, sq, zero=False: f"### [{rid}] {qid} — {'Quick Alternative: ' if qid.endswith('_alt') else ''}Question {qid}\n- **Business and Commercial Value**: This demonstrates value {qid}\n```sql\n{sq}\n```\n" + ("_0 rows returned for current dataset slice._" if zero else "| col |\n| --- |\n| 1 |") + f"\n![Visual Preview — {qid}](portal/assets/{rid}_{qid}.svg)"
        md_idx_hdr = "# Datarade Business SQL\n| 1 | [`dr_sample_brussels_free`](portal/sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html) |\n| 2 | [`dr_be_public`](portal/be_national/public/PRO_FULL/index.html) |\n| 3 | [`dr_be_v1_proptech`](portal/be_national/private/V1_PROPTECH_RESIDENTIAL/index.html) |\n"
        base_blks = [*(mk_blk("dr_sample_brussels_free", q, s) for q, s in qs_s), *(mk_blk("dr_sample_brussels_free", q, s, q == "m6_alt") for q, s in qs_s_alt), *(mk_blk("dr_be_public", q, s) for q, s in qs_p)]
        md_ok = f"{md_idx_hdr}\n## Showcase SQL & Top-10 Previews ({len(base_blks)} Blocks)\n\n" + "\n\n".join(base_blks) + "\n"
        md_p.write_text(md_ok, encoding="utf-8")

        portal_root = pdir / "docs/portal"; l1_p = portal_root / "index.html"; l1_p.parent.mkdir(parents=True, exist_ok=True)
        (portal_root / "style.css").write_text(":root{--bg:#0B1120;--cyan:#22D3EE;}body{background:var(--bg);}\n", encoding="utf-8")
        js_p, js_ok = portal_root / "interactive_map.js", "(function(){'use strict';var ok='OGC:CRS84';})();\n"; js_p.write_text(js_ok, encoding="utf-8")
        l1_ok = '<!DOCTYPE html><html><head><link rel="stylesheet" href="style.css"><script src="interactive_map.js" defer></script></head><body><a href="../BUSINESS_USE_CASES_AND_SQL.md">Business SQL</a></body></html>\n'
        l1_p.write_text(l1_ok, encoding="utf-8")
        mk_cards: Any = lambda items, tbl_hrefs=(), extra="", with_map=True, with_id=True, alts=(), rid_pfx="dr_sample_brussels_free": (
            "<!DOCTYPE html><html><body>" + "".join(
                f'<div class="sql-card"' + (f' id="sql-{qid}"' if with_id else '') + '><button type="button" class="copy-sql-btn">Copy SQL</button>'
                + "".join(f'<a class="tbl-link" href="{th}"><code>t</code></a>' for th in tbl_hrefs)
                + '<ul class="angle-list"><li><span class="angle-pill">PropTech</span><span class="angle-desc">Sector insight</span></li></ul>'
                + f'<pre class="sql-block"><code>{html.escape(q)}</code></pre><table class="sql-preview-tbl"><thead><tr><th>c</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>'
                + (f'<figure class="sql-map"><img src="../../../assets/{svg_n}" alt="m"><div class="imap-shell" data-imap="{{}}"></div></figure>' if with_map and svg_n else "")
                + (f'<div class="sql-alt"><button type="button" class="copy-sql-btn">Copy SQL</button><pre class="sql-block"><code>{html.escape(alts[i][1])}</code></pre>' + ('<p class="sql-meta">DuckDB Preview (TOP 10): 0 rows returned.</p>' if alts[i][0] in ("m6_alt", "pm1_alt") else '<table class="sql-preview-tbl"><thead><tr><th>c</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>') + f'<figure class="sql-map"><img src="../../../assets/{rid_pfx}_{alts[i][0]}.svg" alt="a"><div class="imap-shell" data-imap="{{}}"></div></figure></div>' if i < len(alts) else "") + "</div>"
                for i, (qid, q, svg_n) in enumerate(items)
            ) + extra + "</body></html>\n"
        )
        mk_l5: Any = lambda qids: "<!DOCTYPE html><html><body><ul>" + "".join(f'<li><a class="tbl-link" href="index.html#sql-{qid}"><code>{qid}</code></a></li>' for qid in qids) + "</ul></body></html>\n"
        d_s_html, d_p_html, d_v1_html = portal_root / "sample_brussels_uccle/free_sample/FREE_SAMPLE", portal_root / "be_national/public/PRO_FULL", portal_root / "be_national/private/V1_PROPTECH_RESIDENTIAL"
        for hd in (d_s_html, d_p_html, d_v1_html): hd.mkdir(parents=True, exist_ok=True)
        l2_sample, l3_sample = portal_root / "sample_brussels_uccle/index.html", portal_root / "sample_brussels_uccle/free_sample/index.html"
        l2_s_ok = l3_s_ok = "<!DOCTYPE html><html><body>Brussels Uccle overview</body></html>\n"
        l2_sample.write_text(l2_s_ok, encoding="utf-8"); l3_sample.write_text(l3_s_ok, encoding="utf-8")
        l4_sample, l4_pub, l4_v1 = d_s_html / "index.html", d_p_html / "index.html", d_v1_html / "index.html"
        l5_s, l5_p, l5_v1 = [d_s_html / "s_1.html", d_s_html / "s_2.html"], [d_p_html / "be_02_part01.html", d_p_html / "be_02_part02.html", d_p_html / "p_2.html"], [d_v1_html / "v1_01.html", d_v1_html / "v1_02.html"]
        for hp in l5_s: hp.write_text(mk_l5(["m1", "m6"]), encoding="utf-8")
        l5_p0_ok, l5_p2_ok = mk_l5(["pm1", "pm2"]), '<!DOCTYPE html><html><body><ul><li><a class="tbl-link" href="../../../sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html#sql-m6"><code>M6</code></a></li></ul></body></html>\n'
        for hp in l5_p[:2]: hp.write_text(l5_p0_ok, encoding="utf-8")
        l5_p[2].write_text(l5_p2_ok, encoding="utf-8")
        for hp in l5_v1: hp.write_text(mk_l5(["v1"]), encoding="utf-8")
        l4_s_ok, l4_p_ok = mk_cards([(qid, q, f"dr_sample_brussels_free_{qid}.svg") for qid, q in qs_s], ("s_1.html", "s_2.html"), alts=qs_s_alt), mk_cards([(qid, q, f"dr_be_public_{qid}.svg") for qid, q in qs_p], ("be_02_part01.html", "p_2.html"))
        l4_v1_ok = mk_cards([("v1", q_v1, "")], ("v1_01.html", "v1_02.html"), _PRIV_HTML_LINKS, False)
        for hp, txt in ((l4_sample, l4_s_ok), (l4_pub, l4_p_ok), (l4_v1, l4_v1_ok)): hp.write_text(txt, encoding="utf-8")

        # 4) Positive end-to-end execution (15 MD showcase + 1 private HTML = 16 DuckDB queries, 15 SVGs) + synthetic PRO_FULL quick_alternative_* PASS/FAIL
        tool = SandboxValidatorTool(root_dir=Path("."), config=self.config)
        res = tool.validate_datarade_business_sql_duckdb(pdir)
        assert res["status"] == "PASS" and res["route_links_count"] == 3 and res["svg_minimaps_validated"] == 15
        assert res["markdown_queries_count"] == 15 and res["duckdb_queries_executed"] == 16 and res["total_rows_returned"] >= 15
        assert res["level4_pages"] == 3 and res["level5_pages"] == 7 and res["html_sql_maps_checked"] == 15 and res["html_preview_tables_checked"] == 15
        assert tool.execute_duckdb_business_sql_queries(pdir, ["SELECT 'BE' AS country_iso2, 'Uccle - Ukkel' AS municipality_name, 420.0 AS avg_rail_tc_s;"])["status"] == "PASS"

        pm1_alt_svg = assets_dir / "dr_be_public_pm1_alt.svg"; pm1_alt_svg.write_text(_SVG_MM_OK, encoding="utf-8")
        md_alt = f"{md_idx_hdr}\n## Showcase SQL & Top-10 Previews (16 Blocks)\n\n" + "\n\n".join([*base_blks, mk_blk("dr_be_public", "pm1_alt", q_pm1_alt, True)]) + "\n"
        l4_p_alt = mk_cards([(qid, q, f"dr_be_public_{qid}.svg") for qid, q in qs_p], ("be_02_part01.html", "p_2.html"), alts=[("pm1_alt", q_pm1_alt)], rid_pfx="dr_be_public")
        md_p.write_text(md_alt, encoding="utf-8"); l4_pub.write_text(l4_p_alt, encoding="utf-8")
        res_alt = tool.validate_datarade_business_sql_duckdb(pdir)
        assert res_alt["status"] == "PASS" and res_alt["markdown_queries_count"] == 16 and res_alt["duckdb_queries_executed"] == 17 and res_alt["svg_minimaps_validated"] == 16
        l4_pub.write_text(l4_p_alt.replace('<table class="sql-preview-tbl"><thead><tr><th>c</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>', '<p class="sql-meta">DuckDB Preview (TOP 10): 0 rows returned.</p>', 1), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-EXP-04\].*missing_sql_preview_tbl"): tool.validate_datarade_business_sql_duckdb(pdir)
        l4_pub.write_text(l4_p_alt + '<div class="sql-alt"></div><div class="sql-alt"></div><div class="sql-alt"></div>', encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[REG-EXP-04\].*missing_html_sql_alt"): tool.validate_datarade_business_sql_duckdb(pdir)
        md_p.write_text(md_ok, encoding="utf-8"); l4_pub.write_text(l4_p_ok, encoding="utf-8"); pm1_alt_svg.unlink()

        # 5) Fail-Fast negative guards: legacy dirs/links, unified MD showcase, parity, SVG, DuckDB & HTML L4/L5
        md_p.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[REG-EXP-04\]"): tool.validate_datarade_business_sql_duckdb(pdir)
        md_p.write_text(md_ok, encoding="utf-8")
        for leg_d, rx in ((pdir / "docs/business_sql", r"forbidden_legacy_business_sql_dir"), (pdir / "docs/portal/routes", r"forbidden_legacy_portal_routes_dir")):
            leg_d.mkdir(parents=True, exist_ok=True)
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.validate_datarade_business_sql_duckdb(pdir)
            leg_d.rmdir()
        for bad_md, rx in (
            (md_ok + "\n- [old](portal/routes/old.md)\n", r"forbidden_legacy_portal_routes_link"),
            ("# No links\n" + "\n\n".join(base_blks), r"missing_route_html_links"),
            ("# Idx\n- [g](portal/ghost/public/PRO_FULL/index.html)\n" + "\n\n".join(base_blks), r"missing_route_html_target"),
            (md_idx_hdr + "\n## Showcase SQL & Top-10 Previews (0 Blocks)\n", r"no_sql_blocks"),
            (f"# Bad {_BANNED_CRS_TOK}\n" + md_ok, r"banned_crs"),
            (md_ok.replace("LIMIT 1;", "LIMIT {preview_limit};", 1), r"unresolved_placeholder"),
            (md_ok.replace("(15 Blocks)", "(14 Blocks)"), r"invalid_showcase_digest_blocks"),
            (f"{md_idx_hdr}\n## Showcase SQL & Top-10 Previews (14 Blocks)\n\n" + "\n\n".join(base_blks[:-1]) + "\n", r"Markdown/HTML showcase SQL parity mismatch"),
            (md_ok.replace("- **Business and Commercial Value**: This demonstrates value m1\n", "", 1), r"missing_business_value"),
            (md_ok.replace("This demonstrates value m1", "This demonstrates schema QA audit", 1), r"bv_qa_jargon_leak"),
            (md_ok.replace("This demonstrates value m1", "This demonstrates Luxembourg cross-border value", 1), r"brussels_lux_leak"),
            (md_ok.replace("This demonstrates value pm1", "**Cross-Border**: leaked", 1), r"mono_country_xborder_leak"),
            (md_ok.replace("![Visual Preview — m6](portal/assets/dr_sample_brussels_free_m6.svg)", ""), r"missing_md_svg_ref"),
            (md_ok.replace("| col |\n| --- |\n| 1 |", "", 1), r"missing_md_preview_table"),
            (md_ok.replace("portal/assets/dr_sample_brussels_free_m1.svg", "portal/assets/ghost.svg", 1), r"missing_sql_minimap_svg"),
            (md_ok.replace(s_pq, "../outside.parquet", 1), r"unconfined_read_parquet_path"),
        ):
            md_p.write_text(bad_md, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.validate_datarade_business_sql_duckdb(pdir)
        md_p.write_text(md_ok, encoding="utf-8")

        svg_0 = assets_dir / "dr_sample_brussels_free_m1.svg"
        for bad_svg, rx in (("<svg><text>A & B</text></svg>", r"invalid_svg_xml"), (_SVG_MM_OK.replace("#F8FAFC", "#CC79A7"), r"svg_banned_violet"), (_SVG_MM_OK.replace("</svg>", '<text paint-order="stroke">B</text></svg>'), r"svg_banned_paint_order"), (_SVG_MM_OK.replace("clipPath", "g"), r"svg_missing_clip_path"), (_SVG_MM_OK.replace("Top 1", "631001234567890"), r"svg_raw_h3_preview_label"), (_SVG_MM_OK.replace("1200 560", "800 450"), r"svg_invalid_viewbox"), (_SVG_MM_OK.replace("Question", "SQL Spatial Preview"), r"svg_forbidden_legacy_label"), (_SVG_MM_OK.replace("Question", "Topographic Legend"), r"svg_forbidden_legacy_label"), (_SVG_MM_OK.replace("Question", "Mapped Points:"), r"svg_forbidden_legacy_label"), (_SVG_MM_OK.replace("Question", "Static Option A"), r"svg_forbidden_legacy_label")):
            svg_0.write_text(bad_svg, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.validate_datarade_business_sql_duckdb(pdir)
        svg_0.write_text(_SVG_MM_OK, encoding="utf-8")

        for bad_q, rx in ((["SELECT * FROM read_parquet('../esc.parquet');"], r"Unconfined read_parquet path"), ([], r"Cannot execute empty"), ([f"SELECT bad_col FROM read_parquet('{s_pq}');"], r"DuckDB execution failed"), ([f"SELECT h3_res12 FROM read_parquet('{s_pq}') WHERE 1 = 0;"], r"returned 0 rows"), (["SELECT 'UNKNOWN' AS country_iso2;"], r"unknown_country_iso2"), (["SELECT 'UNKNOWN' AS country_iso2_dominant;"], r"unknown_country_iso2"), (["SELECT 'BE' AS country_iso2, CAST(NULL AS DOUBLE) AS avg_rail_tc_s;"], r"null_rail_tc_s"), ([f"SELECT h3_res12, CAST(NULL AS INTEGER) AS v FROM read_parquet('{s_pq}') LIMIT 1;"], r"null_free_sample_cell")):
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.execute_duckdb_business_sql_queries(pdir, bad_q)
        assert tool.execute_duckdb_business_sql_queries(pdir, [f"SELECT h3_res12, CAST(NULL AS INTEGER) AS v FROM read_parquet('{p_pq}') LIMIT 1;"])["status"] == "PASS"
        with pytest.raises(ValueError, match=r"\[REG-EXP-04\].*All quick_alternative_sql queries returned 0 rows globally"):
            tool.execute_duckdb_business_sql_queries(pdir, ["SELECT 1 AS x WHERE 1 = 0;"], allow_zero_row_queries=["SELECT 1 AS x WHERE 1 = 0;"])

        for target_hp, orig_txt, bad_txt, rx in (
            (l1_p, l1_ok, "<!DOCTYPE html><html><body><a href='../CHANGELOG.md'>No</a></body></html>\n", r"missing_l1_business_sql_link"),
            (l2_sample, l2_s_ok, l2_s_ok + "<p>sample_arlon_lux_border</p>", r"brussels_lux_leak"),
            (l3_sample, l3_s_ok, l3_s_ok + "<p>Luxembourg</p>", r"brussels_lux_leak"),
            (l4_sample, l4_s_ok, l4_s_ok + "<p>sample_arlon_lux_border</p>", r"brussels_lux_leak"),
            (l4_sample, l4_s_ok, l4_s_ok.replace('<div class="sql-alt">', '<div class="x">', 1), r"missing_html_sql_alt"),
            (l4_sample, l4_s_ok, l4_s_ok.replace("Sector insight", "Walk tt1_rail_station_walk_s", 1), r"free_sample_raw_tt1_angle"),
            (l4_pub, l4_p_ok, l4_p_ok.replace("PropTech", "Cross-Border", 1), r"mono_country_xborder_leak"),
            (l4_pub, l4_p_ok, mk_cards([(qs_p[0][0], qs_p[0][1], "dr_be_public_pm1.svg")], ("be_02_part01.html", "p_2.html")), r"invalid_level4_sql_block_count"),
            (l4_pub, l4_p_ok, mk_cards([(qid, q, f"dr_be_public_{qid}.svg") for qid, q in qs_p], ("be_02_part01.html", "p_2.html"), "", True, False), r"missing_level4_sql_card_id"),
            (l5_p[0], l5_p0_ok, mk_cards([("pm1", qs_p[0][1], "dr_be_public_pm1.svg")]), r"invalid_level5_sql_block_count"),
            (l5_p[0], l5_p0_ok, "<!DOCTYPE html><html><body>No anchor</body></html>\n", r"missing_level5_sql_anchor_link"),
            (l5_p[0], l5_p0_ok, mk_l5(["ghost_id"]), r"broken_level5_sql_anchor_link"),
            (l5_p[2], l5_p2_ok, l5_p2_ok.replace("#sql-m6", "#sql-ghost"), r"broken_level5_sql_anchor_link"),
            (l4_pub, l4_p_ok, mk_cards([("pm1", q_no_join, "dr_be_public_pm1.svg"), ("pm2", qs_p[1][1], "dr_be_public_pm2.svg"), ("pm3", qs_p[2][1], "dr_be_public_pm3.svg")], ("be_02_part01.html", "p_2.html")), r"level4_sql_missing_join"),
            (l4_pub, l4_p_ok, l4_p_ok.replace('class="copy-sql-btn"', 'class="btn"', 1), r"missing_copy_sql_btn"),
            (l4_pub, l4_p_ok, l4_p_ok.replace('class="angle-list"', 'class="plain"', 1), r"missing_html_angle_list"),
            (l4_pub, l4_p_ok, l4_p_ok.replace("Sector insight", "Sector `n_buildings`", 1), r"raw_backtick_in_html_card"),
            (l4_pub, l4_p_ok, l4_p_ok.replace('class="tbl-link"', 'class="x"'), r"missing_level4_tbl_links"),
            (l4_pub, l4_p_ok, l4_p_ok.replace('class="sql-preview-tbl"', 'class="plain"', 1), r"missing_sql_preview_tbl"),
            (l4_pub, l4_p_ok, l4_p_ok.replace('class="sql-map"', 'class="fig"', 1), r"missing_sql_map_img"),
            (l4_v1, l4_v1_ok, l4_v1_ok.replace(_PRIV_HTML_LINKS, ""), r"missing_private_sample_link"),
            (l4_v1, l4_v1_ok, mk_cards([("v1", q_v1, "dr_sample_brussels_free_m1.svg")], ("v1_01.html", "v1_02.html"), _PRIV_HTML_LINKS, True), r"unexpected_private_sql_map"),
            (l4_v1, l4_v1_ok, l4_v1_ok + '<div class="imap-shell" data-imap="{}"></div>', r"unexpected_private_imap_shell"),
            (l5_p[0], l5_p0_ok, l5_p0_ok + '<div class="imap-shell" data-imap="{}"></div>', r"unexpected_private_imap_shell"),
        ):
            target_hp.write_text(bad_txt, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.validate_datarade_business_sql_duckdb(pdir)
            target_hp.write_text(orig_txt, encoding="utf-8")
        l4_pub.write_text(l4_p_ok.replace("Sector insight", "Walk tt1_rail_station_walk_s", 1), encoding="utf-8")
        assert tool.validate_datarade_business_sql_duckdb(pdir)["status"] == "PASS"
        l4_pub.write_text(l4_p_ok, encoding="utf-8")
        arlon_stub = portal_root / "sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html"
        arlon_stub.parent.mkdir(parents=True, exist_ok=True); arlon_stub.write_text("<!DOCTYPE html><html><body>Arlon</body></html>\n", encoding="utf-8")
        assert tool.validate_html_portal_links(pdir)["status"] == "PASS"
        for bad_js, rx in ((f"var c='{_BANNED_CRS_TOK}';", r"banned_crs"), ("var v='#CC79A7';", r"banned_violet_hex"), ("var s=`tpl`;", r"raw_backtick_js")):
            js_p.write_text(bad_js, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.validate_html_portal_links(pdir)
        js_p.write_text(js_ok, encoding="utf-8")
