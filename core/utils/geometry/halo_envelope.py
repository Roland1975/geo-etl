# core/utils/geometry/halo_envelope.py

import csv
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from core.utils.config.ssot_footprint_resolver import ALLOWED_METRIC_CRS, resolve_toi_context

__all__ = ["ALLOWED_METRIC_CRS", "compute_halo_bbox", "load_perimeter_spec", "list_perimeter_slugs"]


def compute_halo_bbox(toi_bbox: Sequence[float], halo_buffer_km: float) -> List[float]:
    """[GLOBAL-DEF-TOI] Expands a WGS84 (OGC:CRS84) BBOX [min_lon, min_lat, max_lon, max_lat] by halo_buffer_km."""
    if len(toi_bbox) != 4:
        raise ValueError(f"[GLOBAL-DEF-TOI] Expected 4-element BBOX [min_lon, min_lat, max_lon, max_lat], got {len(toi_bbox)}.")
    halo_km = float(halo_buffer_km)
    if halo_km < 0.0:
        raise ValueError(f"[GLOBAL-DEF-TOI] Negative halo_buffer_km={halo_km} is forbidden (must be >= 0.0).")
    min_lon, min_lat, max_lon, max_lat = [float(v) for v in toi_bbox]
    if halo_km == 0.0:
        return [min_lon, min_lat, max_lon, max_lat]
    lat_mid = 0.5 * (min_lat + max_lat)
    d_lat = halo_km / 111.132
    d_lon = halo_km / (111.320 * math.cos(math.radians(lat_mid)))
    return [min_lon - d_lon, min_lat - d_lat, max_lon + d_lon, max_lat + d_lat]


def load_perimeter_spec(
    config: Mapping[str, Any],
    toi_slug: str,
    require_enabled: bool = True,
) -> Optional[Dict[str, Any]]:
    """[GLOBAL-DEF-TOI] & [GLOBAL-ARC-25] Delegates perimeter resolution to canonical resolve_toi_context()."""
    return resolve_toi_context(config, toi_slug=toi_slug, require_enabled=require_enabled)


def list_perimeter_slugs(root_dir: Path = Path(".")) -> Set[str]:
    """[GLOBAL-DEF-TOI] Returns all declared toi_slug values from config/csv/perimeters_toi_cfg.csv."""
    csv_path = root_dir / "config/csv/perimeters_toi_cfg.csv"
    if not csv_path.is_file():
        csv_path = Path("config/csv/perimeters_toi_cfg.csv")
    if not csv_path.is_file():
        return set()
    lines = [
        ln for ln in csv_path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    return {raw["toi_slug"].strip() for raw in csv.DictReader(lines) if raw["toi_slug"].strip()}
