# tools/batch_status_helpers.py
"""[ORCH-BATCH-01] Shared pure helpers for batch status formatting, target inference, process stop, and matching."""

import os, re, signal, time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple
import yaml

DEFAULT_BATCH_TARGET = "geo-etl"
LAUNCH_TARGET_RE = re.compile(r'\btarget="([^"]+)"')
OPT1_TARGET_RE = re.compile(r"__([a-z0-9_-]+)__\d{8}[_T]\d{6}$")
_ISO_TS_COMPACT_RE = re.compile(r"^\d{4}-(\d{2}-\d{2})[ T](\d{2}:\d{2})")
QUEUE_STATUS_HEADERS: Tuple[str, ...] = (
    "RANK", "LOT", "TARGET", "BATCH_ID", "TYPE", "STATUS", "MIS",
    "INV_MODEL", "RUN_MODEL", "STARTED_AT", "DUR_M", "PAS", "EST_TOK", "KV%", "EXIT",
)
DETAIL_STATUS_HEADERS: Tuple[str, ...] = (
    "SEQ", "ID", "SLUG", "TYPE", "STATUS", "STARTED_AT", "ENDED_AT",
    "DURATION_M", "PASSES", "EST_TOK", "KV%", "COMMIT", "EXIT",
)


def safe_load_yaml_dict(path: Path) -> Dict[str, Any]:
    """[ORCH-BATCH-01] Safely loads a YAML file as a dict, returning {} on missing or invalid content."""
    if not path.is_file():
        return {}
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
        return loaded if isinstance(loaded, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def queue_sort_key(row: Dict[str, Any]) -> Tuple[float, int, int, str, str]:
    """[ORCH-BATCH-01] Returns deterministic sort tuple for batch_queue.parquet rows."""
    return (float(row["queue_rank"]), int(row["lot"]), int(row.get("lot_minor") or 0), str(row.get("queued_at") or ""), str(row["batch_id"]))


def infer_batch_target(row: Dict[str, Any], batch_dir: Optional[Path] = None, default_target: str = DEFAULT_BATCH_TARGET) -> str:
    """[ORCH-BATCH-01] Infers workspace target from row, batch_plan.yaml, launch_command, or Option-1 batch_id."""
    t_val = str(row.get("target") or "").strip()
    if not t_val and batch_dir is not None:
        t_val = str(safe_load_yaml_dict(batch_dir / "batch_plan.yaml").get("target") or "").strip()
    if not t_val and (m_lc := LAUNCH_TARGET_RE.search(str(row.get("launch_command") or ""))):
        t_val = m_lc.group(1).strip()
    if not t_val and (m_o1 := OPT1_TARGET_RE.search(str(row.get("batch_id") or ""))):
        t_val = m_o1.group(1).strip()
    return t_val or default_target


def format_worker_status_header(active_pid: Optional[int], queued_cnt: int) -> str:
    """[ORCH-BATCH-01] Formats the single-line batch worker status banner."""
    return (
        f"🟢 [BATCH STATUS] Active batch worker PID={active_pid} (RUNNING) | Queue: {queued_cnt} QUEUED"
        if active_pid is not None
        else f"⚪ [BATCH STATUS] Batch worker IDLE | Queue: {queued_cnt} QUEUED"
    )


def format_queue_status_row(
    rank: int, row: Dict[str, Any], target: str, om_type: str, telemetry: Sequence[str], kv_pct: str,
) -> Tuple[str, ...]:
    """[ORCH-BATCH-01] Formats a 15-column batch queue status ASCII table row."""
    raw_ts = str(row["started_at"])
    started_at = f"{m.group(1)} {m.group(2)}" if (m := _ISO_TS_COMPACT_RE.match(raw_ts)) else raw_ts
    return (
        str(rank), f"lot{int(row['lot'])}.{int(row.get('lot_minor') or 0)}", target, str(row["batch_id"]),
        om_type, str(row["status"]), str(row["missions_count"]), str(row["inv_model"]), str(row["run_model"]),
        started_at, f"{round(float(row['duration_s']) / 60.0, 2):.2f}", *telemetry, kv_pct, str(row["exit_code"]),
    )


def format_detail_status_row(step_row: Dict[str, Any], om_type: str, telemetry: Sequence[str], kv_pct: str) -> Tuple[str, ...]:
    """[ORCH-BATCH-01] Formats a 13-column batch step detail ASCII table row."""
    return (
        str(step_row["seq"]), str(step_row["source_id"]), str(step_row["slug"]), om_type, str(step_row["status"]),
        str(step_row["started_at"]), str(step_row["ended_at"]), f"{round(float(step_row['duration_s']) / 60.0, 2):.2f}",
        *telemetry, kv_pct, str(step_row["commit_sha"]), str(step_row["exit_code"]),
    )


def _is_proc_zombie(pid: int) -> bool:
    sp = Path(f"/proc/{pid}/stat")
    if not sp.is_file(): return False
    try:
        rs = sp.read_text(encoding="utf-8", errors="replace")
        return (rp := rs.rfind(")")) > 0 and rs[rp + 2 : rp + 3] == "Z"
    except OSError: return False


def _send_signal_quiet(sig_fn: Callable[[int, int], None], tids: Set[int], sig: int) -> None:
    for tid in tids:
        try: sig_fn(tid, sig)
        except OSError: pass


def terminate_worker_process_tree(active_pid: int, run_bdirs: Sequence[Path], timeout_s: float = 2.0) -> None:
    """[ORCH-BATCH-01] Terminates active worker PID and discovered /proc descendant tree with SIGTERM then SIGKILL."""
    self_pid, self_pgid = os.getpid(), os.getpgrp()
    root_pids: Set[int] = {active_pid} | {
        int(pt) for rb in run_bdirs
        if (pf := rb / "batch.pid").is_file() and (pt := pf.read_text(encoding="utf-8", errors="replace").strip()).isdigit() and int(pt) > 1
    }
    ch_map: Dict[int, List[int]] = {}
    pg_map: Dict[int, int] = {}
    for pe in (Path("/proc").iterdir() if Path("/proc").is_dir() else ()):
        if not pe.name.isdigit():
            continue
        try:
            st = (pe / "stat").read_text(encoding="utf-8", errors="ignore")
            if (rp := st.rfind(")")) > 0 and len(fl := st[rp + 2 :].split()) >= 3 and fl[0] != "Z":
                pid_i = int(pe.name)
                ch_map.setdefault(int(fl[1]), []).append(pid_i)
                pg_map[pid_i] = int(fl[2])
        except (OSError, ValueError, IndexError):
            continue
    bfs: List[int] = list(root_pids)
    desc_pids: Set[int] = {p for p in root_pids if p != active_pid and p > 1 and p != self_pid}
    desc_pgids: Set[int] = {pg for p in desc_pids if (pg := pg_map.get(p, 0)) > 1 and pg != self_pgid and pg != active_pid}
    while bfs:
        for ch in ch_map.get(bfs.pop(0), ()):
            if ch not in desc_pids and ch > 1 and ch != self_pid:
                desc_pids.add(ch)
                bfs.append(ch)
                if (pg := pg_map.get(ch, 0)) > 1 and pg != self_pgid and pg != active_pid:
                    desc_pgids.add(pg)
    for fn in (os.killpg, os.kill):
        try: fn(active_pid, signal.SIGTERM); break
        except OSError: continue
    deadline, alive, desc_termed, live_desc = time.monotonic() + timeout_s, True, False, set(desc_pids)
    while time.monotonic() < deadline:
        if alive:
            try:
                if os.waitpid(active_pid, os.WNOHANG)[0] == active_pid: alive = False
            except ChildProcessError: pass
            if alive and _is_proc_zombie(active_pid): alive = False
            if alive:
                try: os.kill(active_pid, 0)
                except OSError: alive = False
        still: Set[int] = set()
        for dp in live_desc:
            if not _is_proc_zombie(dp):
                try: os.kill(dp, 0); still.add(dp)
                except OSError: pass
        live_desc = still
        if not alive and live_desc and not desc_termed:
            desc_termed = True
            _send_signal_quiet(os.killpg, desc_pgids, signal.SIGTERM)
            _send_signal_quiet(os.kill, live_desc, signal.SIGTERM)
        if not alive and not live_desc:
            break
        time.sleep(0.05)
    if alive:
        _send_signal_quiet(os.killpg, {active_pid}, signal.SIGKILL); _send_signal_quiet(os.kill, {active_pid}, signal.SIGKILL)
    if live_desc:
        _send_signal_quiet(os.killpg, desc_pgids, signal.SIGKILL); _send_signal_quiet(os.kill, live_desc, signal.SIGKILL)


def detect_om_type_in_files(paths: Sequence[Path], mode_rules: Sequence[Tuple[re.Pattern[str], str]]) -> Optional[str]:
    """[ORCH-BATCH-01] Scans candidate files in order and returns the first OM type matching mode_rules."""
    for cand_p in paths:
        if not cand_p.is_file():
            continue
        try: txt = cand_p.read_text(encoding="utf-8", errors="replace")
        except OSError: txt = ""
        if (matched := next((om_t for rx, om_t in mode_rules if rx.search(txt)), None)) is not None:
            return matched
    return None


def classify_dequeue_error_code(raw_err: str, error_code: Optional[str] = None) -> str:
    """[ORCH-BATCH-01] Classifies a raw JIT dequeue failure message into a canonical error_code."""
    if code := str(error_code or "").strip():
        return code
    low_err = raw_err.lower()
    if "om_lint_failed_at_dequeue" in raw_err or "pre-flight lint failed" in low_err: return "om_lint_failed_at_dequeue"
    if "missing_mission_at_dequeue" in raw_err or "mission file not found" in low_err or ("found 0" in low_err and "mission" in low_err): return "missing_mission_at_dequeue"
    if "mission_path_drift_at_dequeue" in raw_err or "drifted from" in low_err or ("expected exactly 1 mission file" in low_err and "found 0" not in low_err): return "mission_path_drift_at_dequeue"
    if "om_targets_failed_at_dequeue" in raw_err or "om_targets" in low_err or "generic om file" in low_err: return "om_targets_failed_at_dequeue"
    if "target_resolution_failed_at_dequeue" in raw_err or any(k in low_err for k in ("unknown workspace target", "unknown target", "workspace_targets", "invalid target")): return "target_resolution_failed_at_dequeue"
    if "preflight_failed_at_dequeue" in raw_err or any(k in low_err for k in ("git working tree is not clean", "git_dirty", "missing_run_script", "active runner", "failed to inspect git")): return "preflight_failed_at_dequeue"
    return "materialize_failed"


def require_unique_batch_matches(tok: str, matches: List[Dict[str, Any]], check_distinct_keys: Optional[Sequence[Any]] = None) -> List[Dict[str, Any]]:
    """[ORCH-BATCH-01] Validates non-empty and unambiguous batch queue matches, preserving the 'matched 0' contract."""
    if not matches:
        raise ValueError(f"[ORCH-BATCH-01] Batch target '{tok}' matched 0 batches in batch_queue.parquet.")
    ambiguous = (len(check_distinct_keys) != len(set(check_distinct_keys))) if check_distinct_keys is not None else (len(matches) > 1)
    if ambiguous:
        matched_ids = ", ".join(str(r["batch_id"]) for r in matches)
        raise ValueError(f"[ORCH-BATCH-01] Ambiguous batch target '{tok}' matched {len(matches)} batches: {matched_ids}. Specify full batch_id.")
    return matches


__all__ = [
    "DEFAULT_BATCH_TARGET", "DETAIL_STATUS_HEADERS", "LAUNCH_TARGET_RE", "OPT1_TARGET_RE", "QUEUE_STATUS_HEADERS",
    "classify_dequeue_error_code", "detect_om_type_in_files", "format_detail_status_row", "format_queue_status_row",
    "format_worker_status_header", "infer_batch_target", "queue_sort_key", "require_unique_batch_matches",
    "safe_load_yaml_dict", "terminate_worker_process_tree",
]
