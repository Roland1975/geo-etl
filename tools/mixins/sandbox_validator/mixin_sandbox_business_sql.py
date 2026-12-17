# tools/mixins/sandbox_validator/mixin_sandbox_business_sql.py

import html, re
from pathlib import Path
from typing import Any, Dict, List, Sequence, Set, Tuple
import xml.etree.ElementTree as ET

from core.engine import get_duckdb_connection

BUSINESS_SQL_DOC_REL: str = "docs/BUSINESS_USE_CASES_AND_SQL.md"
_BANNED_CRS_RE, _UNRESOLVED_PH_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE), re.compile(r"\{[A-Za-z0-9_]+\}")
_BANNED_VIOLET_HEX, _SVG_FORBIDDEN_LBLS = ("#CC79A7", "#332288", "#882255"), ("SQL Spatial Preview", "Topographic Legend", "Mapped Points:", "Static Option A")
_SQL_FENCE_RE, _MD_ROUTE_HTML_RE = re.compile(r"```sql\s*\n(.*?)\n```", re.DOTALL), re.compile(r"\]\((portal/[^/\s]+/(?:public|private|free_sample)/[^/\s]+/index\.html)\)")
_MD_SHOWCASE_SEC_RE, _MD_SHOWCASE_HDR_RE = re.compile(r"(?ms)^###\s+\[([^\]]+)\]\s+(\S+)\s+—\s+([^\n]+)\n(.*?)(?=^###\s+\[|\Z)"), re.compile(r"(?m)^##\s+Showcase SQL[^\n]*\((\d+)\s+Blocks\)")
_MD_TABLE_SEP_RE, _MD_SVG_IMG_RE = re.compile(r"(?m)^\| --- \|.*\n\| .+ \|"), re.compile(r"!\[[^\]]*\]\((portal/assets/[^)\s]+\.svg)\)")
_HTML_SQL_BLOCK_RE, _HTML_ALT_SQL_RE = re.compile(r'<pre\s+class="sql-block">\s*<code>(.*?)</code>\s*</pre>', re.DOTALL | re.IGNORECASE), re.compile(r'<div\s+class="sql-alt">.*?<pre\s+class="sql-block">\s*<code>(.*?)</code>\s*</pre>', re.DOTALL | re.IGNORECASE)
_HTML_TBL_LINK_RE, _HTML_PV_TBL_RE = re.compile(r'<a\s+class="tbl-link"\s+href="([^"]+)"', re.IGNORECASE), re.compile(r'<table\s+class="sql-preview-tbl">.*?<tbody>(.*?)</tbody>\s*</table>', re.DOTALL | re.IGNORECASE)
_HTML_MAP_IMG_RE, _READ_PARQUET_PATH_RE = re.compile(r'<figure\s+class="sql-map">\s*<img\s+src="([^"]+)"', re.DOTALL | re.IGNORECASE), re.compile(r"read_parquet\s*\(\s*'([^']+)'\s*\)", re.IGNORECASE)
_L1_BUSINESS_SQL_HREF_RE, _JOIN_KW_RE = re.compile(r"""href\s*=\s*["']\.\./BUSINESS_USE_CASES_AND_SQL\.md["']""", re.IGNORECASE), re.compile(r"\bjoin\b", re.IGNORECASE)
_MEM_LIMIT_RE, _RAW_H3_TOKEN_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?\s*(?:MB|GB|M|G)$", re.IGNORECASE), re.compile(r"\b\d{10,}\b|\b8[0-9a-f]{14}\b", re.IGNORECASE)
_SVG_CLIP_REF_RE, _BV_QA_JARGON_RE = re.compile(r"""clip-path\s*=\s*["']url\(#[^"']+\)["']""", re.IGNORECASE), re.compile(r"\b(?:proves?|validates?|showcases?|illustrates?|confirms?|schema|geoparquet|parquet|qa|audits?|auditable|evaluators?)\b", re.IGNORECASE)
_MD_BV_LINE_RE, _BRUSSELS_FORBIDDEN_RE = re.compile(r"(?m)^-\s+\*\*Business and Commercial Value\*\*:\s*(.+)$"), re.compile(r"\b(?:luxembourg|cross-border|sample_arlon_lux_border)\b", re.IGNORECASE)
_HTML_ANGLE_LIST_RE, _HTML_CARD_ID_RE = re.compile(r'<ul\s+class="angle-list">(.*?)</ul>', re.DOTALL | re.IGNORECASE), re.compile(r'<div\s+class="sql-card"\s+id="(sql-[^"]+)"', re.IGNORECASE)
_MONO_TERRS, _XBORDER_PILL_RE = frozenset({"be_national", "lu_national", "sample_brussels_uccle"}), re.compile(r'<span\s+class="angle-pill">\s*Cross-Border\s*</span>', re.IGNORECASE)
_PRIV_SAMPLE_HTML_REFS: Tuple[str, str] = ("sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html", "sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html")
_HTML_ANGLE_DESC_RE, _RAW_TT1_RE = re.compile(r'<span\s+class="angle-desc">(.*?)</span>', re.DOTALL | re.IGNORECASE), re.compile(r"\btt1_[a-z0-9_]+\b", re.IGNORECASE)


class SandboxBusinessSqlMixin:
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-27] Validates unified Datarade B2B SQL Markdown, 1200x560 SVGs, HTML cards & DuckDB."""

    @classmethod
    def extract_business_sql_from_markdown(cls: Any, portal_dir: Path) -> Dict[str, Any]:
        """Validates docs/BUSINESS_USE_CASES_AND_SQL.md (HTML route links, showcase SQL/Top-N/SVG blocks & 0 legacy dirs/links)."""
        p_dir = Path(portal_dir).resolve(); doc_path = p_dir / BUSINESS_SQL_DOC_REL
        if not doc_path.is_file(): raise FileNotFoundError(f"[REG-EXP-04] Missing Datarade business SQL document: {doc_path.as_posix()}")
        raw = doc_path.read_text(encoding="utf-8")
        errs: List[str] = [f"forbidden_legacy_{k}_dir:{rel}" for k, rel in (("business_sql", "docs/business_sql"), ("portal_routes", "docs/portal/routes")) if (p_dir / rel).exists() or (p_dir / rel).is_symlink()]
        if "portal/routes/" in raw: errs.append(f"forbidden_legacy_portal_routes_link:{BUSINESS_SQL_DOC_REL}")
        if not raw.strip(): errs.append("empty_business_sql_markdown")
        if _BANNED_CRS_RE.search(raw) or _UNRESOLVED_PH_RE.search(raw) or any(hx in raw.upper() for hx in _BANNED_VIOLET_HEX):
            errs.append(f"{'banned_crs' if _BANNED_CRS_RE.search(raw) else ('unresolved_placeholder' if _UNRESOLVED_PH_RE.search(raw) else 'banned_violet_hex')}:{BUSINESS_SQL_DOC_REL}")
        portal_root, assets_root = (p_dir / "docs" / "portal").resolve(), (p_dir / "docs" / "portal" / "assets").resolve()
        route_links = list(dict.fromkeys(_MD_ROUTE_HTML_RE.findall(raw)))
        if not route_links: errs.append(f"missing_route_html_links:{BUSINESS_SQL_DOC_REL}")
        errs.extend(f"missing_route_html_target:{rh}" for rh in route_links if not (t := (doc_path.parent / rh).resolve()).is_relative_to(portal_root) or not t.is_file())
        showcase_secs = _MD_SHOWCASE_SEC_RE.findall(raw)
        if not showcase_secs: errs.append(f"no_sql_blocks:{BUSINESS_SQL_DOC_REL}")
        queries: List[str] = []; primary_queries: List[str] = []; alt_queries: List[str] = []; checked_svgs: Set[Path] = set()
        for r_id, qk, title, sec_body in showcase_secs:
            is_alt, sec_tag = (qk.endswith("_alt") or "quick alternative" in title.lower()), f"{r_id}:{qk}"
            bv_lines = _MD_BV_LINE_RE.findall(sec_body)
            if not bv_lines: errs.append(f"missing_business_value:{sec_tag}")
            elif any(_BV_QA_JARGON_RE.search(m) for m in bv_lines): errs.append(f"bv_qa_jargon_leak:{sec_tag}")
            sec_sqls = _SQL_FENCE_RE.findall(sec_body)
            if len(sec_sqls) != 1: errs.append(f"missing_showcase_sql:{sec_tag}:{len(sec_sqls)}")
            elif not (sql_txt := sec_sqls[0].strip()): errs.append(f"empty_sql_block:{sec_tag}")
            else:
                paths = _READ_PARQUET_PATH_RE.findall(sql_txt)
                if not paths: errs.append(f"missing_read_parquet:{sec_tag}")
                errs.extend(f"unconfined_read_parquet_path:{sec_tag}:{rp}" for rp in paths if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"))
                queries.append(sql_txt); (alt_queries if is_alt else primary_queries).append(sql_txt)
            if not (_MD_TABLE_SEP_RE.search(sec_body) or (is_alt and "_0 rows returned for current dataset slice._" in sec_body)): errs.append(f"missing_md_preview_table:{sec_tag}")
            if r_id == "dr_sample_brussels_free" and _BRUSSELS_FORBIDDEN_RE.search(f"{title}\n{sec_body}"): errs.append(f"brussels_lux_leak:{sec_tag}")
            if (r_id.startswith(("dr_be_", "dr_lu_nat")) or r_id == "dr_sample_brussels_free") and "**Cross-Border**:" in sec_body: errs.append(f"mono_country_xborder_leak:{sec_tag}")
            svg_refs = _MD_SVG_IMG_RE.findall(sec_body)
            if len(svg_refs) != 1: errs.append(f"missing_md_svg_ref:{sec_tag}:{len(svg_refs)}")
            for rel_svg in svg_refs:
                svg_p = (doc_path.parent / rel_svg).resolve()
                if not svg_p.is_relative_to(assets_root) or not svg_p.is_file(): errs.append(f"missing_sql_minimap_svg:{rel_svg}"); continue
                if svg_p in checked_svgs: continue
                checked_svgs.add(svg_p); s_txt = svg_p.read_text(encoding="utf-8")
                if _BANNED_CRS_RE.search(s_txt): errs.append(f"banned_crs_svg:{rel_svg}")
                if "paint-order" in s_txt.lower(): errs.append(f"svg_banned_paint_order:{rel_svg}")
                if any(hx in s_txt.upper() for hx in _BANNED_VIOLET_HEX): errs.append(f"svg_banned_violet:{rel_svg}")
                if any(lbl in s_txt for lbl in _SVG_FORBIDDEN_LBLS): errs.append(f"svg_forbidden_legacy_label:{rel_svg}")
                try: s_root = ET.fromstring(s_txt)
                except ET.ParseError as exc: errs.append(f"invalid_svg_xml:{rel_svg}:{exc}")
                else:
                    if not ("viewBox" in s_root.attrib and s_root.attrib["viewBox"] == "0 0 1200 560"): errs.append(f"svg_invalid_viewbox:{rel_svg}")
                    txt_vals = ["".join(el.itertext()).strip() for el in s_root.iter() if (el.tag == "text" or el.tag.endswith("}text")) and "".join(el.itertext()).strip()]
                    if len(txt_vals) < 4: errs.append(f"svg_insufficient_text:{rel_svg}:{len(txt_vals)}")
                    if not any(el.tag == "clipPath" or el.tag.endswith("}clipPath") for el in s_root.iter()) or not _SVG_CLIP_REF_RE.search(s_txt): errs.append(f"svg_missing_clip_path:{rel_svg}")
                    if any(_RAW_H3_TOKEN_RE.search(tv) for tv in txt_vals): errs.append(f"svg_raw_h3_preview_label:{rel_svg}")
        all_sql_cnt, hdr_m = len(_SQL_FENCE_RE.findall(raw)), _MD_SHOWCASE_HDR_RE.search(raw)
        if all_sql_cnt != len(showcase_secs) or all_sql_cnt != len(checked_svgs) or (hdr_m is not None and all_sql_cnt != int(hdr_m.group(1))) or (len(route_links) == 13 and not (len(primary_queries) == 21 and 12 <= len(alt_queries) <= 21)): errs.append(f"invalid_showcase_digest_blocks:{all_sql_cnt}/{len(showcase_secs)}/{len(checked_svgs)}")
        if errs: raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Datarade business SQL Markdown validation failed ({len(errs)} issues): {errs[:8]}")
        return {"doc_path": doc_path.as_posix(), "route_links_count": len(route_links), "svg_minimaps_validated": len(checked_svgs), "queries": queries, "primary_queries": primary_queries, "alt_queries": alt_queries, "queries_count": len(queries)}

    @classmethod
    def validate_html_portal_sql_cards(cls: Any, portal_dir: Path) -> Dict[str, Any]:
        """Validates Level 1 SQL link and enriched Level 4/5 SQL cards (Copy SQL, .sql-alt incl. PRO_FULL 0..3, a.tbl-link, sql-preview-tbl & sql-map)."""
        p_dir = Path(portal_dir).resolve(); portal_root, errs = p_dir / "docs" / "portal", []
        idx_p = portal_root / "index.html"
        if not idx_p.is_file(): errs.append("missing_portal_index_html")
        elif not _L1_BUSINESS_SQL_HREF_RE.search(idx_p.read_text(encoding="utf-8")): errs.append("missing_l1_business_sql_link:docs/portal/index.html")
        html_pages = sorted(portal_root.rglob("*.html")) if portal_root.is_dir() else []
        level4_pages, level5_pages, html_sql_blocks_checked, showcase_sql_blocks, html_preview_tables_checked, html_sql_maps_checked = 0, 0, 0, 0, 0, 0
        html_queries: List[str] = []; html_primary_queries: List[str] = []; html_alt_queries: List[str] = []
        route_html_sqls: Dict[Tuple[str, str, str], Set[str]] = {}; route_alt_cnts: Dict[Tuple[str, str, str], int] = {}; l4_card_ids: Dict[Tuple[str, str, str], Set[str]] = {}; l5_anchors: List[Tuple[Path, str, List[str]]] = []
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
            blocks, n_alts = _HTML_SQL_BLOCK_RE.findall(raw), raw.count('<div class="sql-alt">'); n_blocks = len(blocks)
            exp_cards = (6 if cat == "free_sample" else (3 if cat == "public" else 1)) if depth == 4 else 0
            if raw.count('class="copy-sql-btn"') != n_blocks: errs.append(f"missing_copy_sql_btn:{rel_html}")
            if len(ang_lists := _HTML_ANGLE_LIST_RE.findall(raw)) != exp_cards or any('class="angle-pill"' not in al or 'class="angle-desc"' not in al for al in ang_lists): errs.append(f"missing_html_angle_list:{rel_html}:{len(ang_lists)}")
            if cat == "free_sample" and any(_RAW_TT1_RE.search(ad) for al in ang_lists for ad in _HTML_ANGLE_DESC_RE.findall(al)): errs.append(f"free_sample_raw_tt1_angle:{rel_html}")
            if "`" in raw: errs.append(f"raw_backtick_in_html_card:{rel_html}")
            if depth == 4:
                if not ((n_alts == 6) if cat == "free_sample" else ((0 <= n_alts <= 3) if cat == "public" else (n_alts == 0))): errs.append(f"missing_html_sql_alt:{rel_html}:{n_alts}")
                if n_blocks != (exp_l4 := exp_cards + n_alts): errs.append(f"invalid_level4_sql_block_count:{rel_html}:{n_blocks}/{exp_l4}")
                route_alt_cnts[r_key] = n_alts; showcase_sql_blocks += n_blocks if cat in ("free_sample", "public") else 0
                if is_priv and any(sr not in raw for sr in _PRIV_SAMPLE_HTML_REFS): errs.append(f"missing_private_sample_link:{rel_html}")
                card_ids = _HTML_CARD_ID_RE.findall(raw); l4_card_ids[r_key] = set(card_ids)
                if len(card_ids) != exp_cards: errs.append(f"missing_level4_sql_card_id:{rel_html}:{len(card_ids)}/{exp_cards}")
                tbl_links = _HTML_TBL_LINK_RE.findall(raw)
                if len(tbl_links) < 2 * exp_cards: errs.append(f"missing_level4_tbl_links:{rel_html}:{len(tbl_links)}")
                for tl in tbl_links:
                    tp = (html_p.parent / tl.split("#", 1)[0].split("?", 1)[0]).resolve()
                    if not tp.is_relative_to(p_dir) or not tp.is_file() or tp.suffix.lower() != ".html": errs.append(f"broken_level4_tbl_link:{rel_html}:{tl}")
            else:
                if n_blocks != 0: errs.append(f"invalid_level5_sql_block_count:{rel_html}:{n_blocks}")
                if n_alts != 0: errs.append(f"missing_html_sql_alt:{rel_html}:{n_alts}")
                rel_links = _HTML_TBL_LINK_RE.findall(raw)
                if not rel_links: errs.append(f"missing_level5_sql_anchor_link:{rel_html}")
                else: l5_anchors.append((html_p, rel_html, rel_links))
            pv_bodies = _HTML_PV_TBL_RE.findall(raw); zero_pv = raw.count("0 rows returned.</p>") if (depth == 4 and cat in ("free_sample", "public")) else 0
            if zero_pv > n_alts or len(pv_bodies) < exp_cards or (len(pv_bodies) + zero_pv) != n_blocks or any("<tr" not in tb.lower() for tb in pv_bodies): errs.append(f"missing_sql_preview_tbl:{rel_html}:{len(pv_bodies)}")
            html_preview_tables_checked += len(pv_bodies); map_srcs = _HTML_MAP_IMG_RE.findall(raw)
            if is_priv and map_srcs: errs.append(f"unexpected_private_sql_map:{rel_html}:{len(map_srcs)}")
            elif depth == 5 and map_srcs: errs.append(f"unexpected_level5_sql_map:{rel_html}:{len(map_srcs)}")
            elif not is_priv and len(map_srcs) != n_blocks: errs.append(f"missing_sql_map_img:{rel_html}:{len(map_srcs)}/{n_blocks}")
            if (is_priv or depth == 5) and 'class="imap-shell"' in raw: errs.append(f"unexpected_private_imap_shell:{rel_html}")
            for ms in map_srcs:
                mp = (html_p.parent / ms.split("#", 1)[0].split("?", 1)[0]).resolve()
                if not mp.is_relative_to((portal_root / "assets").resolve()) or not mp.is_file() or mp.suffix.lower() != ".svg": errs.append(f"broken_sql_map_img:{rel_html}:{ms}")
            html_sql_maps_checked += len(map_srcs)
            alt_page_set = {html.unescape(ab).strip() for ab in _HTML_ALT_SQL_RE.findall(raw) if html.unescape(ab).strip()} if depth == 4 else set()
            for b_idx, raw_blk in enumerate(blocks, start=1):
                sql_txt = html.unescape(raw_blk).strip(); html_sql_blocks_checked += 1
                if not sql_txt: errs.append(f"empty_html_sql_block:{rel_html}#{b_idx}"); continue
                if _BANNED_CRS_RE.search(sql_txt): errs.append(f"banned_crs_html_sql:{rel_html}#{b_idx}")
                if _UNRESOLVED_PH_RE.search(sql_txt): errs.append(f"unresolved_placeholder_html_sql:{rel_html}#{b_idx}")
                paths = _READ_PARQUET_PATH_RE.findall(sql_txt)
                if not paths: errs.append(f"missing_read_parquet_html_sql:{rel_html}#{b_idx}")
                errs.extend(f"unconfined_read_parquet_path:{rel_html}#{b_idx}:{rp}" for rp in paths if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"))
                if depth == 4 and not _JOIN_KW_RE.search(sql_txt): errs.append(f"level4_sql_missing_join:{rel_html}#{b_idx}")
                html_queries.append(sql_txt); route_html_sqls[r_key].add(sql_txt); (html_alt_queries if sql_txt in alt_page_set else html_primary_queries).append(sql_txt)
        for html_p, rel_html, rel_links in l5_anchors:
            for rl in rel_links:
                tp = (html_p.parent / rl.split("#", 1)[0]).resolve() if "#sql-" in rl else None
                t_p = tp.relative_to(portal_root).parts if (tp is not None and tp.is_relative_to(portal_root) and tp.name == "index.html" and tp.is_file()) else ()
                if len(t_p) != 4 or rl.split("#", 1)[1] not in (l4_card_ids[(t_p[0], t_p[1], t_p[2])] if (t_p[0], t_p[1], t_p[2]) in l4_card_ids else set()): errs.append(f"broken_level5_sql_anchor_link:{rel_html}:{rl}")
        for (t_s, c_s, s_id), r_sqls in sorted(route_html_sqls.items()):
            r_k = (t_s, c_s, s_id); exp_n = 12 if c_s == "free_sample" else ((3 + (route_alt_cnts[r_k] if r_k in route_alt_cnts else 0)) if c_s == "public" else 1)
            if len(r_sqls) != exp_n: errs.append(f"invalid_route_html_sql_count:{t_s}/{c_s}/{s_id}:{len(r_sqls)}/{exp_n}")
        if level4_pages < 1 or level5_pages < 1: errs.append("missing_level4_sku_pages" if level4_pages < 1 else "missing_level5_deliverable_pages")
        if errs: raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-10] Datarade HTML portal business SQL validation failed ({len(errs)} issues): {errs[:8]}")
        return {"level4_pages": level4_pages, "level5_pages": level5_pages, "html_sql_blocks_checked": html_sql_blocks_checked, "showcase_sql_blocks": showcase_sql_blocks, "html_preview_tables_checked": html_preview_tables_checked, "html_sql_maps_checked": html_sql_maps_checked, "html_queries": html_queries, "html_primary_queries": html_primary_queries, "html_alt_queries": html_alt_queries}

    @classmethod
    def execute_duckdb_business_sql_queries(cls: Any, portal_dir: Path, queries: Sequence[str], memory_limit: str = "4GB", threads: int = 4, allow_zero_row_queries: Sequence[str] = ()) -> Dict[str, Any]:
        """Executes 100% of business SQL queries in offline DuckDB (load_spatial=False) anchored via file_search_path (strict >= 1 row on primary)."""
        p_dir, mem_clean, allow_z = Path(portal_dir).resolve(), str(memory_limit).strip(), {str(q).strip() for q in allow_zero_row_queries if str(q).strip()}
        if not p_dir.is_dir(): raise FileNotFoundError(f"[REG-EXP-04] Missing Datarade portal directory: {p_dir.as_posix()}")
        if not queries: raise ValueError("[REG-EXP-04] Cannot execute empty DuckDB business SQL query sequence.")
        if not _MEM_LIMIT_RE.fullmatch(mem_clean) or int(threads) < 1: raise ValueError(f"[REG-EXP-04] Invalid DuckDB sandbox resource limits: memory_limit={memory_limit!r}, threads={threads!r}.")
        for q_idx, raw_q in enumerate(queries, start=1):
            sql_q = str(raw_q).strip()
            if not sql_q: raise ValueError(f"[REG-EXP-04] Empty DuckDB business SQL query at index #{q_idx}.")
            for rp in _READ_PARQUET_PATH_RE.findall(sql_q):
                if rp.startswith("/") or ".." in Path(rp).parts or "\\" in rp or not rp.startswith("data/"): raise ValueError(f"[REG-EXP-04] Unconfined read_parquet path in query #{q_idx}: '{rp}'.")
        escaped_root, total_rows, alt_seen, alt_rows = p_dir.as_posix().replace("'", "''"), 0, 0, 0
        with get_duckdb_connection({"engine.mode": "memory"}, context_id="sandbox_business_sql", load_spatial=False) as conn:
            conn.execute(f"SET memory_limit='{mem_clean}'; SET threads={int(threads)}; SET file_search_path='{escaped_root}';")
            for q_idx, raw_q in enumerate(queries, start=1):
                sql_q = str(raw_q).strip()
                try: cur = conn.execute(sql_q); cols = [str(d[0]).lower() for d in (cur.description or [])]; rows = cur.fetchall()
                except Exception as exc: raise ValueError(f"[REG-EXP-04] [GLOBAL-ARC-27] DuckDB execution failed on query #{q_idx} ({' '.join(sql_q.split())[:140]}): {exc}") from exc
                if sql_q in allow_z: alt_seen += 1; alt_rows += len(rows)
                elif len(rows) < 1: raise ValueError(f"[REG-EXP-04] DuckDB query #{q_idx} returned 0 rows ({' '.join(sql_q.split())[:140]}).")
                q_paths = _READ_PARQUET_PATH_RE.findall(sql_q); is_fs_q = bool(q_paths) and all(rp.startswith("data/free_sample/") for rp in q_paths)
                ctry_idxs, rail_idx = [i for i, c in enumerate(cols) if c in ("country_iso2", "country_iso2_dominant")], (cols.index("avg_rail_tc_s") if "avg_rail_tc_s" in cols else -1)
                for row in rows:
                    if any(row[i] is not None and str(row[i]).strip().upper() == "UNKNOWN" for i in ctry_idxs): raise ValueError(f"[REG-EXP-04] DuckDB query #{q_idx} unknown_country_iso2 ({' '.join(sql_q.split())[:140]}).")
                    if rail_idx >= 0 and row[rail_idx] is None: raise ValueError(f"[REG-EXP-04] DuckDB query #{q_idx} null_rail_tc_s ({' '.join(sql_q.split())[:140]}).")
                    if is_fs_q and any(v is None for v in row): raise ValueError(f"[REG-EXP-04] DuckDB query #{q_idx} null_free_sample_cell ({' '.join(sql_q.split())[:140]}).")
                total_rows += len(rows)
        if alt_seen > 0 and alt_rows < 1: raise ValueError("[REG-EXP-04] All quick_alternative_sql queries returned 0 rows globally.")
        return {"status": "PASS", "queries_executed": len(queries), "total_rows_returned": total_rows}

    @classmethod
    def validate_datarade_business_sql_duckdb(cls: Any, portal_dir: Path, memory_limit: str = "4GB", threads: int = 4) -> Dict[str, Any]:
        """Orchestrates unified Markdown/SVG validation, HTML Level 1/4/5 card checks, MD<->HTML parity, deduplication and real DuckDB execution."""
        md_res, html_res = cls.extract_business_sql_from_markdown(portal_dir), cls.validate_html_portal_sql_cards(portal_dir)
        if md_res["queries_count"] != html_res["showcase_sql_blocks"]: raise ValueError(f"[REG-EXP-04] Markdown/HTML showcase SQL parity mismatch: md={md_res['queries_count']} != html={html_res['showcase_sql_blocks']}.")
        unique_queries: List[str] = list(dict.fromkeys([*md_res["queries"], *html_res["html_queries"]]))
        allow_z = sorted((set(md_res["alt_queries"]) | set(html_res["html_alt_queries"])) - (set(md_res["primary_queries"]) | set(html_res["html_primary_queries"])))
        exec_res = cls.execute_duckdb_business_sql_queries(portal_dir, unique_queries, memory_limit=memory_limit, threads=threads, allow_zero_row_queries=allow_z)
        return {"status": "PASS", "doc_path": md_res["doc_path"], "route_links_count": md_res["route_links_count"], "svg_minimaps_validated": md_res["svg_minimaps_validated"], "markdown_queries_count": md_res["queries_count"], "level4_pages": html_res["level4_pages"], "level5_pages": html_res["level5_pages"], "html_sql_blocks_checked": html_res["html_sql_blocks_checked"], "html_preview_tables_checked": html_res["html_preview_tables_checked"], "html_sql_maps_checked": html_res["html_sql_maps_checked"], "duckdb_queries_executed": exec_res["queries_executed"], "total_rows_returned": exec_res["total_rows_returned"]}
