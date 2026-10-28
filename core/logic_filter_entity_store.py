# core/logic_filter_entity_store.py
# VERSION ID: 29

import time
import duckdb
import logging
from pathlib import Path
from typing import List, Optional, Dict, Any

from core.base_processor import BaseProcessor
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


class SemanticFilteringProcessor(BaseProcessor):
    """
    [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Dynamic Semantic & Spatial Filtering Engine inheriting BaseProcessor.
    Implements Data-Driven bi-level category filtering (OR across macro/micro attributes) using the SSOT yaml paths [REG-FLT-SEM-01].
    [REG-GEO-04] Directly preserves upstream exhaustive H3 arrays, has_name BOOLEAN, and clipped (id, entity_id, h3_cell).
    [REG-FLT-DEDUP-01] Single-pass vectorized H3 anti-stacking deduplication for Point entities.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _get_category_path(self, theme: str, feature_type: str) -> Optional[str]:
        try:
            from core.parquet_contracts import ParquetContractValidator
            mappings = ParquetContractValidator.get_semantic_filter_mappings()
            schema_key = f"{theme}_{feature_type}"
            if schema_key in mappings and mappings[schema_key]:
                clean_path = str(mappings[schema_key]).strip()
                return clean_path if clean_path.startswith("misc.") else f"misc.{clean_path}"
        except Exception as e:
            logger.warning(f"Failed to dynamically retrieve category path from SSOT for {theme}_{feature_type}: {e}")
        return None

    def _resolve_active_category_paths(
        self,
        source_expression: str,
        theme: str,
        feature_type: str
    ) -> List[str]:
        """
        [GLOBAL-ARC-15] & [REG-FLT-SEM-01] Safe Bi-Level Semantic Introspection.
        Probes both the primary SSOT macro-attribute (misc.basic_category / misc.subtype)
        and the secondary micro-attribute (misc.category / misc.class) so both levels can be evaluated with OR.
        """
        primary_path = self._get_category_path(theme, feature_type)
        if not primary_path:
            return []

        candidates = [primary_path]
        if primary_path == "misc.subtype":
            candidates.append("misc.class")
        elif primary_path == "misc.basic_category":
            candidates.append("misc.category")

        active_paths: List[str] = []
        for candidate in candidates:
            try:
                self.conn.execute(f"SELECT {candidate} FROM {source_expression} LIMIT 0")
                active_paths.append(candidate)
            except duckdb.BinderException:
                continue

        return active_paths

    def process_feature(
        self,
        source_expression: str,
        output_table_name: str,
        theme: str,
        feature_type: str,
        categories_filter: Optional[List[str]] = None,
        confidence_threshold: Optional[float] = None,
        building_min_area_m2: Optional[float] = None,
        dedup_h3_resolution: Optional[int] = None
    ) -> None:
        schema_key = f"{theme}_{feature_type}"
        t0 = time.time()

        resolved_conf = (
            float(confidence_threshold)
            if confidence_threshold is not None
            else float(self.config["filter_entity_store.confidence"])
        )
        resolved_dedup_res = (
            int(dedup_h3_resolution)
            if dedup_h3_resolution is not None
            else int(self.config["filter_entity_store.dedup_h3_resolution"])
        )
        resolved_min_area = (
            float(building_min_area_m2)
            if building_min_area_m2 is not None
            else float(self.config["build_entity_store.building_min_area_m2"])
        )
        filter_key = f"filter_entity_store.{schema_key}_filter_values"
        resolved_cats = (
            categories_filter
            if categories_filter is not None
            else ([str(c) for c in self.config[filter_key]] if filter_key in self.config else None)
        )

        cols = self.get_relation_columns(source_expression)
        has_entity_id = "entity_id" in cols
        has_h3_cell = "h3_cell" in cols
        has_name_expr = "COALESCE(has_name, FALSE)::BOOLEAN" if "has_name" in cols else "FALSE::BOOLEAN"
        h3_cols = [c for c in cols if c.startswith("h3_res")]
        entity_id_expr = self.resolve_entity_id_expr(source_expression, cols=cols)
        h3_cell_expr = (
            "h3_cell::BIGINT"
            if has_h3_cell
            else (f"COALESCE({h3_cols[0]}[1], 0)::BIGINT" if h3_cols else "0::BIGINT")
        )

        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Semantic Filtering phase.")
            h3_sql = ", ".join([f"{c}::BIGINT[] AS {c}" for c in h3_cols])

            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS
                SELECT
                    id::VARCHAR AS id,
                    {entity_id_expr}::VARCHAR AS entity_id,
                    {h3_cell_expr} AS h3_cell,
                    []::VARCHAR[] AS siblings_ids,
                    NULL::GEOMETRY('EPSG:3812') AS geometry,
                    theme::VARCHAR AS theme,
                    type::VARCHAR AS type,
                    version::INTEGER AS version,
                    FALSE::BOOLEAN AS has_name,
                    misc
                    {", " + h3_sql if h3_sql else ""}
                FROM {source_expression}
                WHERE 1=0
            """)
            return

        where_clauses = []
        ssot_cat_path = self._get_category_path(theme, feature_type)
        active_cat_paths = self._resolve_active_category_paths(source_expression, theme, feature_type)

        if ssot_cat_path and resolved_cats and "*" not in resolved_cats:
            if active_cat_paths:
                cat_list = ", ".join([f"'{c}'" for c in resolved_cats])
                or_clauses = [f"{p} IN ({cat_list})" for p in active_cat_paths]
                if theme == "buildings":
                    or_clauses.append(f"{active_cat_paths[0]} IS NULL")
                where_clauses.append(f"({' OR '.join(or_clauses)})")
            else:
                where_clauses.append("1=0")
        elif resolved_cats and "*" not in resolved_cats:
            where_clauses.append("1=0")
        else:
            where_clauses.append("1=1")

        try:
            self.conn.execute(f"SELECT misc.confidence FROM {source_expression} LIMIT 0")
            where_clauses.append(f"(misc.confidence >= {resolved_conf} OR misc.confidence IS NULL)")
        except duckdb.BinderException:
            pass

        if theme == "buildings" and feature_type == "building" and resolved_min_area > 0.0 and not has_entity_id:
            where_clauses.append(f"ST_Area(geometry) >= {resolved_min_area}")

        full_where = " AND ".join(where_clauses)

        h3_aggs_list = [f"FIRST({c}) AS {c}" for c in h3_cols]
        h3_aggs_str = (", " + ", ".join(h3_aggs_list)) if h3_aggs_list else ""
        h3_cols_str = (", " + ", ".join(h3_cols)) if h3_cols else ""

        is_point = schema_key in ["places_place", "transit_stop", "addresses_address"]

        if is_point:
            dedup_tpl = Path("core/sql/filter_entity_store_dedup_points.sql").read_text(encoding="utf-8").strip().rstrip(";")
            sql_query = dedup_tpl.format(
                source_expression=source_expression,
                full_where=full_where,
                dedup_h3_resolution=resolved_dedup_res,
                entity_id_expr=entity_id_expr,
                h3_cell_expr=h3_cell_expr,
                has_name_expr=has_name_expr,
                h3_aggs_str=h3_aggs_str,
                h3_cols_str=h3_cols_str
            )
        else:
            sql_query = f"""
            SELECT
                id::VARCHAR AS id,
                {entity_id_expr}::VARCHAR AS entity_id,
                {h3_cell_expr} AS h3_cell,
                []::VARCHAR[] AS siblings_ids,
                geometry::GEOMETRY('EPSG:3812') AS geometry,
                theme,
                type,
                version,
                {has_name_expr} AS has_name,
                misc
                {h3_cols_str}
            FROM {source_expression}
            WHERE {full_where}
            """

        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        log_perf("Semantic & Spatial Filtering", t0, schema_key, conn=self.conn)