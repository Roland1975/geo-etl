# core/logic_step_2.py
# VERSION ID: LGC41
import duckdb
import logging
from typing import List, Optional
from core.udfs_spatial import _h3_latlng_to_cell_udf

logger = logging.getLogger(__name__)

class Step2Processor:
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("INSTALL spatial; LOAD spatial;")
        self._register_udfs()

    def _register_udfs(self) -> None:
        self.conn.create_function("h3_latlng_to_cell_udf", _h3_latlng_to_cell_udf, [float, float, int], int, null_handling="special") # type: ignore

    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
        if expected_type.upper() == "GEOMETRY": return
        
        query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
        rows = self.conn.execute(query).fetchall()
        if not rows: return
        
        types = []
        wkb_mapping = {1: 'POINT', 2: 'LINESTRING', 3: 'POLYGON', 4: 'MULTIPOINT', 5: 'MULTILINESTRING', 6: 'MULTIPOLYGON', 7: 'GEOMETRYCOLLECTION'}
        for row in rows:
            val = row[0]
            if isinstance(val, int):
                types.append(wkb_mapping.get(val % 1000, str(val)).upper())
            elif val is not None:
                types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
                
        types = list(set(types))
        if len(types) > 1 or (types and types[0] != expected_type.upper()):
            raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")

    def verify_row_count(self, table_name: str, expected_count: int) -> bool:
        res = self.conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        return count == expected_count

    def verify_survival(self, table_name: str, expected_id: str) -> bool:
        res = self.conn.execute(f"SELECT id FROM {table_name} WHERE id = '{expected_id}'").fetchall()
        return len(res) == 1

    def verify_elimination(self, table_name: str, unexpected_id: str) -> bool:
        res = self.conn.execute(f"SELECT id FROM {table_name} WHERE id = '{unexpected_id}'").fetchall()
        return len(res) == 0

    def enforce_strict_categories(self, table_name: str, column_path: str, categories: Optional[List[str]]) -> None:
        if not categories or "*" in categories: return
        cat_sql = ", ".join([f"'{c}'" for c in categories])
        query = f"SELECT COUNT(*) FROM {table_name} WHERE {column_path} NOT IN ({cat_sql}) AND {column_path} IS NOT NULL"
        res = self.conn.execute(query).fetchone()
        violations = res[0] if res else 0
        if violations > 0:
            raise ValueError(f"[REG-FLT-SEM-01] Semantic Violation in '{table_name}': {violations} rows with unauthorized categories.")

    def _get_category_path(self, theme: str, feature_type: str) -> Optional[str]:
        schema_key = f"{theme}_{feature_type}"
        paths = {
            "places_place": "misc['categories']['primary']",
            "buildings_building": "misc['class']",
            "buildings_building_part": None,
            "transportation_segment": "misc['class']",
            "transportation_connector": None,
            "base_land_use": "misc['class']",
            "base_land": "misc['class']",
            "base_land_cover": "misc['subtype']",
            "base_water": "misc['class']",
            "base_bathymetry": None,
            "base_infrastructure": "misc['class']",
            "divisions_division": "misc['subtype']",
            "divisions_division_area": "misc['subtype']",
            "divisions_division_boundary": "misc['subtype']",
            "addresses_address": None
        }
        return paths.get(schema_key, "misc['class']")

    def process_feature(self, source_expression: str, output_table_name: str, theme: str, feature_type: str, categories_filter: Optional[List[str]] = None, confidence_threshold: float = 0.70) -> None:
        cat_path = self._get_category_path(theme, feature_type)
        where_clauses = []
        has_cat_key = False
        
        if cat_path and categories_filter and "*" not in categories_filter:
            try:
                self.conn.execute(f"SELECT {cat_path} FROM {source_expression} LIMIT 1")
                cat_list = ", ".join([f"'{c}'" for c in categories_filter])
                
                if theme == "buildings":
                    where_clauses.append(f"({cat_path} IN ({cat_list}) OR {cat_path} IS NULL)")
                else:
                    where_clauses.append(f"{cat_path} IN ({cat_list})")
                
                has_cat_key = True
            except duckdb.BinderException:
                where_clauses.append("1=0")
        else:
            where_clauses.append("1=1")
        
        try:
            self.conn.execute(f"SELECT misc['confidence'] FROM {source_expression} LIMIT 1")
            # [REG-PLC-QUAL-01] Confidence Filter
            where_clauses.append(f"try_cast(misc['confidence'] AS FLOAT) >= {confidence_threshold}")
        except duckdb.BinderException:
            pass

        if theme == "buildings" and feature_type == "building":
            # [REG-FLT-GEO-01] Geometric Pruning
            where_clauses.append("ST_Area(geometry) >= 20.0")

        full_where = " AND ".join(where_clauses)
        
        # Discover dynamic H3 resolutions present in the input to aggregate them properly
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

        # [REG-FLT-DEDUP-01] Hybrid Anti-Stacking Deduplication
        # Splitting into grouped vs clustered CTEs cleanly circumvents nested aggregate BinderExceptions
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
            GROUP BY 
                theme, 
                type, 
                h3_latlng_to_cell_udf(ST_Y(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))), ST_X(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))), 15),
                qgis_misc_str
        ),
        clustered AS (
            SELECT 
                all_ids[1] AS id,
                COALESCE(all_ids[2:], []::VARCHAR[]) AS siblings_ids,
                geometry,
                theme,
                type,
                version,
                misc,
                qgis_misc_str
                {h3_cols_str}
            FROM grouped
        )
        SELECT * FROM clustered;
        """
        
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        
        if has_cat_key and cat_path:
            self.enforce_strict_categories(output_table_name, cat_path, categories_filter)