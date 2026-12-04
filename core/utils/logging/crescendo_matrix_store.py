# core/utils/logging/crescendo_matrix_store.py

from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator

CRESCENDO_PALIERS: Tuple[str, ...] = ("P1", "P2", "P3")
CRESCENDO_AXES: Tuple[str, ...] = ("A1", "A2", "A3", "A4")
VALID_CELL_STATUSES: Tuple[str, ...] = ("DONE", "TODO")
_P2_TOIS = frozenset({
    "antwerp_port", "zeebrugge", "zaventem_airport", "charleroi_airport", "namur",
    "liege_meuse", "ghent", "leuven", "mons", "halle_vilvoorde", "brabant_wallon",
    "westhoek_rural", "ardenne_rural", "hainaut", "arlon_luxembourg", "eupen_aachen",
})
_CRESCENDO_MATRIX_SCHEMA = pa.schema([
    ("cell_id", pa.string()), ("palier", pa.string()), ("axe", pa.string()), ("title", pa.string()),
    ("status", pa.string()), ("run_id", pa.string()), ("baseline_run_id", pa.string()),
    ("active_toi", pa.string()), ("overture_release", pa.string()), ("drop_date", pa.string()),
    ("tiles_hash", pa.string()), ("valhalla_graph_hash", pa.string()), ("cache_res6_hash", pa.string()),
    ("res6_tiles_count", pa.int32()), ("res12_cells_count", pa.int64()), ("wall_duration_s", pa.float64()),
    ("exact_match_pct", pa.float64()), ("max_abs_diff", pa.float64()), ("kept_layers", pa.string()),
    ("recomputed_layers", pa.string()), ("commands_block", pa.string()), ("updated_at_utc", pa.string()),
])
_DEFAULT_SPECS: Tuple[Tuple[str, str, str, str, str, str, str], ...] = (
    ("P1", "A1", "P1 x A1 Local Spatial Scaling & Border Convergence (brussels 28 -> ring1..3 52/82/118)", "brussels", "Overture v2 (2026-10-21.0), GTFS 5-country, Valhalla graph .tar (tiles_hash)", "H3 Res 6 cache incremental (+24/+30/+36), INFRA(40), ISO(0-100)", 'make iso-activate stages="0-100" release=2026-10-21.0 dataset=benelux_border_corridor toi=brussels graph_hash=c87415fe23e585f9 && make etl\nmake infra-activate stages="40" drop=2026-11-26 profile=benelux_fr_de__gtfs_peak toi=brussels_ring1_res6 graph_hash=c87415fe23e585f9 && make infra\nmake iso-activate stages="0-100" release=2026-10-21.0 dataset=benelux_border_corridor toi=brussels_ring1_res6 graph_hash=c87415fe23e585f9 && make etl\nmake capsule-inspect run=<R_1> compare=<R_0> sample_size=100 strict_lineage=0'),
    ("P1", "A2", "P1 x A2 Local INFRA Renewal (New OSM+GTFS Drop)", "brussels_ring1_res6", "Overture v2 (2026-10-21.0), profile, res6_scope", "GTFS 5-country, Valhalla graph .tar, H3 Res 6 cache, INFRA(0-40), ISO(0-100)", 'make infra-audit drop=<NEW_DROP> profile=benelux_fr_de__gtfs_peak && make infra-prepare drop=<NEW_DROP>\nmake infra-activate stages="0-40" drop=<NEW_DROP> profile=benelux_fr_de__gtfs_peak toi=brussels_ring<k*>_res6 && make infra\nmake infra-status && make infra-check\nmake iso-activate stages="0-100" release=2026-10-21.0 dataset=benelux_border_corridor toi=brussels_ring<k*>_res6 && make etl\nmake capsule-inspect run=<R_P1A2> compare=<R_P1A1> sample_size=100 strict_lineage=0'),
    ("P1", "A3", "P1 x A3 Local Overture-Only Renewal (INFRA Pinned)", "brussels_ring1_res6", "GTFS 5-country, Valhalla graph .tar (<HASH_A2>), H3 Res 6 cache (100% preserved)", "Overture v2 (0-40), ISO(0-100)", 'make overture-activate stages="0-40" release=<NEW_OV_REL> dataset=benelux_border_corridor && make overture\nmake overture-diff release=<NEW_OV_REL> baseline=2026-10-21.0 dataset=benelux_border_corridor\nmake overture-promote release=<NEW_OV_REL> dataset=benelux_border_corridor sync_ini=1\nmake iso-activate stages="0-100" release=<NEW_OV_REL> dataset=benelux_border_corridor toi=brussels_ring<k*>_res6 graph_hash=<HASH_A2> && make etl\nmake capsule-inspect run=<R_P1A3> compare=<R_P1A2> sample_size=100 strict_lineage=0'),
    ("P1", "A4", "P1 x A4 Local End-to-End Renewal & Bit-Exact Replay", "brussels_ring1_res6", "None (full rebuild) then 8/8 lineage_v1 MATCH on deterministic replay", "Overture v2, GTFS, Valhalla graph .tar, H3 Res 6 cache, ISO(0-100) + replay", 'make infra-activate stages="0-40" drop=<NEW_DROP> profile=benelux_fr_de__gtfs_peak toi=brussels_ring<k*>_res6 && make infra\nmake iso-activate stages="0-100" release=<NEW_OV_REL> dataset=benelux_border_corridor toi=brussels_ring<k*>_res6 && make etl\nmake iso-activate stages="0-100" baseline_run=<R_P1A4> && make etl\nmake capsule-inspect run=<R_P1A4_rep> compare=<R_P1A4> sample_size=100 strict_lineage=1'),
    ("P2", "A1", "P2 x A1 Multi-Typology Spatial Scaling (6 Pairs + Cross-Border, 8..448 tiles)", "antwerp_port", "Overture v2 (2026-10-21.0), GTFS, Valhalla graph .tar (tiles_hash)", "H3 Res 6 cache incremental per TOI, INFRA(40), ISO(0-100)", 'make infra-activate stages="40" drop=2026-11-26 profile=benelux_fr_de__gtfs_peak toi=<toi> graph_hash=c87415fe23e585f9 && make infra\nmake iso-activate stages="0-100" release=2026-10-21.0 dataset=benelux_border_corridor toi=<toi> graph_hash=c87415fe23e585f9 && make etl\nmake capsule-inspect run=<R_toi>\nmake metrics-summary && make metrics-chart'),
    ("P2", "A2", "P2 x A2 INFRA Renewal on Contrasted Pair (antwerp_port + hainaut)", "antwerp_port,hainaut", "Overture v2 (2026-10-21.0), profile, res6_scope", "GTFS, Valhalla graph .tar, H3 Res 6 cache, INFRA(0-40), ISO(0-100)", 'make infra-audit drop=<NEW_DROP> profile=benelux_fr_de__gtfs_peak && make infra-prepare drop=<NEW_DROP>\nmake infra-activate stages="0-40" drop=<NEW_DROP> profile=benelux_fr_de__gtfs_peak toi=antwerp_port && make infra\nmake iso-activate stages="0-100" release=2026-10-21.0 dataset=benelux_border_corridor toi=antwerp_port && make etl\nmake infra-activate stages="40" drop=<NEW_DROP> profile=benelux_fr_de__gtfs_peak toi=hainaut graph_hash=<HASH_A2> && make infra\nmake iso-activate stages="0-100" release=2026-10-21.0 dataset=benelux_border_corridor toi=hainaut graph_hash=<HASH_A2> && make etl'),
    ("P2", "A3", "P2 x A3 Overture-Only Renewal on antwerp_port + hainaut", "antwerp_port,hainaut", "GTFS, Valhalla graph .tar (<HASH_A2>), H3 Res 6 cache (100% preserved)", "Overture v2, ISO(0-100)", 'make overture-check release=<NEW_OV_REL> dataset=benelux_border_corridor\nmake iso-activate stages="0-100" release=<NEW_OV_REL> dataset=benelux_border_corridor toi=antwerp_port graph_hash=<HASH_A2> && make etl\nmake capsule-inspect run=<R_antwerp_A3> compare=<R_antwerp_A2> sample_size=100 strict_lineage=0\nmake iso-activate stages="0-100" release=<NEW_OV_REL> dataset=benelux_border_corridor toi=hainaut graph_hash=<HASH_A2> && make etl'),
    ("P2", "A4", "P2 x A4 End-to-End Cycle & Determinism Replay on Cross-Border TOIs", "antwerp_port,hainaut", "8/8 lineage_v1 MATCH on antwerp_port baseline_run replay", "ISO(0-100) replay + recalibrated metrics-forecast", 'make iso-activate stages="0-100" baseline_run=<R_antwerp_A3> && make etl\nmake capsule-inspect run=<R_antwerp_A4_rep> compare=<R_antwerp_A3> sample_size=100 strict_lineage=1\nmake metrics-summary && make metrics-forecast toi=benelux_fr_de'),
    ("P3", "A1", "P3 x A1 Full 5-Country Corridor Spatial Scaling (benelux_fr_de, 2682 tiles)", "benelux_fr_de", "Overture v2 (2026-10-21.0), GTFS, Valhalla graph .tar (tiles_hash)", "H3 Res 6 cache incremental to 2682/2682, INFRA(40), ISO(0-100)", 'make metrics-forecast toi=benelux_fr_de\nmake infra-activate stages="40" drop=2026-11-26 profile=benelux_fr_de__gtfs_peak toi=benelux_fr_de graph_hash=c87415fe23e585f9 && make infra\nmake iso-activate stages="0-100" release=2026-10-21.0 dataset=benelux_border_corridor toi=benelux_fr_de graph_hash=c87415fe23e585f9 && make etl\nmake capsule-inspect run=<R_P3A1> compare=<R_P1A1_ringk*> sample_size=100 strict_lineage=0'),
    ("P3", "A2", "P3 x A2 Monthly INFRA Renewal on benelux_fr_de (2682 tiles)", "benelux_fr_de", "Overture v2 (2026-10-21.0), profile, res6_scope (2682)", "GTFS, Valhalla graph .tar, H3 Res 6 cache (2682), INFRA(0-40), ISO(0-100)", 'make infra-audit drop=<NEW_DROP> profile=benelux_fr_de__gtfs_peak && make infra-prepare drop=<NEW_DROP>\nmake infra-activate stages="0-40" drop=<NEW_DROP> profile=benelux_fr_de__gtfs_peak toi=benelux_fr_de && make infra\nmake infra-status && make infra-check\nmake iso-activate stages="0-100" release=2026-10-21.0 dataset=benelux_border_corridor toi=benelux_fr_de && make etl\nmake capsule-inspect run=<R_P3A2> compare=<R_P3A1> sample_size=100 strict_lineage=0'),
    ("P3", "A3", "P3 x A3 Monthly Overture-Only Renewal on benelux_fr_de (2682 tiles)", "benelux_fr_de", "GTFS, Valhalla graph .tar (<HASH_A2>), H3 Res 6 cache (2682, 100% preserved)", "Overture v2 (0-40), ISO(0-100)", 'make overture-activate stages="0-40" release=<NEW_OV_REL> dataset=benelux_border_corridor && make overture\nmake overture-diff release=<NEW_OV_REL> baseline=2026-10-21.0 dataset=benelux_border_corridor\nmake overture-promote release=<NEW_OV_REL> dataset=benelux_border_corridor sync_ini=1\nmake iso-activate stages="0-100" release=<NEW_OV_REL> dataset=benelux_border_corridor toi=benelux_fr_de graph_hash=<HASH_A2> && make etl\nmake capsule-inspect run=<R_P3A3> compare=<R_P3A2> sample_size=100 strict_lineage=0'),
    ("P3", "A4", "P3 x A4 Full 5-Country End-to-End Renewal & Final Dashboard (benelux_fr_de)", "benelux_fr_de", "profile, res6_scope (2682)", "Overture v2 (0-40), INFRA(0-40), ISO(0-100), metrics-chart", 'make overture-activate stages="0-40" release=<NEW_OV_REL> dataset=benelux_border_corridor && make overture && make overture-promote release=<NEW_OV_REL> dataset=benelux_border_corridor sync_ini=1\nmake infra-prepare drop=<NEW_DROP> && make infra-activate stages="0-40" drop=<NEW_DROP> profile=benelux_fr_de__gtfs_peak toi=benelux_fr_de && make infra && make infra-check\nmake iso-activate stages="0-100" release=<NEW_OV_REL> dataset=benelux_border_corridor toi=benelux_fr_de && make etl\nmake capsule-inspect run=<R_P3A4> compare=<R_P3A1> sample_size=100 strict_lineage=0\nmake metrics-summary && make metrics-forecast toi=benelux_fr_de && make metrics-chart'),
)


def build_default_crescendo_cells() -> List[Dict[str, Any]]:
    """[GLOBAL-ARC-46] Builds the canonical 12-cell (3 Paliers x 4 Axes) Crescendo campaign matrix."""
    cells: List[Dict[str, Any]] = [
        {
            "cell_id": f"{p}_{a}", "palier": p, "axe": a, "title": title, "status": "TODO",
            "run_id": "", "baseline_run_id": "", "active_toi": toi, "overture_release": "",
            "drop_date": "", "tiles_hash": "", "valhalla_graph_hash": "", "cache_res6_hash": "",
            "res6_tiles_count": 0, "res12_cells_count": 0, "wall_duration_s": 0.0,
            "exact_match_pct": 0.0, "max_abs_diff": 0.0, "kept_layers": kept,
            "recomputed_layers": recomp, "commands_block": cmds, "updated_at_utc": "",
        }
        for p, a, title, toi, kept, recomp, cmds in _DEFAULT_SPECS
    ]
    return sorted(cells, key=lambda c: (str(c["palier"]), str(c["axe"])))


def reconcile_crescendo_matrix_from_runs(
    metrics_dir: Path,
    runs_dir: Path,
    existing_cells: Optional[Sequence[Mapping[str, Any]]] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """[GLOBAL-ARC-46] [GLOBAL-ARC-50] Reconciles the 12 Crescendo matrix cells from run_metrics & lineage manifests."""
    from config.settings import CONFIG
    from core.utils.dag.dag_run_paths import resolve_run_dir

    m_dir, r_dir = Path(metrics_dir), Path(runs_dir)
    dag_cfg: Mapping[str, Any] = config if (config is not None and "dags.registry" in config) else CONFIG
    by_id: Dict[str, Dict[str, Any]] = {str(c["cell_id"]): dict(c) for c in build_default_crescendo_cells()}
    src_existing: Sequence[Mapping[str, Any]] = existing_cells if existing_cells is not None else (
        pq.read_table(m_dir / "crescendo_matrix.parquet").to_pylist()
        if (m_dir / "crescendo_matrix.parquet").is_file() else []
    )
    for ex in src_existing:
        cid = str(ex["cell_id"]).strip().upper() if "cell_id" in ex else ""
        if cid in by_id:
            for k in by_id[cid]:
                if k in ex and ex[k] is not None and (k not in ("title", "kept_layers", "recomputed_layers", "commands_block") or str(ex[k]).strip()):
                    by_id[cid][k] = str(ex[k]).replace("make etl-activate", "make iso-activate") if k == "commands_block" else ex[k]

    runs_pq = m_dir / "run_metrics.parquet"
    raw_runs: List[Dict[str, Any]] = pq.read_table(runs_pq).to_pylist() if runs_pq.is_file() else []
    enriched_runs: List[Dict[str, Any]] = []
    runs_by_id: Dict[str, Dict[str, Any]] = {}
    for row in raw_runs:
        rid = str(row["run_id"]).strip()
        mf: Dict[str, Any] = {}
        mf_p: Optional[Path] = None
        if rid:
            try:
                mf_p = resolve_run_dir(dag_cfg, run_override=rid, runs_base_dir=r_dir) / "lineage_manifest.json"
            except FileNotFoundError:
                mf_p = None
        if mf_p is not None and mf_p.is_file():
            try:
                loaded = json.loads(mf_p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    mf = loaded
            except (OSError, ValueError):
                mf = {}
        m_val = lambda k: str(mf[k]).strip() if k in mf and mf[k] else ""
        rec: Dict[str, Any] = {
            "run_id": rid, "dag_name": str(row["dag_name"]).strip().lower(), "status": str(row["status"]).strip().upper(),
            "ts_utc": str(row["ts_utc"]).strip(), "active_toi": str(row["active_toi"]).strip() or m_val("active_toi"),
            "overture_release": str(row["overture_release"]).strip() or m_val("overture_release"),
            "drop_date": str(row["drop_date"]).strip() or m_val("drop_date"), "tiles_hash": m_val("tiles_hash"),
            "valhalla_graph_hash": str(row["valhalla_graph_hash"]).strip() or m_val("valhalla_graph_hash"),
            "cache_res6_hash": str(row["cache_res6_hash"]).strip() or m_val("cache_res6_hash"),
            "pinned_baseline_run": m_val("pinned_baseline_run"), "res6_tiles_count": int(row["res6_tiles_count"]),
            "res12_cells_count": int(row["res12_cells_count"]), "wall_duration_s": float(row["wall_duration_s"]),
        }
        enriched_runs.append(rec)
        runs_by_id[rid] = rec

    by_palier: Dict[str, List[Dict[str, Any]]] = {"P1": [], "P2": [], "P3": []}
    for r in enriched_runs:
        if r["dag_name"] != "iso" or r["status"] != "SUCCESS":
            continue
        toi = r["active_toi"]
        if toi == "brussels" or toi.startswith("brussels_ring"):
            by_palier["P1"].append(r)
        elif toi == "benelux_fr_de":
            by_palier["P3"].append(r)
        elif toi in _P2_TOIS or any(toi.startswith(f"{t}_ring") for t in _P2_TOIS):
            by_palier["P2"].append(r)

    now_utc = datetime.now(timezone.utc).isoformat()
    rank_key = lambda r: (int(r["res6_tiles_count"]), str(r["ts_utc"]), str(r["run_id"]))
    for pal in CRESCENDO_PALIERS:
        p_runs = by_palier[pal]
        if not p_runs:
            continue
        dated_runs = [r for r in p_runs if r["drop_date"] or r["tiles_hash"]]
        earliest = min(dated_runs or p_runs, key=lambda r: (str(r["ts_utc"]), str(r["run_id"])))
        i_ov, i_drop, i_th = earliest["overture_release"], earliest["drop_date"], earliest["tiles_hash"]
        a1_c = [r for r in p_runs if r["overture_release"] == i_ov and r["drop_date"] == i_drop and (not i_th or not r["tiles_hash"] or r["tiles_hash"] == i_th)]
        a1_r = max(a1_c, key=rank_key) if a1_c else None
        a2_c = [r for r in p_runs if a1_r is not None and r["overture_release"] == i_ov and ((i_drop and r["drop_date"] and r["drop_date"] != i_drop) or (i_th and r["tiles_hash"] and r["tiles_hash"] != i_th))]
        a2_r = max(a2_c, key=rank_key) if a2_c else None
        ref3 = a2_r if a2_r is not None else a1_r
        r3_drop, r3_th = (ref3["drop_date"], ref3["tiles_hash"]) if ref3 is not None else ("", "")
        a3_c = [r for r in p_runs if a1_r is not None and r["overture_release"] and r["overture_release"] != i_ov and not (r3_drop and r["drop_date"] and r["drop_date"] != r3_drop) and not (r3_th and r["tiles_hash"] and r["tiles_hash"] != r3_th)]
        a3_r = max(a3_c, key=rank_key) if a3_c else None
        a3_id = a3_r["run_id"] if a3_r is not None else ""
        a4_c = [r for r in p_runs if a1_r is not None and r["run_id"] != a3_id and (bool(r["pinned_baseline_run"]) or (r["overture_release"] and r["overture_release"] != i_ov and ((r["drop_date"] and r["drop_date"] != i_drop and (a3_r is None or r["drop_date"] != a3_r["drop_date"])) or (i_th and r["tiles_hash"] and r["tiles_hash"] != i_th and (a3_r is None or r["tiles_hash"] != a3_r["tiles_hash"])))))]
        a4_r = max(a4_c, key=rank_key) if a4_c else None
        prev_rid = ""
        for axe, matched in (("A1", a1_r), ("A2", a2_r), ("A3", a3_r), ("A4", a4_r)):
            cell = by_id[f"{pal}_{axe}"]
            if str(cell["status"]).strip().upper() == "DONE" and str(cell["run_id"]).strip():
                prev_rid = str(cell["run_id"]).strip()
                continue
            if matched is not None:
                cell.update({
                    "status": "DONE", "run_id": matched["run_id"], "baseline_run_id": matched["pinned_baseline_run"] or prev_rid,
                    "active_toi": matched["active_toi"] or cell["active_toi"], "overture_release": matched["overture_release"],
                    "drop_date": matched["drop_date"], "tiles_hash": matched["tiles_hash"],
                    "valhalla_graph_hash": matched["valhalla_graph_hash"], "cache_res6_hash": matched["cache_res6_hash"],
                    "res6_tiles_count": matched["res6_tiles_count"], "res12_cells_count": matched["res12_cells_count"],
                    "wall_duration_s": round(matched["wall_duration_s"], 4), "updated_at_utc": matched["ts_utc"] or now_utc,
                })
                prev_rid = matched["run_id"]

    for cell in by_id.values():
        rid = str(cell["run_id"]).strip()
        if str(cell["status"]).strip().upper() == "DONE" and rid in runs_by_id:
            rec = runs_by_id[rid]
            for fld in ("active_toi", "overture_release", "drop_date", "tiles_hash", "valhalla_graph_hash", "cache_res6_hash"):
                if not str(cell[fld]).strip() and rec[fld]:
                    cell[fld] = rec[fld]
            if int(cell["res6_tiles_count"]) == 0:
                cell["res6_tiles_count"] = rec["res6_tiles_count"]
            if int(cell["res12_cells_count"]) == 0:
                cell["res12_cells_count"] = rec["res12_cells_count"]
            if float(cell["wall_duration_s"]) == 0.0:
                cell["wall_duration_s"] = round(rec["wall_duration_s"], 4)
            if not str(cell["updated_at_utc"]).strip():
                cell["updated_at_utc"] = rec["ts_utc"] or now_utc
    return sorted(by_id.values(), key=lambda c: (str(c["palier"]), str(c["axe"])))


def upsert_crescendo_matrix_atomic(metrics_dir: Path, cells: Sequence[Mapping[str, Any]]) -> Path:
    """[GLOBAL-ARC-46] [GLOBAL-ARC-50] Atomically persists crescendo_matrix.parquet (ZSTD, Z-Order) under flock."""
    out_dir = Path(metrics_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    normalized: List[Dict[str, Any]] = []
    for c in cells:
        st = str(c["status"]).strip().upper()
        if st not in VALID_CELL_STATUSES:
            raise ValueError(f"[GLOBAL-ARC-46] Invalid Crescendo cell status '{c['status']}': expected {VALID_CELL_STATUSES}.")
        normalized.append({
            "cell_id": str(c["cell_id"]).strip(), "palier": str(c["palier"]).strip(), "axe": str(c["axe"]).strip(),
            "title": str(c["title"]), "status": st, "run_id": str(c["run_id"]), "baseline_run_id": str(c["baseline_run_id"]),
            "active_toi": str(c["active_toi"]), "overture_release": str(c["overture_release"]), "drop_date": str(c["drop_date"]),
            "tiles_hash": str(c["tiles_hash"]), "valhalla_graph_hash": str(c["valhalla_graph_hash"]),
            "cache_res6_hash": str(c["cache_res6_hash"]), "res6_tiles_count": int(c["res6_tiles_count"]),
            "res12_cells_count": int(c["res12_cells_count"]), "wall_duration_s": float(c["wall_duration_s"]),
            "exact_match_pct": float(c["exact_match_pct"]), "max_abs_diff": float(c["max_abs_diff"]),
            "kept_layers": str(c["kept_layers"]), "recomputed_layers": str(c["recomputed_layers"]),
            "commands_block": str(c["commands_block"]), "updated_at_utc": str(c["updated_at_utc"]),
        })
    normalized.sort(key=lambda r: (str(r["palier"]), str(r["axe"])))
    out_p, tmp_p = out_dir / "crescendo_matrix.parquet", out_dir / f".crescendo_matrix.parquet.tmp.{os.getpid()}"
    with open(out_dir / ".metrics.lock", "a+", encoding="utf-8") as lock_f:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
        try:
            pq.write_table(pa.Table.from_pylist(normalized, schema=_CRESCENDO_MATRIX_SCHEMA), tmp_p, compression="zstd", row_group_size=100000)
            val_conn = get_duckdb_connection({"engine.mode": "memory"}, context_id="crescendo_matrix_validate")
            try:
                ParquetContractValidator.validate_file(val_conn, tmp_p, ParquetContractValidator.get_crescendo_matrix_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")
            finally:
                val_conn.close()
            os.replace(tmp_p, out_p)
        except Exception as exc:
            tmp_p.unlink(missing_ok=True)
            raise RuntimeError(f"[GLOBAL-ARC-46] [GLOBAL-ARC-27] Failed atomic upsert to {out_p}: {exc}") from exc
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
    return out_p


def render_crescendo_markdown_report(cells: Sequence[Mapping[str, Any]], out_md_path: Path) -> Path:
    """[GLOBAL-ARC-46] [TOOL-DEVEX-09] Atomically writes the frozen Crescendo 3x4 Markdown report."""
    ordered: List[Dict[str, Any]] = sorted([dict(c) for c in cells], key=lambda r: (str(r["palier"]), str(r["axe"])))
    by_pa: Dict[Tuple[str, str], Dict[str, Any]] = {(str(c["palier"]), str(c["axe"])): c for c in ordered}
    done_cnt = sum(1 for c in ordered if str(c["status"]).upper() == "DONE")
    lines: List[str] = [
        f"<!-- {out_md_path.as_posix()} -->", "# GEO ETL — Crescendo 3x4 Campaign Matrix Report", "",
        f"- **Progress**: `{done_cnt} / {len(ordered)}` DONE | `{len(ordered) - done_cnt} / {len(ordered)}` TODO",
        f"- **Generated UTC**: `{datetime.now(timezone.utc).isoformat()}`", "",
        "## 1. Synthetic 3x4 Campaign Matrix (Paliers x Axes)", "",
        "| Palier | A1 (Spatial Scaling) | A2 (INFRA Renewal) | A3 (Overture-Only) | A4 (End-to-End & Replay) |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    fallback_c: Dict[str, Any] = {"status": "TODO", "active_toi": "-", "res6_tiles_count": 0}
    for p in CRESCENDO_PALIERS:
        row_cells = [
            f"`{str(c['status']).upper()}` ({c['active_toi']}, {int(c['res6_tiles_count'])} Res6)"
            for a in CRESCENDO_AXES
            for c in [by_pa[(p, a)] if (p, a) in by_pa else fallback_c]
        ]
        lines.append(f"| **{p}** | " + " | ".join(row_cells) + " |")
    lines.extend([
        "", "## 2. Detailed 12-Cell Lineage & Metrics Table (`lineage_v1`)", "",
        "| cell_id | status | run_id | baseline_run_id | active_toi | overture_release | drop_date | tiles_hash | valhalla_graph_hash | cache_res6_hash | res6 | res12 | wall_s | exact_% | max_abs |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for c in ordered:
        lines.append(
            f"| `{c['cell_id']}` | `{c['status']}` | `{c['run_id'] or '-'}` | `{c['baseline_run_id'] or '-'}` | "
            f"`{c['active_toi']}` | `{c['overture_release'] or '-'}` | `{c['drop_date'] or '-'}` | "
            f"`{c['tiles_hash'] or '-'}` | `{c['valhalla_graph_hash'] or '-'}` | `{c['cache_res6_hash'] or '-'}` | "
            f"{int(c['res6_tiles_count'])} | {int(c['res12_cells_count'])} | {float(c['wall_duration_s']):.2f} | "
            f"{float(c['exact_match_pct']):.2f} | {float(c['max_abs_diff']):.4g} |"
        )
    lines.extend(["", "## 3. Chronological Command Journal (Executed `[DONE]` & Pending `[TODO]`)", ""])
    for c in ordered:
        lines.extend([
            f"### [{c['status']}] `{c['cell_id']}` — {c['title']}",
            f"- **Kept layers**: {c['kept_layers']}", f"- **Recomputed layers**: {c['recomputed_layers']}",
            "```bash", str(c["commands_block"]).strip(), "```", "",
        ])
    out_p = Path(out_md_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = out_p.parent / f".{out_p.name}.tmp.{os.getpid()}"
    try:
        tmp_p.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        os.replace(tmp_p, out_p)
    except OSError as exc:
        tmp_p.unlink(missing_ok=True)
        raise RuntimeError(f"[GLOBAL-ARC-46] [GLOBAL-ARC-27] Failed writing matrix report {out_p}: {exc}") from exc
    return out_p
