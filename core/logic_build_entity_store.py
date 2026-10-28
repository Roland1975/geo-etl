# core/logic_build_entity_store.py
# VERSION ID: 32

import math
import multiprocessing
import duckdb
import logging
import time
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

from core.base_processor import BaseMapReduceProcessor
from core.utils_execution import log_perf
from core.utils_assertions import enforce_strict_multipart_geometry
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class SpatialIndexingProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Dynamic Feature Processing engine inheriting BaseMapReduceProcessor.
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
        toi_bbox: Optional[List[float]] = None,
        h3_resolutions: Optional[List[int]] = None,
        segmentize_step_m: Optional[float] = None,
        config: Optional[Dict[str, Any]] = None,
        building_min_area_m2: Optional[float] = None,
        simplify_tolerance_m: Optional[float] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self.toi_bbox = list(toi_bbox) if toi_bbox is not None else [float(x) for x in self.config["global.toi"]]
        self.h3_resolutions = list(h3_resolutions) if h3_resolutions is not None else [int(r) for r in self.config["global.h3_resolutions"]]
        self.segmentize_step_m = float(segmentize_step_m if segmentize_step_m is not None else self.config["global.segmentize_step_m"])
        self.building_min_area_m2 = float(building_min_area_m2 if building_min_area_m2 is not None else self.config["build_entity_store.building_min_area_m2"])
        self.simplify_tolerance_m = float(simplify_tolerance_m if simplify_tolerance_m is not None else self.config["build_entity_store.simplify_tolerance_m"])

    def _create_empty_output(self, source_expression: str, output_table_name: str, stream_view: bool) -> None:
        h3_sql = ", ".join([f"[]::BIGINT[] AS h3_res{res_val}" for res_val in self.h3_resolutions])
        entity_kw = "VIEW" if stream_view else "TABLE"
        self.conn.execute(f"""
            CREATE {entity_kw} {output_table_name} AS
            SELECT id::VARCHAR AS id, NULL::GEOMETRY('EPSG:3812') AS geometry,
                   theme::VARCHAR AS theme, type::VARCHAR AS type, version::INTEGER AS version,
                   FALSE::BOOLEAN AS has_name, misc, {h3_sql}
            FROM {source_expression} WHERE 1=0
        """)

    @staticmethod
    def _process_chunk(
        batch_ids: List[int], chunk_id: int, config: Dict[str, Any], prepped_expr: str,
        chunks_dir: Path, strategy: str, h3_resolutions: List[int], segmentize_step_m: float, schema_key: str
    ) -> Tuple[int, int]:
        conn_thread, row_group_size = BaseMapReduceProcessor.init_worker_connection(
            config, context_id=f"idx_worker_{schema_key}_{chunk_id}", throttle_pyarrow=True, load_spatial=True, register_udfs=True
        )
        try:
            batch_ids_str = ", ".join(str(b) for b in batch_ids)
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"
            res_cnt = conn_thread.execute(f"SELECT COUNT(*) FROM {prepped_expr} WHERE batch_id IN ({batch_ids_str})").fetchone()
            num_rows = int(res_cnt[0]) if res_cnt else 0

            if strategy == "line":
                line_tpl = Path("core/sql/build_entity_store_line_h3.sql").read_text(encoding="utf-8").strip().rstrip(";")
                h3_agg = ", ".join([f"list(DISTINCT h3_latlng_to_cell_udf(ST_Y(pt_wgs84), ST_X(pt_wgs84), {r})) AS h3_res{r}" for r in h3_resolutions])
                h3_sel = ", ".join([f"h.h3_res{r}" for r in h3_resolutions])
                select_sql = line_tpl.format(
                    prepped_expr=prepped_expr, batch_ids_str=batch_ids_str,
                    segmentize_step_m=segmentize_step_m, h3_agg_cols=h3_agg, h3_select_cols=h3_sel
                )
            else:
                h3_cols_sql = ", ".join([
                    f"[h3_latlng_to_cell_udf(pt_lat, pt_lon, {r})] AS h3_res{r}" if strategy == "point"
                    else f"h3_polygon_wkb_to_cells_udf(clipped_wkb, {r}) AS h3_res{r}"
                    for r in h3_resolutions
                ])
                select_sql = (
                    f"SELECT id, geometry::GEOMETRY('EPSG:3812') AS geometry, theme, type, version, "
                    f"has_name::BOOLEAN AS has_name, misc, {h3_cols_sql} "
                    f"FROM {prepped_expr} WHERE batch_id IN ({batch_ids_str})"
                )

            conn_thread.execute(f"COPY ({select_sql}) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})")
            return chunk_id, num_rows
        finally:
            conn_thread.close()

    def process_feature(
        self, source_expression: str, output_table_name: str, theme: str, feature_type: str, stream_view: bool = False
    ) -> None:
        schema_key = f"{theme}_{feature_type}"
        mapping = self.SCHEMA_MAPPING[schema_key] if schema_key in self.SCHEMA_MAPPING else {"geom": "GEOMETRY", "strategy": "mixed"}
        strategy = mapping["strategy"]

        res_empty = self.conn.execute(f"SELECT COUNT(*) FROM {source_expression}").fetchone()
        if res_empty and res_empty[0] == 0:
            logger.warning(f"[GLOBAL-ARC-14] Empty state detected for {schema_key} in Spatial Indexing phase.")
            self._create_empty_output(source_expression, output_table_name, stream_view)
            return

        src_cols = self.get_relation_columns(source_expression)
        has_name_expr = "COALESCE(has_name, FALSE)::BOOLEAN" if "has_name" in src_cols else "FALSE::BOOLEAN"

        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        bbox_wkt = f"POLYGON(({min_lon} {min_lat}, {min_lon} {max_lat}, {max_lon} {max_lat}, {max_lon} {min_lat}, {min_lon} {min_lat}))"
        geom_filter = (
            "AND ST_GeometryType(clipped_wgs84) IN ('POLYGON', 'MULTIPOLYGON')" if "POLYGON" in mapping["geom"]
            else ("AND ST_GeometryType(clipped_wgs84) IN ('LINESTRING', 'MULTILINESTRING')" if "LINE" in mapping["geom"]
                  else ("AND ST_GeometryType(clipped_wgs84) IN ('POINT', 'MULTIPOINT')" if "POINT" in mapping["geom"] else ""))
        )

        t0 = time.time()
        self.conn.execute(
            f"CREATE TEMP TABLE tmp_filtered_{schema_key} AS SELECT * FROM {source_expression} "
            f"WHERE ST_XMax(geometry) >= {min_lon} AND ST_XMin(geometry) <= {max_lon} AND ST_YMax(geometry) >= {min_lat} AND ST_YMin(geometry) <= {max_lat}"
        )
        t0 = log_perf("1. Spatial Pre-Filtering", t0, schema_key, conn=self.conn)

        self.conn.execute(
            f"CREATE TEMP TABLE tmp_intersected_{schema_key} AS "
            f"SELECT id, theme, type, version, {has_name_expr} AS has_name, misc, "
            f"ST_Intersection(ST_Multi(geometry), ST_GeomFromText('{bbox_wkt}')) AS clipped_wgs84 FROM tmp_filtered_{schema_key}"
        )
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_filtered_{schema_key}")
        t0 = log_perf("2. Spatial Intersection", t0, schema_key, conn=self.conn)

        raw_3812 = "ST_Transform(ST_Multi(clipped_wgs84), 'OGC:CRS84', 'EPSG:3812', true)"
        geom_3812_expr = (
            f"CASE WHEN ST_GeometryType({raw_3812}) IN ('POINT', 'MULTIPOINT') THEN ST_Multi({raw_3812})::GEOMETRY('EPSG:3812') "
            f"ELSE ST_Multi(ST_SimplifyPreserveTopology({raw_3812}, {self.simplify_tolerance_m}))::GEOMETRY('EPSG:3812') END"
            if (strategy != "point" and self.simplify_tolerance_m > 0.0) else f"ST_Multi({raw_3812})::GEOMETRY('EPSG:3812')"
        )
        area_filter = f"AND ST_Area({geom_3812_expr}) >= {self.building_min_area_m2}" if (theme == "buildings" and feature_type == "building" and self.building_min_area_m2 > 0.0) else ""
        extra_proj = ", ST_Y(ST_Centroid(clipped_wgs84)) AS pt_lat, ST_X(ST_Centroid(clipped_wgs84)) AS pt_lon" if strategy == "point" else ("" if strategy == "line" else ", ST_AsWKB(clipped_wgs84) AS clipped_wkb")
        self.conn.execute(
            f"CREATE TEMP TABLE tmp_reprojected_{schema_key} AS SELECT id, {geom_3812_expr} AS geometry, theme, type, version, has_name, misc {extra_proj} "
            f"FROM tmp_intersected_{schema_key} WHERE ST_IsEmpty(clipped_wgs84) = FALSE {geom_filter} AND ST_IsEmpty({geom_3812_expr}) = FALSE {area_filter}"
        )
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_intersected_{schema_key}")
        t0 = log_perf("3. Reprojection & Simplification", t0, schema_key, conn=self.conn)

        res_reproj = self.conn.execute(f"SELECT COUNT(*) FROM tmp_reprojected_{schema_key}").fetchone()
        total_rows = int(res_reproj[0]) if res_reproj else 0
        if total_rows == 0:
            self.conn.execute(f"DROP TABLE IF EXISTS tmp_reprojected_{schema_key}")
            self._create_empty_output(source_expression, output_table_name, stream_view)
            return

        max_workers = int(self.config["global.cpu_max_workers"])
        is_main = multiprocessing.current_process().name == "MainProcess"
        num_batches = 1 if (not is_main or total_rows < 200 or max_workers <= 1) else max(1, min(max_workers, math.ceil(total_rows / 200)))

        root_temp_dir, chunks_dir = self.create_temp_workspace(f"idx_chunks_{schema_key}")
        prepped_parquet = root_temp_dir / f"prepped_{schema_key}.parquet"
        self.conn.execute(f"COPY (SELECT CAST((row_number() OVER () - 1) % {num_batches} AS INTEGER) AS batch_id, * FROM tmp_reprojected_{schema_key} ORDER BY batch_id) TO '{prepped_parquet.as_posix()}' (FORMAT PARQUET)")
        self.conn.execute(f"DROP TABLE IF EXISTS tmp_reprojected_{schema_key}")
        prepped_expr = f"read_parquet('{prepped_parquet.as_posix()}')"
        batches = [[b] for b in range(num_batches)]

        if num_batches == 1:
            self._process_chunk(batches[0], 0, dict(self.config), prepped_expr, chunks_dir, strategy, self.h3_resolutions, self.segmentize_step_m, schema_key)
        else:
            logger.info(f"       -> Spatial Partitioning [{schema_key}]: Splitting {total_rows} features across {num_batches} spawn worker processes (Max CPU Workers: {max_workers})... | {format_dual_docker_telemetry()}")
            self.run_spawn_process_pool(self._process_chunk, batches, dict(self.config), prepped_expr, chunks_dir, strategy, self.h3_resolutions, self.segmentize_step_m, schema_key, max_workers=num_batches)

        if prepped_parquet.exists():
            prepped_parquet.unlink(missing_ok=True)

        h3_select_str = ", ".join([f"h3_res{res}::BIGINT[] AS h3_res{res}" for res in self.h3_resolutions])
        view_name = output_table_name if stream_view else f"tmp_view_{output_table_name}"
        select_clause = (
            f"id::VARCHAR AS id, geometry::GEOMETRY('EPSG:3812') AS geometry, theme::VARCHAR AS theme, "
            f"type::VARCHAR AS type, version::INTEGER AS version, has_name::BOOLEAN AS has_name, misc, {h3_select_str}"
        )
        self.create_chunks_view(view_name, chunks_dir, select_clause=select_clause)

        if not stream_view:
            self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT * FROM {view_name}")
            self.conn.execute(f"DROP VIEW IF EXISTS {view_name}")
            self.cleanup()

        log_perf("4. Vectorized H3 Indexing", t0, schema_key, conn=self.conn)
        enforce_strict_multipart_geometry(self.conn, output_table_name, "geometry", mapping["geom"])