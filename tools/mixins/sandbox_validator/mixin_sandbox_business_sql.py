# tools/mixins/sandbox_validator/mixin_sandbox_business_sql.py

import html
from pathlib import Path
import re
from typing import Any, Dict, List, Sequence

from core.engine import get_duckdb_connection

BUSINESS_SQL_DOC_REL: str = "docs/BUSINESS_USE_CASES_AND_SQL.md"
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_UNRESOLVED_PH_RE = re.compile(r"\{[A-Za-z0-9_]+\}")
_SQL_FENCE_RE = re.compile(r"```sql\s*\n(.*?)\n```", re.DOTALL)
_HTML_SQL_BLOCK_RE = re.compile(r'<pre\s+class="sql-block">\s*<code>(.*?)</code>\s*</pre>', re.DOTALL | re.IGNORECASE)
_READ_PARQUET_PATH_RE = re.compile(r"read_parquet\s*\(\s*'([^']+)'\s*\)", re.IGNORECASE)
_L1_BUSINESS_SQL_HREF_RE = re.compile(r"""href\s*=\s*["']\.\./BUSINESS_USE_CASES_AND_SQL\.md["']""", re.IGNORECASE)
_JOIN_KW_RE = re.compile(r"\bjoin\b", re.IGNORECASE)
_MEM_LIMIT_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?\s*(?:MB|GB|M|G)$", re.IGNORECASE)


class SandboxBusinessSqlMixin:
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-27] Validates Datarade B2B SQL Markdown/HTML blocks and executes 100% in DuckDB."""

    @classmethod
    def extract_business_sql_from_markdown(cls: Any, portal_dir: Path) -> Dict[str, Any]:
        """Extracts and validates fenced SQL queries from docs/BUSINESS_USE_CASES_AND_SQL.md with strict confinement and hygiene guards."""
        p_dir = Path(portal_dir).resolve()
        doc_path = p_dir / BUSINESS_SQL_DOC_REL
        if not doc_path.is_file():
            raise FileNotFoundError(f"[REG-EXP-04] Missing Datarade business SQL document: {doc_path.as_posix()}")
        raw = doc_path.read_text(encoding="utf-8")
        errs: List[str] = []
        if not raw.strip():
            errs.append("empty_business_sql_markdown")
        if _BANNED_CRS_RE.search(raw):
            errs.append(f"banned_crs:{BUSINESS_SQL_DOC_REL}")
        if _UNRESOLVED_PH_RE.search(raw):
            errs.append(f"unresolved_placeholder:{BUSINESS_SQL_DOC_REL}")
        blocks = _SQL_FENCE_RE.findall(raw)
        if not blocks:
            errs.append(f"no_sql_blocks:{BUSINESS_SQL_DOC_REL}")
        queries: List[str] = []
        for idx, raw_sql in enumerate(blocks, start=1):
            sql_txt = raw_sql.strip()
            if not sql_txt:
                errs.append(f"empty_sql_block:{BUSINESS_SQL_DOC_REL}#{idx}")
                continue
            paths = _READ_PARQUET_PATH_RE.findall(sql_txt)
            if not paths:
                errs.append(f"missing_read_parquet:{BUSINESS_SQL_DOC_REL}#{idx}")
            for rp in paths:
                if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"):
                    errs.append(f"unconfined_read_parquet_path:{BUSINESS_SQL_DOC_REL}#{idx}:{rp}")
            queries.append(sql_txt)
        if errs:
            raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Datarade business SQL Markdown validation failed ({len(errs)} issues): {errs[:8]}")
        return {"doc_path": doc_path.as_posix(), "queries": queries, "queries_count": len(queries)}

    @classmethod
    def validate_html_portal_sql_cards(cls: Any, portal_dir: Path) -> Dict[str, Any]:
        """Validates Level 1 SQL catalog link and exactly 2 executable <pre class='sql-block'> blocks on every Level 4/5 HTML page."""
        p_dir = Path(portal_dir).resolve()
        portal_root = p_dir / "docs" / "portal"
        errs: List[str] = []
        idx_p = portal_root / "index.html"
        if not idx_p.is_file():
            errs.append("missing_portal_index_html")
        elif not _L1_BUSINESS_SQL_HREF_RE.search(idx_p.read_text(encoding="utf-8")):
            errs.append("missing_l1_business_sql_link:docs/portal/index.html")
        html_pages = sorted(portal_root.rglob("*.html")) if portal_root.is_dir() else []
        level4_pages, level5_pages, html_sql_blocks_checked = 0, 0, 0
        html_queries: List[str] = []
        for html_p in html_pages:
            parts = html_p.relative_to(portal_root).parts
            depth = 1 if len(parts) == 1 else (len(parts) if parts[-1] == "index.html" else len(parts) + 1)
            if depth not in (4, 5):
                continue
            if depth == 4:
                level4_pages += 1
            else:
                level5_pages += 1
            raw = html_p.read_text(encoding="utf-8")
            rel_html = html_p.relative_to(p_dir).as_posix()
            blocks = _HTML_SQL_BLOCK_RE.findall(raw)
            if len(blocks) != 2:
                errs.append(f"invalid_level{depth}_sql_block_count:{rel_html}:{len(blocks)}")
            for b_idx, raw_blk in enumerate(blocks, start=1):
                sql_txt = html.unescape(raw_blk).strip()
                html_sql_blocks_checked += 1
                if not sql_txt:
                    errs.append(f"empty_html_sql_block:{rel_html}#{b_idx}")
                    continue
                if _BANNED_CRS_RE.search(sql_txt):
                    errs.append(f"banned_crs_html_sql:{rel_html}#{b_idx}")
                if _UNRESOLVED_PH_RE.search(sql_txt):
                    errs.append(f"unresolved_placeholder_html_sql:{rel_html}#{b_idx}")
                paths = _READ_PARQUET_PATH_RE.findall(sql_txt)
                if not paths:
                    errs.append(f"missing_read_parquet_html_sql:{rel_html}#{b_idx}")
                for rp in paths:
                    if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"):
                        errs.append(f"unconfined_read_parquet_path:{rel_html}#{b_idx}:{rp}")
                if depth == 4 and not _JOIN_KW_RE.search(sql_txt):
                    errs.append(f"level4_sql_missing_join:{rel_html}#{b_idx}")
                html_queries.append(sql_txt)
        if level4_pages < 1:
            errs.append("missing_level4_sku_pages")
        if level5_pages < 1:
            errs.append("missing_level5_deliverable_pages")
        if errs:
            raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Datarade HTML portal business SQL validation failed ({len(errs)} issues): {errs[:8]}")
        return {
            "level4_pages": level4_pages,
            "level5_pages": level5_pages,
            "html_sql_blocks_checked": html_sql_blocks_checked,
            "html_queries": html_queries,
        }

    @classmethod
    def execute_duckdb_business_sql_queries(
        cls: Any, portal_dir: Path, queries: Sequence[str], memory_limit: str = "4GB", threads: int = 4,
    ) -> Dict[str, Any]:
        """Executes 100% of business SQL queries in offline DuckDB (load_spatial=False) anchored via file_search_path and enforces >= 1 row."""
        p_dir = Path(portal_dir).resolve()
        if not p_dir.is_dir():
            raise FileNotFoundError(f"[REG-EXP-04] Missing Datarade portal directory: {p_dir.as_posix()}")
        if not queries:
            raise ValueError("[REG-EXP-04] Cannot execute empty DuckDB business SQL query sequence.")
        mem_clean = str(memory_limit).strip()
        if not _MEM_LIMIT_RE.fullmatch(mem_clean) or int(threads) < 1:
            raise ValueError(f"[REG-EXP-04] Invalid DuckDB sandbox resource limits: memory_limit={memory_limit!r}, threads={threads!r}.")
        for q_idx, raw_q in enumerate(queries, start=1):
            sql_q = str(raw_q).strip()
            if not sql_q:
                raise ValueError(f"[REG-EXP-04] Empty DuckDB business SQL query at index #{q_idx}.")
            for rp in _READ_PARQUET_PATH_RE.findall(sql_q):
                if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"):
                    raise ValueError(f"[REG-EXP-04] Unconfined read_parquet path in query #{q_idx}: '{rp}'.")
        escaped_root = p_dir.as_posix().replace("'", "''")
        total_rows = 0
        with get_duckdb_connection({"engine.mode": "memory"}, context_id="sandbox_business_sql", load_spatial=False) as conn:
            conn.execute(f"SET memory_limit='{mem_clean}';")
            conn.execute(f"SET threads={int(threads)};")
            conn.execute(f"SET file_search_path='{escaped_root}';")
            for q_idx, raw_q in enumerate(queries, start=1):
                sql_q = str(raw_q).strip()
                try:
                    rows = conn.execute(sql_q).fetchall()
                except Exception as exc:
                    snippet = " ".join(sql_q.split())[:140]
                    raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-27] DuckDB execution failed on query #{q_idx} ({snippet}): {exc}") from exc
                if len(rows) < 1:
                    snippet = " ".join(sql_q.split())[:140]
                    raise ValueError(f"[REG-EXP-04] DuckDB query #{q_idx} returned 0 rows ({snippet}).")
                total_rows += len(rows)
        return {"status": "PASS", "queries_executed": len(queries), "total_rows_returned": total_rows}

    @classmethod
    def validate_datarade_business_sql_duckdb(
        cls: Any, portal_dir: Path, memory_limit: str = "4GB", threads: int = 4,
    ) -> Dict[str, Any]:
        """Orchestrates Markdown extraction, HTML Level 1/4/5 card validation, deterministic deduplication and real DuckDB execution."""
        md_res = cls.extract_business_sql_from_markdown(portal_dir)
        html_res = cls.validate_html_portal_sql_cards(portal_dir)
        unique_queries: List[str] = list(dict.fromkeys([*md_res["queries"], *html_res["html_queries"]]))
        exec_res = cls.execute_duckdb_business_sql_queries(portal_dir, unique_queries, memory_limit=memory_limit, threads=threads)
        return {
            "status": "PASS",
            "doc_path": md_res["doc_path"],
            "markdown_queries_count": md_res["queries_count"],
            "level4_pages": html_res["level4_pages"],
            "level5_pages": html_res["level5_pages"],
            "html_sql_blocks_checked": html_res["html_sql_blocks_checked"],
            "duckdb_queries_executed": exec_res["queries_executed"],
            "total_rows_returned": exec_res["total_rows_returned"],
        }
