# config/settings.py
"""[ORCH-ARC-01] Autonomous Fail-Fast INI configuration loader for orchestrator."""

import configparser
from pathlib import Path
import re
from typing import Any, Dict, Optional

DEFAULT_ORCHESTRATOR_INI: str = "config/ini/orchestrator.ini"
DEFAULT_ORCHESTRATOR_ROOT: Path = Path(__file__).resolve().parent.parent

_INT_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_RE = re.compile(
    r"^[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?$|^[+-]?\d+[eE][+-]?\d+$"
)


class StrictConfig(dict):
    """[ORCH-ARC-01] Fail-Fast dictionary forbidding permissive .get() lookups."""

    def __getitem__(self, key: str) -> Any:
        if not super().__contains__(key):
            raise KeyError(
                f"[ORCH-ARC-01] Missing required configuration key: '{key}'."
            )
        return super().__getitem__(key)

    def get(self, key: Any, default: Any = None) -> Any:
        raise AttributeError(
            f"[ORCH-ARC-01] Permissive config.get('{key}') is forbidden; use strict config['{key}']."
        )


def _coerce_value(raw: str) -> Any:
    """[ORCH-ARC-01] Strictly coerces INI string values into bool, int, float, or str."""
    cleaned = raw.strip()
    low = cleaned.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if _INT_RE.match(cleaned):
        return int(cleaned)
    if _FLOAT_RE.match(cleaned):
        return float(cleaned)
    return cleaned


def load_config(
    root_dir: Optional[Path] = None,
    ini_rel_path: Optional[str] = None,
) -> StrictConfig:
    """[ORCH-ARC-01] Strictly loads orchestrator.ini anchored on orchestrator root into StrictConfig."""
    base_dir = Path(root_dir).resolve() if root_dir is not None else DEFAULT_ORCHESTRATOR_ROOT
    ini_path = (base_dir / (ini_rel_path or DEFAULT_ORCHESTRATOR_INI)).resolve()
    if not ini_path.is_file():
        raise FileNotFoundError(
            f"[ORCH-ARC-01] Missing orchestrator configuration file: '{ini_path.as_posix()}'."
        )
    parser = configparser.ConfigParser(inline_comment_prefixes=())
    setattr(parser, "optionxform", str)
    parser.read(ini_path, encoding="utf-8")
    flat: Dict[str, Any] = {}
    for section in parser.sections():
        for key, val in parser.items(section):
            flat[f"{section}.{key}"] = _coerce_value(val)
    if not flat:
        raise ValueError(
            f"[ORCH-ARC-01] Configuration file '{ini_path.as_posix()}' contains zero keys."
        )
    return StrictConfig(flat)


CONFIG: StrictConfig = load_config()
