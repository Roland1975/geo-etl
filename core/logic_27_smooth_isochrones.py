# core/logic_27_smooth_isochrones.py
# VERSION ID: 04
import math
import duckdb
import logging
import tempfile
import uuid
import shutil
import multiprocessing
import concurrent.futures
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import pyarrow as pa
import h3
import shapely.geometry
import shapely.wkb

from core.udfs_spatial import parse_hull_profile, register_core_spatial_udfs
from core.udfs_matrix import build_adaptive_hull_arrow_udf
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


def _group_flat_cells_to_multipolygon_arrow(arrow_flat: pa.Table) -> pa.Table:
    """
    [GLOBAL-ARC-32], [GLOBAL-ARC-45] & [GLOBAL-ARC-49]
    Streams a sorted flat H3 table (origin_h3_res10, costing, contour, isochrone_h3_cell)
    and constructs a 1:1 PyArrow Table containing the WGS84 MultiPolygon WKB of H3 cells per origin,
    without using any SQL LIST/ARRAY or UNNEST.
    """
    out_schema = pa.schema([
        pa.field("origin_h3_res10", pa.int64()),
        pa.field("costing", pa.string()),
        pa.field("contour", pa.int32()),
        pa.field("cells_wkb_wgs84", pa.binary()),
    ])

    if arrow_flat.num_rows == 0:
        return pa.Table.from_arrays(
            [
                pa.array([], type=pa.int64()),
                pa.array([], type=pa.string()),
                pa.array([], type=pa.int32()),
                pa.array([], type=pa.binary()),
            ],
            schema=out_schema
        )

    origins = arrow_flat.column("origin_h3_res10").to_pylist()
    costings = arrow_flat.column("costing").to_pylist()
    contours = arrow_flat.column("contour").to_pylist()
    cells = arrow_flat.column("isochrone_h3_cell").to_pylist()

    out_origins: List[int] = []
    out_costings: List[str] = []
    out_contours: List[int] = []
    out_wkbs: List[Optional[bytes]] = []

    poly_cache: Dict[int, shapely.geometry.Polygon] = {}

    def _cell_to_poly(c_int: int) -> Optional[shapely.geometry.Polygon]:
        cached = poly_cache.get(c_int)
        if cached is not None:
            return cached
        try:
            h_str = hex(c_int)[2:]
            boundary = (
                h3.cell_to_boundary(h_str)
                if hasattr(h3, "cell_to_boundary")
                else getattr(h3, "h3_to_geo_boundary")(h_str)
            )
            coords = [(pt[1], pt[0]) for pt in boundary]
            if coords[0] != coords[-1]:
                coords.append(coords[0])
            poly = shapely.geometry.Polygon(coords)
            poly_cache[c_int] = poly
            return poly
        except Exception:
            return None

    current_orig: Optional[int] = None
    current_costing: str = ""
    current_contour: int = 0
    current_polys: List[shapely.geometry.Polygon] = []

    for i in range(len(origins)):
        orig = origins[i]
        cell = cells[i]
        if orig is None or cell is None:
            continue

        orig_int = int(orig)
        if current_orig is not None and orig_int != current_orig:
            if current_polys:
                mp_wkb = shapely.wkb.dumps(shapely.geometry.MultiPolygon(current_polys))
                out_origins.append(current_orig)
                out_costings.append(current_costing)
                out_contours.append(current_contour)
                out_wkbs.append(mp_wkb)
            current_polys = []

        current_orig = orig_int
        current_costing = str(costings[i])
        current_contour = int(contours[i])
        p = _cell_to_poly(int(cell))
        if p is not None:
            current_polys.append(p)

    if current_orig is not None and current_polys:
        mp_wkb = shapely.wkb.dumps(shapely.geometry.MultiPolygon(current_polys))
        out_origins.append(current_orig)
        out_costings.append(current_costing)
        out_contours.append(current_contour)
        out_wkbs.append(mp_wkb)

    poly_cache.clear()

    return pa.Table.from_arrays(
        [
            pa.array(out_origins, type=pa.int64()),
            pa.array(out_costings, type=pa.string()),
            pa.array(out_contours, type=pa.int32()),
            pa.array(out_wkbs, type=pa.binary()),
        ],
        schema=out_schema
    )


class IsochroneSmoothingProcessor:
    """
    [GLOBAL-ARC-47] Alias 27: CPU-Bound Adaptive Morphological Hull Processor.
    [GLOBAL-ARC-32] Computes geom_h3_hull strictly from the H3 cells of Alias 26.
    [GLOBAL-ARC-48] Uses ProcessPoolExecutor (spawn context) to bypass the Python GIL without fork deadlocks.
    [GLOBAL-ARC-49] Uses PyArrow Zero-Copy IPC & type='arrow' UDFs.
    [GLOBAL-ARC-50] Leverages Z-Ordering on origin_h3_res10 for contiguous range partitioning (Zero Duplication).
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]):
        self.conn = conn
        self.config = config
        self.conn.execute("LOAD spatial;")
        register_core_spatial_udfs(self.conn)
        self._temp_dirs: List[Path] = []

    def cleanup(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    @staticmethod
    def _process_chunk(
        batch_origins: List[int],
        chunk_id: int,
        config: Dict[str, Any],
        flat_h3_expr: str,
        chunks_dir: Path,
        method: str,
        ratio: float,
        tolerance: float
    ) -> Tuple[int, int, int]:
        try:
            pa.set_cpu_count(1)
            pa.set_io_thread_count(1)
        except Exception:
            pass

        from core.engine import get_duckdb_connection
        conn_thread = get_duckdb_connection(config, context_id=f"smooth_worker_{chunk_id}")

        try:
            conn_thread.execute("LOAD spatial;")
            conn_thread.execute("PRAGMA disable_progress_bar;")

            hull_arrow_udf = build_adaptive_hull_arrow_udf(method=method, ratio=ratio, tolerance=tolerance)
            try:
                conn_thread.create_function("adaptive_hull_arrow_udf", hull_arrow_udf, [bytes], bytes, type="arrow", null_handling="special")  # type: ignore
            except duckdb.NotImplementedException:
                pass

            try:
                row_group_size = int(config["global.parquet_row_group_size"])
            except KeyError as e:
                raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")

            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"
            conn_thread.execute("""
                CREATE TEMP TABLE tmp_worker_hulls (
                    origin_h3_res10 BIGINT,
                    costing VARCHAR,
                    contour INTEGER,
                    geom_h3_hull GEOMETRY
                )
            """)

            # Process in micro-windows of 50 contiguous origins to bound peak RAM to <15MB per worker
            window_size = 50
            total_hulls = 0
            for i in range(0, len(batch_origins), window_size):
                sub_origins = batch_origins[i:i + window_size]
                min_orig = sub_origins[0]
                max_orig = sub_origins[-1]

                arrow_flat = conn_thread.execute(f"""
                    SELECT
                        origin_h3_res10,
                        costing,
                        contour,
                        isochrone_h3_cell
                    FROM {flat_h3_expr}
                    WHERE origin_h3_res10 >= {min_orig} AND origin_h3_res10 <= {max_orig}
                    ORDER BY origin_h3_res10, isochrone_h3_cell
                """).fetch_arrow_table()

                if arrow_flat.num_rows == 0:
                    continue

                arrow_grouped = _group_flat_cells_to_multipolygon_arrow(arrow_flat)
                conn_thread.register("arrow_grouped_view", arrow_grouped)

                conn_thread.execute("""
                    INSERT INTO tmp_worker_hulls
                    SELECT
                        origin_h3_res10::BIGINT AS origin_h3_res10,
                        costing::VARCHAR AS costing,
                        contour::INTEGER AS contour,
                        ST_Multi(
                            ST_GeomFromWKB(
                                adaptive_hull_arrow_udf(
                                    ST_AsWKB(
                                        ST_Transform(
                                            ST_GeomFromWKB(cells_wkb_wgs84),
                                            'OGC:CRS84',
                                            'EPSG:3812'
                                        )
                                    )
                                )
                            )
                        )::GEOMETRY AS geom_h3_hull
                    FROM arrow_grouped_view
                    WHERE cells_wkb_wgs84 IS NOT NULL
                """)
                conn_thread.unregister("arrow_grouped_view")
                total_hulls += int(arrow_grouped.num_rows)

            conn_thread.execute(f"""
                COPY (
                    SELECT origin_h3_res10, costing, contour, geom_h3_hull
                    FROM tmp_worker_hulls
                    ORDER BY origin_h3_res10, costing, contour
                ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """)

            return chunk_id, len(batch_origins), total_hulls

        finally:
            conn_thread.close()

    def process_smoothing(self, flat_h3_expr: str, output_table_name: str, profile: Dict[str, Any]) -> None:
        try:
            costing = str(profile["mode"])
            contour = int(profile["contour"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing mode or contour in profile: {e}")
            raise e

        hull_cfg = parse_hull_profile(self.config, costing, contour)
        method = str(hull_cfg["method"]).lower()
        ratio = float(hull_cfg["ratio"]) if "ratio" in hull_cfg else 0.0
        tolerance = float(hull_cfg["tolerance"]) if "tolerance" in hull_cfg else 0.0

        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {flat_h3_expr}").fetchone()
        total_rows = res_cnt[0] if res_cnt else 0

        contract = ParquetContractValidator.get_smooth_hull_schema_contract()
        if total_rows == 0:
            empty_cols = []
            for col_name, col_type in contract.items():
                if "GEOMETRY" in col_type:
                    empty_cols.append(f"NULL::GEOMETRY AS {col_name}")
                else:
                    empty_cols.append(f"NULL::{col_type} AS {col_name}")
            self.conn.execute(f"CREATE VIEW {output_table_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0")
            return

        root_temp_dir = Path(tempfile.gettempdir()) / f"smooth_chunks_{uuid.uuid4().hex[:8]}"
        root_temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(root_temp_dir)

        chunks_dir = root_temp_dir / "chunks"
        chunks_dir.mkdir(exist_ok=True)

        origins_query = (
            f"SELECT DISTINCT origin_h3_res10 FROM {flat_h3_expr} "
            f"WHERE origin_h3_res10 IS NOT NULL ORDER BY origin_h3_res10 ASC"
        )
        distinct_origins = [r[0] for r in self.conn.execute(origins_query).fetchall() if r[0] is not None]

        try:
            max_workers = int(self.config["global.cpu_max_workers"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit CPU hardware constraint for execution: {e}")
            raise e

        dynamic_batch_size = max(1, math.ceil(len(distinct_origins) / max_workers))
        batches = [distinct_origins[i:i + dynamic_batch_size] for i in range(0, len(distinct_origins), dynamic_batch_size)]

        telemetry_str = format_dual_docker_telemetry()
        logger.info(
            f"       -> Spatial Partitioning: Splitting Hull Smoothing across {len(distinct_origins)} Z-Ordered origins "
            f"into {len(batches)} contiguous batches of {dynamic_batch_size} (Max CPU Processes: {max_workers})... | {telemetry_str}"
        )

        mp_ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=max_workers, mp_context=mp_ctx) as executor:
            futures_map = {}
            for chunk_id, batch in enumerate(batches):
                future = executor.submit(
                    self._process_chunk,
                    batch,
                    chunk_id,
                    dict(self.config),
                    flat_h3_expr,
                    chunks_dir,
                    method,
                    ratio,
                    tolerance
                )
                futures_map[future] = chunk_id

            for future in concurrent.futures.as_completed(futures_map):
                try:
                    c_id, num_origins, num_rows = future.result()
                    telemetry_str = format_dual_docker_telemetry()
                    logger.info(
                        f"       -> [Worker {c_id}] Flushed {num_origins} origins "
                        f"({num_rows} hulls) to disk... | {telemetry_str}"
                    )
                except Exception as e:
                    logger.error(f"[GLOBAL-ARC-27] Critical Error in Smoothing Process Worker: {e}")
                    logger.warning("🚨 [GLOBAL-ARC-27] Terminating pending smoothing processes to prevent cascading failure...")
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

        logger.info("       -> Registering pure virtual VIEW [GLOBAL-ARC-44] with Deduplication & Z-Ordering [GLOBAL-ARC-50]...")
        self.conn.execute(f"""
            CREATE VIEW {output_table_name} AS
            SELECT
                origin_h3_res10::BIGINT AS origin_h3_res10,
                FIRST(costing)::VARCHAR AS costing,
                FIRST(contour)::INTEGER AS contour,
                FIRST(geom_h3_hull)::GEOMETRY AS geom_h3_hull
            FROM read_parquet('{chunks_dir.as_posix()}/chunk_*.parquet')
            GROUP BY origin_h3_res10
            ORDER BY origin_h3_res10, costing, contour
        """)