# core/utils/config/toi_ring_resolver.py

import re
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

import h3.api.basic_int as h3_int
import shapely.geometry
import shapely.wkt

_TOI_RING_SLUG_RE = re.compile(r"^([a-z0-9_]+)_ring(\d+)_res6$")
_DEFAULT_RING_KS: Tuple[int, ...] = (1, 2, 3)
_DEFAULT_RING_SUFFIX_PATTERN = "{base}_ring{k}_res6"
_TYPOLOGY_PREFIX = "perimeters_toi.typologies."
_REQUIRED_TYPOLOGY_KEYS: Tuple[str, ...] = (
    "typology",
    "language_zone",
    "overture_dataset",
    "ring_overture_dataset",
    "cousins",
)
VALID_TOI_TYPOLOGIES: FrozenSet[str] = frozenset({
    "metropolis",
    "port",
    "airport",
    "river_valley",
    "midsize_city",
    "periurban",
    "rural",
    "crossborder",
    "corridor",
})


def parse_toi_ring_slug(
    toi_slug: str,
    config: Optional[Mapping[str, Any]] = None,
) -> Optional[Tuple[str, int]]:
    """[GLOBAL-DEF-TOI] Parses '<base>_ring<k>_res6' slugs and validates k against perimeters_toi.ring_ks."""
    clean_slug = str(toi_slug).strip().strip('"').strip("'")
    match = _TOI_RING_SLUG_RE.match(clean_slug)
    if match is None:
        return None
    base_slug, k_val = match.group(1), int(match.group(2))
    if base_slug.endswith("_res6") or _TOI_RING_SLUG_RE.match(base_slug) is not None:
        raise ValueError(
            f"[GLOBAL-DEF-TOI] Nested ring TOI slug is forbidden: '{clean_slug}'."
        )
    allowed_raw = (
        config["perimeters_toi.ring_ks"]
        if (config is not None and "perimeters_toi.ring_ks" in config)
        else _DEFAULT_RING_KS
    )
    allowed_ks = tuple(int(v) for v in allowed_raw)
    if k_val not in allowed_ks:
        raise ValueError(
            f"[GLOBAL-DEF-TOI] Ring order k={k_val} in '{clean_slug}' is outside allowed ring_ks={list(allowed_ks)}."
        )
    pattern = (
        str(config["perimeters_toi.ring_suffix_pattern"]).strip().strip('"').strip("'")
        if (config is not None and "perimeters_toi.ring_suffix_pattern" in config)
        else _DEFAULT_RING_SUFFIX_PATTERN
    )
    if pattern.format(base=base_slug, k=k_val) != clean_slug:
        raise ValueError(
            f"[GLOBAL-DEF-TOI] Ring TOI slug '{clean_slug}' does not match ring_suffix_pattern '{pattern}'."
        )
    return base_slug, k_val


def compute_ring_res6_tiles_and_bbox(
    config: Mapping[str, Any],
    base_bbox: Sequence[float],
    ring_k: int,
    profile_id_override: Optional[str] = None,
) -> Tuple[List[str], List[float]]:
    """[GLOBAL-DEF-TOI] [REG-VAL-11] Computes H3 Res 6 k-ring tile set S_k and its exact enclosing WGS84 BBOX."""
    allowed_raw = (
        config["perimeters_toi.ring_ks"]
        if "perimeters_toi.ring_ks" in config
        else _DEFAULT_RING_KS
    )
    allowed_ks = tuple(int(v) for v in allowed_raw)
    k_int = int(ring_k)
    if k_int not in allowed_ks:
        raise ValueError(
            f"[GLOBAL-DEF-TOI] Ring order k={k_int} is outside allowed ring_ks={list(allowed_ks)}."
        )
    if len(base_bbox) != 4:
        raise ValueError(
            f"[GLOBAL-DEF-TOI] Expected 4-element base_bbox, got {len(base_bbox)}."
        )
    min_lon, min_lat, max_lon, max_lat = [float(v) for v in base_bbox]
    if min_lon >= max_lon or min_lat >= max_lat:
        raise ValueError(
            f"[GLOBAL-DEF-TOI] Invalid base_bbox ordering: {[min_lon, min_lat, max_lon, max_lat]}."
        )
    from core.utils.execution.exec_valhalla_h3_coverage import (
        compute_profile_required_h3_res6,
        resolve_profile_polygon_wkt,
    )
    from core.utils.execution.exec_valhalla_h3_partitions import compute_required_h3_res6

    clip_to_profile = (
        bool(config["perimeters_toi.ring_clip_to_profile"])
        if "perimeters_toi.ring_clip_to_profile" in config
        else True
    )
    has_profile_cfg = (
        "global.gtfs_profiles_cfg_csv" in config
        and (profile_id_override is not None or "global.active_gtfs_profile" in config)
    )
    if clip_to_profile and has_profile_cfg:
        pid, poly_wkt = resolve_profile_polygon_wkt(config, profile_id_override=profile_id_override)
        clipped = shapely.geometry.box(min_lon, min_lat, max_lon, max_lat).intersection(
            shapely.wkt.loads(poly_wkt)
        )
        if clipped.is_empty or clipped.area <= 0.0:
            raise ValueError(
                f"[GLOBAL-DEF-TOI] Base BBOX {[min_lon, min_lat, max_lon, max_lat]} is disjoint from GTFS profile '{pid}'."
            )
        s0_tiles = compute_required_h3_res6(clipped.wkt)
        profile_tiles = set(compute_profile_required_h3_res6(config, profile_id_override=profile_id_override))
        dilated = {
            h3_int.int_to_str(nb)
            for cell_hex in s0_tiles
            for nb in h3_int.grid_disk(h3_int.str_to_int(cell_hex), k_int)
        }
        tiles_k = sorted(dilated & profile_tiles)
    else:
        s0_tiles = compute_required_h3_res6([min_lon, min_lat, max_lon, max_lat])
        tiles_k = sorted({
            h3_int.int_to_str(nb)
            for cell_hex in s0_tiles
            for nb in h3_int.grid_disk(h3_int.str_to_int(cell_hex), k_int)
        })
    if not tiles_k:
        raise ValueError(
            f"[GLOBAL-DEF-TOI] Empty H3 Res 6 tile set for ring_k={k_int} and base_bbox={[min_lon, min_lat, max_lon, max_lat]}."
        )
    lons: List[float] = []
    lats: List[float] = []
    for cell_hex in tiles_k:
        for lat_v, lon_v in h3_int.cell_to_boundary(h3_int.str_to_int(cell_hex)):
            lats.append(float(lat_v))
            lons.append(float(lon_v))
    ring_bbox = [round(min(lons), 6), round(min(lats), 6), round(max(lons), 6), round(max(lats), 6)]
    return tiles_k, ring_bbox


def resolve_toi_ring_spec(
    config: Mapping[str, Any],
    toi_slug: str,
    require_enabled: bool = True,
    profile_id_override: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """[GLOBAL-DEF-TOI] Resolves a dynamic '<base>_ring<k>_res6' perimeter spec from its CSV base TOI."""
    parsed = parse_toi_ring_slug(toi_slug, config=config)
    if parsed is None:
        return None
    base_slug, ring_k = parsed
    from core.utils.config.ssot_footprint_resolver import resolve_toi_context

    base_spec = resolve_toi_context(config, toi_slug=base_slug, require_enabled=require_enabled)
    if base_spec is None:
        if require_enabled:
            raise ValueError(
                f"[GLOBAL-DEF-TOI] Unknown base TOI '{base_slug}' for ring perimeter '{toi_slug}'."
            )
        return None
    tiles_k, ring_bbox = compute_ring_res6_tiles_and_bbox(
        config,
        base_spec["bbox"],
        ring_k,
        profile_id_override=profile_id_override,
    )
    clean_slug = str(toi_slug).strip().strip('"').strip("'")
    spec: Dict[str, Any] = dict(base_spec)
    spec["toi_slug"] = clean_slug
    spec["base_toi_slug"] = base_slug
    spec["ring_k"] = ring_k
    spec["min_lon"], spec["min_lat"], spec["max_lon"], spec["max_lat"] = ring_bbox
    spec["bbox"] = ring_bbox
    spec["h3_res6_tiles"] = tiles_k
    spec["halo_buffer_km"] = 0.0
    catalog = load_toi_typology_catalog(config)
    if base_slug in catalog:
        spec["ring_overture_dataset"] = catalog[base_slug]["ring_overture_dataset"]
    return spec


def load_toi_typology_catalog(config: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """[GLOBAL-DEF-TOI] Extracts and strictly validates all [perimeters_toi.typologies] entries from config."""
    catalog: Dict[str, Dict[str, Any]] = {}
    for key, raw_val in sorted(config.items()):
        if not str(key).startswith(_TYPOLOGY_PREFIX):
            continue
        slug = str(key)[len(_TYPOLOGY_PREFIX):].strip()
        if not slug:
            raise ValueError(f"[GLOBAL-DEF-TOI] Empty TOI slug in typology key '{key}'.")
        if not isinstance(raw_val, Mapping):
            raise ValueError(
                f"[GLOBAL-DEF-TOI] Malformed typology entry for '{slug}': expected dict, got {type(raw_val).__name__}."
            )
        missing = [req for req in _REQUIRED_TYPOLOGY_KEYS if req not in raw_val]
        if missing:
            raise ValueError(
                f"[GLOBAL-DEF-TOI] Typology entry for '{slug}' missing required keys: {missing}."
            )
        typology = str(raw_val["typology"]).strip()
        if typology not in VALID_TOI_TYPOLOGIES:
            raise ValueError(
                f"[GLOBAL-DEF-TOI] Invalid typology '{typology}' for '{slug}'; expected one of {sorted(VALID_TOI_TYPOLOGIES)}."
            )
        lang_zone = str(raw_val["language_zone"]).strip()
        ov_ds = str(raw_val["overture_dataset"]).strip()
        ring_ds = str(raw_val["ring_overture_dataset"]).strip()
        if not lang_zone or not ov_ds or not ring_ds:
            raise ValueError(
                f"[GLOBAL-DEF-TOI] Empty string field in typology entry for '{slug}'."
            )
        raw_cousins = raw_val["cousins"]
        if not isinstance(raw_cousins, list) or not all(isinstance(c, str) and c.strip() for c in raw_cousins):
            raise ValueError(
                f"[GLOBAL-DEF-TOI] Invalid cousins list for '{slug}': expected List[str] of non-empty slugs."
            )
        catalog[slug] = {
            "typology": typology,
            "language_zone": lang_zone,
            "overture_dataset": ov_ds,
            "ring_overture_dataset": ring_ds,
            "cousins": [c.strip() for c in raw_cousins],
        }
    return catalog
