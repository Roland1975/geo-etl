# core/mixins/base_processor/mixin_empty_contract.py

import re
from typing import Any, Dict, List, Optional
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
            f"NULL::GEOMETRY('EPSG:3812') AS {col}"
            if dtype == "GEOMETRY('EPSG:3812')"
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
    ) -> None:
        """[REG-SUPER-01] & [GLOBAL-ARC-31] Compiles FR/NL street prefixes and suffixes into DuckDB norm_lex(s) macro."""
        prefixes = [str(p).strip().lower() for p in config[f"{stage_id}.street_prefixes_fr_nl"] if str(p).strip()]
        suffixes = [str(s).strip().lower() for s in config[f"{stage_id}.street_suffixes_nl"] if str(s).strip()]
        pref_re = "^(" + "|".join(sorted(prefixes, key=len, reverse=True)) + ")\\b\\s*" if prefixes else "^$"
        suff_re = "\\s*(" + "|".join(sorted(suffixes, key=len, reverse=True)) + ")\\b$" if suffixes else "^$"
        macro_sql = (
            f"CREATE OR REPLACE MACRO norm_lex(s) AS ("
            f"TRIM(regexp_replace(regexp_replace(regexp_replace(regexp_replace("
            f"strip_accents(LOWER(COALESCE(s, ''))), "
            f"'\\b(de|du|des|la|le|les|l|d|van|den|der|het|ter|ten)\\b', ' ', 'g'), "
            f"'[^a-z0-9]+', ' ', 'g'), '{pref_re}', ''), '{suff_re}', '')));"
        )
        target_conn.execute(macro_sql)

    def prepare_2d_polygon_target_sources(
        self: Any,
        ent_bld_expr: Optional[str],
        flt_tables: Dict[str, str],
        magnet_features_expr: Optional[str],
        cfg_table_name: str,
        include_terminals: bool = False,
    ) -> int:
        """[REG-VAL-05] & [GLOBAL-ARC-31] Prepares tmp_2d_master_polys, tmp_2d_addresses, and tmp_2d_segments in EPSG:3812."""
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
                f"FIRST({sub_e}) AS raw_pcat, FIRST({cls_e}) AS raw_scat, "
                f"LOWER(REGEXP_REPLACE('{pfx}' || FIRST({sub_e}) || '__' || FIRST({cls_e}), '[^a-zA-Z0-9_]+', '_', 'g'))::VARCHAR AS raw_slug, "
                f"FIRST({nm_e}) AS raw_label, ST_Multi(ST_Union_Agg(geometry))::GEOMETRY('EPSG:3812') AS poly_geom "
                f"FROM {src_expr} WHERE geometry IS NOT NULL GROUP BY 1"
            )
        if not geom_unions:
            return 0
        self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_2d_raw_geoms AS " + " UNION ALL ".join(geom_unions))

        has_feat = bool(magnet_features_expr and self.get_relation_columns(magnet_features_expr))
        feat_cte = (
            f"SELECT entity_id, FIRST(entity_role) AS entity_role, FIRST(primary_cat) AS primary_cat, "
            f"FIRST(secondary_cat) AS secondary_cat, FIRST(tuple_slug) AS tuple_slug, "
            f"FIRST(COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''))) AS feat_label "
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
                    f"SELECT DISTINCT h3_res11::BIGINT AS h3_res11, TRUE AS has_terminal_node "
                    f"FROM {magnet_features_expr} "
                    f"WHERE h3_res11 > 0 AND LOWER(COALESCE(secondary_cat, '')) IN ('train_station', 'stop_rail', 'aerodrome', 'airport')"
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
                "SELECT ''::VARCHAR AS addr_id, NULL::GEOMETRY('EPSG:3812') AS pt_3812, 0.0::DOUBLE AS ax, 0.0::DOUBLE AS ay, 0::BIGINT AS gx, 0::BIGINT AS gy WHERE 1=0"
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
                "SELECT ''::VARCHAR AS seg_id, NULL::GEOMETRY('EPSG:3812') AS geometry, 0.0::DOUBLE AS xmin, 0.0::DOUBLE AS xmax, 0.0::DOUBLE AS ymin, 0.0::DOUBLE AS ymax WHERE 1=0"
            )
        res_p = self.conn.execute("SELECT COUNT(*) FROM tmp_2d_master_polys").fetchone()
        return int(res_p[0]) if res_p else 0