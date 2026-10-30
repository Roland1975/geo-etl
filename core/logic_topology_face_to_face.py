# core/logic_topology_face_to_face.py
# VERSION ID: 36

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseMapReduceProcessor
from core.mixins.base_mapreduce import BatchSpillMapReduceMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_dual_docker_telemetry, log_perf

logger = logging.getLogger(__name__)
_TABLE_B_SQL = Path("core/sql/topology_face_to_face_table_b.sql")


class TopologyProcessor(BatchSpillMapReduceMixin, BaseMapReduceProcessor):
    """[GLOBAL-ARC-12], [GLOBAL-ARC-31], [GLOBAL-ARC-42], [GLOBAL-ARC-44], [GLOBAL-ARC-48], [REG-GEO-02] & [REG-GEO-04] Topology Engine."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _generate_empty_states(self, out_table_a: str, out_table_b: str) -> None:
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
                f"CREATE TEMP TABLE tmp_worker_roads AS "
                f"SELECT segment_id, class, geometry FROM {prepped_expr} WHERE batch_id IN ({batch_ids_str})"
            )
            select_sql = (
                f"WITH raw_rays AS ({' UNION ALL '.join(union_queries)}), "
                f"projected_rays AS (SELECT segment_id, class, pass_level, ray_pt_3812, "
                f"ST_Transform(ray_pt_3812, 'EPSG:3812', 'OGC:CRS84', true) AS ray_pt_wgs84 "
                f"FROM raw_rays WHERE ray_pt_3812 IS NOT NULL) "
                f"SELECT segment_id::VARCHAR AS segment_id, class::VARCHAR AS class, pass_level::INTEGER AS pass_level, "
                f"h3_latlng_to_cell_udf(ST_Y(ray_pt_wgs84), ST_X(ray_pt_wgs84), 14)::BIGINT AS ray_h3_res14, "
                f"ray_pt_3812::GEOMETRY('EPSG:3812') AS ray_pt_3812 FROM projected_rays"
            )
            conn_thread.execute(
                f"COPY ({select_sql}) TO '{chunk_path.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )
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

            road_cols = self.get_relation_columns(road_expr)
            road_id_expr = self.resolve_entity_id_expr(road_expr, cols=road_cols)
            res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {road_expr}").fetchone() if "misc" in road_cols else None
            m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
            st_fr_expr = (
                "FIRST(COALESCE(NULLIF(TRIM(CAST(misc.name_fr AS VARCHAR)), ''), NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')))"
                if "name_fr" in m_keys
                else ("FIRST(NULLIF(TRIM(CAST(misc.name AS VARCHAR)), ''))" if "name" in m_keys else "NULL::VARCHAR")
            )
            st_nl_expr = (
                "FIRST(COALESCE(NULLIF(TRIM(CAST(misc.name_nl AS VARCHAR)), ''), NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')))"
                if "name_nl" in m_keys
                else ("FIRST(NULLIF(TRIM(CAST(misc.name AS VARCHAR)), ''))" if "name" in m_keys else "NULL::VARCHAR")
            )
            union_queries = [
                f"SELECT segment_id, class, {p_lvl} AS pass_level, "
                f"ST_GeomFromWKB(unnest(ST_LateralOffsetPoints_UDF(ST_AsWKB(geometry), {float(params['distances'][p_lvl - 1])}, {float(params['seg'])}))) AS ray_pt_3812 "
                f"FROM tmp_worker_roads WHERE class = '{r_cls}'"
                for r_cls, params in road_params.items() for p_lvl in params["active_passes"]
            ]
            if not union_queries:
                self._generate_empty_states(out_table_a, out_table_b)
                return

            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_roads_base AS "
                f"SELECT {road_id_expr}::VARCHAR AS segment_id, FIRST(misc['class'])::VARCHAR AS class, "
                f"{st_fr_expr}::VARCHAR AS street_fr, {st_nl_expr}::VARCHAR AS street_nl, "
                f"ST_Multi(ST_LineMerge(ST_Union_Agg(geometry)))::GEOMETRY('EPSG:3812') AS geometry "
                f"FROM {road_expr} WHERE geometry IS NOT NULL GROUP BY 1"
            )
            res_merged = self.conn.execute("SELECT COUNT(*) FROM tmp_roads_base").fetchone()
            total_roads = int(res_merged[0]) if res_merged else 0
            if total_roads == 0:
                self.conn.execute("DROP TABLE IF EXISTS tmp_roads_base")
                self._generate_empty_states(out_table_a, out_table_b)
                return

            prepped_pq, chunks_dir, prepped_expr, batches, num_batches = self.prepare_batch_spill_parquet(
                "tmp_roads_base", "topo_rays_chunks", "prepped_roads.parquet", total_roads, select_cols="segment_id, class, geometry"
            )
            if num_batches == 1:
                self._process_chunk(batches[0], 0, dict(self.config), prepped_expr, chunks_dir, union_queries)
            else:
                logger.info(f"       -> Spatial Partitioning [topology_face_to_face]: {total_roads} roads across {num_batches} workers... | {format_dual_docker_telemetry()}")
                self.run_spawn_process_pool(self._process_chunk, batches, dict(self.config), prepped_expr, chunks_dir, union_queries, max_workers=num_batches)
            prepped_pq.unlink(missing_ok=True)

            self.create_chunks_view(
                out_table_a, chunks_dir,
                select_clause="segment_id::VARCHAR AS segment_id, class::VARCHAR AS class, pass_level::INTEGER AS pass_level, ray_h3_res14::BIGINT AS ray_h3_res14, ray_pt_3812::GEOMETRY('EPSG:3812') AS ray_pt_3812"
            )
            t0 = log_perf("1. Lateral Offset Ray-Casting Generation (Table A)", t0, context_id, conn=self.conn)

            active_res = int(self.config["global.active_h3_resolution"])
            bld_cols = self.get_relation_columns(bld_expr)
            bld_id_expr, target_h3_col = self.resolve_entity_id_expr(bld_expr, cols=bld_cols), f"h3_res{active_res}"
            bld_h3_col = target_h3_col if target_h3_col in bld_cols else next((c for c in bld_cols if c.startswith("h3_res")), target_h3_col)
            if bld_h3_col.startswith("h3_res") and bld_h3_col[6:].isdigit():
                active_res = int(bld_h3_col[6:])

            table_b_tpl = _TABLE_B_SQL.read_text(encoding="utf-8").strip().rstrip(";")
            self.conn.execute(
                f"CREATE TABLE {out_table_b} AS "
                f"{table_b_tpl.format(bld_expr=bld_expr, out_table_a=out_table_a, bld_id_expr=bld_id_expr, bld_h3_col=bld_h3_col, active_res=active_res)}"
            )
            self.conn.execute("DROP TABLE IF EXISTS tmp_roads_base")
            log_perf("2. Building-Centric Cross-Join & 1-N Occlusion (Table B)", t0, context_id, conn=self.conn)
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical failure during Topology Face-to-Face extraction: {e}")
            raise RuntimeError(
                f"[GLOBAL-ARC-27] Critical failure during Topology Face-to-Face extraction: {e}"
            ) from e