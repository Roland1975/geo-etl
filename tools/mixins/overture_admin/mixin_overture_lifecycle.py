# tools/mixins/overture_admin/mixin_overture_lifecycle.py

import csv
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.execution.exec_overture_locks import (
    overture_swap_lock,
    resolve_active_overture_release,
    resolve_overture_manifest_path,
)
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)
_ACCEPTED_BRONZE_CODECS = ("SNAPPY", "NONE", "ZSTD")


class OvertureLifecycleMixin:
    """[REG-DL-03] & [GLOBAL-ARC-52] Overture overture_v1 status, Fail-Fast check, atomic promote & O(1) rollback mixin."""

    @classmethod
    def render_overture_status(cls: Any, config: Dict[str, Any]) -> Dict[str, Any]:
        base_dir, manifest_path = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")), resolve_overture_manifest_path(config)
        active_link = base_dir / "active"
        active_target = os.readlink(active_link) if active_link.is_symlink() else "MISSING"
        mdoc: Dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
        active_rel, rev_id, prev_rev_id = str(mdoc.get("active_release") or "NONE"), str(mdoc.get("revision_id") or "NONE"), str(mdoc.get("previous_revision_id") or "NONE")
        manifest_status = "MISSING" if not manifest_path.is_file() else ("OK" if mdoc.get("schema_version") == "overture_v1" and active_rel != "NONE" else "INVALID")
        local_releases = sorted(p.name for p in base_dir.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(".") and p.name != "manifests") if base_dir.is_dir() else []
        summary_rows: List[Tuple[str, ...]] = [
            ("manifest_path", f"{manifest_path.as_posix()} [{manifest_status}]"), ("active_release", active_rel),
            ("revision_id", rev_id), ("previous_revision_id", prev_rev_id),
            ("active_symlink", f"{active_link.as_posix()} -> {active_target}"), ("local_releases", ", ".join(local_releases) or "NONE"),
        ]
        raw_ds = mdoc.get("datasets")
        ds_map: Dict[str, Any] = raw_ds if isinstance(raw_ds, dict) else {}
        ds_rows: List[Tuple[str, ...]] = [
            (ds_name, str(di.get("contract_compatible", "UNKNOWN")), str(di.get("diff_severity", "UNKNOWN")), str(di.get("schemas_count", "N/A")), f"{int(di.get('total_rows', 0)):,}")
            for ds_name, di in sorted(ds_map.items()) if isinstance(di, dict)
        ]
        print("=== 🌍 GEO-ETL OVERTURE STATUS (overture_v1) ===\n" + format_ascii_table(("Component", "State"), summary_rows))
        if ds_rows:
            print("\n--- Active Release Datasets ---\n" + format_ascii_table(("Dataset", "Contract_OK", "Diff_Severity", "Schemas", "Total_Rows"), ds_rows))
        return {"manifest_status": manifest_status, "active_release": active_rel, "revision_id": rev_id, "previous_revision_id": prev_rev_id, "active_target": active_target, "local_releases": local_releases, "datasets": sorted(ds_map.keys())}

    @classmethod
    def run_overture_check(cls: Any, config: Dict[str, Any], release_override: Optional[str] = None, dataset_override: Optional[str] = None) -> Dict[str, Any]:
        base_dir, manifest_path = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")), resolve_overture_manifest_path(config)
        csv_lines = [ln for ln in Path(str(config["ingest_overture_transit.ingest_overture_transit_cfg_csv"]).strip().strip('"').strip("'")).read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        active_schemas = [str(r["schema_key"]).strip() for r in csv.DictReader(csv_lines) if str(r["source_kind"]).strip().upper() == "OVERTURE_RAW" and str(r["enabled"]).strip().lower() == "true"]
        errs: List[str] = []
        mdoc: Dict[str, Any] = {}
        if not manifest_path.is_file():
            errs.append(f"Missing overture_manifest.json: {manifest_path.as_posix()}")
        else:
            try:
                mdoc = json.loads(manifest_path.read_text(encoding="utf-8"))
                if not isinstance(mdoc, dict) or mdoc.get("schema_version") != "overture_v1" or not str(mdoc.get("active_release", "")).strip():
                    errs.append(f"Invalid overture_v1 manifest: {manifest_path.as_posix()}")
            except (OSError, ValueError) as exc:
                errs.append(f"Unreadable overture_manifest.json: {exc}")
        target_rel = release_override.strip() if release_override and release_override.strip() else str(mdoc.get("active_release") or "").strip()
        if not target_rel:
            try:
                target_rel = resolve_active_overture_release(config)
            except (FileNotFoundError, ValueError, KeyError) as exc:
                errs.append(str(exc))
        if target_rel and str(mdoc.get("active_release", "")).strip() == target_rel:
            active_link = base_dir / "active"
            if not active_link.is_symlink() or not active_link.is_dir() or Path(os.readlink(active_link)).name != target_rel:
                errs.append(f"Active symlink mismatch at {active_link.as_posix()} (expected -> {target_rel})")
        checked_ds: List[str] = []
        rel_dir = base_dir / target_rel if target_rel else Path()
        if target_rel and not rel_dir.is_dir():
            errs.append(f"Missing release directory: {rel_dir.as_posix()}")
        elif target_rel:
            ds_names = [dataset_override.strip()] if dataset_override and dataset_override.strip() else sorted(p.name for p in rel_dir.iterdir() if p.is_dir() and not p.name.startswith("."))
            if not ds_names:
                errs.append(f"No datasets found in {rel_dir.as_posix()}")
            for ds_name in ds_names:
                ds_dir = rel_dir / ds_name
                if not ds_dir.is_dir():
                    errs.append(f"Missing dataset directory: {ds_dir.as_posix()}"); continue
                ds_man_p = ds_dir / "dataset_manifest.json"
                if ds_man_p.is_file():
                    try:
                        ds_doc = json.loads(ds_man_p.read_text(encoding="utf-8"))
                        if ds_doc.get("contract_compatible") is False or str(ds_doc.get("diff_severity", "INFO")).upper() == "BREAKING":
                            errs.append(f"{ds_name}: contract_compatible={ds_doc.get('contract_compatible')}/diff_severity={ds_doc.get('diff_severity')}")
                    except (OSError, ValueError) as exc:
                        errs.append(f"{ds_name}: invalid dataset_manifest.json ({exc})")
                for sk in active_schemas:
                    pq_p = ds_dir / f"raw_{sk}_{ds_name}.parquet"
                    if not pq_p.is_file() or int(pq_p.stat().st_size) <= 0:
                        errs.append(f"{ds_name}: missing or empty {pq_p.name}"); continue
                    try:
                        meta = pq.read_metadata(pq_p.as_posix())
                        codec = "NONE" if int(meta.num_row_groups) == 0 or int(meta.num_columns) == 0 else str(meta.row_group(0).column(0).compression).upper()
                        if ("NONE" if codec == "UNCOMPRESSED" else codec) not in _ACCEPTED_BRONZE_CODECS:
                            errs.append(f"{ds_name}: unsupported codec '{codec}' on {pq_p.name}")
                    except (OSError, pa.ArrowException, ValueError) as exc:
                        errs.append(f"{ds_name}: corrupted {pq_p.name} ({exc})")
                checked_ds.append(ds_name)
        if errs:
            logger.error("[GLOBAL-ARC-14] [REG-DL-03] Overture check failed: " + " ; ".join(errs))
            raise RuntimeError("[GLOBAL-ARC-14] [REG-DL-03] Overture check failed: " + " ; ".join(errs))
        logger.info(f"[GLOBAL-ARC-14] [REG-DL-03] Overture check OK (release={target_rel}, datasets={checked_ds}).")
        return {"status": "OK", "release": target_rel, "datasets_checked": checked_ds, "schemas_checked": active_schemas}

    @classmethod
    def promote_overture_release(cls: Any, config: Dict[str, Any], target_release: str, dataset_filter: Optional[str] = None, force_warn: bool = False, sync_ini: bool = False, ini_path: Optional[Path] = None) -> Dict[str, Any]:
        rel = str(target_release).strip().strip('"').strip("'")
        if not rel:
            logger.error("[REG-DL-03] [GLOBAL-ARC-52] Target Overture release must not be empty."); raise ValueError("[REG-DL-03] [GLOBAL-ARC-52] Target Overture release must not be empty.")
        base_dir, manifest_path = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")), resolve_overture_manifest_path(config)
        csv_lines = [ln for ln in Path(str(config["ingest_overture_transit.ingest_overture_transit_cfg_csv"]).strip().strip('"').strip("'")).read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        active_schemas = [str(r["schema_key"]).strip() for r in csv.DictReader(csv_lines) if str(r["source_kind"]).strip().upper() == "OVERTURE_RAW" and str(r["enabled"]).strip().lower() == "true"]
        rel_dir = base_dir / rel
        if not rel_dir.is_dir():
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Missing candidate release directory: {rel_dir.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Missing candidate release directory: {rel_dir.as_posix()}")
        rev_dir, rel_man_dir = manifest_path.parent / "revisions", manifest_path.parent / "releases"
        with overture_swap_lock(config, exclusive=True):
            ds_names = [dataset_filter.strip()] if dataset_filter and dataset_filter.strip() else sorted(p.name for p in rel_dir.iterdir() if p.is_dir() and not p.name.startswith("."))
            if not ds_names:
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] No datasets found in candidate release {rel_dir.as_posix()}."); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] No datasets found in candidate release {rel_dir.as_posix()}.")
            datasets_summary: Dict[str, Dict[str, Any]] = {}
            for ds_name in ds_names:
                ds_dir, ds_man_p = rel_dir / ds_name, rel_dir / ds_name / "dataset_manifest.json"
                if not ds_man_p.is_file():
                    logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Missing dataset_manifest.json for promote: {ds_man_p.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Missing dataset_manifest.json for promote: {ds_man_p.as_posix()}")
                ds_doc = json.loads(ds_man_p.read_text(encoding="utf-8"))
                if ds_doc.get("contract_compatible") is not True:
                    logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Promote blocked for '{rel}/{ds_name}': contract_compatible={ds_doc.get('contract_compatible')}."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-14] Promote blocked for '{rel}/{ds_name}': contract_compatible={ds_doc.get('contract_compatible')}.")
                sev = str(ds_doc.get("diff_severity", "INFO")).upper()
                if sev == "BREAKING" or (sev == "WARN" and not force_warn):
                    logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Promote blocked for '{rel}/{ds_name}': diff_severity={sev} (force_warn={force_warn})."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-14] Promote blocked for '{rel}/{ds_name}': diff_severity={sev} (force_warn={force_warn}).")
                total_rows = 0
                for sk in active_schemas:
                    pq_p = ds_dir / f"raw_{sk}_{ds_name}.parquet"
                    if not pq_p.is_file() or int(pq_p.stat().st_size) <= 0:
                        logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Missing or empty Stage 00 Parquet for promote: {pq_p.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Missing or empty Stage 00 Parquet for promote: {pq_p.as_posix()}")
                    meta = pq.read_metadata(pq_p.as_posix())
                    codec = "NONE" if int(meta.num_row_groups) == 0 or int(meta.num_columns) == 0 else str(meta.row_group(0).column(0).compression).upper()
                    if ("NONE" if codec == "UNCOMPRESSED" else codec) not in _ACCEPTED_BRONZE_CODECS:
                        logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Unsupported Bronze codec '{codec}' on {pq_p.as_posix()}."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-14] Unsupported Bronze codec '{codec}' on {pq_p.as_posix()}.")
                    total_rows += int(meta.num_rows)
                datasets_summary[ds_name] = {"contract_compatible": True, "diff_severity": sev, "schemas_count": len(ds_doc.get("schemas_present", active_schemas)), "total_rows": total_rows, "dataset_manifest": ds_man_p.as_posix()}
            cdoc = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
            prev_rev: Optional[str] = cdoc["revision_id"].strip() if isinstance(cdoc, dict) and isinstance(cdoc.get("revision_id"), str) and cdoc["revision_id"].strip() else None
            now_utc = datetime.now(timezone.utc)
            base_rev = f"OVERTURE_REV_{now_utc.strftime('%Y%m%dT%H%M%S')}_{rel}"
            new_rev, seq = base_rev, 1
            while (rev_dir / f"{new_rev}.json").exists():
                new_rev, seq = f"{base_rev}_{seq}", seq + 1
            ndoc: Dict[str, Any] = {"schema_version": "overture_v1", "active_release": rel, "revision_id": new_rev, "previous_revision_id": prev_rev, "promoted_with_force_warn": bool(force_warn), "updated_at_utc": now_utc.isoformat(), "datasets": datasets_summary}
            cls._atomic_write_json_and_symlink(ndoc, [rev_dir / f"{new_rev}.json", rel_man_dir / f"{rel}.json", manifest_path], active_link=base_dir / "active", target_rel=rel)
            if sync_ini:
                cls._sync_ingest_ini_release_atomic(rel, ini_path=ini_path or Path("config/ini/ingest_overture_transit.ini"))
        logger.info(f"[REG-DL-03] [GLOBAL-ARC-52] Promoted Overture release={rel} rev={new_rev} (sync_ini={sync_ini}).")
        return {"action": "promote", "release": rel, "revision_id": new_rev, "previous_revision_id": prev_rev, "datasets": sorted(datasets_summary.keys()), "ini_synced": bool(sync_ini)}

    @classmethod
    def rollback_overture_revision(cls: Any, config: Dict[str, Any], revision_id: Optional[str] = None, sync_ini: bool = False, ini_path: Optional[Path] = None) -> Dict[str, Any]:
        base_dir, manifest_path = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")), resolve_overture_manifest_path(config)
        rev_dir, rel_man_dir = manifest_path.parent / "revisions", manifest_path.parent / "releases"
        csv_lines = [ln for ln in Path(str(config["ingest_overture_transit.ingest_overture_transit_cfg_csv"]).strip().strip('"').strip("'")).read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        active_schemas = [str(r["schema_key"]).strip() for r in csv.DictReader(csv_lines) if str(r["source_kind"]).strip().upper() == "OVERTURE_RAW" and str(r["enabled"]).strip().lower() == "true"]
        with overture_swap_lock(config, exclusive=True):
            cdoc = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
            curr_rev: Optional[str] = cdoc["revision_id"].strip() if isinstance(cdoc, dict) and isinstance(cdoc.get("revision_id"), str) and cdoc["revision_id"].strip() else None
            raw_rev = str(revision_id).strip().strip('"').strip("'") if revision_id is not None else ""
            if not raw_rev:
                if not manifest_path.is_file():
                    logger.error(f"[REG-DL-03] [GLOBAL-ARC-52] Missing active overture_manifest.json: {manifest_path.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-52] Missing active overture_manifest.json: {manifest_path.as_posix()}")
                prev_rev = cdoc.get("previous_revision_id") if isinstance(cdoc, dict) else None
                if not isinstance(prev_rev, str) or not prev_rev.strip():
                    logger.error("[REG-DL-03] [GLOBAL-ARC-52] Cannot rollback: no previous_revision_id recorded in overture_manifest.json."); raise ValueError("[REG-DL-03] [GLOBAL-ARC-52] Cannot rollback: no previous_revision_id recorded in overture_manifest.json.")
                target_rev = prev_rev.strip()
            else:
                target_rev = raw_rev[:-5] if raw_rev.endswith(".json") else raw_rev
                if not target_rev.startswith("OVERTURE_REV_"):
                    logger.error(f"[REG-DL-03] [GLOBAL-ARC-52] Invalid revision_id '{target_rev}': must start with 'OVERTURE_REV_'."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-52] Invalid revision_id '{target_rev}': must start with 'OVERTURE_REV_'.")
            src_rev_p = rev_dir / f"{target_rev}.json"
            if not src_rev_p.is_file():
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-52] Missing target Overture revision manifest: {src_rev_p.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-52] Missing target Overture revision manifest: {src_rev_p.as_posix()}")
            tdoc = json.loads(src_rev_p.read_text(encoding="utf-8"))
            target_rel = str(tdoc.get("active_release", "")).strip()
            if not target_rel or not (base_dir / target_rel).is_dir():
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Target rollback release directory missing: {(base_dir / target_rel).as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Target rollback release directory missing: {(base_dir / target_rel).as_posix()}")
            for ds_name in sorted((tdoc.get("datasets") if isinstance(tdoc.get("datasets"), dict) else {}).keys()):
                for sk in active_schemas:
                    pq_p = base_dir / target_rel / ds_name / f"raw_{sk}_{ds_name}.parquet"
                    if not pq_p.is_file():
                        logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Rollback blocked: missing Parquet {pq_p.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Rollback blocked: missing Parquet {pq_p.as_posix()}")
            now_utc = datetime.now(timezone.utc)
            base_rev = f"OVERTURE_REV_{now_utc.strftime('%Y%m%dT%H%M%S')}_{target_rel}"
            new_rev, seq = base_rev, 1
            while (rev_dir / f"{new_rev}.json").exists():
                new_rev, seq = f"{base_rev}_{seq}", seq + 1
            ndoc = dict(tdoc, schema_version="overture_v1", active_release=target_rel, revision_id=new_rev, previous_revision_id=curr_rev, rolled_back_to_revision=target_rev, updated_at_utc=now_utc.isoformat())
            cls._atomic_write_json_and_symlink(ndoc, [rev_dir / f"{new_rev}.json", rel_man_dir / f"{target_rel}.json", manifest_path], active_link=base_dir / "active", target_rel=target_rel)
            if sync_ini:
                cls._sync_ingest_ini_release_atomic(target_rel, ini_path=ini_path or Path("config/ini/ingest_overture_transit.ini"))
        logger.info(f"[REG-DL-03] [GLOBAL-ARC-52] Rolled back Overture to release={target_rel} (target_rev={target_rev}, new_rev={new_rev}).")
        return {"action": "rollback", "release": target_rel, "revision_id": new_rev, "previous_revision_id": curr_rev, "rolled_back_to_revision": target_rev, "ini_synced": bool(sync_ini)}
