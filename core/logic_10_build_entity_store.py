# core/logic_10_build_entity_store.py
# VERSION ID: 21
import math
import uuid
import shutil
import tempfile
import multiprocessing
import concurrent.futures
import duckdb
import logging
import time
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import pyarrow as pa

from core.udfs_spatial import register_core_spatial_udfs
from core.utils_execution import log_perf
from core.utils_assertions import enforce_strict_multipart_geometry
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class SpatialIndexingProcessor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for all schemas.
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Exploits vectorized PyArrow spatial & H3 UDFs.
    [GLOBAL-ARC-42] & [GLOBAL-ARC-48] Destroys the Python GIL via ProcessPoolExecutor ('spawn')
    for H3 indexing across all topologies while confining each worker to 1 C++ thread.
    [GLOBAL-ARC-44] Zero-RAM Reduce via virtual VIEW.
    [REG-GEO-04] Computes exhaustive H3 polyfill + boundary/line vertex tracing directly from WGS84 WKB.
    """

    SCHEMA_MAPPING: Dict[str, Dict[str, str]] = {
        "addresses_address": {"geom": "MULTIPOINT", "strategy": "point"},
        "base_land_use": {"geom": "MULTIPOLYGON", "strategy": "polygon"},
        "base_water": {"geom": "GEOMETRY", "strategy": "mixed"},
        "buildings_building": {"geom": "MULTIPOLYGON", "strategy": "polygon"},
        "places_place": {"geom": "MULTIPOINT", "strategy": "point"},
        "transportation_segment": {"geom": "MULTILINESTRING", "strategy": "line"},
        "transit_stop": {"geom": "MULTIPOINT", "strategy": "point"},
        "transit_route": {"geom": "MULTILINESTRING", "strategy": "line"}
    }

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        toi_bbox: List[float],
        h3_resolutions: List[int],
        segmentize_step_m: float = 5.0,
        config: Optional[Dict[str, Any]] = None
    ):
        self.conn = conn
        self.toi_bbox = toi_bbox
        self.h3_resolutions = h3_resolutions
        self.segmentize_step_m = segmentize_step_m
        if config is not None:
            self.config: Dict[str, Any] = dict(config)
        else:
            from config.settings import CONFIG
            self.config = dict(CONFIG)

        self._temp_dirs: List[Path] = []
        self.conn.execute("LOAD spatial;")
        register_core_spatial_udfs(self.conn)

    def cleanup(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    def _create_empty_output(self, source_expression: str, output_table_name: str, stream_view: bool) -> None:
        h3_cols_empty = [f"[]::BIGINT[] AS h3_res{res_val}" for res_val in self.h3_resolutions]
        h3_sql = ", ".join(h3_cols_empty)
        entity_kw = "VIEW" if stream_view else "TABLE"

        # [GLOBAL-ARC-37] Strict CRS preservation for GEOMETRY
        self.conn.execute(f"""
            CREATE {entity_kw} {output_table_name} AS
            SELECT
                id::VARCHAR AS id,
                NULL::GEOMETRY('EPSG:3812') AS geometry,
                theme::VARCHAR AS theme,
                type::VARCHAR AS type,
                version::INTEGER AS version,
                misc,
                {h3_sql}
            FROM {source_expression}
            WHERE 1=0
        """)

    @staticmethod
    def _process_chunk(
        batch_ids: List[int],
        chunk_id: int,
        config: Dict[str, Any],
        prepped_expr: str,
        chunks_dir: Path,
        strategy: str,
        h3_resolutions: List[int],
        segmentize_step_m: float,
        schema_key: str
    ) -> Tuple[int, int]:
        try:
            pa.set_cpu_count(1)
            pa.set_io_thread_count(1)
        except Exception:
            pass

        from core.engine import get_duckdb_connection
        conn_thread = get_duckdb_connection(config, context_id=f"idx_worker_{schema_key}_{chunk_id}")

        try:
            conn_thread.execute("LOAD spatial;")
            conn_thread.execute("PRAGMA disable_progress_bar;")
            register_core_spatial_udfs(conn_thread)

            try:
                row_group_size = int(config["global.parquet_row_group_size"])
            except KeyError as e:
                raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")

            batch_ids_str = ", ".join(str(b) for b in batch_ids)
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"

            if strategy == "line":
                h3_agg_cols = [
                    f"list(DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {res})) AS h3_res{res}"
                    for res in h3_resolutions
                ]
                h3_select_cols = [f"h.h3_res{res}" for res in h3_resolutions]

                conn_thread.execute(f"""
                    CREATE TEMP TABLE tmp_chunk_lines AS
                    SELECT id, geometry, theme, type, version, misc
                    FROM {prepped_expr}
                    WHERE batch_id IN ({batch_ids_str})
                """)

                conn_thread.execute(f"""
                    CREATE TEMP TABLE tmp_chunk_densified AS
                    SELECT id, ST_GeomFromWKB(ST_Segmentize_UDF(ST_AsWKB(geometry), {segmentize_step_m})) AS geom_densified
                    FROM tmp_chunk_lines
                """)

                conn_thread.execute("""
                    CREATE TEMP TABLE tmp_chunk_unnested AS
                    SELECT id, ST_Transform(ST_GeomFromWKB(unnest(ST_DumpPoints_UDF(ST_AsWKB(geom_densified)))), 'EPSG:3812', 'OGC:CRS84') AS pt_wgs84
                    FROM tmp_chunk_densified
                """)
                conn_thread.execute("DROP TABLE IF EXISTS tmp_chunk_densified")

                conn_thread.execute(f"""
                    CREATE TEMP TABLE tmp_chunk_h3 AS
                    SELECT id, {", ".join(h3_agg_cols)}
                    FROM tmp_chunk_unnested
                    GROUP BY id
                """)
                conn_thread.execute("DROP TABLE IF EXISTS tmp_chunk_unnested")

                res_cnt = conn_thread.execute("SELECT COUNT(*) FROM tmp_chunk_lines").fetchone()
                num_rows = int(res_cnt[0]) if res_cnt else 0

                conn_thread.execute(f"""
                    COPY (
                        SELECT
                            s.id,
                            s.geometry::GEOMETRY('EPSG:3812') AS geometry,
                            s.theme,
                            s.type,
                            s.version,
                            s.misc,
                            {", ".join(h3_select_cols)}
                        FROM tmp_chunk_lines s
                        LEFT JOIN tmp_chunk_h3 h ON s.id = h.id
                    ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
                """)
                return chunk_id, num_rows

            elif strategy == "point":
                h3_cols_sql = ", ".join([
                    f"[h3_latlng_to_cell_udf(pt_lat, pt_lon, {res})] AS h3_res{res}"
                    for res in h3_resolutions
                ])
            else:
                h3_cols_sql = ", ".join([
                    f"h3_polygon_wkb_to_cells_udf(clipped_wkb, {res}) AS h3_res{res}"
                    for res in h3_resolutions
                ])

            res_cnt = conn_thread.execute(
                f"SELECT COUNT(*) FROM {prepped_expr} WHERE batch_id IN ({batch_ids_str})"
            ).fetchone()
            num_rows = int(res_cnt[0]) if res_cnt else 0

            conn_thread.execute(f"""
                COPY (
                    SELECT
                        id,
                        geometry::GEOMETRY('EPSG:3812') AS geometry,
                        theme,
                        type,
                        version,
                        misc,
                        {h3_cols_sql}
                    FROM {prepped_expr}
                    WHERE batch_id IN ({batch_ids_str})
                ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """)
            return chunk_id, num_rows

        finally:
            conn_thread.close()

    def process_feature(
        self,
        source_expression: str,
        output_table_name: str,
        theme: str,
        feature_type: str,
        stream_view: bool = False
    ) -> None:
        schema_key = f"{theme}_{feature_type}"

        try:
            mapping = self.SCHEMA_MAPPING[schema_key]
        except KeyError:
            mapping = {"geom": "GEOMETRY", "strategy": "mixed"}

        strategy = mapping["strategy"]

        # [GLOBAL-ARC-14] Empty State Resilience
        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Spatial Indexing phase.")
            self._create_empty_output(source_expression, output_table_name, stream_view)
            return

        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        bbox_wkt = (
            f"POLYGON(({min_lon} {min_lat}, {min_lon} {max_lat}, "
            f"{max_lon} {max_lat}, {max_lon} {min_lat}, {min_lon} {min_lat}))"
        )

        geom_filter = ""
        if "POLYGON" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('POLYGON', 'MULTIPOLYGON')"
        elif "LINE" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('LINESTRING', 'MULTILINESTRING')"
        elif "POINT" in mapping["geom"]:
            geom_filter = "AND ST_GeometryType(clipped_wgs84) IN ('POINT', 'MULTIPOINT')"

        t0 = time.time()

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_filtered_{schema_key} AS
            SELECT *
            FROM {source_expression}
            WHERE ST_XMax(geometry) >= {min_lon} AND ST_XMin(geometry) <= {max_lon}
              AND ST_YMax(geometry) >= {min_lat} AND ST_YMin(geometry) <= {max_lat}
        """)
        t0 = log_perf("1. Spatial Pre-Filtering", t0, schema_key, conn=self.conn)

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_intersected_{schema_key} AS
            SELECT id, theme, type, version, misc,
                ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84
            FROM tmp_filtered_{schema_key}
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_filtered_{schema_key}")
        t0 = log_perf("2. Spatial Intersection", t0, schema_key, conn=self.conn)

        if strategy == "point":
            extra_projection = (
                ", ST_Y(ST_Centroid(clipped_wgs84)) AS pt_lat, "
                "ST_X(ST_Centroid(clipped_wgs84)) AS pt_lon"
            )
        elif strategy == "line":
            extra_projection = ""
        else:
            extra_projection = ", ST_AsWKB(clipped_wgs84) AS clipped_wkb"

        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_reprojected_{schema_key} AS
            SELECT
                id,
                ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812')::GEOMETRY('EPSG:3812') AS geometry,
                theme,
                type,
                version,
                misc
                {extra_projection}
            FROM tmp_intersected_{schema_key}
            WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter}
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_intersected_{schema_key}")
        t0 = log_perf("3. Reprojection", t0, schema_key, conn=self.conn)

        res_reproj = self.conn.execute(f"SELECT COUNT(*) FROM tmp_reprojected_{schema_key}").fetchone()
        total_rows = int(res_reproj[0]) if res_reproj else 0
        if total_rows == 0:
            self.conn.execute(f"DROP TABLE IF EXISTS tmp_reprojected_{schema_key}")
            self._create_empty_output(source_expression, output_table_name, stream_view)
            return

        try:
            max_workers = int(self.config["global.cpu_max_workers"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit CPU hardware constraint for execution: {e}")
            raise e

        is_main_process = multiprocessing.current_process().name == "MainProcess"
        if not is_main_process or total_rows < 200 or max_workers <= 1:
            num_batches = 1
        else:
            num_batches = max(1, min(max_workers, math.ceil(total_rows / 200)))

        root_temp_dir = Path(tempfile.gettempdir()) / f"idx_chunks_{schema_key}_{uuid.uuid4().hex[:8]}"
        root_temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(root_temp_dir)

        chunks_dir = root_temp_dir / "chunks"
        chunks_dir.mkdir(exist_ok=True)

        prepped_parquet = root_temp_dir / f"prepped_{schema_key}.parquet"
        self.conn.execute(f"""
            COPY (
                SELECT
                    CAST((row_number() OVER () - 1) % {num_batches} AS INTEGER) AS batch_id,
                    *
                FROM tmp_reprojected_{schema_key}
                ORDER BY batch_id
            ) TO '{prepped_parquet.as_posix()}' (FORMAT PARQUET)
        """)
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_reprojected_{schema_key}")
        prepped_expr = f"read_parquet('{prepped_parquet.as_posix()}')"

        batches = [[b] for b in range(num_batches)]

        if num_batches == 1:
            self._process_chunk(
                batches[0],
                0,
                dict(self.config),
                prepped_expr,
                chunks_dir,
                strategy,
                self.h3_resolutions,
                self.segmentize_step_m,
                schema_key
            )
        else:
            telemetry_str = format_dual_docker_telemetry()
            logger.info(
                f"       -> Spatial Partitioning [{schema_key}]: Splitting {total_rows} features "
                f"across {num_batches} spawn worker processes (Max CPU Workers: {max_workers})... | {telemetry_str}"
            )
            mp_ctx = multiprocessing.get_context("spawn")
            with concurrent.futures.ProcessPoolExecutor(max_workers=num_batches, mp_context=mp_ctx) as executor:
                futures_map = {}
                for chunk_id, batch in enumerate(batches):
                    future = executor.submit(
                        self._process_chunk,
                        batch,
                        chunk_id,
                        dict(self.config),
                        prepped_expr,
                        chunks_dir,
                        strategy,
                        self.h3_resolutions,
                        self.segmentize_step_m,
                        schema_key
                    )
                    futures_map[future] = chunk_id

                for future in concurrent.futures.as_completed(futures_map):
                    try:
                        future.result()
                    except Exception as e:
                        logger.error(f"[GLOBAL-ARC-27] Critical Error in Spatial Indexing Worker for {schema_key}: {e}")
                        logger.warning("🚨 [GLOBAL-ARC-27] Terminating pending indexing processes to prevent cascading failure...")
                        for f in futures_map.keys():
                            f.cancel()
                        executor.shutdown(wait=False, cancel_futures=True)
                        raise e

        if prepped_parquet.exists():
            prepped_parquet.unlink(missing_ok=True)

        h3_select_str = ", ".join([f"h3_res{res}::BIGINT[] AS h3_res{res}" for res in self.h3_resolutions])
        view_name = output_table_name if stream_view else f"tmp_view_{output_table_name}"

        # [GLOBAL-ARC-37] & [GLOBAL-ARC-44] Zero-RAM virtual VIEW with explicit EPSG:3812 CRS preservation
        self.conn.execute(f"""
            CREATE VIEW {view_name} AS
            SELECT
                id::VARCHAR AS id,
                geometry::GEOMETRY('EPSG:3812') AS geometry,
                theme::VARCHAR AS theme,
                type::VARCHAR AS type,
                version::INTEGER AS version,
                misc,
                {h3_select_str}
            FROM read_parquet('{chunks_dir.as_posix()}/chunk_*.parquet')
        """)

        if not stream_view:
            self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT * FROM {view_name}")
            self.conn.execute(f"DROP VIEW IF EXISTS {view_name}")
            self.cleanup()

        log_perf("4. Vectorized H3 Indexing", t0, schema_key, conn=self.conn)
        enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", mapping["geom"])