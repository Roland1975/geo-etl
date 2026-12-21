# tools/mixins/datalake_cockpit/mixin_cockpit_e2e_ingestion.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from tools.mixins.datalake_cockpit.mixin_cockpit_e2e_baseline import CockpitE2eBaselineMixin

logger = logging.getLogger(__name__)

_CANONICAL_STAGE_ORDER: Dict[str, Tuple[Tuple[int, str], ...]] = {
    "overture": (
        (0, "overture_fetch_raw"), (10, "overture_validate_contracts"), (20, "overture_diff_and_audit"),
        (30, "overture_build_division_store"), (40, "overture_profile_territory_rules"), (48, "overture_build_road_network"),
        (50, "overture_build_morphology_store"), (58, "overture_build_habitable_origins"), (60, "overture_build_routing_targets"),
    ),
    "infra": (
        (0, "infra_audit_drop"), (5, "infra_prep_gtfs"), (10, "infra_build_transit_baseline"),
        (20, "infra_build_valhalla_graph"), (30, "infra_swap_and_healthcheck"), (40, "infra_build_isochrones_res9"),
        (45, "infra_build_transit_isochrones"), (50, "infra_build_routing_pillars"), (55, "infra_build_transit_probes"),
    ),
    "iso": (
        (15, "enrich_gtfs_layer_res12"), (21, "build_daas_index_res12"), (25, "build_pyramid_poles_nms"),
        (31, "prep_targets_0d_point"), (37, "backprop_tt_edges_res12"), (38, "compute_tt_matrix_res12"),
        (52, "build_wide_feature_table_res12"),
    ),
}
_DAG_ORDER_CFG_KEYS: Tuple[Tuple[str, str], ...] = (
    ("overture", "overture_dag.execution_order"), ("infra", "infra_dag.execution_order"), ("iso", "dag.execution_order"),
)


class CockpitE2eIngestionMixin:
    """[TOOL-DEVEX-12] O(1) stage_metrics.parquet ingestion for 100% E2E OVERTURE->INFRA->ISO stage breakdown."""

    @classmethod
    def load_stage_metrics_by_run(cls: Any, root_dir: Path, config: Mapping[str, Any]) -> Dict[str, Any]:
        raw_met = str(config["global.metrics_dir"]).strip().strip('"').strip("'")
        if not raw_met:
            raise ValueError("[GLOBAL-ARC-25] [TOOL-DEVEX-12] Empty 'global.metrics_dir' in config.")
        met_p = Path(raw_met)
        metrics_dir = met_p if met_p.is_absolute() else (root_dir / met_p)
        fpath = metrics_dir / "stage_metrics.parquet"
        by_run: Dict[str, Dict[str, Dict[str, Any]]] = {}
        if not fpath.is_file():
            return {"status": "MISSING", "by_run": by_run, "rows_count": 0}
        try:
            rows = pq.read_table(fpath.as_posix()).to_pylist()
        except (OSError, pa.ArrowException, ValueError) as exc:
            logger.warning("[TOOL-DEVEX-12] Ignoring unreadable stage_metrics.parquet %s: %s", fpath.as_posix(), exc)
            return {"status": "CORRUPT", "by_run": by_run, "rows_count": 0}
        for row in rows:
            rid = str(row.get("run_id") or "").strip()
            sid = str(row.get("stage_id") or "").strip()
            if rid and sid:
                by_run.setdefault(rid, {})[sid] = row
        return {"status": "OK", "by_run": by_run, "rows_count": len(rows)}

    @classmethod
    def resolve_canonical_stage_order(cls: Any, config: Mapping[str, Any]) -> Dict[str, List[Tuple[int, str]]]:
        order_map: Dict[str, List[Tuple[int, str]]] = {}
        for dag_n, cfg_key in _DAG_ORDER_CFG_KEYS:
            raw: Any = config[cfg_key] if cfg_key in config else None
            if isinstance(raw, str) and raw.strip():
                try:
                    raw = json.loads(raw)
                except ValueError:
                    raw = None
            parsed: List[Tuple[int, str]] = []
            if isinstance(raw, (list, tuple)):
                for item in raw:
                    if not isinstance(item, Mapping):
                        continue
                    sid = str(item.get("id") or "").strip()
                    if not sid:
                        continue
                    try:
                        s_idx = int(item.get("idx", 999))
                    except (TypeError, ValueError):
                        s_idx = 999
                    parsed.append((s_idx, sid))
            if parsed:
                parsed.sort(key=lambda pair: (pair[0], pair[1]))
                order_map[dag_n] = parsed
            else:
                order_map[dag_n] = list(_CANONICAL_STAGE_ORDER[dag_n])
        return order_map

    @classmethod
    def attach_e2e_ingestion_to_timeline(
        cls: Any, root_dir: Path, config: Mapping[str, Any], e2e_timeline: Dict[str, Any]
    ) -> Dict[str, Any]:
        sm_src = cls.load_stage_metrics_by_run(root_dir, config)
        stage_order = cls.resolve_canonical_stage_order(config)
        priors = CockpitE2eBaselineMixin.resolve_cockpit_cold_priors(config)
        sources = e2e_timeline.setdefault("sources", {})
        sources["stage_metrics_status"] = sm_src["status"]
        by_run: Mapping[str, Mapping[str, Dict[str, Any]]] = sm_src["by_run"]

        for drop in (e2e_timeline.get("drops") or []):
            drop_runs = list(drop.get("runs") or [])
            if not drop_runs:
                drop_runs = [*list(drop.get("overture_runs") or []), *list(drop.get("infra_trajectory") or []), *list(drop.get("iso_milestones") or [])]
            runs_by_dag: Dict[str, List[Mapping[str, Any]]] = {"overture": [], "infra": [], "iso": []}
            for rec in drop_runs:
                dn = str(rec.get("dag_name") or "").strip().lower()
                if dn in runs_by_dag and str(rec.get("status") or "").strip().upper() == "SUCCESS":
                    runs_by_dag[dn].append(rec)

            stages: List[Dict[str, Any]] = []
            stage_raw_durs: List[float] = []
            dag_raw_durs: Dict[str, float] = {"overture": 0.0, "infra": 0.0, "iso": 0.0}
            dag_counts: Dict[str, int] = {"overture": 0, "infra": 0, "iso": 0}

            for dag_n in ("overture", "infra", "iso"):
                best_by_sid: Dict[str, Tuple[Tuple[int, int, str, str], Mapping[str, Any], Dict[str, Any]]] = {}
                for run_rec in runs_by_dag[dag_n]:
                    rid = str(run_rec.get("run_id") or "").strip()
                    if not rid or rid not in by_run:
                        continue
                    ts = str(run_rec.get("ts_utc") or "")
                    tiles = int(run_rec.get("res6_tiles_count") or 0)
                    c_raw = run_rec.get("res6_tiles_computed")
                    comp_val = int(c_raw) if c_raw is not None else -1
                    if dag_n == "overture":
                        sel_key = (0, 0, ts, rid)
                    elif dag_n == "infra":
                        sel_key = (tiles, comp_val, ts, rid)
                    else:
                        sel_key = (tiles, 0, ts, rid)
                    for sid, sm_row in by_run[rid].items():
                        prev = best_by_sid.get(sid)
                        if prev is None or sel_key > prev[0]:
                            best_by_sid[sid] = (sel_key, run_rec, sm_row)

                canon_list = stage_order[dag_n]
                canon_ids = {sid for _, sid in canon_list}
                ordered_pairs: List[Tuple[int, str]] = [(idx, sid) for idx, sid in canon_list if sid in best_by_sid]
                ordered_pairs.extend((999, sid) for sid in sorted(best_by_sid.keys()) if sid not in canon_ids)

                for s_idx, sid in ordered_pairs:
                    _, run_rec, sm_row = best_by_sid[sid]
                    wall_raw = max(0.0, float(sm_row["wall_duration_s"])) if sm_row.get("wall_duration_s") is not None else 0.0
                    tiles = int(run_rec.get("res6_tiles_count") or 0)
                    c_raw = run_rec.get("res6_tiles_computed")
                    tiles_comp: Optional[int] = int(c_raw) if c_raw is not None else None
                    tpm = round((float(tiles) * 60.0) / wall_raw, 2) if (tiles > 0 and wall_raw > 0.0) else None
                    if dag_n == "infra":
                        if tiles_comp == 0:
                            cache_st = "WARM"
                        elif tiles_comp is not None and tiles > 0 and tiles_comp >= float(tiles) * 0.5:
                            cache_st = "COLD"
                        elif tiles_comp is not None and 0 < tiles_comp < float(tiles) * 0.5:
                            cache_st = "DELTA"
                        else:
                            cache_st = "COMPUTE"
                    else:
                        cache_st = "COMPUTE"
                    stages.append({
                        "dag_name": dag_n, "stage_idx": s_idx, "stage_id": sid,
                        "cost_bucket": str(sm_row.get("cost_bucket") or "").strip(),
                        "source_run_id": str(run_rec.get("run_id") or "").strip(),
                        "on_disk": bool(run_rec.get("on_disk", False)),
                        "wall_duration_s": round(wall_raw, 2), "duration_pct": 0.0,
                        "max_rss_mb": float(sm_row["max_rss_mb"]) if sm_row.get("max_rss_mb") is not None else None,
                        "valhalla_max_rss_mb": float(sm_row["valhalla_max_rss_mb"]) if sm_row.get("valhalla_max_rss_mb") is not None else None,
                        "temp_spill_mb": float(sm_row["temp_spill_mb"]) if sm_row.get("temp_spill_mb") is not None else None,
                        "duckdb_spill_mb": float(sm_row["duckdb_spill_mb"]) if sm_row.get("duckdb_spill_mb") is not None else None,
                        "app_chunks_mb": float(sm_row["app_chunks_mb"]) if sm_row.get("app_chunks_mb") is not None else None,
                        "output_rows": int(sm_row["output_rows"]) if sm_row.get("output_rows") is not None else None,
                        "output_size_mb": float(sm_row["output_size_mb"]) if sm_row.get("output_size_mb") is not None else None,
                        "res6_tiles_count": tiles, "res6_tiles_computed": tiles_comp,
                        "tiles_per_min": tpm, "cache_status": cache_st,
                    })
                    stage_raw_durs.append(wall_raw)
                    dag_raw_durs[dag_n] += wall_raw
                    dag_counts[dag_n] += 1

            total_raw = sum(stage_raw_durs)
            by_dag: Dict[str, Dict[str, Any]] = {
                d: {"stages_count": dag_counts[d], "duration_s": round(dag_raw_durs[d], 2), "duration_pct": 0.0}
                for d in ("overture", "infra", "iso")
            }
            if total_raw > 0.0 and stages:
                st_pcts = [round((d / total_raw) * 100.0, 2) for d in stage_raw_durs]
                dom_st = max(range(len(stage_raw_durs)), key=lambda i: stage_raw_durs[i])
                st_pcts[dom_st] = round(st_pcts[dom_st] + round(100.0 - sum(st_pcts), 2), 2)
                for idx_s, pct_v in enumerate(st_pcts):
                    stages[idx_s]["duration_pct"] = pct_v
                dag_pcts = {d: round((dag_raw_durs[d] / total_raw) * 100.0, 1) for d in ("overture", "infra", "iso")}
                dom_d = max(("overture", "infra", "iso"), key=lambda d: dag_raw_durs[d])
                dag_pcts[dom_d] = round(dag_pcts[dom_d] + round(100.0 - sum(dag_pcts.values()), 1), 1)
                for d in ("overture", "infra", "iso"):
                    by_dag[d]["duration_pct"] = dag_pcts[d]

            ing_status = "OK" if stages else (sm_src["status"] if sm_src["status"] in ("MISSING", "CORRUPT") else "EMPTY")
            drop["e2e_ingestion"] = {
                "status": ing_status, "total_duration_s": round(total_raw, 2),
                "stages_count": len(stages), "by_dag": by_dag, "stages": stages,
            }
            CockpitE2eBaselineMixin.backfill_drop_ingestion_forecast(drop, stage_order, priors)
        return CockpitE2eBaselineMixin.classify_e2e_baselines_and_milestones(e2e_timeline, by_run, stage_order, priors)
