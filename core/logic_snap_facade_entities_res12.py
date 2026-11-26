# core/logic_snap_facade_entities_res12.py

import logging
import math
import multiprocessing
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseMapReduceProcessor
from core.mixins.snap_facade_entities_res12 import (
    FacadeSnappingAuditMixin,
    FacadeSnappingLinksMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    ProgressTracker,
    heartbeat_monitor,
    log_perf,
)

logger = logging.getLogger(__name__)

_CHUNK_TABLES: Tuple[Tuple[str, str, str], ...] = (
    ("routes", "tmp_magnet_routes", "* FROM tmp_magnet_routes"),
    ("stops", "tmp_stop_magnet_links", "* FROM tmp_stop_magnet_links"),
    ("lu_links", "tmp_lu_magnet_links", "* FROM tmp_lu_magnet_links"),
    (
        "bld_master",
        "tmp_master_buildings",
        "entity_id, has_name, raw_subtype, raw_class, name_fr, name_nl, raw_height_m, raw_floors, h3_r9, area_2d_m2, centroid_3812 AS geometry "
        "FROM tmp_master_buildings WHERE is_owner_r8 OR entity_id IN (SELECT entity_id FROM tmp_bld_links_agg)",
    ),
    ("addr", "tmp_addr_magnet_links", "* FROM tmp_addr_magnet_links"),
    ("poi", "tmp_poi_magnet_links", "* FROM tmp_poi_magnet_links"),
    ("bld_active", "tmp_link_bld_active", "* FROM tmp_link_bld_active"),
    ("bld_agg", "tmp_bld_links_agg", "* FROM tmp_bld_links_agg"),
)

__all__ = ["SnapFacadeEntitiesRes12Processor"]


class SnapFacadeEntitiesRes12Processor(
    FacadeSnappingAuditMixin,
    FacadeSnappingLinksMixin,
    BaseMapReduceProcessor,
):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-37], [GLOBAL-ARC-42], [GLOBAL-ARC-43], [GLOBAL-ARC-44], [GLOBAL-ARC-48], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Data-Driven Spawn LPT h3_res8 1-M Facade Linker, BOSA Door Reconciliation, Anti-Clone Residential Lock
    & 3D Floor Cascade Engine.
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        config: Optional[Dict[str, Any]] = None,
        load_spatial: bool = True,
    ) -> None:
        super().__init__(conn, config=config, load_spatial=load_spatial)

    def _create_all_empty_outputs(
        self,
        out_magnet_features_table: str,
        out_magnet_bosa_stats_table: str,
        out_building_3d_table: str,
    ) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.create_empty_contract_relation(
            out_magnet_features_table, ParquetContractValidator.get_super_magnet_features_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_magnet_bosa_stats_table, ParquetContractValidator.get_magnet_bosa_stats_res12_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_building_3d_table, ParquetContractValidator.get_building_3d_bosa_res12_contract(metric_crs=self.metric_crs), is_view=False
        )

    def _prepare_road_magnets_input(
        self, road_magnets_expr: Optional[str], road_topo_expr: Optional[str]
    ) -> int:
        """1. Prepares tmp_road_magnets with all_norms_fr/nl from Stage 18 road_magnets_res12 and road_topology_res12."""
        if not road_magnets_expr or not self.get_relation_columns(road_magnets_expr):
            return 0
        snap_cfg = self.get_facade_snapping_cfg()
        for role_k, r in snap_cfg.items():
            if not r["source_schema"].strip() or not r["snapping_rule_enum"].strip():
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Empty source_schema/snapping_rule_enum for '{role_k}'.")
        self.register_street_lexical_macro(self.conn, self.config, "snap_facade_entities_res12")
        has_topo = bool(road_topo_expr and self.get_relation_columns(road_topo_expr))
        topo_cte = (
            f"SELECT h3_res12, "
            f"list_distinct(list(street_norm_fr) FILTER (WHERE street_norm_fr IS NOT NULL AND street_norm_fr != '')) AS t_norms_fr, "
            f"list_distinct(list(street_norm_nl) FILTER (WHERE street_norm_nl IS NOT NULL AND street_norm_nl != '')) AS t_norms_nl "
            f"FROM {road_topo_expr} GROUP BY 1"
            if has_topo
            else "SELECT 0::BIGINT AS h3_res12, []::VARCHAR[] AS t_norms_fr, []::VARCHAR[] AS t_norms_nl WHERE 1=0"
        )
        q_prep = (
            f"CREATE OR REPLACE TEMP TABLE tmp_road_magnets AS "
            f"WITH topo_norms AS ({topo_cte}) "
            f"SELECT m.magnet_id, m.h3_res12, m.h3_res11, m.h3_res9, m.h3_res8, COALESCE(m.div_hash_id, 0)::BIGINT AS div_hash_id, "
            f"m.segment_id, m.road_class, m.street_fr, m.street_nl, m.street_norm_fr, m.street_norm_nl, "
            f"CASE WHEN len(COALESCE(tn.t_norms_fr, [])) > 0 THEN tn.t_norms_fr "
            f"     WHEN COALESCE(m.street_norm_fr, '') != '' THEN [m.street_norm_fr] ELSE []::VARCHAR[] END AS all_norms_fr, "
            f"CASE WHEN len(COALESCE(tn.t_norms_nl, [])) > 0 THEN tn.t_norms_nl "
            f"     WHEN COALESCE(m.street_norm_nl, '') != '' THEN [m.street_norm_nl] ELSE []::VARCHAR[] END AS all_norms_nl, "
            f"ST_Centroid(m.geometry)::GEOMETRY('{self.metric_crs}') AS pt_0d_3812, "
            f"ST_X(ST_Centroid(m.geometry))::DOUBLE AS x_3812, ST_Y(ST_Centroid(m.geometry))::DOUBLE AS y_3812 "
            f"FROM {road_magnets_expr} m LEFT JOIN topo_norms tn ON m.h3_res12 = tn.h3_res12"
        )
        self.conn.execute(q_prep)
        res = self.conn.execute("SELECT COUNT(*) FROM tmp_road_magnets").fetchone()
        return int(res[0]) if res else 0

    @staticmethod
    def _process_chunk(
        batch_r8: List[int], chunk_id: int, config: Dict[str, Any], flt_tables: Dict[str, str],
        ent_bld_expr: Optional[str], magnets_expr: str, chunks_dir: Path, sql_meta: Optional[Dict[str, Any]] = None,
    ) -> int:
        """1. Executes 1-M facade snapping on an isolated h3_res8 micro-batch and returns block count."""
        conn_w, rg = BaseMapReduceProcessor.init_worker_connection(
            config, context_id=f"snap_worker_{chunk_id}", throttle_pyarrow=True, load_spatial=True, register_udfs=True
        )
        worker_proc: Optional[SnapFacadeEntitiesRes12Processor] = None
        try:
            SnapFacadeEntitiesRes12Processor.register_street_lexical_macro(conn_w, config, "snap_facade_entities_res12")
            worker_proc = SnapFacadeEntitiesRes12Processor(conn_w, config=config, load_spatial=False)
            worker_proc._build_transit_and_land_use_links(flt_tables, magnets_src_expr=magnets_expr, batch_r8=batch_r8, sql_meta=sql_meta)
            worker_proc._build_buildings_addresses_and_pois_links(flt_tables, ent_bld_expr, batch_r8=batch_r8, sql_meta=sql_meta)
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
            try:
                if worker_proc is not None:
                    worker_proc.cleanup()
            finally:
                conn_w.close()

    def _assemble_spawn_chunks_views(self, chunks_dir: Path) -> None:
        """1. Assembles virtual VIEWs over worker chunks and deduplicates cross-block building links [GLOBAL-ARC-44]."""
        for sub_name, tbl_name, _ in _CHUNK_TABLES:
            self.conn.execute(f"DROP TABLE IF EXISTS {tbl_name}")
            if sub_name == "bld_master":
                self.create_chunks_view(
                    tbl_name,
                    chunks_dir / sub_name,
                    select_clause=(
                        "entity_id, BOOL_OR(has_name) AS has_name, FIRST(raw_subtype ORDER BY h3_r9 ASC) AS raw_subtype, FIRST(raw_class ORDER BY h3_r9 ASC) AS raw_class, "
                        "FIRST(name_fr ORDER BY h3_r9 ASC) FILTER (WHERE name_fr IS NOT NULL) AS name_fr, FIRST(name_nl ORDER BY h3_r9 ASC) FILTER (WHERE name_nl IS NOT NULL) AS name_nl, "
                        "MAX(raw_height_m) AS raw_height_m, MAX(raw_floors) AS raw_floors, FIRST(h3_r9 ORDER BY h3_r9 ASC) AS h3_r9, "
                        "MAX(area_2d_m2) AS area_2d_m2, FIRST(geometry ORDER BY h3_r9 ASC) AS geometry"
                    ),
                    group_by="entity_id",
                )
            elif sub_name == "lu_links":
                self.create_chunks_view(
                    tbl_name,
                    chunks_dir / sub_name,
                    select_clause=(
                        "entity_id, BOOL_OR(has_name) AS has_name, FIRST(primary_cat) AS primary_cat, FIRST(secondary_cat) AS secondary_cat, "
                        "FIRST(tuple_slug) AS tuple_slug, FIRST(name_fr) FILTER (WHERE name_fr IS NOT NULL) AS name_fr, "
                        "FIRST(name_nl) FILTER (WHERE name_nl IS NOT NULL) AS name_nl, "
                        "FIRST(street_fr ORDER BY dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) FILTER (WHERE street_fr IS NOT NULL) AS street_fr, "
                        "FIRST(street_nl ORDER BY dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) FILTER (WHERE street_nl IS NOT NULL) AS street_nl, "
                        "FIRST(segment_id ORDER BY dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS segment_id, "
                        "FIRST(magnet_id ORDER BY dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS magnet_id, "
                        "list_sort(list_distinct(flatten(list(magnet_ids)))) AS magnet_ids, "
                        "FIRST(h3_res12 ORDER BY dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS h3_res12, "
                        "FIRST(h3_res11 ORDER BY dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS h3_res11, "
                        "FIRST(h3_res9 ORDER BY dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS h3_res9, "
                        "MIN(dist_centroid_m)::DOUBLE AS dist_centroid_m, MIN(dist_facade_m)::DOUBLE AS dist_facade_m"
                    ),
                    group_by="entity_id",
                )
            elif sub_name == "bld_agg":
                self.create_chunks_view(
                    tbl_name,
                    chunks_dir / sub_name,
                    select_clause=(
                        "entity_id, "
                        "FIRST(segment_id ORDER BY best_src_prio ASC, n_door_links DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS segment_id, "
                        "FIRST(magnet_id ORDER BY best_src_prio ASC, n_door_links DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS magnet_id, "
                        "list_sort(list_distinct(flatten(list(magnet_ids)))) AS magnet_ids, "
                        "FIRST(h3_res12 ORDER BY best_src_prio ASC, n_door_links DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS h3_res12, "
                        "FIRST(h3_res11 ORDER BY best_src_prio ASC, n_door_links DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS h3_res11, "
                        "FIRST(h3_res9 ORDER BY best_src_prio ASC, n_door_links DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) AS h3_res9, "
                        "FIRST(street_fr ORDER BY best_src_prio ASC, n_door_links DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) FILTER (WHERE street_fr IS NOT NULL) AS street_fr, "
                        "FIRST(street_nl ORDER BY best_src_prio ASC, n_door_links DESC, dist_facade_m ASC NULLS LAST, h3_res12 ASC, segment_id ASC) FILTER (WHERE street_nl IS NOT NULL) AS street_nl, "
                        "MIN(dist_centroid_m)::DOUBLE AS dist_centroid_m, MIN(dist_facade_m)::DOUBLE AS dist_facade_m, "
                        "MIN(best_src_prio)::SMALLINT AS best_src_prio, SUM(n_door_links)::INTEGER AS n_door_links"
                    ),
                    group_by="entity_id",
                )
            else:
                self.create_chunks_view(tbl_name, chunks_dir / sub_name)

    def process_snap_facade_entities_res12(
        self,
        flt_tables: Dict[str, str],
        ent_bld_expr: Optional[str],
        road_magnets_expr: Optional[str],
        road_topo_expr: Optional[str],
        out_magnet_features_table: str,
        out_magnet_bosa_stats_table: str,
        out_building_3d_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes LPT spawn h3_res8 1-M facade snapping, BOSA anti-clone lock, and 3-table materialization."""
        t0 = time.time()
        n_mag = self._prepare_road_magnets_input(road_magnets_expr, road_topo_expr)
        if n_mag == 0:
            logger.warning("[GLOBAL-ARC-14] Empty state detected in snap_facade_entities_res12.")
            self._create_all_empty_outputs(
                out_magnet_features_table, out_magnet_bosa_stats_table, out_building_3d_table
            )
            return []

        r8_cells = self._get_lpt_sorted_r8_cells(flt_tables)
        sql_meta = self._resolve_snapping_sql_meta(flt_tables, ent_bld_expr)
        is_main = multiprocessing.current_process().name == "MainProcess"
        all_pq = all("read_parquet" in str(v) for v in flt_tables.values()) and (not ent_bld_expr or "read_parquet" in ent_bld_expr)
        r8_batch_sz = max(1, int(self.config["snap_facade_entities_res12.r8_micro_batch_size"]))
        max_w = max(1, int(self.config["global.cpu_max_workers"]))
        lpt_rank = {c: i for i, c in enumerate(r8_cells)}
        r8_sorted = sorted(r8_cells)
        step = min(max(r8_batch_sz * 4, 16), max(r8_batch_sz, math.ceil(len(r8_sorted) / max(1, max_w * 4))))
        batches = sorted([r8_sorted[i : i + step] for i in range(0, len(r8_sorted), step)], key=lambda b: min(lpt_rank[c] for c in b))
        pool_workers = min(len(batches), max_w)
        tracker = ProgressTracker(total=max(1, len(r8_cells)), in_flight=pool_workers, unit="blk")
        used_spawn_views = False
        with heartbeat_monitor("19.1 Spawn h3_res8 1-M Facade Snapping & BOSA Reconciliation", "snap_facade_entities_res12", tracker=tracker):
            if is_main and all_pq and len(r8_cells) >= 4 and max_w > 1:
                root_tmp, chunks_dir = self.create_temp_workspace("snap_r8_chunks")
                mag_pq = root_tmp / "prepped_road_magnets.parquet"
                rg = int(self.config["global.parquet_row_group_size"])
                mag_rg = max(2048, min(rg, math.ceil(n_mag / max(1, len(batches)))))
                self.conn.execute(
                    f"COPY (SELECT * FROM tmp_road_magnets ORDER BY h3_res8 ASC, h3_res9 ASC, h3_res12 ASC) "
                    f"TO '{mag_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {mag_rg})"
                )
                logger.info(
                    f"       -> LPT Work-Stealing [snap_facade_entities_res12]: {len(r8_cells)} h3_res8 blocks in {len(batches)} micro-batches across {pool_workers} workers"
                )
                try:
                    self.run_spawn_process_pool(
                        self._process_chunk, batches, dict(self.config), flt_tables, ent_bld_expr,
                        f"read_parquet('{mag_pq.as_posix()}')", chunks_dir, sql_meta,
                        max_workers=pool_workers, on_chunk_done=lambda n_done: tracker.step(int(n_done)),
                    )
                finally:
                    mag_pq.unlink(missing_ok=True)
                self._assemble_spawn_chunks_views(chunks_dir)
                used_spawn_views = True
            else:
                self._build_transit_and_land_use_links(flt_tables, sql_meta=sql_meta)
                self._build_buildings_addresses_and_pois_links(flt_tables, ent_bld_expr, sql_meta=sql_meta)
                tracker.step(len(r8_cells), in_flight=0)
        t0 = log_perf("19.1 1-M Facade Snapping & BOSA Door Reconciliation", t0, "snap_facade_entities_res12", conn=self.conn)

        with heartbeat_monitor("19.2 BOSA Anti-Clone Lock, 3D Cascade & 3-Table Materialization", "snap_facade_entities_res12"):
            try:
                self._build_bosa_3d_and_final_tables(out_building_3d_table, out_magnet_bosa_stats_table, out_magnet_features_table)
            finally:
                if used_spawn_views:
                    for _, tbl_name, _ in _CHUNK_TABLES:
                        self.conn.execute(f"DROP VIEW IF EXISTS {tbl_name}")
                    self.cleanup()
        log_perf("19.2 BOSA 3D Cascade & 3-Table Materialization", t0, "snap_facade_entities_res12", conn=self.conn)

        if reports_out_dir is not None and bool(self.config["snap_facade_entities_res12.export_ascii_reports"]):
            _, rep_txt = self.generate_facade_snapping_audit_report(
                reports_out_dir, out_magnet_features_table, out_magnet_bosa_stats_table, out_building_3d_table
            )
            return [rep_txt]
        return []
