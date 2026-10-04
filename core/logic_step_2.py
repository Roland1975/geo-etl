# core/logic_step_2.py
# VERSION ID: 03
import duckdb
import logging
from typing import List, Optional

from core.udfs_spatial import register_core_spatial_udfs

logger = logging.getLogger(__name__)

class Step2Processor:
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("INSTALL spatial; LOAD spatial;")
        register_core_spatial_udfs(self.conn)

    def enforce_strict_categories(self, table_name: str, column_path: str, categories: Optional[List[str]]) -> None:
        if not categories or "*" in categories: return
        cat_sql = ", ".join([f"'{c}'" for c in categories])
        query = f"SELECT COUNT(*) FROM {table_name} WHERE {column_path} NOT IN ({cat_sql}) AND {column_path} IS NOT NULL"
        res = self.conn.execute(query).fetchone()
        violations = res[0] if res else 0
        if violations > 0:
            raise ValueError(f"[REG-FLT-SEM-01] Semantic Violation in '{table_name}': {violations} rows with unauthorized categories.")

    def _get_category_paths(self, theme: str, feature_type: str) -> List[str]:
        """
        [GLOBAL-ARC-15] Fallback paths to dynamically absorb Overture schema drifts.
        """
        schema_key = f"{theme}_{feature_type}"
        paths = {
            "places_place": ["misc['categories']['primary']", "misc['categories']['main']", "misc['categories']", "misc['basic_category']", "misc['class']"],
            "buildings_building": ["misc['class']", "misc['subtype']"],
            "buildings_building_part": [],
            "transportation_segment": ["misc['class']", "misc['subtype']"],
            "transportation_connector": [],
            "base_land_use": ["misc['class']", "misc['subtype']"],
            "base_land": ["misc['class']", "misc['subtype']"],
            "base_land_cover": ["misc['subtype']", "misc['class']"],
            "base_water": ["misc['class']", "misc['subtype']"],
            "base_bathymetry": [],
            "base_infrastructure": ["misc['class']", "misc['subtype']"],
            "divisions_division": ["misc['subtype']", "misc['class']"],
            "divisions_division_area": ["misc['subtype']", "misc['class']"],
            "divisions_division_boundary": ["misc['subtype']", "misc['class']"],
            "addresses_address": [],
            "transit_stop": [],
            "transit_route": ["misc['route_type']", "misc['route_short_name']"]
        }
        return paths.get(schema_key, ["misc['class']", "misc['subtype']"])

    def process_feature(self, source_expression: str, output_table_name: str, theme: str, feature_type: str, categories_filter: Optional[List[str]] = None, confidence_threshold: float = 0.70, building_min_area_m2: float = 20.0, dedup_h3_resolution: int = 15) -> None:
        
        # [GLOBAL-ARC-14] Empty State Resilience & Short-Circuit
        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {theme}_{feature_type} in Step 2. Short-circuiting execution.")
            try:
                desc = self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
                cols = [r[0] for r in desc]
            except duckdb.BinderException:
                cols = []
                
            h3_cols = [c for c in cols if c.startswith('h3_res')]
            h3_selects = [f"{c}::{'VARCHAR' if c.endswith('_str') else 'BIGINT[]'} AS {c}" for c in h3_cols]
            h3_sql = ", ".join(h3_selects)
            
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS 
                SELECT 
                    id::VARCHAR AS id,
                    []::VARCHAR[] AS siblings_ids,
                    NULL::GEOMETRY AS geometry,
                    theme::VARCHAR AS theme,
                    type::VARCHAR AS type,
                    version::INTEGER AS version,
                    misc,
                    NULL::VARCHAR AS qgis_misc_str
                    {", " + h3_sql if h3_sql else ""}
                FROM {source_expression}
                WHERE 1=0
            """)
            return
            
        cat_paths = self._get_category_paths(theme, feature_type)
        where_clauses = []
        has_cat_key = False
        valid_cat_path = None
        
        # [GLOBAL-ARC-15] Safe Semantic Introspection
        for cp in cat_paths:
            try:
                self.conn.execute(f"SELECT {cp} FROM {source_expression} LIMIT 1")
                valid_cat_path = cp
                break
            except duckdb.BinderException:
                continue
        
        if valid_cat_path and categories_filter and "*" not in categories_filter:
            cat_list = ", ".join([f"'{c}'" for c in categories_filter])
            if theme == "buildings":
                where_clauses.append(f"({valid_cat_path} IN ({cat_list}) OR {valid_cat_path} IS NULL)")
            else:
                where_clauses.append(f"{valid_cat_path} IN ({cat_list})")
            has_cat_key = True
        elif categories_filter and "*" not in categories_filter:
            where_clauses.append("1=0")
        else:
            where_clauses.append("1=1")
        
        # [REG-PLC-QUAL-01] Confidence Filter
        try:
            self.conn.execute(f"SELECT misc['confidence'] FROM {source_expression} LIMIT 1")
            where_clauses.append(f"try_cast(misc['confidence'] AS FLOAT) >= {confidence_threshold}")
        except duckdb.BinderException:
            pass

        if theme == "buildings" and feature_type == "building":
            # [REG-FLT-GEO-01] Geometric Pruning
            where_clauses.append(f"ST_Area(geometry) >= {building_min_area_m2}")

        full_where = " AND ".join(where_clauses)
        
        # Discover dynamic H3 resolutions
        try:
            desc = self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
            h3_cols = [r[0] for r in desc if r[0].startswith('h3_res')]
            h3_aggs = [f"FIRST({c}) AS {c}" for c in h3_cols]
            h3_aggs_str = ", ".join(h3_aggs)
            if h3_aggs_str:
                h3_aggs_str = ", " + h3_aggs_str
                
            h3_cols_str = ", ".join(h3_cols)
            if h3_cols_str:
                h3_cols_str = ", " + h3_cols_str
        except duckdb.BinderException:
            h3_aggs_str = ""
            h3_cols_str = ""

        # [REG-FLT-DEDUP-01] Hybrid Anti-Stacking Deduplication (Strictly scoped to Points)
        schema_key = f"{theme}_{feature_type}"
        is_point = schema_key in ["places_place", "transit_stop", "addresses_address"]
        
        if is_point:
            group_by_clause = f"theme, type, h3_latlng_to_cell_udf(ST_Y(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))), ST_X(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))), {dedup_h3_resolution}), qgis_misc_str"
        else:
            # Bypass spatial clustering for Polygons/Lines to avoid topological collisions
            group_by_clause = "id, theme, type, qgis_misc_str"

        sql_query = f"""
        WITH pre_filtered AS (
            SELECT * FROM {source_expression} WHERE {full_where}
        ),
        grouped AS (
            SELECT 
                list(id) AS all_ids,
                FIRST(geometry) AS geometry,
                theme,
                type,
                FIRST(version) AS version,
                FIRST(misc) AS misc,
                qgis_misc_str
                {h3_aggs_str}
            FROM pre_filtered
            GROUP BY {group_by_clause}
        ),
        clustered AS (
            SELECT 
                all_ids[1] AS id,
                COALESCE(all_ids[2:], []::VARCHAR[]) AS siblings_ids,
                geometry::GEOMETRY AS geometry, 
                theme,
                type,
                version,
                misc,
                CAST(qgis_misc_str AS VARCHAR) AS qgis_misc_str 
                {h3_cols_str}
            FROM grouped
        )
        SELECT * FROM clustered;
        """
        
        # [GLOBAL-ARC-37] DuckDB Type Preservation (Anti-Type-Erosion)
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        
        if has_cat_key and valid_cat_path:
            self.enforce_strict_categories(output_table_name, valid_cat_path, categories_filter)