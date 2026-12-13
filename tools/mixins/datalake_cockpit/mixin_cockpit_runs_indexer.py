# tools/mixins/datalake_cockpit/mixin_cockpit_runs_indexer.py

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.time_capsule.capsule_traceability import extract_capsule_traceability_fields
from tools.mixins.datalake_cockpit import CANONICAL_9_HASH_KEYS, CORRIDOR_DATASET, CORRIDOR_FULL_TILES

logger = logging.getLogger(__name__)
_LOT_RE = re.compile(r"lot(\d+)(?:\.(\d+))?")
_RUN_ID_RE = re.compile(r"\b(?:ISO|INFRA|OVERTURE)_\d{8}T\d{6}[A-Za-z0-9_.-]*")
_RUN_TS_RE = re.compile(r"_(\d{8}T\d{6})")
_BATCH_TS_RE = re.compile(r"_(\d{8}_\d{6})_")
_OV_RUN_META_RE = re.compile(r"^OVERTURE_\d{8}T\d{6}_(\d{4}-\d{2}-\d{2}\.\d+)_(.+)$")
_DAG_PREFIXES: Tuple[Tuple[str, str], ...] = (("iso", "ISO_"), ("infra", "INFRA_"), ("overture", "OVERTURE_"))


class CockpitRunsIndexerMixin:
    """[TOOL-DEVEX-12] Read-only active+_archive capsule indexer and 4-level retroactive Lot/Build/Batch mapper."""

    @staticmethod
    def _parse_ts_epoch(raw_ts: str) -> Optional[float]:
        clean = str(raw_ts or "").strip()
        if not clean: return None
        try:
            dt = datetime.fromisoformat(clean[:-1] + "+00:00" if clean.endswith("Z") else clean)
            return (dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)).timestamp()
        except ValueError: pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y%m%dT%H%M%S", "%Y%m%d_%H%M%S"):
            try: return datetime.strptime(clean, fmt).replace(tzinfo=timezone.utc).timestamp()
            except ValueError: continue
        return None

    @classmethod
    def load_batch_retro_index(cls: Any, root_dir: Path) -> Dict[str, Any]:
        batches_dir, q_path = root_dir / "data/batches", root_dir / "data/batches/batch_queue.parquet"
        raw_rows: List[Dict[str, Any]] = []
        if q_path.is_file():
            try: raw_rows = pq.read_table(q_path.as_posix()).to_pylist()
            except (OSError, pa.ArrowException, ValueError) as exc: logger.warning("[TOOL-DEVEX-12] Ignoring unreadable batch_queue.parquet %s: %s", q_path.as_posix(), exc)
        if not raw_rows and batches_dir.is_dir():
            for scan_root, is_arch in ((batches_dir, False), (batches_dir / "_archive", True)):
                if not scan_root.is_dir(): continue
                for bdir in sorted(p for p in scan_root.iterdir() if p.is_dir() and "_lot" in p.name):
                    m_ts = _BATCH_TS_RE.search(bdir.name)
                    raw_rows.append({"batch_id": bdir.name, "status": "ARCHIVED" if is_arch else "UNKNOWN", "started_at": m_ts.group(1) if m_ts else "", "ended_at": "", "batch_path": bdir.relative_to(root_dir).as_posix()})

        batches: List[Dict[str, Any]] = []
        by_batch_id: Dict[str, Dict[str, Any]] = {}
        by_build_id: Dict[str, Dict[str, Any]] = {}
        by_lot_id: Dict[str, Dict[str, Any]] = {}
        windows: List[Tuple[float, Optional[float], Dict[str, Any]]] = []
        for row in raw_rows:
            bid = str(row.get("batch_id") or "").strip()
            if not bid: continue
            build_id = str(row.get("build_id") or "").strip()
            lot_v, minor_v = row.get("lot"), row.get("lot_minor")
            if lot_v is not None and str(lot_v).strip().isdigit():
                lot_id = f"lot{int(lot_v)}.{int(minor_v) if (minor_v is not None and str(minor_v).strip().isdigit()) else 0}"
            else:
                ml = _LOT_RE.search(bid) or _LOT_RE.search(build_id)
                lot_id = f"lot{ml.group(1)}.{ml.group(2) if ml.group(2) is not None else '0'}" if ml else ""
            s_ep = cls._parse_ts_epoch(str(row.get("started_at") or "")) or cls._parse_ts_epoch(str(row.get("queued_at") or ""))
            e_ep = cls._parse_ts_epoch(str(row.get("ended_at") or ""))
            if s_ep is not None and e_ep is None and row.get("duration_s") is not None:
                try: e_ep = s_ep + max(0.0, float(row["duration_s"]))
                except (TypeError, ValueError) as exc: logger.debug("[TOOL-DEVEX-12] Ignoring invalid duration_s for batch %s: %s", bid, exc)
            if s_ep is None and (mts := _BATCH_TS_RE.search(bid)) is not None: s_ep = cls._parse_ts_epoch(mts.group(1))
            b_rec: Dict[str, Any] = {"batch_id": bid, "lot_id": lot_id, "build_id": build_id, "status": str(row.get("status") or ""), "commit_sha": str(row.get("commit_sha") or "").strip(), "started_at": str(row.get("started_at") or ""), "ended_at": str(row.get("ended_at") or ""), "start_epoch": s_ep, "end_epoch": e_ep, "batch_path": str(row.get("batch_path") or ""), "parent_batch_id": str(row.get("parent_batch_id") or ""), "report_path": ""}
            batches.append(b_rec)
            by_batch_id[bid] = b_rec
            if build_id: by_build_id[build_id] = b_rec
            if lot_id: by_lot_id[lot_id] = b_rec
            if s_ep is not None: windows.append((s_ep, e_ep, b_rec))

        by_report_run_id: Dict[str, List[Tuple[Dict[str, Any], str]]] = {}
        for scan_root in (batches_dir, batches_dir / "_archive"):
            if not scan_root.is_dir(): continue
            for rep_p in sorted(scan_root.glob("*/[0-9][0-9]__*/final_report.md")):
                b_name = rep_p.parent.parent.name
                rep_b = by_batch_id.get(b_name)
                if rep_b is None:
                    ml, mts = _LOT_RE.search(b_name), _BATCH_TS_RE.search(b_name)
                    rep_b = {"batch_id": b_name, "lot_id": f"lot{ml.group(1)}.{ml.group(2) if ml.group(2) is not None else '0'}" if ml else "", "build_id": "", "status": "ARCHIVED", "commit_sha": "", "started_at": mts.group(1) if mts else "", "ended_at": "", "start_epoch": cls._parse_ts_epoch(mts.group(1)) if mts else None, "end_epoch": None, "batch_path": rep_p.parent.parent.relative_to(root_dir).as_posix(), "parent_batch_id": "", "report_path": ""}
                rel_rep = rep_p.relative_to(root_dir).as_posix()
                if not rep_b.get("report_path"): rep_b["report_path"] = rel_rep
                try: rep_txt = rep_p.read_text(encoding="utf-8", errors="replace")
                except OSError: continue
                for rid in sorted(set(_RUN_ID_RE.findall(rep_txt))):
                    by_report_run_id.setdefault(rid, []).append((rep_b, rel_rep))
        return {"batches": batches, "by_batch_id": by_batch_id, "by_build_id": by_build_id, "by_lot_id": by_lot_id, "windows": windows, "by_report_run_id": by_report_run_id}

    @classmethod
    def resolve_run_batch_traceability(cls: Any, run_rec: Mapping[str, Any], batch_index: Mapping[str, Any]) -> Dict[str, str]:
        run_id = str(run_rec.get("run_id") or "").strip()
        raw_build, raw_lot = str(run_rec.get("build_id") or "").strip(), str(run_rec.get("lot_id") or "").strip()
        raw_batch, raw_git = str(run_rec.get("batch_id") or "").strip(), str(run_rec.get("git_commit") or "").strip()
        is_non_manual_batch = bool(raw_batch) and not raw_batch.lower().startswith("manual")
        by_batch, by_build, by_lot = batch_index.get("by_batch_id", {}), batch_index.get("by_build_id", {}), batch_index.get("by_lot_id", {})
        rep_cands: List[Tuple[Dict[str, Any], str]] = list(batch_index.get("by_report_run_id", {}).get(run_id, []))
        run_ep = cls._parse_ts_epoch(str(run_rec.get("ts_utc") or ""))
        if run_ep is None and (m_rts := _RUN_TS_RE.search(run_id)) is not None:
            run_ep = cls._parse_ts_epoch(m_rts.group(1))

        matched: Optional[Dict[str, Any]] = None
        source, rep_path = "unmapped", ""
        if is_non_manual_batch and raw_batch in by_batch: matched, source = by_batch[raw_batch], "native"
        elif raw_build and raw_build in by_build: matched, source = by_build[raw_build], ("native" if is_non_manual_batch else "pipeline_yaml")
        elif raw_lot and raw_lot.lower() != "manual" and raw_lot in by_lot: matched, source = by_lot[raw_lot], ("native" if is_non_manual_batch else "pipeline_yaml")
        elif is_non_manual_batch: source = "native"

        if matched is None and rep_cands and run_ep is not None:
            valid_rep: List[Tuple[float, float, Dict[str, Any], str]] = []
            for b_rec, r_p in rep_cands:
                s_ep, e_ep = b_rec.get("start_epoch"), b_rec.get("end_epoch")
                if s_ep is None or float(s_ep) - 120.0 > run_ep: continue
                if e_ep is not None and run_ep > float(e_ep) + 120.0: continue
                valid_rep.append(((float(e_ep) - float(s_ep)) if e_ep is not None else 1e12, float(s_ep), b_rec, r_p))
            if valid_rep:
                valid_rep.sort(key=lambda x: (x[0], x[1]))
                matched, rep_path, source = valid_rep[0][2], valid_rep[0][3], "batch_report"

        if matched is None and run_ep is not None:
            valid_win = [(float(e_ep) - float(s_ep), float(s_ep), b_rec) for s_ep, e_ep, b_rec in batch_index.get("windows", []) if e_ep is not None and float(s_ep) <= run_ep <= float(e_ep)]
            if valid_win:
                valid_win.sort(key=lambda x: (x[0], x[1]))
                matched, source = valid_win[0][2], "batch_window"

        if matched is not None and not rep_path:
            for b_rec, r_p in rep_cands:
                if b_rec.get("batch_id") == matched.get("batch_id"):
                    rep_path = r_p
                    break
        m_bid = str(matched.get("batch_id") or "") if matched is not None else ""
        m_build = str(matched.get("build_id") or "") if matched is not None else ""
        m_lot = str(matched.get("lot_id") or "") if matched is not None else ""
        m_git = str(matched.get("commit_sha") or "") if matched is not None else ""
        return {
            "build_id": raw_build or m_build, "lot_id": (raw_lot if (raw_lot and raw_lot.lower() != "manual") else m_lot) or raw_lot,
            "batch_id": (raw_batch if is_non_manual_batch else (m_bid or raw_batch)), "git_commit": raw_git or m_git,
            "traceability_source": source, "report_path": rep_path,
        }

    @classmethod
    def scan_runs_index(cls: Any, root_dir: Path, config: Mapping[str, Any], include_archive: bool = True) -> Dict[str, Any]:
        raw_out = Path(str(config["global.output_base_dir"]).strip().strip('"').strip("'"))
        runs_base = raw_out if raw_out.is_absolute() else (root_dir / raw_out)
        raw_met = Path(str(config["global.metrics_dir"]).strip().strip('"').strip("'"))
        metrics_dir = raw_met if raw_met.is_absolute() else (root_dir / raw_met)

        metrics_by_id: Dict[str, Dict[str, Any]] = {}
        if (rm_path := metrics_dir / "run_metrics.parquet").is_file():
            try: metrics_by_id = {str(mr["run_id"]).strip(): mr for mr in pq.read_table(rm_path.as_posix()).to_pylist() if mr.get("run_id")}
            except (OSError, pa.ArrowException, ValueError) as exc: logger.warning("[TOOL-DEVEX-12] Ignoring unreadable run_metrics.parquet %s: %s", rm_path.as_posix(), exc)

        batch_index = cls.load_batch_retro_index(root_dir)
        found: Dict[str, Tuple[str, Path, bool]] = {}
        if runs_base.is_dir():
            for dag_n, pfx in _DAG_PREFIXES:
                scan_dirs: List[Tuple[Path, bool]] = [(runs_base / dag_n, False), (runs_base, False)] + ([(runs_base / dag_n / "_archive", True), (runs_base / "_archive", True)] if include_archive else [])
                for sdir, is_arch in scan_dirs:
                    if not sdir.is_dir(): continue
                    for cand in sorted(sdir.iterdir()):
                        if cand.is_dir() and cand.name.startswith(pfx) and cand.name not in found:
                            found[cand.name] = (dag_n, cand, is_arch)

        runs: List[Dict[str, Any]] = []
        by_dag: Dict[str, int] = {"iso": 0, "infra": 0, "overture": 0}
        by_src: Dict[str, int] = {}
        for run_id, (dag_n, rdir, is_arch) in found.items():
            lin_doc: Dict[str, Any] = {}
            if (lin_p := rdir / "lineage_manifest.json").is_file():
                try:
                    ld = json.loads(lin_p.read_text(encoding="utf-8"))
                    if isinstance(ld, dict): lin_doc = ld
                except (OSError, ValueError) as exc: logger.debug("[TOOL-DEVEX-12] Ignoring unreadable lineage_manifest.json %s: %s", lin_p.as_posix(), exc)
            tr, mr = extract_capsule_traceability_fields(rdir, manifest=lin_doc if lin_doc else None), metrics_by_id.get(run_id, {})
            hashes = {k: str(lin_doc.get(k) or mr.get(k) or "").strip().lower() for k in CANONICAL_9_HASH_KEYS}
            m_ts = _RUN_TS_RE.search(run_id)
            ts_utc = str(mr.get("ts_utc") or lin_doc.get("created_at_utc") or (m_ts.group(1) if m_ts else "")).strip()
            ov_rel, ov_ds = str(lin_doc.get("overture_release") or mr.get("overture_release") or "").strip(), str(lin_doc.get("overture_dataset") or mr.get("dataset") or "").strip()
            if dag_n == "overture" and (not ov_rel or not ov_ds) and (m_ov := _OV_RUN_META_RE.match(run_id)) is not None:
                ov_rel, ov_ds = ov_rel or m_ov.group(1), ov_ds or m_ov.group(2)
            raw_toi, raw_tiles = str(lin_doc.get("active_toi") or mr.get("active_toi") or "").strip(), (int(mr["res6_tiles_count"]) if mr.get("res6_tiles_count") is not None else len(lin_doc.get("res6_scope") or []))
            eff_toi, eff_tiles = (ov_ds or raw_toi, CORRIDOR_FULL_TILES if ov_ds == CORRIDOR_DATASET else (raw_tiles if (ov_ds and raw_toi == ov_ds) else 0)) if dag_n == "overture" else (raw_toi, raw_tiles)
            rec: Dict[str, Any] = {
                "run_id": run_id, "dag_name": dag_n, "is_archived": is_arch, "run_rel_path": rdir.relative_to(root_dir).as_posix() if rdir.is_relative_to(root_dir) else rdir.as_posix(),
                "has_lineage_manifest": bool(lin_doc), "lineage_keys_count": len(lin_doc), "ts_utc": ts_utc, "overture_release": ov_rel,
                "overture_dataset": ov_ds, "active_toi": eff_toi,
                "profile": str(lin_doc.get("profile") or mr.get("profile_id") or "").strip(), "drop_date": str(lin_doc.get("drop_date") or mr.get("drop_date") or "").strip(),
                "osm_bundle_id": str(lin_doc.get("osm_bundle_id") or "").strip(), "res6_scope": sorted({str(t).strip().lower() for t in (lin_doc.get("res6_scope") or []) if str(t).strip()}),
                "hashes": hashes, "status": str(mr.get("status") or "UNKNOWN"), "wall_duration_s": float(mr["wall_duration_s"]) if mr.get("wall_duration_s") is not None else None,
                "max_rss_mb": float(mr["max_rss_mb"]) if mr.get("max_rss_mb") is not None else None, "valhalla_max_rss_mb": float(mr["valhalla_max_rss_mb"]) if mr.get("valhalla_max_rss_mb") is not None else None,
                "disk_output_mb": float(mr["disk_output_mb"]) if mr.get("disk_output_mb") is not None else None, "res6_tiles_count": eff_tiles,
                "res12_cells_count": int(mr["res12_cells_count"]) if mr.get("res12_cells_count") is not None else None, "build_id": tr["build_id"] or str(mr.get("build_id") or "").strip(),
                "lot_id": tr["lot_id"] or str(mr.get("lot_id") or "").strip(), "batch_id": tr["batch_id"] or str(mr.get("batch_id") or "").strip(), "git_commit": tr["git_commit"] or str(mr.get("git_commit") or "").strip(),
            }
            rec.update(cls.resolve_run_batch_traceability(rec, batch_index))
            runs.append(rec)
            by_dag[dag_n] = by_dag.get(dag_n, 0) + 1
            by_src[rec["traceability_source"]] = by_src.get(rec["traceability_source"], 0) + 1

        runs.sort(key=lambda r: (str(r["ts_utc"]), str(r["run_id"])), reverse=True)
        arch_c = sum(1 for r in runs if r["is_archived"])
        return {"runs": runs, "counts": {"total": len(runs), "active": len(runs) - arch_c, "archived": arch_c, "by_dag": by_dag, "by_traceability_source": by_src}, "batches": batch_index["batches"]}
