# core/logic_step_3.py
import duckdb
import h3

class Step3Processor:
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("INSTALL spatial; LOAD spatial;")

        def _h3_cell_to_boundary_wkt_udf(h3_index_int):
            if h3_index_int is None: return None
            h_str = hex(h3_index_int)[2:] 
            if hasattr(h3, 'cell_to_boundary'): boundary = h3.cell_to_boundary(h_str)
            else: boundary = h3.h3_to_geo_boundary(h_str)
            coords_list = [f"{pt[1]} {pt[0]}" for pt in boundary]
            if coords_list[0] != coords_list[-1]: coords_list.append(coords_list[0])
            return f"POLYGON(({', '.join(coords_list)}))"

        self.conn.create_function("h3_cell_to_boundary_wkt_udf", _h3_cell_to_boundary_wkt_udf, [int], str)

    # --- ACTIVE DATA CONTRACT ---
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

    def verify_schema_types(self, table_name: str, expected_types: dict) -> bool:
        query = f"DESCRIBE {table_name}"
        actual_types = {row[0]: row[1] for row in self.conn.execute(query).fetchall()}
        for col, expected_type in expected_types.items():
            if col not in actual_types or expected_type not in actual_types[col]: return False
        return True

    def verify_row_count(self, table_name: str, expected_count: int) -> bool:
        return self.conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0] == expected_count

    def verify_valid_h3_index(self, table_name: str) -> bool:
        res = self.conn.execute(f"SELECT h3_index FROM {table_name} LIMIT 1").fetchone()
        return res is not None and res[0] > 0

    # --- CORE LOGIC ---
    def process_clipping(self, source_expression: str, output_table_name: str, resolution: int, expected_geom_type: str) -> None:
        h3_col = f"h3_res{resolution}"
        sql_query = f"""
        WITH unnested AS (
            SELECT id, geometry AS master_geom, unnest({h3_col}) AS h3_index
            FROM {source_expression} WHERE {h3_col} IS NOT NULL
        ),
        h3_boundaries AS (
            SELECT id, master_geom, h3_index, ST_Transform(ST_GeomFromText(h3_cell_to_boundary_wkt_udf(h3_index)), 'EPSG:4326', 'EPSG:3812') AS hex_geom_3812
            FROM unnested
        ),
        clipped AS (
            SELECT h3_index, id, ST_Multi(ST_Intersection(master_geom, hex_geom_3812)) AS clipped_geom
            FROM h3_boundaries
        )
        SELECT * FROM clipped WHERE ST_IsEmpty(clipped_geom) = FALSE ORDER BY h3_index;
        """
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")
        self.enforce_strict_multipart_geometry(output_table_name, "clipped_geom", expected_geom_type)