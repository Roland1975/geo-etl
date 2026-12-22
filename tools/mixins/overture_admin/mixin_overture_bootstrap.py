# tools/mixins/overture_admin/mixin_overture_bootstrap.py

import csv
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.engine import get_duckdb_connection
from core.logic_overture_diff_and_audit import OvertureDiffAndAuditLogic
from core.mixins.overture_fetch_raw.mixin_overture_downloader import OvertureDownloaderMixin
from core.utils.dag.dag_overture_derived import find_latest_overture_derived_run
from core.utils.dag.overture_v3_guard import inspect_and_collect_overture_derived
from core.utils.execution.exec_overture_locks import overture_swap_lock, resolve_active_overture_release, resolve_overture_manifest_path
from core.utils.stats.stats_ascii_formatter import format_ascii_table
from core.utils.time_capsule.capsule_traceability import resolve_run_traceability

logger = logging.getLogger(__name__)
_INI_RELEASE_RE = re.compile(r"^overture_release\s*=.*$", re.MULTILINE)


class OvertureBootstrapMixin:
    """[REG-DL-03] & [GLOBAL-ARC-52] Atomic Overture manifest writer, INI sync, disk bootstrap & diff summary mixin."""

    @classmethod
    def _atomic_write_json_and_symlink(cls: Any, payload: Dict[str, Any], out_paths: Sequence[Path], active_link: Optional[Path] = None, target_rel: Optional[str] = None) -> None:
        if active_link is not None and target_rel is not None:
            active_link.parent.mkdir(parents=True, exist_ok=True)
            tmp_link = active_link.parent / f".{active_link.name}.tmp.{os.getpid()}"
            try:
                tmp_link.unlink(missing_ok=True)
                os.symlink(target_rel, tmp_link)
                os.replace(tmp_link, active_link)
            except Exception as exc:
                tmp_link.unlink(missing_ok=True)
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed atomic symlink swap {active_link} -> {target_rel}: {exc}")
                raise RuntimeError(f"[REG-DL-03] [GLOBAL-ARC-27] Failed atomic symlink swap {active_link} -> {target_rel}: {exc}") from exc
        serialized = json.dumps(payload, indent=2, sort_keys=True) + "\n"
        for out_p in out_paths:
            out_p.parent.mkdir(parents=True, exist_ok=True)
            tmp_p = out_p.parent / f".{out_p.name}.tmp.{os.getpid()}"
            try:
                tmp_p.write_text(serialized, encoding="utf-8")
                os.replace(tmp_p, out_p)
            except Exception as exc:
                tmp_p.unlink(missing_ok=True)
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed atomic JSON write {out_p}: {exc}")
                raise RuntimeError(f"[REG-DL-03] [GLOBAL-ARC-27] Failed atomic JSON write {out_p}: {exc}") from exc

    @classmethod
    def _sync_ingest_ini_release_atomic(cls: Any, target_release: str, ini_path: Optional[Path] = None) -> Path:
        target_ini = ini_path if ini_path is not None else Path("config/ini/global_routing_cube.ini")
        if not target_ini.is_file():
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Missing ingest INI file for --sync-ini: {target_ini.as_posix()}")
            raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-27] Missing ingest INI file for --sync-ini: {target_ini.as_posix()}")
        raw = target_ini.read_text(encoding="utf-8")
        if not _INI_RELEASE_RE.search(raw):
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Key 'overture_release' not found in {target_ini.as_posix()}.")
            raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-27] Key 'overture_release' not found in {target_ini.as_posix()}.")
        bak_path = target_ini.with_name(f"{target_ini.name}.bak")
        updated = _INI_RELEASE_RE.sub(f"overture_release = {target_release}", raw, count=1)
        tmp_p = target_ini.parent / f".{target_ini.name}.tmp.{os.getpid()}"
        try:
            bak_path.write_text(raw, encoding="utf-8")
            tmp_p.write_text(updated, encoding="utf-8")
            os.replace(tmp_p, target_ini)
        except Exception as exc:
            tmp_p.unlink(missing_ok=True)
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed atomic INI sync on {target_ini.as_posix()}: {exc}")
            raise RuntimeError(f"[REG-DL-03] [GLOBAL-ARC-27] Failed atomic INI sync on {target_ini.as_posix()}: {exc}") from exc
        return target_ini

    @classmethod
    def bootstrap_overture_release(cls: Any, config: Dict[str, Any], release_override: Optional[str] = None, dry_run: bool = False) -> Dict[str, Any]:
        base_dir = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        manifest_path = resolve_overture_manifest_path(config)
        raw_rel = release_override.strip() if release_override and release_override.strip() else str(config["global.overture_release"]).strip().strip('"').strip("'")
        release = resolve_active_overture_release(config) if raw_rel.lower() == "active" else raw_rel
        release_dir = base_dir / release
        if not release_dir.is_dir():
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Cannot bootstrap: release directory missing at {release_dir.as_posix()}.")
            raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Cannot bootstrap: release directory missing at {release_dir.as_posix()}.")
        trace = resolve_run_traceability()
        for _k in ("build_id", "git_commit"):
            _v = str(trace[_k]).strip() if _k in trace and trace[_k] is not None else ""
            if not _v or _v.lower() == "unknown":
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability field '{_k}'='{_v}' in bootstrap.")
                raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability field '{_k}'='{_v}' in bootstrap.")

        csv_lines = [ln for ln in Path(str(config["global.ingest_overture_transit_cfg_csv"]).strip().strip('"').strip("'")).read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        active_schemas = [str(r["schema_key"]).strip() for r in csv.DictReader(csv_lines) if str(r["source_kind"]).strip().upper() == "OVERTURE_RAW" and str(r["enabled"]).strip().lower() == "true"]
        ds_dirs = sorted(p for p in release_dir.iterdir() if p.is_dir() and not p.name.startswith("."))
        if not ds_dirs:
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] No dataset subdirectories found under {release_dir.as_posix()}.")
            raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] No dataset subdirectories found under {release_dir.as_posix()}.")

        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()
        datasets_manifests: Dict[str, Dict[str, Any]] = {}
        datasets_summary: Dict[str, Dict[str, Any]] = {}
        ascii_rows: List[Tuple[str, ...]] = []
        for ds_dir in ds_dirs:
            ds_name = ds_dir.name
            missing_active = [sk for sk in active_schemas if not (ds_dir / f"raw_{sk}_{ds_name}.parquet").is_file()]
            if missing_active:
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-14] Bootstrap missing active Stage 00 schemas for '{release}/{ds_name}': {missing_active}")
                raise FileNotFoundError(f"[REG-DL-03] [GLOBAL-ARC-14] Bootstrap missing active Stage 00 schemas for '{release}/{ds_name}': {missing_active}")
            files_map: Dict[str, Dict[str, Any]] = {}
            total_rows = 0
            for pq_file in sorted(ds_dir.glob(f"raw_*_{ds_name}.parquet")):
                schema_name = pq_file.name[4 : -(len(ds_name) + 9)]
                meta = OvertureDownloaderMixin.inspect_parquet_artifact(pq_file)
                files_map[schema_name] = dict(meta, action="BOOTSTRAPPED", filename=pq_file.name)
                total_rows += int(meta["rows"])
            cap_dir = find_latest_overture_derived_run(config, release, ds_name)
            has_base_derived = (ds_dir / "derived" / "divisions" / "divisions_manifest.json").is_file() and (ds_dir / "derived" / "profiles" / "profiles_manifest.json").is_file()
            ds_sv, ds_man_sv = "overture_v1", "overture_v1"
            ds_man_extra: Dict[str, Any] = {}
            ds_sum_extra: Dict[str, Any] = {}
            if cap_dir is not None:
                derived_root = cap_dir / "derived"
                d_res = inspect_and_collect_overture_derived(ds_dir, release, ds_name, config=config, derived_root=derived_root)
                ds_sv = str(d_res["schema_version"])
                ds_sum_extra = {
                    "derived_run_id": cap_dir.name, "derived_dir": derived_root.as_posix(), **d_res["sections"],
                    **{k: d_res[k] for k in ("overture_origins_hash", "overture_targets_hash", "road_magnets_cfg_sha256", "brands_cfg_sha256") if k in d_res},
                }
            elif has_base_derived:
                d_res = inspect_and_collect_overture_derived(ds_dir, release, ds_name, config=config)
                ds_sv = ds_man_sv = str(d_res["schema_version"])
                ds_man_extra = {**d_res["sections"], **{k: d_res[k] for k in ("overture_origins_hash", "overture_targets_hash", "road_magnets_cfg_sha256", "brands_cfg_sha256") if k in d_res}}
                ds_sum_extra = dict(ds_man_extra)
            datasets_manifests[ds_name] = {
                "schema_version": ds_man_sv, "release": release, "dataset": ds_name,
                "producer_run_id": "BOOTSTRAP", "contract_compatible": True, "diff_severity": "INFO",
                "promotion_eligible": True, "schemas_present": sorted(files_map.keys()),
                "files": files_map, "bootstrapped_at_utc": now_iso, **trace, **ds_man_extra,
            }
            datasets_summary[ds_name] = {
                "schema_version": ds_sv, "contract_compatible": True, "diff_severity": "INFO", "schemas_count": len(files_map),
                "total_rows": total_rows, "dataset_manifest": (ds_dir / "dataset_manifest.json").as_posix(), **trace, **ds_sum_extra,
            }
            ascii_rows.append((ds_name, str(len(files_map)), f"{total_rows:,}", "OK", "DRY_RUN" if dry_run else "WRITE"))

        top_sv = "overture_v3" if any(m.get("schema_version") == "overture_v3" for m in datasets_summary.values()) else ("overture_v2" if any(m.get("schema_version") == "overture_v2" for m in datasets_summary.values()) else "overture_v1")
        print(f"=== 🌍 OVERTURE BOOTSTRAP ({release}, {top_sv}) [{'DRY-RUN' if dry_run else 'LIVE'}] ===\n" + format_ascii_table(("Dataset", "Schemas", "Total_Rows", "Stage00_8", "Mode"), ascii_rows))
        if dry_run:
            return {"action": "bootstrap", "dry_run": True, "schema_version": top_sv, "release": release, "datasets": sorted(datasets_summary.keys())}

        manifests_dir = manifest_path.parent
        rev_dir, rel_dir = manifests_dir / "revisions", manifests_dir / "releases"
        with overture_swap_lock(config, exclusive=True):
            prev_doc = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
            prev_rev: Optional[str] = prev_doc["revision_id"].strip() if isinstance(prev_doc, dict) and isinstance(prev_doc.get("revision_id"), str) and prev_doc["revision_id"].strip() else None
            for ds_name, ds_man in datasets_manifests.items():
                cls._atomic_write_json_and_symlink(ds_man, [release_dir / ds_name / "dataset_manifest.json"])
            base_rev, seq = f"OVERTURE_REV_{now_utc.strftime('%Y%m%dT%H%M%S')}_{release}", 1
            rev_id = base_rev
            while (rev_dir / f"{rev_id}.json").exists():
                rev_id, seq = f"{base_rev}_{seq}", seq + 1
            global_payload: Dict[str, Any] = {
                "schema_version": top_sv, "active_release": release, "revision_id": rev_id,
                "previous_revision_id": prev_rev, "producer_run_id": "BOOTSTRAP",
                "updated_at_utc": now_iso, **trace, "datasets": datasets_summary,
            }
            cls._atomic_write_json_and_symlink(dict(global_payload, release=release, producer_action="bootstrap"), [release_dir / "release_manifest.json"])
            cls._atomic_write_json_and_symlink(global_payload, [rev_dir / f"{rev_id}.json", rel_dir / f"{release}.json", manifest_path], active_link=base_dir / "active", target_rel=release)
        return {
            "action": "bootstrap", "dry_run": False, "schema_version": top_sv, "release": release, "revision_id": rev_id,
            "previous_revision_id": prev_rev, "datasets": sorted(datasets_summary.keys()), "manifest_path": manifest_path.as_posix(),
        }

    @classmethod
    def render_overture_diff_summary(cls: Any, config: Dict[str, Any], release_override: Optional[str] = None, baseline_override: Optional[str] = None, dataset_override: Optional[str] = None) -> Dict[str, Any]:
        base_dir = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        release = release_override.strip() if release_override and release_override.strip() else str(config["overture_fetch_raw.candidate_release"]).strip().strip('"').strip("'")
        dataset = dataset_override.strip() if dataset_override and dataset_override.strip() else str(config["overture_fetch_raw.candidate_dataset"]).strip().strip('"').strip("'")
        diff_path = base_dir / release / dataset / "overture_diff_report.json"
        if (baseline_override and baseline_override.strip()) or not diff_path.is_file():
            run_cfg = dict(config, **{"overture_fetch_raw.candidate_release": release, "overture_fetch_raw.candidate_dataset": dataset, "overture_diff_and_audit.export_ascii_reports": False})
            if baseline_override and baseline_override.strip():
                run_cfg["overture_diff_and_audit.baseline_release_override"] = baseline_override.strip()
            conn = get_duckdb_connection(run_cfg, context_id="overture_diff_cli")
            try:
                OvertureDiffAndAuditLogic(conn, run_cfg).process_diff_and_audit(out_dir=None)
            finally:
                conn.close()
        diff_doc: Dict[str, Any] = json.loads(diff_path.read_text(encoding="utf-8"))
        hdr_rows: List[Tuple[str, ...]] = [
            ("candidate_release", str(diff_doc.get("candidate_release", release))),
            ("candidate_dataset", str(diff_doc.get("candidate_dataset", dataset))),
            ("baseline_release", str(diff_doc.get("baseline_release") or "NONE (BOOTSTRAP)")),
            ("diff_mode", str(diff_doc.get("diff_mode", "UNKNOWN"))),
            ("diff_severity", str(diff_doc.get("diff_severity", "UNKNOWN"))),
            ("promotion_eligible", str(diff_doc.get("promotion_eligible", False))),
            ("force_warn_allowed", str(diff_doc.get("force_warn_allowed", False))),
        ]
        schema_rows: List[Tuple[str, ...]] = [
            (sk, str(sd.get("tier", "")), str(sd.get("severity", "")), str(sd.get("baseline_rows", 0)), str(sd.get("candidate_rows", 0)), f"{sd['delta_rows_pct']:+.2f}%" if sd.get("delta_rows_pct") is not None else "N/A")
            for sk, sd in sorted(diff_doc.get("schemas", {}).items())
        ]
        print("=== 📊 OVERTURE DIFF SUMMARY ===\n" + format_ascii_table(("Metric", "Value"), hdr_rows) + "\n" + format_ascii_table(("Schema", "Tier", "Severity", "Base_Rows", "Cand_Rows", "Delta_Pct"), schema_rows))
        return diff_doc
