# core/mixins/base_processor/mixin_empty_contract.py

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys


class EmptyContractMixin:
    """
    [GLOBAL-ARC-14], [GLOBAL-ARC-31] & [GLOBAL-ARC-37] Creates a 0-row VIEW or TABLE strictly typed to SSOT.
    """
    conn: duckdb.DuckDBPyConnection

    def create_empty_contract_relation(
        self,
        output_name: str,
        contract: Dict[str, str],
        is_view: bool = True,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None,
    ) -> None:
        active_conn = target_conn if target_conn is not None else self.conn
        empty_cols = [
            f"NULL::{dtype} AS {col}"
            if dtype.startswith("GEOMETRY(")
            else (
                f"NULL::GEOMETRY AS {col}"
                if "GEOMETRY" in dtype
                else (
                    f"MAP([], [])::{dtype} AS {col}"
                    if dtype.startswith("MAP")
                    else (
                        f"[]::{dtype} AS {col}"
                        if dtype.endswith("[]")
                        else f"NULL::{dtype} AS {col}"
                    )
                )
            )
            for col, dtype in contract.items()
        ]
        rel_kw = "VIEW" if is_view else "TABLE"
        active_conn.execute(
            f"CREATE {rel_kw} {output_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0"
        )

    def ensure_relation_or_empty(
        self: Any,
        expr: Optional[str],
        empty_name: str,
        contract: Dict[str, str],
        is_view: bool = True,
    ) -> str:
        """[GLOBAL-ARC-14] & [GLOBAL-ARC-31] Returns expr if populated with columns, else creates an empty SSOT relation."""
        if expr and self.get_relation_columns(expr):
            return expr
        self.create_empty_contract_relation(empty_name, contract, is_view=is_view)
        return empty_name

    @staticmethod
    def register_street_lexical_macro(
        target_conn: duckdb.DuckDBPyConnection, config: Dict[str, Any], stage_id: str
    ) -> Dict[str, str]:
        """[REG-SUPER-01], [GLOBAL-ARC-25] & [GLOBAL-ARC-31] Loads street_lexical_rules_cfg.csv and compiles norm_lex(s)."""
        raw_path = str(config[f"{stage_id}.street_lexical_rules_cfg_csv"]).strip()
        active_countries: Set[str] = {str(c).strip() for c in config["global.active_countries"] if str(c).strip()}
        if not active_countries:
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Empty global.active_countries.")
        csv_path = Path(raw_path)
        if not csv_path.exists():
            fallback_path = Path("config/csv") / csv_path.name
            if not fallback_path.exists():
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-25] CSV configuration file missing for '{stage_id}.street_lexical_rules_cfg_csv': '{csv_path.as_posix()}'."
                )
            csv_path = fallback_path
        target_conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_cfg_street_lexical_rules AS "
            f"SELECT * FROM read_csv_auto('{csv_path.as_posix()}', comment='#', header=true, all_varchar=true)"
        )
        cur = target_conn.execute("SELECT * FROM tmp_cfg_street_lexical_rules")
        col_names = [str(desc[0]) for desc in (cur.description or [])]
        seen_pks: Set[str] = set()
        active_rows: List[Dict[str, str]] = []
        for row_idx, row in enumerate(cur.fetchall(), start=1):
            rec: Dict[str, str] = {}
            for i in range(len(col_names)):
                val = str(row[i]).strip() if row[i] is not None else ""
                if not val:
                    raise ValueError(f"[GLOBAL-ARC-25] Empty/NULL cell in '{csv_path.name}' at row {row_idx}, column '{col_names[i]}'.")
                rec[col_names[i]] = val
            rid, c_iso, lz = rec["rule_id"], rec["country_iso2"], rec["language_zone"]
            if rid in seen_pks:
                raise ValueError(f"[GLOBAL-ARC-25] Duplicate primary key '{rid}' in '{csv_path.name}' at row {row_idx}.")
            seen_pks.add(rid)
            if not re.fullmatch(r"\*|[A-Z]{2}", c_iso):
                raise ValueError(f"[GLOBAL-ARC-25] Invalid country_iso2 '{c_iso}' in '{csv_path.name}' at row {row_idx}.")
            if lz not in {"*", "FR", "NL", "DE", "FR_NL", "FR_DE_LB"}:
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid language_zone '{lz}' in '{csv_path.name}' at row {row_idx}.")
            if c_iso in active_countries and rec["enabled"].lower() == "true":
                active_rows.append(rec)
        active_rows.sort(key=lambda r: (int(r["priority"]), r["rule_id"]))
        base_s = "strip_accents(REPLACE(LOWER(COALESCE(s, '')), 'ß', 'ss'))"
        prefixes = [r["token_or_regex"].lower() for r in active_rows if r["rule_kind"] == "PREFIX"]
        suffixes = [r["token_or_regex"].lower() for r in active_rows if r["rule_kind"] == "SUFFIX"]
        stopwords = [r["token_or_regex"].lower() for r in active_rows if r["rule_kind"] == "STOPWORD"]
        pref_re = "^(" + "|".join(sorted(prefixes, key=len, reverse=True)) + ")\\b\\s*" if prefixes else "^$"
        suff_re = "\\s*(" + "|".join(sorted(suffixes, key=len, reverse=True)) + ")\\b$" if suffixes else "^$"
        stop_re = "\\b(" + "|".join(sorted(stopwords, key=len, reverse=True)) + ")\\b" if stopwords else "^$"
        target_conn.execute(
            f"CREATE OR REPLACE MACRO norm_lex(s) AS (TRIM(regexp_replace(regexp_replace(TRIM(regexp_replace(regexp_replace("
            f"{base_s}, '{stop_re}', ' ', 'g'), '[^a-z0-9]+', ' ', 'g')), '{pref_re}', ''), '{suff_re}', '')));"
        )
        lang_match = {"FR": {"*", "FR"}, "NL": {"*", "NL"}, "DE": {"*", "DE"}, "FR_NL": {"*", "FR", "NL", "FR_NL"}, "FR_DE_LB": {"*", "FR", "DE", "FR_DE_LB"}}
        lang_whens: List[str] = []
        for z_key, z_set in lang_match.items():
            zp = [r["token_or_regex"].lower() for r in active_rows if r["rule_kind"] == "PREFIX" and r["language_zone"] in z_set]
            zs = [r["token_or_regex"].lower() for r in active_rows if r["rule_kind"] == "SUFFIX" and r["language_zone"] in z_set]
            zw = [r["token_or_regex"].lower() for r in active_rows if r["rule_kind"] == "STOPWORD" and r["language_zone"] in z_set]
            zp_re = "^(" + "|".join(sorted(zp, key=len, reverse=True)) + ")\\b\\s*" if zp else "^$"
            zs_re = "\\s*(" + "|".join(sorted(zs, key=len, reverse=True)) + ")\\b$" if zs else "^$"
            zw_re = "\\b(" + "|".join(sorted(zw, key=len, reverse=True)) + ")\\b" if zw else "^$"
            lang_whens.append(f"WHEN '{z_key}' THEN TRIM(regexp_replace(regexp_replace(TRIM(regexp_replace(regexp_replace({base_s}, '{zw_re}', ' ', 'g'), '[^a-z0-9]+', ' ', 'g')), '{zp_re}', ''), '{zs_re}', ''))")
        target_conn.execute(f"CREATE OR REPLACE MACRO norm_lex_by_lang(s, language_zone) AS (CASE UPPER(TRIM(COALESCE(language_zone, ''))) {' '.join(lang_whens)} ELSE norm_lex(s) END);")
        lex_meta: Dict[str, str] = {}
        for kind, out_k in (("POSTCODE_CLEAN_RE", "postcode_clean_re"), ("HOUSE_NUM_STRIP_RE", "house_num_strip_re"), ("HOUSE_NUM_EXTRACT_RE", "house_num_extract_re"), ("BILINGUAL_SPLIT_SEP", "bilingual_split_sep")):
            for r in active_rows:
                if r["rule_kind"] == kind:
                    lex_meta[out_k] = r["token_or_regex"]
                    break
        bi_sep = (lex_meta["bilingual_split_sep"] if "bilingual_split_sep" in lex_meta else r"\s+-\s+").replace("'", "''")
        target_conn.execute(f"CREATE OR REPLACE MACRO split_bilingual_by_lang(s, language_zone, part_idx) AS (CASE WHEN UPPER(TRIM(COALESCE(language_zone, ''))) = 'FR_NL' AND regexp_matches(COALESCE(s, ''), '{bi_sep}') THEN NULLIF(TRIM(regexp_split_to_array(s, '{bi_sep}')[part_idx]), '') ELSE NULLIF(TRIM(s), '') END);")
        missing = [k for k in ("postcode_clean_re", "house_num_strip_re", "house_num_extract_re") if k not in lex_meta]
        if missing:
            raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Missing required regex rule(s) in '{csv_path.name}': {missing}.")
        return lex_meta

    def prepare_2d_polygon_target_sources(
        self: Any,
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        magnet_features_expr: Optional[str],
        cfg_table_name: str,
        include_terminals: bool = False,
    ) -> int:
        """[REG-VAL-05] & [GLOBAL-ARC-31] Prepares tmp_2d_master_polys, tmp_2d_addresses, and tmp_2d_segments in {metric_crs}."""
        bld_src = (
            ent_bld_expr
            if (ent_bld_expr and self.get_relation_columns(ent_bld_expr))
            else (flt_tables["buildings_building"] if "buildings_building" in flt_tables else "")
        )
        lu_src = flt_tables["base_land_use"] if "base_land_use" in flt_tables else ""
        addr_src = flt_tables["addresses_address"] if "addresses_address" in flt_tables else ""
        seg_src = flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else ""

        geom_unions: List[str] = []
        for role_lbl, pfx, src_expr in (("BUILDING", "bld_", bld_src), ("LAND_USE", "lu_", lu_src)):
            cols = self.get_relation_columns(src_expr) if src_expr else []
            if not cols or "geometry" not in cols:
                continue
            id_e = self.resolve_entity_id_expr(src_expr, cols=cols)
            res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {src_expr}").fetchone() if "misc" in cols else None
            m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
            sub_e = "COALESCE(NULLIF(TRIM(CAST(misc.subtype AS VARCHAR)), ''), 'unclassified')" if "subtype" in m_keys else "'unclassified'::VARCHAR"
            cls_e = "COALESCE(NULLIF(TRIM(CAST(misc.class AS VARCHAR)), ''), 'unclassified')" if "class" in m_keys else "'unclassified'::VARCHAR"
            nm_e = "COALESCE(NULLIF(TRIM(CAST(misc.name_fr AS VARCHAR)), ''), NULLIF(TRIM(CAST(misc.name AS VARCHAR)), ''))" if "name_fr" in m_keys else ("NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')" if "name" in m_keys else "NULL::VARCHAR")
            geom_unions.append(
                f"SELECT {id_e}::VARCHAR AS entity_id, '{role_lbl}'::VARCHAR AS entity_role, "
                f"FIRST({sub_e} ORDER BY id ASC) AS raw_pcat, FIRST({cls_e} ORDER BY id ASC) AS raw_scat, "
                f"LOWER(REGEXP_REPLACE('{pfx}' || FIRST({sub_e} ORDER BY id ASC) || '__' || FIRST({cls_e} ORDER BY id ASC), '[^a-zA-Z0-9_]+', '_', 'g'))::VARCHAR AS raw_slug, "
                f"FIRST({nm_e} ORDER BY id ASC) AS raw_label, ST_Multi(ST_Union_Agg(geometry))::GEOMETRY('{self.metric_crs}') AS poly_geom "
                f"FROM {src_expr} WHERE geometry IS NOT NULL GROUP BY 1"
            )
        if not geom_unions:
            return 0
        self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_2d_raw_geoms AS " + " UNION ALL ".join(geom_unions))

        has_feat = bool(magnet_features_expr and self.get_relation_columns(magnet_features_expr))
        feat_cte = (
            f"SELECT entity_id, FIRST(entity_role ORDER BY entity_role ASC, tuple_slug ASC, primary_cat ASC, secondary_cat ASC, COALESCE(name_fr, name_nl, '') ASC) AS entity_role, FIRST(primary_cat ORDER BY entity_role ASC, tuple_slug ASC, primary_cat ASC, secondary_cat ASC, COALESCE(name_fr, name_nl, '') ASC) AS primary_cat, "
            f"FIRST(secondary_cat ORDER BY entity_role ASC, tuple_slug ASC, primary_cat ASC, secondary_cat ASC, COALESCE(name_fr, name_nl, '') ASC) AS secondary_cat, FIRST(tuple_slug ORDER BY entity_role ASC, tuple_slug ASC, primary_cat ASC, secondary_cat ASC, COALESCE(name_fr, name_nl, '') ASC) AS tuple_slug, "
            f"FIRST(COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), '')) ORDER BY entity_role ASC, tuple_slug ASC, primary_cat ASC, secondary_cat ASC, COALESCE(name_fr, name_nl, '') ASC) AS feat_label "
            f"FROM {magnet_features_expr} WHERE entity_role IN ('BUILDING', 'LAND_USE') GROUP BY 1"
            if has_feat
            else "SELECT ''::VARCHAR AS entity_id, ''::VARCHAR AS entity_role, ''::VARCHAR AS primary_cat, ''::VARCHAR AS secondary_cat, ''::VARCHAR AS tuple_slug, NULL::VARCHAR AS feat_label WHERE 1=0"
        )
        tier_re = re.compile(
            r"^(\d+)-(\d+):(\d+)@(\d+)\|(\d+)-(\d+):(\d+)@(\d+)\|(\d+)\+:(\d+|ALL)@(\d+)$"
        )
        tier_rows = self.conn.execute(
            f"SELECT TRIM(tuple_slug), TRIM(s1_facade_tiers), TRIM(sn_perim_tiers) FROM {cfg_table_name} "
            f"WHERE UPPER(TRIM(geom_family)) = '2D_POLY' AND LOWER(TRIM(enabled)) = 'true' "
            f"AND TRIM(routing_stratum) = 'STRATUM_0_DISCRETE_POLE'"
        ).fetchall()
        for t_slug, raw_s1, raw_sn in tier_rows:
            for col_lbl, raw_val in (("s1_facade_tiers", str(raw_s1)), ("sn_perim_tiers", str(raw_sn))):
                m_tier = tier_re.match(raw_val)
                if (
                    not m_tier
                    or int(m_tier.group(1)) > int(m_tier.group(2))
                    or int(m_tier.group(5)) > int(m_tier.group(6))
                    or int(m_tier.group(9)) <= int(m_tier.group(6))
                ):
                    raise ValueError(
                        f"[REG-VAL-05] [GLOBAL-ARC-25] Invalid {col_lbl} format for 2D_POLY tuple '{t_slug}': '{raw_val}'."
                    )

        s1_proj = (
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.s1_facade_tiers), '|', 1), ':', 1), '-', 1) AS SMALLINT) AS s1_r1_lo, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.s1_facade_tiers), '|', 1), ':', 1), '-', 2) AS SMALLINT) AS s1_r1_hi, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.s1_facade_tiers), '|', 1), ':', 2), '@', 1) AS SMALLINT) AS s1_r1_k, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.s1_facade_tiers), '|', 2), ':', 1), '-', 1) AS SMALLINT) AS s1_r2_lo, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.s1_facade_tiers), '|', 2), ':', 1), '-', 2) AS SMALLINT) AS s1_r2_hi, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.s1_facade_tiers), '|', 2), ':', 2), '@', 1) AS SMALLINT) AS s1_r2_k, "
            "CAST(REPLACE(SPLIT_PART(SPLIT_PART(TRIM(cfg.s1_facade_tiers), '|', 3), ':', 1), '+', '') AS SMALLINT) AS s1_r3_lo, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.s1_facade_tiers), '|', 3), ':', 2), '@', 1) AS SMALLINT) AS s1_r3_k"
        )
        sn_proj = (
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.sn_perim_tiers), '|', 1), ':', 1), '-', 1) AS SMALLINT) AS sn_r1_lo, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.sn_perim_tiers), '|', 1), ':', 1), '-', 2) AS SMALLINT) AS sn_r1_hi, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.sn_perim_tiers), '|', 1), ':', 2), '@', 1) AS SMALLINT) AS sn_r1_k, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.sn_perim_tiers), '|', 2), ':', 1), '-', 1) AS SMALLINT) AS sn_r2_lo, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.sn_perim_tiers), '|', 2), ':', 1), '-', 2) AS SMALLINT) AS sn_r2_hi, "
            "CAST(SPLIT_PART(SPLIT_PART(SPLIT_PART(TRIM(cfg.sn_perim_tiers), '|', 2), ':', 2), '@', 1) AS SMALLINT) AS sn_r2_k, "
            "CAST(REPLACE(SPLIT_PART(SPLIT_PART(TRIM(cfg.sn_perim_tiers), '|', 3), ':', 1), '+', '') AS SMALLINT) AS sn_r3_lo"
        )
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE tmp_2d_master_polys AS WITH feat_meta AS ({feat_cte}), merged AS ("
            f"SELECT g.entity_id, COALESCE(NULLIF(f.entity_role, ''), g.entity_role) AS entity_role, "
            f"COALESCE(NULLIF(f.primary_cat, ''), g.raw_pcat) AS primary_cat, COALESCE(NULLIF(f.secondary_cat, ''), g.raw_scat) AS secondary_cat, "
            f"COALESCE(NULLIF(f.tuple_slug, ''), g.raw_slug) AS tuple_slug, "
            f"COALESCE(f.feat_label, g.raw_label, COALESCE(NULLIF(f.tuple_slug, ''), g.raw_slug))::VARCHAR AS label, g.poly_geom "
            f"FROM tmp_2d_raw_geoms g LEFT JOIN feat_meta f ON g.entity_id = f.entity_id) "
            f"SELECT m.entity_id, m.entity_role, m.primary_cat, m.secondary_cat, m.tuple_slug, m.label, "
            f"TRIM(cfg.entry_strategy)::VARCHAR AS entry_strategy, CAST(TRIM(cfg.area_overflow_m2) AS DOUBLE)::DOUBLE AS area_overflow_m2, "
            f"CAST(TRIM(cfg.overflow_target_res) AS SMALLINT)::SMALLINT AS overflow_target_res, {s1_proj}, {sn_proj}, "
            f"TRIM(cfg.walk_s_m)::VARCHAR AS walk_s_m, TRIM(cfg.bike_s_m)::VARCHAR AS bike_s_m, TRIM(cfg.tc_s_m)::VARCHAR AS tc_s_m, TRIM(cfg.auto_s_m)::VARCHAR AS auto_s_m, "
            f"m.poly_geom, ST_Boundary(ST_SimplifyPreserveTopology(m.poly_geom, 0.5)) AS bnd_geom, ROUND(ST_Area(m.poly_geom), 2)::DOUBLE AS area_m2, "
            f"ST_XMin(m.poly_geom) AS xmin, ST_XMax(m.poly_geom) AS xmax, ST_YMin(m.poly_geom) AS ymin, ST_YMax(m.poly_geom) AS ymax "
            f"FROM merged m JOIN {cfg_table_name} cfg ON m.tuple_slug = TRIM(cfg.tuple_slug) "
            f"WHERE UPPER(TRIM(cfg.geom_family)) = '2D_POLY' AND LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) = 'STRATUM_0_DISCRETE_POLE' AND m.poly_geom IS NOT NULL AND ST_IsEmpty(m.poly_geom) = FALSE"
        )
        if include_terminals:
            if has_feat:
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW tmp_2d_terminal_r11 AS "
                    f"SELECT DISTINCT f.h3_res11::BIGINT AS h3_res11, TRUE AS has_terminal_node "
                    f"FROM {magnet_features_expr} f "
                    f"JOIN (SELECT DISTINCT LOWER(TRIM(secondary_cat)) AS sec_cat FROM {cfg_table_name} "
                    f"WHERE LOWER(TRIM(is_2d_terminal_node)) = 'true') tn ON LOWER(COALESCE(f.secondary_cat, '')) = tn.sec_cat "
                    f"WHERE f.h3_res11 > 0"
                )
            else:
                self.conn.execute(
                    "CREATE OR REPLACE TEMP VIEW tmp_2d_terminal_r11 AS SELECT 0::BIGINT AS h3_res11, FALSE AS has_terminal_node WHERE 1=0"
                )

        a_cols = self.get_relation_columns(addr_src) if addr_src else []
        if a_cols and "geometry" in a_cols:
            a_id_e = self.resolve_entity_id_expr(addr_src, cols=a_cols)
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_2d_addresses AS "
                f"SELECT {a_id_e}::VARCHAR AS addr_id, ST_Centroid(geometry) AS pt_3812, "
                f"ST_X(ST_Centroid(geometry)) AS ax, ST_Y(ST_Centroid(geometry)) AS ay, "
                f"CAST(FLOOR(ST_X(ST_Centroid(geometry)) / 250.0) AS BIGINT) AS gx, "
                f"CAST(FLOOR(ST_Y(ST_Centroid(geometry)) / 250.0) AS BIGINT) AS gy "
                f"FROM {addr_src} WHERE geometry IS NOT NULL"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP VIEW tmp_2d_addresses AS "
                f"SELECT ''::VARCHAR AS addr_id, NULL::GEOMETRY('{self.metric_crs}') AS pt_3812, 0.0::DOUBLE AS ax, 0.0::DOUBLE AS ay, 0::BIGINT AS gx, 0::BIGINT AS gy WHERE 1=0"
            )

        s_cols = self.get_relation_columns(seg_src) if seg_src else []
        if s_cols and "geometry" in s_cols:
            s_id_e = self.resolve_entity_id_expr(seg_src, cols=s_cols)
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_2d_segments AS "
                f"SELECT {s_id_e}::VARCHAR AS seg_id, geometry, "
                f"ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax, ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax "
                f"FROM {seg_src} WHERE geometry IS NOT NULL"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP VIEW tmp_2d_segments AS "
                f"SELECT ''::VARCHAR AS seg_id, NULL::GEOMETRY('{self.metric_crs}') AS geometry, 0.0::DOUBLE AS xmin, 0.0::DOUBLE AS xmax, 0.0::DOUBLE AS ymin, 0.0::DOUBLE AS ymax WHERE 1=0"
            )
        res_p = self.conn.execute("SELECT COUNT(*) FROM tmp_2d_master_polys").fetchone()
        return int(res_p[0]) if res_p else 0