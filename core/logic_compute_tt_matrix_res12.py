# core/logic_compute_tt_matrix_res12.py
# VERSION ID: 07

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from core.base_processor import BaseProcessor
from core.mixins.compute_tt_matrix_res12 import (
    TtMatrixTargetsPrepMixin,
    TtMatrixValhallaClientMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import ProgressTracker, heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_TT_SQL_DIR = Path("core/sql/compute_tt_matrix_res12")

__all__ = ["ComputeTtMatrixRes12Processor"]


class ComputeTtMatrixRes12Processor(
    TtMatrixValhallaClientMixin,
    TtMatrixTargetsPrepMixin,
    BaseProcessor,
):
    """
    [REG-VAL-05], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-43],
    [GLOBAL-ARC-44], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    Hierarchical H3 Res 8/11/12 Valhalla Travel-Time Matrix & Streamed Flat Edges Processor.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    @staticmethod
    def _write_edge_chunk_parquet(
        chunk_path: Path,
        col0_name: str,
        rows: List[Tuple[int, int, str, int, int]],
        row_group_size: int,
    ) -> int:
        """1. Streams a single batch of Valhalla edges to a ZSTD-compressed Parquet chunk [GLOBAL-ARC-43]."""
        tbl = pa.Table.from_pydict({
            col0_name: pa.array([r[0] for r in rows], type=pa.int64()),
            "target_res12": pa.array([r[1] for r in rows], type=pa.int64()),
            "mode": pa.array([r[2] for r in rows], type=pa.string()),
            "travel_time_sec": pa.array([r[3] for r in rows], type=pa.int32()),
            "network_dist_m": pa.array([r[4] for r in rows], type=pa.int32()),
        })
        pq.write_table(tbl, chunk_path.as_posix(), compression="zstd", row_group_size=row_group_size)
        return len(rows)

    def _create_empty_outputs(self, output_table_name: str, output_edges_table_name: str) -> None:
        self.create_empty_contract_relation(
            output_table_name, ParquetContractValidator.get_tt_matrix_res12_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            output_edges_table_name, ParquetContractValidator.get_tt_edges_res12_contract(), is_view=False
        )

    def process_tt_matrix(
        self,
        magnet_index_expr: Optional[str],
        magnet_features_expr: Optional[str],
        hw_targets_expr: Optional[str],
        output_table_name: str,
        output_edges_table_name: str = "out_res12_tt_edges",
    ) -> None:
        """
        1. Prepares vectorized h3_res8 local/macro batches and streams Valhalla responses to Parquet chunks.
        2. Assembles virtual VIEWs via create_chunks_view() and materializes res12_tt_edges & res12_tt_matrix.
        """
        t0 = time.time()
        if not magnet_index_expr or not magnet_features_expr:
            self._create_empty_outputs(output_table_name, output_edges_table_name)
            return
        if not self.get_relation_columns(magnet_index_expr) or not self.get_relation_columns(magnet_features_expr):
            self._create_empty_outputs(output_table_name, output_edges_table_name)
            return

        with heartbeat_monitor("35.1 Vectorized h3_res8 Targets Prep", "compute_tt_matrix_res12"):
            local_batches, macro_batches, parent_origins = self._prepare_local_and_macro_batches(
                magnet_index_expr, magnet_features_expr, hw_targets_expr
            )
        t0 = log_perf("35.1 Vectorized h3_res8 Targets Prep", t0, "compute_tt_matrix_res12", conn=self.conn)
        if not local_batches:
            self._create_empty_outputs(output_table_name, output_edges_table_name)
            return

        api_urls = [str(u) for u in self.config["compute_tt_matrix_res12.valhalla_api_urls"]]
        timeout_s = int(self.config["compute_tt_matrix_res12.valhalla_timeout_sec"])
        src_step = int(self.config["compute_tt_matrix_res12.valhalla_matrix_src_chunk"])
        tgt_step = int(self.config["compute_tt_matrix_res12.valhalla_matrix_tgt_chunk"])
        beta = float(self.config["compute_tt_matrix_res12.hansen_gravity_beta"])
        wait_pen_s = int(self.config["compute_tt_matrix_res12.transit_wait_penalty_sec"])
        tram_spd_mps = float(self.config["compute_tt_matrix_res12.transit_tram_rail_speed_mps"])
        bus_spd_mps = float(self.config["compute_tt_matrix_res12.transit_bus_speed_mps"])
        hub_lat = float(self.config["compute_tt_matrix_res12.central_hub_lat"])
        hub_lon = float(self.config["compute_tt_matrix_res12.central_hub_lon"])
        ref_d = str(self.config["global.transit_reference_date"]).strip().strip('"').strip("'")
        ref_t = str(self.config["global.transit_reference_time"]).strip().strip('"').strip("'")
        io_workers = max(1, min(int(self.config["compute_tt_matrix_res12.valhalla_io_workers"]), int(self.config["global.io_max_workers"])))
        rg_size = int(self.config["global.parquet_row_group_size"])

        _, chunks_dir = self.create_temp_workspace("tt_res12_edges")
        loc_dir, mac_dir = chunks_dir / "local", chunks_dir / "macro"
        loc_dir.mkdir(parents=True, exist_ok=True)
        mac_dir.mkdir(parents=True, exist_ok=True)
        self._write_edge_chunk_parquet(mac_dir / "chunk_0.parquet", "parent_res9", [], rg_size)

        tasks_spec = [
            ("loc", m, s, t_map[m])
            for _, s, t_map in local_batches for m in ("pedestrian", "bicycle", "auto") if t_map.get(m)
        ] + [
            ("mac", m, ms, mt_map["auto"])
            for _, ms, mt_map in macro_batches for m in ("auto", "bicycle", "pedestrian") if mt_map.get("auto")
        ]
        total_reqs = len(tasks_spec)
        tracker = ProgressTracker(total=max(1, total_reqs), in_flight=min(io_workers, max(1, total_reqs)), unit="req")
        loc_total, loc_idx, mac_idx = 0, 0, 1
        with heartbeat_monitor("35.2 Parallel h3_res8 Valhalla Matrix & Streaming Spill", "compute_tt_matrix_res12", tracker=tracker):
            with ThreadPoolExecutor(max_workers=io_workers) as pool:
                fut_map = {
                    pool.submit(self._call_valhalla_matrix_batch, api_urls, m, s, t, timeout_s, src_step, tgt_step, idx): kind
                    for idx, (kind, m, s, t) in enumerate(tasks_spec)
                }
                for f in as_completed(fut_map):
                    kind = fut_map[f]
                    rows = f.result()
                    tracker.step(1)
                    if rows:
                        if kind == "loc":
                            loc_total += self._write_edge_chunk_parquet(loc_dir / f"chunk_{loc_idx}.parquet", "origin_res12", rows, rg_size)
                            loc_idx += 1
                        else:
                            self._write_edge_chunk_parquet(mac_dir / f"chunk_{mac_idx}.parquet", "parent_res9", rows, rg_size)
                            mac_idx += 1
        t0 = log_perf("35.2 Parallel h3_res8 Valhalla Matrix & Streaming Spill", t0, "compute_tt_matrix_res12", conn=self.conn)

        if loc_total == 0:
            self._create_empty_outputs(output_table_name, output_edges_table_name)
            return

        with heartbeat_monitor("35.3 Parallel Multimodal Hub Probing & SQL Pivot", "compute_tt_matrix_res12"):
            tc_routes = self._probe_valhalla_transit_vs_auto_routes(
                api_urls, f"{ref_d}T{ref_t}", parent_origins, hub_lat, hub_lon, timeout_s, max_workers=io_workers
            )
            self.create_chunks_view("v_tt_local_graph", loc_dir)
            self.create_chunks_view("v_tt_macro_graph", mac_dir)
            self.conn.register(
                "v_tt_tc_routes",
                pa.Table.from_pydict({
                    "parent_res9": pa.array([r[0] for r in tc_routes], type=pa.int64()),
                    "tt_transit_hub_s": pa.array([r[1] for r in tc_routes], type=pa.int32()),
                    "tt_auto_hub_s": pa.array([r[2] for r in tc_routes], type=pa.int32()),
                    "tc_vs_car_ratio": pa.array([r[3] for r in tc_routes], type=pa.float64()),
                }),
            )
            cfg_max_edge = int(self.config["compute_tt_matrix_res12.max_edge_tt_sec"])
            max_edge_sec = max([cfg_max_edge] + [int(p["contour"]) * 60 for p in self.config["global.routing_profiles"]])
            for sql_fname in ("02_tt_matrix_and_edges.sql", "03_tt_matrix_pivot.sql"):
                sql_tpl = (_TT_SQL_DIR / sql_fname).read_text(encoding="utf-8")
                self.conn.execute(
                    self.render_sql(
                        sql_tpl,
                        output_edges_table_name=output_edges_table_name,
                        output_table_name=output_table_name,
                        hansen_beta=beta,
                        transit_wait_penalty_sec=wait_pen_s,
                        transit_tram_rail_speed_mps=tram_spd_mps,
                        transit_bus_speed_mps=bus_spd_mps,
                        max_edge_tt_sec=max_edge_sec,
                        offset_walk_mps=float(self.config["compute_tt_matrix_res12.offset_walk_speed_mps"]),
                        offset_bike_mps=float(self.config["compute_tt_matrix_res12.offset_bike_speed_mps"]),
                        offset_auto_mps=float(self.config["compute_tt_matrix_res12.offset_auto_speed_mps"]),
                        circ_min_net_m=int(self.config["compute_tt_matrix_res12.circuity_min_net_dist_m"]),
                        circ_min_euclid_m=float(self.config["compute_tt_matrix_res12.circuity_min_euclid_m"]),
                        circ_max_euclid_m=float(self.config["compute_tt_matrix_res12.circuity_max_euclid_m"]),
                        circ_max_cap=float(self.config["compute_tt_matrix_res12.circuity_max_cap"]),
                        default_circ_walk=float(self.config["compute_tt_matrix_res12.default_circuity_walk"]),
                    )
                )
        log_perf("35.3 Parallel Multimodal Hub Probing & SQL Pivot", t0, "compute_tt_matrix_res12", conn=self.conn)
