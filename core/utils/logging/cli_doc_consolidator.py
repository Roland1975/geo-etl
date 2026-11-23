# core/utils/logging/cli_doc_consolidator.py

from pathlib import Path
import re
from typing import Any, Dict, Tuple
import yaml


def get_latest_doc_version(docs_dir: Path = Path("docs")) -> str:
    if not docs_dir.exists():
        return "v0.00"
    versions = sorted(
        [d.name for d in docs_dir.iterdir() if d.is_dir() and re.match(r"^v\d+\.\d+$", d.name)],
        key=lambda v: [int(x) for x in v.lstrip("v").split(".")],
    )
    return versions[-1] if versions else "v0.00"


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