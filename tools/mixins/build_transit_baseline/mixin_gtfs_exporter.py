# tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py

from concurrent.futures import ThreadPoolExecutor
import json, logging, os, shutil
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core.engine import get_duckdb_connection
from core.logic_infra_swap_and_healthcheck import check_valhalla_multimodal_health as _core_check_valhalla_multimodal_health
from core.utils.config.infra_prepared_resolver import resolve_infra_prepared_gtfs_source_path
from core.utils.config.ssot_footprint_preflight import load_gtfs_sources_cfg
from core.utils.execution.exec_gtfs_catalog import _FEED_SHA256_CACHE, compute_feed_sha256
from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint, resolve_active_gtfs_profile

logger = logging.getLogger(__name__)


class GtfsExporterMixin:
    """[REG-GTFS-01], [REG-VAL-06], [REG-VAL-10] & [GLOBAL-ARC-27] Multi-operator GTFS Parquet extractor, baseline orchestrator and Valhalla multimodal health guard mixin."""

    @staticmethod
    def _prewarm_gtfs_feed_sha256_cache(config: Mapping[str, Any]) -> Dict[str, int]:
        """[TOOL-DEVEX-03] [REG-GTFS-01] Read-only stat-validated prewarm of _FEED_SHA256_CACHE with parallel cold fallback."""
        manifest_ops: Dict[str, Tuple[str, str]] = {}
        manifest_mtime_ns = 0
        try:
            manifest_p = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
            tb_base = Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'"))
            if manifest_p.is_file():
                mdoc = json.loads(manifest_p.read_text(encoding="utf-8"))
                bh = str(mdoc.get("gtfs_bundle_hash") or "").strip() if isinstance(mdoc, dict) else ""
                tbm_p = tb_base / bh / "transit_baseline_manifest.json" if bh else None
                if tbm_p is not None and tbm_p.is_file():
                    manifest_mtime_ns = tbm_p.stat().st_mtime_ns
                    tbm = json.loads(tbm_p.read_text(encoding="utf-8"))
                    for entry in (tbm.get("operators_resolved") or []) if isinstance(tbm, dict) else []:
                        if isinstance(entry, dict):
                            op_n, r_tag, f_sha = str(entry.get("operator_name") or "").strip(), str(entry.get("resolved_release_tag") or "").strip(), str(entry.get("feed_sha256") or "").strip()
                            if op_n and r_tag and f_sha: manifest_ops[op_n] = (r_tag, f_sha)
        except (OSError, ValueError, KeyError) as exc: logger.debug("[TOOL-DEVEX-03] GTFS prewarm manifest read skipped: %s", exc)
        try:
            sources = [r for r in load_gtfs_sources_cfg(config) if r["enabled"] == "true"]
            gtfs_root: Optional[Path] = Path(str(config["global.gtfs_root_dir"]).strip().strip('"').strip("'")) if "global.gtfs_root_dir" in config else None
        except (OSError, ValueError, KeyError) as exc:
            logger.debug("[TOOL-DEVEX-03] GTFS prewarm sources skipped: %s", exc); return {"warm": 0, "hashed": 0}
        warm = 0
        cold_list: List[Path] = []
        for op_row in sources:
            op_name, folder, prim_tag, fb_tag = op_row["operator_name"], op_row["folder_name"], op_row["operator_release_tag"], op_row["fallback_release_tag"]
            op_meta = manifest_ops.get(op_name)
            tags_to_check = [fb_tag] if (op_meta is not None and fb_tag != "NONE" and fb_tag != prim_tag and op_meta[0] == fb_tag) else [prim_tag]
            for tag in tags_to_check:
                src_p = resolve_infra_prepared_gtfs_source_path(config, gtfs_root, tag, folder)
                if src_p.is_file():
                    st = src_p.stat()
                    if st.st_size <= 0: continue
                    cache_key: Tuple[Any, ...] = (src_p.resolve().as_posix(), st.st_size, st.st_mtime_ns)
                    if cache_key in _FEED_SHA256_CACHE: continue
                    if op_meta is not None and op_meta[0] == tag and op_meta[1] and st.st_mtime_ns + 1_000_000_000 < manifest_mtime_ns:
                        _FEED_SHA256_CACHE[cache_key] = op_meta[1]; warm += 1
                    else: cold_list.append(src_p)
                elif src_p.is_dir():
                    txt_files = sorted((p for p in src_p.rglob("*.txt") if p.is_file()), key=lambda p: p.relative_to(src_p).as_posix())
                    if not txt_files: continue
                    stats_sig = tuple((tf.relative_to(src_p).as_posix(), tf.stat().st_size, tf.stat().st_mtime_ns) for tf in txt_files)
                    cache_key = (src_p.resolve().as_posix(), stats_sig)
                    if cache_key in _FEED_SHA256_CACHE: continue
                    if op_meta is not None and op_meta[0] == tag and op_meta[1] and src_p.stat().st_mtime_ns + 1_000_000_000 < manifest_mtime_ns and all(m_ns + 1_000_000_000 < manifest_mtime_ns for _, _, m_ns in stats_sig):
                        _FEED_SHA256_CACHE[cache_key] = op_meta[1]; warm += 1
                    else: cold_list.append(src_p)
        cold_uniq = list(dict.fromkeys(cold_list))
        if cold_uniq:
            with ThreadPoolExecutor(max_workers=min(8, len(cold_uniq))) as pool: list(pool.map(compute_feed_sha256, cold_uniq))
        return {"warm": warm, "hashed": len(cold_uniq)}

    @classmethod
    def check_valhalla_multimodal_health(cls: Any, config: Dict[str, Any], osm_pbf_path: Optional[Path] = None, check_http: bool = True, quiet_errors: bool = False) -> Dict[str, Any]:
        return _core_check_valhalla_multimodal_health(config, osm_pbf_path=osm_pbf_path, check_http=check_http, quiet_errors=quiet_errors)

    @classmethod
    def _extract_gtfs_parquets(cls: Any, config: Dict[str, Any], baseline_dir: Path, gtfs_source_dir: Optional[Path] = None) -> None:
        active_profile = resolve_active_gtfs_profile(config)
        min_stops = int(active_profile["gtfs_min_stops_per_trip"])
        rg_size = int(config["global.parquet_row_group_size"])
        rt_rows = [r for r in cls.load_gtfs_route_types_cfg(config) if r["enabled"] == "true"]
        stop_cases = " ".join(f"WHEN CAST(r.route_type AS VARCHAR) = '{rt['gtfs_route_type_code']}' THEN '{rt['stop_label']}'" for rt in rt_rows)
        route_cases = " ".join(f"WHEN CAST(r.route_type AS VARCHAR) = '{rt['gtfs_route_type_code']}' THEN '{rt['route_label']}'" for rt in rt_rows)
        op_items: List[Tuple[str, Path, str, str, str]] = []
        if gtfs_source_dir is not None:
            for src in (r for r in cls.load_gtfs_sources_cfg(config) if r["enabled"] == "true"):
                op_items.append((src["operator_name"], gtfs_source_dir / src["folder_name"], src["id_prefix"], src["default_stop_label"], src["default_route_label"]))
        else:
            for op in cls.resolve_all_operator_sources(config, active_profile):
                op_items.append((op["operator_name"], Path(str(op["source_path"])), op["id_prefix"], op["default_stop_label"], op["default_route_label"]))

        stops_queries: List[str] = []
        routes_queries: List[str] = []
        conn = get_duckdb_connection(config, context_id="gtfs_extraction")
        try:
            for operator_name, op_dir, id_prefix, def_stop, def_route in op_items:
                if not op_dir.exists() or not op_dir.is_dir():
                    raise FileNotFoundError(f"[GLOBAL-ARC-27] GTFS directory missing for '{operator_name}': {op_dir}")
                stops_queries.append(cls.build_operator_stop_query(conn, operator_name, op_dir, stop_cases, id_prefix, def_stop))
                route_q = cls.build_operator_route_query(operator_name, op_dir, route_cases, id_prefix, def_route, min_stops)
                if route_q is not None:
                    routes_queries.append(route_q)
            for queries, fname in ((stops_queries, "transit_stop_baseline.parquet"), (routes_queries, "transit_route_baseline.parquet")):
                if queries:
                    out_file = baseline_dir / fname
                    conn.execute(
                        f"COPY (WITH combined AS ({' UNION ALL '.join(queries)}) SELECT * FROM combined) "
                        f"TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
                    )
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] GTFS Parquet Extraction failed: {e}")
            raise RuntimeError(f"[GLOBAL-ARC-27] GTFS Parquet Extraction failed: {e}") from e
        finally:
            conn.close()

    @classmethod
    def build_baseline(cls: Any, config: Dict[str, Any]) -> None:
        active_profile = resolve_active_gtfs_profile(config)
        ref_date, st_win = str(active_profile["transit_reference_date"]), str(active_profile["stop_times_window"])
        patched_root = Path(str(config["global.gtfs_patched_base_dir"]))
        temp_root = Path(str(config["engine.temp_dir"]))
        stage_dir = temp_root / f"gtfs_patched_stage_{os.getpid()}"
        conn = get_duckdb_connection(config, context_id="gtfs_patch")
        try:
            resolved_ops = cls.resolve_all_operator_sources(config, active_profile, conn=conn)
            bundle_hash, _ = compute_gtfs_bundle_fingerprint(config, operators_resolved=resolved_ops)
            patched_dir = patched_root / bundle_hash
            baseline_dir = Path(str(config["global.transit_baseline_dir"])) / bundle_hash
            baseline_dir.mkdir(parents=True, exist_ok=True)
            patched_root.mkdir(parents=True, exist_ok=True)
            for op in resolved_ops:
                src_p = Path(str(op["source_path"]))
                cls._unzip_and_set_permissions(src_p.parent, {op["operator_name"]: op["folder_name"]}, target_dir=stage_dir)
                op_dir = stage_dir / op["folder_name"]
                if op_dir.is_dir():
                    cls._prune_and_patch_gtfs(op_dir, conn, ref_date, config, prune_wkt=str(op["prune_wkt"]), stop_times_window=st_win)
            if patched_dir.exists():
                shutil.rmtree(patched_dir)
            shutil.move(stage_dir.as_posix(), patched_dir.as_posix())
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical failure during GTFS calendar patching: {e}")
            raise RuntimeError(f"[GLOBAL-ARC-27] Critical failure during GTFS calendar patching: {e}") from e
        finally:
            conn.close()
            if stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)
        cls._extract_gtfs_parquets(config, baseline_dir, gtfs_source_dir=patched_dir)
