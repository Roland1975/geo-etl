# core/mixins/infra_build_isochrones_res9/mixin_iso_pyramid.py

from datetime import datetime, timezone
import json, logging, os, shutil, threading, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import h3.api.basic_int as h3_int

from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_h3_res6_v3_partition_filename, list_h3_res6_partitions, preload_habitable_origins_by_res6, resolve_partition_parquet_expr, resolve_valhalla_v3_cache_paths, valhalla_cache_write_lock, write_valhalla_v3_manifests_atomic

logger = logging.getLogger(__name__)


class IsoPyramidMixin:
    """[REG-VAL-11], [REG-VAL-12], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Multi-resolution pyramid v3 & sentinel tiles mixin."""

    @staticmethod
    def resolve_pyramid_scope_targets(
        config: Dict[str, Any], profiles: Sequence[Dict[str, Any]], v3_paths: Dict[str, Any], scope_filter: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        _ = config; norm_sf = str(scope_filter).strip().lower() if scope_filter is not None else None
        if norm_sf is not None and norm_sf not in ("shared", "profile"):
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Invalid scope_filter={scope_filter!r}; expected 'shared', 'profile' or None."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        specs = (
            ("shared", "shared_isochrones", "isochrones_shared", Path(v3_paths["shared_isochrones_dir"]), str(v3_paths["osm_graph_hash"]), Path(v3_paths["manifest_path"])),
            ("profile", "transit_isochrones", "isochrones_transit", Path(v3_paths["transit_isochrones_dir"]), str(v3_paths["gtfs_bundle_hash"]), Path(v3_paths["profile_manifest_path"])),
        )
        targets: List[Dict[str, Any]] = []
        for scope, tbl, kind, out_dir, h_tok, m_path in specs:
            if norm_sf is not None and scope != norm_sf: continue
            sc_profs = [p for p in profiles if str(p["cache_scope"]) == scope]
            if not sc_profs: continue
            tiles_meta: Dict[str, Any] = {}
            if m_path.is_file():
                try:
                    raw = json.loads(m_path.read_text(encoding="utf-8"))
                    prev = raw.get("tables", {}).get(tbl, {}).get("tiles") if isinstance(raw, dict) else None
                    if isinstance(prev, dict): tiles_meta = prev
                except (OSError, ValueError) as err:
                    logger.warning("[REG-VAL-12] Ignoring unreadable v3 manifest %s: %s", m_path.as_posix(), err)
            targets.append({"scope": scope, "table": tbl, "table_kind": kind, "out_dir": out_dir, "hash_token": h_tok, "manifest_path": m_path, "profiles": sc_profs, "tiles_meta": tiles_meta})
        return targets

    @staticmethod
    def write_sentinel_tile_atomic(
        config: Dict[str, Any], out_path: Path, lock_dir: Optional[Path] = None, pyramid_schema: bool = True,
    ) -> Dict[str, Any]:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        rg_size, eff_lock, tid = int(config["global.parquet_row_group_size"]), (lock_dir if lock_dir is not None else out_path.parent), threading.get_ident()
        tmp_out = out_path.parent / f".{out_path.name}.tmp.{os.getpid()}.{tid}.{time.time_ns()}.parquet"
        conn = get_duckdb_connection(config, context_id=f"build_valhalla_isochrones_{tid}", memory_limit_override="4GB", threads_override=2)
        try:
            if pyramid_schema:
                empty_sql = "SELECT CAST(NULL AS BIGINT) AS origin_h3, CAST(NULL AS SMALLINT) AS origin_res, CAST(NULL AS BIGINT) AS target_h3, CAST(NULL AS SMALLINT) AS target_res, CAST(NULL AS VARCHAR) AS mode, CAST(NULL AS SMALLINT) AS min_contour_min WHERE FALSE"
                contract = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
            else:
                empty_sql = "SELECT CAST(NULL AS BIGINT) AS origin_h3, CAST(NULL AS SMALLINT) AS origin_res, CAST(NULL AS BIGINT) AS target_res9, CAST(NULL AS VARCHAR) AS mode, CAST(NULL AS SMALLINT) AS min_contour_min WHERE FALSE"
                contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
            tmp_esc = tmp_out.as_posix().replace("'", "''")
            conn.execute(f"COPY ({empty_sql}) TO '{tmp_esc}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE {rg_size})")
            ParquetContractValidator.validate_file(conn, tmp_out, contract, require_misc=False, rule_tag="[REG-VAL-12]")
            with valhalla_cache_write_lock(eff_lock):
                os.replace(tmp_out, out_path)
            return {"status": "complete", "rows": 0, "size_bytes": int(out_path.stat().st_size) if out_path.is_file() else 0, "sentinel": True, "origins_r7": 0, "origins_r8": 0, "origins_r9": 0, "origins_r10": 0, "updated_at_utc": datetime.now(timezone.utc).isoformat()}
        except Exception as exc:
            tmp_out.unlink(missing_ok=True)
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Failed atomic sentinel export of {out_path.name}: {exc}"
            logger.error(tagged_msg); raise RuntimeError(tagged_msg) from exc
        finally: conn.close()

    @staticmethod
    def reduce_and_export_pyramid_atomic(
        config: Dict[str, Any], chunks_dir: Path, out_path: Path,
        selected_tier_keys: Sequence[Tuple[str, int, int]], merge_existing: bool = True,
        merge_same_tiers: bool = False, lock_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        rg_size, eff_lock, tid = int(config["global.parquet_row_group_size"]), (lock_dir if lock_dir is not None else out_path.parent), threading.get_ident()
        chunk_files = sorted(chunks_dir.glob("*.parquet"))
        tmp_out = out_path.parent / f".{out_path.name}.tmp.{os.getpid()}.{tid}.{time.time_ns()}.parquet"
        conn = get_duckdb_connection(config, context_id=f"build_valhalla_isochrones_{tid}", memory_limit_override="4GB", threads_override=2)
        try:
            parts: List[str] = []
            if chunk_files:
                glob_str = (chunks_dir / "*.parquet").as_posix().replace("'", "''")
                parts.append(f"SELECT origin_h3::BIGINT AS origin_h3, origin_res::SMALLINT AS origin_res, target_h3::BIGINT AS target_h3, target_res::SMALLINT AS target_res, mode::VARCHAR AS mode, contour_min::SMALLINT AS contour_min FROM read_parquet('{glob_str}', hive_partitioning=false)")
            if merge_existing and out_path.is_file():
                out_esc = out_path.as_posix().replace("'", "''")
                base_sel = f"SELECT origin_h3::BIGINT AS origin_h3, origin_res::SMALLINT AS origin_res, target_h3::BIGINT AS target_h3, target_res::SMALLINT AS target_res, mode::VARCHAR AS mode, min_contour_min::SMALLINT AS contour_min FROM read_parquet('{out_esc}', hive_partitioning=false)"
                if merge_same_tiers: parts.append(base_sel)
                elif selected_tier_keys:
                    uniq_k = sorted({(str(m), int(o), int(t)) for m, o, t in selected_tier_keys})
                    conds = " OR ".join(f"(mode = '{m.replace(chr(39), chr(39)*2)}' AND origin_res = {o} AND target_res = {t})" for m, o, t in uniq_k)
                    parts.append(f"{base_sel} WHERE NOT ({conds})")
            union_sql = " UNION ALL ".join(parts) if parts else "SELECT CAST(NULL AS BIGINT) AS origin_h3, CAST(NULL AS SMALLINT) AS origin_res, CAST(NULL AS BIGINT) AS target_h3, CAST(NULL AS SMALLINT) AS target_res, CAST(NULL AS VARCHAR) AS mode, CAST(NULL AS SMALLINT) AS contour_min WHERE FALSE"
            tmp_esc = tmp_out.as_posix().replace("'", "''")
            conn.execute(
                f"COPY (SELECT origin_h3, origin_res, target_h3, target_res, mode, MIN(contour_min)::SMALLINT AS min_contour_min "
                f"FROM ({union_sql}) GROUP BY origin_h3, origin_res, target_h3, target_res, mode "
                f"ORDER BY mode ASC, origin_res ASC, origin_h3 ASC, target_h3 ASC) "
                f"TO '{tmp_esc}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE {rg_size})"
            )
            contract = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
            ParquetContractValidator.validate_file(conn, tmp_out, contract, require_misc=False, rule_tag="[REG-VAL-12]")
            with valhalla_cache_write_lock(eff_lock):
                os.replace(tmp_out, out_path)
            final_esc = out_path.as_posix().replace("'", "''")
            t_rows = conn.execute(f"SELECT mode, origin_res::INTEGER, target_res::INTEGER, COUNT(DISTINCT origin_h3)::BIGINT, COUNT(*)::BIGINT, ROUND(COUNT(*)::DOUBLE / NULLIF(COUNT(DISTINCT origin_h3), 0), 2) FROM read_parquet('{final_esc}', hive_partitioning=false) GROUP BY 1, 2, 3 ORDER BY 1, 2, 3").fetchall()
            r_rows = conn.execute(f"SELECT origin_res::INTEGER, COUNT(DISTINCT origin_h3)::BIGINT FROM read_parquet('{final_esc}', hive_partitioning=false) GROUP BY 1").fetchall()
            tier_stats: Dict[str, Dict[str, Any]] = {f"{r[0]}_r{int(r[1])}_t{int(r[2])}": {"mode": str(r[0]), "origin_res": int(r[1]), "target_res": int(r[2]), "origins": int(r[3]), "rows": int(r[4]), "avg_targets_per_origin": float(r[5] or 0.0)} for r in t_rows}
            rc, tot_r = {int(r[0]): int(r[1]) for r in r_rows}, sum(int(v["rows"]) for v in tier_stats.values())
            return {"tier_stats": tier_stats, "origins_r7": rc.get(7, 0), "origins_r8": rc.get(8, 0), "origins_r9": rc.get(9, 0), "origins_r10": rc.get(10, 0), "rows": tot_r, "size_bytes": int(out_path.stat().st_size) if out_path.is_file() else 0, "sentinel": tot_r == 0}
        except Exception as exc:
            tmp_out.unlink(missing_ok=True)
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Failed atomic pyramid export of {out_path.name}: {exc}"
            logger.error(tagged_msg); raise RuntimeError(tagged_msg) from exc
        finally: conn.close()

    def execute_pyramid_build(
        self: Any, active_cfg: Dict[str, Any], toi_name: str, req_tiles: Sequence[str],
        profiles: Sequence[Dict[str, Any]], all_profiles: Sequence[Dict[str, Any]], transit_dt: str, polyfill_worker_fn: Any,
        habitable_origins_parquet: Optional[Path] = None, origins_parquet: Optional[Path] = None, modes_override: Optional[str] = None,
        force_rebuild: bool = False, lineage_hashes: Optional[Dict[str, str]] = None, scope_filter: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        v3_paths = resolve_valhalla_v3_cache_paths(active_cfg)
        norm_sf = str(scope_filter).strip().lower() if scope_filter is not None else None
        scope_targets = self.resolve_pyramid_scope_targets(active_cfg, profiles, v3_paths, scope_filter=norm_sf)
        if norm_sf is not None and not scope_targets:
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] No active pyramid scope targets for scope_filter={scope_filter!r}."
            logger.error(tagged_msg); raise ValueError(tagged_msg)
        all_by_sc = {sc: {str(p["tier_id"]) for p in all_profiles if str(p["cache_scope"]) == sc} for sc in ("shared", "profile")}
        all_res = tuple(sorted({int(p["origin_res"]) for st in scope_targets for p in st["profiles"]}))
        pq_by_tile: Dict[str, Dict[int, List[Tuple[int, float, float]]]] = {}
        if origins_parquet is not None:
            _, bbox = self.resolve_toi_bbox(active_cfg, toi_override=toi_name)
            for o_res in all_res:
                for item in self.build_origin_cells(bbox, o_res, origins_parquet=origins_parquet):
                    pq_by_tile.setdefault(f"{h3_int.cell_to_parent(item[0], 6):x}", {}).setdefault(o_res, []).append(item)
        skipped_400: Dict[str, int] = {}; sent_tiles: List[str] = []; table_updates: Dict[str, Any] = {}
        comp_by_sc: Dict[str, List[str]] = {}; skip_by_sc: Dict[str, List[str]] = {}
        hab_idx = preload_habitable_origins_by_res6(habitable_origins_parquet, resolutions=all_res, required_tiles=req_tiles) if (origins_parquet is None and habitable_origins_parquet is not None and req_tiles) else None
        for st in scope_targets:
            sc, tbl, kind, out_dir, h_tok = str(st["scope"]), str(st["table"]), str(st["table_kind"]), Path(st["out_dir"]), str(st["hash_token"])
            sc_profs, t_meta = st["profiles"], st["tiles_meta"]
            out_dir.mkdir(parents=True, exist_ok=True)
            disk_parts = list_h3_res6_partitions(out_dir)
            is_all = {str(p["tier_id"]) for p in sc_profs} == all_by_sc[sc]
            sc_skip = [t for t in req_tiles if isinstance(t_meta.get(t), dict) and t_meta[t].get("status") == "complete" and t in disk_parts] if (not force_rebuild and not modes_override and origins_parquet is None) else []
            sc_build = [t for t in req_tiles if t not in set(sc_skip)]
            sent_tiles.extend(t for t in sc_skip if isinstance(t_meta.get(t), dict) and (t_meta[t].get("sentinel") or int(t_meta[t].get("rows", 0)) == 0))
            sc_upd: Dict[str, Dict[str, Any]] = {}; http_tiles: List[str] = []; sc_res = tuple(sorted({int(p["origin_res"]) for p in sc_profs}))
            for t_hex in sc_build:
                if hab_idx is not None:
                    hab = hab_idx.get(t_hex, {})
                    if all(not hab.get(r) for r in sc_res):
                        sc_upd[t_hex] = self.write_sentinel_tile_atomic(active_cfg, out_dir / format_h3_res6_v3_partition_filename(t_hex, kind, h_tok), lock_dir=v3_paths["cache_dir"], pyramid_schema=True)
                        sent_tiles.append(t_hex); continue
                http_tiles.append(t_hex)
            if http_tiles:
                tmp_dir = Path(v3_paths["cache_dir"]) / f".iso_chunks_{sc}_{os.getpid()}"
                shutil.rmtree(tmp_dir, ignore_errors=True); tmp_dir.mkdir(parents=True, exist_ok=True)
                sc_ci = dict(v3_paths, active_partition_kind=kind, active_partition_hash=h_tok, habitable_origins_parquet=habitable_origins_parquet, habitable_origins_index=hab_idx)
                try:
                    sk400, h_upd = self.run_pipelined_isochrone_tiles(
                        active_cfg, sc_ci, out_dir, tmp_dir, http_tiles, sc_profs, sorted({str(p["mode"]) for p in sc_profs}),
                        t_meta, pq_by_tile, origins_parquet, modes_override, force_rebuild, is_all, transit_dt, polyfill_worker_fn,
                    )
                finally: shutil.rmtree(tmp_dir, ignore_errors=True)
                for m_k, c_v in sk400.items(): skipped_400[m_k] = skipped_400.get(m_k, 0) + int(c_v)
                sc_upd.update(h_upd); sent_tiles.extend(t for t, mv in h_upd.items() if int(mv.get("rows", 0)) == 0)
            comp_by_sc[sc], skip_by_sc[sc] = sc_build, sc_skip
            t_upd: Dict[str, Any] = {"dir": out_dir.name, "tiles": sc_upd}
            if sc == "profile": t_upd.update({"profile_id": str(v3_paths["profile_id"]), "gtfs_bundle_hash": str(v3_paths["gtfs_bundle_hash"])})
            table_updates[tbl] = t_upd
        m_p, pm_p = write_valhalla_v3_manifests_atomic(v3_paths, table_updates=table_updates, lineage_hashes=lineage_hashes)
        sh_dir, tr_dir = Path(v3_paths["shared_isochrones_dir"]), Path(v3_paths["transit_isochrones_dir"])
        mode_stats: Dict[str, Dict[str, Any]] = {}
        for st in scope_targets: mode_stats.update(self.compute_partitioned_mode_stats(active_cfg, Path(st["out_dir"])))
        ratio: Optional[float] = None
        if "profile" in {str(st["scope"]) for st in scope_targets}:
            r9_stats: Dict[str, Dict[str, Any]] = {}
            for m_dir, m_nm in ((sh_dir, "pedestrian"), (tr_dir, "transit")):
                pq_e, _ = resolve_partition_parquet_expr(m_dir)
                if pq_e:
                    conn = get_duckdb_connection(active_cfg, context_id="iso_pyr_ratio", memory_limit_override="4GB", threads_override=2)
                    try:
                        row = conn.execute(f"SELECT COUNT(DISTINCT origin_h3)::BIGINT, COUNT(*)::BIGINT, ROUND(COUNT(*)::DOUBLE / NULLIF(COUNT(DISTINCT origin_h3), 0), 2) FROM {pq_e} WHERE mode = '{m_nm}' AND origin_res = 9").fetchone()
                        if row and int(row[0] or 0) > 0: r9_stats[m_nm] = {"origin_res": 9, "origins": int(row[0]), "rows": int(row[1]), "avg_targets_per_origin": float(row[2] or 0.0)}
                    finally: conn.close()
            ratio = self.verify_multimodal_gtfs_coverage(r9_stats, min_ratio=float(active_cfg["global.valhalla_isochrone_min_transit_vs_ped_ratio"]))
        m_doc = json.loads(m_p.read_text(encoding="utf-8")) if m_p.is_file() else {}
        p_doc = json.loads(pm_p.read_text(encoding="utf-8")) if (pm_p is not None and pm_p.is_file()) else {}
        sc_comp = [bool((m_doc if st["scope"] == "shared" else p_doc).get("tables", {}).get(st["table"], {}).get("is_complete_n_of_n", False)) for st in scope_targets]
        complete_n_of_n, comp_all = bool(sc_comp) and all(sc_comp), sorted({t for tl in comp_by_sc.values() for t in tl})
        skip_all, uniq_sent, elapsed_s = [t for t in req_tiles if t not in set(comp_all)], sorted(set(sent_tiles)), round(time.perf_counter() - t0, 2)
        summary = f"[REG-VAL-12] Pyramid v3 Isochrones (TOI={toi_name} | OSM={v3_paths['osm_graph_hash']} | PROFILE={v3_paths['profile_id']} | Complete={len(req_tiles) if complete_n_of_n else len(comp_all)}/{len(req_tiles)} | Sentinels={len(uniq_sent)} | {elapsed_s:.2f}s)"
        logger.info(summary)
        return {
            "cache_layout": "h3_res6_v3", "scope_filter": norm_sf, "toi": toi_name, "osm_graph_hash": v3_paths["osm_graph_hash"], "v3_paths": v3_paths,
            "shared_isochrones_dir": sh_dir, "transit_isochrones_dir": tr_dir, "required_tiles": list(req_tiles),
            "computed_tiles": comp_all, "skipped_tiles": skip_all, "computed_tiles_by_scope": comp_by_sc, "skipped_tiles_by_scope": skip_by_sc,
            "sentinel_tiles": uniq_sent, "complete_n_of_n": complete_n_of_n, "mode_stats": mode_stats, "skipped_400": skipped_400,
            "transit_vs_pedestrian_ratio": ratio, "elapsed_s": elapsed_s, "summary": summary,
        }
