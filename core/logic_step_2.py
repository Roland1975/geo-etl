# core/logic_step_2.py
import duckdb
from typing import List, Optional

class Step2Processor:
    """
    [GLOBAL-ARC-12] Dynamic Semantic Filtering Engine.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Bind the class instance to the provided DuckDB connection.
        2. Ensure spatial extensions are loaded into memory.
        """
        # 1. Bind the class instance to the provided DuckDB connection.
        self.conn = conn
        # 2. Ensure spatial extensions are loaded into memory.
        self.conn.execute("INSTALL spatial; LOAD spatial;")

    # --- ACTIVE DATA CONTRACTS & TEST VERIFICATIONS ---
    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Return early if universally mixed GEOMETRY is deliberately expected.
        2. Query distinct geometric types from the generated table.
        3. Standardize and collect human-readable geometry names mapping WKB integers.
        4. Raise ValueError if any deviation from the expected geometric contract is detected.
        """
        # 1. Return early if universally mixed GEOMETRY is deliberately expected.
        if expected_type.upper() == "GEOMETRY": return
        
        # 2. Query distinct geometric types from the generated table.
        query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
        rows = self.conn.execute(query).fetchall()
        if not rows: return
        
        # 3. Standardize and collect human-readable geometry names mapping WKB integers.
        types = []
        wkb_mapping = {1: 'POINT', 2: 'LINESTRING', 3: 'POLYGON', 4: 'MULTIPOINT', 5: 'MULTILINESTRING', 6: 'MULTIPOLYGON', 7: 'GEOMETRYCOLLECTION'}
        for row in rows:
            val = row[0]
            if isinstance(val, int):
                types.append(wkb_mapping.get(val % 1000, str(val)).upper())
            elif val is not None:
                types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
                
        # 4. Raise ValueError if any deviation from the expected geometric contract is detected.
        types = list(set(types))
        if len(types) > 1 or (types and types[0] != expected_type.upper()):
            raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")

    def verify_row_count(self, table_name: str, expected_count: int) -> bool:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Execute count query and return boolean evaluation against expectation.
        """
        # 1. Execute count query and return boolean evaluation against expectation.
        return self.conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0] == expected_count

    def verify_survival(self, table_name: str, expected_id: str) -> bool:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Query table for the specific entity ID and assert it exists.
        """
        # 1. Query table for the specific entity ID and assert it exists.
        res = self.conn.execute(f"SELECT id FROM {table_name} WHERE id = '{expected_id}'").fetchall()
        return len(res) == 1

    def verify_elimination(self, table_name: str, unexpected_id: str) -> bool:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Query table for the specific entity ID and assert it does not exist.
        """
        # 1. Query table for the specific entity ID and assert it does not exist.
        res = self.conn.execute(f"SELECT id FROM {table_name} WHERE id = '{unexpected_id}'").fetchall()
        return len(res) == 0

    def enforce_strict_categories(self, table_name: str, column_path: str, categories: Optional[List[str]]) -> None:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Exit verification if all categories are allowed via wildcard.
        2. Execute an inverse query to count rows possessing unauthorized categories.
        3. Raise exception highlighting semantic pollution if unauthorized rows survive.
        """
        # 1. Exit verification if all categories are allowed via wildcard.
        if not categories or "*" in categories: return
        # 2. Execute an inverse query to count rows possessing unauthorized categories.
        cat_sql = ", ".join([f"'{c}'" for c in categories])
        query = f"SELECT COUNT(*) FROM {table_name} WHERE {column_path} NOT IN ({cat_sql}) AND {column_path} IS NOT NULL"
        violations = self.conn.execute(query).fetchone()[0]
        # 3. Raise exception highlighting semantic pollution if unauthorized rows survive.
        if violations > 0:
            raise ValueError(f"[REG-FLT-SEM-01] Semantic Violation in '{table_name}': {violations} rows with unauthorized categories.")

    # --- CORE DYNAMIC LOGIC ---
    def _get_category_path(self, theme: str, feature_type: str) -> Optional[str]:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Establish exhaustive JSON struct path mappings for the 15 Overture schemas.
        2. Resolve and return the correct dictionary path for the given theme/type pair.
        """
        # 1. Establish exhaustive JSON struct path mappings for the 15 Overture schemas.
        schema_key = f"{theme}_{feature_type}"
        paths = {
            "places_place": "misc['categories']['primary']",
            "buildings_building": "misc['class']",
            "buildings_building_part": "misc['class']",
            "transportation_segment": "misc['class']",
            "transportation_connector": "misc['subtype']",
            "base_land_use": "misc['class']",
            "base_land": "misc['class']",
            "base_land_cover": "misc['class']",
            "base_water": "misc['class']",
            "base_bathymetry": "misc['class']",
            "base_infrastructure": "misc['class']",
            "divisions_division": "misc['subtype']",
            "divisions_division_area": "misc['subtype']",
            "divisions_division_boundary": "misc['subtype']",
            "addresses_address": None
        }
        # 2. Resolve and return the correct dictionary path for the given theme/type pair.
        return paths.get(schema_key, "misc['class']")

    def process_feature(self, source_expression: str, output_table_name: str, theme: str, feature_type: str, categories_filter: Optional[List[str]] = None, confidence_threshold: float = 0.70) -> None:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Resolve the specific semantic categorization key for the target schema.
        2. Apply Semantic Category Filters with safe introspection, gracefully failing to `1=0` if structural keys are missing.
        3. Apply Confidence Filter with safe introspection to drop unreliable entities.
        4. Append spatial geometry rules for specific targets (e.g. Building minimum area).
        5. Compile all accumulated SQL conditions and execute table creation.
        6. Validate strict contract compliance post-creation.
        """
        # 1. Resolve the specific semantic categorization key for the target schema.
        cat_path = self._get_category_path(theme, feature_type)
        where_clauses = []
        has_cat_key = False
        
        # 2. Apply Semantic Category Filters with safe introspection, gracefully failing to `1=0` if structural keys are missing.
        # Enforces [REG-FLT-SEM-01] and [GLOBAL-ARC-15]
        if cat_path and categories_filter and "*" not in categories_filter:
            try:
                self.conn.execute(f"SELECT {cat_path} FROM {source_expression} LIMIT 1")
                cat_list = ", ".join([f"'{c}'" for c in categories_filter])
                
                # [FIX] Overture rarely classifies buildings. Allow NULL values to bypass the strict category filter.
                if theme == "buildings":
                    where_clauses.append(f"({cat_path} IN ({cat_list}) OR {cat_path} IS NULL)")
                else:
                    where_clauses.append(f"{cat_path} IN ({cat_list})")
                
                has_cat_key = True
            except duckdb.BinderException:
                where_clauses.append("1=0")
        else:
            where_clauses.append("1=1")
        
        # 3. Apply Confidence Filter with safe introspection to drop unreliable entities.
        # Enforces [REG-PLC-QUAL-01]
        try:
            self.conn.execute(f"SELECT misc['confidence'] FROM {source_expression} LIMIT 1")
            where_clauses.append(f"try_cast(misc['confidence'] AS FLOAT) >= {confidence_threshold}")
        except duckdb.BinderException:
            pass

        # 4. Append spatial geometry rules for specific targets (e.g. Building minimum area).
        # Enforces [REG-FLT-GEO-01]
        if theme == "buildings" and feature_type == "building":
            where_clauses.append("ST_Area(geometry) >= 20.0")

        # 5. Compile all accumulated SQL conditions and execute table creation.
        full_where = " AND ".join(where_clauses)
        sql_query = f"SELECT * FROM {source_expression} WHERE {full_where};"
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        
        # 6. Validate strict contract compliance post-creation.
        if has_cat_key:
            self.enforce_strict_categories(output_table_name, cat_path, categories_filter)