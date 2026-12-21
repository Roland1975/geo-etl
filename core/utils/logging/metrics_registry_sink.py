# core/utils/logging/metrics_registry_sink.py

import configparser
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.infra_prepared_resolver import load_infra_prepared_manifest

_NON_STAGE_DIRS = frozenset({"logs", "csv", "yaml", "html", "md", "reports"})
_TRACEABILITY_COLS = ("build_id", "lot_id", "batch_id", "git_commit")
_SPILL_RUN_COLS = ("duckdb_spill_peak_mb", "app_chunks_peak_mb")
_SPILL_STAGE_COLS = ("duckdb_spill_mb", "app_chunks_mb")
_RUN_TS_RE = re.compile(r"_(\d{8}T\d{6})")
_RUN_METRICS_SCHEMA = pa.schema(
    [(c, pa.string()) for c in ("run_id", "dag_name", "ts_utc", "status", "profile_id", "active_toi", "dataset", "overture_release", "drop_date", "osm_pbf_hash", "gtfs_bundle_hash", "valhalla_graph_hash", "cache_res6_hash", *_TRACEABILITY_COLS)]
    + [("res6_tiles_count", pa.int32()), ("res6_tiles_computed", pa.int32()), ("res12_cells_count", pa.int64())]
    + [(c, pa.float64()) for c in ("osm_pbf_size_mb", "wall_duration_s", "cpu_time_s", "max_rss_mb", "valhalla_max_rss_mb", "disk_output_mb", "temp_spill_peak_mb", *_SPILL_RUN_COLS, "cost_gtfs_compile_s", "cost_valhalla_build_s", "cost_valhalla_build_s_per_gb_pbf", "cost_valhalla_build_s_per_res6", "cost_cache_res6_s", "cost_cache_res6_s_per_tile", "cost_overture_s", "cost_iso_s", "cost_iso_s_per_res6", "cost_iso_s_per_10k_res12")]
)
_STAGE_METRICS_SCHEMA = pa.schema(
    [(c, pa.string()) for c in ("run_id", "stage_id", "cost_bucket")]
    + [(c, pa.float64()) for c in ("wall_duration_s", "cpu_time_s", "max_rss_mb", "valhalla_max_rss_mb", "temp_spill_mb", *_SPILL_STAGE_COLS)]
    + [("output_rows", pa.int64()), ("output_size_mb", pa.float64()), *[(c, pa.string()) for c in _TRACEABILITY_COLS]]
)
_STAGE_COST_BUCKETS: Dict[str, str] = {
    "infra_prep_gtfs": "gtfs_compile", "infra_build_transit_baseline": "gtfs_compile",
    "infra_build_valhalla_graph": "valhalla_build", "infra_swap_and_healthcheck": "valhalla_build",
    "infra_build_isochrones_res9": "cache_res6", "infra_build_transit_isochrones": "cache_res6", "infra_build_routing_pillars": "cache_res6", "infra_build_transit_probes": "cache_res6", "infra_audit_drop": "other", "exp_build_canonical_packs": "exports", "exp_build_rollups_and_gis": "exports", "exp_assemble_portal_kits_and_map": "exports", "exp_validate_sandbox_and_publish": "exports",
    "overture_fetch_raw": "overture", "overture_validate_contracts": "overture", "overture_diff_and_audit": "overture", "overture_build_division_store": "overture", "overture_profile_territory_rules": "overture", "overture_build_road_network": "overture", "overture_build_morphology_store": "overture", "overture_build_habitable_origins": "overture", "overture_build_routing_targets": "overture",
    **{sid: "iso" for sid in ("ingest_overture_transit", "build_division_store", "build_entity_store", "build_entity_clipped_store", "filter_entity_store", "enrich_gtfs_layer_res12", "build_road_magnets_res12", "snap_facade_entities_res12", "compute_local_nuisances_res12", "build_daas_index_res12", "prep_origins_res11", "build_pyramid_poles_nms", "prep_targets_0d_point", "prep_targets_1d_line", "prep_targets_2d_single_street", "prep_targets_2d_multi_street", "route_valhalla_sparse_res11", "probe_regional_macro_routes", "backprop_tt_edges_res12", "compute_tt_matrix_res12", "build_wide_feature_table_res12")},
}


def extract_run_metrics_rows(run_dir: Path, config: Optional[Mapping[str, Any]] = None, status_override: Optional[str] = None) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """[GLOBAL-ARC-46] [GLOBAL-ARC-50] Extracts run_metrics and stage_metrics rows from a run capsule."""
    run_path, run_id = Path(run_dir), Path(run_dir).name
    manifest: Dict[str, Any] = {}
    if (mp := run_path / "lineage_manifest.json").is_file():
        try:
            loaded = json.loads(mp.read_text(encoding="utf-8"))
            manifest = loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            manifest = {}
    ini_vals: Dict[str, str] = {}
    if (ip := run_path / "settings.ini").is_file():
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(ip, encoding="utf-8")
            ini_vals = {f"{s}.{k}": v.strip().strip('"').strip("'") for s in parser.sections() for k, v in parser.items(s)}
        except (OSError, configparser.Error):
            ini_vals = {}

    from core.utils.dag.dag_run_paths import infer_run_dag
    from core.utils.time_capsule.capsule_traceability import extract_capsule_traceability_fields

    trace = extract_capsule_traceability_fields(run_path, manifest=manifest)
    m_get = lambda k: str(manifest[k]).strip() if k in manifest and manifest[k] else ""
    i_get = lambda *ks: next((ini_vals[k] for k in ks if k in ini_vals and ini_vals[k]), "")
    inferred_dag = infer_run_dag(config, run_id) if (config is not None and "dags.registry" in config) else None
    dag_name = m_get("dag_name") or inferred_dag or ("infra" if run_id.startswith("INFRA_") else ("overture" if run_id.startswith("OVERTURE_") else ("exports" if run_id.startswith("EXP_") else "iso")))
    ts_utc = m_get("created_at_utc")
    if not ts_utc and (m_ts := _RUN_TS_RE.search(run_id)):
        ts_utc = datetime.strptime(m_ts.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc).isoformat()
    profile_id, active_toi = m_get("profile") or i_get("global.active_gtfs_profile"), m_get("active_toi") or i_get("global.active_toi", "global.toi_name")
    dataset = m_get("overture_dataset") or i_get("global.overture_source_dataset", "ingest_overture_transit.overture_source_dataset", "overture_fetch_raw.candidate_dataset")
    overture_release = m_get("overture_release") or i_get("global.overture_release", "ingest_overture_transit.overture_release", "overture_fetch_raw.candidate_release")
    drop_date = m_get("drop_date") or i_get("global.active_infra_drop")

    res6_tiles_count = len(manifest["res6_scope"]) if "res6_scope" in manifest and isinstance(manifest["res6_scope"], list) else 0
    if res6_tiles_count == 0 and active_toi and config is not None:
        from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
        try:
            res6_tiles_count = len(compute_toi_required_h3_res6(config, toi_slug=active_toi))
        except (FileNotFoundError, KeyError, ValueError, OSError):
            res6_tiles_count = 0

    stage_tele: Dict[str, Tuple[float, float, float, float, float, float, float]] = {}
    stage_io: Dict[str, Tuple[int, float]] = {}
    http_delta_s, res6_tiles_computed = 0.0, 0
    res12_found: Dict[str, int] = {}
    status = str(status_override).strip() if status_override is not None else ""

    conn = get_duckdb_connection({"engine.mode": "memory"}, context_id="metrics_registry_extract")
    try:
        hb_p = run_path / "logs" / "telemetry_heartbeats.parquet"
        if hb_p.is_file():
            hb_sql = hb_p.as_posix().replace("'", "''")
            hb_cols = {str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{hb_sql}')").fetchall()}
            ddb_expr = "duckdb_spill_mb" if "duckdb_spill_mb" in hb_cols else "0.0::DOUBLE AS duckdb_spill_mb"
            app_expr = "app_chunks_mb" if "app_chunks_mb" in hb_cols else "0.0::DOUBLE AS app_chunks_mb"
            q_hb = (
                f"WITH o AS (SELECT stage_id, elapsed_s, etl_cpu_pct, etl_ram_mb, valhalla1_cpu_pct, valhalla1_ram_mb, valhalla2_cpu_pct, valhalla2_ram_mb, temp_spill_mb, {ddb_expr}, {app_expr}, EPOCH(TRY_CAST(ts_utc AS TIMESTAMP)) AS ts_s, LAG(EPOCH(TRY_CAST(ts_utc AS TIMESTAMP))) OVER (PARTITION BY stage_id ORDER BY id ASC) AS p_ts, LAG(elapsed_s) OVER (PARTITION BY stage_id ORDER BY id ASC) AS p_el FROM read_parquet('{hb_sql}') WHERE stage_id IS NOT NULL AND stage_id <> '' AND stage_id <> 'GLOBAL') "
                f"SELECT stage_id, COALESCE(MAX(elapsed_s), 0.0), COALESCE(SUM(CASE WHEN ts_s > p_ts THEN ts_s - p_ts WHEN elapsed_s > p_el THEN elapsed_s - p_el ELSE 0.0 END * (COALESCE(etl_cpu_pct,0) + COALESCE(valhalla1_cpu_pct,0) + COALESCE(valhalla2_cpu_pct,0)) / 100.0), 0.0), COALESCE(MAX(etl_ram_mb), 0.0), COALESCE(MAX(GREATEST(COALESCE(valhalla1_ram_mb,0), COALESCE(valhalla2_ram_mb,0))), 0.0), COALESCE(MAX(temp_spill_mb), 0.0), COALESCE(MAX(duckdb_spill_mb), 0.0), COALESCE(MAX(app_chunks_mb), 0.0) FROM o GROUP BY stage_id ORDER BY stage_id ASC"
            )
            for r in conn.execute(q_hb).fetchall():
                stage_tele[str(r[0])] = (float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[6]), float(r[7]))
            if not ts_utc:
                r_min = conn.execute(f"SELECT MIN(ts_utc) FROM read_parquet('{hb_sql}') WHERE ts_utc IS NOT NULL AND ts_utc <> ''").fetchone()
                ts_utc = str(r_min[0]) if r_min and r_min[0] else ""
            r_http = conn.execute(f"SELECT COALESCE(SUM(dur), 0.0) FROM (SELECT stage_id, sub_step, MAX(elapsed_s) AS dur FROM read_parquet('{hb_sql}') WHERE (sub_step LIKE '35.2%' OR sub_step LIKE '36.2%') GROUP BY stage_id, sub_step HAVING MAX(progress_total) > 0)").fetchone()
            http_delta_s = float(r_http[0]) if r_http and r_http[0] is not None else 0.0
            r_r6 = conn.execute(f"SELECT GREATEST(COALESCE((SELECT MAX(progress_done) FROM read_parquet('{hb_sql}') WHERE stage_id IN ('infra_build_isochrones_res9', 'infra_build_transit_isochrones')), 0), COALESCE((SELECT MAX(s_r6) FROM (SELECT SPLIT_PART(sub_step, ' ', 2) AS pk, SUM(COALESCE(TRY_CAST(REGEXP_EXTRACT(sub_step, '\\((\\d+) r6\\)', 1) AS BIGINT), 0)) AS s_r6 FROM (SELECT DISTINCT sub_step FROM read_parquet('{hb_sql}') WHERE stage_id = 'infra_build_routing_pillars' AND sub_step LIKE '50.HTTP % r6)') GROUP BY pk)), 0))").fetchone()
            res6_tiles_computed = int(r_r6[0]) if r_r6 and r_r6[0] is not None else 0

        if not status:
            if (ev_p := run_path / "logs" / "telemetry_events.parquet").is_file():
                ev_sql = ev_p.as_posix().replace("'", "''")
                r_st = conn.execute(f"SELECT COUNT(*) FILTER (WHERE level = 'CRITICAL' OR message LIKE '%ETL PIPELINE ABORTED%'), COUNT(*) FILTER (WHERE message LIKE '%ETL DAG PIPELINE FINISHED%') FROM read_parquet('{ev_sql}')").fetchone()
                status = "FAILED" if (r_st and int(r_st[0]) > 0) else ("SUCCESS" if (r_st and int(r_st[1]) > 0) else "")
            if not status:
                for log_f in sorted(run_path.glob("execution_*.txt")) + sorted(run_path.glob("execution_*.log")):
                    try:
                        txt = log_f.read_text(encoding="utf-8", errors="ignore")
                        if ("ETL PIPELINE ABORTED" in txt) or ("GLOBAL STATUS" in txt and ": FAILED" in txt):
                            status = "FAILED"
                            break
                        if ("ETL DAG PIPELINE FINISHED" in txt) or ("GLOBAL STATUS" in txt and ": SUCCESS" in txt):
                            status = "SUCCESS"
                            break
                    except OSError:
                        continue
            status = status or "PARTIAL"

        for sub in sorted(run_path.iterdir()):
            if not sub.is_dir() or sub.name in _NON_STAGE_DIRS or sub.name.startswith("."):
                continue
            sid = re.sub(r"^\d+_", "", sub.name)
            tot_rows, tot_mb = stage_io[sid] if sid in stage_io else (0, 0.0)
            for pq_f in sorted(sub.glob("*.parquet")):
                pq_sql = pq_f.as_posix().replace("'", "''")
                try:
                    m_r = conn.execute(f"SELECT COALESCE(num_rows, 0) FROM parquet_file_metadata('{pq_sql}')").fetchone()
                    nrows = int(m_r[0]) if m_r and m_r[0] is not None else 0
                except duckdb.Error:
                    nrows = 0
                tot_rows, tot_mb = tot_rows + nrows, tot_mb + (pq_f.stat().st_size / 1048576.0)
                if pq_f.name in ("res12_tt_matrix.parquet", "super_magnet_index.parquet", "wide_feature_bool_res12.parquet"):
                    res12_found[pq_f.name] = nrows
            if tot_rows > 0 or tot_mb > 0.0:
                stage_io[sid] = (tot_rows, tot_mb)
    finally:
        conn.close()

    ts_utc = ts_utc or datetime.fromtimestamp(run_path.stat().st_mtime, tz=timezone.utc).isoformat()
    if res6_tiles_computed == 0 and any(s in stage_tele and stage_tele[s][0] > 0.0 for s in ("infra_build_isochrones_res9", "infra_build_transit_isochrones", "infra_build_routing_pillars")):
        res6_tiles_computed = res6_tiles_count
    res12_cells_count = next((res12_found[k] for k in ("res12_tt_matrix.parquet", "super_magnet_index.parquet", "wide_feature_bool_res12.parquet") if k in res12_found), 0)

    osm_pbf_size_mb = 0.0
    if config is not None:
        if "global.valhalla_osm_pbf_path" in config and (pbf_p := Path(str(config["global.valhalla_osm_pbf_path"]).strip().strip('"').strip("'"))).is_file():
            osm_pbf_size_mb = pbf_p.stat().st_size / 1048576.0
        if osm_pbf_size_mb == 0.0:
            try:
                pm = load_infra_prepared_manifest(config)
                if isinstance(pm, dict) and isinstance(pm.get("stats"), dict) and "pbf_size_bytes" in pm["stats"]:
                    osm_pbf_size_mb = float(pm["stats"]["pbf_size_bytes"]) / 1048576.0
            except (OSError, ValueError, KeyError):
                osm_pbf_size_mb = 0.0

    stage_rows: List[Dict[str, Any]] = []
    for sid in sorted(set(stage_tele.keys()) | set(stage_io.keys())):
        w_s, cpu_s, rss_mb, val_mb, spill_mb, ddb_mb, app_mb = stage_tele[sid] if sid in stage_tele else (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        o_rows, o_mb = stage_io[sid] if sid in stage_io else (0, 0.0)
        stage_rows.append({"run_id": run_id, "stage_id": sid, "cost_bucket": _STAGE_COST_BUCKETS[sid] if sid in _STAGE_COST_BUCKETS else "other", "wall_duration_s": round(w_s, 4), "cpu_time_s": round(cpu_s, 4), "max_rss_mb": round(rss_mb, 2), "valhalla_max_rss_mb": round(val_mb, 2), "temp_spill_mb": round(spill_mb, 2), "duckdb_spill_mb": round(ddb_mb, 2), "app_chunks_mb": round(app_mb, 2), "output_rows": int(o_rows), "output_size_mb": round(o_mb, 4), **trace})

    b_sum = lambda b: sum(r["wall_duration_s"] for r in stage_rows if r["cost_bucket"] == b)
    c_gtfs, c_val, c_cache, c_ov, c_iso = b_sum("gtfs_compile"), b_sum("valhalla_build"), b_sum("cache_res6") + http_delta_s, b_sum("overture"), b_sum("iso")
    cache_denom = res6_tiles_computed if res6_tiles_computed > 0 else res6_tiles_count
    run_row: Dict[str, Any] = {
        "run_id": run_id, "dag_name": dag_name, "ts_utc": ts_utc, "status": status, "profile_id": profile_id, "active_toi": active_toi,
        "dataset": dataset, "overture_release": overture_release, "drop_date": drop_date, "osm_pbf_hash": m_get("osm_pbf_hash"),
        "gtfs_bundle_hash": m_get("gtfs_bundle_hash"), "valhalla_graph_hash": m_get("valhalla_graph_hash"), "cache_res6_hash": m_get("cache_res6_hash"), **trace,
        "res6_tiles_count": int(res6_tiles_count), "res6_tiles_computed": int(res6_tiles_computed), "res12_cells_count": int(res12_cells_count),
        "osm_pbf_size_mb": round(osm_pbf_size_mb, 4), "wall_duration_s": round(sum(r["wall_duration_s"] for r in stage_rows), 4),
        "cpu_time_s": round(sum(r["cpu_time_s"] for r in stage_rows), 4), "max_rss_mb": round(max((r["max_rss_mb"] for r in stage_rows), default=0.0), 2),
        "valhalla_max_rss_mb": round(max((r["valhalla_max_rss_mb"] for r in stage_rows), default=0.0), 2),
        "disk_output_mb": round(sum(r["output_size_mb"] for r in stage_rows), 4), "temp_spill_peak_mb": round(max((r["temp_spill_mb"] for r in stage_rows), default=0.0), 2),
        "duckdb_spill_peak_mb": round(max((r["duckdb_spill_mb"] for r in stage_rows), default=0.0), 2), "app_chunks_peak_mb": round(max((r["app_chunks_mb"] for r in stage_rows), default=0.0), 2),
        "cost_gtfs_compile_s": round(c_gtfs, 4), "cost_valhalla_build_s": round(c_val, 4),
        "cost_valhalla_build_s_per_gb_pbf": round(c_val / (osm_pbf_size_mb / 1024.0), 4) if osm_pbf_size_mb > 0.0 else 0.0,
        "cost_valhalla_build_s_per_res6": round(c_val / res6_tiles_count, 4) if res6_tiles_count > 0 else 0.0,
        "cost_cache_res6_s": round(c_cache, 4), "cost_cache_res6_s_per_tile": round(c_cache / cache_denom, 4) if cache_denom > 0 else 0.0,
        "cost_overture_s": round(c_ov, 4), "cost_iso_s": round(c_iso, 4),
        "cost_iso_s_per_res6": round(c_iso / res6_tiles_count, 4) if res6_tiles_count > 0 else 0.0,
        "cost_iso_s_per_10k_res12": round(c_iso / (res12_cells_count / 10000.0), 4) if res12_cells_count > 0 else 0.0,
    }
    return run_row, stage_rows


def upsert_metrics_registry_atomic(metrics_dir: Path, run_row: Mapping[str, Any], stage_rows: Sequence[Mapping[str, Any]], conn_config: Optional[Mapping[str, Any]] = None) -> Tuple[Path, Path]:
    """[GLOBAL-ARC-46] [GLOBAL-ARC-50] Atomically upserts run_metrics and stage_metrics ZSTD Parquets under flock."""
    out_dir, _ = Path(metrics_dir), conn_config
    out_dir.mkdir(parents=True, exist_ok=True)
    run_path, stage_path = out_dir / "run_metrics.parquet", out_dir / "stage_metrics.parquet"
    tmp_run, tmp_stage = out_dir / f".run_metrics.parquet.tmp.{os.getpid()}", out_dir / f".stage_metrics.parquet.tmp.{os.getpid()}"
    new_run_id = str(run_row["run_id"])
    with open(out_dir / ".metrics.lock", "a+", encoding="utf-8") as lock_f:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
        try:
            existing_runs: List[Dict[str, Any]] = pq.read_table(run_path).to_pylist() if run_path.is_file() else []
            existing_stages: List[Dict[str, Any]] = pq.read_table(stage_path).to_pylist() if stage_path.is_file() else []
            merged_runs = sorted([r for r in existing_runs if str(r["run_id"]) != new_run_id] + [dict(run_row)], key=lambda r: (str(r["ts_utc"]), str(r["run_id"])))
            merged_stages = sorted([r for r in existing_stages if str(r["run_id"]) != new_run_id] + [dict(r) for r in stage_rows], key=lambda r: (str(r["run_id"]), str(r["stage_id"])))
            for rows_grp, spill_cols in ((merged_runs, _SPILL_RUN_COLS), (merged_stages, _SPILL_STAGE_COLS)):
                for rec in rows_grp:
                    for col in _TRACEABILITY_COLS:
                        if col not in rec or rec[col] is None:
                            rec[col] = ""
                    for col in spill_cols:
                        if col not in rec or rec[col] is None:
                            rec[col] = 0.0
            pq.write_table(pa.Table.from_pylist(merged_runs, schema=_RUN_METRICS_SCHEMA), tmp_run, compression="zstd", row_group_size=100000)
            pq.write_table(pa.Table.from_pylist(merged_stages, schema=_STAGE_METRICS_SCHEMA), tmp_stage, compression="zstd", row_group_size=100000)
            val_conn = get_duckdb_connection({"engine.mode": "memory"}, context_id="metrics_registry_validate")
            try:
                ParquetContractValidator.validate_file(val_conn, tmp_run, ParquetContractValidator.get_run_metrics_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")
                ParquetContractValidator.validate_file(val_conn, tmp_stage, ParquetContractValidator.get_stage_metrics_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")
            finally:
                val_conn.close()
            os.replace(tmp_run, run_path)
            os.replace(tmp_stage, stage_path)
        except Exception as exc:
            tmp_run.unlink(missing_ok=True)
            tmp_stage.unlink(missing_ok=True)
            raise RuntimeError(f"[GLOBAL-ARC-46] [GLOBAL-ARC-27] Failed atomic upsert to metrics registry {out_dir}: {exc}") from exc
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
    return run_path, stage_path


def record_run_metrics(run_dir: Path, config: Mapping[str, Any], status: Optional[str] = None) -> Tuple[Path, Path]:
    """[GLOBAL-ARC-46] [GLOBAL-ARC-25] Extracts and upserts a run capsule into config['global.metrics_dir']."""
    metrics_dir = Path(str(config["global.metrics_dir"]).strip().strip('"').strip("'"))
    run_row, stage_rows = extract_run_metrics_rows(run_dir, config=config, status_override=status)
    return upsert_metrics_registry_atomic(metrics_dir, run_row, stage_rows, conn_config=config)


def backfill_metrics_registry(runs_base_dir: Path, metrics_dir: Path, config: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """[GLOBAL-ARC-46] [GLOBAL-ARC-52] Backfills partitioned & legacy multi-DAG capsules into data/metrics/ Parquets."""
    from config.settings import CONFIG
    from core.utils.dag.dag_run_paths import iter_dag_run_dirs

    base, out_dir = Path(runs_base_dir), Path(metrics_dir)
    dag_cfg: Mapping[str, Any] = config if (config is not None and "dags.registry" in config) else CONFIG
    scanned, recorded, skipped = 0, 0, 0
    for entry in sorted(iter_dag_run_dirs(dag_cfg, runs_base_dir=base), key=lambda p: p.name):
        scanned += 1
        if (entry / "lineage_manifest.json").is_file() or (entry / "settings.ini").is_file() or (entry / "logs" / "telemetry_heartbeats.parquet").is_file():
            run_row, stage_rows = extract_run_metrics_rows(entry, config=config)
            upsert_metrics_registry_atomic(out_dir, run_row, stage_rows, conn_config=config)
            recorded += 1
        else:
            skipped += 1
    return {"scanned": scanned, "recorded": recorded, "skipped": skipped, "run_metrics_path": out_dir / "run_metrics.parquet", "stage_metrics_path": out_dir / "stage_metrics.parquet"}
