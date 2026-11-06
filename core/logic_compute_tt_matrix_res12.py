# core/logic_compute_tt_matrix_res12.py
# VERSION ID: 03

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb
import pyarrow as pa

from core.base_processor import BaseProcessor
from core.mixins.compute_tt_matrix_res12 import (
    TtMatrixTargetsPrepMixin,
    TtMatrixValhallaClientMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_TT_SQL_DIR = Path("core/sql/compute_tt_matrix_res12")

__all__ = ["ComputeTtMatrixRes12Processor"]


class ComputeTtMatrixRes12Processor(
    TtMatrixValhallaClientMixin,
    TtMatrixTargetsPrepMixin,
    BaseProcessor,
):
    """
    [REG-VAL-05], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    Hierarchical H3 Resolution 11/12 Valhalla Travel-Time Matrix & Flat Edges Processor.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _register_graph_arrow_views(
        self,
        local_edges: List[Tuple[int, int, str, int, int]],
        macro_edges: List[Tuple[int, int, str, int, int]],
        tc_routes: List[Tuple[int, int, int, float]],
    ) -> None:
        """1. Registers PyArrow zero-copy views for local Res 11 anchor edges, macro Res 9 edges, and transit/auto hub ratios."""
        self.conn.register(
            "v_tt_local_graph",
            pa.Table.from_pydict({
                "origin_res12": pa.array([r[0] for r in local_edges], type=pa.int64()),
                "target_res12": pa.array([r[1] for r in local_edges], type=pa.int64()),
                "mode": pa.array([r[2] for r in local_edges], type=pa.string()),
                "travel_time_sec": pa.array([r[3] for r in local_edges], type=pa.int32()),
                "network_dist_m": pa.array([r[4] for r in local_edges], type=pa.int32()),
            }),
        )
        self.conn.register(
            "v_tt_macro_graph",
            pa.Table.from_pydict({
                "parent_res9": pa.array([r[0] for r in macro_edges], type=pa.int64()),
                "target_res12": pa.array([r[1] for r in macro_edges], type=pa.int64()),
                "mode": pa.array([r[2] for r in macro_edges], type=pa.string()),
                "travel_time_sec": pa.array([r[3] for r in macro_edges], type=pa.int32()),
                "network_dist_m": pa.array([r[4] for r in macro_edges], type=pa.int32()),
            }),
        )
        self.conn.register(
            "v_tt_tc_routes",
            pa.Table.from_pydict({
                "parent_res9": pa.array([r[0] for r in tc_routes], type=pa.int64()),
                "tt_transit_hub_s": pa.array([r[1] for r in tc_routes], type=pa.int32()),
                "tt_auto_hub_s": pa.array([r[2] for r in tc_routes], type=pa.int32()),
                "tc_vs_car_ratio": pa.array([r[3] for r in tc_routes], type=pa.float64()),
            }),
        )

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
        1. Prepares unique anchor_res11_h3_res12 sources, local Ring-4 targets, and macro Res 9 targets.
        2. Queries Valhalla /sources_to_targets and materializes res12_tt_edges & res12_tt_matrix.
        """
        t0 = time.time()
        if not magnet_index_expr or not magnet_features_expr:
            self._create_empty_outputs(output_table_name, output_edges_table_name)
            return
        if not self.get_relation_columns(magnet_index_expr) or not self.get_relation_columns(magnet_features_expr):
            self._create_empty_outputs(output_table_name, output_edges_table_name)
            return

        local_batches, macro_srcs, macro_tgts = self._prepare_local_and_macro_batches(
            magnet_index_expr, magnet_features_expr, hw_targets_expr
        )
        if not local_batches:
            self._create_empty_outputs(output_table_name, output_edges_table_name)
            return

        api_url = str(self.config["compute_tt_matrix_res12.valhalla_api_url"])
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
        io_workers = max(1, min(16, int(self.config["global.io_max_workers"])))

        local_edges: List[Tuple[int, int, str, int, int]] = []
        macro_edges: List[Tuple[int, int, str, int, int]] = []
        with ThreadPoolExecutor(max_workers=io_workers) as pool:
            f_loc = [pool.submit(self._call_valhalla_matrix_batch, api_url, m, s, t, timeout_s, src_step, tgt_step) for _, s, t in local_batches for m in ("pedestrian", "bicycle", "auto")]
            f_mac = [pool.submit(self._call_valhalla_matrix_batch, api_url, m, macro_srcs, macro_tgts, timeout_s, src_step, tgt_step) for m in ("auto", "bicycle", "pedestrian") if macro_srcs and macro_tgts]
            for f in as_completed(f_loc):
                local_edges.extend(f.result())
            for f in as_completed(f_mac):
                macro_edges.extend(f.result())

        if not local_edges:
            self._create_empty_outputs(output_table_name, output_edges_table_name)
            return

        tc_routes = self._probe_valhalla_transit_vs_auto_routes(api_url, f"{ref_d}T{ref_t}", macro_srcs, hub_lat, hub_lon, timeout_s)
        self._register_graph_arrow_views(local_edges, macro_edges, tc_routes)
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
                )
            )
        log_perf("1. Hierarchical H3 Res 11/12 Valhalla Travel-Time Matrix & Edges", t0, "compute_tt_matrix_res12", conn=self.conn)
