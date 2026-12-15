# tests/reg/exports/test_REG_EXP_04_sandbox_business_sql_gate.py

import ast, html, json
from pathlib import Path
from typing import List, Sequence, Tuple
import geopandas as gpd, pyarrow as pa, pyarrow.parquet as pq, pyproj, pytest
from shapely.geometry import Polygon

from core.engine import ConnectionTracker, get_duckdb_connection
from tests.base_test import BaseGeoETLTest
from tools.mixins.sandbox_validator import BUSINESS_SQL_DOC_REL, PORTAL_EXCLUSIVE_FILENAMES, PORTAL_REQUIRED_KIT_FILES
from tools.sandbox_validator import SandboxValidatorTool

_BANNED_CRS_TOK = "EPSG" + ":4326"
_SVG_MM_OK = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450" width="800" height="450">'
    '<defs><clipPath id="c1"><rect x="16" y="62" width="496" height="344"/></clipPath></defs>'
    '<rect width="800" height="450" fill="#F8FAFC"/><g clip-path="url(#c1)"><circle cx="200" cy="200" r="7" fill="#2563EB"/></g>'
    '<text font-family="DejaVu Sans">Title</text><text font-family="DejaVu Sans">KPI</text>'
    '<text font-family="DejaVu Sans">Top 1</text><text font-family="DejaVu Sans">Legend</text></svg>\n'
)


class TestRegExp04SandboxBusinessSqlGate(BaseGeoETLTest):
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Real DuckDB gate for split Datarade B2B SQL, SVGs & HTML cards."""

    def test_REG_EXP_04_sandbox_business_sql_gate(self) -> None:
        # 1) AST, fractal & GLOBAL-ARC-23 compliance on SandboxBusinessSqlMixin and constants
        mx_path = Path("tools/mixins/sandbox_validator/mixin_sandbox_business_sql.py")
        mx_src = mx_path.read_text(encoding="utf-8")
        assert len(mx_src.splitlines()) <= 210
        mx_tree = ast.parse(mx_src)
        cls_nodes = [n for n in mx_tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "SandboxBusinessSqlMixin" and not cls_nodes[0].bases
        all_defs = [n for n in ast.walk(mx_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        cls_defs = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
        assert 3 <= len(all_defs) <= 4 and len(cls_defs) == len(all_defs)
        assert "duckdb.connect(" not in mx_src
        assert BUSINESS_SQL_DOC_REL in PORTAL_REQUIRED_KIT_FILES["datarade"] and len(PORTAL_REQUIRED_KIT_FILES["datarade"]) == 15
        assert "BUSINESS_USE_CASES_AND_SQL.md" in PORTAL_EXCLUSIVE_FILENAMES["datarade"] and len(PORTAL_EXCLUSIVE_FILENAMES["datarade"]) == 5

        # 2) core.engine.get_duckdb_connection(..., load_spatial=False) & ConnectionTracker lifecycle
        tracker = ConnectionTracker()
        ctx_id = "test_reg_exp_04_no_spatial"
        with get_duckdb_connection({"engine.mode": "memory"}, context_id=ctx_id, load_spatial=False) as conn:
            assert ctx_id in tracker.active_connections and conn.execute("SELECT 42").fetchone() == (42,)
        assert ctx_id not in tracker.active_connections

        # 3) Build Datarade fixture with mono-part, multi-part (_part01/_part02) Parquet & GeoParquet 1.1
        pdir = self.tmp_path / "release_v1.0/datarade"
        d_sample = pdir / "data/free_sample/sample_brussels_uccle/FREE_SAMPLE"
        d_pub = pdir / "data/public/be_national/PRO_FULL"
        d_sample.mkdir(parents=True, exist_ok=True); d_pub.mkdir(parents=True, exist_ok=True)
        pq.write_table(
            pa.table({"h3_res12": pa.array([101, 102, 103], type=pa.int64()), "n_buildings": pa.array([2, 5, 8], type=pa.int32()), "qa_status_code": pa.array(["OK", "OK", "ENCLAVE_BARRIER"], type=pa.string())}),
            (d_sample / "sample_01_address_grid_res12.parquet").as_posix(),
        )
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

        q_mono_1 = "SELECT h3_res12, n_buildings FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet') WHERE qa_status_code IN ('OK', 'ENCLAVE_BARRIER') ORDER BY n_buildings DESC LIMIT 5;"
        q_mono_2 = "SELECT qa_status_code, COUNT(*) AS n_cells FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet') GROUP BY 1 ORDER BY 2 DESC;"
        q_glob_1 = "SELECT COUNT(*) AS total_rows, SUM(local_poi_cnt) AS total_poi FROM read_parquet('data/public/be_national/PRO_FULL/be_02_buildings_street_res12_part*.parquet');"
        q_glob_2 = "SELECT h3_res12, local_poi_cnt FROM read_parquet('data/public/be_national/PRO_FULL/be_02_buildings_street_res12_part*.parquet') WHERE local_poi_cnt > 0 ORDER BY local_poi_cnt DESC LIMIT 3;"
        q_gpq_1 = "SELECT h3_res9_hex, n_buildings_sum FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_06_neighborhood_res9.geoparquet') ORDER BY n_buildings_sum DESC;"
        q_gpq_2 = "SELECT COUNT(*) AS n_hexes, SUM(n_buildings_sum) AS total_blds FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_06_neighborhood_res9.geoparquet');"
        q_join_1 = "WITH base AS (SELECT h3_res12, n_buildings FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet')) SELECT b.h3_res12, b.n_buildings, p.local_poi_cnt FROM base b JOIN read_parquet('data/public/be_national/PRO_FULL/be_02_buildings_street_res12_part*.parquet') p ON b.h3_res12 = p.h3_res12 ORDER BY p.local_poi_cnt DESC;"
        q_join_2 = "SELECT COUNT(*) AS matched_cells, AVG(p.local_poi_cnt) AS avg_poi FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet') a INNER JOIN read_parquet('data/public/be_national/PRO_FULL/be_02_buildings_street_res12_part*.parquet') p ON a.h3_res12 = p.h3_res12;"

        # Split Markdown sheets + 8 SVG minimaps 800x450 under docs/business_sql/assets/
        md_p, split_dir = pdir / BUSINESS_SQL_DOC_REL, pdir / "docs/business_sql"
        assets_dir = split_dir / "assets"; assets_dir.mkdir(parents=True, exist_ok=True)
        mk_sheet: object = lambda rid, pairs: "\n\n".join([f"# {rid}", *(f"- **Business and Commercial Value**: value {qid}\n- **Technical and QA Proof**: proof {qid}\n```sql\n{sql_s}\n```\n| col |\n| --- |\n| 1 |\n![Visual Preview — {qid}](assets/{rid}_{qid}.svg)" for qid, sql_s in pairs)]) + "\n"
        r1_pairs: List[Tuple[str, str]] = [("m1", q_join_1), ("m2", q_join_2), ("q1", q_mono_1), ("q2", q_mono_2)]
        r2_pairs: List[Tuple[str, str]] = [("q3", q_glob_1), ("q4", q_glob_2), ("q5", q_gpq_1), ("q6", q_gpq_2)]
        for rid, pairs in (("dr_sample_brussels_free", r1_pairs), ("dr_be_public", r2_pairs)):
            for qid, _ in pairs: (assets_dir / f"{rid}_{qid}.svg").write_text(_SVG_MM_OK, encoding="utf-8")
        s1_p, s2_p = split_dir / "dr_sample_brussels_free.md", split_dir / "dr_be_public.md"
        s1_ok, s2_ok = mk_sheet("dr_sample_brussels_free", r1_pairs), mk_sheet("dr_be_public", r2_pairs)  # type: ignore[operator]
        s1_p.write_text(s1_ok, encoding="utf-8"); s2_p.write_text(s2_ok, encoding="utf-8")
        md_ok = "# Datarade Business Use Cases & DuckDB SQL\n- [dr_sample_brussels_free](business_sql/dr_sample_brussels_free.md)\n- [dr_be_public](business_sql/dr_be_public.md)\n"
        md_p.write_text(md_ok, encoding="utf-8")

        # Enriched HTML portal Level 1 / 4 / 5 pages
        portal_root = pdir / "docs/portal"
        l1_p = portal_root / "index.html"
        l4_p = portal_root / "be_national/public/PRO_FULL/index.html"
        l5_part1 = portal_root / "be_national/public/PRO_FULL/be_02_buildings_street_res12_part01.html"
        l5_part2 = portal_root / "be_national/public/PRO_FULL/be_02_buildings_street_res12_part02.html"
        l5_gpq = portal_root / "sample_brussels_uccle/free_sample/FREE_SAMPLE/sample_06_neighborhood_res9.html"
        l4_sample = portal_root / "sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html"
        for hp in (l1_p, l4_p, l5_part1, l5_part2, l5_gpq, l4_sample):
            hp.parent.mkdir(parents=True, exist_ok=True)
        l1_ok = '<!DOCTYPE html><html><body><a href="../BUSINESS_USE_CASES_AND_SQL.md">Business SQL</a></body></html>\n'
        l1_p.write_text(l1_ok, encoding="utf-8")
        mk_cards: object = lambda items, tbl_hrefs=(): (
            "<!DOCTYPE html><html><body>"
            + "".join(
                '<div class="sql-card"><button type="button" class="copy-sql-btn">Copy SQL</button>'
                + "".join(f'<a class="tbl-link" href="{th}"><code>t</code></a>' for th in tbl_hrefs)
                + '<ul class="angle-list"><li><span class="angle-pill">PropTech</span><span class="angle-desc">Sector insight</span></li></ul>'
                + f'<pre class="sql-block"><code>{html.escape(q)}</code></pre>'
                + '<table class="sql-preview-tbl"><thead><tr><th>c</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>'
                + f'<figure class="sql-map"><img src="../../../../business_sql/assets/{svg_n}" alt="m"></figure></div>'
                for q, svg_n in items
            )
            + "</body></html>\n"
        )
        l4_be_items: Sequence[Tuple[str, str]] = [(q_join_1, "dr_sample_brussels_free_m1.svg"), (q_join_2, "dr_sample_brussels_free_m2.svg")]
        l5_glob_items: Sequence[Tuple[str, str]] = [(q_glob_1, "dr_be_public_q3.svg"), (q_glob_2, "dr_be_public_q4.svg")]
        l5_gpq_items: Sequence[Tuple[str, str]] = [(q_gpq_1, "dr_be_public_q5.svg"), (q_gpq_2, "dr_be_public_q6.svg")]
        l4_ok = mk_cards(l4_be_items, ("be_02_buildings_street_res12_part01.html",))  # type: ignore[operator]
        l4_s_ok = mk_cards(l4_be_items, ("sample_06_neighborhood_res9.html",))  # type: ignore[operator]
        l5_glob_ok = mk_cards(l5_glob_items)  # type: ignore[operator]
        l4_p.write_text(l4_ok, encoding="utf-8"); l4_sample.write_text(l4_s_ok, encoding="utf-8")
        l5_part1.write_text(l5_glob_ok, encoding="utf-8"); l5_part2.write_text(l5_glob_ok, encoding="utf-8")
        l5_gpq.write_text(mk_cards(l5_gpq_items), encoding="utf-8")  # type: ignore[operator]

        # 4) Positive end-to-end execution (split sheets + 8 SVG minimaps + enriched HTML + real DuckDB)
        tool = SandboxValidatorTool(root_dir=Path("."), config=self.config)
        res = tool.validate_datarade_business_sql_duckdb(pdir)
        assert res["status"] == "PASS" and res["split_files_count"] == 2 and res["svg_minimaps_validated"] == 8
        assert res["markdown_queries_count"] == 8 and res["duckdb_queries_executed"] == 8 and res["total_rows_returned"] >= 8
        assert res["level4_pages"] == 2 and res["level5_pages"] == 3 and res["html_sql_blocks_checked"] == 10
        assert res["html_preview_tables_checked"] == 10 and res["html_sql_maps_checked"] == 10

        # 5) Fail-Fast negative guards: index, split sheets, SVG minimaps, direct DuckDB & HTML cards
        md_p.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[REG-EXP-04\]"):
            tool.validate_datarade_business_sql_duckdb(pdir)
        for bad_idx, rx in (
            ("# Index with no split links\n", r"missing_split_route_links"),
            ("# Index\n- [ghost](business_sql/ghost.md)\n", r"missing_split_sheet"),
        ):
            md_p.write_text(bad_idx, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"):
                tool.validate_datarade_business_sql_duckdb(pdir)
        md_p.write_text(md_ok, encoding="utf-8")

        s_one = lambda q, dv=True, tbl=True, svg="assets/dr_sample_brussels_free_m1.svg", bv="v": (
            (f"- **Business and Commercial Value**: {bv}\n- **Technical and QA Proof**: p\n" if dv else "")
            + f"```sql\n{q}\n```\n" + ("| c |\n| --- |\n| 1 |\n" if tbl else "") + (f"![m]({svg})\n" if svg else "")
        )
        for bad_sheet, rx in (
            (f"# Bad CRS {_BANNED_CRS_TOK}\n" + s_one(q_mono_1), r"banned_crs"),
            (s_one("SELECT * FROM read_parquet('{table_path}');"), r"unresolved_placeholder"),
            ("# No SQL fenced blocks here\n", r"no_sql_blocks"),
            (s_one(q_mono_1, dv=False), r"missing_double_value"),
            (s_one(q_mono_1, tbl=False), r"missing_md_preview_table"),
            (s_one(q_mono_1, bv="Demonstrates schema QA audit"), r"bv_qa_jargon_leak"),
            (s_one(q_mono_1, svg="assets/ghost_map.svg"), r"missing_sql_minimap_svg"),
            (s_one("SELECT * FROM read_parquet('../outside.parquet');"), r"unconfined_read_parquet_path"),
            (s_one("SELECT * FROM read_parquet('/etc/passwd');"), r"unconfined_read_parquet_path"),
            (s_one("SELECT FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet');"), r"DuckDB execution failed"),
            (s_one("SELECT nonexistent_col FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet');"), r"DuckDB execution failed"),
            (s_one("SELECT h3_res12 FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet') WHERE 1 = 0;"), r"returned 0 rows"),
        ):
            s1_p.write_text(bad_sheet, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"):
                tool.validate_datarade_business_sql_duckdb(pdir)
        s1_p.write_text(s1_ok, encoding="utf-8")

        svg_0 = assets_dir / "dr_sample_brussels_free_m1.svg"
        for bad_svg, rx in (
            ("<svg><text>Lux & Bel</text></svg>", r"invalid_svg_xml"),
            (_SVG_MM_OK.replace("#F8FAFC", "#CC79A7"), r"svg_banned_violet"),
            (_SVG_MM_OK.replace("</svg>", '<text paint-order="stroke">Bad</text></svg>'), r"svg_banned_paint_order"),
            (_SVG_MM_OK.replace("clipPath", "g"), r"svg_missing_clip_path"),
            (_SVG_MM_OK.replace('clip-path="url(#c1)"', ""), r"svg_missing_clip_path"),
            (_SVG_MM_OK.replace("Top 1", "631001234567890"), r"svg_raw_h3_preview_label"),
            (_SVG_MM_OK.replace("Top 1", "891fa3d9e57ffff"), r"svg_raw_h3_preview_label"),
        ):
            svg_0.write_text(bad_svg, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"):
                tool.validate_datarade_business_sql_duckdb(pdir)
        svg_0.write_text(_SVG_MM_OK, encoding="utf-8")

        for bad_direct_q, rx in ((["SELECT * FROM read_parquet('../escape.parquet');"], r"Unconfined read_parquet path"), (["SELECT * FROM read_parquet('/abs/file.parquet');"], r"Unconfined read_parquet path"), ([], r"Cannot execute empty")):
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"):
                tool.execute_duckdb_business_sql_queries(pdir, bad_direct_q)

        for target_hp, orig_txt, bad_txt, rx in (
            (l1_p, l1_ok, "<!DOCTYPE html><html><body><a href='../CHANGELOG.md'>No SQL</a></body></html>\n", r"missing_l1_business_sql_link"),
            (l4_p, l4_ok, mk_cards(l4_be_items[:1], ("be_02_buildings_street_res12_part01.html",)), r"invalid_level4_sql_block_count"),  # type: ignore[operator]
            (l5_part1, l5_glob_ok, mk_cards([*l5_glob_items, (q_mono_1, "dr_sample_brussels_free_q1.svg")]), r"invalid_level5_sql_block_count"),  # type: ignore[operator]
            (l4_p, l4_ok, mk_cards([(q_join_1, "dr_sample_brussels_free_m1.svg"), (q_mono_1, "dr_sample_brussels_free_q1.svg")], ("be_02_buildings_street_res12_part01.html",)), r"level4_sql_missing_join"),  # type: ignore[operator]
            (l4_p, l4_ok, l4_ok.replace('class="copy-sql-btn"', 'class="btn"', 1), r"missing_copy_sql_btn"),
            (l4_p, l4_ok, l4_ok.replace('class="angle-list"', 'class="plain-list"', 1), r"missing_html_angle_list"),
            (l5_part1, l5_glob_ok, l5_glob_ok.replace('class="angle-desc"', 'class="plain-desc"', 1), r"missing_html_angle_list"),
            (l5_part1, l5_glob_ok, l5_glob_ok.replace("Sector insight", "Sector `n_buildings` insight", 1), r"raw_backtick_in_html_card"),
            (l4_p, l4_ok, l4_ok.replace('class="tbl-link"', 'class="x"'), r"missing_level4_tbl_links"),
            (l5_part1, l5_glob_ok, l5_glob_ok.replace('class="sql-preview-tbl"', 'class="plain"', 1), r"missing_sql_preview_tbl"),
            (l5_part1, l5_glob_ok, l5_glob_ok.replace('class="sql-map"', 'class="fig"', 1), r"missing_sql_map_img"),
        ):
            target_hp.write_text(bad_txt, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"):
                tool.validate_datarade_business_sql_duckdb(pdir)
            target_hp.write_text(orig_txt, encoding="utf-8")
