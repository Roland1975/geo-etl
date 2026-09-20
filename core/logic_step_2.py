# core/logic_step_2.py
# VERSION ID: LGC21
import duckdb
import logging
from typing import List, Optional

logger = logging.getLogger(__name__)

class Step2Processor:
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("INSTALL spatial; LOAD spatial;")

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
                # [GLOBAL-ARC-15] Safe Semantic Introspection
                where_clauses.append("1=0")
        else:
            where_clauses.append("1=1")
        
        try:
            self.conn.execute(f"SELECT misc['confidence'] FROM {source_expression} LIMIT 1")
            where_clauses.append(f"try_cast(misc['confidence'] AS FLOAT) >= {confidence_threshold}")
        except duckdb.BinderException:
            # [GLOBAL-ARC-15] Safe Semantic Introspection
            pass

        if theme == "buildings" and feature_type == "building":
            where_clauses.append("ST_Area(geometry) >= 20.0")

        full_where = " AND ".join(where_clauses)
        sql_query = f"SELECT * FROM {source_expression} WHERE {full_where};"
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        
        if has_cat_key and cat_path:
            self.enforce_strict_categories(output_table_name, cat_path, categories_filter)