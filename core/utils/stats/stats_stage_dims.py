# core/utils/stats/stats_stage_dims.py
# VERSION ID: 01

from typing import Any, Dict, List, Optional

from config.settings import CONFIG
from core.utils.stats.stats_config_dims import _extract_dict_dims


def get_stage_dimensions(config: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
    return _extract_dict_dims(config, "global.cube_stage_dimensions")


def get_stage_cube_dimensions(config: Optional[Dict[str, Any]], stage_id: str) -> List[str]:
    cfg = config if config is not None else CONFIG
    stage_key = f"{stage_id}.cube_dimensions"
    if stage_key in cfg:
        raw_stage = cfg[stage_key]
        if not isinstance(raw_stage, list) or not raw_stage:
            raise ValueError(f"[GLOBAL-ARC-25] '{stage_key}' must be a non-empty list.")
        return [str(x) for x in raw_stage[:5]]
    stage_dims = get_stage_dimensions(cfg)
    if stage_id not in stage_dims or not stage_dims[stage_id]:
        raise KeyError(f"[GLOBAL-ARC-25] Missing cube dimensions for stage '{stage_id}'.")
    return [str(x) for x in stage_dims[stage_id][:5]]