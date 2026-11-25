# core/utils/geometry/halo_envelope.py

import csv
import math
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Set

ALLOWED_METRIC_CRS: FrozenSet[str] = frozenset({"EPSG:3812", "EPSG:3035"})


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


def load_perimeter_spec(config: Mapping[str, Any], toi_slug: str) -> Optional[Dict[str, Any]]:
    """[GLOBAL-DEF-TOI] & [GLOBAL-ARC-25] Loads and validates a declarative perimeter row from perimeters_toi_cfg.csv."""
    if "global.perimeters_toi_cfg_csv" not in config:
        return None
    csv_path = Path(str(config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'"))
    if not csv_path.is_file():
        raise FileNotFoundError(
            f"[GLOBAL-ARC-25] [GLOBAL-DEF-TOI] Configured perimeters_toi_cfg_csv not found: '{csv_path.as_posix()}'."
        )
    target_slug = toi_slug.strip()
    lines = [
        ln for ln in csv_path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    for raw in csv.DictReader(lines):
        slug = raw["toi_slug"].strip()
        if slug != target_slug:
            continue
        enabled = raw["enabled"].strip().lower() == "true"
        if not enabled:
            return None
        min_lon = float(raw["min_lon"].strip())
        min_lat = float(raw["min_lat"].strip())
        max_lon = float(raw["max_lon"].strip())
        max_lat = float(raw["max_lat"].strip())
        active_countries_pipe = raw["active_countries_pipe"].strip()
        default_country_iso2 = raw["default_country_iso2"].strip()
        default_region_scope = raw["default_region_scope"].strip()
        metric_crs = raw["metric_crs"].strip()
        if metric_crs not in ALLOWED_METRIC_CRS:
            raise ValueError(
                f"[GLOBAL-ARC-10] [GLOBAL-DEF-TOI] Unsupported metric_crs '{metric_crs}' for perimeter '{slug}'."
            )
        halo_buffer_km = float(raw["halo_buffer_km"].strip())
        if halo_buffer_km < 0.0:
            raise ValueError(
                f"[GLOBAL-DEF-TOI] Negative halo_buffer_km={halo_buffer_km} for perimeter '{slug}'."
            )
        return {
            "toi_slug": slug,
            "min_lon": min_lon,
            "min_lat": min_lat,
            "max_lon": max_lon,
            "max_lat": max_lat,
            "bbox": [min_lon, min_lat, max_lon, max_lat],
            "active_countries_pipe": active_countries_pipe,
            "active_countries": [c.strip() for c in active_countries_pipe.split("|") if c.strip()],
            "default_country_iso2": default_country_iso2,
            "default_region_scope": default_region_scope,
            "metric_crs": metric_crs,
            "halo_buffer_km": halo_buffer_km,
            "central_hub_lat": float(raw["central_hub_lat"].strip()),
            "central_hub_lon": float(raw["central_hub_lon"].strip()),
            "valhalla_probe_origin_lat": float(raw["valhalla_probe_origin_lat"].strip()),
            "valhalla_probe_origin_lon": float(raw["valhalla_probe_origin_lon"].strip()),
            "valhalla_probe_target_lat": float(raw["valhalla_probe_target_lat"].strip()),
            "valhalla_probe_target_lon": float(raw["valhalla_probe_target_lon"].strip()),
            "osm_bundle_id": raw["osm_bundle_id"].strip(),
            "default_gtfs_profile": raw["default_gtfs_profile"].strip(),
            "enabled": enabled,
        }
    return None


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
