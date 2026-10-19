# core/logic_filter_entity_store.py
# VERSION ID: 26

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
    Implements Data-Driven bi-level category filtering using the SSOT yaml paths [REG-FLT-SEM-01].
    [REG-GEO-04] Directly preserves upstream exhaustive H3 arrays and clipped (id, entity_id, h3_cell).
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

    def _resolve_active_category_path(
        self,
        source_expression: str,
        theme: str,
        feature_type: str
    ) -> Optional[str]:
        """
        [GLOBAL-ARC-15] Safe Semantic Introspection.
        Probes the primary SSOT filter_in path and falls back to the secondary bi-level
        attribute (class / category) if a synthetic mock table only defines the micro-attribute.
        """
        primary_path = self._get_category_path(theme, feature_type)
        if not primary_path:
            return None

        candidates = [primary_path]
        if primary_path == "misc.subtype":
            candidates.append("misc.class")
        elif primary_path == "misc.basic_category":
            candidates.append("misc.category")

        for candidate in candidates:
            try:
                self.conn.execute(f"SELECT {candidate} FROM {source_expression} LIMIT 0")
                return candidate
            except duckdb.BinderException:
                continue

        return None

    def process_feature(
        self,
        source_expression: str,
        output_table_name: str,
        theme: str,
        feature_type: str,
        categories_filter: Optional[List[str]] = None,
        confidence_threshold: float = 0.70,
        building_min_area_m2: float = 0.0,
        dedup_h3_resolution: int = 15
    ) -> None:
        schema_key = f"{theme}_{feature_type}"
        t0 = time.time()

        try:
            desc = self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
            cols = [str(r[0]) for r in desc]
        except duckdb.BinderException:
            cols = []

        has_entity_id = "entity_id" in cols
        has_h3_cell = "h3_cell" in cols
        h3_cols = [c for c in cols if c.startswith("h3_res")]
        entity_id_expr = "entity_id" if has_entity_id else "id"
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
                    misc
                    {", " + h3_sql if h3_sql else ""}
                FROM {source_expression}
                WHERE 1=0
            """)
            return

        where_clauses = []
        ssot_cat_path = self._get_category_path(theme, feature_type)
        active_cat_path = self._resolve_active_category_path(source_expression, theme, feature_type)

        if ssot_cat_path and categories_filter and "*" not in categories_filter:
            if active_cat_path:
                cat_list = ", ".join([f"'{c}'" for c in categories_filter])
                if theme == "buildings":
                    where_clauses.append(f"({active_cat_path} IN ({cat_list}) OR {active_cat_path} IS NULL)")
                else:
                    where_clauses.append(f"{active_cat_path} IN ({cat_list})")
            else:
                where_clauses.append("1=0")
        elif categories_filter and "*" not in categories_filter:
            where_clauses.append("1=0")
        else:
            where_clauses.append("1=1")

        try:
            self.conn.execute(f"SELECT misc.confidence FROM {source_expression} LIMIT 0")
            where_clauses.append(f"(misc.confidence >= {confidence_threshold} OR misc.confidence IS NULL)")
        except duckdb.BinderException:
            pass

        if theme == "buildings" and feature_type == "building" and building_min_area_m2 > 0.0 and not has_entity_id:
            where_clauses.append(f"ST_Area(geometry) >= {building_min_area_m2}")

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
                dedup_h3_resolution=dedup_h3_resolution,
                entity_id_expr=entity_id_expr,
                h3_cell_expr=h3_cell_expr,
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
                misc
                {h3_cols_str}
            FROM {source_expression}
            WHERE {full_where}
            """

        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        log_perf("Semantic & Spatial Filtering", t0, schema_key, conn=self.conn)