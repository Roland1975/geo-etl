# core/logic_infra_build_routing_pillars.py

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json, logging, shutil, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import duckdb, h3.api.basic_int as h3_int, pyarrow as pa, pyarrow.parquet as pq

from core.base_processor import BaseProcessor
from core.mixins.infra_build_routing_pillars import InfraPillarsRoutingMixin, InfraProbesAndManifestMixin
from core.udfs.udfs_polyfill_flat import expand_h3_grid_rings_to_flat_arrow_table
from core.udfs.udfs_spatial import _H3_PARENT_MACRO_SQL
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
from core.utils.execution.exec_valhalla_isochrone_mask import build_sparse_delta_items_from_view
from core.utils.execution.exec_valhalla_v3_layout import write_valhalla_v3_manifests_atomic
from core.utils.utils_execution import ProgressTracker, call_valhalla_matrix_batch, coalesce_valhalla_r7_tasks, get_thread_valhalla_session, heartbeat_monitor, log_perf, write_valhalla_chunk_parquet

logger = logging.getLogger(__name__)
_SQL_DIR = Path("core/sql/infra_build_routing_pillars")
_STAGE_ID = "infra_build_routing_pillars"
_NMS_MARKER, _SPARSE_MARKER, _MACRO_MARKER = "-- [NMS_ELECT_START]", "-- [SPARSE_WAVE_START]", "-- [MACRO_WAVE_START]"
_TRANSIT_ISOCHRONE_PREFILTER_CAP_MIN: int = 30
__all__ = ["InfraBuildRoutingPillarsProcessor"]


class InfraBuildRoutingPillarsProcessor(InfraProbesAndManifestMixin, InfraPillarsRoutingMixin, BaseProcessor):
    """[REG-VAL-06], [REG-VAL-07], [REG-VAL-08], [REG-VAL-09], [REG-VAL-11], [GLOBAL-ARC-10], [GLOBAL-ARC-20], [GLOBAL-ARC-25],
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49],
    [GLOBAL-ARC-50], [GLOBAL-ARC-51], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    INFRA Stage 50: GTFS snapping, NMS fusion & shared routing pillars (edges_res11 & macro_edges_res9)."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self.pillars_memory_limit_gb: int = max(1, int(self.config[f"{_STAGE_ID}.pillars_memory_limit_gb"]))
        self.conn.execute(f"SET memory_limit = '{self.pillars_memory_limit_gb}GB'")

    def _expand_nms_rings(self, ring_k: int, nms_k: int) -> int:
        """[REG-VAL-08] [GLOBAL-ARC-45] [GLOBAL-ARC-49] Zero-UNNEST PyArrow Ring-k & NMS k-ring expansion."""
        mass_cells = [int(r[0]) for r in self.conn.execute("SELECT DISTINCT cell_h3 FROM tmp_infra_nms_cell_masses WHERE cell_h3 > 0 ORDER BY 1").fetchall()]
        if not mass_cells:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_ring3_expansion_pairs AS SELECT 0::BIGINT AS center_cell, 0::BIGINT AS neighbor_cell, 0::INTEGER AS ring_dist WHERE 1=0; CREATE OR REPLACE TEMP VIEW tmp_nms_k3_pairs AS SELECT * FROM tmp_ring3_expansion_pairs WHERE ring_dist BETWEEN 1 AND 1")
            return 0
        seed_arrow = expand_h3_grid_rings_to_flat_arrow_table(mass_cells, ring_k, include_center=True)
        r3_arrow = expand_h3_grid_rings_to_flat_arrow_table(sorted(set(seed_arrow.column("neighbor_cell").to_pylist())), max(ring_k, nms_k), include_center=True)
        self.conn.register("tmp_infra_ring3_arrow", r3_arrow)
        try:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_ring3_expansion_pairs AS SELECT * FROM tmp_infra_ring3_arrow")
        finally:
            self.conn.unregister("tmp_infra_ring3_arrow")
        self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_nms_k3_pairs AS SELECT * FROM tmp_ring3_expansion_pairs WHERE ring_dist BETWEEN 1 AND {nms_k}")
        return int(r3_arrow.num_rows)

    def _dispatch_valhalla_matrix_tasks(
        self, tasks_spec: List[Tuple[str, List[Any], List[Tuple[int, float, float]]]], origin_col: str, skip_self_loop: bool, wave_label: str,
    ) -> Tuple[Optional[Path], Optional[Path], int]:
        """[REG-VAL-09] [GLOBAL-ARC-27] [GLOBAL-ARC-43] Dispatches matrix HTTP tasks into ZSTD chunks."""
        if not tasks_spec: return None, None, 0
        c = self.config
        api_urls = [str(u) for u in c[f"{_STAGE_ID}.valhalla_api_urls"]]
        timeout_s, src_step, tgt_step, max_eff_src = int(c[f"{_STAGE_ID}.valhalla_timeout_sec"]), int(c[f"{_STAGE_ID}.valhalla_matrix_src_chunk"]), int(c[f"{_STAGE_ID}.valhalla_matrix_tgt_chunk"]), int(c[f"{_STAGE_ID}.valhalla_max_eff_src_step"])
        io_workers = max(1, min(int(c[f"{_STAGE_ID}.valhalla_io_workers"]), int(c["global.io_max_workers"])))
        inflight_mult, rg_size, flush_min = int(c["global.valhalla_max_inflight_multiplier"]), int(c["global.parquet_row_group_size"]), int(c[f"{_STAGE_ID}.chunk_flush_min_rows"])
        neg_codes = [int(x) for x in c["global.valhalla_negative_cache_error_codes"]]
        wave_root, chunks_dir = self.create_temp_workspace(f"stage50_{origin_col}")
        write_valhalla_chunk_parquet(chunks_dir / "chunk_0.parquet", [], rg_size, origin_col=origin_col)
        tracker = ProgressTracker(total=len(tasks_spec), in_flight=min(io_workers, len(tasks_spec)), unit="req")
        chunk_idx, row_buf = 1, []
        with heartbeat_monitor(f"50.HTTP {wave_label}", _STAGE_ID, tracker=tracker):
            max_inflight, task_iter = io_workers * inflight_mult, iter(enumerate(tasks_spec))
            pending: Set[Any] = set()
            pool, aborted = ThreadPoolExecutor(max_workers=io_workers), False
            try:
                while True:
                    while len(pending) < max_inflight:
                        nxt = next(task_iter, None)
                        if nxt is None: break
                        idx, (m, s_list, t_list) = nxt
                        pending.add(pool.submit(call_valhalla_matrix_batch, api_urls, m, s_list, t_list, timeout_s, src_step, tgt_step, idx, skip_self_loop, True, neg_codes, max_eff_src))
                    if not pending: break
                    done, pending = wait(pending, return_when=FIRST_COMPLETED)
                    for fut in done:
                        rows = fut.result(); tracker.step(1)
                        if rows:
                            row_buf.extend(rows)
                            if len(row_buf) >= flush_min:
                                write_valhalla_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size, origin_col=origin_col)
                                chunk_idx += 1; row_buf.clear()
                if row_buf:
                    write_valhalla_chunk_parquet(chunks_dir / f"chunk_{chunk_idx}.parquet", row_buf, rg_size, origin_col=origin_col); row_buf.clear()
            except Exception as exc:
                aborted = True
                for pf in pending: pf.cancel()
                pool.shutdown(wait=False, cancel_futures=True)
                shutil.rmtree(wave_root, ignore_errors=True); (self._temp_dirs.remove(wave_root) if wave_root in self._temp_dirs else None)
                logger.error(f"[GLOBAL-ARC-27] [REG-VAL-09] Stage 50 Valhalla worker failure ({wave_label}): {exc}")
                raise RuntimeError(f"[GLOBAL-ARC-27] [REG-VAL-09] Stage 50 Valhalla worker failure ({wave_label}): {exc}") from exc
            finally:
                try:
                    if not aborted: pool.shutdown(wait=True)
                finally:
                    get_thread_valhalla_session(close_all=True)
        return wave_root, chunks_dir, len(tasks_spec)

    def _compile_pillar_waves(
        self, pillar_kind: str, v3_paths: Dict[str, Any], req_tiles: Sequence[str], lineage_hashes: Dict[str, str],
        wave_sql: str, halo_ring_k: int, fallback_ring_k: int = 0,
    ) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], List[Path]]:
        """[REG-VAL-07] [REG-VAL-11] Compiles H3 Res 6 waves (idempotence, sentinels, halo, P3, ANTI JOIN delta, upsert)."""
        is_sparse = pillar_kind == "edges_res11"
        tbl_name, origin_col = ("edges_res11_cache", "origin_res11") if is_sparse else ("macro_edges_res9_cache", "parent_res9")
        srcs_tbl, tgts_tbl, iso_tbl = ("tmp_infra_sparse_srcs_flat", "tmp_infra_sparse_tgts_flat", "tmp_infra_iso_reach") if is_sparse else ("tmp_infra_macro_srcs_flat", "tmp_infra_macro_tgts_flat", "tmp_infra_macro_iso_reach")
        out_dir = Path(v3_paths["edges_res11_dir"] if is_sparse else v3_paths["macro_edges_res9_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        c = self.config
        force_rebuild, wave_size, iso_ring_k, rg_sz = bool(c[f"{_STAGE_ID}.force_rebuild_pillars"]), max(1, int(c[f"{_STAGE_ID}.h3_res6_wave_size"])), int(c[f"{_STAGE_ID}.isochrone_prefilter_ring_k"]), int(c["global.parquet_row_group_size"])
        src_step, tgt_step, max_eff_src, coalesce_res = int(c[f"{_STAGE_ID}.valhalla_matrix_src_chunk"]), int(c[f"{_STAGE_ID}.valhalla_matrix_tgt_chunk"]), int(c[f"{_STAGE_ID}.valhalla_max_eff_src_step"]), int(c["global.valhalla_coalesce_parent_h3_res"])
        if max_eff_src < 1:
            logger.error(f"[REG-VAL-09] [GLOBAL-ARC-25] valhalla_max_eff_src_step must be >= 1, got {max_eff_src}.")
            raise ValueError(f"[REG-VAL-09] [GLOBAL-ARC-25] valhalla_max_eff_src_step must be >= 1, got {max_eff_src}.")
        prev_tiles: Dict[str, Any] = {}
        man_p = Path(v3_paths["manifest_path"])
        if man_p.is_file():
            try:
                raw_m = json.loads(man_p.read_text(encoding="utf-8"))
                pt = raw_m.get("tables", {}).get(tbl_name, {}).get("tiles") if isinstance(raw_m, dict) else None
                if isinstance(pt, dict): prev_tiles = pt
            except (OSError, ValueError) as exc:
                logger.warning(f"[REG-VAL-11] Ignoring unreadable manifest {man_p}: {exc}")
        disk_parts = list_h3_res6_partitions(out_dir)
        active_r6_set = {f"{int(r[0]):x}" for r in self.conn.execute("SELECT DISTINCT h3_res6 FROM tmp_infra_all_origins WHERE h3_res6 > 0").fetchall() if r[0]}
        tiles_upd: Dict[str, Dict[str, Any]] = {}; validated_paths: List[Path] = []; to_compute: List[str] = []
        skipped_cnt, sentinel_cnt, tot_hits, tot_delta, tot_reqs = 0, 0, 0, 0, 0
        for t_hex in req_tiles:
            pm = prev_tiles.get(t_hex)
            if (not force_rebuild and isinstance(pm, dict) and pm.get("status") == "complete"
                    and pm.get("overture_origins_hash") == lineage_hashes["overture_origins_hash"]
                    and pm.get("overture_targets_hash") == lineage_hashes["overture_targets_hash"]
                    and pm.get("routing_cfg_hash") == lineage_hashes["routing_cfg_hash"]
                    and t_hex in disk_parts and disk_parts[t_hex].is_file()):
                skipped_cnt += 1; validated_paths.append(disk_parts[t_hex])
                if bool(pm.get("sentinel")) or int(pm.get("rows", 0)) == 0: sentinel_cnt += 1
                continue
            if t_hex not in active_r6_set:
                s_meta, s_path = self.upsert_v3_pillar_tile_atomic(v3_paths, pillar_kind, t_hex, origin_col, None, lineage_hashes, is_sentinel=True, force_rebuild=force_rebuild)
                tiles_upd[t_hex] = s_meta; validated_paths.append(s_path); sentinel_cnt += 1
                continue
            to_compute.append(t_hex)
        waves = [to_compute[i : i + wave_size] for i in range(0, len(to_compute), wave_size)]
        wave_drop_sql = f"DROP VIEW IF EXISTS v_stage50_http_delta; DROP VIEW IF EXISTS v_stage50_cand; DROP TABLE IF EXISTS tmp_stage50_delta; DROP TABLE IF EXISTS tmp_infra_wave_origins; DROP TABLE IF EXISTS tmp_infra_halo_r6; DROP TABLE IF EXISTS {iso_tbl}; DROP TABLE IF EXISTS {srcs_tbl}; DROP TABLE IF EXISTS {tgts_tbl}; DROP TABLE IF EXISTS tmp_infra_macro_parents"
        for w_idx, w_tiles in enumerate(waves):
            w_root: Optional[Path] = None
            try:
                w_ints = [int(t, 16) for t in w_tiles]
                self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_infra_wave_origins AS SELECT * FROM tmp_infra_all_origins WHERE h3_res6 IN ({', '.join(str(x) for x in w_ints)})")
                halo_cells = sorted({int(c_id) for t_int in w_ints for c_id in h3_int.grid_disk(t_int, halo_ring_k)})
                self.conn.register("v_stage50_halo", pa.Table.from_pydict({"h3_res6": pa.array(halo_cells, type=pa.int64())}))
                try: self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_infra_halo_r6 AS SELECT h3_res6 FROM v_stage50_halo")
                finally: self.conn.unregister("v_stage50_halo")
                cand_t9_sql: Optional[str] = None
                if not is_sparse:
                    wb = self.conn.execute("SELECT MIN(x_3812), MAX(x_3812), MIN(y_3812), MAX(y_3812) FROM tmp_infra_wave_origins").fetchone()
                    rr = self.conn.execute("SELECT GREATEST(COALESCE(MAX(radius_m), 45000.0), 15000.0), GREATEST(COALESCE(MAX(radius_m) FILTER (WHERE tier_idx = 2), 30000.0), 15000.0) FROM tmp_infra_macro_radii").fetchone() if (wb and wb[0] is not None) else None
                    if wb is None or wb[0] is None:
                        cand_t9_sql = "SELECT DISTINCT target_res9 FROM tmp_infra_macro_all_targets WHERE FALSE"
                    else:
                        iso_pad, r_max_v = max(0, iso_ring_k) * 500.0, float(rr[0]) if rr else 45000.0
                        r_rare, r_dense = r_max_v + iso_pad, max(r_max_v, 2.0 * (float(rr[1]) if rr else 30000.0)) + iso_pad
                        cand_t9_sql = f"SELECT DISTINCT target_res9 FROM tmp_infra_macro_all_targets WHERE target_res9 > 0 AND ((NOT is_dense_grp AND x_3812 BETWEEN {float(wb[0]) - r_rare} AND {float(wb[1]) + r_rare} AND y_3812 BETWEEN {float(wb[2]) - r_rare} AND {float(wb[3]) + r_rare}) OR (is_dense_grp AND x_3812 BETWEEN {float(wb[0]) - r_dense} AND {float(wb[1]) + r_dense} AND y_3812 BETWEEN {float(wb[2]) - r_dense} AND {float(wb[3]) + r_dense}))"
                self.hydrate_wave_isochrone_reachability(v3_paths, w_tiles, iso_tbl, iso_ring_k, _TRANSIT_ISOCHRONE_PREFILTER_CAP_MIN, cand_t9_sql=cand_t9_sql)
                self.conn.execute(wave_sql)
                if not is_sparse and fallback_ring_k > halo_ring_k:
                    has_dense = int((self.conn.execute("SELECT COUNT(*) FROM tmp_infra_macro_all_targets WHERE is_dense_grp").fetchone() or (0,))[0])
                    t_cnt = int((self.conn.execute(f"SELECT COUNT(*) FROM {tgts_tbl}").fetchone() or (0,))[0])
                    b_cnt = int((self.conn.execute("SELECT COUNT(DISTINCT block_res8) FROM tmp_infra_macro_parents").fetchone() or (0,))[0])
                    if has_dense > 0 and t_cnt < b_cnt:
                        fb_cells = sorted({int(c_id) for t_int in w_ints for c_id in h3_int.grid_disk(t_int, fallback_ring_k)})
                        self.conn.register("v_stage50_halo_fb", pa.Table.from_pydict({"h3_res6": pa.array(fb_cells, type=pa.int64())}))
                        try: self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_infra_halo_r6 AS SELECT h3_res6 FROM v_stage50_halo_fb")
                        finally: self.conn.unregister("v_stage50_halo_fb")
                        self.conn.execute(wave_sql)
                sc = f"AND s.{origin_col} != t.target_res11" if is_sparse else ""
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW v_stage50_cand AS "
                    f"SELECT s.block_res8, s.{origin_col}, s.lon AS s_lon, s.lat AS s_lat, t.target_res11, t.lon AS t_lon, t.lat AS t_lat, 'pedestrian'::VARCHAR AS mode FROM {srcs_tbl} s JOIN {tgts_tbl} t ON s.block_res8 = t.block_res8 WHERE t.elig_walk {sc} "
                    f"UNION ALL SELECT s.block_res8, s.{origin_col}, s.lon, s.lat, t.target_res11, t.lon, t.lat, 'bicycle'::VARCHAR FROM {srcs_tbl} s JOIN {tgts_tbl} t ON s.block_res8 = t.block_res8 WHERE t.elig_bike {sc} "
                    f"UNION ALL SELECT s.block_res8, s.{origin_col}, s.lon, s.lat, t.target_res11, t.lon, t.lat, 'auto'::VARCHAR FROM {srcs_tbl} s JOIN {tgts_tbl} t ON s.block_res8 = t.block_res8 WHERE t.elig_auto {sc}"
                )
                n_total = int((self.conn.execute("SELECT COUNT(*) FROM v_stage50_cand").fetchone() or (0,))[0])
                existing_w = [disk_parts[t] for t in w_tiles if (not force_rebuild and t in disk_parts and disk_parts[t].is_file())]
                if n_total > 0 and existing_w:
                    p_list = ", ".join("'" + p.as_posix().replace("'", "''") + "'" for p in existing_w)
                    self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_stage50_delta AS SELECT c.* FROM v_stage50_cand c ANTI JOIN read_parquet([{p_list}], hive_partitioning=false) k ON c.{origin_col} = k.{origin_col} AND c.target_res11 = k.target_res11 AND c.mode = k.mode")
                    n_delta = int((self.conn.execute("SELECT COUNT(*) FROM tmp_stage50_delta").fetchone() or (0,))[0])
                    n_hits, delta_src = max(0, n_total - n_delta), "tmp_stage50_delta"
                else:
                    n_hits, n_delta, delta_src = 0, n_total, "v_stage50_cand"
                tot_hits += n_hits; tot_delta += n_delta
                tasks_spec = coalesce_valhalla_r7_tasks(build_sparse_delta_items_from_view(self.conn, delta_src, origin_col), src_step, tgt_step, coalesce_res, max_eff_src) if n_delta > 0 else []
                self.conn.execute(wave_drop_sql)
                w_root, w_dir, w_reqs = self._dispatch_valhalla_matrix_tasks(tasks_spec, origin_col, is_sparse, f"{pillar_kind} wave {w_idx + 1}/{len(waves)} ({len(w_tiles)} r6)")
                tot_reqs += w_reqs
                part_by_r6: Dict[int, Path] = {}
                if w_root is not None and w_dir is not None and any(w_dir.glob("*.parquet")):
                    part_dir = w_root / "by_res6"; part_dir.mkdir(parents=True, exist_ok=True)
                    g_esc, p_esc = (w_dir / "*.parquet").as_posix().replace("'", "''"), part_dir.as_posix().replace("'", "''")
                    self.conn.execute(_H3_PARENT_MACRO_SQL)
                    self.conn.execute(f"COPY (SELECT {origin_col}::BIGINT AS {origin_col}, target_res11::BIGINT AS target_res11, mode::VARCHAR AS mode, travel_time_sec::INTEGER AS travel_time_sec, network_dist_m::INTEGER AS network_dist_m, h3_to_parent_macro({origin_col}, 6)::BIGINT AS h3_res6 FROM read_parquet('{g_esc}', hive_partitioning=false)) TO '{p_esc}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_sz}, PARTITION_BY (h3_res6), OVERWRITE_OR_IGNORE)")
                    shutil.rmtree(w_dir, ignore_errors=True)
                    part_by_r6 = {int(sub.name.split("=", 1)[1]): sub for sub in part_dir.iterdir() if sub.is_dir() and sub.name.startswith("h3_res6=") and any(sub.glob("*.parquet"))}
                for t_hex in w_tiles:
                    tile_sub = part_by_r6.get(int(t_hex, 16))
                    tile_delta_expr = f"read_parquet('{(tile_sub / '*.parquet').as_posix().replace(chr(39), chr(39) * 2)}', hive_partitioning=false)" if tile_sub is not None else None
                    t_meta, t_path = self.upsert_v3_pillar_tile_atomic(v3_paths, pillar_kind, t_hex, origin_col, tile_delta_expr, lineage_hashes, is_sentinel=False, force_rebuild=force_rebuild, pre_partitioned=True)
                    tiles_upd[t_hex] = t_meta; validated_paths.append(t_path)
                    if bool(t_meta["sentinel"]): sentinel_cnt += 1
            finally:
                self.conn.execute(wave_drop_sql)
                if w_root is not None:
                    shutil.rmtree(w_root, ignore_errors=True)
                    if w_root in self._temp_dirs: self._temp_dirs.remove(w_root)
        final_parts = list_h3_res6_partitions(out_dir)
        stats = {
            "required_tiles": len(req_tiles), "complete_tiles": sum(1 for t in req_tiles if t in final_parts), "sentinels": sentinel_cnt, "skipped_tiles": skipped_cnt,
            "computed_tiles": len(to_compute), "hits": tot_hits, "delta": tot_delta, "http_reqs": tot_reqs,
            "total_rows": sum(int(pq.read_metadata(final_parts[t].as_posix()).num_rows) for t in req_tiles if t in final_parts),
        }
        return stats, tiles_upd, validated_paths

    def process_build_routing_pillars(
        self, ov_routing_exprs: Dict[str, str], transit_stop_expr: str, out_tables: Dict[str, str],
        lineage_hashes: Dict[str, str], required_tiles: Optional[Sequence[str]] = None, reports_out_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """[REG-VAL-07] [REG-VAL-08] [REG-VAL-11] Orchestrates Stage 50 Pass 1 (NMS Fusion) & Passes 2-3 (Shared Pillars)."""
        t0, c = time.time(), self.config
        cfg = self.load_stage50_cfgs_and_sources()
        v3_paths = cfg["v3_paths"]
        eff_hashes = {"overture_origins_hash": str(lineage_hashes["overture_origins_hash"]), "overture_targets_hash": str(lineage_hashes["overture_targets_hash"]), "routing_cfg_hash": str(cfg["routing_cfg_hash"])}
        req_tiles = sorted(set(required_tiles)) if required_tiles is not None else compute_toi_required_h3_res6(c)
        orig_expr = ov_routing_exprs["ov_origins_res11"]
        if int((self.conn.execute(f"SELECT COUNT(*) FROM {orig_expr}").fetchone() or (0,))[0]) == 0:
            self.load_stage50_cfgs_and_sources(out_tables=out_tables, materialize_empty=True)
            sp_upd: Dict[str, Dict[str, Any]] = {}; mc_upd: Dict[str, Dict[str, Any]] = {}; val_paths: List[Path] = []
            for t_hex in req_tiles:
                sm, sp_p = self.upsert_v3_pillar_tile_atomic(v3_paths, "edges_res11", t_hex, "origin_res11", None, eff_hashes, is_sentinel=True)
                mm, mc_p = self.upsert_v3_pillar_tile_atomic(v3_paths, "macro_edges_res9", t_hex, "parent_res9", None, eff_hashes, is_sentinel=True)
                sp_upd[t_hex], mc_upd[t_hex] = sm, mm; val_paths.extend([sp_p, mc_p])
            write_valhalla_v3_manifests_atomic(v3_paths, table_updates={"edges_res11_cache": {"dir": "shared_routing/edges_res11_cache", "tiles": sp_upd}, "macro_edges_res9_cache": {"dir": "shared_routing/macro_edges_res9_cache", "tiles": mc_upd}}, lineage_hashes=eff_hashes)
            empty_st = {"required_tiles": len(req_tiles), "complete_tiles": len(req_tiles), "sentinels": len(req_tiles), "skipped_tiles": 0, "computed_tiles": 0, "hits": 0, "delta": 0, "http_reqs": 0, "total_rows": 0}
            return {"v3_paths": v3_paths, "lineage_hashes": eff_hashes, "sparse": empty_st, "macro": empty_st, "validated_partitions": val_paths, "osm_graph_hash": v3_paths["osm_graph_hash"], **eff_hashes, "memory_limit_gb": self.pillars_memory_limit_gb, "elapsed_s": round(time.time() - t0, 2)}

        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_infra_n3_ov_masses AS SELECT * FROM {ov_routing_exprs['overture_n3_cell_masses_res9']}")
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_infra_all_origins AS SELECT origin_res11::BIGINT AS origin_res11, COALESCE(NULLIF(h3_res9, 0), h3_to_parent_macro(origin_res11, 9))::BIGINT AS h3_res9, COALESCE(NULLIF(h3_res8, 0), h3_to_parent_macro(origin_res11, 8))::BIGINT AS block_res8, h3_to_parent_macro(origin_res11, 6)::BIGINT AS h3_res6, road_class::VARCHAR AS road_class, flow_direction::VARCHAR AS flow_direction, is_true_intersection::BOOLEAN AS is_true_intersection, n_child_res12::SMALLINT AS n_child_res12, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {orig_expr} WHERE origin_res11 IS NOT NULL AND origin_res11 > 0")
        max_w, max_b, max_a = float(c[f"{_STAGE_ID}.max_walk_euclid_m"]), float(c[f"{_STAGE_ID}.max_bike_euclid_m"]), float(c[f"{_STAGE_ID}.max_auto_euclid_m"])
        sql_01 = self.render_sql(
            (_SQL_DIR / "01_nms_fusion_and_sparse_p3.sql").read_text(encoding="utf-8"),
            flt_stop_expr=transit_stop_expr, origins_res11_expr=orig_expr, stop_snap_max_dist_m=cfg["stop_snap_max_dist_m"], stop_default_op=cfg["stop_default_op"], stop_default_type=cfg["stop_default_type"],
            out_targets_0d_table=out_tables["targets_0d_transit_res11"], out_elected_poles_table=out_tables["elected_nms_poles_infra_res11"],
            targets_0d_expr=ov_routing_exprs["targets_0d_overture_res11"], targets_1d_expr=ov_routing_exprs["ov_targets_1d_line_res11"],
            targets_2d_s1_expr=ov_routing_exprs["ov_targets_2d_single_street"], targets_2d_sn_expr=ov_routing_exprs["ov_targets_2d_multi_street"], elected_poles_expr=ov_routing_exprs["ov_elected_nms_poles_res11"],
            max_walk_d2=max_w * max_w, max_bike_d2=max_b * max_b, max_auto_d2=max_a * max_a, point_fallback_buffer_m=float(c[f"{_STAGE_ID}.block_res8_radius_pad_m"]),
            halo_ring_k=int(c[f"{_STAGE_ID}.valhalla_iso_covered_margin_cap"]), valhalla_fetch_margin_cap=int(c[f"{_STAGE_ID}.valhalla_fetch_margin_cap"]),
        )
        s1_a, s1_rest = sql_01.split(_NMS_MARKER, 1)
        s1_b, s1_sparse = s1_rest.split(_SPARSE_MARKER, 1)
        self.conn.execute(s1_a); self._expand_nms_rings(cfg["ring_k"], cfg["nms_k"]); self.conn.execute(s1_b)
        self.conn.execute("DROP VIEW IF EXISTS tmp_nms_k3_pairs; DROP TABLE IF EXISTS tmp_ring3_expansion_pairs; DROP TABLE IF EXISTS tmp_infra_nms_cell_masses; DROP TABLE IF EXISTS tmp_infra_n3_ov_masses")
        t1 = log_perf("50.1 Transit Snapping & NMS Fusion (N1_transit + N3_core)", t0, _STAGE_ID, conn=self.conn)
        sp_stats, sp_upd, sp_paths = self._compile_pillar_waves("edges_res11", v3_paths, req_tiles, eff_hashes, s1_sparse, int(c[f"{_STAGE_ID}.sparse_halo_ring_k"]))
        t2 = log_perf("50.2 Sparse edges_res11 Pillar Waves (halo k=3 + P3)", t1, _STAGE_ID, conn=self.conn)
        self.conn.register("v_stage50_radii", pa.Table.from_pydict({"tier_idx": pa.array([1, 2, 3], type=pa.int32()), "radius_m": pa.array(cfg["rare_radii"], type=pa.float64())}))
        try: self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_infra_macro_radii AS SELECT * FROM v_stage50_radii")
        finally: self.conn.unregister("v_stage50_radii")
        sql_02 = self.render_sql(
            (_SQL_DIR / "02_macro_hybrid_and_p3.sql").read_text(encoding="utf-8"),
            targets_0d_expr=ov_routing_exprs["targets_0d_overture_res11"], out_targets_0d_table=out_tables["targets_0d_transit_res11"],
            targets_1d_expr=ov_routing_exprs["ov_targets_1d_line_res11"], targets_2d_s1_expr=ov_routing_exprs["ov_targets_2d_single_street"],
            targets_2d_sn_expr=ov_routing_exprs["ov_targets_2d_multi_street"], elected_poles_expr=ov_routing_exprs["ov_elected_nms_poles_res11"],
            out_elected_poles_table=out_tables["elected_nms_poles_infra_res11"], max_walk_d2=max_w * max_w, max_bike_d2=max_b * max_b, valhalla_fetch_margin_cap=int(c[f"{_STAGE_ID}.valhalla_fetch_margin_cap"]),
        )
        s2_prep, s2_wave = sql_02.split(_MACRO_MARKER, 1)
        self.conn.execute(s2_prep)
        mc_stats, mc_upd, mc_paths = self._compile_pillar_waves("macro_edges_res9", v3_paths, req_tiles, eff_hashes, s2_wave, int(c[f"{_STAGE_ID}.macro_dense_halo_ring_k"]), fallback_ring_k=int(c[f"{_STAGE_ID}.macro_dense_fallback_ring_k"]))
        log_perf("50.3 Macro edges_res9 Hybrid Pillar Waves (15->30->45km + k=4/8 + P3)", t2, _STAGE_ID, conn=self.conn)
        write_valhalla_v3_manifests_atomic(v3_paths, table_updates={"edges_res11_cache": {"dir": "shared_routing/edges_res11_cache", "tiles": sp_upd, "hits": sp_stats["hits"], "delta": sp_stats["delta"], "http_reqs": sp_stats["http_reqs"]}, "macro_edges_res9_cache": {"dir": "shared_routing/macro_edges_res9_cache", "tiles": mc_upd, "hits": mc_stats["hits"], "delta": mc_stats["delta"], "http_reqs": mc_stats["http_reqs"]}}, lineage_hashes=eff_hashes)
        self.conn.execute("DROP TABLE IF EXISTS tmp_infra_macro_all_targets; DROP TABLE IF EXISTS tmp_infra_macro_radii; DROP TABLE IF EXISTS tmp_infra_all_origins; DROP TABLE IF EXISTS tmp_infra_wave_origins; DROP TABLE IF EXISTS tmp_infra_halo_r6; DROP TABLE IF EXISTS tmp_infra_iso_reach; DROP TABLE IF EXISTS tmp_infra_macro_iso_reach")
        summary: Dict[str, Any] = {
            "v3_paths": v3_paths, "lineage_hashes": eff_hashes, "osm_graph_hash": v3_paths["osm_graph_hash"], **eff_hashes,
            "sparse": sp_stats, "macro": mc_stats, "validated_partitions": sp_paths + mc_paths,
            "memory_limit_gb": self.pillars_memory_limit_gb, "elapsed_s": round(time.time() - t0, 2),
        }
        if reports_out_dir is not None and bool(c[f"{_STAGE_ID}.export_ascii_reports"]):
            self.generate_infra_pillars_audit_report(reports_out_dir, out_tables, summary)
        return summary
