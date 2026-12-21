# core/utils/logging/docker_cgroup_stats.py

import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

R1_HEADERS: Tuple[str, ...] = (
    "ID", "Stage_ID", "Ticks", "Dur_s", "CPU_Min", "CPU_Max", "CPU_Avg",
    "RAM_Min", "RAM_Max", "V1_CPU", "V1_RAM", "V2_CPU", "V2_RAM",
    "Spill_F", "Spill_MB", "Out_F",
    "ETL_Anon", "ETL_Cache", "V1_Anon", "V2_Anon", "3C_RAM_MB",
    "ETL_PIDs", "V1_PIDs", "V2_PIDs", "Tmp_F", "Tmp_MB",
    "DDB_F", "DDB_MB", "App_F", "App_MB",
)
R1_COMPACT_INDICES: Tuple[int, ...] = (1, 3, 5, 8, 10, 12, 14, 27, 29, 16, 20, 21, 25)
R1_COMPACT_HEADERS: Tuple[str, ...] = tuple(R1_HEADERS[i] for i in R1_COMPACT_INDICES)


def extract_cgroup_container_metrics(stats: Mapping[str, Any]) -> Dict[str, float]:
    """[GLOBAL-ARC-46] Extracts cgroup v2 (with v1 fallback) working-set, anon, file-cache MB and PIDs."""
    mem_stats = stats.get("memory_stats", {}) or {}
    mem_in = mem_stats.get("stats", {}) or {}
    pids_stats = stats.get("pids_stats", {}) or {}
    usage_b = float(mem_stats.get("usage", 0.0) or 0.0)
    inactive_file_b = float(mem_in.get("inactive_file", mem_in.get("cache", 0.0)) or 0.0)
    ram_mb = round(max(0.0, usage_b - inactive_file_b) / 1048576.0, 1)
    ram_anon_mb = round(max(0.0, float(mem_in.get("anon", mem_in.get("rss", 0.0)) or 0.0)) / 1048576.0, 1)
    ram_cache_mb = round(max(0.0, float(mem_in.get("file", mem_in.get("cache", inactive_file_b)) or 0.0)) / 1048576.0, 1)
    pids = int(pids_stats.get("current", 0) or 0)
    return {"ram_mb": ram_mb, "ram_anon_mb": ram_anon_mb, "ram_cache_mb": ram_cache_mb, "pids": float(pids)}


def scan_dir_footprint(root_path: Path) -> Tuple[int, float]:
    """[GLOBAL-ARC-46] Iterative DFS footprint scan (file_count, total_mb) resilient to transient OSErrors."""
    if not root_path.is_dir():
        return 0, 0.0
    file_cnt, total_bytes = 0, 0
    stack: List[str] = [root_path.as_posix()]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total_bytes += entry.stat(follow_symlinks=False).st_size
                            file_cnt += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return file_cnt, round(total_bytes / 1048576.0, 2)


def build_heartbeat_r1_query(
    conn: Any, hb_str: str, stage_filter: Optional[str] = None
) -> Tuple[str, List[Any], Optional[str]]:
    """[TOOL-DEVEX-06] Builds backward-compatible 30-col R1 and tmp_dir growth SQL for 18c/29c/33c telemetry Parquets."""
    hb_esc = hb_str.replace("'", "''")
    cols = {str(r[0]) for r in conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{hb_esc}')").fetchall()}
    w_stg, params = ("WHERE stage_id = ?", [stage_filter]) if stage_filter else ("", [])
    select_exprs: List[str] = [
        "MIN(id) AS first_id", "stage_id", "COUNT(*) AS samples", "ROUND(MAX(elapsed_s), 2) AS duration_s",
        "ROUND(MIN(etl_cpu_pct), 1)", "ROUND(MAX(etl_cpu_pct), 1)", "ROUND(AVG(etl_cpu_pct), 1)",
        "ROUND(MIN(etl_ram_mb), 1)", "ROUND(MAX(etl_ram_mb), 1)",
        "ROUND(AVG(valhalla1_cpu_pct), 1)", "ROUND(MAX(valhalla1_ram_mb), 1)",
        "ROUND(AVG(valhalla2_cpu_pct), 1)", "ROUND(MAX(valhalla2_ram_mb), 1)",
        "MAX(temp_spill_files)", "ROUND(MAX(temp_spill_mb), 2)", "MAX(stage_out_files)",
        "ROUND(MAX(COALESCE(etl_ram_anon_mb, 0.0)), 1)" if "etl_ram_anon_mb" in cols else "0.0",
        "ROUND(MAX(COALESCE(etl_ram_cache_mb, 0.0)), 1)" if "etl_ram_cache_mb" in cols else "0.0",
        "ROUND(MAX(COALESCE(valhalla1_ram_anon_mb, 0.0)), 1)" if "valhalla1_ram_anon_mb" in cols else "0.0",
        "ROUND(MAX(COALESCE(valhalla2_ram_anon_mb, 0.0)), 1)" if "valhalla2_ram_anon_mb" in cols else "0.0",
        "ROUND(MAX(COALESCE(etl_ram_mb, 0.0) + COALESCE(valhalla1_ram_mb, 0.0) + COALESCE(valhalla2_ram_mb, 0.0)), 1)",
        "MAX(COALESCE(etl_pids, 0))" if "etl_pids" in cols else "0",
        "MAX(COALESCE(valhalla1_pids, 0))" if "valhalla1_pids" in cols else "0",
        "MAX(COALESCE(valhalla2_pids, 0))" if "valhalla2_pids" in cols else "0",
        "MAX(COALESCE(tmp_dir_files, 0))" if "tmp_dir_files" in cols else "0",
        "ROUND(MAX(COALESCE(tmp_dir_mb, 0.0)), 2)" if "tmp_dir_mb" in cols else "0.0",
        "MAX(COALESCE(duckdb_spill_files, 0))" if "duckdb_spill_files" in cols else "0",
        "ROUND(MAX(COALESCE(duckdb_spill_mb, 0.0)), 2)" if "duckdb_spill_mb" in cols else "0.0",
        "MAX(COALESCE(app_chunks_files, 0))" if "app_chunks_files" in cols else "0",
        "ROUND(MAX(COALESCE(app_chunks_mb, 0.0)), 2)" if "app_chunks_mb" in cols else "0.0",
    ]
    q_r1 = f"SELECT {', '.join(select_exprs)} FROM read_parquet('{hb_esc}') {w_stg} GROUP BY stage_id ORDER BY first_id ASC"
    q_tmp_growth: Optional[str] = None
    if "tmp_dir_mb" in cols and "tmp_dir_files" in cols:
        q_tmp_growth = (
            "SELECT stage_id, ROUND(end_mb - start_mb, 2) AS delta_mb, (end_f - start_f) AS delta_files FROM ("
            "SELECT stage_id, MIN(id) AS first_id, "
            "MAX(CASE WHEN sub_step = 'STAGE_END' THEN tmp_dir_mb END) AS end_mb, "
            "MIN(CASE WHEN sub_step = 'STAGE_START' THEN tmp_dir_mb END) AS start_mb, "
            "MAX(CASE WHEN sub_step = 'STAGE_END' THEN tmp_dir_files END) AS end_f, "
            "MIN(CASE WHEN sub_step = 'STAGE_START' THEN tmp_dir_files END) AS start_f "
            f"FROM read_parquet('{hb_esc}') {w_stg} GROUP BY stage_id) "
            "WHERE (end_mb - start_mb) > 5.0 OR (end_f - start_f) > 0 ORDER BY first_id ASC"
        )
    return q_r1, params, q_tmp_growth


def sample_valhalla_cgroup_rss(
    services: Sequence[str] = ("valhalla", "valhalla-2"),
    before: Optional[Mapping[str, Any]] = None,
    stats_fetcher: Optional[Callable[[str], Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-06] [GLOBAL-ARC-46] [REG-VAL-10] One-shot cgroup v2/v1 RSS (anon & cache) snapshot or before/after delta for Valhalla services."""
    svc_list = [str(s).strip() for s in services if str(s).strip()]
    fetcher: Optional[Callable[[str], Mapping[str, Any]]] = stats_fetcher
    if fetcher is None:
        from core.telemetry_docker import _DOCKER_SOCK, _fetch_raw_container_stats

        if _DOCKER_SOCK.exists():
            fetcher = _fetch_raw_container_stats
    current: Dict[str, Dict[str, Any]] = {}
    for svc in svc_list:
        if fetcher is not None:
            try:
                metrics = extract_cgroup_container_metrics(fetcher(svc))
                current[svc] = {
                    "ram_mb": float(metrics["ram_mb"]),
                    "ram_anon_mb": float(metrics["ram_anon_mb"]),
                    "ram_cache_mb": float(metrics["ram_cache_mb"]),
                    "pids": float(metrics["pids"]),
                    "available": True,
                }
                continue
            except (OSError, ValueError):
                pass
        current[svc] = {"ram_mb": 0.0, "ram_anon_mb": 0.0, "ram_cache_mb": 0.0, "pids": 0.0, "available": False}

    parts: List[str] = []
    if before is None:
        for idx, svc in enumerate(svc_list, start=1):
            cur = current[svc]
            if cur["available"]:
                parts.append(f"V{idx}_Anon={cur['ram_anon_mb']:.1f}MB V{idx}_Cache={cur['ram_cache_mb']:.1f}MB")
            else:
                parts.append(f"V{idx}_Anon=n/a V{idx}_Cache=n/a")
        return {"containers": current, "summary": " | ".join(parts)}

    raw_before = before["containers"] if ("containers" in before and isinstance(before["containers"], Mapping)) else before
    before_norm: Dict[str, Dict[str, Any]] = {}
    deltas: Dict[str, Dict[str, Any]] = {}
    tot_anon_b, tot_anon_a, tot_cache_b, tot_cache_a = 0.0, 0.0, 0.0, 0.0
    for idx, svc in enumerate(svc_list, start=1):
        b_raw = raw_before.get(svc) if isinstance(raw_before, Mapping) else None
        b_map = b_raw if isinstance(b_raw, Mapping) else {}
        b_avail = bool(b_map.get("available", bool(b_map)))
        b_ram = float(b_map.get("ram_mb", 0.0) or 0.0)
        b_anon = float(b_map.get("ram_anon_mb", 0.0) or 0.0)
        b_cache = float(b_map.get("ram_cache_mb", 0.0) or 0.0)
        b_pids = float(b_map.get("pids", 0.0) or 0.0)
        before_norm[svc] = {"ram_mb": b_ram, "ram_anon_mb": b_anon, "ram_cache_mb": b_cache, "pids": b_pids, "available": b_avail}
        cur = current[svc]
        a_avail = bool(cur["available"])
        a_ram, a_anon, a_cache, a_pids = float(cur["ram_mb"]), float(cur["ram_anon_mb"]), float(cur["ram_cache_mb"]), float(cur["pids"])
        d_ram, d_anon, d_cache = round(a_ram - b_ram, 1), round(a_anon - b_anon, 1), round(a_cache - b_cache, 1)
        deltas[svc] = {"delta_ram_mb": d_ram, "delta_anon_mb": d_anon, "delta_cache_mb": d_cache, "delta_pids": int(round(a_pids - b_pids))}
        if b_avail and a_avail:
            tot_anon_b += b_anon
            tot_anon_a += a_anon
            tot_cache_b += b_cache
            tot_cache_a += a_cache
            parts.append(
                f"V{idx}_Anon={b_anon:.1f}->{a_anon:.1f}MB ({d_anon:+.1f}MB) "
                f"V{idx}_Cache={b_cache:.1f}->{a_cache:.1f}MB ({d_cache:+.1f}MB)"
            )
        else:
            parts.append(f"V{idx}_Anon=n/a V{idx}_Cache=n/a")
    return {
        "before": before_norm,
        "after": current,
        "deltas": deltas,
        "total_anon_before_mb": round(tot_anon_b, 1),
        "total_anon_after_mb": round(tot_anon_a, 1),
        "total_anon_delta_mb": round(tot_anon_a - tot_anon_b, 1),
        "total_cache_before_mb": round(tot_cache_b, 1),
        "total_cache_after_mb": round(tot_cache_a, 1),
        "total_cache_delta_mb": round(tot_cache_a - tot_cache_b, 1),
        "summary": " | ".join(parts),
    }
