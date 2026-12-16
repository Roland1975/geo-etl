# tools/mixins/sandbox_validator/mixin_sandbox_business_sql.py

import html, re
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Sequence, Set, Tuple
import xml.etree.ElementTree as ET

from core.engine import get_duckdb_connection

BUSINESS_SQL_DOC_REL: str = "docs/BUSINESS_USE_CASES_AND_SQL.md"
_BANNED_CRS_RE, _UNRESOLVED_PH_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE), re.compile(r"\{[A-Za-z0-9_]+\}")
_BANNED_VIOLET_HEX: Tuple[str, ...] = ("#CC79A7", "#332288", "#882255")
_SQL_FENCE_RE, _MD_SPLIT_LINK_RE = re.compile(r"```sql\s*\n(.*?)\n```", re.DOTALL), re.compile(r"\]\((business_sql/[^)\s]+\.md)\)")
_MD_TABLE_SEP_RE, _MD_SVG_IMG_RE = re.compile(r"(?m)^\| --- \|.*\n\| .+ \|"), re.compile(r"!\[[^\]]*\]\((assets/[^)\s]+\.svg)\)")
_HTML_SQL_BLOCK_RE, _HTML_TBL_LINK_RE = re.compile(r'<pre\s+class="sql-block">\s*<code>(.*?)</code>\s*</pre>', re.DOTALL | re.IGNORECASE), re.compile(r'<a\s+class="tbl-link"\s+href="([^"]+)"', re.IGNORECASE)
_HTML_PV_TBL_RE, _HTML_MAP_IMG_RE = re.compile(r'<table\s+class="sql-preview-tbl">.*?<tbody>(.*?)</tbody>\s*</table>', re.DOTALL | re.IGNORECASE), re.compile(r'<figure\s+class="sql-map">\s*<img\s+src="([^"]+)"', re.DOTALL | re.IGNORECASE)
_READ_PARQUET_PATH_RE, _L1_BUSINESS_SQL_HREF_RE = re.compile(r"read_parquet\s*\(\s*'([^']+)'\s*\)", re.IGNORECASE), re.compile(r"""href\s*=\s*["']\.\./BUSINESS_USE_CASES_AND_SQL\.md["']""", re.IGNORECASE)
_JOIN_KW_RE, _MEM_LIMIT_RE = re.compile(r"\bjoin\b", re.IGNORECASE), re.compile(r"^[0-9]+(?:\.[0-9]+)?\s*(?:MB|GB|M|G)$", re.IGNORECASE)
_RAW_H3_TOKEN_RE, _SVG_CLIP_REF_RE = re.compile(r"\b\d{10,}\b|\b8[0-9a-f]{14}\b", re.IGNORECASE), re.compile(r"""clip-path\s*=\s*["']url\(#[^"']+\)["']""", re.IGNORECASE)
_BV_QA_JARGON_RE, _MD_BV_LINE_RE = re.compile(r"\b(?:proves?|validates?|showcases?|illustrates?|confirms?|schema|geoparquet|parquet|qa|audits?|auditable|evaluators?)\b", re.IGNORECASE), re.compile(r"(?m)^-\s+\*\*Business and Commercial Value\*\*:\s*(.+)$")
_MD_EXPOSURE_RE, _BRUSSELS_FORBIDDEN_RE = re.compile(r"\*\*Exposure\*\*:\s*`(PUBLIC_LISTING|FREE_SAMPLE|PRIVATE_OFFER)`"), re.compile(r"\b(?:luxembourg|cross-border|sample_arlon_lux_border)\b", re.IGNORECASE)
_HTML_ANGLE_LIST_RE, _HTML_CARD_ID_RE = re.compile(r'<ul\s+class="angle-list">(.*?)</ul>', re.DOTALL | re.IGNORECASE), re.compile(r'<div\s+class="sql-card"\s+id="(sql-[^"]+)"', re.IGNORECASE)
_MONO_TERRS: FrozenSet[str] = frozenset({"be_national", "lu_national", "sample_brussels_uccle"})
_XBORDER_PILL_RE = re.compile(r'<span\s+class="angle-pill">\s*Cross-Border\s*</span>', re.IGNORECASE)
_PRIV_SAMPLE_HTML_REFS: Tuple[str, str] = ("sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html", "sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html")


class SandboxBusinessSqlMixin:
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-27] Validates split Datarade B2B SQL Markdown, SVGs, HTML cards & DuckDB execution."""

    @classmethod
    def extract_business_sql_from_markdown(cls: Any, portal_dir: Path) -> Dict[str, Any]:
        """Validates docs/BUSINESS_USE_CASES_AND_SQL.md index, split docs/business_sql/*.md sheets, Top-N tables & 800x450 SVG minimaps."""
        p_dir = Path(portal_dir).resolve(); doc_path = p_dir / BUSINESS_SQL_DOC_REL
        if not doc_path.is_file(): raise FileNotFoundError(f"[REG-EXP-04] Missing Datarade business SQL document: {doc_path.as_posix()}")
        raw, errs = doc_path.read_text(encoding="utf-8"), []
        if not raw.strip(): errs.append("empty_business_sql_markdown")
        if _BANNED_CRS_RE.search(raw): errs.append(f"banned_crs:{BUSINESS_SQL_DOC_REL}")
        if _UNRESOLVED_PH_RE.search(raw): errs.append(f"unresolved_placeholder:{BUSINESS_SQL_DOC_REL}")
        if any(hx in raw.upper() for hx in _BANNED_VIOLET_HEX): errs.append(f"banned_violet_hex:{BUSINESS_SQL_DOC_REL}")
        split_links = list(dict.fromkeys(_MD_SPLIT_LINK_RE.findall(raw)))
        if not split_links: errs.append(f"missing_split_route_links:{BUSINESS_SQL_DOC_REL}")
        split_root = (p_dir / "docs" / "business_sql").resolve()
        queries: List[str] = []; checked_svgs: Set[Path] = set()
        for rel_md in split_links:
            r_path = (doc_path.parent / rel_md).resolve()
            if not r_path.is_relative_to(split_root) or not r_path.is_file(): errs.append(f"missing_split_sheet:{rel_md}"); continue
            r_txt = r_path.read_text(encoding="utf-8")
            if not r_txt.strip(): errs.append(f"empty_split_sheet:{rel_md}")
            if _BANNED_CRS_RE.search(r_txt): errs.append(f"banned_crs:{rel_md}")
            if _UNRESOLVED_PH_RE.search(r_txt): errs.append(f"unresolved_placeholder:{rel_md}")
            if any(hx in r_txt.upper() for hx in _BANNED_VIOLET_HEX): errs.append(f"banned_violet_hex:{rel_md}")
            blocks, svg_refs, exp_m = _SQL_FENCE_RE.findall(r_txt), _MD_SVG_IMG_RE.findall(r_txt), _MD_EXPOSURE_RE.search(r_txt)
            exp_mode = exp_m.group(1) if exp_m else ""
            if not blocks: errs.append(f"no_sql_blocks:{rel_md}")
            if exp_mode == "PRIVATE_OFFER":
                if len(blocks) != 1: errs.append(f"invalid_private_sql_count:{rel_md}:{len(blocks)}")
                if svg_refs: errs.append(f"unexpected_private_svg_ref:{rel_md}:{len(svg_refs)}")
                if "(dr_sample_brussels_free.md)" not in r_txt or "(dr_sample_arlon_lux_border.md)" not in r_txt: errs.append(f"missing_private_sample_link:{rel_md}")
            elif exp_mode in ("PUBLIC_LISTING", "FREE_SAMPLE"):
                exp_n = 6 if exp_mode == "FREE_SAMPLE" else 3
                if len(blocks) != exp_n: errs.append(f"invalid_public_sql_count:{rel_md}:{len(blocks)}/{exp_n}")
                if len(svg_refs) != exp_n: errs.append(f"missing_md_svg_ref:{rel_md}:{len(svg_refs)}/{exp_n}")
            else: errs.append(f"missing_exposure_mode:{rel_md}")
            if r_path.stem == "dr_sample_brussels_free" and _BRUSSELS_FORBIDDEN_RE.search(r_txt): errs.append(f"brussels_lux_leak:{rel_md}")
            if (r_path.stem.startswith(("dr_be_", "dr_lu_nat")) or r_path.stem == "dr_sample_brussels_free") and "**Cross-Border**:" in r_txt: errs.append(f"mono_country_xborder_leak:{rel_md}")
            if r_txt.count("Business and Commercial Value") < len(blocks) or r_txt.count("Technical and QA Proof") < len(blocks): errs.append(f"missing_double_value:{rel_md}")
            if len(_MD_TABLE_SEP_RE.findall(r_txt)) < len(blocks): errs.append(f"missing_md_preview_table:{rel_md}")
            if any(_BV_QA_JARGON_RE.search(m) for m in _MD_BV_LINE_RE.findall(r_txt)): errs.append(f"bv_qa_jargon_leak:{rel_md}")
            for idx, raw_sql in enumerate(blocks, start=1):
                sql_txt = raw_sql.strip()
                if not sql_txt: errs.append(f"empty_sql_block:{rel_md}#{idx}"); continue
                paths = _READ_PARQUET_PATH_RE.findall(sql_txt)
                if not paths: errs.append(f"missing_read_parquet:{rel_md}#{idx}")
                errs.extend(f"unconfined_read_parquet_path:{rel_md}#{idx}:{rp}" for rp in paths if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"))
                queries.append(sql_txt)
            for rel_svg in svg_refs:
                svg_p = (r_path.parent / rel_svg).resolve()
                if not svg_p.is_relative_to(p_dir) or not svg_p.is_file(): errs.append(f"missing_sql_minimap_svg:{rel_svg}"); continue
                if svg_p in checked_svgs: continue
                checked_svgs.add(svg_p)
                s_txt = svg_p.read_text(encoding="utf-8")
                if _BANNED_CRS_RE.search(s_txt): errs.append(f"banned_crs_svg:{rel_svg}")
                if "paint-order" in s_txt.lower(): errs.append(f"svg_banned_paint_order:{rel_svg}")
                if any(hx in s_txt.upper() for hx in _BANNED_VIOLET_HEX): errs.append(f"svg_banned_violet:{rel_svg}")
                try: s_root = ET.fromstring(s_txt)
                except ET.ParseError as exc: errs.append(f"invalid_svg_xml:{rel_svg}:{exc}")
                else:
                    txt_vals = ["".join(el.itertext()).strip() for el in s_root.iter() if (el.tag == "text" or el.tag.endswith("}text")) and "".join(el.itertext()).strip()]
                    if len(txt_vals) < 4: errs.append(f"svg_insufficient_text:{rel_svg}:{len(txt_vals)}")
                    if not any(el.tag == "clipPath" or el.tag.endswith("}clipPath") for el in s_root.iter()) or not _SVG_CLIP_REF_RE.search(s_txt): errs.append(f"svg_missing_clip_path:{rel_svg}")
                    if any(_RAW_H3_TOKEN_RE.search(tv) for tv in txt_vals): errs.append(f"svg_raw_h3_preview_label:{rel_svg}")
        if len(split_links) == 13 and (len(queries) != 29 or len(checked_svgs) != 21): errs.append(f"invalid_catalog_sql_svg_totals:{len(queries)}/{len(checked_svgs)}")
        if (idx_sql_cnt := len(_SQL_FENCE_RE.findall(raw))) >= 0 and ((len(split_links) == 13 and idx_sql_cnt != 21) or ("## Showcase SQL" in raw and idx_sql_cnt != len(checked_svgs))): errs.append(f"invalid_showcase_digest_blocks:{idx_sql_cnt}/{21 if len(split_links) == 13 else len(checked_svgs)}")
        if errs: raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Datarade business SQL Markdown validation failed ({len(errs)} issues): {errs[:8]}")
        return {"doc_path": doc_path.as_posix(), "split_files_count": len(split_links), "svg_minimaps_validated": len(checked_svgs), "queries": queries, "queries_count": len(queries)}

    @classmethod
    def validate_html_portal_sql_cards(cls: Any, portal_dir: Path) -> Dict[str, Any]:
        """Validates Level 1 SQL link and enriched Level 4/5 SQL cards (Copy SQL, a.tbl-link, sql-preview-tbl, sql-map & confined SQL)."""
        p_dir = Path(portal_dir).resolve(); portal_root, errs = p_dir / "docs" / "portal", []
        idx_p = portal_root / "index.html"
        if not idx_p.is_file(): errs.append("missing_portal_index_html")
        elif not _L1_BUSINESS_SQL_HREF_RE.search(idx_p.read_text(encoding="utf-8")): errs.append("missing_l1_business_sql_link:docs/portal/index.html")
        html_pages = sorted(portal_root.rglob("*.html")) if portal_root.is_dir() else []
        level4_pages, level5_pages, html_sql_blocks_checked, html_preview_tables_checked, html_sql_maps_checked = 0, 0, 0, 0, 0
        html_queries: List[str] = []; route_html_sqls: Dict[Tuple[str, str, str], Set[str]] = {}
        l4_card_ids: Dict[Tuple[str, str, str], Set[str]] = {}; l5_anchors: List[Tuple[Path, str, List[str]]] = []
        for html_p in html_pages:
            parts = html_p.relative_to(portal_root).parts
            depth = 1 if len(parts) == 1 else (len(parts) if parts[-1] == "index.html" else len(parts) + 1)
            raw, rel_html = html_p.read_text(encoding="utf-8"), html_p.relative_to(p_dir).as_posix()
            if depth >= 2 and parts[0] == "sample_brussels_uccle" and _BRUSSELS_FORBIDDEN_RE.search(raw): errs.append(f"brussels_lux_leak:{rel_html}")
            if depth not in (4, 5): continue
            t_slug, cat, sku_id = parts[0], parts[1], parts[2]
            if t_slug in _MONO_TERRS and _XBORDER_PILL_RE.search(raw): errs.append(f"mono_country_xborder_leak:{rel_html}")
            is_priv, r_key = cat == "private", (t_slug, cat, sku_id)
            route_html_sqls.setdefault(r_key, set())
            level4_pages += 1 if depth == 4 else 0; level5_pages += 1 if depth == 5 else 0
            blocks = _HTML_SQL_BLOCK_RE.findall(raw); n_cards = len(blocks)
            exp_l4 = 6 if cat == "free_sample" else (3 if cat == "public" else 1)
            if depth == 4 and n_cards != exp_l4: errs.append(f"invalid_level4_sql_block_count:{rel_html}:{n_cards}/{exp_l4}")
            if depth == 5 and n_cards != 0: errs.append(f"invalid_level5_sql_block_count:{rel_html}:{n_cards}")
            if raw.count('class="copy-sql-btn"') != n_cards: errs.append(f"missing_copy_sql_btn:{rel_html}")
            ang_lists = _HTML_ANGLE_LIST_RE.findall(raw)
            if len(ang_lists) != n_cards or any('class="angle-pill"' not in al or 'class="angle-desc"' not in al for al in ang_lists): errs.append(f"missing_html_angle_list:{rel_html}:{len(ang_lists)}")
            if "`" in raw: errs.append(f"raw_backtick_in_html_card:{rel_html}")
            if depth == 4 and is_priv and any(sr not in raw for sr in _PRIV_SAMPLE_HTML_REFS): errs.append(f"missing_private_sample_link:{rel_html}")
            if depth == 4:
                card_ids = _HTML_CARD_ID_RE.findall(raw); l4_card_ids[r_key] = set(card_ids)
                if len(card_ids) != n_cards: errs.append(f"missing_level4_sql_card_id:{rel_html}:{len(card_ids)}/{n_cards}")
                tbl_links = _HTML_TBL_LINK_RE.findall(raw)
                if len(tbl_links) < 2 * n_cards: errs.append(f"missing_level4_tbl_links:{rel_html}:{len(tbl_links)}")
                for tl in tbl_links:
                    tp = (html_p.parent / tl.split("#", 1)[0].split("?", 1)[0]).resolve()
                    if not tp.is_relative_to(p_dir) or not tp.is_file() or tp.suffix.lower() != ".html": errs.append(f"broken_level4_tbl_link:{rel_html}:{tl}")
            else:
                rel_links = _HTML_TBL_LINK_RE.findall(raw)
                if not rel_links: errs.append(f"missing_level5_sql_anchor_link:{rel_html}")
                else: l5_anchors.append((html_p, rel_html, rel_links))
            pv_bodies = _HTML_PV_TBL_RE.findall(raw)
            if len(pv_bodies) != n_cards or any("<tr" not in tb.lower() for tb in pv_bodies): errs.append(f"missing_sql_preview_tbl:{rel_html}:{len(pv_bodies)}")
            html_preview_tables_checked += len(pv_bodies); map_srcs = _HTML_MAP_IMG_RE.findall(raw)
            if is_priv and map_srcs: errs.append(f"unexpected_private_sql_map:{rel_html}:{len(map_srcs)}")
            elif depth == 5 and map_srcs: errs.append(f"unexpected_level5_sql_map:{rel_html}:{len(map_srcs)}")
            elif not is_priv and len(map_srcs) != n_cards: errs.append(f"missing_sql_map_img:{rel_html}:{len(map_srcs)}/{n_cards}")
            for ms in map_srcs:
                mp = (html_p.parent / ms.split("#", 1)[0].split("?", 1)[0]).resolve()
                if not mp.is_relative_to(p_dir) or not mp.is_file() or mp.suffix.lower() != ".svg": errs.append(f"broken_sql_map_img:{rel_html}:{ms}")
            html_sql_maps_checked += len(map_srcs)
            for b_idx, raw_blk in enumerate(blocks, start=1):
                sql_txt = html.unescape(raw_blk).strip(); html_sql_blocks_checked += 1
                if not sql_txt: errs.append(f"empty_html_sql_block:{rel_html}#{b_idx}"); continue
                if _BANNED_CRS_RE.search(sql_txt): errs.append(f"banned_crs_html_sql:{rel_html}#{b_idx}")
                if _UNRESOLVED_PH_RE.search(sql_txt): errs.append(f"unresolved_placeholder_html_sql:{rel_html}#{b_idx}")
                paths = _READ_PARQUET_PATH_RE.findall(sql_txt)
                if not paths: errs.append(f"missing_read_parquet_html_sql:{rel_html}#{b_idx}")
                errs.extend(f"unconfined_read_parquet_path:{rel_html}#{b_idx}:{rp}" for rp in paths if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"))
                if depth == 4 and not _JOIN_KW_RE.search(sql_txt): errs.append(f"level4_sql_missing_join:{rel_html}#{b_idx}")
                html_queries.append(sql_txt); route_html_sqls[r_key].add(sql_txt)
        for html_p, rel_html, rel_links in l5_anchors:
            for rl in rel_links:
                tp = (html_p.parent / rl.split("#", 1)[0]).resolve() if "#sql-" in rl else None
                t_p = tp.relative_to(portal_root).parts if (tp is not None and tp.is_relative_to(portal_root) and tp.name == "index.html" and tp.is_file()) else ()
                if len(t_p) != 4 or rl.split("#", 1)[1] not in (l4_card_ids[(t_p[0], t_p[1], t_p[2])] if (t_p[0], t_p[1], t_p[2]) in l4_card_ids else set()): errs.append(f"broken_level5_sql_anchor_link:{rel_html}:{rl}")
        for (t_s, c_s, s_id), r_sqls in sorted(route_html_sqls.items()):
            exp_n = 6 if c_s == "free_sample" else (3 if c_s == "public" else 1)
            if len(r_sqls) != exp_n: errs.append(f"invalid_route_html_sql_count:{t_s}/{c_s}/{s_id}:{len(r_sqls)}/{exp_n}")
        if level4_pages < 1: errs.append("missing_level4_sku_pages")
        if level5_pages < 1: errs.append("missing_level5_deliverable_pages")
        if errs: raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Datarade HTML portal business SQL validation failed ({len(errs)} issues): {errs[:8]}")
        return {"level4_pages": level4_pages, "level5_pages": level5_pages, "html_sql_blocks_checked": html_sql_blocks_checked, "html_preview_tables_checked": html_preview_tables_checked, "html_sql_maps_checked": html_sql_maps_checked, "html_queries": html_queries}

    @classmethod
    def execute_duckdb_business_sql_queries(cls: Any, portal_dir: Path, queries: Sequence[str], memory_limit: str = "4GB", threads: int = 4) -> Dict[str, Any]:
        """Executes 100% of business SQL queries in offline DuckDB (load_spatial=False) anchored via file_search_path and enforces >= 1 row."""
        p_dir, mem_clean = Path(portal_dir).resolve(), str(memory_limit).strip()
        if not p_dir.is_dir(): raise FileNotFoundError(f"[REG-EXP-04] Missing Datarade portal directory: {p_dir.as_posix()}")
        if not queries: raise ValueError("[REG-EXP-04] Cannot execute empty DuckDB business SQL query sequence.")
        if not _MEM_LIMIT_RE.fullmatch(mem_clean) or int(threads) < 1: raise ValueError(f"[REG-EXP-04] Invalid DuckDB sandbox resource limits: memory_limit={memory_limit!r}, threads={threads!r}.")
        for q_idx, raw_q in enumerate(queries, start=1):
            sql_q = str(raw_q).strip()
            if not sql_q: raise ValueError(f"[REG-EXP-04] Empty DuckDB business SQL query at index #{q_idx}.")
            for rp in _READ_PARQUET_PATH_RE.findall(sql_q):
                if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"): raise ValueError(f"[REG-EXP-04] Unconfined read_parquet path in query #{q_idx}: '{rp}'.")
        escaped_root, total_rows = p_dir.as_posix().replace("'", "''"), 0
        with get_duckdb_connection({"engine.mode": "memory"}, context_id="sandbox_business_sql", load_spatial=False) as conn:
            conn.execute(f"SET memory_limit='{mem_clean}'; SET threads={int(threads)}; SET file_search_path='{escaped_root}';")
            for q_idx, raw_q in enumerate(queries, start=1):
                sql_q = str(raw_q).strip()
                try: cur = conn.execute(sql_q); cols = [str(d[0]).lower() for d in (cur.description or [])]; rows = cur.fetchall()
                except Exception as exc: raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-27] DuckDB execution failed on query #{q_idx} ({' '.join(sql_q.split())[:140]}): {exc}") from exc
                if len(rows) < 1: raise ValueError(f"[REG-EXP-04] DuckDB query #{q_idx} returned 0 rows ({' '.join(sql_q.split())[:140]}).")
                ctry_idxs = [i for i, c in enumerate(cols) if c in ("country_iso2", "country_iso2_dominant")]
                rail_idx = cols.index("avg_rail_tc_s") if "avg_rail_tc_s" in cols else -1
                for row in rows:
                    if any(row[i] is not None and str(row[i]).strip().upper() == "UNKNOWN" for i in ctry_idxs): raise ValueError(f"[REG-EXP-04] DuckDB query #{q_idx} unknown_country_iso2 ({' '.join(sql_q.split())[:140]}).")
                    if rail_idx >= 0 and row[rail_idx] is None: raise ValueError(f"[REG-EXP-04] DuckDB query #{q_idx} null_rail_tc_s ({' '.join(sql_q.split())[:140]}).")
                total_rows += len(rows)
        return {"status": "PASS", "queries_executed": len(queries), "total_rows_returned": total_rows}

    @classmethod
    def validate_datarade_business_sql_duckdb(cls: Any, portal_dir: Path, memory_limit: str = "4GB", threads: int = 4) -> Dict[str, Any]:
        """Orchestrates split Markdown/SVG validation, HTML Level 1/4/5 card checks, deduplication and real DuckDB execution."""
        md_res, html_res = cls.extract_business_sql_from_markdown(portal_dir), cls.validate_html_portal_sql_cards(portal_dir)
        unique_queries: List[str] = list(dict.fromkeys([*md_res["queries"], *html_res["html_queries"]]))
        exec_res = cls.execute_duckdb_business_sql_queries(portal_dir, unique_queries, memory_limit=memory_limit, threads=threads)
        return {"status": "PASS", "doc_path": md_res["doc_path"], "split_files_count": md_res["split_files_count"], "svg_minimaps_validated": md_res["svg_minimaps_validated"], "markdown_queries_count": md_res["queries_count"], "level4_pages": html_res["level4_pages"], "level5_pages": html_res["level5_pages"], "html_sql_blocks_checked": html_res["html_sql_blocks_checked"], "html_preview_tables_checked": html_res["html_preview_tables_checked"], "html_sql_maps_checked": html_res["html_sql_maps_checked"], "duckdb_queries_executed": exec_res["queries_executed"], "total_rows_returned": exec_res["total_rows_returned"]}
