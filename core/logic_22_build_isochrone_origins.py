# core/logic_22_build_isochrone_origins.py
# VERSION ID: 07

import time
import logging
from typing import Dict, Optional, Any, List, Set, Iterable, Callable, Tuple
import duckdb
import h3
import pyarrow as pa

from core.base_processor import BaseMapReduceProcessor
from core.udfs_h3_indexing import _LATLNG_TO_CELL, _CELL_TO_LATLNG
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


def _get_h3_ring(center_hex: str, k: int) -> Iterable[Any]:
    if hasattr(h3, "grid_ring"):
        return h3.grid_ring(center_hex, k)
    if hasattr(h3, "hex_ring"):
        return getattr(h3, "hex_ring")(center_hex, k)
    if hasattr(h3, "grid_disk"):
        return set(h3.grid_disk(center_hex, k)) - set(h3.grid_disk(center_hex, k - 1))
    return set(getattr(h3, "k_ring")(center_hex, k)) - set(getattr(h3, "k_ring")(center_hex, k - 1))


def resolve_anchor_cell(
    macro_cell: int,
    anchor_res: int,
    active_res12_cells: Set[int],
    max_ring: int = 35
) -> int:
    """
    [REG-VAL-04] & [REG-VAL-08] Concentric H3 Ring Search at Resolution 12.
    1. Computes the mathematical WGS84 centroid of macro_cell and maps it to anchor_res (Res 12).
    2. Tests Ring 0: returns immediately if the mathematical center cell is traversed by an eligible network.
    3. Expands concentrically (k = 1, 2, ...) until at least one active Res 12 cell is found.
    4. Selects deterministically by minimum angular distance to the mathematical centroid, then ascending BIGINT.
    """
    c_lat, c_lng = _CELL_TO_LATLNG(hex(macro_cell)[2:])
    raw_c12 = _LATLNG_TO_CELL(c_lat, c_lng, anchor_res)
    c12_int = raw_c12 if isinstance(raw_c12, int) else int(raw_c12, 16)

    if not active_res12_cells or c12_int in active_res12_cells:
        return c12_int

    c12_hex = hex(c12_int)[2:]
    for k in range(1, max_ring + 1):
        try:
            ring_raw = _get_h3_ring(c12_hex, k)
        except Exception:
            continue

        candidates: List[int] = []
        for rc in ring_raw:
            rc_int = rc if isinstance(rc, int) else int(rc, 16)
            if rc_int in active_res12_cells:
                candidates.append(rc_int)

        if candidates:
            def _deterministic_key(cand: int) -> Tuple[float, int]:
                lat, lng = _CELL_TO_LATLNG(hex(cand)[2:])
                dist_sq = round((lat - c_lat) ** 2 + (lng - c_lng) ** 2, 14)
                return (dist_sq, cand)

            return min(candidates, key=_deterministic_key)

    return c12_int


class IsochroneOriginsProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-12], [GLOBAL-ARC-31] & [GLOBAL-ARC-42] Multi-Resolution Routing Origins Engine
    inheriting BaseMapReduceProcessor.
    [REG-VAL-04] & [REG-VAL-08] Anchors each macro-cell (Res 8, 9, 10) onto the real eligible
    transportation/transit network at H3 Resolution 12 via deterministic concentric ring search.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        if "global.origin_anchor_h3_resolution" in self.config:
            self.anchor_res = int(self.config["global.origin_anchor_h3_resolution"])
        else:
            self.anchor_res = 12

        if "alias_25__build_isochrones.habitable_roads_classes" in self.config:
            raw_classes = self.config["alias_25__build_isochrones.habitable_roads_classes"]
            self.habitable_roads_classes = [str(c) for c in raw_classes]
        else:
            self.habitable_roads_classes = ["primary", "secondary", "tertiary", "residential"]

    def extract_active_anchor_cells(
        self,
        source_tables: Dict[str, str],
        anchor_res: Optional[int] = None,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None
    ) -> Set[int]:
        """
        [REG-VAL-04] Extracts the reference set of H3 Res 12 cells traversed by eligible
        habitable roads (primary, secondary, tertiary, residential) and surface transit (tram '0', bus '3').
        """
        active_conn = target_conn if target_conn is not None else self.conn
        res_target = anchor_res if anchor_res is not None else self.anchor_res
        geom_queries: List[str] = []
        classes_sql = ", ".join([f"'{c}'" for c in self.habitable_roads_classes])

        for schema, tbl in source_tables.items():
            try:
                desc = active_conn.execute(f"DESCRIBE SELECT * FROM {tbl}").fetchall()
                cols = [str(r[0]) for r in desc]
            except duckdb.Error:
                continue

            if "geometry" not in cols:
                continue

            wkb_wgs84_expr = """
                CASE
                    WHEN ST_XMin(geometry) >= -180.0 AND ST_XMax(geometry) <= 180.0
                         AND ST_YMin(geometry) >= -90.0 AND ST_YMax(geometry) <= 90.0
                    THEN ST_AsWKB(geometry)
                    ELSE ST_AsWKB(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))
                END
            """

            if schema == "transportation_segment":
                geom_queries.append(f"""
                    SELECT {wkb_wgs84_expr} AS wkb_wgs84
                    FROM {tbl}
                    WHERE geometry IS NOT NULL
                      AND NOT (ST_XMin(geometry) = 0.0 AND ST_YMin(geometry) = 0.0)
                      AND misc['class'] IN ({classes_sql})
                """)
            elif schema == "transit_route":
                geom_queries.append(f"""
                    SELECT {wkb_wgs84_expr} AS wkb_wgs84
                    FROM {tbl}
                    WHERE geometry IS NOT NULL
                      AND NOT (ST_XMin(geometry) = 0.0 AND ST_YMin(geometry) = 0.0)
                      AND COALESCE(CAST(misc['route_type'] AS VARCHAR), '3') IN ('0', '3')
                """)

        if not geom_queries:
            return set()

        unified_geoms = " UNION ALL ".join(geom_queries)
        rows = active_conn.execute(f"""
            SELECT DISTINCT unnest(h3_polygon_wkb_to_cells_udf(wkb_wgs84, {res_target})) AS cell_12
            FROM ({unified_geoms})
            WHERE wkb_wgs84 IS NOT NULL
        """).fetchall()
        return {int(r[0]) for r in rows if r[0] is not None}

    def process_origins(
        self,
        source_tables: Dict[str, str],
        output_table_name: str,
        resolution: int,
        active_res12_cells: Optional[Set[int]] = None,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None
    ) -> None:
        active_conn = target_conn if target_conn is not None else self.conn
        context_id = f"routing_origins_res{resolution}"
        t0 = time.time()
        contract = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")

        if not source_tables:
            logger.warning("[GLOBAL-ARC-14] Empty state detected. No source tables provided for origins.")
            self._create_empty_relation_on(active_conn, output_table_name, contract)
            return

        classes_sql = ", ".join([f"'{c}'" for c in self.habitable_roads_classes])
        h3_col = f"h3_res{resolution}"
        union_queries: List[str] = []

        for schema, tbl in source_tables.items():
            try:
                desc = active_conn.execute(f"DESCRIBE SELECT * FROM {tbl}").fetchall()
                cols = [str(r[0]) for r in desc]
            except duckdb.Error:
                continue

            if h3_col not in cols:
                continue

            if schema == "transportation_segment":
                union_queries.append(f"""
                    SELECT unnest({h3_col}) AS h3_cell, CAST(misc['class'] AS VARCHAR) AS infra_type
                    FROM {tbl}
                    WHERE {h3_col} IS NOT NULL AND misc['class'] IN ({classes_sql})
                """)
            else:
                union_queries.append(f"""
                    SELECT unnest({h3_col}) AS h3_cell,
                           'transit_' || COALESCE(CAST(misc['route_type'] AS VARCHAR), 'route') AS infra_type
                    FROM {tbl}
                    WHERE {h3_col} IS NOT NULL
                """)

        if not union_queries:
            self._create_empty_relation_on(active_conn, output_table_name, contract)
            return

        if active_res12_cells is None:
            active_res12_cells = self.extract_active_anchor_cells(
                source_tables, anchor_res=self.anchor_res, target_conn=active_conn
            )

        eligible_types = self.habitable_roads_classes + ["transit_0", "transit_3", "transit_2", "transit_1", "transit_route"]
        eligible_sql = ", ".join([f"'{t}'" for t in eligible_types])

        grouped_rows = active_conn.execute(f"""
            SELECT
                h3_cell::BIGINT AS origin_h3_cell,
                list(DISTINCT infra_type ORDER BY infra_type) AS infra_types
            FROM ({" UNION ALL ".join(union_queries)})
            WHERE h3_cell IS NOT NULL
            GROUP BY h3_cell
            HAVING list_has_any(list(DISTINCT infra_type), [{eligible_sql}])
            ORDER BY origin_h3_cell
        """).fetchall()

        if not grouped_rows:
            self._create_empty_relation_on(active_conn, output_table_name, contract)
            return

        orig_cells = [int(r[0]) for r in grouped_rows]
        anchor_cells = [resolve_anchor_cell(c, self.anchor_res, active_res12_cells) for c in orig_cells]
        infra_lists = [list(r[1]) if r[1] is not None else [] for r in grouped_rows]

        arrow_tbl = pa.Table.from_arrays(
            [
                pa.array(orig_cells, type=pa.int64()),
                pa.array(anchor_cells, type=pa.int64()),
                pa.array(infra_lists, type=pa.list_(pa.string()))
            ],
            schema=pa.schema([
                pa.field("origin_h3_cell", pa.int64()),
                pa.field("origin_anchor_h3_cell", pa.int64()),
                pa.field("infra_types", pa.list_(pa.string()))
            ])
        )

        view_name = f"tmp_arrow_origins_res{resolution}"
        active_conn.register(view_name, arrow_tbl)
        active_conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT
                origin_h3_cell::BIGINT AS origin_h3_cell,
                origin_anchor_h3_cell::BIGINT AS origin_anchor_h3_cell,
                infra_types::VARCHAR[] AS infra_types
            FROM {view_name}
            ORDER BY origin_h3_cell
        """)
        active_conn.unregister(view_name)
        log_perf(f"1. Deterministic H3 Res {self.anchor_res} Ring-Anchored Origins (Res {resolution})", t0, context_id, conn=active_conn)

    @staticmethod
    def _create_empty_relation_on(conn: duckdb.DuckDBPyConnection, output_name: str, contract: Dict[str, str]) -> None:
        empty_cols = [
            f"[]::{dtype} AS {col}" if dtype.endswith("[]") else f"NULL::{dtype} AS {col}"
            for col, dtype in contract.items()
        ]
        conn.execute(f"CREATE TABLE {output_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0")

    def process_resolutions_concurrently(
        self,
        resolutions: List[int],
        worker_fn: Callable[[List[int], int], None]
    ) -> None:
        cpu_workers = int(self.config["global.cpu_max_workers"]) if "global.cpu_max_workers" in self.config else int(self.config["global.max_threads"])
        batches = [[int(r)] for r in resolutions]
        max_workers = max(1, min(len(batches), cpu_workers))
        self.run_thread_pool(worker_fn, batches, max_workers=max_workers)