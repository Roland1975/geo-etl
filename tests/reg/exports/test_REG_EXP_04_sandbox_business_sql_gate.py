# tests/reg/exports/test_REG_EXP_04_sandbox_business_sql_gate.py

import ast
import html
import json
from pathlib import Path
from typing import List
import geopandas as gpd
import pyarrow as pa
import pyarrow.parquet as pq
import pyproj
import pytest
from shapely.geometry import Polygon

from core.engine import ConnectionTracker, get_duckdb_connection
from tests.base_test import BaseGeoETLTest
from tools.mixins.sandbox_validator import BUSINESS_SQL_DOC_REL, PORTAL_EXCLUSIVE_FILENAMES, PORTAL_REQUIRED_KIT_FILES
from tools.sandbox_validator import SandboxValidatorTool

_BANNED_CRS_TOK = "EPSG" + ":4326"


class TestRegExp04SandboxBusinessSqlGate(BaseGeoETLTest):
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Real DuckDB execution gate for Datarade B2B SQL & HTML cards."""

    def test_REG_EXP_04_sandbox_business_sql_gate(self) -> None:
        # 1) AST, fractal & GLOBAL-ARC-23 compliance on SandboxBusinessSqlMixin and constants
        mx_path = Path("tools/mixins/sandbox_validator/mixin_sandbox_business_sql.py")
        mx_src = mx_path.read_text(encoding="utf-8")
        assert len(mx_src.splitlines()) <= 200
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
            assert ctx_id in tracker.active_connections
            assert conn.execute("SELECT 42").fetchone() == (42,)
        assert ctx_id not in tracker.active_connections

        # 3) Build Datarade fixture with mono-part, multi-part (_part01/_part02) Parquet & GeoParquet 1.1
        pdir = self.tmp_path / "release_v1.0/datarade"
        d_sample = pdir / "data/free_sample/sample_brussels_uccle/FREE_SAMPLE"
        d_pub = pdir / "data/public/be_national/PRO_FULL"
        d_sample.mkdir(parents=True, exist_ok=True)
        d_pub.mkdir(parents=True, exist_ok=True)
        pq.write_table(
            pa.table({"h3_res12": pa.array([101, 102, 103], type=pa.int64()), "n_buildings": pa.array([2, 5, 8], type=pa.int32()), "qa_status_code": pa.array(["OK", "OK", "ENCLAVE_BARRIER"], type=pa.string())}),
            (d_sample / "sample_01_address_grid_res12.parquet").as_posix(),
        )
        pq.write_table(
            pa.table({"h3_res12": pa.array([101, 102], type=pa.int64()), "local_poi_cnt": pa.array([3, 7], type=pa.int32())}),
            (d_pub / "be_02_buildings_street_res12_part01.parquet").as_posix(),
        )
        pq.write_table(
            pa.table({"h3_res12": pa.array([103, 104], type=pa.int64()), "local_poi_cnt": pa.array([9, 1], type=pa.int32())}),
            (d_pub / "be_02_buildings_street_res12_part02.parquet").as_posix(),
        )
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
        q_join_1 = (
            "WITH base AS (SELECT h3_res12, n_buildings FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet')) "
            "SELECT b.h3_res12, b.n_buildings, p.local_poi_cnt FROM base b JOIN read_parquet('data/public/be_national/PRO_FULL/be_02_buildings_street_res12_part*.parquet') p ON b.h3_res12 = p.h3_res12 ORDER BY p.local_poi_cnt DESC;"
        )
        q_join_2 = (
            "SELECT COUNT(*) AS matched_cells, AVG(p.local_poi_cnt) AS avg_poi "
            "FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet') a "
            "INNER JOIN read_parquet('data/public/be_national/PRO_FULL/be_02_buildings_street_res12_part*.parquet') p ON a.h3_res12 = p.h3_res12;"
        )

        md_p = pdir / BUSINESS_SQL_DOC_REL
        md_p.parent.mkdir(parents=True, exist_ok=True)
        md_ok = "\n\n".join(["# Datarade Business Use Cases & DuckDB SQL", *(f"```sql\n{q}\n```" for q in (q_join_1, q_join_2, q_mono_1, q_mono_2, q_glob_1, q_glob_2, q_gpq_1, q_gpq_2))]) + "\n"
        md_p.write_text(md_ok, encoding="utf-8")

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
        mk_cards = lambda qs: "<!DOCTYPE html><html><body>" + "".join(f'<pre class="sql-block"><code>{html.escape(q)}</code></pre>' for q in qs) + "</body></html>\n"
        l4_ok = mk_cards([q_join_1, q_join_2])
        l5_glob_ok = mk_cards([q_glob_1, q_glob_2])
        l4_p.write_text(l4_ok, encoding="utf-8")
        l4_sample.write_text(l4_ok, encoding="utf-8")
        l5_part1.write_text(l5_glob_ok, encoding="utf-8")
        l5_part2.write_text(l5_glob_ok, encoding="utf-8")
        l5_gpq.write_text(mk_cards([q_gpq_1, q_gpq_2]), encoding="utf-8")

        # 4) Positive end-to-end execution (deduplicates multi-part glob queries across part01/part02 HTML pages)
        tool = SandboxValidatorTool(root_dir=Path("."), config=self.config)
        res = tool.validate_datarade_business_sql_duckdb(pdir)
        assert res["status"] == "PASS" and res["markdown_queries_count"] == 8
        assert res["level4_pages"] == 2 and res["level5_pages"] == 3 and res["html_sql_blocks_checked"] == 10
        assert res["duckdb_queries_executed"] == 8 and res["total_rows_returned"] >= 8

        # 5) Fail-Fast negative guards on Markdown, HTML Level 1/4/5 and real DuckDB execution
        md_p.unlink()
        with pytest.raises(FileNotFoundError, match=r"\[REG-EXP-04\]"):
            tool.validate_datarade_business_sql_duckdb(pdir)
        md_p.write_text(md_ok, encoding="utf-8")

        bad_md_cases: List[tuple[str, str]] = [
            (f"# Bad CRS {_BANNED_CRS_TOK}\n```sql\n{q_mono_1}\n```\n", r"banned_crs"),
            (f"# Bad PH\n```sql\nSELECT * FROM read_parquet('{{table_path}}');\n```\n", r"unresolved_placeholder"),
            ("# No SQL fenced blocks here\n", r"no_sql_blocks"),
            ("# Bad traversal\n```sql\nSELECT * FROM read_parquet('../outside.parquet');\n```\n", r"unconfined_read_parquet_path"),
            ("# Bad abs path\n```sql\nSELECT * FROM read_parquet('/etc/passwd');\n```\n", r"unconfined_read_parquet_path"),
            ("# Bad syntax\n```sql\nSELECT FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet');\n```\n", r"DuckDB execution failed"),
            ("# Unknown column\n```sql\nSELECT nonexistent_col FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet');\n```\n", r"DuckDB execution failed"),
            ("# Zero rows\n```sql\nSELECT h3_res12 FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet') WHERE 1 = 0;\n```\n", r"returned 0 rows"),
        ]
        for bad_md, rx in bad_md_cases:
            md_p.write_text(bad_md, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"):
                tool.validate_datarade_business_sql_duckdb(pdir)
        md_p.write_text(md_ok, encoding="utf-8")

        for bad_direct_q, rx in (
            (["SELECT * FROM read_parquet('../escape.parquet');"], r"Unconfined read_parquet path"),
            (["SELECT * FROM read_parquet('/abs/file.parquet');"], r"Unconfined read_parquet path"),
            ([], r"Cannot execute empty"),
        ):
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"):
                tool.execute_duckdb_business_sql_queries(pdir, bad_direct_q)

        html_neg_cases = [
            (l1_p, l1_ok, "<!DOCTYPE html><html><body><a href='../CHANGELOG.md'>No SQL link</a></body></html>\n", r"missing_l1_business_sql_link"),
            (l4_p, l4_ok, mk_cards([q_join_1]), r"invalid_level4_sql_block_count"),
            (l5_part1, l5_glob_ok, mk_cards([q_glob_1, q_glob_2, q_mono_1]), r"invalid_level5_sql_block_count"),
            (l4_p, l4_ok, mk_cards([q_join_1, q_mono_1]), r"level4_sql_missing_join"),
        ]
        for target_hp, orig_txt, bad_txt, rx in html_neg_cases:
            target_hp.write_text(bad_txt, encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[REG-EXP-04\].*{rx}"):
                tool.validate_datarade_business_sql_duckdb(pdir)
            target_hp.write_text(orig_txt, encoding="utf-8")
