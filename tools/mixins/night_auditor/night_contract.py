# tools/mixins/night_auditor/night_contract.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict
import yaml

DEFAULT_AGY_MODEL = "gemini-4-argon-high"
DEFAULT_AGY_EFFORT = "high"
VALID_EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_MISSIONS_DIR = Path("config/nights_missions")


def load_night_missions_contract(
    missions_dir: Path = DEFAULT_MISSIONS_DIR,
) -> Dict[str, Any]:
    """
    [TOOL-DEVEX-04] & [GLOBAL-ARC-30] Loads and merges fractal night mission YAML contracts.
    """
    if not missions_dir.exists() or not missions_dir.is_dir():
        raise FileNotFoundError(f"[GLOBAL-ARC-30] Missing: {missions_dir.as_posix()}")
    yaml_files = sorted(missions_dir.glob("*.yaml"))
    if not yaml_files:
        raise FileNotFoundError(f"[GLOBAL-ARC-30] Empty: {missions_dir.as_posix()}")

    out: Dict[str, Any] = {"defaults": {}, "missions": {}, "_source_files": {}}
    for yf in yaml_files:
        data = yaml.safe_load(yf.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        if "document" in data and "document" not in out:
            out["document"] = data["document"]
        if isinstance(data.get("defaults"), dict):
            out["defaults"].update(data["defaults"])
            out["_source_files"]["defaults"] = yf
        for m_id, m_cfg in (data.get("missions") or {}).items():
            out["missions"][m_id] = m_cfg
            out["_source_files"][m_id] = yf

    if not out["defaults"] or not out["missions"]:
        raise ValueError(f"[GLOBAL-ARC-30] Incomplete: {missions_dir.as_posix()}")
    return out