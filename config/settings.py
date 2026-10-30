# config/settings.py
# VERSION ID: 12

import ast
import configparser
from pathlib import Path
from typing import Any, Optional

OVERTURE_SCHEMAS = [
    "addresses_address", "base_bathymetry", "base_infrastructure",
    "base_land", "base_land_cover", "base_land_use", "base_water",
    "buildings_building", "buildings_building_part",
    "divisions_division", "divisions_division_area", "divisions_division_boundary",
    "places_place", "transportation_connector", "transportation_segment",
    "transit_stop", "transit_route",
]


class StrictConfig(dict):
    """[GLOBAL-ARC-25] Strict Configuration Enforcement forbidding .get() and missing keys."""
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

    def __getitem__(self, key: str) -> Any:
        try:
            return super().__getitem__(key)
        except KeyError:
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict Configuration Enforcement: "
                f"Missing required configuration key '{key}' in INI fragments."
            )

    def get(self, key: str, default: Any = None) -> Any:
        raise AttributeError(
            "[GLOBAL-ARC-25] Permissive .get() is strictly forbidden to prevent silent "
            "fallback values. Use direct dictionary access config['key']."
        )


def get_latest_override_file(override_dir: Optional[Path] = None) -> Optional[Path]:
    """[GLOBAL-ARC-35] Returns the most recent override/*_override.ini file if any exists."""
    target = override_dir if override_dir is not None else (Path(__file__).parent.parent / "override")
    if not target.exists() or not target.is_dir():
        return None
    files = sorted(target.glob("*_override.ini"), reverse=True)
    return files[0] if files else None


def load_config(
    ini_dir_name: str = "ini",
    override_dir_name: Optional[str] = None,
    apply_override: bool = True,
) -> StrictConfig:
    """[GLOBAL-CFG-1] & [GLOBAL-ARC-35] Loads INI fragments and latest override into StrictConfig."""
    config_dir = Path(__file__).parent / ini_dir_name
    if not config_dir.exists():
        raise FileNotFoundError(f"[GLOBAL-ARC-25] Missing configuration directory: {config_dir}")
    ini_files = sorted(config_dir.glob("*.ini"))
    if not ini_files:
        raise FileNotFoundError(f"[GLOBAL-ARC-25] No INI fragments found in: {config_dir}")

    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    parser.read([str(f) for f in ini_files], encoding="utf-8")

    if apply_override:
        if override_dir_name is not None:
            ov_dir = Path(override_dir_name)
        elif ini_dir_name == "ini":
            ov_dir = Path(__file__).parent.parent / "override"
        else:
            ov_dir = Path(ini_dir_name) / "override"
        latest_ov = get_latest_override_file(ov_dir)
        if latest_ov is not None:
            parser.read(str(latest_ov), encoding="utf-8")

    cfg = StrictConfig()
    for section in parser.sections():
        for key, value in parser.items(section):
            v_str = value.strip()
            v_low = v_str.lower()
            if v_low.startswith("true") and (len(v_low) == 4 or v_low[4] in (";", "#", " ")):
                parsed: Any = True
            elif v_low.startswith("false") and (len(v_low) == 5 or v_low[5] in (";", "#", " ")):
                parsed = False
            else:
                try:
                    parsed = ast.literal_eval(v_str)
                except (ValueError, SyntaxError):
                    parsed = v_str
            cfg[f"{section}.{key}"] = parsed

    if "global.active_toi" in cfg:
        active_toi = str(cfg["global.active_toi"])
        cfg["global.toi_name"] = active_toi
        toi_key = f"global.toi_{active_toi}"
        if toi_key not in cfg:
            raise KeyError(f"[GLOBAL-ARC-25] Active TOI '{active_toi}' lacks key '{toi_key}'.")
        cfg["global.toi"] = cfg[toi_key]

    if "engine.active_profile" in cfg:
        prof_name = str(cfg["engine.active_profile"]).lower()
        prof_key = f"engine.profiles.{prof_name}"
        if prof_key not in cfg:
            raise KeyError(f"[GLOBAL-ARC-25] Active profile '{prof_name}' missing in [engine.profiles].")
        prof = cfg[prof_key]
        for k in ("cpu_max_workers", "io_max_workers", "spatial_batch_size_cpu", "spatial_batch_size_io", "parquet_row_group_size"):
            cfg[f"global.{k}"] = prof[k]
        cfg["engine.max_memory_per_thread"] = prof["max_memory_per_thread"]
        cfg["engine.max_memory_global"] = prof["max_memory_global"]
        if "global.max_threads" not in cfg:
            cfg["global.max_threads"] = prof["cpu_max_workers"]

    return cfg


CONFIG = load_config()