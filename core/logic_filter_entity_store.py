# core/logic_filter_entity_store.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseProcessor
from core.mixins.base_processor import SemanticFilterIntrospectionMixin
from core.mixins.filter_entity_store import FilterEntityStoreAuditMixin
from core.utils.execution.exec_overture_locks import (
    resolve_active_overture_release,
    resolve_overture_manifest_path,
)
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_DEDUP_SQL = Path("core/sql/filter_entity_store/01_dedup_points.sql")


class SemanticFilteringProcessor(
    FilterEntityStoreAuditMixin, SemanticFilterIntrospectionMixin, BaseProcessor
):
    """[GLOBAL-ARC-12], [GLOBAL-ARC-31], [REG-FLT-SEM-01], [REG-GEO-04], [REG-FLT-DEDUP-01] & [REG-FLT-DEDUP-02] Data-Driven Semantic Filtering."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._last_places_source_expr: Optional[str] = None

    def process_feature(
        self,
        source_expression: str,
        output_table_name: str,
        theme: str,
        feature_type: str,
        categories_filter: Optional[List[str]] = None,
        confidence_threshold: Optional[float] = None,
        building_min_area_m2: Optional[float] = None,
        dedup_h3_resolution: Optional[int] = None,
    ) -> None:
        schema_key, t0 = f"{theme}_{feature_type}", time.time()
        if schema_key == "places_place":
            self._last_places_source_expr = source_expression
        flt_cfg = self.get_filter_cfg()
        if schema_key not in flt_cfg:
            raise KeyError(f"[GLOBAL-ARC-25] Schema '{schema_key}' missing from filter_entity_store_cfg.csv")
        row_cfg = dict(flt_cfg[schema_key])
        ov_key = f"filter_entity_store.override.{schema_key}"
        if ov_key in self.config and isinstance(self.config[ov_key], dict):
            row_cfg.update({str(k): str(v) for k, v in self.config[ov_key].items()})
        resolved_conf = (
            float(confidence_threshold) if confidence_threshold is not None
            else float(row_cfg["min_confidence"])
        )
        csv_dedup = int(row_cfg["dedup_points_h3_res"])
        resolved_dedup_res = int(dedup_h3_resolution) if dedup_h3_resolution is not None else (csv_dedup if csv_dedup > 0 else int(self.config["filter_entity_store.dedup_h3_resolution"]))
        resolved_min_area = float(building_min_area_m2) if building_min_area_m2 is not None else float(self.config["build_entity_store.building_min_area_m2"])

        pipe_cats = [c.strip() for c in row_cfg["allowed_dim1_pipe"].split("|") if c.strip()]
        if categories_filter is not None:
            resolved_cats: Optional[List[str]] = categories_filter
        elif pipe_cats:
            resolved_cats = pipe_cats
        else:
            resolved_cats = None

        cols = self.get_relation_columns(source_expression)
        has_entity_id, has_h3_cell = "entity_id" in cols, "h3_cell" in cols
        has_name_expr = "COALESCE(has_name, FALSE)::BOOLEAN" if "has_name" in cols else "FALSE::BOOLEAN"
        h3_cols = [c for c in cols if c.startswith("h3_res")]
        entity_id_expr = self.resolve_entity_id_expr(source_expression, cols=cols)
        h3_cell_expr = "h3_cell::BIGINT" if has_h3_cell else (f"COALESCE({h3_cols[0]}[1], 0)::BIGINT" if h3_cols else "0::BIGINT")

        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Semantic Filtering phase.")
            h3_sql = ", ".join([f"{c}::BIGINT[] AS {c}" for c in h3_cols])
            self.conn.execute(
                f"CREATE TABLE {output_table_name} AS SELECT id::VARCHAR AS id, {entity_id_expr}::VARCHAR AS entity_id, "
                f"{h3_cell_expr} AS h3_cell, []::VARCHAR[] AS siblings_ids, NULL::GEOMETRY('{self.metric_crs}') AS geometry, "
                f"theme::VARCHAR AS theme, type::VARCHAR AS type, version::INTEGER AS version, FALSE::BOOLEAN AS has_name, "
                f"misc{', ' + h3_sql if h3_sql else ''} FROM {source_expression} WHERE 1=0"
            )
            return

        rescue_brands = str(row_cfg["rescue_null_dim1_via_brands"]).strip().lower() == "true"
        if rescue_brands and "misc" in cols:
            res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {source_expression}").fetchone()
            m_keys = get_top_level_struct_keys(str(res_m[1])) if res_m else []
            if "basic_category" in m_keys and "category" in m_keys:
                self.load_cfg_csv_to_temp_table(
                    "build_daas_index_res12.brands_affluence_cfg_csv", "tmp_cfg_brands_rescue"
                )
                lbl_parts = [
                    f'NULLIF(TRIM(CAST(s.misc."{k}" AS VARCHAR)), \'\')'
                    for k in ("brand", "name_fr", "name_nl", "name_de", "name_lb", "name_local", "name")
                    if k in m_keys
                ]
                clean_lbl_sql = f"LOWER(COALESCE({', '.join(lbl_parts)}, ''))" if lbl_parts else "''::VARCHAR"
                has_br_sql = '(NULLIF(TRIM(CAST(s.misc."brand" AS VARCHAR)), \'\') IS NOT NULL)' if "brand" in m_keys else "FALSE"
                has_nm_cond = "COALESCE(s.has_name, FALSE)" if "has_name" in cols else "FALSE"
                struct_fields = [
                    "'basic_category': COALESCE(NULLIF(TRIM(CAST(s.misc.basic_category AS VARCHAR)), ''), m.fb_bc)" if k == "basic_category"
                    else ("'category': COALESCE(NULLIF(TRIM(CAST(s.misc.category AS VARCHAR)), ''), m.fb_cat)" if k == "category" else f'\'{k}\': s.misc."{k}"')
                    for k in m_keys
                ]
                misc_struct_sql = "{" + ", ".join(struct_fields) + "} AS misc"
                root_sel_sql = ", ".join(misc_struct_sql if c == "misc" else f's."{c}"' for c in cols)
                wb_re_sql = r"'(^|[^a-z0-9ßà-ÿœ])' || regexp_replace(b.pat, '([.+*?^$()\[\]{}|\\])', '\\\1', 'g') || '($|[^a-z0-9ßà-ÿœ])'"
                q_rescue = (
                    f"CREATE OR REPLACE TEMP TABLE tmp_src_rescued_places AS "
                    f"WITH active_b AS (SELECT LOWER(TRIM(brand_pattern)) AS pat, CAST(TRIM(affluence_score) AS DOUBLE) AS score, "
                    f"TRIM(fallback_basic_category) AS fb_bc, TRIM(fallback_category) AS fb_cat, "
                    f"(LOWER(TRIM(requires_brand_or_exact)) = 'true') AS req_exact FROM tmp_cfg_brands_rescue "
                    f"WHERE LOWER(TRIM(enabled)) = 'true' AND TRIM(brand_pattern) != '*' AND TRIM(fallback_basic_category) NOT IN ('', 'NONE')), "
                    f"null_pois AS (SELECT s.id, {clean_lbl_sql} AS clean_label, {has_br_sql} AS has_explicit_brand FROM {source_expression} s "
                    f"WHERE (s.misc.basic_category IS NULL OR TRIM(CAST(s.misc.basic_category AS VARCHAR)) = '') AND {has_nm_cond}), "
                    f"matched_b AS (SELECT p.id, FIRST(b.fb_bc ORDER BY length(b.pat) DESC, b.score DESC, b.pat ASC) AS fb_bc, "
                    f"FIRST(b.fb_cat ORDER BY length(b.pat) DESC, b.score DESC, b.pat ASC) AS fb_cat FROM null_pois p JOIN active_b b "
                    f"ON p.clean_label != '' AND contains(p.clean_label, b.pat) AND regexp_matches(p.clean_label, {wb_re_sql}) "
                    f"AND (NOT b.req_exact OR p.has_explicit_brand OR p.clean_label = b.pat) GROUP BY 1) "
                    f"SELECT {root_sel_sql} FROM {source_expression} s LEFT JOIN matched_b m ON s.id = m.id"
                )
                self.conn.execute(q_rescue)
                source_expression = "tmp_src_rescued_places"

        where_clauses = []
        raw_d1 = str(row_cfg["filter_in_dim1"]).strip()
        csv_d1 = (raw_d1 if raw_d1.startswith("misc.") else f"misc.{raw_d1}") if (raw_d1 and raw_d1.upper() != "NULL") else None
        fallback_d1 = self._get_category_path(theme, feature_type)
        ssot_cat_path = csv_d1 or fallback_d1
        if csv_d1 and csv_d1 != fallback_d1:
            try:
                self.conn.execute(f"SELECT {csv_d1} FROM {source_expression} LIMIT 0")
                active_cat_paths = [csv_d1]
            except duckdb.BinderException:
                active_cat_paths = []
        else:
            active_cat_paths = self._resolve_active_category_paths(source_expression, theme, feature_type)
        allow_null_d1 = str(row_cfg["allow_null_dim1"]).strip().lower() == "true" or (
            schema_key == "addresses_address" and ssot_cat_path == "misc.postcode"
        )

        if ssot_cat_path and resolved_cats and "*" not in resolved_cats:
            if active_cat_paths:
                cat_list = ", ".join([f"'{c}'" for c in resolved_cats])
                or_clauses = [f"{p} IN ({cat_list})" for p in active_cat_paths]
                if allow_null_d1:
                    or_clauses.append(f"{active_cat_paths[0]} IS NULL")
                where_clauses.append(f"({' OR '.join(or_clauses)})")
            else:
                where_clauses.append("1=0")
        elif resolved_cats and "*" not in resolved_cats:
            where_clauses.append("1=0")
        else:
            where_clauses.append("1=1")

        excl_raw = str(row_cfg["exclude_dim2_pipe"])
        dim2_col = str(row_cfg["preserve_dim2"])
        if excl_raw and excl_raw.upper() != "NONE" and dim2_col.startswith("misc."):
            excl_vals = ", ".join(f"'{v.strip()}'" for v in excl_raw.split("|") if v.strip())
            try:
                self.conn.execute(f"SELECT {dim2_col} FROM {source_expression} LIMIT 0")
                where_clauses.append(f"({dim2_col} IS NULL OR {dim2_col} NOT IN ({excl_vals}))")
            except duckdb.BinderException:
                pass

        if schema_key == "places_place":
            try:
                self.conn.execute(f"SELECT misc.operating_status FROM {source_expression} LIMIT 0")
                where_clauses.append("LOWER(COALESCE(NULLIF(TRIM(CAST(misc.operating_status AS VARCHAR)), ''), 'open')) != 'permanently_closed'")
            except duckdb.BinderException:
                pass

        low_min_conf = float(row_cfg["low_min_confidence"])
        low_cats_raw = str(row_cfg["low_conf_categories_pipe"]).strip()
        low_cats = [c.strip() for c in low_cats_raw.split("|") if c.strip() and c.strip().upper() != "NONE"]
        eff_conf_expr = str(resolved_conf)
        if schema_key == "places_place" and confidence_threshold is None:
            ov_base = Path(str(self.config["global.overture_base_dir"]).strip())
            ov_rel_raw = str(self.config["ingest_overture_transit.overture_release"]).strip()
            if ov_rel_raw.lower() != "active" or resolve_overture_manifest_path(self.config).is_file() or (ov_base / "active").is_symlink():
                ov_ds_dir = ov_base / resolve_active_overture_release(self.config) / str(self.config["ingest_overture_transit.overture_source_dataset"]).strip()
                qual_pq, div_pq = ov_ds_dir / "derived" / "profiles" / "places_quality_calibration.parquet", ov_ds_dir / "derived" / "divisions" / "division_h3_res9_bridge.parquet"
                if qual_pq.is_file() and div_pq.is_file():
                    self.conn.execute(
                        f"CREATE OR REPLACE TEMP TABLE tmp_places_cell_min_conf AS "
                        f"WITH c_med AS (SELECT UPPER(TRIM(country_iso2)) AS c_iso, ROUND(GREATEST({low_min_conf}, LEAST(0.85, SUM(conf_p50 * n_places) / NULLIF(SUM(n_places), 0))), 3)::DOUBLE AS min_conf "
                        f"FROM read_parquet('{qual_pq.as_posix()}') WHERE conf_p50 IS NOT NULL AND n_places > 0 GROUP BY 1), "
                        f"c_br AS (SELECT h3_cell::BIGINT AS cell_r9, UPPER(TRIM(country_iso2)) AS c_iso FROM read_parquet('{div_pq.as_posix()}') WHERE h3_cell > 0 AND country_iso2 IS NOT NULL "
                        f"QUALIFY row_number() OVER (PARTITION BY h3_cell ORDER BY CASE hierarchy_level WHEN 4 THEN 1 WHEN 3 THEN 2 WHEN 2 THEN 3 ELSE 4 END ASC, division_id ASC) = 1) "
                        f"SELECT b.cell_r9, m.min_conf FROM c_br b JOIN c_med m ON b.c_iso = m.c_iso"
                    )
                    eff_conf_expr = f"COALESCE((SELECT c.min_conf FROM tmp_places_cell_min_conf c WHERE c.cell_r9 = {h3_cell_expr} LIMIT 1), {resolved_conf})"
        try:
            self.conn.execute(f"SELECT misc.confidence FROM {source_expression} LIMIT 0")
            if confidence_threshold is None and low_min_conf < resolved_conf and low_cats and active_cat_paths:
                low_list = ", ".join(f"'{c}'" for c in low_cats)
                low_cond = " OR ".join(f"{p} IN ({low_list})" for p in active_cat_paths)
                where_clauses.append(
                    f"(misc.confidence >= {eff_conf_expr} OR (misc.confidence >= {low_min_conf} AND ({low_cond})) OR misc.confidence IS NULL)"
                )
            else:
                where_clauses.append(f"(misc.confidence >= {eff_conf_expr} OR misc.confidence IS NULL)")
        except duckdb.BinderException:
            pass

        if theme == "buildings" and feature_type == "building" and resolved_min_area > 0.0 and not has_entity_id:
            where_clauses.append(f"ST_Area(geometry) >= {resolved_min_area}")

        full_where = " AND ".join(where_clauses)
        h3_aggs_str = (", " + ", ".join([f"FIRST({c} ORDER BY id ASC) AS {c}" for c in h3_cols])) if h3_cols else ""
        h3_cols_str = (", " + ", ".join(h3_cols)) if h3_cols else ""

        if csv_dedup > 0:
            cand_paths = (
                ("misc.postcode", "misc.street_fr", "misc.street_nl", "misc.street", 'misc."number"', "misc.unit")
                if schema_key == "addresses_address"
                else (csv_d1 or "", str(row_cfg["preserve_dim2"]).strip())
            )
            valid_paths: List[str] = []
            for p in cand_paths:
                if p and p.upper() != "NULL" and p not in valid_paths:
                    try:
                        self.conn.execute(f"SELECT {p} FROM {source_expression} LIMIT 0")
                        valid_paths.append(p)
                    except duckdb.BinderException:
                        pass
            has_addr_level = False
            if schema_key == "addresses_address":
                try:
                    self.conn.execute(f"SELECT misc.address_level FROM {source_expression} LIMIT 0")
                    has_addr_level = True
                except duckdb.BinderException:
                    has_addr_level = False
            pc_raw = "TRIM(COALESCE(CAST(misc.postcode AS VARCHAR), ''))"
            al_fb = ", NULLIF(TRIM(CAST(misc.address_level AS VARCHAR)), '')" if has_addr_level else ""
            pc_norm_expr = (
                f"CASE WHEN regexp_matches({pc_raw}, '^[0-9]{{4}}[[:space:]]?[A-Za-z]{{2}}$') "
                f"THEN UPPER(LEFT({pc_raw}, 4) || ' ' || RIGHT({pc_raw}, 2)) "
                f"ELSE COALESCE(NULLIF({pc_raw}, ''){al_fb}, '__NO_PC__') END"
            )
            dedup_key_expr = (
                " || '|' || ".join(
                    pc_norm_expr if (schema_key == "addresses_address" and p == "misc.postcode") else f"COALESCE(CAST({p} AS VARCHAR), '')"
                    for p in valid_paths
                )
                if valid_paths
                else "CAST(to_json(misc) AS VARCHAR)"
            )
            dedup_tpl = _DEDUP_SQL.read_text(encoding="utf-8").strip().rstrip(";")
            sql_query = self.render_sql(
                dedup_tpl,
                source_expression=source_expression, full_where=full_where, dedup_h3_resolution=resolved_dedup_res,
                entity_id_expr=entity_id_expr, h3_cell_expr=h3_cell_expr, has_name_expr=has_name_expr,
                dedup_key_expr=dedup_key_expr, h3_aggs_str=h3_aggs_str, h3_cols_str=h3_cols_str,
            )
        else:
            sql_query = (
                f"SELECT id::VARCHAR AS id, {entity_id_expr}::VARCHAR AS entity_id, {h3_cell_expr} AS h3_cell, "
                f"[]::VARCHAR[] AS siblings_ids, geometry::GEOMETRY('{self.metric_crs}') AS geometry, theme, type, version, "
                f"{has_name_expr} AS has_name, misc{h3_cols_str} FROM {source_expression} WHERE {full_where}"
            )

        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        log_perf("Semantic & Spatial Filtering", t0, schema_key, conn=self.conn)
