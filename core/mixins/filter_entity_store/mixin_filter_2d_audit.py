# core/mixins/filter_entity_store/mixin_filter_2d_audit.py

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.utils.utils_execution import get_stage_run_dir, resolve_dependencies
from core.utils.utils_stats import format_ascii_table

_FILTER_AUDIT_SQL = Path("core/sql/filter_entity_store/02_filter_2d_audit.sql")


class FilterEntityStoreAuditMixin:
    """
    [REG-FLT-SEM-01], [REG-FLT-DEDUP-01], [REG-PLC-QUAL-01] & [GLOBAL-ARC-43] Loads filter_entity_store_cfg.csv
    and emits audit_filter_2d_cross_matrix.parquet, audit_filter_low_conf_and_brands_rescue.parquet
    + 01_report_2d_dim1_dim2_cross_matrix.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    _last_places_source_expr: Optional[str]

    def get_filter_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        return self.load_cfg_csv_to_temp_table(
            "filter_entity_store.filter_cfg_csv", "tmp_cfg_filter_store"
        )

    def _compute_filter_probes(self: Any, exported_map: Dict[str, Path]) -> List[Tuple[str, ...]]:
        probes: List[Tuple[str, ...]] = []
        dedup_clusters, dedup_siblings = 0, 0
        dedup_parts: List[str] = []
        dedup_warn = False
        for sk, lbl in (("addresses_address", "addr"), ("places_place", "places"), ("transit_stop", "stops")):
            if sk in exported_map:
                row = self.conn.execute(
                    f"SELECT COUNT(*), COUNT(*) FILTER (WHERE len(siblings_ids) > 0), COALESCE(SUM(len(siblings_ids)), 0) "
                    f"FROM read_parquet('{exported_map[sk].as_posix()}')"
                ).fetchone() or (0, 0, 0)
                surv, clus, sibs = int(row[0]), int(row[1]), int(row[2])
                dedup_clusters += clus
                dedup_siblings += sibs
                dedup_parts.append(f"{lbl}={sibs:,}")
                if surv > 100 and sibs > surv:
                    dedup_warn = True
        detail_s = f" ({', '.join(dedup_parts)})" if dedup_parts else ""
        probes.append((
            "PROBE_ANTI_STACKING_DEDUP",
            f"clusters={dedup_clusters:,}, merged_siblings={dedup_siblings:,}{detail_s}",
            "WARN" if dedup_warn else "OK",
        ))

        if "buildings_building" in exported_map:
            b_row = self.conn.execute(
                f"SELECT COUNT(DISTINCT entity_id), COUNT(DISTINCT entity_id) FILTER (WHERE misc.subtype IS NULL) "
                f"FROM read_parquet('{exported_map['buildings_building'].as_posix()}')"
            ).fetchone() or (0, 0)
            tot_b, null_b = int(b_row[0]), int(b_row[1])
            pct_n = round((null_b * 100.0) / tot_b, 2) if tot_b > 0 else 0.0
            probes.append(("PROBE_BUILDINGS_NULL_SUBTYPE", f"{null_b:,}/{tot_b:,} ({pct_n:.2f}% <NULL> kept)", "OK"))
        else:
            probes.append(("PROBE_BUILDINGS_NULL_SUBTYPE", "0 (buildings_building not exported)", "SKIPPED"))
        return probes

    def _build_rescue_and_brands_sections(
        self: Any, out_dir: Path, exported_map: Dict[str, Path], rg_size: int
    ) -> List[str]:
        rescue_pq = out_dir / "reports" / "audit_filter_low_conf_and_brands_rescue.parquet"
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_audit_filter_rescue ("
            "section VARCHAR, item_key VARCHAR, sub_key VARCHAR, cnt_primary BIGINT, "
            "cnt_secondary BIGINT, cnt_rejected BIGINT, details VARCHAR)"
        )
        if "places_place" not in exported_map:
            self.conn.execute(
                f"COPY tmp_audit_filter_rescue TO '{rescue_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
            )
            return []

        self.load_cfg_csv_to_temp_table(
            "build_daas_index_res12.brands_affluence_cfg_csv", "tmp_cfg_brands_rescue"
        )

        pq12_s = f"read_parquet('{exported_map['places_place'].as_posix()}')"
        try:
            dep_dir = resolve_dependencies(self.config, out_dir.parent, "filter_entity_store").get("build_entity_clipped_store")
        except (KeyError, TypeError):
            dep_dir = None
        cand_p11 = (dep_dir or get_stage_run_dir(self.config, out_dir.parent, "build_entity_clipped_store")) / "places_place.parquet"
        last_src = self._last_places_source_expr
        up_src = (
            f"read_parquet('{cand_p11.as_posix()}')" if cand_p11.exists()
            else (str(last_src) if (last_src and self.get_relation_columns(str(last_src))) else pq12_s)
        )
        u_cols = self.get_relation_columns(up_src)
        u_id = self.resolve_entity_id_expr(up_src, cols=u_cols)
        res_um = self.conn.execute(f"DESCRIBE SELECT misc FROM {up_src}").fetchone() if "misc" in u_cols else None
        um_keys = set(get_top_level_struct_keys(str(res_um[1]))) if res_um else set()
        lbl_parts = [f'NULLIF(TRIM(CAST(misc."{k}" AS VARCHAR)), \'\')' for k in ("brand", "name_fr", "name_nl", "name") if k in um_keys]
        lbl_e = f"COALESCE({', '.join(lbl_parts)}, '<UNNAMED>')" if lbl_parts else "'<UNNAMED>'::VARCHAR"
        clean_e = f"LOWER(COALESCE({', '.join(lbl_parts)}, ''))" if lbl_parts else "''::VARCHAR"
        br_e = '(NULLIF(TRIM(CAST(misc."brand" AS VARCHAR)), \'\') IS NOT NULL)' if "brand" in um_keys else "FALSE"
        conf_e = "TRY_CAST(misc.confidence AS DOUBLE)" if "confidence" in um_keys else "1.0::DOUBLE"
        bc_e = "NULLIF(TRIM(CAST(misc.basic_category AS VARCHAR)), '')" if "basic_category" in um_keys else "NULL::VARCHAR"
        cat_e = "NULLIF(TRIM(CAST(misc.category AS VARCHAR)), '')" if "category" in um_keys else "NULL::VARCHAR"
        has_nm_e = "COALESCE(has_name, FALSE)" if "has_name" in u_cols else "FALSE"

        low_cats = [c.strip() for c in self.get_filter_cfg()["places_place"]["low_conf_categories_pipe"].split("|") if c.strip() and c.strip() != "NONE"]
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_up_places_audit AS "
            f"SELECT {u_id} AS eid, BOOL_OR({has_nm_e}) AS h_nm, FIRST({lbl_e}) AS nm, FIRST({clean_e}) AS cl, "
            f"BOOL_OR({br_e}) AS h_br, MAX({conf_e}) AS cf, FIRST({bc_e}) AS bc, FIRST({cat_e}) AS cat "
            f"FROM {up_src} GROUP BY 1"
        )
        for lc in low_cats:
            q_lc = (
                f"WITH base AS (SELECT eid, nm, cf FROM tmp_up_places_audit WHERE bc = '{lc}' OR cat = '{lc}') "
                f"INSERT INTO tmp_audit_filter_rescue SELECT 'AUDIT_LOW_CONFIDENCE_RESCUE_050_070', '{lc}', '0.50_0.70', "
                f"COUNT(*) FILTER (WHERE cf >= 0.70 OR cf IS NULL), COUNT(*) FILTER (WHERE cf >= 0.50 AND cf < 0.70), "
                f"COUNT(*) FILTER (WHERE cf < 0.50), COALESCE((SELECT string_agg(nm, ' | ') FROM "
                f"(SELECT nm FROM base WHERE cf >= 0.50 AND cf < 0.70 ORDER BY cf DESC, nm ASC LIMIT 3)), '-') FROM base"
            )
            self.conn.execute(q_lc)

        wb_re = r"'(^|[^a-z0-9à-ÿ])' || regexp_replace(b.pat, '([.+*?^$()\[\]{}|\\])', '\\\1', 'g') || '($|[^a-z0-9à-ÿ])'"
        q_nc = (
            f"WITH act_b AS (SELECT LOWER(TRIM(brand_pattern)) AS pat, TRY_CAST(affluence_score AS DOUBLE) AS sc, "
            f"TRIM(fallback_basic_category) AS fb_bc, TRIM(fallback_category) AS fb_cat, "
            f"(LOWER(TRIM(COALESCE(requires_brand_or_exact, 'false'))) = 'true') AS req_exact FROM tmp_cfg_brands_rescue "
            f"WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(brand_pattern) != '<DEFAULT_NEUTRAL>' AND TRIM(fallback_basic_category) NOT IN ('', 'NONE')), "
            f"n_ent AS (SELECT eid, h_nm, nm, cl, h_br, cf FROM tmp_up_places_audit WHERE bc IS NULL), "
            f"m_ent AS (SELECT e.*, FIRST(b.fb_bc ORDER BY length(b.pat) DESC, b.sc DESC) AS fb_bc, "
            f"FIRST(b.fb_cat ORDER BY length(b.pat) DESC, b.sc DESC) AS fb_cat FROM n_ent e LEFT JOIN act_b b "
            f"ON e.h_nm AND e.cl != '' AND contains(e.cl, b.pat) AND regexp_matches(e.cl, {wb_re}) AND (NOT b.req_exact OR e.h_br OR e.cl = b.pat) GROUP BY ALL) "
            f"INSERT INTO tmp_audit_filter_rescue SELECT 'AUDIT_NULL_CATEGORY_NAMED_RESCUE', "
            f"COALESCE(fb_bc, CASE WHEN h_nm THEN '<UNMATCHED_NAMED_REJECTED>' ELSE '<ANONYMOUS_NULL_CAT_REJECTED>' END), "
            f"COALESCE(fb_cat, '<REJECTED>'), COUNT(*) FILTER (WHERE fb_bc IS NOT NULL), "
            f"COUNT(*) FILTER (WHERE fb_bc IS NOT NULL AND (cf >= 0.50 OR cf IS NULL)), COUNT(*) FILTER (WHERE fb_bc IS NULL OR cf < 0.50), "
            f"COALESCE(string_agg(DISTINCT nm, ' | ' ORDER BY nm ASC) FILTER (WHERE nm != '<UNNAMED>'), '-')[:90] FROM m_ent GROUP BY 2, 3"
        )
        self.conn.execute(q_nc)

        p12_cols = self.get_relation_columns(pq12_s)
        res_p12 = self.conn.execute(f"DESCRIBE SELECT misc FROM {pq12_s}").fetchone() if "misc" in p12_cols else None
        p12_keys = set(get_top_level_struct_keys(str(res_p12[1]))) if res_p12 else set()
        p12_lbls = [f'NULLIF(TRIM(CAST(p.misc."{k}" AS VARCHAR)), \'\')' for k in ("brand", "name_fr", "name_nl", "name") if k in p12_keys]
        p12_cl = f"LOWER(COALESCE({', '.join(p12_lbls)}, ''))" if p12_lbls else "''::VARCHAR"
        p12_br = '(NULLIF(TRIM(CAST(p.misc."brand" AS VARCHAR)), \'\') IS NOT NULL)' if "brand" in p12_keys else "FALSE"
        q_br = (
            f"WITH act_b AS (SELECT LOWER(TRIM(brand_pattern)) AS pat, TRIM(affluence_tier) AS tier, "
            f"TRIM(fallback_basic_category) AS fb_bc, (LOWER(TRIM(COALESCE(requires_brand_or_exact, 'false'))) = 'true') AS req_exact FROM tmp_cfg_brands_rescue "
            f"WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(brand_pattern) != '<DEFAULT_NEUTRAL>'), "
            f"p12 AS (SELECT entity_id, FIRST({p12_cl}) AS cl, BOOL_OR({p12_br}) AS h_br FROM {pq12_s} p GROUP BY 1) "
            f"INSERT INTO tmp_audit_filter_rescue SELECT 'PROBE_BRANDS_SURVIVAL_STAGE12', b.pat, b.tier, "
            f"COUNT(DISTINCT p.entity_id), 0, 0, b.fb_bc FROM act_b b JOIN p12 p ON p.cl != '' "
            f"AND contains(p.cl, b.pat) AND regexp_matches(p.cl, {wb_re}) AND (NOT b.req_exact OR p.h_br OR p.cl = b.pat) "
            f"GROUP BY 2, 3, 7 HAVING COUNT(DISTINCT p.entity_id) > 0"
        )
        self.conn.execute(q_br)

        self.conn.execute(
            f"COPY (SELECT * FROM tmp_audit_filter_rescue ORDER BY section, cnt_primary DESC, cnt_secondary DESC, item_key) "
            f"TO '{rescue_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        r_low: List[Tuple[str, ...]] = [
            (str(r[1]), f"{int(r[3]):,}", f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]))
            for r in self.conn.execute("SELECT * FROM tmp_audit_filter_rescue WHERE section = 'AUDIT_LOW_CONFIDENCE_RESCUE_050_070' ORDER BY cnt_secondary DESC, cnt_primary DESC, item_key").fetchall()
        ]
        r_null: List[Tuple[str, ...]] = [
            (str(r[1]), str(r[2]), f"{int(r[3]):,}", f"{int(r[4]):,}", f"{int(r[5]):,}", str(r[6]))
            for r in self.conn.execute("SELECT * FROM tmp_audit_filter_rescue WHERE section = 'AUDIT_NULL_CATEGORY_NAMED_RESCUE' ORDER BY cnt_primary DESC, cnt_rejected DESC, item_key").fetchall()
        ]
        r_br: List[Tuple[str, ...]] = [
            (str(r[1]), str(r[2]), str(r[6]), f"{int(r[3]):,}")
            for r in self.conn.execute("SELECT * FROM tmp_audit_filter_rescue WHERE section = 'PROBE_BRANDS_SURVIVAL_STAGE12' ORDER BY cnt_primary DESC, item_key").fetchall()
        ]
        return [
            "--- TABLE 3: AUDIT_LOW_CONFIDENCE_RESCUE_050_070 (PARAMEDICAL, MEDICAL & CHILDCARE) ---",
            format_ascii_table(("Category", "Kept (>=0.70)", "Rescued [0.50,0.70)", "Rejected (<0.50)", "Top-3 Rescued Samples"), r_low or [("-", "0", "0", "0", "-")]),
            "",
            "--- TABLE 4: AUDIT_NULL_CATEGORY_NAMED_RESCUE (BRANDS & LEXICAL FALLBACK) ---",
            format_ascii_table(("Fallback Basic Category", "Fallback Category", "Matched Named", "Survived Stage 12", "Rejected", "Sample Names"), r_null or [("-", "-", "0", "0", "0", "-")]),
            "",
            "--- TABLE 5: PROBE_BRANDS_SURVIVAL_STAGE12 (ACTIVE BRANDS_AFFLUENCE_CFG.CSV) ---",
            format_ascii_table(("Brand Pattern", "Affluence Tier", "Fallback Basic Category", "Surviving Stage 12 Entities"), r_br or [("-", "-", "-", "0")]),
            "",
        ]

    def generate_filter_2d_audit_report(
        self: Any, out_dir: Path, exported_files: List[Path]
    ) -> Tuple[Path, Path]:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        mat_pq = reports_dir / "audit_filter_2d_cross_matrix.parquet"
        report_txt = reports_dir / "01_report_2d_dim1_dim2_cross_matrix.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])
        cfg_rows = self.get_filter_cfg()

        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_filter_2d_cross_matrix ("
            "schema_key VARCHAR, dim1_val VARCHAR, dim2_val VARCHAR, fragments_cnt BIGINT, "
            "distinct_entities BIGINT, unpacked_with_siblings BIGINT, pct_entities DOUBLE, cum_pct DOUBLE)"
        )
        sql_tpl = _FILTER_AUDIT_SQL.read_text(encoding="utf-8")
        exported_map = {p.stem: p for p in exported_files if p.exists()}
        for sk, pq_path in sorted(exported_map.items()):
            if sk not in cfg_rows:
                raise KeyError(f"[GLOBAL-ARC-25] Schema '{sk}' missing from filter_entity_store_cfg.csv")
            d1_raw, d2_raw = cfg_rows[sk]["filter_in_dim1"] or "NULL", cfg_rows[sk]["preserve_dim2"] or "NULL"
            pq_s = pq_path.as_posix()
            res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM read_parquet('{pq_s}')").fetchone()
            m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
            d1_e = d1_raw if (d1_raw.startswith("misc.") and d1_raw[5:] in m_keys) else "NULL"
            d2_e = d2_raw if (d2_raw.startswith("misc.") and d2_raw[5:] in m_keys) else "NULL"
            self.conn.execute(
                self.render_sql(sql_tpl, pq_str=pq_s, schema_key=sk, dim1_expr=d1_e, dim2_expr=d2_e)
            )

        self.conn.execute(
            f"COPY (SELECT * FROM tmp_filter_2d_cross_matrix ORDER BY schema_key, distinct_entities DESC, dim1_val, dim2_val) "
            f"TO '{mat_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        rows = self.conn.execute(f"SELECT * FROM read_parquet('{mat_pq.as_posix()}')").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), f"{int(r[3]):,}", f"{int(r[4]):,}", f"{int(r[5]):,}", f"{float(r[6]):.2f}%", f"{float(r[7]):.2f}%")
            for r in rows
        ]
        t1_str = format_ascii_table(
            ("Schema Key", "Dim 1 (Filter)", "Dim 2 (Preserve)", "Fragments", "Entities", "Unpacked (+Sibs)", "Entities %", "Cum %"),
            t1_rows or [("-", "<NULL>", "<NULL>", "0", "0", "0", "0.00%", "0.00%")],
        )
        probes = self._compute_filter_probes(exported_map)
        extra_lines = self._build_rescue_and_brands_sections(out_dir, exported_map, rg_size)
        r_bal = self.conn.execute(
            "SELECT COALESCE(SUM(cnt_secondary) FILTER (WHERE section = 'AUDIT_LOW_CONFIDENCE_RESCUE_050_070'), 0), "
            "COALESCE(SUM(cnt_primary) FILTER (WHERE section = 'AUDIT_NULL_CATEGORY_NAMED_RESCUE'), 0), "
            "COALESCE(SUM(cnt_secondary) FILTER (WHERE section = 'AUDIT_NULL_CATEGORY_NAMED_RESCUE'), 0), "
            "COALESCE(SUM(cnt_rejected) FILTER (WHERE section = 'AUDIT_NULL_CATEGORY_NAMED_RESCUE'), 0) "
            "FROM tmp_audit_filter_rescue"
        ).fetchone() or (0, 0, 0, 0)
        probes.append((
            "PROBE_LEXICAL_RESCUE_BALANCE",
            f"low_conf_rescued={int(r_bal[0]):,} | null_cat_matched={int(r_bal[1]):,} | null_cat_survived={int(r_bal[2]):,} | null_cat_rejected={int(r_bal[3]):,}",
            "OK",
        ))
        t2_str = format_ascii_table(("Probe Name", "Diagnostic Metric", "Status"), probes)
        report_txt.write_text(
            "\n".join([
                "=" * 115, "REPORT 01 — 2D SEMANTIC CROSS-MATRIX (DIM1 x DIM2) & ANTI-STACKING AUDIT", "=" * 115,
                "", "--- TABLE 1: 2D (DIM1 x DIM2) DISTRIBUTION PER ACTIVE SCHEMA ---", t1_str,
                "", "--- TABLE 2: ANTI-STACKING DEDUPLICATION & NULL SUBTYPE PROBES ---", t2_str, "",
                *extra_lines,
            ]),
            encoding="utf-8",
        )
        return mat_pq, report_txt
