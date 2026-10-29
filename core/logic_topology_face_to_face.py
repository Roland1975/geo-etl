# core/logic_topology_face_to_face.py
# VERSION ID: 29

import logging
import math
import multiprocessing
import time
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import duckdb

from core.base_processor import BaseMapReduceProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class TopologyProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-12], [GLOBAL-ARC-31], [GLOBAL-ARC-42], [GLOBAL-ARC-44] & [GLOBAL-ARC-48]
    Dynamic Street-to-Building Topology Engine inheriting BaseMapReduceProcessor.
    [REG-GEO-02] & [REG-GEO-04] Reconstitutes parent road segments across H3 cuts,
    executes flat-cap lateral parallel offset Ray-Casting (`ST_LateralOffsetPoints_UDF`) via spawn workers,
    and resolves 1-N occlusion in Table B via `h3_to_parent_macro` + Cartesian BBOX pre-filtering.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _generate_empty_states(self, out_table_a: str, out_table_b: str) -> None:
        logger.warning(f"[GLOBAL-ARC-14] Empty inputs detected. Generating empty contracts for {out_table_a} and {out_table_b}.")
        contract_a = ParquetContractValidator._get_contract("exec_topology_face_to_face", feature_type="rays")
        contract_b = ParquetContractValidator._get_contract("exec_topology_face_to_face", feature_type="store")
        self.create_empty_contract_relation(out_table_a, contract_a, is_view=False)
        self.create_empty_contract_relation(out_table_b, contract_b, is_view=False)

    @staticmethod
    def _process_chunk(
        batch_ids: List[int], chunk_id: int, config: Dict[str, Any],
        prepped_expr: str, chunks_dir: Path, union_queries: List[str]
    ) -> Tuple[int, int]:
        conn_thread, row_group_size = BaseMapReduceProcessor.init_worker_connection(
            config, context_id=f"topo_worker_{chunk_id}", throttle_pyarrow=True, load_spatial=True, register_udfs=True
        )
        try:
            batch_ids_str = ", ".join(str(b) for b in batch_ids)
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"
            conn_thread.execute(
                f"CREATE TEMP TABLE tmp_worker_roads AS SELECT segment_id, class, geometry "
                f"FROM {prepped_expr} WHERE batch_id IN ({batch_ids_str})"
            )
            select_sql = (
                f"WITH raw_rays AS ({' UNION ALL '.join(union_queries)}), "
                f"projected_rays AS (SELECT segment_id, class, pass_level, ray_pt_3812, "
                f"ST_Transform(ray_pt_3812, 'EPSG:3812', 'OGC:CRS84', true) AS ray_pt_wgs84 FROM raw_rays WHERE ray_pt_3812 IS NOT NULL) "
                f"SELECT segment_id::VARCHAR AS segment_id, class::VARCHAR AS class, pass_level::INTEGER AS pass_level, "
                f"h3_latlng_to_cell_udf(ST_Y(ray_pt_wgs84), ST_X(ray_pt_wgs84), 14)::BIGINT AS ray_h3_res14, "
                f"ray_pt_3812::GEOMETRY('EPSG:3812') AS ray_pt_3812 FROM projected_rays"
            )
            conn_thread.execute(f"COPY ({select_sql}) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})")
            res_cnt = conn_thread.execute(f"SELECT COUNT(*) FROM read_parquet('{chunk_path.as_posix()}')").fetchone()
            return chunk_id, (int(res_cnt[0]) if res_cnt else 0)
        finally:
            conn_thread.close()

    def process_face_to_face(
        self, road_expr: str, bld_expr: str, out_table_a: str, out_table_b: str, road_params: Dict[str, Dict[str, Any]]
    ) -> None:
        context_id, t0 = "topology_face_to_face", time.time()
        try:
            res_roads = self.conn.execute(f"SELECT COUNT(*) FROM {road_expr}").fetchone()
            res_bld = self.conn.execute(f"SELECT COUNT(*) FROM {bld_expr}").fetchone()
            if not res_roads or res_roads[0] == 0 or not res_bld or res_bld[0] == 0:
                self._generate_empty_states(out_table_a, out_table_b)
                return

            road_id_expr = self.resolve_entity_id_expr(road_expr, cols=self.get_relation_columns(road_expr))
            union_queries: List[str] = []
            for road_class, params in road_params.items():
                distances, active_passes, seg = params["distances"], params["active_passes"], float(params["seg"])
                for pass_level in active_passes:
                    dist = float(distances[pass_level - 1])
                    union_queries.append(
                        f"SELECT segment_id, class, {pass_level} AS pass_level, "
                        f"ST_GeomFromWKB(unnest(ST_LateralOffsetPoints_UDF(ST_AsWKB(geometry), {dist}, {seg}))) AS ray_pt_3812 "
                        f"FROM tmp_worker_roads WHERE class = '{road_class}'"
                    )
            if not union_queries:
                self._generate_empty_states(out_table_a, out_table_b)
                return

            self.conn.execute(
                f"CREATE TEMP TABLE tmp_roads_base AS SELECT {road_id_expr}::VARCHAR AS segment_id, "
                f"FIRST(misc['class'])::VARCHAR AS class, ST_Multi(ST_LineMerge(ST_Union_Agg(geometry)))::GEOMETRY('EPSG:3812') AS geometry "
                f"FROM {road_expr} WHERE geometry IS NOT NULL GROUP BY 1"
            )
            res_merged = self.conn.execute("SELECT COUNT(*) FROM tmp_roads_base").fetchone()
            total_roads = int(res_merged[0]) if res_merged else 0
            if total_roads == 0:
                self.conn.execute("DROP TABLE IF EXISTS tmp_roads_base")
                self._generate_empty_states(out_table_a, out_table_b)
                return

            max_workers, row_group_size = int(self.config["global.cpu_max_workers"]), int(self.config["global.parquet_row_group_size"])
            is_main = multiprocessing.current_process().name == "MainProcess"
            num_batches = 1 if (not is_main or total_roads < 200 or max_workers <= 1) else max(1, min(max_workers, math.ceil(total_roads / 200)))

            root_temp_dir, chunks_dir = self.create_temp_workspace("topo_rays_chunks")
            prepped_parquet = root_temp_dir / "prepped_roads.parquet"
            self.conn.execute(
                f"COPY (SELECT CAST((row_number() OVER () - 1) % {num_batches} AS INTEGER) AS batch_id, segment_id, class, geometry "
                f"FROM tmp_roads_base ORDER BY batch_id) TO '{prepped_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )
            self.conn.execute("DROP TABLE IF EXISTS tmp_roads_base")
            prepped_expr, batches = f"read_parquet('{prepped_parquet.as_posix()}')", [[b] for b in range(num_batches)]

            if num_batches == 1:
                self._process_chunk(batches[0], 0, dict(self.config), prepped_expr, chunks_dir, union_queries)
            else:
                logger.info(f"       -> Spatial Partitioning [topology_face_to_face]: Splitting {total_roads} parent roads across {num_batches} spawn worker processes... | {format_dual_docker_telemetry()}")
                self.run_spawn_process_pool(self._process_chunk, batches, dict(self.config), prepped_expr, chunks_dir, union_queries, max_workers=num_batches)
            if prepped_parquet.exists():
                prepped_parquet.unlink(missing_ok=True)

            self.create_chunks_view(
                out_table_a, chunks_dir,
                select_clause="segment_id::VARCHAR AS segment_id, class::VARCHAR AS class, pass_level::INTEGER AS pass_level, ray_h3_res14::BIGINT AS ray_h3_res14, ray_pt_3812::GEOMETRY('EPSG:3812') AS ray_pt_3812"
            )
            t0 = log_perf("1. Lateral Offset Ray-Casting Generation (Table A)", t0, context_id, conn=self.conn)

            active_res = int(self.config["global.active_h3_resolution"])
            bld_cols = self.get_relation_columns(bld_expr)
            bld_id_expr, target_h3_col = self.resolve_entity_id_expr(bld_expr, cols=bld_cols), f"h3_res{active_res}"
            if target_h3_col in bld_cols:
                bld_h3_col = target_h3_col
            else:
                h3_cands = [c for c in bld_cols if c.startswith("h3_res")]
                bld_h3_col = h3_cands[0] if h3_cands else target_h3_col
                if bld_h3_col.startswith("h3_res") and bld_h3_col[6:].isdigit():
                    active_res = int(bld_h3_col[6:])

            table_b_tpl = Path("core/sql/topology_face_to_face_table_b.sql").read_text(encoding="utf-8").strip().rstrip(";")
            self.conn.execute(f"CREATE TABLE {out_table_b} AS {table_b_tpl.format(bld_expr=bld_expr, out_table_a=out_table_a, bld_id_expr=bld_id_expr, bld_h3_col=bld_h3_col, active_res=active_res)}")
            log_perf("2. Building-Centric Cross-Join & 1-N Occlusion (Table B)", t0, context_id, conn=self.conn)
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical failure during Topology Face-to-Face extraction: {e}")
            raise e