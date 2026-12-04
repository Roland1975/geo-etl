# core/utils/logging/docker_cgroup_stats.py

import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

R1_HEADERS: Tuple[str, ...] = (
    "ID", "Stage_ID", "Ticks", "Dur_s", "CPU_Min", "CPU_Max", "CPU_Avg",
    "RAM_Min", "RAM_Max", "V1_CPU", "V1_RAM", "V2_CPU", "V2_RAM",
    "Spill_F", "Spill_MB", "Out_F",
    "ETL_Anon", "ETL_Cache", "V1_Anon", "V2_Anon", "3C_RAM_MB",
    "ETL_PIDs", "V1_PIDs", "V2_PIDs", "Tmp_F", "Tmp_MB",
)
R1_COMPACT_INDICES: Tuple[int, ...] = (1, 3, 5, 8, 10, 12, 14, 16, 20, 21, 25)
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
    """[TOOL-DEVEX-06] Builds backward-compatible 26-col R1 and tmp_dir growth SQL for 18c/29c telemetry Parquets."""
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
