# core/logic_step_2.py
import duckdb

class Step2Processor:
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("INSTALL spatial; LOAD spatial;")

    # --- ACTIVE DATA CONTRACTS ---
    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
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
            raise ValueError(f"Geometry Contract Violation in '{table_name}': Expected strictly {expected_type.upper()}, but found {types}.")

    def enforce_strict_categories(self, table_name: str, column_path: str, categories: list[str] | None) -> None:
        if not categories or "*" in categories: return
        cat_sql = ", ".join([f"'{c}'" for c in categories])
        query = f"SELECT COUNT(*) FROM {table_name} WHERE {column_path} NOT IN ({cat_sql})"
        violations = self.conn.execute(query).fetchone()[0]
        if violations > 0:
            raise ValueError(f"Semantic Contract Violation in '{table_name}': Found {violations} row(s) with unauthorized categories.")

    def verify_row_count(self, table_name: str, expected_count: int) -> bool:
        return self.conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0] == expected_count

    def verify_survival(self, table_name: str, expected_id: str) -> bool:
        res = self.conn.execute(f"SELECT id FROM {table_name} WHERE id = '{expected_id}'").fetchall()
        return len(res) == 1

    def verify_elimination(self, table_name: str, unexpected_id: str) -> bool:
        res = self.conn.execute(f"SELECT id FROM {table_name} WHERE id = '{unexpected_id}'").fetchall()
        return len(res) == 0

    # --- CORE LOGIC ---
    def _build_category_predicate(self, categories_filter: list[str] | None, column_path: str) -> str:
        if not categories_filter or "*" in categories_filter: return ""
        return f"AND {column_path} IN ({', '.join([f'{chr(39)}{c}{chr(39)}' for c in categories_filter])})"

    def process_buildings(self, source_expression: str, output_table_name: str, categories_filter: list[str] | None = None, confidence_threshold: float = 0.70) -> None:
        category_predicate = self._build_category_predicate(categories_filter, "misc['class']")
        sql_query = f"SELECT * FROM {source_expression} WHERE ST_Area(geometry) >= 20.0 {category_predicate};"
        
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", "MULTIPOLYGON")
        self.enforce_strict_categories(output_table_name, "misc['class']", categories_filter)

    def process_transportation(self, source_expression: str, output_table_name: str, categories_filter: list[str] | None = None, confidence_threshold: float = 0.70) -> None:
        category_predicate = self._build_category_predicate(categories_filter, "misc['class']")
        sql_query = f"SELECT * FROM {source_expression} WHERE 1=1 {category_predicate};"
        
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", "MULTILINESTRING")
        self.enforce_strict_categories(output_table_name, "misc['class']", categories_filter)

    def process_places(self, source_expression: str, output_table_name: str, categories_filter: list[str] | None = None, confidence_threshold: float = 0.70) -> None:
        category_predicate = self._build_category_predicate(categories_filter, "misc['categories']['primary']")
        sql_query = f"SELECT * FROM {source_expression} WHERE misc['confidence'] >= {confidence_threshold} {category_predicate};"
        
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        self.enforce_strict_multipart_geometry(output_table_name, "geometry", "MULTIPOINT")
        self.enforce_strict_categories(output_table_name, "misc['categories']['primary']", categories_filter)