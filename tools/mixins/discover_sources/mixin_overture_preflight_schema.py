# tools/mixins/discover_sources/mixin_overture_preflight_schema.py

from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence
import duckdb
import pyarrow as pa
import pyarrow.fs as pafs
import pyarrow.parquet as pq

from core.engine import get_duckdb_connection
from core.mixins.overture_diff_and_audit.mixin_overture_schema_diff import OvertureSchemaDiffMixin
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.execution.exec_overture_locks import resolve_active_overture_release

logger = logging.getLogger(__name__)
_NAMES_COMMON_RE = re.compile(r"element_at\(\s*names\.common\s*,\s*'[a-z]+'\s*\)\[1\]")


class OverturePreflightSchemaMixin:
    """[TOOL-DEVEX-10] [REG-DL-03] Remote Overture STAC + O(1) S3 Arrow footer diff & DuckDB LIMIT 0 dry-probe."""

    @staticmethod
    def resolve_remote_overture_release_and_files(
        catalog: Mapping[str, Any], target_bbox: Sequence[float], release_spec: str = "latest",
        stac_releases_fn: Optional[Any] = None, stac_files_fn: Optional[Any] = None,
    ) -> Dict[str, Any]:
        from overturemaps import core as ov_core
        from overturemaps.models import BBox

        releases_fn = stac_releases_fn if stac_releases_fn is not None else ov_core.get_available_releases
        files_fn = stac_files_fn if stac_files_fn is not None else ov_core._get_files_from_stac
        try:
            all_releases, latest_release = releases_fn()
        except Exception as exc:
            logger.error(f"[TOOL-DEVEX-10] [REG-DL-03] Overture STAC release discovery failed: {exc}")
            raise RuntimeError(f"[TOOL-DEVEX-10] [REG-DL-03] Overture STAC release discovery failed: {exc}") from exc
        target_release = str(latest_release).strip() if release_spec.strip().lower() in ("", "latest") else release_spec.strip()
        if not target_release:
            logger.error("[TOOL-DEVEX-10] [REG-DL-03] Empty Overture target_release resolved from STAC.")
            raise ValueError("[TOOL-DEVEX-10] [REG-DL-03] Empty Overture target_release resolved from STAC.")
        bbox_obj = BBox(float(target_bbox[0]), float(target_bbox[1]), float(target_bbox[2]), float(target_bbox[3]))
        ov_cfg = catalog["overture"]
        entries: List[Dict[str, Any]] = []
        for role, schema_keys in (("CRITICAL_STAGE00", ov_cfg["critical_stage00"]), ("CRITICAL_STAGE30_40", ov_cfg["critical_stage30_40"]), ("PASSIVE", ov_cfg["passive"])):
            for schema_key in schema_keys:
                s_key = str(schema_key).strip()
                theme, ov_type = s_key.split("_", 1)
                raw_files: Optional[List[str]] = None
                stac_err: Optional[str] = None
                try:
                    raw_files = files_fn(theme, ov_type, bbox_obj, target_release)
                except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                    stac_err = str(exc)
                    logger.warning(f"[TOOL-DEVEX-10] [REG-DL-03] STAC resolution error for {s_key}: {exc}")
                if stac_err is not None or raw_files is None:
                    entries.append({"schema_key": s_key, "theme": theme, "type": ov_type, "role": role, "status": "STAC_ERROR", "tile_count": 0, "sample_s3_key": None, "error": stac_err or "STAC returned None"})
                else:
                    clean_keys = [str(k)[5:] if str(k).startswith("s3://") else str(k) for k in raw_files]
                    st, err, first_k = ("OK", None, clean_keys[0]) if clean_keys else ("NO_TILES", "No S3 tiles intersecting BBOX", None)
                    entries.append({"schema_key": s_key, "theme": theme, "type": ov_type, "role": role, "status": st, "tile_count": len(clean_keys), "sample_s3_key": first_k, "error": err})
        return {"target_release": target_release, "latest_release": str(latest_release), "available_releases_count": len(all_releases), "schemas": entries}

    @staticmethod
    def read_remote_parquet_schema_o1(
        s3_key: str, region: str = "us-west-2", remote_schema_fn: Optional[Any] = None,
    ) -> Dict[str, Any]:
        clean_key = s3_key[5:] if s3_key.startswith("s3://") else s3_key
        try:
            remote_schema = remote_schema_fn(clean_key, region) if remote_schema_fn is not None else pq.ParquetFile(clean_key, filesystem=pafs.S3FileSystem(anonymous=True, region=region)).schema_arrow
        except Exception as exc:
            logger.error(f"[TOOL-DEVEX-10] [REG-DL-03] O(1) S3 Parquet footer read failed for '{clean_key}': {exc}")
            raise RuntimeError(f"[TOOL-DEVEX-10] [REG-DL-03] O(1) S3 Parquet footer read failed for '{clean_key}': {exc}") from exc
        schema_fields = [[f.name, str(f.type), bool(f.nullable)] for f in remote_schema]
        schema_hash = hashlib.sha256(json.dumps(schema_fields, separators=(",", ":")).encode("utf-8")).hexdigest()
        return {"s3_key": clean_key, "schema": remote_schema, "schema_hash": schema_hash, "flattened_cols": OvertureSchemaDiffMixin.flatten_arrow_schema_paths(remote_schema), "column_names": [f.name for f in remote_schema]}

    @staticmethod
    def dry_probe_remote_schema_duckdb(
        conn: Any, schema_key: str, remote_schema: pa.Schema,
        contract: Optional[Mapping[str, Any]] = None, required_columns: Sequence[str] = (),
    ) -> List[Dict[str, Any]]:
        register_core_spatial_udfs(conn)
        findings: List[Dict[str, Any]] = []
        created_geo_view = False
        conn.register("v_remote_probe", pa.Table.from_batches([], schema=remote_schema))
        try:
            desc = {str(r[0]): str(r[1]).upper() for r in conn.execute("DESCRIBE v_remote_probe").fetchall()}
            probe_rel = "v_remote_probe"
            if "geometry" in desc and desc["geometry"] == "BLOB":
                conn.execute("CREATE OR REPLACE TEMP VIEW v_remote_probe_geo AS SELECT * REPLACE (ST_GeomFromWKB(geometry) AS geometry) FROM v_remote_probe")
                probe_rel, created_geo_view = "v_remote_probe_geo", True
            if contract is not None and "semantic_mapping" in contract:
                sem_map = contract["semantic_mapping"]
                for section in ("root", "misc"):
                    for col_name, spec in (sem_map[section] if section in sem_map else {}).items():
                        expr = str(spec["path"]) if isinstance(spec, dict) else str(spec)
                        try:
                            conn.execute(f"SELECT {expr} FROM {probe_rel} LIMIT 0")
                        except duckdb.BinderException as exc:
                            if _NAMES_COMMON_RE.search(expr):
                                try:
                                    conn.execute(f"SELECT {_NAMES_COMMON_RE.sub('NULL::VARCHAR', expr)} FROM {probe_rel} LIMIT 0")
                                    findings.append({"severity": "WARN", "schema": schema_key, "section": section, "column": col_name, "detail": "names.common absent; fallback to names.primary valid"})
                                except duckdb.Error as fb_exc:
                                    findings.append({"severity": "BREAKING", "schema": schema_key, "section": section, "column": col_name, "detail": f"BinderException and fallback failed: {fb_exc}"})
                            else:
                                findings.append({"severity": "BREAKING", "schema": schema_key, "section": section, "column": col_name, "detail": f"BinderException: {exc}"})
                        except duckdb.Error as exc:
                            findings.append({"severity": "BREAKING", "schema": schema_key, "section": section, "column": col_name, "detail": f"DuckDB error: {exc}"})
            for req_col in required_columns:
                try:
                    conn.execute(f'SELECT "{req_col}" FROM {probe_rel} LIMIT 0')
                except duckdb.Error as exc:
                    findings.append({"severity": "BREAKING", "schema": schema_key, "section": "stage30_40_required", "column": str(req_col), "detail": f"Missing required column '{req_col}': {exc}"})
        finally:
            if created_geo_view:
                conn.execute("DROP VIEW IF EXISTS v_remote_probe_geo")
            conn.unregister("v_remote_probe")
        return findings

    @classmethod
    def run_overture_preflight_schema_check(
        cls: Any, config: Mapping[str, Any], catalog: Mapping[str, Any],
        release_spec: str = "latest", dataset: str = "brussels", baseline: str = "active",
        target_bbox: Optional[Sequence[float]] = None, output_report_path: Optional[Path] = None,
        stac_releases_fn: Optional[Any] = None, stac_files_fn: Optional[Any] = None, remote_schema_fn: Optional[Any] = None,
    ) -> Dict[str, Any]:
        ds = dataset.strip() or "brussels"
        if target_bbox is None:
            toi_key = "global.overture_datalake_bbox" if ds in ("datalake", "regional_datalake") else f"global.toi_{ds}"
            if toi_key not in config:
                logger.error(f"[TOOL-DEVEX-10] [REG-DL-03] Unknown dataset '{ds}': missing INI key '{toi_key}'.")
                raise KeyError(f"[TOOL-DEVEX-10] [REG-DL-03] Unknown dataset '{ds}': missing INI key '{toi_key}'.")
            bbox = [float(v) for v in config[toi_key]]
        else:
            bbox = [float(v) for v in target_bbox]
        base_dir = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        baseline_release: Optional[str] = baseline.strip() or None
        if baseline.strip().lower() == "active":
            try:
                baseline_release = resolve_active_overture_release(config)
            except (FileNotFoundError, ValueError, KeyError):
                baseline_release = None

        raw_contracts = ParquetContractValidator._load_yaml()["contracts"]
        s00_contracts = {f"{c['theme']}_{c['type']}": c for c in raw_contracts if str(c["executor"]) == "exec_ingest_overture_transit" and "theme" in c and "type" in c}
        req_cols_map = catalog["overture"]["stage30_40_required_columns"]
        stac_res = cls.resolve_remote_overture_release_and_files(catalog, bbox, release_spec=release_spec, stac_releases_fn=stac_releases_fn, stac_files_fn=stac_files_fn)
        conn = get_duckdb_connection({"engine.mode": "memory", "engine.temp_dir": str(config["engine.temp_dir"])}, context_id="overture_preflight_schema")
        schema_reports: List[Dict[str, Any]] = []
        all_findings: List[Dict[str, Any]] = []
        try:
            for item in stac_res["schemas"]:
                s_key, role, is_crit = item["schema_key"], item["role"], item["role"] != "PASSIVE"
                rec: Dict[str, Any] = {"schema_key": s_key, "role": role, "tile_count": item["tile_count"], "sample_s3_key": item["sample_s3_key"], "remote_schema_hash": None, "added_columns": [], "removed_columns": [], "type_changed_columns": [], "schema_changed": False, "status": "OK", "findings": []}
                if item["status"] != "OK" or not item["sample_s3_key"]:
                    sev = "BREAKING" if is_crit else ("WARN" if item["status"] == "STAC_ERROR" else "INFO")
                    fnd = {"severity": sev, "schema": s_key, "section": "stac", "column": "*", "detail": str(item["error"])}
                    rec["status"], rec["findings"] = sev, [fnd]
                    all_findings.append(fnd)
                else:
                    rem: Optional[Dict[str, Any]] = None
                    try:
                        rem = cls.read_remote_parquet_schema_o1(item["sample_s3_key"], remote_schema_fn=remote_schema_fn)
                    except (OSError, RuntimeError, ValueError, pa.ArrowException) as exc:
                        sev = "BREAKING" if is_crit else "WARN"
                        logger.warning(f"[TOOL-DEVEX-10] [REG-DL-03] S3 schema read error for {s_key}: {exc}")
                        fnd = {"severity": sev, "schema": s_key, "section": "s3_footer", "column": "*", "detail": str(exc)}
                        rec["status"], rec["findings"] = sev, [fnd]
                        all_findings.append(fnd)
                    if rem is not None:
                        rec["remote_schema_hash"] = rem["schema_hash"]
                        local_pq = (base_dir / baseline_release / ds / f"raw_{s_key}_{ds}.parquet") if baseline_release is not None else None
                        if local_pq is not None and local_pq.is_file():
                            base_flat, cand_flat = OvertureSchemaDiffMixin.flatten_arrow_schema_paths(pq.read_schema(local_pq)), rem["flattened_cols"]
                            rec["added_columns"] = sorted(k for k in cand_flat if k not in base_flat)
                            rec["removed_columns"] = sorted(k for k in base_flat if k not in cand_flat)
                            rec["type_changed_columns"] = [{"column": k, "baseline_type": base_flat[k], "candidate_type": cand_flat[k]} for k in sorted(base_flat.keys() & cand_flat.keys()) if base_flat[k] != cand_flat[k]]
                            rec["schema_changed"] = bool(rec["added_columns"] or rec["removed_columns"] or rec["type_changed_columns"])
                        ctr = s00_contracts[s_key] if (role == "CRITICAL_STAGE00" and s_key in s00_contracts) else None
                        reqs = req_cols_map[s_key] if (role == "CRITICAL_STAGE30_40" and s_key in req_cols_map) else ()
                        probe_fnds = cls.dry_probe_remote_schema_duckdb(conn, s_key, rem["schema"], contract=ctr, required_columns=reqs) if is_crit else []
                        rec["findings"] = probe_fnds
                        all_findings.extend(probe_fnds)
                        rec["status"] = "BREAKING" if any(f["severity"] == "BREAKING" for f in probe_fnds) else ("WARN" if (any(f["severity"] == "WARN" for f in probe_fnds) or rec["schema_changed"]) else "OK")
                schema_reports.append(rec)
        finally:
            conn.close()

        crit_breaks = sum(1 for r in schema_reports if r["role"] != "PASSIVE" and r["status"] == "BREAKING")
        warn_cnt = sum(1 for r in schema_reports if r["status"] == "WARN")
        verdict, exit_code = ("BREAKING_SCHEMA_CHANGE", 2) if crit_breaks > 0 else (("WARN_SCHEMA_DRIFT", 0) if warn_cnt > 0 else ("COMPATIBLE", 0))
        report: Dict[str, Any] = {"schema_version": "overture_preflight_schema_v1", "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "target_release": stac_res["target_release"], "latest_release": stac_res["latest_release"], "baseline_release": baseline_release, "dataset": ds, "target_bbox": bbox, "verdict": verdict, "exit_code": exit_code, "critical_breaking_count": crit_breaks, "warn_count": warn_cnt, "schemas": schema_reports, "findings": all_findings}
        if output_report_path is not None:
            output_report_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_p = output_report_path.parent / f".{output_report_path.name}.tmp.{os.getpid()}"
            try:
                tmp_p.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")
                os.replace(tmp_p, output_report_path)
            except Exception as exc:
                tmp_p.unlink(missing_ok=True)
                logger.error(f"[TOOL-DEVEX-10] [REG-DL-03] Atomic write failed for '{output_report_path.as_posix()}': {exc}")
                raise RuntimeError(f"[TOOL-DEVEX-10] [REG-DL-03] Atomic write failed for '{output_report_path.as_posix()}': {exc}") from exc
            report["report_path"] = output_report_path.as_posix()
        return report
