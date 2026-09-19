# core/logic_step_3.py
# VERSION ID: P9L2M
import duckdb
import h3
import time
import logging
import psutil

logger = logging.getLogger(__name__)

class Step3Processor:
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Bind the current class instance to the isolated DuckDB connection.
        2. Force-load geospatial capabilities into memory.
        3. Define a Python UDF to translate an integer H3 cell into a WKT polygon boundary.
        4. Register the UDF natively into DuckDB to empower spatial SQL operations.
        """
        # 1. Bind the current class instance to the isolated DuckDB connection.
        self.conn = conn
        # 2. Force-load geospatial capabilities into memory.
        self.conn.execute("INSTALL spatial; LOAD spatial;")

        # 3. Define a Python UDF to translate an integer H3 cell into a WKT polygon boundary.
        def _h3_cell_to_boundary_wkt_udf(h3_index_int):
            if h3_index_int is None: return None
            try:
                h_str = hex(h3_index_int)[2:] 
                if hasattr(h3, 'cell_to_boundary'): boundary = h3.cell_to_boundary(h_str)
                else: boundary = h3.h3_to_geo_boundary(h_str)
                coords_list = [f"{pt[1]} {pt[0]}" for pt in boundary]
                if coords_list[0] != coords_list[-1]: coords_list.append(coords_list[0])
                return f"POLYGON(({', '.join(coords_list)}))"
            except Exception:
                return None

        # 4. Register the UDF natively into DuckDB to empower spatial SQL operations.
        self.conn.create_function("h3_cell_to_boundary_wkt_udf", _h3_cell_to_boundary_wkt_udf, [int], str, null_handling="special")

    def _log_perf(self, stage: str, start_time: float, schema_context: str) -> float:
        """
        [GLOBAL-ARC-18] Granular Memory and Performance Tracking.
        
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Calculate elapsed time since provided start marker.
        2. Probe system for current Resident Set Size (RSS) memory utilization.
        3. Emit standard logger info containing schema context, operation stage, time, and RAM footprint.
        4. Return the current timestamp to serve as the baseline for the next operation.
        """
        elapsed = time.time() - start_time
        mem_mb = psutil.Process().memory_info().rss / (1024 * 1024)
        logger.info(f"   📊 [{schema_context}] {stage} completed in {elapsed:.2f}s | RAM: {mem_mb:.1f} MB")
        return time.time()

    # --- ACTIVE DATA CONTRACT ---
    def enforce_strict_multipart_geometry(self, table_name: str, geom_col: str, expected_type: str) -> None:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Bypass validation if target type is universally 'GEOMETRY'.
        2. Query distinct actual geometry types from the processed table.
        3. Translate integer WKB types into human-readable definitions.
        4. Raise a ValueError if any fragments violate the mandated MULTI* standard.
        """
        # 1. Bypass validation if target type is universally 'GEOMETRY'.
        if expected_type.upper() == "GEOMETRY": return
        
        # 2. Query distinct actual geometry types from the processed table.
        query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
        rows = self.conn.execute(query).fetchall()
        if not rows: return
        
        # 3. Translate integer WKB types into human-readable definitions.
        types = []
        wkb_mapping = {1: 'POINT', 2: 'LINESTRING', 3: 'POLYGON', 4: 'MULTIPOINT', 5: 'MULTILINESTRING', 6: 'MULTIPOLYGON', 7: 'GEOMETRYCOLLECTION'}
        for row in rows:
            val = row[0]
            if isinstance(val, int):
                types.append(wkb_mapping.get(val % 1000, str(val)).upper())
            elif val is not None:
                types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
                
        # 4. Raise a ValueError if any fragments violate the mandated MULTI* standard.
        types = list(set(types))
        if len(types) > 1 or (types and types[0] != expected_type.upper()):
            raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")

    def verify_schema_types(self, table_name: str, expected_types: dict) -> bool:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Describe table to acquire active column types.
        2. Verify that expected keys exist and map to the exact data types requested.
        """
        # 1. Describe table to acquire active column types.
        query = f"DESCRIBE {table_name}"
        actual_types = {row[0]: row[1] for row in self.conn.execute(query).fetchall()}
        # 2. Verify that expected keys exist and map to the exact data types requested.
        for col, expected_type in expected_types.items():
            if col not in actual_types or expected_type not in actual_types[col]: return False
        return True

    def verify_row_count(self, table_name: str, expected_count: int) -> bool:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Fetch table length dynamically and evaluate equality.
        """
        # 1. Fetch table length dynamically and evaluate equality.
        return self.conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0] == expected_count

    def verify_valid_h3_index(self, table_name: str) -> bool:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Probe the first available H3 index to ensure integer casting was successful.
        """
        # 1. Probe the first available H3 index to ensure integer casting was successful.
        res = self.conn.execute(f"SELECT h3_index FROM {table_name} LIMIT 1").fetchone()
        return res is not None and res[0] > 0

    # --- CORE LOGIC ---
    def process_clipping(self, source_expression: str, output_table_name: str, resolution: int, expected_geom_type: str, prune_area: float = 1.0, prune_length: float = 0.1) -> None:
        """
        [GLOBAL-DOC-2] Algorithmic workflow:
        1. Perform runtime introspection to determine if incoming geometry is read as BLOB or native GEOMETRY.
        2. Construct dynamic geometry hydration expression to prevent Binder exceptions.
        3. Materialize nested processing logic (Unnesting, UDF boundaries, Surgical intersection) into Temp Tables for memory tracing.
        4. Execute SQL table creation filtering out fragments resolving to empty intersections or micro-debris [REG-GEO-PRN-01].
        5. Enforce strict geometric schema compliance on the new fragments.
        """
        context_id = output_table_name.replace("tmp_clipped_", "")
        t0 = time.time()

        # 1. Perform runtime introspection to determine if incoming geometry is read as BLOB or native GEOMETRY.
        # [GLOBAL-ARC-13] Dynamic Parquet Hydration via Python Introspection
        desc_info = self.conn.execute(f"DESCRIBE SELECT geometry FROM {source_expression}").fetchone()
        col_type = desc_info[1].upper() if desc_info else "GEOMETRY"
        
        # 2. Construct dynamic geometry hydration expression to prevent Binder exceptions.
        geom_expr = "ST_GeomFromWKB(geometry)" if "BLOB" in col_type else "geometry"
        h3_col = f"h3_res{resolution}"
        
        # 3. Materialize nested processing logic into Temp Tables for memory tracing.
        # [REG-H3-CLIP-XX] Spatial 1-N Unnesting
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_unnest_{output_table_name} AS 
            SELECT id, {geom_expr} AS master_geom, unnest({h3_col}) AS h3_index
            FROM {source_expression} WHERE {h3_col} IS NOT NULL
        """)
        t0 = self._log_perf("1. Array Unnesting", t0, context_id)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_bounds_{output_table_name} AS 
            SELECT id, master_geom, h3_index, 
                   ST_Transform(ST_GeomFromText(h3_cell_to_boundary_wkt_udf(h3_index)), 'OGC:CRS84', 'EPSG:3812') AS hex_geom_3812
            FROM tmp_unnest_{output_table_name}
        """)
        t0 = self._log_perf("2. Hex Boundaries & Reprojection", t0, context_id)

        # 4. Execute SQL table creation filtering out fragments resolving to empty intersections or micro-debris.
        # [REG-H3-SCH-02] Lightweight Clipped Table Schema definition
        # [REG-GEO-PRN-01] Micro-debris pruning thresholds post-intersection
        pruning_filter = "ST_IsEmpty(clipped_geom) = FALSE"
        if "POLYGON" in expected_geom_type.upper():
            pruning_filter += f" AND ST_Area(clipped_geom) >= {prune_area}"
        elif "LINE" in expected_geom_type.upper():
            pruning_filter += f" AND ST_Length(clipped_geom) >= {prune_length}"

        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS 
            WITH intersected AS (
                SELECT h3_index, id, ST_Multi(ST_Intersection(master_geom, hex_geom_3812)) AS clipped_geom
                FROM tmp_bounds_{output_table_name}
            )
            SELECT h3_index, id, clipped_geom 
            FROM intersected
            WHERE {pruning_filter}
            ORDER BY h3_index
        """)
        self._log_perf("3. Surgical Clipping, Pruning & Assembly", t0, context_id)
        
        # 5. Enforce strict geometric schema compliance on the new fragments.
        self.enforce_strict_multipart_geometry(output_table_name, "clipped_geom", expected_geom_type)
