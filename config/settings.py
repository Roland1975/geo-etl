# config/settings.py
# VERSION ID: 10

import configparser
import ast
from pathlib import Path
from typing import Any, Optional

# [GLOBAL-ARC-12] Single source of truth for the schemas (Overture Maps + GTFS Transit)
OVERTURE_SCHEMAS = [
    "addresses_address", "base_bathymetry", "base_infrastructure",
    "base_land", "base_land_cover", "base_land_use", "base_water",
    "buildings_building", "buildings_building_part",
    "divisions_division", "divisions_division_area", "divisions_division_boundary",
    "places_place", "transportation_connector", "transportation_segment",
    "transit_stop", "transit_route"
]


class StrictConfig(dict):
    """
    [GLOBAL-ARC-25] Strict Configuration Enforcement.
    Overrides the default dict to forbid permissive .get() and enforce Fail Fast on missing keys.
    """
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

    def __getitem__(self, key: str) -> Any:
        try:
            return super().__getitem__(key)
        except KeyError:
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict Configuration Enforcement: Missing required configuration key '{key}' in INI fragments."
            )

    def get(self, key: str, default: Any = None) -> Any:
        raise AttributeError(
            "[GLOBAL-ARC-25] Permissive .get() is strictly forbidden to prevent silent fallback values. Use direct dictionary access config['key']."
        )


def get_latest_override_file(override_dir: Optional[Path] = None) -> Optional[Path]:
    """
    [GLOBAL-ARC-35] Inspects override/ for *_override.ini files sorted in descending order (reverse=True)
    and returns the most recent override file if any exists.
    """
    target_dir = override_dir if override_dir is not None else (Path(__file__).parent.parent / "override")
    if not target_dir.exists() or not target_dir.is_dir():
        return None
    override_files = sorted(target_dir.glob("*_override.ini"), reverse=True)
    return override_files[0] if override_files else None


def load_config(
    ini_dir_name: str = "ini",
    override_dir_name: Optional[str] = None,
    apply_override: bool = True
) -> StrictConfig:
    """
    [GLOBAL-CFG-1] & [GLOBAL-ARC-35] Dynamically loads all immutable INI files from config/ini/,
    applies the latest non-destructive override/*_override.ini on top if present,
    and maps the merged state to a flat dot-notation StrictConfig dictionary.
    """
    config_dir = Path(__file__).parent / ini_dir_name
    if not config_dir.exists():
        raise FileNotFoundError(f"[GLOBAL-ARC-25] Missing configuration directory: {config_dir}")

    ini_files = sorted(config_dir.glob("*.ini"))
    if not ini_files:
        raise FileNotFoundError(f"[GLOBAL-ARC-25] No INI configuration fragments found in: {config_dir}")

    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    parser.read([str(f) for f in ini_files], encoding="utf-8")

    if apply_override:
        if override_dir_name is not None:
            resolved_override_dir = Path(override_dir_name)
        elif ini_dir_name == "ini":
            resolved_override_dir = Path(__file__).parent.parent / "override"
        else:
            resolved_override_dir = Path(ini_dir_name) / "override"

        latest_override = get_latest_override_file(resolved_override_dir)
        if latest_override is not None:
            parser.read(str(latest_override), encoding="utf-8")

    config_dict = StrictConfig()

    for section in parser.sections():
        for key, value in parser.items(section):
            flat_key = f"{section}.{key}"
            val_str = value.strip()
            val_lower = val_str.lower()

            parsed_val: Any
            if val_lower.startswith("true") and (len(val_lower) == 4 or val_lower[4] in (";", "#", " ")):
                parsed_val = True
            elif val_lower.startswith("false") and (len(val_lower) == 5 or val_lower[5] in (";", "#", " ")):
                parsed_val = False
            else:
                try:
                    parsed_val = ast.literal_eval(val_str)
                except (ValueError, SyntaxError):
                    parsed_val = val_str

            config_dict[flat_key] = parsed_val

    if "global.active_toi" in config_dict:
        active_toi = str(config_dict["global.active_toi"])
        config_dict["global.toi_name"] = active_toi
        toi_key = f"global.toi_{active_toi}"

        if toi_key in config_dict:
            config_dict["global.toi"] = config_dict[toi_key]
        else:
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict Configuration Enforcement: Active TOI '{active_toi}' lacks a defined bounding box key '{toi_key}'."
            )

    if "engine.active_profile" in config_dict:
        active_profile_name = str(config_dict["engine.active_profile"]).lower()
        profile_key = f"engine.profiles.{active_profile_name}"

        if profile_key in config_dict:
            profile = config_dict[profile_key]
            config_dict["global.cpu_max_workers"] = profile["cpu_max_workers"]
            config_dict["global.io_max_workers"] = profile["io_max_workers"]
            config_dict["global.spatial_batch_size_cpu"] = profile["spatial_batch_size_cpu"]
            config_dict["global.spatial_batch_size_io"] = profile["spatial_batch_size_io"]
            config_dict["global.parquet_row_group_size"] = profile["parquet_row_group_size"]
            config_dict["engine.max_memory_per_thread"] = profile["max_memory_per_thread"]
            config_dict["engine.max_memory_global"] = profile["max_memory_global"]

            if "global.max_threads" not in config_dict:
                config_dict["global.max_threads"] = profile["cpu_max_workers"]
        else:
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict Configuration Enforcement: Active profile '{active_profile_name}' lacks a definition in [engine.profiles]."
            )

    return config_dict


CONFIG = load_config()