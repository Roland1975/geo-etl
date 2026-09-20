# core/logic_step_3.py
# VERSION ID: LGC31
import duckdb
import h3
import time
import logging
import psutil
from typing import Optional, Dict

logger = logging.getLogger(__name__)

class Step3Processor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for Spatial 1-N Clipping.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("INSTALL spatial; LOAD spatial;")

        def _h3_cell_to_boundary_wkt_udf(h3_index_int: Optional[int]) -> Optional[str]:
            if h3_index_int is None: return None
            try:
                h_str = hex(h3_index_int)[2:] 
                if hasattr(h3, 'cell_to_boundary'): 
                    boundary = h3.cell_to_boundary(h_str)
                else: 
                    boundary = h3.h3_to_geo_boundary(h_str)
                
                coords_list = [f"{pt[1]} {pt[0]}" for pt in boundary]
                if coords_list[0] != coords_list[-1]: 
                    coords_list.append(coords_list[0])
                return f"POLYGON(({', '.join(coords_list)}))"
            except Exception as e:
                # [GLOBAL-ARC-27] Strict Error Bubbling
                logger.error(f"UDF Error in H3 boundary generation: {e}")
                raise e

        # [GLOBAL-ARC-16] UDF Null Resilience
        self.conn.create_function("h3_cell_to_boundary_wkt_udf", _h3_cell_to_boundary_wkt_udf, [int], str, null_handling="special") # type: ignore

    def _log_perf(self, stage: str, start_time: float, schema_context: str) -> float:
        elapsed = time.time() - start_time
        mem_mb = psutil.Process().memory_info().rss / (1024 * 1024)
        logger.info(f"   📊 [{schema_context}] {stage} completed in {elapsed:.2f}s | RAM: {mem_mb:.1f} MB")
        return time.time()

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

    def verify_schema_types(self, table_name: str, expected_types: Dict[str, str]) -> bool:
        query = f"DESCRIBE {table_name}"
        actual_types = {row[0]: row[1] for row in self.conn.execute(query).fetchall()}
        for col, expected_type in expected_types.items():
            if col not in actual_types or expected_type not in actual_types[col]: return False
        return True

    def verify_row_count(self, table_name: str, expected_count: int) -> bool:
        res = self.conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        return count == expected_count

    def process_clipping(self, source_expression: str, output_table_name: str, resolution: int, expected_geom_type: str, prune_area: float = 1.0, prune_length: float = 0.1) -> None:
        """
        [REG-GEO-PRN-01] Micro-Debris Pruning applied via robust topological evaluation.
        """
        context_id = output_table_name.replace("tmp_clipped_", "")
        t0 = time.time()

        # [GLOBAL-ARC-13] Blob Hydration Check
        try:
            desc_info = self.conn.execute(f"DESCRIBE SELECT geometry FROM {source_expression}").fetchone()
            col_type = str(desc_info[1]).upper() if desc_info else "GEOMETRY"
        except duckdb.BinderException:
            # [GLOBAL-ARC-14] Empty State Resilience / Missing Table
            logger.warning(f"Table or Geometry missing in {source_expression}. Triggering empty state logic.")
            self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT NULL AS h3_index, NULL AS id, NULL::GEOMETRY AS clipped_geom WHERE 1=0")
            return
            
        geom_expr = "ST_GeomFromWKB(geometry)" if "BLOB" in col_type else "geometry"
        h3_col = f"h3_res{resolution}"
        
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

        # [REG-GEO-PRN-01] Mixed Geometry Topological Filter
        pruning_filter = f"""
            ST_IsEmpty(clipped_geom) = FALSE
            AND (
                CASE 
                    WHEN ST_GeometryType(clipped_geom)::VARCHAR ILIKE '%POLYGON%' THEN ST_Area(clipped_geom) >= {prune_area}
                    WHEN ST_GeometryType(clipped_geom)::VARCHAR ILIKE '%LINESTRING%' THEN ST_Length(clipped_geom) >= {prune_length}
                    ELSE TRUE
                END
            )
        """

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
        
        # [GLOBAL-ARC-10] Enforce Geometry Contract
        self.enforce_strict_multipart_geometry(output_table_name, "clipped_geom", expected_geom_type)