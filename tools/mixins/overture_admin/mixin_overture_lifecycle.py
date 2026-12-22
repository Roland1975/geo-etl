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

from core.utils.dag.dag_overture_derived import find_latest_overture_derived_run, resolve_overture_derived_root
from core.utils.dag.dag_run_paths import resolve_run_dir
from core.utils.dag.overture_v3_guard import inspect_and_collect_overture_derived, verify_overture_v3_preflight_artifacts
from core.utils.execution.exec_overture_locks import overture_swap_lock, resolve_active_overture_release, resolve_overture_manifest_path
from core.utils.stats.stats_ascii_formatter import format_ascii_table
from core.utils.time_capsule.capsule_traceability import resolve_run_traceability

logger = logging.getLogger(__name__)
_ACCEPTED_BRONZE_CODECS = ("SNAPPY", "NONE", "ZSTD")
_VALID_SCHEMA_VERSIONS = ("overture_v1", "overture_v2", "overture_v3")
_DERIVED_SPECS = (("derived_divisions", "divisions", "divisions_manifest.json"), ("derived_profiles", "profiles", "profiles_manifest.json"))


class OvertureLifecycleMixin:
    """[REG-DL-03] & [GLOBAL-ARC-52] Overture overture_v2/v3 status, Fail-Fast check, atomic promote (SHA-256 derived & hashes) & O(1) rollback mixin."""

    @classmethod
    def render_overture_status(cls: Any, config: Dict[str, Any]) -> Dict[str, Any]:
        base_dir, manifest_path = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")), resolve_overture_manifest_path(config)
        active_link = base_dir / "active"
        active_target = os.readlink(active_link) if active_link.is_symlink() else "MISSING"
        mdoc: Dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
        sv, active_rel, rev_id, prev_rev_id = str(mdoc.get("schema_version") or "NONE"), str(mdoc.get("active_release") or "NONE"), str(mdoc.get("revision_id") or "NONE"), str(mdoc.get("previous_revision_id") or "NONE")
        manifest_status = "MISSING" if not manifest_path.is_file() else ("OK" if sv in _VALID_SCHEMA_VERSIONS and active_rel != "NONE" else "INVALID")
        local_releases = sorted(p.name for p in base_dir.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(".") and p.name != "manifests") if base_dir.is_dir() else []
        summary_rows: List[Tuple[str, ...]] = [("manifest_path", f"{manifest_path.as_posix()} [{manifest_status}]"), ("schema_version", sv), ("active_release", active_rel), ("revision_id", rev_id), ("previous_revision_id", prev_rev_id), ("active_symlink", f"{active_link.as_posix()} -> {active_target}"), ("local_releases", ", ".join(local_releases) or "NONE")]
        ds_map: Dict[str, Any] = mdoc["datasets"] if isinstance(mdoc.get("datasets"), dict) else {}
        ds_rows: List[Tuple[str, ...]] = [(ds_name, str(di.get("contract_compatible", "UNKNOWN")), str(di.get("diff_severity", "UNKNOWN")), str(di.get("schemas_count", "N/A")), f"{int(di.get('total_rows', 0)):,}", str(di.get("derived_run_id") or "LEGACY"), str(di.get("overture_origins_hash") or "-"), str(di.get("overture_targets_hash") or "-")) for ds_name, di in sorted(ds_map.items()) if isinstance(di, dict)]
        print(f"=== 🌍 GEO-ETL OVERTURE STATUS ({sv}) ===\n" + format_ascii_table(("Component", "State"), summary_rows))
        if ds_rows: print("\n--- Active Release Datasets ---\n" + format_ascii_table(("Dataset", "Contract_OK", "Diff_Severity", "Schemas", "Total_Rows", "Derived_Run", "Origins_Hash", "Targets_Hash"), ds_rows))
        return {"manifest_status": manifest_status, "schema_version": sv, "active_release": active_rel, "revision_id": rev_id, "previous_revision_id": prev_rev_id, "active_target": active_target, "local_releases": local_releases, "datasets": sorted(ds_map.keys())}

    @classmethod
    def run_overture_check(cls: Any, config: Dict[str, Any], release_override: Optional[str] = None, dataset_override: Optional[str] = None) -> Dict[str, Any]:
        base_dir, manifest_path = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")), resolve_overture_manifest_path(config)
        csv_lines = [ln for ln in Path(str(config["global.ingest_overture_transit_cfg_csv"]).strip().strip('"').strip("'")).read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        active_schemas = [str(r["schema_key"]).strip() for r in csv.DictReader(csv_lines) if str(r["source_kind"]).strip().upper() == "OVERTURE_RAW" and str(r["enabled"]).strip().lower() == "true"]
        errs: List[str] = []
        mdoc: Dict[str, Any] = {}
        if not manifest_path.is_file(): errs.append(f"Missing overture_manifest.json: {manifest_path.as_posix()}")
        else:
            try:
                mdoc = json.loads(manifest_path.read_text(encoding="utf-8"))
                if not isinstance(mdoc, dict) or mdoc.get("schema_version") not in _VALID_SCHEMA_VERSIONS or not str(mdoc.get("active_release", "")).strip(): errs.append(f"Invalid overture manifest schema_version: {manifest_path.as_posix()}")
            except (OSError, ValueError) as exc: errs.append(f"Unreadable overture_manifest.json: {exc}")
        target_rel = release_override.strip() if release_override and release_override.strip() else str(mdoc.get("active_release") or "").strip()
        if not target_rel:
            try: target_rel = resolve_active_overture_release(config)
            except (FileNotFoundError, ValueError, KeyError) as exc: errs.append(str(exc))
        if target_rel and str(mdoc.get("active_release", "")).strip() == target_rel:
            active_link = base_dir / "active"
            if not active_link.is_symlink() or not active_link.is_dir() or Path(os.readlink(active_link)).name != target_rel: errs.append(f"Active symlink mismatch at {active_link.as_posix()} (expected -> {target_rel})")
        checked_ds: List[str] = []
        rel_dir = base_dir / target_rel if target_rel else Path()
        if target_rel and not rel_dir.is_dir(): errs.append(f"Missing release directory: {rel_dir.as_posix()}")
        elif target_rel:
            ds_names = [dataset_override.strip()] if dataset_override and dataset_override.strip() else sorted(p.name for p in rel_dir.iterdir() if p.is_dir() and not p.name.startswith("."))
            if not ds_names: errs.append(f"No datasets found in {rel_dir.as_posix()}")
            for ds_name in ds_names:
                ds_dir = rel_dir / ds_name
                if not ds_dir.is_dir(): errs.append(f"Missing dataset directory: {ds_dir.as_posix()}"); continue
                ds_man_p = ds_dir / "dataset_manifest.json"
                if ds_man_p.is_file():
                    try:
                        ds_doc = json.loads(ds_man_p.read_text(encoding="utf-8"))
                        if ds_doc.get("contract_compatible") is False or str(ds_doc.get("diff_severity", "INFO")).upper() == "BREAKING": errs.append(f"{ds_name}: contract_compatible={ds_doc.get('contract_compatible')}/diff_severity={ds_doc.get('diff_severity')}")
                        dm = mdoc.get("datasets")
                        ds_ent = dm.get(ds_name) if isinstance(dm, dict) and str(mdoc.get("active_release", "")).strip() == target_rel and isinstance(dm.get(ds_name), dict) else None
                        has_cap = isinstance(ds_ent, dict) and bool(str(ds_ent.get("derived_run_id") or "").strip())
                        eff_sv = str(ds_ent.get("schema_version") or mdoc.get("schema_version") or "") if (has_cap and ds_ent is not None) else str(ds_doc.get("schema_version") or "")
                        if eff_sv in ("overture_v2", "overture_v3"):
                            try:
                                d_root = resolve_overture_derived_root(config, release=target_rel, dataset=ds_name, ds_entry=ds_ent)
                                if eff_sv == "overture_v2":
                                    sec_src = ds_ent if (has_cap and ds_ent is not None) else ds_doc
                                    for sec_k, sub_d, m_fn in _DERIVED_SPECS:
                                        if sec_k in sec_src and not (d_root / sub_d / m_fn).is_file(): errs.append(f"{ds_name}: missing {m_fn}")
                                else:
                                    verify_overture_v3_preflight_artifacts(ds_dir, target_rel, ds_name, ds_ent, ds_doc, config=config, require_v3=True, derived_root=d_root)
                            except (FileNotFoundError, ValueError) as exc: errs.append(f"{ds_name}: {exc}")
                    except (OSError, ValueError) as exc: errs.append(f"{ds_name}: invalid dataset_manifest.json ({exc})")
                for sk in active_schemas:
                    pq_p = ds_dir / f"raw_{sk}_{ds_name}.parquet"
                    if not pq_p.is_file() or int(pq_p.stat().st_size) <= 0: errs.append(f"{ds_name}: missing or empty {pq_p.name}"); continue
                    try:
                        meta = pq.read_metadata(pq_p.as_posix())
                        codec = "NONE" if int(meta.num_row_groups) == 0 or int(meta.num_columns) == 0 else str(meta.row_group(0).column(0).compression).upper()
                        if ("NONE" if codec == "UNCOMPRESSED" else codec) not in _ACCEPTED_BRONZE_CODECS: errs.append(f"{ds_name}: unsupported codec '{codec}' on {pq_p.name}")
                    except (OSError, pa.ArrowException, ValueError) as exc: errs.append(f"{ds_name}: corrupted {pq_p.name} ({exc})")
                checked_ds.append(ds_name)
        if errs:
            logger.error("[GLOBAL-ARC-14] [REG-DL-03] Overture check failed: " + " ; ".join(errs)); raise RuntimeError("[GLOBAL-ARC-14] [REG-DL-03] Overture check failed: " + " ; ".join(errs))
        logger.info(f"[GLOBAL-ARC-14] [REG-DL-03] Overture check OK (release={target_rel}, datasets={checked_ds}).")
        return {"status": "OK", "release": target_rel, "datasets_checked": checked_ds, "schemas_checked": active_schemas}

    @classmethod
    def promote_overture_release(cls: Any, config: Dict[str, Any], target_release: str, dataset_filter: Optional[str] = None, force_warn: bool = False, sync_ini: bool = False, ini_path: Optional[Path] = None, run_id: Optional[str] = None) -> Dict[str, Any]:
        rel, clean_run = str(target_release).strip().strip('"').strip("'"), (str(run_id).strip().strip('"').strip("'") if run_id and str(run_id).strip() else "")
        if not rel: logger.error("[REG-DL-03] [GLOBAL-ARC-52] Target Overture release must not be empty."); raise ValueError("[REG-DL-03] [GLOBAL-ARC-52] Target Overture release must not be empty.")
        base_dir, manifest_path = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")), resolve_overture_manifest_path(config)
        csv_lines = [ln for ln in Path(str(config["global.ingest_overture_transit_cfg_csv"]).strip().strip('"').strip("'")).read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        active_schemas = [str(r["schema_key"]).strip() for r in csv.DictReader(csv_lines) if str(r["source_kind"]).strip().upper() == "OVERTURE_RAW" and str(r["enabled"]).strip().lower() == "true"]
        rel_dir, rev_dir, rel_man_dir = base_dir / rel, manifest_path.parent / "revisions", manifest_path.parent / "releases"
        if not rel_dir.is_dir(): logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Missing candidate release directory: {rel_dir.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Missing candidate release directory: {rel_dir.as_posix()}")
        with overture_swap_lock(config, exclusive=True):
            ds_names = [dataset_filter.strip()] if dataset_filter and dataset_filter.strip() else sorted(p.name for p in rel_dir.iterdir() if p.is_dir() and not p.name.startswith("."))
            if not ds_names: logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] No datasets in {rel_dir.as_posix()}."); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] No datasets in {rel_dir.as_posix()}.")
            if clean_run and len(ds_names) > 1: logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Explicit --run '{clean_run}' requires --dataset when multiple datasets exist ({ds_names})."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-14] Explicit --run '{clean_run}' requires --dataset when multiple datasets exist ({ds_names}).")
            datasets_summary: Dict[str, Dict[str, Any]] = {}
            trace = resolve_run_traceability()
            for _k in ("build_id", "git_commit"):
                _v = str(trace[_k]).strip() if _k in trace and trace[_k] is not None else ""
                if not _v or _v.lower() == "unknown": logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability '{_k}'='{_v}'."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability '{_k}'='{_v}'.")
            for ds_name in ds_names:
                ds_dir, ds_man_p = rel_dir / ds_name, rel_dir / ds_name / "dataset_manifest.json"
                if not ds_man_p.is_file(): logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Missing dataset_manifest.json: {ds_man_p.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Missing dataset_manifest.json: {ds_man_p.as_posix()}")
                ds_doc = json.loads(ds_man_p.read_text(encoding="utf-8"))
                sev = str(ds_doc.get("diff_severity", "INFO")).upper()
                if ds_doc.get("contract_compatible") is not True or sev == "BREAKING" or (sev == "WARN" and not force_warn):
                    logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Promote blocked for '{rel}/{ds_name}': contract_compatible={ds_doc.get('contract_compatible')}, diff_severity={sev} (force_warn={force_warn})."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-14] Promote blocked for '{rel}/{ds_name}': contract_compatible={ds_doc.get('contract_compatible')}, diff_severity={sev} (force_warn={force_warn}).")
                total_rows = 0
                for sk in active_schemas:
                    pq_p = ds_dir / f"raw_{sk}_{ds_name}.parquet"
                    if not pq_p.is_file() or int(pq_p.stat().st_size) <= 0: logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Missing/empty Stage 00 Parquet: {pq_p.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Missing/empty Stage 00 Parquet: {pq_p.as_posix()}")
                    meta = pq.read_metadata(pq_p.as_posix())
                    codec = "NONE" if int(meta.num_row_groups) == 0 or int(meta.num_columns) == 0 else str(meta.row_group(0).column(0).compression).upper()
                    if ("NONE" if codec == "UNCOMPRESSED" else codec) not in _ACCEPTED_BRONZE_CODECS: logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Unsupported codec '{codec}' on {pq_p.as_posix()}."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-14] Unsupported codec '{codec}' on {pq_p.as_posix()}.")
                    total_rows += int(meta.num_rows)
                derived_run_id: Optional[str] = None
                if clean_run:
                    cap_dir = resolve_run_dir(config, run_override=clean_run, dag_name="overture", error_tag="[REG-DL-03]")
                    derived_root, derived_run_id = cap_dir / "derived", cap_dir.name
                    if not derived_root.is_dir(): logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Missing derived/ in Overture capsule: {derived_root.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Missing derived/ in Overture capsule: {derived_root.as_posix()}")
                else:
                    auto_cap = find_latest_overture_derived_run(config, rel, ds_name)
                    if auto_cap is not None: derived_run_id, derived_root = auto_cap.name, auto_cap / "derived"
                    else: derived_root = ds_dir / "derived"; logger.warning(f"[REG-DL-03] [GLOBAL-ARC-14] No OVERTURE_* derived capsule found for '{rel}/{ds_name}'; falling back to transitional legacy dir '{derived_root.as_posix()}'.")
                derived_res = inspect_and_collect_overture_derived(ds_dir, rel, ds_name, config=config, derived_root=derived_root)
                ds_sv = str(derived_res["schema_version"])
                v3_extra: Dict[str, Any] = {k: derived_res[k] for k in ("overture_origins_hash", "overture_targets_hash", "road_magnets_cfg_sha256", "brands_cfg_sha256") if k in derived_res}
                cap_extra: Dict[str, Any] = {"derived_run_id": derived_run_id, "derived_dir": derived_root.as_posix()} if derived_run_id is not None else {}
                if derived_run_id is None: cls._atomic_write_json_and_symlink(dict(ds_doc, schema_version=ds_sv, **derived_res["sections"], **v3_extra, **trace), [ds_man_p])
                datasets_summary[ds_name] = {"schema_version": ds_sv, "contract_compatible": True, "diff_severity": sev, "schemas_count": len(ds_doc.get("schemas_present", active_schemas)), "total_rows": total_rows, "dataset_manifest": ds_man_p.as_posix(), **cap_extra, **derived_res["sections"], **v3_extra, **trace}
            cdoc = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
            if dataset_filter and dataset_filter.strip() and isinstance(cdoc, dict) and str(cdoc.get("active_release") or "").strip() == rel and isinstance(cdoc.get("datasets"), dict):
                merged_ds = dict(cdoc["datasets"]); merged_ds.update(datasets_summary); datasets_summary = merged_ds
            top_sv = "overture_v3" if any(isinstance(v, dict) and "derived_routing" in v for v in datasets_summary.values()) else "overture_v2"
            prev_rev: Optional[str] = cdoc["revision_id"].strip() if isinstance(cdoc, dict) and isinstance(cdoc.get("revision_id"), str) and cdoc["revision_id"].strip() else None
            now_utc = datetime.now(timezone.utc); base_rev, seq = f"OVERTURE_REV_{now_utc.strftime('%Y%m%dT%H%M%S')}_{rel}", 1; new_rev = base_rev
            while (rev_dir / f"{new_rev}.json").exists(): new_rev, seq = f"{base_rev}_{seq}", seq + 1
            ndoc: Dict[str, Any] = {"schema_version": top_sv, "active_release": rel, "revision_id": new_rev, "previous_revision_id": prev_rev, "promoted_with_force_warn": bool(force_warn), "updated_at_utc": now_utc.isoformat(), **trace, "datasets": datasets_summary}
            cls._atomic_write_json_and_symlink(dict(ndoc, release=rel, producer_action="promote", producer_run_id=new_rev), [rel_dir / "release_manifest.json"])
            cls._atomic_write_json_and_symlink(ndoc, [rev_dir / f"{new_rev}.json", rel_man_dir / f"{rel}.json", manifest_path], active_link=base_dir / "active", target_rel=rel)
            if sync_ini: cls._sync_ingest_ini_release_atomic(rel, ini_path=ini_path)
        logger.info(f"[REG-DL-03] [GLOBAL-ARC-52] Promoted Overture release={rel} rev={new_rev} schema={top_sv} (sync_ini={sync_ini}).")
        return {"action": "promote", "schema_version": top_sv, "release": rel, "revision_id": new_rev, "previous_revision_id": prev_rev, "datasets": sorted(datasets_summary.keys()), "ini_synced": bool(sync_ini)}

    @classmethod
    def rollback_overture_revision(cls: Any, config: Dict[str, Any], revision_id: Optional[str] = None, sync_ini: bool = False, ini_path: Optional[Path] = None) -> Dict[str, Any]:
        base_dir, manifest_path = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")), resolve_overture_manifest_path(config)
        rev_dir, rel_man_dir = manifest_path.parent / "revisions", manifest_path.parent / "releases"
        csv_lines = [ln for ln in Path(str(config["global.ingest_overture_transit_cfg_csv"]).strip().strip('"').strip("'")).read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        active_schemas = [str(r["schema_key"]).strip() for r in csv.DictReader(csv_lines) if str(r["source_kind"]).strip().upper() == "OVERTURE_RAW" and str(r["enabled"]).strip().lower() == "true"]
        with overture_swap_lock(config, exclusive=True):
            cdoc = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
            curr_rev: Optional[str] = cdoc["revision_id"].strip() if isinstance(cdoc, dict) and isinstance(cdoc.get("revision_id"), str) and cdoc["revision_id"].strip() else None
            raw_rev = str(revision_id).strip().strip('"').strip("'") if revision_id is not None else ""
            if not raw_rev:
                if not manifest_path.is_file(): logger.error(f"[REG-DL-03] [GLOBAL-ARC-52] Missing overture_manifest.json: {manifest_path.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-52] Missing overture_manifest.json: {manifest_path.as_posix()}")
                prev_rev = cdoc.get("previous_revision_id") if isinstance(cdoc, dict) else None
                if not isinstance(prev_rev, str) or not prev_rev.strip(): logger.error("[REG-DL-03] [GLOBAL-ARC-52] Cannot rollback: no previous_revision_id."); raise ValueError("[REG-DL-03] [GLOBAL-ARC-52] Cannot rollback: no previous_revision_id.")
                target_rev = prev_rev.strip()
            else:
                target_rev = raw_rev[:-5] if raw_rev.endswith(".json") else raw_rev
                if not target_rev.startswith("OVERTURE_REV_"): logger.error(f"[REG-DL-03] [GLOBAL-ARC-52] Invalid revision_id '{target_rev}'."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-52] Invalid revision_id '{target_rev}': must start with 'OVERTURE_REV_'.")
            src_rev_p = rev_dir / f"{target_rev}.json"
            if not src_rev_p.is_file(): logger.error(f"[REG-DL-03] [GLOBAL-ARC-52] Missing target revision: {src_rev_p.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-52] Missing target revision: {src_rev_p.as_posix()}")
            tdoc = json.loads(src_rev_p.read_text(encoding="utf-8"))
            target_rel = str(tdoc.get("active_release", "")).strip()
            if not target_rel or not (base_dir / target_rel).is_dir(): logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Target rollback release missing: {(base_dir / target_rel).as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Target rollback release missing: {(base_dir / target_rel).as_posix()}")
            for ds_name in sorted((tdoc.get("datasets") if isinstance(tdoc.get("datasets"), dict) else {}).keys()):
                for sk in active_schemas:
                    pq_p = base_dir / target_rel / ds_name / f"raw_{sk}_{ds_name}.parquet"
                    if not pq_p.is_file(): logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Rollback blocked: missing Parquet {pq_p.as_posix()}"); raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Rollback blocked: missing Parquet {pq_p.as_posix()}")
            now_utc = datetime.now(timezone.utc); base_rev, seq = f"OVERTURE_REV_{now_utc.strftime('%Y%m%dT%H%M%S')}_{target_rel}", 1; new_rev = base_rev
            while (rev_dir / f"{new_rev}.json").exists(): new_rev, seq = f"{base_rev}_{seq}", seq + 1
            trace = resolve_run_traceability()
            for _k in ("build_id", "git_commit"):
                _v = str(trace[_k]).strip() if _k in trace and trace[_k] is not None else ""
                if not _v or _v.lower() == "unknown": logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability '{_k}'='{_v}'."); raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability '{_k}'='{_v}'.")
            ndoc = dict(tdoc, schema_version=str(tdoc.get("schema_version") or "overture_v2"), active_release=target_rel, revision_id=new_rev, previous_revision_id=curr_rev, rolled_back_to_revision=target_rev, updated_at_utc=now_utc.isoformat(), **trace)
            cls._atomic_write_json_and_symlink(dict(ndoc, release=target_rel, producer_action="rollback", producer_run_id=new_rev), [base_dir / target_rel / "release_manifest.json"])
            cls._atomic_write_json_and_symlink(ndoc, [rev_dir / f"{new_rev}.json", rel_man_dir / f"{target_rel}.json", manifest_path], active_link=base_dir / "active", target_rel=target_rel)
            if sync_ini: cls._sync_ingest_ini_release_atomic(target_rel, ini_path=ini_path)
        logger.info(f"[REG-DL-03] [GLOBAL-ARC-52] Rolled back Overture to release={target_rel} (target_rev={target_rev}, new_rev={new_rev}).")
        return {"action": "rollback", "release": target_rel, "revision_id": new_rev, "previous_revision_id": curr_rev, "rolled_back_to_revision": target_rev, "ini_synced": bool(sync_ini)}
