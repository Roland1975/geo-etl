# core/utils/execution/exec_valhalla_h3_partitions.py

import logging
from pathlib import Path
import re
import threading
from typing import Dict, List, Optional, Sequence, Set, Tuple, Union

import h3.api.basic_int as h3_int
import pyarrow.parquet as pq
import shapely.geometry
import shapely.wkt

from core.udfs.udfs_polyfill_flat import h3_polyfill_udf

logger = logging.getLogger(__name__)

_H3_RES6_HEX_RE = re.compile(r"^[0-9a-f]{15}$")
_H3_RES6_PART_RE = re.compile(
    r"^(?:([0-9a-f]{15})__(?:edges_res11|macro_edges_res9|transit_probes_res9|isochrones_res9|isochrones_shared|isochrones_transit)__[0-9a-f]{8}|h3_res6=([0-9a-f]{15}))\.parquet$"
)
_ALLOWED_ORIGIN_RES = frozenset({7, 8, 9, 10})
_REQUIRED_H3_RES6_CACHE_MAX = 256
_REQUIRED_H3_RES6_CACHE: Dict[bytes, Tuple[str, ...]] = {}
_REQUIRED_H3_RES6_CACHE_LOCK = threading.Lock()


def compute_required_h3_res6(geom_or_bbox: Union[Sequence[float], str]) -> List[str]:
    """[REG-VAL-11] Computes sorted H3 Res 6 partition hex IDs covering p6(r8) U p6(r9) for a WKT or BBOX."""
    if isinstance(geom_or_bbox, str):
        wkt_str = geom_or_bbox.strip()
        if not wkt_str:
            logger.error("[REG-VAL-11] Empty WKT string provided to compute_required_h3_res6.")
            raise ValueError("[REG-VAL-11] Empty WKT string provided to compute_required_h3_res6.")
        try:
            geom = shapely.wkt.loads(wkt_str)
        except Exception as exc:
            logger.error(f"[REG-VAL-11] Invalid WKT geometry provided to compute_required_h3_res6: {exc}")
            raise ValueError(f"[REG-VAL-11] Invalid WKT geometry provided to compute_required_h3_res6: {exc}") from exc
        if geom.is_empty:
            logger.error("[REG-VAL-11] Empty geometry provided to compute_required_h3_res6.")
            raise ValueError("[REG-VAL-11] Empty geometry provided to compute_required_h3_res6.")
    elif isinstance(geom_or_bbox, (list, tuple)) and len(geom_or_bbox) == 4:
        try:
            min_lon, min_lat, max_lon, max_lat = (float(v) for v in geom_or_bbox)
        except (TypeError, ValueError) as exc:
            logger.error(f"[REG-VAL-11] Non-numeric BBOX coordinates provided: {exc}")
            raise ValueError(f"[REG-VAL-11] Non-numeric BBOX coordinates provided: {exc}") from exc
        if not (min_lon < max_lon and min_lat < max_lat):
            logger.error(f"[REG-VAL-11] Inverted or degenerate BBOX bounds: {geom_or_bbox!r}")
            raise ValueError(f"[REG-VAL-11] Inverted or degenerate BBOX bounds: {geom_or_bbox!r}")
        geom = shapely.geometry.box(min_lon, min_lat, max_lon, max_lat)
    else:
        logger.error(
            f"[REG-VAL-11] Expected WKT string or 4-element BBOX sequence, got {type(geom_or_bbox).__name__}."
        )
        raise ValueError(
            f"[REG-VAL-11] Expected WKT string or 4-element BBOX sequence, got {type(geom_or_bbox).__name__}."
        )

    wkb: bytes = geom.wkb
    with _REQUIRED_H3_RES6_CACHE_LOCK:
        if wkb in _REQUIRED_H3_RES6_CACHE:
            return list(_REQUIRED_H3_RES6_CACHE[wkb])
    tiles: Tuple[str, ...] = tuple(
        sorted({f"{h3_int.cell_to_parent(int(c), 6):x}" for res in (8, 9) for c in h3_polyfill_udf(wkb, res)})
    )
    with _REQUIRED_H3_RES6_CACHE_LOCK:
        if wkb not in _REQUIRED_H3_RES6_CACHE and len(_REQUIRED_H3_RES6_CACHE) >= _REQUIRED_H3_RES6_CACHE_MAX:
            _REQUIRED_H3_RES6_CACHE.pop(next(iter(_REQUIRED_H3_RES6_CACHE)), None)
        _REQUIRED_H3_RES6_CACHE[wkb] = tiles
    return list(tiles)


def list_h3_res6_partitions(partition_dir: Path) -> Dict[str, Path]:
    """[REG-VAL-11] Lists valid flat H3 Res 6 partition Parquet files (dual h3_res6_v2 priority + h3_res6_v1) in a directory."""
    p_dir = Path(partition_dir)
    if not p_dir.is_dir():
        return {}
    partitions: Dict[str, Path] = {}
    v2_tiles: Set[str] = set()
    for entry in sorted(p_dir.iterdir()):
        if not entry.is_file():
            continue
        match = _H3_RES6_PART_RE.match(entry.name)
        if not match:
            continue
        g1, g2 = match.group(1), match.group(2)
        is_v2 = g1 is not None
        tile_hex = g1 if g1 is not None else (g2 or "")
        if not tile_hex or (not is_v2 and tile_hex in v2_tiles):
            continue
        cell_int = h3_int.str_to_int(tile_hex)
        if not h3_int.is_valid_cell(cell_int) or h3_int.get_resolution(cell_int) != 6:
            continue
        if is_v2:
            v2_tiles.add(tile_hex)
        partitions[tile_hex] = entry
    return partitions


def resolve_partition_parquet_expr(
    partition_dir: Path,
    required_tiles: Optional[Sequence[str]] = None,
    pinned_scope: Optional[Sequence[str]] = None,
) -> Tuple[Optional[str], List[Path]]:
    """[REG-VAL-11] Builds a DuckDB read_parquet([...], hive_partitioning=false) expression for matching H3 Res 6 tiles."""
    available = list_h3_res6_partitions(partition_dir)
    pin_set = {str(t).strip().lower() for t in pinned_scope if str(t).strip()} if pinned_scope else set()
    if required_tiles is None:
        keys = sorted(k for k in available if (not pin_set or k in pin_set))
    else:
        req_set = {str(t).strip().lower() for t in required_tiles if str(t).strip()}
        eff_set = (req_set & pin_set) if pin_set else req_set
        keys = sorted(k for k in eff_set if k in available)
    matched = [available[k] for k in keys]
    if not matched:
        return None, []
    paths_sql = ", ".join("'" + p.as_posix().replace("'", "''") + "'" for p in matched)
    return f"read_parquet([{paths_sql}], hive_partitioning=false)", matched


def build_h3_res6_tile_origins(
    tile_hex: str,
    resolutions: Sequence[int] = (8, 9),
    habitable_origins_parquet: Optional[Path] = None,
) -> Dict[int, List[Tuple[int, float, float]]]:
    """[REG-VAL-11] Enumerates H3 Res 7/8/9/10 origin centroids for an H3 Res 6 tile (canonical or OVERTURE v3 habitable-masked)."""
    if not isinstance(tile_hex, str):
        logger.error(f"[REG-VAL-11] Expected H3 Res 6 hex string, got {type(tile_hex).__name__}.")
        raise ValueError(f"[REG-VAL-11] Expected H3 Res 6 hex string, got {type(tile_hex).__name__}.")
    norm = tile_hex.strip().lower()
    if not _H3_RES6_HEX_RE.match(norm):
        logger.error(f"[REG-VAL-11] Invalid H3 Res 6 hex format: {tile_hex!r}")
        raise ValueError(f"[REG-VAL-11] Invalid H3 Res 6 hex format: {tile_hex!r}")
    tile_int = h3_int.str_to_int(norm)
    if not h3_int.is_valid_cell(tile_int) or h3_int.get_resolution(tile_int) != 6:
        logger.error(f"[REG-VAL-11] Invalid or non-Res-6 H3 cell: {tile_hex!r}")
        raise ValueError(f"[REG-VAL-11] Invalid or non-Res-6 H3 cell: {tile_hex!r}")
    norm_res: List[int] = []
    for r in resolutions:
        if isinstance(r, bool) or not isinstance(r, int) or r not in _ALLOWED_ORIGIN_RES:
            logger.error(f"[REG-VAL-11] Unsupported H3 origin resolution in build_h3_res6_tile_origins: {r!r}")
            raise ValueError(f"[REG-VAL-11] Unsupported H3 origin resolution in build_h3_res6_tile_origins: {r!r}")
        if r not in norm_res:
            norm_res.append(r)
    if not norm_res:
        logger.error("[REG-VAL-11] Empty resolutions sequence provided to build_h3_res6_tile_origins.")
        raise ValueError("[REG-VAL-11] Empty resolutions sequence provided to build_h3_res6_tile_origins.")

    origins: Dict[int, List[Tuple[int, float, float]]] = {}
    if habitable_origins_parquet is None:
        for res in norm_res:
            children = sorted(int(c) for c in h3_int.cell_to_children(tile_int, res))
            origins[res] = [
                (cell_int, float(lat), float(lon))
                for cell_int in children
                for lat, lon in (h3_int.cell_to_latlng(cell_int),)
            ]
        return origins

    pq_path = Path(habitable_origins_parquet)
    if not pq_path.is_file():
        logger.error(f"[REG-VAL-11] Missing habitable origins Parquet: {pq_path}")
        raise FileNotFoundError(f"[REG-VAL-11] Missing habitable origins Parquet: {pq_path}")
    schema_cols = set(pq.read_schema(pq_path.as_posix()).names)
    direct_cols = [f"h3_res{res}" for res in norm_res]
    if "h3_res6" in schema_cols and all(c in schema_cols for c in direct_cols):
        tbl = pq.read_table(pq_path.as_posix(), columns=direct_cols, filters=[("h3_res6", "=", tile_int)])
        for res in norm_res:
            cells = sorted({int(v) for v in tbl.column(f"h3_res{res}").to_pylist() if v is not None})
            origins[res] = [
                (cell_int, float(lat), float(lon))
                for cell_int in cells
                for lat, lon in (h3_int.cell_to_latlng(cell_int),)
            ]
        return origins

    src_col = "origin_res11" if "origin_res11" in schema_cols else ("h3_res12" if "h3_res12" in schema_cols else "")
    if not src_col:
        logger.error(f"[REG-VAL-11] Habitable origins Parquet {pq_path} missing required H3 columns (found: {sorted(schema_cols)}).")
        raise ValueError(f"[REG-VAL-11] Habitable origins Parquet {pq_path} missing required H3 columns (found: {sorted(schema_cols)}).")
    tbl = pq.read_table(pq_path.as_posix(), columns=[src_col])
    tile_cells = [
        iv for v in tbl.column(src_col).to_pylist()
        if v is not None and int(h3_int.cell_to_parent(iv := int(v), 6)) == tile_int
    ]
    for res in norm_res:
        cells = sorted({int(h3_int.cell_to_parent(iv, res)) for iv in tile_cells})
        origins[res] = [
            (cell_int, float(lat), float(lon))
            for cell_int in cells
            for lat, lon in (h3_int.cell_to_latlng(cell_int),)
        ]
    return origins
