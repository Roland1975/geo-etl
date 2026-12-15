# tests/reg/exports/test_REG_EXP_04_sandbox_business_sql_gate.py

import ast, html, json
from pathlib import Path
from typing import List, Tuple
import geopandas as gpd, pyarrow as pa, pyarrow.parquet as pq, pyproj, pytest
from shapely.geometry import Polygon

from core.engine import ConnectionTracker, get_duckdb_connection
from tests.base_test import BaseGeoETLTest
from tools.mixins.sandbox_validator import BUSINESS_SQL_DOC_REL, PORTAL_EXCLUSIVE_FILENAMES, PORTAL_REQUIRED_KIT_FILES
from tools.sandbox_validator import SandboxValidatorTool

_BANNED_CRS_TOK = "EPSG" + ":4326"
_SVG_MM_OK = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450" width="800" height="450"><defs><clipPath id="c1"><rect x="16" y="62" width="496" height="344"/></clipPath></defs><rect width="800" height="450" fill="#F8FAFC"/><g clip-path="url(#c1)"><circle cx="200" cy="200" r="7" fill="#2563EB"/></g><text font-family="DejaVu Sans">Title</text><text font-family="DejaVu Sans">KPI</text><text font-family="DejaVu Sans">Top 1</text><text font-family="DejaVu Sans">Legend</text></svg>\n'
_PRIV_MD_LINKS = "> Free samples: [b](dr_sample_brussels_free.md) and [a](dr_sample_arlon_lux_border.md)."
_PRIV_HTML_LINKS = '<a href="../../../sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html">B</a><a href="../../../sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html">A</a>'


class TestRegExp04SandboxBusinessSqlGate(BaseGeoETLTest):
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Real DuckDB gate for 38 SQL / 30 SVGs Datarade catalog."""

    def test_REG_EXP_04_sandbox_business_sql_gate(self) -> None:
        # 1) AST, fractal & GLOBAL-ARC-23 compliance on SandboxBusinessSqlMixin and constants
        mx_src = Path("tools/mixins/sandbox_validator/mixin_sandbox_business_sql.py").read_text(encoding="utf-8")
        assert len(mx_src.splitlines()) <= 210 and "duckdb.connect(" not in mx_src
        mx_tree = ast.parse(mx_src)
        cls_nodes = [n for n in mx_tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "SandboxBusinessSqlMixin" and not cls_nodes[0].bases
        all_defs = [n for n in ast.walk(mx_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert 3 <= len(all_defs) <= 4 and len([n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]) == len(all_defs)
        assert BUSINESS_SQL_DOC_REL in PORTAL_REQUIRED_KIT_FILES["datarade"] and len(PORTAL_REQUIRED_KIT_FILES["datarade"]) == 15
        assert "BUSINESS_USE_CASES_AND_SQL.md" in PORTAL_EXCLUSIVE_FILENAMES["datarade"] and len(PORTAL_EXCLUSIVE_FILENAMES["datarade"]) == 5

        # 2) core.engine.get_duckdb_connection(..., load_spatial=False) & ConnectionTracker lifecycle
        tracker, ctx_id = ConnectionTracker(), "test_reg_exp_04_no_spatial"
        with get_duckdb_connection({"engine.mode": "memory"}, context_id=ctx_id, load_spatial=False) as conn:
            assert ctx_id in tracker.active_connections and conn.execute("SELECT 42").fetchone() == (42,)
        assert ctx_id not in tracker.active_connections

        # 3) Build Datarade fixture covering FREE_SAMPLE (6/6), PUBLIC_LISTING (6/6), PRIVATE_OFFER L4 JOIN (1/0) & PRIVATE_OFFER L5 (1/0)
        pdir = self.tmp_path / "release_v1.0/datarade"
        d_sample, d_pub = pdir / "data/free_sample/sample_brussels_uccle/FREE_SAMPLE", pdir / "data/public/be_national/PRO_FULL"
        d_sample.mkdir(parents=True, exist_ok=True); d_pub.mkdir(parents=True, exist_ok=True)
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

        s_pq = "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet"
        p_pq = "data/public/be_national/PRO_FULL/be_02_buildings_street_res12_part*.parquet"
        g_pq = "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_06_neighborhood_res9.geoparquet"
        qs_s: List[Tuple[str, str]] = [
            ("m1", f"SELECT a.h3_res12, a.n_buildings, p.local_poi_cnt FROM read_parquet('{s_pq}') a JOIN read_parquet('{p_pq}') p ON a.h3_res12 = p.h3_res12 ORDER BY p.local_poi_cnt DESC LIMIT 5;"),
            ("q1", f"SELECT h3_res12, n_buildings FROM read_parquet('{s_pq}') WHERE n_buildings > 0 ORDER BY n_buildings DESC LIMIT 5;"),
            ("q2", f"SELECT qa_status_code, COUNT(*) AS n_cells FROM read_parquet('{s_pq}') GROUP BY 1 ORDER BY 2 DESC;"),
            ("q3", f"SELECT COUNT(*) AS n_ok, MAX(n_buildings) AS max_b FROM read_parquet('{s_pq}') WHERE qa_status_code = 'OK';"),
            ("q4", f"SELECT h3_res9_hex, n_buildings_sum FROM read_parquet('{g_pq}') ORDER BY n_buildings_sum DESC LIMIT 2;"),
            ("q5", f"SELECT COUNT(*) AS n_hex, SUM(n_buildings_sum) AS tot_b FROM read_parquet('{g_pq}');"),
        ]
        qs_p: List[Tuple[str, str]] = [
            ("pm1", f"SELECT a.h3_res12, p.local_poi_cnt FROM read_parquet('{s_pq}') a INNER JOIN read_parquet('{p_pq}') p ON a.h3_res12 = p.h3_res12 LIMIT 3;"),
            ("pq1", f"SELECT COUNT(*) AS total_rows, SUM(local_poi_cnt) AS total_poi FROM read_parquet('{p_pq}');"),
            ("pq2", f"SELECT h3_res12, local_poi_cnt FROM read_parquet('{p_pq}') WHERE local_poi_cnt > 0 ORDER BY local_poi_cnt DESC LIMIT 3;"),
            ("pq3", f"SELECT MIN(local_poi_cnt) AS min_p, MAX(local_poi_cnt) AS max_p FROM read_parquet('{p_pq}');"),
            ("pq4", f"SELECT AVG(local_poi_cnt) AS avg_p FROM read_parquet('{p_pq}') WHERE local_poi_cnt >= 1;"),
            ("pq5", f"SELECT h3_res9_hex, n_buildings_sum FROM read_parquet('{g_pq}') WHERE n_buildings_sum > 0 LIMIT 2;"),
        ]
        q_v1 = f"SELECT a.h3_res12, p.local_poi_cnt FROM read_parquet('{s_pq}') a JOIN read_parquet('{p_pq}') p ON a.h3_res12 = p.h3_res12 WHERE a.n_buildings >= 2 LIMIT 2;"
        q_v2 = f"SELECT h3_res12, local_poi_cnt FROM read_parquet('{p_pq}') WHERE local_poi_cnt >= 3 ORDER BY local_poi_cnt DESC LIMIT 2;"

        # Split Markdown sheets + 12 SVG minimaps (6 FREE_SAMPLE + 6 PUBLIC_LISTING + 0 PRIVATE_OFFER)
        md_p, split_dir = pdir / BUSINESS_SQL_DOC_REL, pdir / "docs/business_sql"
        assets_dir = split_dir / "assets"; assets_dir.mkdir(parents=True, exist_ok=True)
        mk_sheet: object = lambda rid, exp, pairs, svg=True: "\n\n".join([
            f"# {rid}\n- **Offer**: {rid} | **Exposure**: `{exp}`",
            *([_PRIV_MD_LINKS] if exp == "PRIVATE_OFFER" else []),
            *(f"- **Business and Commercial Value**: value {qid}\n- **Technical and QA Proof**: proof {qid}\n```sql\n{sql_s}\n```\n| col |\n| --- |\n| 1 |" + (f"\n![Visual Preview — {qid}](assets/{rid}_{qid}.svg)" if svg else "") for qid, sql_s in pairs),
        ]) + "\n"
        for rid, pairs in (("dr_sample_brussels_free", qs_s), ("dr_be_public", qs_p)):
            for qid, _ in pairs: (assets_dir / f"{rid}_{qid}.svg").write_text(_SVG_MM_OK, encoding="utf-8")
        s1_p, s2_p = split_dir / "dr_sample_brussels_free.md", split_dir / "dr_be_public.md"
        s3_p, s4_p = split_dir / "dr_be_v1_proptech.md", split_dir / "dr_be_v2_retail.md"
        s1_ok, s2_ok = mk_sheet("dr_sample_brussels_free", "FREE_SAMPLE", qs_s, True), mk_sheet("dr_be_public", "PUBLIC_LISTING", qs_p, True)  # type: ignore[operator]
        s3_ok, s4_ok = mk_sheet("dr_be_v1_proptech", "PRIVATE_OFFER", [("v1", q_v1)], False), mk_sheet("dr_be_v2_retail", "PRIVATE_OFFER", [("v2", q_v2)], False)  # type: ignore[operator]
        for sp, txt in ((s1_p, s1_ok), (s2_p, s2_ok), (s3_p, s3_ok), (s4_p, s4_ok)): sp.write_text(txt, encoding="utf-8")
        md_ok = "# Datarade Business SQL\n" + "\n".join(f"- [{r}](business_sql/{r}.md)" for r in ("dr_sample_brussels_free", "dr_be_public", "dr_be_v1_proptech", "dr_be_v2_retail")) + "\n"
        md_p.write_text(md_ok, encoding="utf-8")

        # Enriched HTML portal Level 1 / 4 / 5 pages across all 3 exposure modes
        portal_root = pdir / "docs/portal"
        l1_p = portal_root / "index.html"
        l1_p.parent.mkdir(parents=True, exist_ok=True)
        l1_ok = '<!DOCTYPE html><html><body><a href="../BUSINESS_USE_CASES_AND_SQL.md">Business SQL</a></body></html>\n'
        l1_p.write_text(l1_ok, encoding="utf-8")
        mk_cards: object = lambda items, tbl_hrefs=(), extra="", with_map=True: (
            "<!DOCTYPE html><html><body>" + "".join(
                '<div class="sql-card"><button type="button" class="copy-sql-btn">Copy SQL</button>' + "".join(f'<a class="tbl-link" href="{th}"><code>t</code></a>' for th in tbl_hrefs) + '<ul class="angle-list"><li><span class="angle-pill">PropTech</span><span class="angle-desc">Sector insight</span></li></ul>' + f'<pre class="sql-block"><code>{html.escape(q)}</code></pre><table class="sql-preview-tbl"><thead><tr><th>c</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>' + (f'<figure class="sql-map"><img src="../../../../business_sql/assets/{svg_n}" alt="m"></figure>' if with_map and svg_n else "") + "</div>" for q, svg_n in items
            ) + extra + "</body></html>\n"
        )
        d_s_html, d_p_html = portal_root / "sample_brussels_uccle/free_sample/FREE_SAMPLE", portal_root / "be_national/public/PRO_FULL"
        d_v1_html, d_v2_html = portal_root / "be_national/private/V1_PROPTECH_RESIDENTIAL", portal_root / "be_national/private/V2_RETAIL_SITE_SELECTION"
        for hd in (d_s_html, d_p_html, d_v1_html, d_v2_html): hd.mkdir(parents=True, exist_ok=True)
        l2_sample, l3_sample = portal_root / "sample_brussels_uccle/index.html", portal_root / "sample_brussels_uccle/free_sample/index.html"
        l2_s_ok = l3_s_ok = "<!DOCTYPE html><html><body>Brussels Uccle overview</body></html>\n"
        l2_sample.write_text(l2_s_ok, encoding="utf-8"); l3_sample.write_text(l3_s_ok, encoding="utf-8")
        l4_sample, l4_pub, l4_v1, l4_v2 = d_s_html / "index.html", d_p_html / "index.html", d_v1_html / "index.html", d_v2_html / "index.html"
        l5_s = [d_s_html / f"s_{i}.html" for i in range(1, 6)]
        l5_p = [d_p_html / "be_02_part01.html", d_p_html / "be_02_part02.html", d_p_html / "p_2.html", d_p_html / "p_3.html", d_p_html / "p_4.html", d_p_html / "p_5.html"]
        l5_v1_0, l5_v2_0 = d_v1_html / "v1_01.html", d_v2_html / "v2_03.html"
        for i, hp in enumerate(l5_s, start=1): hp.write_text(mk_cards([(qs_s[i][1], f"dr_sample_brussels_free_{qs_s[i][0]}.svg")]), encoding="utf-8")  # type: ignore[operator]
        l5_part1_ok = mk_cards([(qs_p[1][1], f"dr_be_public_{qs_p[1][0]}.svg")])  # type: ignore[operator]
        l5_p[0].write_text(l5_part1_ok, encoding="utf-8"); l5_p[1].write_text(l5_part1_ok, encoding="utf-8")
        for idx_p, hp in enumerate(l5_p[2:], start=2): hp.write_text(mk_cards([(qs_p[idx_p][1], f"dr_be_public_{qs_p[idx_p][0]}.svg")]), encoding="utf-8")  # type: ignore[operator]
        l4_s_ok = mk_cards([(qs_s[0][1], "dr_sample_brussels_free_m1.svg")], ("s_1.html", "s_2.html"))  # type: ignore[operator]
        l4_p_ok = mk_cards([(qs_p[0][1], "dr_be_public_pm1.svg")], ("be_02_part01.html", "p_2.html"))  # type: ignore[operator]
        l4_v1_ok = mk_cards([(q_v1, "")], ("v1_01.html", "v1_01.html"), _PRIV_HTML_LINKS, False)  # type: ignore[operator]
        l4_v2_ok = mk_cards([], (), f'<a class="tbl-link" href="v2_03.html"><code>03</code></a>{_PRIV_HTML_LINKS}', False)  # type: ignore[operator]
        l5_v1_0.write_text("<!DOCTYPE html><html><body>No card</body></html>\n", encoding="utf-8")
        l5_v2_ok = mk_cards([(q_v2, "")], (), "", False)  # type: ignore[operator]
        l5_v2_0.write_text(l5_v2_ok, encoding="utf-8")
        for hp, txt in ((l4_sample, l4_s_ok), (l4_pub, l4_p_ok), (l4_v1, l4_v1_ok), (l4_v2, l4_v2_ok)): hp.write_text(txt, encoding="utf-8")

        # 4) Positive end-to-end execution (14 unique DuckDB queries, 12 SVG minimaps, 4 routes)
        tool = SandboxValidatorTool(root_dir=Path("."), config=self.config)
        res = tool.validate_datarade_business_sql_duckdb(pdir)
        assert res["status"] == "PASS" and res["split_files_count"] == 4 and res["svg_minimaps_validated"] == 12
        assert res["markdown_queries_count"] == 14 and res["duckdb_queries_executed"] == 14 and res["total_rows_returned"] >= 14
        assert res["level4_pages"] == 4 and res["level5_pages"] == 13 and res["html_sql_maps_checked"] == 13
        assert tool.execute_duckdb_business_sql_queries(pdir, ["SELECT 'BE' AS country_iso2, 'Uccle' AS municipality_name, 420.0 AS avg_rail_tc_s;"])["status"] == "PASS"

        # 5) Fail-Fast negative guards: index, split sheets, exposure/private/brussels, SVG, DuckDB & HTML cards
        md_p.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[REG-EXP-04\]"): tool.validate_datarade_business_sql_duckdb(pdir)
        for bad_idx, rx in (("# No links\n", r"missing_split_route_links"), ("# Idx\n- [g](business_sql/ghost.md)\n", r"missing_split_sheet")):
            md_p.write_text(bad_idx, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.validate_datarade_business_sql_duckdb(pdir)
        md_p.write_text(md_ok, encoding="utf-8")

        s_one: object = lambda q, exp="FREE_SAMPLE", dv=True, tbl=True, svg="assets/dr_sample_brussels_free_m1.svg", bv="v": (
            (f"- **Offer**: x | **Exposure**: `{exp}`\n" if exp else "") + (_PRIV_MD_LINKS + "\n" if exp == "PRIVATE_OFFER" else "")
            + (f"- **Business and Commercial Value**: {bv}\n- **Technical and QA Proof**: p\n" if dv else "")
            + f"```sql\n{q}\n```\n" + ("| c |\n| --- |\n| 1 |\n" if tbl else "") + (f"![m]({svg})\n" if svg else "")
        )
        for tgt_p, orig_s, bad_s, rx in (
            (s1_p, s1_ok, f"# Bad {_BANNED_CRS_TOK}\n" + s_one(qs_s[1][1]), r"banned_crs"),  # type: ignore[operator]
            (s1_p, s1_ok, s_one("SELECT * FROM read_parquet('{table_path}');"), r"unresolved_placeholder"),  # type: ignore[operator]
            (s1_p, s1_ok, "# No SQL\n", r"no_sql_blocks"),
            (s1_p, s1_ok, s_one(qs_s[1][1], exp=""), r"missing_exposure_mode"),  # type: ignore[operator]
            (s1_p, s1_ok, s_one(qs_s[1][1], exp="FREE_SAMPLE"), r"invalid_public_sql_count"),  # type: ignore[operator]
            (s1_p, s1_ok, s1_ok.replace("![Visual Preview — q5](assets/dr_sample_brussels_free_q5.svg)", ""), r"missing_md_svg_ref"),
            (s1_p, s1_ok, s1_ok + "\nLuxembourg cross-border note\n", r"brussels_lux_leak"),
            (s1_p, s1_ok, s1_ok + "\nSee sample_arlon_lux_border\n", r"brussels_lux_leak"),
            (s1_p, s1_ok, s1_ok.replace("value q1", "Demonstrates schema QA audit"), r"bv_qa_jargon_leak"),
            (s1_p, s1_ok, s_one(qs_s[1][1], dv=False), r"missing_double_value"),  # type: ignore[operator]
            (s1_p, s1_ok, s_one(qs_s[1][1], tbl=False), r"missing_md_preview_table"),  # type: ignore[operator]
            (s1_p, s1_ok, s1_ok.replace("assets/dr_sample_brussels_free_m1.svg", "assets/ghost.svg"), r"missing_sql_minimap_svg"),
            (s3_p, s3_ok, s3_ok + f"\n- **Business and Commercial Value**: v2\n- **Technical and QA Proof**: p2\n```sql\n{q_v2}\n```\n| c |\n| --- |\n| 1 |\n", r"invalid_private_sql_count"),
            (s3_p, s3_ok, s3_ok + "\n![m](assets/dr_sample_brussels_free_m1.svg)\n", r"unexpected_private_svg_ref"),
            (s3_p, s3_ok, s3_ok.replace(_PRIV_MD_LINKS, ""), r"missing_private_sample_link"),
            (s3_p, s3_ok, s_one("SELECT * FROM read_parquet('../outside.parquet');", exp="PRIVATE_OFFER", svg=""), r"unconfined_read_parquet_path"),  # type: ignore[operator]
            (s3_p, s3_ok, s_one(f"SELECT bad_col FROM read_parquet('{s_pq}');", exp="PRIVATE_OFFER", svg=""), r"DuckDB execution failed"),  # type: ignore[operator]
            (s3_p, s3_ok, s_one(f"SELECT h3_res12 FROM read_parquet('{s_pq}') WHERE 1 = 0;", exp="PRIVATE_OFFER", svg=""), r"returned 0 rows"),  # type: ignore[operator]
        ):
            tgt_p.write_text(bad_s, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.validate_datarade_business_sql_duckdb(pdir)
            tgt_p.write_text(orig_s, encoding="utf-8")

        svg_0 = assets_dir / "dr_sample_brussels_free_m1.svg"
        for bad_svg, rx in (("<svg><text>A & B</text></svg>", r"invalid_svg_xml"), (_SVG_MM_OK.replace("#F8FAFC", "#CC79A7"), r"svg_banned_violet"), (_SVG_MM_OK.replace("</svg>", '<text paint-order="stroke">B</text></svg>'), r"svg_banned_paint_order"), (_SVG_MM_OK.replace("clipPath", "g"), r"svg_missing_clip_path"), (_SVG_MM_OK.replace("Top 1", "631001234567890"), r"svg_raw_h3_preview_label")):
            svg_0.write_text(bad_svg, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.validate_datarade_business_sql_duckdb(pdir)
        svg_0.write_text(_SVG_MM_OK, encoding="utf-8")

        for bad_q, rx in (
            (["SELECT * FROM read_parquet('../esc.parquet');"], r"Unconfined read_parquet path"), ([], r"Cannot execute empty"),
            (["SELECT 'UNKNOWN' AS country_iso2;"], r"unknown_country_iso2"), (["SELECT 'UNKNOWN' AS country_iso2_dominant;"], r"unknown_country_iso2"),
            (["SELECT 'BE' AS country_iso2, 'Uccle - Ukkel' AS municipality_name;"], r"bilingual_municipality_be"),
            (["SELECT 'BE' AS country_iso2, CAST(NULL AS DOUBLE) AS avg_rail_tc_s;"], r"null_rail_tc_s"),
        ):
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.execute_duckdb_business_sql_queries(pdir, bad_q)

        for target_hp, orig_txt, bad_txt, rx in (
            (l1_p, l1_ok, "<!DOCTYPE html><html><body><a href='../CHANGELOG.md'>No</a></body></html>\n", r"missing_l1_business_sql_link"),
            (l2_sample, l2_s_ok, l2_s_ok + "<p>sample_arlon_lux_border</p>", r"brussels_lux_leak"),
            (l3_sample, l3_s_ok, l3_s_ok + "<p>Luxembourg</p>", r"brussels_lux_leak"),
            (l4_sample, l4_s_ok, l4_s_ok + "<p>Luxembourg cross-border</p>", r"brussels_lux_leak"),
            (l4_sample, l4_s_ok, l4_s_ok + "<p>sample_arlon_lux_border</p>", r"brussels_lux_leak"),
            (l4_pub, l4_p_ok, mk_cards([], ("be_02_part01.html", "p_2.html")), r"invalid_level4_sql_block_count"),  # type: ignore[operator]
            (l5_p[0], l5_part1_ok, mk_cards([(qs_p[1][1], "dr_be_public_pq1.svg"), (qs_p[2][1], "dr_be_public_pq2.svg")]), r"invalid_level5_sql_block_count"),  # type: ignore[operator]
            (l5_v2_0, l5_v2_ok, "<!DOCTYPE html><html><body>No card</body></html>\n", r"invalid_route_html_sql_count"),
            (l4_pub, l4_p_ok, mk_cards([(qs_p[1][1], "dr_be_public_pq1.svg")], ("be_02_part01.html", "p_2.html")), r"level4_sql_missing_join"),  # type: ignore[operator]
            (l4_pub, l4_p_ok, l4_p_ok.replace('class="copy-sql-btn"', 'class="btn"', 1), r"missing_copy_sql_btn"),
            (l4_pub, l4_p_ok, l4_p_ok.replace('class="angle-list"', 'class="plain"', 1), r"missing_html_angle_list"),
            (l5_p[0], l5_part1_ok, l5_part1_ok.replace("Sector insight", "Sector `n_buildings`", 1), r"raw_backtick_in_html_card"),
            (l4_pub, l4_p_ok, l4_p_ok.replace('class="tbl-link"', 'class="x"'), r"missing_level4_tbl_links"),
            (l5_p[0], l5_part1_ok, l5_part1_ok.replace('class="sql-preview-tbl"', 'class="plain"', 1), r"missing_sql_preview_tbl"),
            (l5_p[0], l5_part1_ok, l5_part1_ok.replace('class="sql-map"', 'class="fig"', 1), r"missing_sql_map_img"),
            (l4_v1, l4_v1_ok, l4_v1_ok.replace(_PRIV_HTML_LINKS, ""), r"missing_private_sample_link"),
            (l4_v1, l4_v1_ok, mk_cards([(q_v1, "dr_sample_brussels_free_m1.svg")], ("v1_01.html", "v1_01.html"), _PRIV_HTML_LINKS, True), r"unexpected_private_sql_map"),  # type: ignore[operator]
        ):
            target_hp.write_text(bad_txt, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"): tool.validate_datarade_business_sql_duckdb(pdir)
            target_hp.write_text(orig_txt, encoding="utf-8")
