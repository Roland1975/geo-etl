# tools/mixins/datalake_cockpit/mixin_cockpit_e2e_indexer.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

logger = logging.getLogger(__name__)
CORRIDOR_DATASET = "benelux_border_corridor"
CORRIDOR_FULL_TILES = 2682
GAP_MIN_DELTA_PCT = 5.0


class CockpitE2eIndexerMixin:
    """[TOOL-DEVEX-12] Read-only E2E Crescendo timeline indexer for benelux_border_corridor (zero pq.read_metadata)."""

    @classmethod
    def load_e2e_metrics_sources(cls: Any, root_dir: Path, config: Mapping[str, Any]) -> Dict[str, Any]:
        raw_met = str(config["global.metrics_dir"]).strip().strip('"').strip("'")
        if not raw_met:
            raise ValueError("[GLOBAL-ARC-25] [TOOL-DEVEX-12] Empty 'global.metrics_dir' in config.")
        met_p = Path(raw_met)
        metrics_dir = met_p if met_p.is_absolute() else (root_dir / met_p)
        loaded: Dict[str, Tuple[str, List[Dict[str, Any]]]] = {}
        for key, fname in (("run_metrics", "run_metrics.parquet"), ("crescendo", "crescendo_matrix.parquet")):
            fpath = metrics_dir / fname
            if not fpath.is_file():
                loaded[key] = ("MISSING", [])
                continue
            try:
                loaded[key] = ("OK", pq.read_table(fpath.as_posix()).to_pylist())
            except (OSError, pa.ArrowException, ValueError) as exc:
                logger.warning("[TOOL-DEVEX-12] Ignoring unreadable %s %s: %s", fname, fpath.as_posix(), exc)
                loaded[key] = ("CORRUPT", [])
        rel_dir = metrics_dir.relative_to(root_dir).as_posix() if metrics_dir.is_relative_to(root_dir) else metrics_dir.as_posix()
        return {"metrics_dir": rel_dir, "run_metrics_status": loaded["run_metrics"][0], "run_metrics_rows": loaded["run_metrics"][1], "crescendo_status": loaded["crescendo"][0], "crescendo_rows": loaded["crescendo"][1]}

    @staticmethod
    def _compute_coverage_gaps(milestones: Sequence[Mapping[str, Any]], total_tiles: int = CORRIDOR_FULL_TILES, min_delta_pct: float = GAP_MIN_DELTA_PCT) -> List[Dict[str, Any]]:
        if total_tiles <= 0:
            return []
        by_tiles: Dict[int, str] = {}
        for rec in milestones:
            if str(rec.get("status") or "").strip().upper() != "SUCCESS":
                continue
            tiles = int(rec.get("res6_tiles_count") or 0)
            if tiles <= 0:
                continue
            toi = str(rec.get("active_toi") or "").strip()
            if tiles not in by_tiles or (not by_tiles[tiles] and toi):
                by_tiles[tiles] = toi
        ordered = sorted(by_tiles.items(), key=lambda x: x[0])
        gaps: List[Dict[str, Any]] = []
        for idx in range(1, len(ordered)):
            prev_t, prev_toi = ordered[idx - 1]
            curr_t, curr_toi = ordered[idx]
            prev_pct = round(min(100.0, (float(prev_t) / float(total_tiles)) * 100.0), 2)
            curr_pct = round(min(100.0, (float(curr_t) / float(total_tiles)) * 100.0), 2)
            delta_pct = round(curr_pct - prev_pct, 2)
            if delta_pct >= min_delta_pct:
                gaps.append({"from_tiles": prev_t, "to_tiles": curr_t, "from_pct": prev_pct, "to_pct": curr_pct, "delta_tiles": curr_t - prev_t, "delta_pct": delta_pct, "from_toi": prev_toi, "to_toi": curr_toi, "kind": "internal"})
        if ordered:
            max_t, max_toi = ordered[-1]
            max_pct = round(min(100.0, (float(max_t) / float(total_tiles)) * 100.0), 2)
            rem_pct = round(100.0 - max_pct, 2)
            if max_t < total_tiles and rem_pct >= min_delta_pct:
                gaps.append({"from_tiles": max_t, "to_tiles": total_tiles, "from_pct": max_pct, "to_pct": 100.0, "delta_tiles": total_tiles - max_t, "delta_pct": rem_pct, "from_toi": max_toi, "to_toi": "benelux_fr_de", "kind": "trailing"})
        return gaps

    @staticmethod
    def _normalize_and_merge_corridor_runs(disk_runs: Sequence[Mapping[str, Any]], rm_rows: Sequence[Mapping[str, Any]], crescendo_by_run: Mapping[str, List[str]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        disk_by_id = {str(r.get("run_id") or "").strip(): r for r in disk_runs if str(r.get("run_id") or "").strip()}
        rm_by_id = {str(r.get("run_id") or "").strip(): r for r in rm_rows if str(r.get("run_id") or "").strip()}
        merged: List[Dict[str, Any]] = []
        excluded, on_disk_c, metrics_only_c = 0, 0, 0
        for run_id in sorted(set(disk_by_id.keys()) | set(rm_by_id.keys())):
            dr, mr = disk_by_id.get(run_id), rm_by_id.get(run_id)
            dataset = str((dr.get("overture_dataset") if dr else "") or (mr.get("dataset") if mr else "") or "").strip()
            if dataset != CORRIDOR_DATASET:
                excluded += 1
                continue
            on_disk = dr is not None
            on_disk_c += 1 if on_disk else 0
            metrics_only_c += 0 if on_disk else 1
            dag_n = str((dr.get("dag_name") if dr else "") or (mr.get("dag_name") if mr else "") or "").strip().lower()
            if not dag_n:
                dag_n = "overture" if run_id.startswith("OVERTURE_") else ("infra" if run_id.startswith("INFRA_") else "iso")
            st = str((mr.get("status") if (mr and mr.get("status")) else "") or (dr.get("status") if dr else "") or "UNKNOWN").strip().upper()
            t_raw = mr.get("res6_tiles_count") if (mr and mr.get("res6_tiles_count") is not None) else (dr.get("res6_tiles_count") if dr else None)
            tiles = CORRIDOR_FULL_TILES if dag_n == "overture" else (int(t_raw) if t_raw is not None else 0)
            c_raw = mr.get("res6_tiles_computed") if mr else None
            tiles_comp: Optional[int] = int(c_raw) if c_raw is not None else None
            cov_pct = (100.0 if st == "SUCCESS" else 0.0) if dag_n == "overture" else (round(min(100.0, (float(tiles) / float(CORRIDOR_FULL_TILES)) * 100.0), 2) if tiles > 0 else 0.0)
            wd_raw = dr.get("wall_duration_s") if (dr and dr.get("wall_duration_s") is not None) else (mr.get("wall_duration_s") if mr else None)
            rss_raw = dr.get("max_rss_mb") if (dr and dr.get("max_rss_mb") is not None) else (mr.get("max_rss_mb") if mr else None)
            vrss_raw = dr.get("valhalla_max_rss_mb") if (dr and dr.get("valhalla_max_rss_mb") is not None) else (mr.get("valhalla_max_rss_mb") if mr else None)
            dsk_raw = dr.get("disk_output_mb") if (dr and dr.get("disk_output_mb") is not None) else (mr.get("disk_output_mb") if mr else None)
            r12_raw = dr.get("res12_cells_count") if (dr and dr.get("res12_cells_count") is not None) else (mr.get("res12_cells_count") if mr else None)
            merged.append({
                "run_id": run_id, "dag_name": dag_n, "dataset": dataset, "status": st,
                "ts_utc": str((mr.get("ts_utc") if mr else "") or (dr.get("ts_utc") if dr else "") or "").strip(),
                "overture_release": str((dr.get("overture_release") if dr else "") or (mr.get("overture_release") if mr else "") or "").strip(),
                "drop_date": str((dr.get("drop_date") if dr else "") or (mr.get("drop_date") if mr else "") or "").strip(),
                "profile_id": str((dr.get("profile") if dr else "") or (mr.get("profile_id") if mr else "") or "").strip(),
                "active_toi": dataset if dag_n == "overture" else str((dr.get("active_toi") if dr else "") or (mr.get("active_toi") if mr else "") or "").strip(),
                "res6_tiles_count": tiles, "res6_tiles_computed": tiles_comp, "coverage_pct": cov_pct,
                "on_disk": on_disk, "storage_mode": "ON_DISK" if on_disk else "METRICS_ONLY",
                "run_rel_path": str(dr.get("run_rel_path") or "") if dr else "", "coherence_status": str(dr.get("coherence_status") or "UNKNOWN") if dr else "METRICS_ONLY",
                "is_archived": bool(dr.get("is_archived", False)) if dr else False, "crescendo_cells": list(crescendo_by_run.get(run_id, [])),
                "build_id": str((dr.get("build_id") if dr else "") or (mr.get("build_id") if mr else "") or "").strip(), "lot_id": str((dr.get("lot_id") if dr else "") or (mr.get("lot_id") if mr else "") or "").strip(),
                "batch_id": str((dr.get("batch_id") if dr else "") or (mr.get("batch_id") if mr else "") or "").strip(), "git_commit": str((dr.get("git_commit") if dr else "") or (mr.get("git_commit") if mr else "") or "").strip(),
                "report_path": str(dr.get("report_path") or "") if dr else "", "wall_duration_s": float(wd_raw) if wd_raw is not None else None,
                "max_rss_mb": float(rss_raw) if rss_raw is not None else None, "valhalla_max_rss_mb": float(vrss_raw) if vrss_raw is not None else None,
                "disk_output_mb": float(dsk_raw) if dsk_raw is not None else None, "res12_cells_count": int(r12_raw) if r12_raw is not None else None,
            })
        merged.sort(key=lambda r: (str(r["ts_utc"]), str(r["run_id"])))
        return merged, {"excluded_non_corridor": excluded, "on_disk": on_disk_c, "metrics_only": metrics_only_c}

    @classmethod
    def build_e2e_crescendo_timeline(cls: Any, root_dir: Path, config: Mapping[str, Any], overture_store: Mapping[str, Any], infra_store: Mapping[str, Any], disk_runs: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        src = cls.load_e2e_metrics_sources(root_dir, config)
        rm_by_id = {str(r.get("run_id") or "").strip(): r for r in src["run_metrics_rows"] if str(r.get("run_id") or "").strip()}
        disk_by_id = {str(r.get("run_id") or "").strip(): r for r in disk_runs if str(r.get("run_id") or "").strip()}
        cresc_by_run: Dict[str, List[str]] = {}
        cresc_cells: List[Dict[str, Any]] = []
        cresc_done, cresc_todo, cresc_excl = 0, 0, 0
        for crow in src["crescendo_rows"]:
            cid, cst, crid = str(crow.get("cell_id") or "").strip(), str(crow.get("status") or "").strip().upper(), str(crow.get("run_id") or "").strip()
            if cst == "DONE" and crid:
                ds_lk = str((rm_by_id.get(crid) or {}).get("dataset") or (disk_by_id.get(crid) or {}).get("overture_dataset") or "").strip()
                if not ((ds_lk == CORRIDOR_DATASET) if ds_lk else (CORRIDOR_DATASET in crid)):
                    cresc_excl += 1
                    continue
                cresc_done += 1
                cresc_by_run.setdefault(crid, []).append(cid)
            else:
                cresc_todo += 1
            cresc_cells.append({"cell_id": cid, "palier": str(crow.get("palier") or ""), "axe": str(crow.get("axe") or ""), "title": str(crow.get("title") or ""), "status": cst, "run_id": crid, "active_toi": str(crow.get("active_toi") or ""), "overture_release": str(crow.get("overture_release") or ""), "drop_date": str(crow.get("drop_date") or ""), "res6_tiles_count": int(crow["res6_tiles_count"]) if crow.get("res6_tiles_count") is not None else 0})
        cresc_by_run = {k: sorted(set(v)) for k, v in cresc_by_run.items()}
        corridor_runs, mstats = cls._normalize_and_merge_corridor_runs(disk_runs, src["run_metrics_rows"], cresc_by_run)
        by_dag: Dict[str, int] = {"overture": 0, "infra": 0, "iso": 0}
        buckets: Dict[Tuple[str, str, str], Dict[str, List[Dict[str, Any]]]] = {}
        ov_all_by_rel: Dict[str, List[Dict[str, Any]]] = {}
        ov_orphan_by_rel: Dict[str, List[Dict[str, Any]]] = {}
        for r in corridor_runs:
            dn, rel, dd, prof = str(r["dag_name"]), str(r["overture_release"]), str(r["drop_date"]), str(r["profile_id"])
            by_dag[dn] = by_dag.get(dn, 0) + 1
            if dn == "overture":
                ov_all_by_rel.setdefault(rel, []).append(r)
                if not dd or not prof:
                    ov_orphan_by_rel.setdefault(rel, []).append(r)
                    continue
            buckets.setdefault((rel, dd, prof), {"overture": [], "infra": [], "iso": []})[dn].append(r)
        rel_down = {k[0] for k, g in buckets.items() if g["infra"] or g["iso"]}
        for dk in [k for k, g in buckets.items() if not g["infra"] and not g["iso"] and k[0] in rel_down]:
            ghost_ov = buckets.pop(dk)["overture"]
            for tg in (g for k, g in buckets.items() if k[0] == dk[0] and g["overture"]):
                tg["overture"].extend(o for o in ghost_ov if o["run_id"] not in {x["run_id"] for x in tg["overture"]})
        for rel, orphans in ov_orphan_by_rel.items():
            matched_keys = [k for k in buckets if k[0] == rel]
            for dk in matched_keys:
                buckets[dk]["overture"].extend(o for o in orphans if o["run_id"] not in {x["run_id"] for x in buckets[dk]["overture"]})
            if not matched_keys:
                for o in orphans:
                    buckets.setdefault((rel, str(o["drop_date"]), str(o["profile_id"])), {"overture": [], "infra": [], "iso": []})["overture"].append(o)
        act_rel, act_dd, act_prof = str(overture_store.get("active_release") or "").strip(), str(infra_store.get("drop_date") or "").strip(), str(infra_store.get("active_gtfs_profile") or "").strip()
        drops: List[Dict[str, Any]] = []
        for (rel, dd, prof), grp_d in buckets.items():
            ov_runs, ov_shared = (list(ov_all_by_rel[rel]), True) if (not grp_d["overture"] and rel in ov_all_by_rel) else (list(grp_d["overture"]), False)
            ov_runs.sort(key=lambda x: (str(x["ts_utc"]), str(x["run_id"])))
            inf_runs = sorted(grp_d["infra"], key=lambda x: (str(x["ts_utc"]), str(x["run_id"])))
            iso_runs = sorted(grp_d["iso"], key=lambda x: (str(x["ts_utc"]), str(x["run_id"])))
            is_act = bool(act_rel and act_prof and rel == act_rel and dd == act_dd and prof == act_prof)
            high_water, inf_traj = 0, []
            for ir in inf_runs:
                t_c, comp_c, st_i = int(ir["res6_tiles_count"]), ir["res6_tiles_computed"], str(ir["status"])
                is_warm = ((comp_c == 0) or (high_water > 0 and t_c <= high_water)) if st_i == "SUCCESS" else False
                if st_i == "SUCCESS":
                    high_water = max(high_water, t_c)
                inf_traj.append({**ir, "is_warm_cache": is_warm, "cumulative_tiles": high_water, "cumulative_pct": round(min(100.0, (float(high_water) / float(CORRIDOR_FULL_TILES)) * 100.0), 2) if high_water > 0 else 0.0})
            inf_hw = max(high_water, int(infra_store.get("compiled_tiles_count") or 0)) if is_act else high_water
            iso_groups: Dict[Tuple[str, int, str], List[Dict[str, Any]]] = {}
            for isr in iso_runs:
                iso_groups.setdefault((str(isr["active_toi"]), int(isr["res6_tiles_count"]), str(isr["status"])), []).append(isr)
            iso_miles: List[Dict[str, Any]] = []
            for ig in iso_groups.values():
                rep = max(ig, key=lambda x: (str(x["ts_utc"]), 1 if x["on_disk"] else 0, str(x["run_id"])))
                od_list = [x for x in ig if x["on_disk"]]
                latest_od = max(od_list, key=lambda x: (str(x["ts_utc"]), str(x["run_id"])))["run_id"] if od_list else ""
                iso_miles.append({**rep, "repeat_count": len(ig), "on_disk_count": len(od_list), "metrics_only_count": len(ig) - len(od_list), "latest_on_disk_run_id": latest_od, "crescendo_cells": sorted({c for x in ig for c in x["crescendo_cells"]})})
            iso_miles.sort(key=lambda m: (int(m["res6_tiles_count"]), 0 if m["status"] == "SUCCESS" else 1, str(m["active_toi"])))
            iso_max = max((int(m["res6_tiles_count"]) for m in iso_miles if m["status"] == "SUCCESS"), default=0)
            drop_runs = sorted([*ov_runs, *inf_runs, *iso_runs], key=lambda x: (str(x["ts_utc"]), str(x["run_id"])))
            drops.append({
                "drop_key": f"{rel} | {dd or '-'} | {prof or '-'}", "overture_release": rel, "drop_date": dd, "profile_id": prof,
                "is_active": is_act, "latest_ts_utc": max((str(x["ts_utc"]) for x in drop_runs), default=""),
                "overture_attached_by_release": ov_shared, "overture_runs": ov_runs, "infra_trajectory": inf_traj, "iso_milestones": iso_miles, "runs": drop_runs,
                "gaps": cls._compute_coverage_gaps(iso_miles, CORRIDOR_FULL_TILES, GAP_MIN_DELTA_PCT), "infra_gaps": cls._compute_coverage_gaps(inf_traj, CORRIDOR_FULL_TILES, GAP_MIN_DELTA_PCT),
                "infra_high_water_tiles": inf_hw, "infra_coverage_pct": round(min(100.0, (float(inf_hw) / float(CORRIDOR_FULL_TILES)) * 100.0), 2) if inf_hw > 0 else 0.0,
                "iso_max_tiles": iso_max, "iso_coverage_pct": round(min(100.0, (float(iso_max) / float(CORRIDOR_FULL_TILES)) * 100.0), 2) if iso_max > 0 else 0.0,
                "counts": {"total": len(drop_runs), "overture": len(ov_runs), "infra": len(inf_runs), "iso": len(iso_runs), "iso_milestones": len(iso_miles), "on_disk": sum(1 for x in drop_runs if x["on_disk"]), "metrics_only": sum(1 for x in drop_runs if not x["on_disk"])},
            })
        drops.sort(key=lambda d: (1 if d["is_active"] else 0, str(d["latest_ts_utc"]), str(d["overture_release"]), str(d["drop_date"]), str(d["profile_id"])), reverse=True)
        act_d = next((d for d in drops if d["is_active"]), None)
        return {
            "dataset": CORRIDOR_DATASET, "full_tiles": CORRIDOR_FULL_TILES, "gap_min_delta_pct": GAP_MIN_DELTA_PCT,
            "sources": {"metrics_dir": src["metrics_dir"], "run_metrics_status": src["run_metrics_status"], "crescendo_status": src["crescendo_status"]},
            "summary": {"drops_count": len(drops), "corridor_runs_total": len(corridor_runs), "corridor_runs_on_disk": mstats["on_disk"], "corridor_runs_metrics_only": mstats["metrics_only"], "corridor_runs_by_dag": by_dag, "excluded_non_corridor_runs": mstats["excluded_non_corridor"], "crescendo_done_corridor": cresc_done, "crescendo_todo": cresc_todo, "crescendo_excluded_non_corridor": cresc_excl, "active_drop_key": act_d["drop_key"] if act_d else "", "active_infra_high_water_tiles": act_d["infra_high_water_tiles"] if act_d else 0, "active_iso_max_tiles": act_d["iso_max_tiles"] if act_d else 0, "active_gaps_count": len(act_d["gaps"]) if act_d else 0},
            "crescendo_cells": cresc_cells, "drops": drops,
        }
