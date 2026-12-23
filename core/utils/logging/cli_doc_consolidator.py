# core/utils/logging/cli_doc_consolidator.py

import os
from pathlib import Path
import re
import subprocess
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

_DOC_VER_RE = re.compile(r"^v\d+\.\d+$")
_GIT_BUILD_ID_RE = re.compile(r"^(?:\[[a-z0-9_-]+\]\s+)?(?:\[)?(b\d{1,5}-lot\d+\.\d+(?:__[a-z0-9_-]+__\d{8}T\d{6})?)(?:\])?(?:\s+\[[a-z0-9_-]+\])?(?::|\s|$)")
_LOT_SUFFIX_RE = re.compile(r"_lot(\d+)(?:\.(\d+))?$")


def get_latest_doc_version(docs_dir: Path = Path("docs")) -> str:
    if not docs_dir.exists():
        return "v0.00"
    if (docs_dir / "ssot").is_dir():
        return "ssot"
    versions = sorted(
        [d.name for d in docs_dir.iterdir() if d.is_dir() and _DOC_VER_RE.match(d.name)],
        key=lambda v: [int(x) for x in v.lstrip("v").split(".")],
    )
    return versions[-1] if versions else "v0.00"


def resolve_ssot_dir(root_dir: Path = Path(".")) -> Path:
    docs_dir = Path(root_dir) / "docs"
    ssot_dir = docs_dir / "ssot"
    if ssot_dir.is_dir():
        return ssot_dir
    if docs_dir.is_dir():
        versions = sorted(
            [d.name for d in docs_dir.iterdir() if d.is_dir() and _DOC_VER_RE.match(d.name)],
            key=lambda v: [int(x) for x in v.lstrip("v").split(".")],
        )
        if versions:
            return docs_dir / versions[-1]
    return ssot_dir


def resolve_current_build_id(
    root_dir: Path = Path("."),
    batch_dir: Optional[Path] = None,
) -> str:
    env_bid = os.environ.get("GEO_ETL_BUILD_ID", "").strip()
    if env_bid:
        return env_bid
    if batch_dir is not None:
        plan_path = Path(batch_dir) / "batch_plan.yaml"
        if plan_path.is_file():
            try:
                plan = yaml.safe_load(plan_path.read_text(encoding="utf-8"))
                if isinstance(plan, dict):
                    plan_bid = str(plan.get("build_id") or "").strip()
                    if plan_bid:
                        return plan_bid
            except (OSError, yaml.YAMLError):
                pass
    q_path = Path(root_dir) / "data/batches/batch_queue.parquet"
    if q_path.is_file():
        try:
            rows: List[Dict[str, Any]] = pq.read_table(q_path).to_pylist()
            sorted_rows = sorted(
                rows,
                key=lambda r: (
                    float(r.get("queue_rank") or 0.0),
                    int(r.get("lot") or 0),
                    int(r.get("lot_minor") or 0),
                    str(r.get("queued_at") or ""),
                    str(r.get("batch_id") or ""),
                ),
            )
            selected: Optional[Tuple[int, Dict[str, Any]]] = None
            if batch_dir is not None:
                b_name = Path(batch_dir).name
                for idx, r in enumerate(sorted_rows, start=1):
                    if str(r.get("batch_id") or "") == b_name:
                        selected = (idx, r)
                        break
            if selected is None:
                running = [
                    (idx, r)
                    for idx, r in enumerate(sorted_rows, start=1)
                    if str(r.get("status") or "") == "RUNNING"
                ]
                done = [
                    (idx, r)
                    for idx, r in enumerate(sorted_rows, start=1)
                    if str(r.get("status") or "") == "DONE"
                ]
                if running:
                    selected = running[-1]
                elif done:
                    selected = done[-1]
            if selected is not None:
                rank, row = selected
                existing_bid = str(row.get("build_id") or "").strip()
                if existing_bid:
                    return existing_bid
                lot_raw = row.get("lot")
                minor_raw = row.get("lot_minor")
                lot_num = int(lot_raw) if lot_raw is not None and str(lot_raw).strip() != "" else 0
                lot_min = (
                    int(minor_raw) if minor_raw is not None and str(minor_raw).strip() != "" else 0
                )
                if lot_num == 0:
                    m_lot = _LOT_SUFFIX_RE.search(str(row.get("batch_id") or ""))
                    if m_lot:
                        lot_num = int(m_lot.group(1))
                        lot_min = int(m_lot.group(2) or 0)
                return f"b{rank}-lot{lot_num}.{lot_min}"
        except (OSError, pa.ArrowInvalid, ValueError, KeyError, TypeError):
            pass
    try:
        proc = subprocess.run(
            ["git", "log", "-1", "--format=%s"],
            cwd=str(root_dir),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            m_git = _GIT_BUILD_ID_RE.match(proc.stdout.strip())
            if m_git:
                return m_git.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return "b0-lot0.0"


def build_consolidated_yaml(yaml_dir: Path, array_key: str) -> Dict[str, Any]:
    consolidated: Dict[str, Any] = {array_key: []}
    if not yaml_dir.exists():
        return consolidated
    for yf in sorted(yaml_dir.rglob("*.yaml")):
        data = yaml.safe_load(yf.read_text(encoding="utf-8"))
        if not data:
            continue
        if "document" in data and (
            yf.name.startswith("00_")
            or yf.stem in ("pre_flight", "document")
            or "document" not in consolidated
        ):
            doc_meta = data["document"].copy()
            if "title" in doc_meta and " - " in doc_meta["title"]:
                doc_meta["title"] = doc_meta["title"].split(" - ")[0]
            consolidated["document"] = doc_meta
        if array_key in data and isinstance(data[array_key], list):
            consolidated[array_key].extend(data[array_key])
    if array_key == "steps" and consolidated[array_key]:
        from config.settings import CONFIG
        from core.utils.dag.dag_registry import get_dag_spec, list_registered_dags

        dag_rank: Dict[str, int] = {"global": 0}
        stage_order_map: Dict[str, Tuple[str, int, int]] = {"pre_flight": ("global", 0, -1)}
        for rank_idx, d_name in enumerate(list_registered_dags(CONFIG), start=1):
            dag_rank[d_name] = rank_idx
            spec = get_dag_spec(CONFIG, d_name)
            for pos, entry in enumerate(spec["execution_order"]):
                stage_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
                stage_order_map[stage_id] = (d_name, rank_idx, pos)
        for step in consolidated[array_key]:
            step_id = str(step.get("id", ""))
            if not str(step.get("dag", "")).strip():
                if step_id == "pre_flight":
                    step["dag"] = "global"
                elif step_id in stage_order_map:
                    step["dag"] = stage_order_map[step_id][0]
                else:
                    step["dag"] = "iso"
        consolidated[array_key].sort(
            key=lambda s: (
                dag_rank.get(str(s.get("dag", "")), 999),
                stage_order_map[str(s.get("id", ""))][2]
                if str(s.get("id", "")) in stage_order_map
                else 999,
                str(s.get("id", "")),
            )
        )
    return consolidated