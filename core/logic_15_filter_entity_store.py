# core/logic_15_filter_entity_store.py
# VERSION ID: 20
import time
import duckdb
import logging
from typing import List, Optional

from core.udfs_spatial import register_core_spatial_udfs
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


class SemanticFilteringProcessor:
    """
    [GLOBAL-ARC-12] Dynamic Semantic & Spatial Filtering Engine.
    Implements Data-Driven bi-level category filtering using the SSOT yaml paths [REG-FLT-SEM-01].
    [REG-GEO-04] Directly preserves upstream exhaustive H3 arrays without CRS/GeoJSON re-computation.
    [REG-FLT-DEDUP-01] Single-pass vectorized H3 anti-stacking deduplication for Point entities.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("LOAD spatial;")
        register_core_spatial_udfs(self.conn)

    def _get_category_path(self, theme: str, feature_type: str) -> Optional[str]:
        try:
            from core.parquet_contracts import ParquetContractValidator
            ssot_data = ParquetContractValidator._load_yaml()
            try:
                contracts_list = ssot_data["contracts"]
            except KeyError:
                contracts_list = []

            contract = None
            for c in contracts_list:
                c_exec = c.get("executor", c.get("step", ""))
                c_theme = c.get("theme")
                c_type = c.get("type")

                if (c_exec.startswith("exec_05_ingest_overture_transit") or c_exec.startswith("Step 0")) and c_theme == theme and c_type == feature_type:
                    contract = c
                    break

            if contract:
                try:
                    filter_in = contract["filter_in"]
                    if filter_in:
                        clean_path = str(filter_in).strip()
                        if not clean_path.startswith("misc."):
                            return f"misc.{clean_path}"
                        return clean_path
                except KeyError:
                    pass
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
        building_min_area_m2: float = 20.0,
        dedup_h3_resolution: int = 15
    ) -> None:
        schema_key = f"{theme}_{feature_type}"
        t0 = time.time()

        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Semantic Filtering phase.")
            try:
                desc = self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
                cols = [r[0] for r in desc]
            except duckdb.BinderException:
                cols = []

            h3_cols = [c for c in cols if c.startswith("h3_res")]
            h3_sql = ", ".join([f"{c}::BIGINT[] AS {c}" for c in h3_cols])

            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS
                SELECT
                    id::VARCHAR AS id,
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
                # [GLOBAL-ARC-15] Safe Semantic Introspection bypass when target struct key is absent
                where_clauses.append("1=0")
        elif categories_filter and "*" not in categories_filter:
            where_clauses.append("1=0")
        else:
            where_clauses.append("1=1")

        has_confidence = False
        try:
            self.conn.execute(f"SELECT misc.confidence FROM {source_expression} LIMIT 0")
            has_confidence = True
        except duckdb.BinderException:
            pass

        if has_confidence:
            where_clauses.append(f"(misc.confidence >= {confidence_threshold} OR misc.confidence IS NULL)")

        if theme == "buildings" and feature_type == "building":
            where_clauses.append(f"ST_Area(geometry) >= {building_min_area_m2}")

        full_where = " AND ".join(where_clauses)

        try:
            desc = self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
            h3_cols = [r[0] for r in desc if r[0].startswith("h3_res")]

            # [REG-GEO-04] Exhaustive H3 arrays are already computed in Alias 10 directly from WKB
            h3_aggs_list = [f"FIRST({c}) AS {c}" for c in h3_cols]
            h3_aggs_str = (", " + ", ".join(h3_aggs_list)) if h3_aggs_list else ""
            h3_cols_str = (", " + ", ".join(h3_cols)) if h3_cols else ""
        except duckdb.BinderException:
            h3_aggs_str, h3_cols_str = "", ""

        is_point = schema_key in ["places_place", "transit_stop", "addresses_address"]

        if is_point:
            # [REG-FLT-DEDUP-01] Single-pass centroid transformation + vectorized H3 cell computation
            sql_query = f"""
            WITH pre_filtered AS (
                SELECT
                    *,
                    ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84')) AS pt_wgs84
                FROM {source_expression}
                WHERE {full_where}
            ),
            indexed_pts AS (
                SELECT
                    *,
                    h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {dedup_h3_resolution}) AS dedup_cell,
                    CAST(to_json(misc) AS VARCHAR) AS misc_json
                FROM pre_filtered
            ),
            grouped AS (
                SELECT
                    list(id) AS all_ids,
                    FIRST(geometry) AS geometry,
                    theme,
                    type,
                    FIRST(version) AS version,
                    FIRST(misc) AS misc
                    {h3_aggs_str}
                FROM indexed_pts
                GROUP BY theme, type, dedup_cell, misc_json
            )
            SELECT
                all_ids[1] AS id,
                COALESCE(all_ids[2:], []::VARCHAR[]) AS siblings_ids,
                geometry::GEOMETRY('EPSG:3812') AS geometry,
                theme,
                type,
                version,
                misc
                {h3_cols_str}
            FROM grouped
            """
        else:
            # [REG-FLT-DEDUP-01] Non-point topologies bypass anti-stacking clustering entirely
            sql_query = f"""
            SELECT
                id,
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