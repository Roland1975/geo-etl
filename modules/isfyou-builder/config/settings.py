# config/settings.py

import configparser
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_PORTAL_INI: str = "config/ini/portal_build.ini"


class StrictConfig(dict):
    """[BUILDER-ARCH-01] Fail-Fast dictionary forbidding permissive .get() lookups."""

    def __getitem__(self, key: str) -> Any:
        if not super().__contains__(key):
            raise KeyError(
                f"[BUILDER-ARCH-01] Missing required configuration key: '{key}'."
            )
        return super().__getitem__(key)

    def get(self, key: Any, default: Any = None) -> Any:
        raise AttributeError(
            f"[BUILDER-ARCH-01] Permissive config.get('{key}') is forbidden; use strict config['{key}']."
        )


def _coerce_value(raw: str) -> Any:
    cleaned = raw.strip()
    low = cleaned.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if cleaned.isdigit() or (cleaned.startswith("-") and cleaned[1:].isdigit()):
        return int(cleaned)
    return cleaned


def load_config(
    root_dir: Path = Path("."),
    ini_rel_path: Optional[str] = None,
) -> StrictConfig:
    """[BUILDER-ARCH-01] [BUILDER-SITE-02] Strictly loads config/ini/portal_build.ini into StrictConfig."""
    ini_path = (Path(root_dir) / (ini_rel_path or DEFAULT_PORTAL_INI)).resolve()
    if not ini_path.is_file():
        raise FileNotFoundError(
            f"[BUILDER-ARCH-01] Missing portal build configuration file: '{ini_path.as_posix()}'."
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
            f"[BUILDER-ARCH-01] Configuration file '{ini_path.as_posix()}' contains zero keys."
        )
    return StrictConfig(flat)
