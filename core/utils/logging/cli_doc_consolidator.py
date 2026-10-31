# core/utils/logging/cli_doc_consolidator.py
# VERSION ID: 01

from pathlib import Path
import re
from typing import Any, Dict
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

        exec_order = CONFIG["dag.execution_order"] if "dag.execution_order" in CONFIG else []
        order_map: Dict[str, int] = {"pre_flight": -1}
        for pos, entry in enumerate(exec_order):
            dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
            order_map[dag_id] = pos
            order_map[dag_id.split("__", 1)[-1]] = pos
        consolidated[array_key].sort(
            key=lambda s: order_map.get(
                str(s.get("id", "")),
                order_map.get(str(s.get("id", "")).split("__", 1)[-1], 999),
            )
        )
    return consolidated