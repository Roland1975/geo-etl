# core/logic_build_super_magnet_store.py
# VERSION ID: 07

import logging
import multiprocessing
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseMapReduceProcessor
from core.mixins.build_super_magnet_store import (
    MagnetDaasVariablesMixin,
    MagnetFacadeLinksMixin,
    MagnetGridMixin,
    MagnetReportsMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    ProgressTracker,
    format_dual_docker_telemetry,
    heartbeat_monitor,
    log_perf,
)

logger = logging.getLogger(__name__)

_CHUNK_TABLES: Tuple[Tuple[str, str, str], ...] = (
    ("routes", "tmp_magnet_routes", "* FROM tmp_magnet_routes"),
    ("stops", "tmp_stop_magnet_links", "* FROM tmp_stop_magnet_links"),
    ("lu_master", "tmp_master_lu", "entity_id, has_name, primary_cat, secondary_cat, name_fr, name_nl, h3_r9, area_m2 FROM tmp_master_lu"),
    ("lu_links", "tmp_lu_magnet_links", "* FROM tmp_lu_magnet_links"),
    ("bld_master", "tmp_master_buildings", "entity_id, has_name, raw_subtype, raw_class, name_fr, name_nl, raw_height_m, raw_floors, h3_r9, area_2d_m2, centroid_3812 AS geometry FROM tmp_master_buildings WHERE is_owner_r8"),
    ("addr", "tmp_addr_magnet_links", "* FROM tmp_addr_magnet_links"),
    ("poi", "tmp_poi_magnet_links", "* FROM tmp_poi_magnet_links"),
    ("bld_active", "tmp_link_bld_active", "* FROM tmp_link_bld_active"),
    ("bld_agg", "tmp_bld_links_agg", "* FROM tmp_bld_links_agg"),
)

__all__ = ["SuperMagnetStoreProcessor"]


class SuperMagnetStoreProcessor(
    MagnetReportsMixin,
    MagnetDaasVariablesMixin,
    MagnetFacadeLinksMixin,
    MagnetGridMixin,
    BaseMapReduceProcessor,
):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-44], [GLOBAL-ARC-48] & [GLOBAL-ARC-50]
    3-Brick H3 Res 12 Road Magnet, LPT Spawn h3_res8 1-M Facade Linker & 24-Variable DaaS Engine.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(
        self, out_div_lookup_table: str, out_magnet_index_table: str, out_magnet_features_table: str, out_highway_targets_table: str
    ) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.create_empty_contract_relation(out_div_lookup_table, ParquetContractValidator.get_division_lookup_contract(), is_view=False)
        self.create_empty_contract_relation(out_magnet_index_table, ParquetContractValidator.get_super_magnet_index_contract(), is_view=False)
        self.create_empty_contract_relation(out_magnet_features_table, ParquetContractValidator.get_super_magnet_features_contract(), is_view=False)
        self.create_empty_contract_relation(out_highway_targets_table, ParquetContractValidator.get_highway_access_targets_contract(), is_view=False)

    @staticmethod
    def _process_chunk(
        batch_r8: List[int], chunk_id: int, config: Dict[str, Any], flt_tables: Dict[str, str],
        ent_bld_expr: Optional[str], magnets_expr: str, chunks_dir: Path,
    ) -> int:
        """1. Executes 1-M facade snapping on an isolated h3_res8 micro-batch and returns block count."""
        conn_w, rg = BaseMapReduceProcessor.init_worker_connection(
            config, context_id=f"mag_worker_{chunk_id}", throttle_pyarrow=True, load_spatial=True, register_udfs=True
        )
        try:
            MagnetGridMixin._register_magnet_lexical_macro_on(conn_w, config)
            worker_proc = SuperMagnetStoreProcessor(conn_w, config=config)
            worker_proc._build_transit_and_land_use_links(flt_tables, magnets_src_expr=magnets_expr, batch_r8=batch_r8)
            worker_proc._build_buildings_addresses_and_pois_links(flt_tables, ent_bld_expr, batch_r8=batch_r8)
            for sub_name, _, sel_from_clause in _CHUNK_TABLES:
                sub_dir = chunks_dir / sub_name
                sub_dir.mkdir(parents=True, exist_ok=True)
                out_pq = sub_dir / f"chunk_{chunk_id}.parquet"
                conn_w.execute(
                    f"COPY (SELECT {sel_from_clause}) TO '{out_pq.as_posix()}' "
                    f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg})"
                )
            return len(batch_r8)
        finally:
            conn_w.close()

    def _assemble_spawn_chunks_views(self, chunks_dir: Path) -> None:
        """1. Assembles virtual VIEWs over worker chunks and deduplicates cross-block building links."""
        for sub_name, tbl_name, _ in _CHUNK_TABLES:
            self.conn.execute(f"DROP TABLE IF EXISTS {tbl_name}")
            if sub_name != "bld_agg":
                self.create_chunks_view(tbl_name, chunks_dir / sub_name)
            else:
                self.create_chunks_view(
                    tbl_name, chunks_dir / sub_name,
                    select_clause=(
                        "entity_id, FIRST(segment_id ORDER BY dist_facade_m ASC NULLS LAST) AS segment_id, "
                        "FIRST(magnet_id ORDER BY dist_facade_m ASC NULLS LAST) AS magnet_id, "
                        "list_sort(list_distinct(flatten(list(magnet_ids)))) AS magnet_ids, "
                        "FIRST(h3_res12 ORDER BY dist_facade_m ASC NULLS LAST) AS h3_res12, "
                        "FIRST(h3_res11 ORDER BY dist_facade_m ASC NULLS LAST) AS h3_res11, "
                        "FIRST(h3_res9 ORDER BY dist_facade_m ASC NULLS LAST) AS h3_res9, "
                        "FIRST(street_fr ORDER BY dist_facade_m ASC NULLS LAST) FILTER (WHERE street_fr IS NOT NULL) AS street_fr, "
                        "FIRST(street_nl ORDER BY dist_facade_m ASC NULLS LAST) FILTER (WHERE street_nl IS NOT NULL) AS street_nl, "
                        "MIN(dist_centroid_m)::DOUBLE AS dist_centroid_m, MIN(dist_facade_m)::DOUBLE AS dist_facade_m"
                    ),
                    group_by="entity_id",
                )

    def process_super_magnets(
        self, flt_tables: Dict[str, str], ent_bld_expr: Optional[str], clip_road_expr: Optional[str],
        div_bridge_expr: Optional[str], div_contour_exprs: Dict[int, str], out_div_lookup_table: str,
        out_magnet_index_table: str, out_magnet_features_table: str, out_highway_targets_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes 3-Brick H3 Res 12 magnet grid, LPT spawn h3_res8 1-M facade snapping, and 24 DaaS assembly."""
        t0 = time.time()
        road_src = (
            clip_road_expr if (clip_road_expr and self.get_relation_columns(clip_road_expr))
            else (flt_tables["transportation_segment"] if "transportation_segment" in flt_tables else "")
        )
        with heartbeat_monitor("18.1 Road Magnets, Divisions & Highway Targets", "build_super_magnet_store"):
            if not road_src or self._build_magnets_and_divisions(
                road_src, div_bridge_expr, div_contour_exprs, out_highway_targets_table
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in build_super_magnet_store.")
                self._create_all_empty_outputs(
                    out_div_lookup_table, out_magnet_index_table, out_magnet_features_table, out_highway_targets_table,
                )
                return []
        t0 = log_perf("18.1 H3 Res 12 Magnets, 0D Divisions & Highway Targets", t0, "build_super_magnet_store", conn=self.conn)

        r8_cells = self._get_lpt_sorted_r8_cells(flt_tables)
        is_main = multiprocessing.current_process().name == "MainProcess"
        all_pq = all("read_parquet" in str(v) for v in flt_tables.values()) and (not ent_bld_expr or "read_parquet" in ent_bld_expr)
        r8_batch_sz = int(self.config["build_super_magnet_store.r8_micro_batch_size"])
        batches, max_w = self.compute_batches(r8_cells, is_io_bound=False, use_batch_limit=False, micro_batch_size=r8_batch_sz)
        pool_workers = min(len(batches), max_w)
        tracker = ProgressTracker(total=max(1, len(r8_cells)), in_flight=pool_workers, unit="blk")
        with heartbeat_monitor("18.2 Spawn h3_res8 1-M Facade Snapping", "build_super_magnet_store", tracker=tracker):
            if is_main and all_pq and len(r8_cells) >= 4 and max_w > 1:
                root_tmp, chunks_dir = self.create_temp_workspace("mag_r8_chunks")
                mag_pq = root_tmp / "prepped_road_magnets.parquet"
                rg = int(self.config["global.parquet_row_group_size"])
                self.conn.execute(f"COPY tmp_road_magnets TO '{mag_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg})")
                logger.info(
                    f"       -> LPT Work-Stealing [super_magnet_store]: {len(r8_cells)} h3_res8 blocks in {len(batches)} micro-batches across {pool_workers} workers | {format_dual_docker_telemetry()}"
                )
                self.run_spawn_process_pool(
                    self._process_chunk, batches, dict(self.config), flt_tables,
                    ent_bld_expr, f"read_parquet('{mag_pq.as_posix()}')", chunks_dir,
                    max_workers=pool_workers, on_chunk_done=lambda n_done: tracker.step(int(n_done)),
                )
                mag_pq.unlink(missing_ok=True)
                self._assemble_spawn_chunks_views(chunks_dir)
            else:
                self._build_transit_and_land_use_links(flt_tables)
                self._build_buildings_addresses_and_pois_links(flt_tables, ent_bld_expr)
                tracker.step(len(r8_cells), in_flight=0)
        t0 = log_perf("18.2 1-M Facade Snapping (LPT Micro-Batches & BOSA Short-Circuit)", t0, "build_super_magnet_store", conn=self.conn)

        with heartbeat_monitor("18.3 h3_res8 Nuisance Distances & 24 DaaS Variables", "build_super_magnet_store"):
            self._build_daas_morpho_and_road_canopy(road_src, out_div_lookup_table, flt_tables=flt_tables)
            self._build_daas_socio_and_final_tables(out_magnet_index_table, out_magnet_features_table)
        log_perf("18.3 24 DaaS Variables & 4-Table Materialization", t0, "build_super_magnet_store", conn=self.conn)

        export_rep = bool(self.config["build_super_magnet_store.export_ascii_reports"])
        if export_rep and reports_out_dir is not None:
            return self.generate_super_magnet_ascii_reports(reports_out_dir, out_magnet_index_table, out_magnet_features_table)
        return []
