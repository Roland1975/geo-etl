# tools/build_id_utils.py
"""[ORCH-BATCH-01] Option-1 build_id formatting, lot name parsing, and hierarchical resolution helpers."""

import os
from pathlib import Path
import re
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

_BUILD_SEQ_RE = re.compile(r"^b(\d{1,5})-lot\d+(?:\.\d+)?(?:__|$)")
_OPTION1_LOT_RE = re.compile(r"^b\d{1,5}-lot(\d+)(?:\.(\d+))?(?:__|$)")
_LEGACY_LOT_RE = re.compile(r"_lot(\d+)(?:\.(\d+))?$")
_GIT_BUILD_ID_RE = re.compile(
    r"^(?:\[[a-z0-9_-]+\]\s+)?(?:\[)?(b\d{1,5}-lot\d+\.\d+(?:__[a-z0-9_-]+__\d{8}T\d{6})?)(?:\])?(?:\s+\[[a-z0-9_-]+\])?(?::|\s|$)"
)


def format_build_id(rank: int, major: int, minor: int = 0) -> str:
    """[ORCH-BATCH-01] Formats a canonical zero-padded Option-1 build_id (b{:04d}-lot{major}.{minor})."""
    for label, val in (("rank", rank), ("major", major), ("minor", minor)):
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise ValueError(f"[ORCH-BATCH-01] {label} must be a non-negative non-bool integer, got {val!r}.")
    return f"b{rank:04d}-lot{major}.{minor}"


def parse_build_seq(name: str) -> Optional[int]:
    """[ORCH-BATCH-01] Parses the integer build sequence from an Option-1 batch_id or build_id (bNNNN-lot*)."""
    if not isinstance(name, str) or not (raw := name.strip().rstrip("/")) or not (clean := Path(raw).name):
        return None
    return int(m.group(1)) if (m := _BUILD_SEQ_RE.match(clean)) is not None else None


def allocate_next_build_seq(rows: Sequence[Dict[str, Any]], batches_dir: Optional[Path] = None) -> int:
    """[ORCH-BATCH-01] Allocates a strictly monotonic >=1 Option-1 bNNNN sequence across queue rows and disk archives."""
    found: List[int] = [sum(1 for r in rows if str(r.get("batch_id") or "").strip() not in ("", "__PENDING_OPTION1_BATCH_ID__"))]
    for row in rows:
        for key in ("batch_id", "build_id"):
            if (seq := parse_build_seq(str(row.get(key) or ""))) is not None:
                found.append(seq)
    if batches_dir is not None and (b_root := Path(batches_dir)).is_dir():
        for scan_root in (b_root, b_root / "_archive", b_root / "archived"):
            if scan_root.is_dir():
                found.extend(seq for d in scan_root.glob("b*-lot*") if d.is_dir() and (seq := parse_build_seq(d.name)) is not None)
    return max(found, default=0) + 1


def parse_lot_from_name(name: str) -> Optional[Tuple[int, int]]:
    """[ORCH-BATCH-01] Parses (major, minor) from Option-1 (bXXXX-lotY.Z__*) or legacy (*_lotY.Z) names."""
    if not isinstance(name, str) or not (clean := name.strip()):
        return None
    if (m_opt := _OPTION1_LOT_RE.match(clean)) is not None:
        return (int(m_opt.group(1)), int(m_opt.group(2) or 0))
    if (m_leg := _LEGACY_LOT_RE.search(clean)) is not None:
        return (int(m_leg.group(1)), int(m_leg.group(2) or 0))
    return None


def resolve_current_build_id(root_dir: Optional[Path] = None, batch_dir: Optional[Path] = None) -> str:
    """[ORCH-BATCH-01] Resolves build_id anchored on repo_root (env > batch_plan > queue > git > b0000-lot0.0)."""
    if env_bid := os.environ.get("GEO_ETL_BUILD_ID", "").strip():
        return env_bid
    base_root = Path(root_dir).resolve() if root_dir is not None else (Path(__file__).resolve().parent.parent / "..").resolve()
    if batch_dir is not None and (plan_path := Path(batch_dir) / "batch_plan.yaml").is_file():
        try:
            plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
            if isinstance(plan, dict) and (plan_bid := str(plan.get("build_id") or "").strip()):
                return plan_bid
        except (OSError, yaml.YAMLError):
            pass
    if (q_path := base_root / "data/batches/batch_queue.parquet").is_file():
        try:
            rows: List[Dict[str, Any]] = pq.read_table(q_path).to_pylist()
            sorted_rows = sorted(
                rows,
                key=lambda r: (
                    float(r.get("queue_rank") or 0.0), int(r.get("lot") or 0),
                    int(r.get("lot_minor") or 0), str(r.get("queued_at") or ""), str(r.get("batch_id") or ""),
                ),
            )
            selected: Optional[Tuple[int, Dict[str, Any]]] = None
            if batch_dir is not None:
                b_name = Path(batch_dir).name
                selected = next(((idx, r) for idx, r in enumerate(sorted_rows, start=1) if str(r.get("batch_id") or "") == b_name), None)
            if selected is None:
                running = [(i, r) for i, r in enumerate(sorted_rows, start=1) if str(r.get("status") or "") == "RUNNING"]
                done = [(i, r) for i, r in enumerate(sorted_rows, start=1) if str(r.get("status") or "") == "DONE"]
                selected = running[-1] if running else (done[-1] if done else None)
            if selected is not None:
                rank, row = selected
                if existing_bid := str(row.get("build_id") or "").strip():
                    return existing_bid
                lot_raw, minor_raw = row.get("lot"), row.get("lot_minor")
                lot_num = int(lot_raw) if lot_raw is not None and str(lot_raw).strip() != "" else 0
                lot_min = int(minor_raw) if minor_raw is not None and str(minor_raw).strip() != "" else 0
                if lot_num == 0 and (parsed_lot := parse_lot_from_name(str(row.get("batch_id") or ""))) is not None:
                    lot_num, lot_min = parsed_lot
                b_seq = parse_build_seq(str(row.get("batch_id") or ""))
                return format_build_id(b_seq if b_seq is not None else rank, lot_num, lot_min)
        except (OSError, pa.ArrowInvalid, ValueError, KeyError, TypeError):
            pass
    try:
        proc = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=str(base_root), capture_output=True, text=True, timeout=5, check=False)
        if proc.returncode == 0 and (m_git := _GIT_BUILD_ID_RE.match(proc.stdout.strip())):
            return m_git.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return format_build_id(0, 0, 0)


__all__ = [
    "_BUILD_SEQ_RE",
    "_GIT_BUILD_ID_RE",
    "_LEGACY_LOT_RE",
    "_OPTION1_LOT_RE",
    "allocate_next_build_seq",
    "format_build_id",
    "parse_build_seq",
    "parse_lot_from_name",
    "resolve_current_build_id",
]
