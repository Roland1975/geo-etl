# core/utils/geometry/halo_envelope.py

import csv
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple
import pyproj

from core.utils.config.ssot_footprint_resolver import ALLOWED_METRIC_CRS, resolve_toi_context

_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_IDENT_RE = re.compile(r"^[A-Za-z0-9_]+$")

__all__ = [
    "ALLOWED_METRIC_CRS",
    "compute_halo_bbox",
    "load_perimeter_spec",
    "list_perimeter_slugs",
    "parse_map_view_overrides",
]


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


def parse_map_view_overrides(
    raw_spec: str,
    metric_crs: str,
    aspect_ratio: float = 780.0 / 462.0,
) -> Dict[Tuple[str, str], Tuple[float, float, float, float]]:
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Fail-Fast parses OGC:CRS84 map_view overrides into metric_crs bounds."""
    ar = float(aspect_ratio)
    if not math.isfinite(ar) or ar <= 0.0:
        raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid aspect_ratio for map_view override: {aspect_ratio!r}.")
    spec_s = str(raw_spec).strip().strip('"').strip("'")
    clean_crs = str(metric_crs).strip().strip('"').strip("'")
    if not clean_crs or _BANNED_CRS_RE.search(clean_crs):
        raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] Invalid or banned metric_crs for map_view override: {metric_crs!r}.")
    if not spec_s:
        return {}
    if _BANNED_CRS_RE.search(spec_s):
        raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in map_view override: {raw_spec!r}.")
    try:
        tf = pyproj.Transformer.from_crs("OGC:CRS84", clean_crs, always_xy=True)
    except Exception as exc:
        raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-27] Failed to initialize OGC:CRS84 -> '{clean_crs}' transformer: {exc}") from exc
    entries = [tok.strip() for tok in spec_s.split(";") if tok.strip()]
    if not entries:
        raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Empty or malformed map_view override: {raw_spec!r}.")
    overrides: Dict[Tuple[str, str], Tuple[float, float, float, float]] = {}
    for item in entries:
        parts = item.split(":")
        if len(parts) != 3:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid map_view item '{item}' (expected 'route_id:qid:min_lon,min_lat,max_lon,max_lat').")
        r_id, q_id, bbox_raw = (p.strip() for p in parts)
        if not _IDENT_RE.fullmatch(r_id) or not _IDENT_RE.fullmatch(q_id):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid route_id/qid identifier in map_view item '{item}'.")
        if (r_id, q_id) in overrides:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Duplicate map_view override key '{r_id}:{q_id}'.")
        coords_s = [c.strip() for c in bbox_raw.split(",")]
        if len(coords_s) != 4:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid BBOX in map_view item '{item}' (expected 4 OGC:CRS84 floats).")
        try:
            lo0, la0, lo1, la1 = (float(c) for c in coords_s)
        except ValueError as exc:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Non-numeric BBOX coordinate in map_view item '{item}': {exc}") from exc
        if not all(math.isfinite(v) for v in (lo0, la0, lo1, la1)) or not (-180.0 <= lo0 < lo1 <= 180.0) or not (-90.0 <= la0 < la1 <= 90.0):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] Out-of-range OGC:CRS84 BBOX in map_view item '{item}'.")
        proj_pts = [tf.transform(cx, cy) for cx, cy in ((lo0, la0), (lo1, la0), (lo1, la1), (lo0, la1))]
        xs, ys = [float(p[0]) for p in proj_pts], [float(p[1]) for p in proj_pts]
        min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
        if not all(math.isfinite(v) for v in (min_x, max_x, min_y, max_y)) or max_x <= min_x or max_y <= min_y:
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Degenerate projected BBOX in map_view item '{item}'.")
        sx, sy = max(1.0, max_x - min_x), max(1.0, max_y - min_y)
        if sx / sy < ar:
            mx_c, hx_c = (min_x + max_x) * 0.5, sy * ar * 0.5
            min_x, max_x = mx_c - hx_c, mx_c + hx_c
        else:
            my_c, hy_c = (min_y + max_y) * 0.5, (sx / ar) * 0.5
            min_y, max_y = my_c - hy_c, my_c + hy_c
        overrides[(r_id, q_id)] = (min_x, max_x, min_y, max_y)
    return overrides
