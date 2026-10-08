# core/logic_step_2.py
# VERSION ID: 13
import duckdb
import logging
from typing import List, Optional

from core.udfs_spatial import register_core_spatial_udfs

logger = logging.getLogger(__name__)

class Step2Processor:
    """
    [GLOBAL-ARC-12] Dynamic Semantic & Spatial Filtering Engine.
    Implements Data-Driven category filtering using the SSOT yaml paths.
    """
    
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        # Load spatial extension and register custom UDFs (like h3_latlng_to_cell_udf)
        self.conn.execute("INSTALL spatial; LOAD spatial;")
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
                try:
                    step_val = c["step"]
                except KeyError:
                    step_val = ""
                try:
                    theme_val = c["theme"]
                except KeyError:
                    theme_val = None
                try:
                    type_val = c["type"]
                except KeyError:
                    type_val = None
                    
                if step_val.startswith("Step 0") and theme_val == theme and type_val == feature_type:
                    contract = c
                    break
                    
            if contract:
                try:
                    filter_in = contract["filter_in"]
                    if filter_in:
                        return filter_in
                except KeyError:
                    pass
        except Exception as e:
            logger.warning(f"Failed to dynamically retrieve category path from SSOT for {theme}_{feature_type}: {e}")
        return None

    def process_feature(self, source_expression: str, output_table_name: str, theme: str, feature_type: str, categories_filter: Optional[List[str]] = None, confidence_threshold: float = 0.70, building_min_area_m2: float = 20.0, dedup_h3_resolution: int = 15) -> None:
        
        # [GLOBAL-ARC-14] Empty State Resilience
        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {theme}_{feature_type} in Step 2.")
            try:
                desc = self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
                cols = [r[0] for r in desc]
            except duckdb.BinderException:
                cols = []

            h3_cols = [c for c in cols if c.startswith('h3_res')]
            h3_sql = ", ".join([f"{c}::BIGINT[] AS {c}" for c in h3_cols])

            # [GLOBAL-ARC-37] Strict CRS preservation for GEOMETRY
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
        valid_cat_path = self._get_category_path(theme, feature_type)
        
        # 1. Semantic Filter
        if valid_cat_path and categories_filter and "*" not in categories_filter:
            cat_list = ", ".join([f"'{c}'" for c in categories_filter])
            if theme == "buildings":
                where_clauses.append(f"({valid_cat_path} IN ({cat_list}) OR {valid_cat_path} IS NULL)")
            else:
                where_clauses.append(f"{valid_cat_path} IN ({cat_list})")
        elif categories_filter and "*" not in categories_filter:
            where_clauses.append("1=0")
        else:
            where_clauses.append("1=1")

        # 2. Dynamic Confidence Filter (Introspect if 'misc.confidence' exists in schema)
        has_confidence = False
        try:
            self.conn.execute(f"SELECT misc.confidence FROM {source_expression} LIMIT 0")
            has_confidence = True
        except duckdb.BinderException:
            pass

        if has_confidence:
            where_clauses.append(f"(misc.confidence >= {confidence_threshold} OR misc.confidence IS NULL)")

        # 3. Geometric Filter
        if theme == "buildings" and feature_type == "building":
            where_clauses.append(f"ST_Area(geometry) >= {building_min_area_m2}")

        full_where = " AND ".join(where_clauses)

        try:
            desc = self.conn.execute(f"DESCRIBE SELECT * FROM {source_expression}").fetchall()
            h3_cols = [r[0] for r in desc if r[0].startswith('h3_res')]
            
            # [REG-GEO-04] Intégration chirurgicale de l'extracteur exhaustif H3 (Polyfill + Boundary)
            h3_aggs_list = []
            for c in h3_cols:
                if theme == "buildings" and feature_type == "building" and c == "h3_res9":
                    h3_aggs_list.append(f"FIRST(h3_polygon_to_cells_udf(ST_AsGeoJSON(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84')), 9)) AS {c}")
                else:
                    h3_aggs_list.append(f"FIRST({c}) AS {c}")

            h3_aggs_str = ", ".join(h3_aggs_list)
            if h3_aggs_str: h3_aggs_str = ", " + h3_aggs_str
            
            h3_cols_str = ", ".join(h3_cols)
            if h3_cols_str: h3_cols_str = ", " + h3_cols_str
        except duckdb.BinderException:
            h3_aggs_str, h3_cols_str = "", ""

        # [REG-FLT-DEDUP-01] Hybrid Anti-Stacking Deduplication
        schema_key = f"{theme}_{feature_type}"
        is_point = schema_key in ["places_place", "transit_stop", "addresses_address"]
        
        if is_point:
            group_by_clause = f"theme, type, h3_latlng_to_cell_udf(ST_Y(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))), ST_X(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))), {dedup_h3_resolution}), CAST(to_json(misc) AS VARCHAR)"
        else:
            group_by_clause = "id, theme, type, CAST(to_json(misc) AS VARCHAR)"

        # [GLOBAL-ARC-37] Strict CRS preservation for GEOMETRY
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
                FIRST(misc) AS misc
                {h3_aggs_str}
            FROM pre_filtered
            GROUP BY {group_by_clause}
        ),
        clustered AS (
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
        )
        SELECT * FROM clustered;
        """
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")