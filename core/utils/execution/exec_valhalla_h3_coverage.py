# core/utils/execution/exec_valhalla_h3_coverage.py

import logging
from typing import Any, List, Mapping, Optional, Tuple

import shapely.geometry
import shapely.wkt

from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_valhalla_h3_partitions import compute_required_h3_res6
from core.utils.geometry.halo_envelope import compute_halo_bbox, load_perimeter_spec

logger = logging.getLogger(__name__)


def resolve_profile_polygon_wkt(
    config: Mapping[str, Any],
    profile_id_override: Optional[str] = None,
) -> Tuple[str, str]:
    """[REG-VAL-11] [REG-GEN-DAT-01] Resolves active GTFS profile ID and validates its prune polygon WKT."""
    norm_prof = (
        profile_id_override.strip().strip('"').strip("'")
        if (profile_id_override is not None and profile_id_override.strip())
        else None
    )
    prof = resolve_active_gtfs_profile(config, profile_id_override=norm_prof)
    pid = str(prof["profile_id"]).strip()
    wkt_str = str(prof["polygon_wkt"]).strip()
    if not wkt_str:
        logger.error(f"[REG-VAL-11] [REG-GEN-DAT-01] Empty prune polygon_wkt for GTFS profile '{pid}'.")
        raise ValueError(f"[REG-VAL-11] [REG-GEN-DAT-01] Empty prune polygon_wkt for GTFS profile '{pid}'.")
    try:
        geom = shapely.wkt.loads(wkt_str)
    except Exception as exc:
        logger.error(f"[REG-VAL-11] [REG-GEN-DAT-01] Invalid prune polygon_wkt for GTFS profile '{pid}': {exc}")
        raise ValueError(
            f"[REG-VAL-11] [REG-GEN-DAT-01] Invalid prune polygon_wkt for GTFS profile '{pid}': {exc}"
        ) from exc
    if geom.is_empty or not geom.is_valid:
        logger.error(f"[REG-VAL-11] [REG-GEN-DAT-01] Empty or invalid prune polygon geometry for GTFS profile '{pid}'.")
        raise ValueError(
            f"[REG-VAL-11] [REG-GEN-DAT-01] Empty or invalid prune polygon geometry for GTFS profile '{pid}'."
        )
    return pid, wkt_str


def compute_profile_required_h3_res6(
    config: Mapping[str, Any],
    profile_id_override: Optional[str] = None,
) -> List[str]:
    """[REG-VAL-11] Computes sorted H3 Res 6 tiles (p6(r8) U p6(r9)) covering a GTFS profile's real prune polygon."""
    _, polygon_wkt = resolve_profile_polygon_wkt(config, profile_id_override=profile_id_override)
    return compute_required_h3_res6(polygon_wkt)


def compute_toi_required_h3_res6(
    config: Mapping[str, Any],
    toi_slug: Optional[str] = None,
    profile_id_override: Optional[str] = None,
) -> List[str]:
    """[REG-VAL-11] [GLOBAL-ARC-14] Computes H3 Res 6 tiles for a TOI halo BBOX clipped to the GTFS profile polygon."""
    target_slug = (
        toi_slug if toi_slug is not None else str(config["global.active_toi"])
    ).strip().strip('"').strip("'")
    if not target_slug:
        logger.error("[REG-VAL-11] [GLOBAL-ARC-14] Empty toi_slug provided to compute_toi_required_h3_res6.")
        raise ValueError("[REG-VAL-11] [GLOBAL-ARC-14] Empty toi_slug provided to compute_toi_required_h3_res6.")

    spec = load_perimeter_spec(config, target_slug, require_enabled=False)
    if spec is not None:
        raw_bbox = [float(v) for v in spec["bbox"]]
        halo_km = float(spec["halo_buffer_km"])
    else:
        toi_key = f"global.toi_{target_slug}"
        if toi_key not in config:
            logger.error(
                f"[REG-VAL-11] [GLOBAL-ARC-14] Unknown TOI '{target_slug}': "
                f"not declared in perimeters_toi_cfg.csv and missing '{toi_key}'."
            )
            raise ValueError(
                f"[REG-VAL-11] [GLOBAL-ARC-14] Unknown TOI '{target_slug}': "
                f"not declared in perimeters_toi_cfg.csv and missing '{toi_key}'."
            )
        raw_bbox = [float(v) for v in config[toi_key]]
        halo_km = float(config["global.halo_buffer_km"])

    halo_bbox = compute_halo_bbox(raw_bbox, halo_km)
    pid, polygon_wkt = resolve_profile_polygon_wkt(config, profile_id_override=profile_id_override)
    clipped_geom = shapely.geometry.box(*halo_bbox).intersection(shapely.wkt.loads(polygon_wkt))
    if clipped_geom.is_empty or clipped_geom.area <= 0.0:
        logger.error(
            f"[REG-VAL-11] [GLOBAL-ARC-14] TOI '{target_slug}' (halo_bbox={halo_bbox}) "
            f"is disjoint from GTFS profile '{pid}' prune polygon."
        )
        raise ValueError(
            f"[REG-VAL-11] [GLOBAL-ARC-14] TOI '{target_slug}' (halo_bbox={halo_bbox}) "
            f"is disjoint from GTFS profile '{pid}' prune polygon."
        )
    return compute_required_h3_res6(clipped_geom.wkt)
