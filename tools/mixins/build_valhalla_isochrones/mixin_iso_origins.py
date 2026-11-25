# tools/mixins/build_valhalla_isochrones/mixin_iso_origins.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq
import shapely.geometry

from core.udfs.udfs_polyfill_flat import _h3_int_to_parent, h3_polyfill_udf
from core.utils.execution.exec_valhalla_h3_partitions import build_h3_res6_tile_origins
from core.utils.execution.exec_valhalla_isochrone_mask import load_valhalla_routing_profiles_csv

logger = logging.getLogger(__name__)


class IsoOriginsMixin:
    """[REG-VAL-10] & [REG-VAL-12] Resolves TOI BBOX, validates /isochrone profiles and builds H3 origin grids."""

    @staticmethod
    def resolve_toi_bbox(
        config: Dict[str, Any], toi_override: Optional[str] = None
    ) -> Tuple[str, List[float]]:
        toi_name = str(toi_override).strip() if toi_override else str(config["global.active_toi"]).strip()
        toi_key = f"global.toi_{toi_name}"
        if toi_key not in config:
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-25] Unknown TOI '{toi_name}' (missing key '{toi_key}')."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        raw_bbox = config[toi_key]
        if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-25] Invalid BBOX for '{toi_key}': expected 4 floats, got {raw_bbox!r}."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        return toi_name, [float(v) for v in raw_bbox]

    @staticmethod
    def resolve_active_isochrone_profiles(
        config: Dict[str, Any], modes_override: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        iso_profiles = [
            p for p in load_valhalla_routing_profiles_csv(config) if p["is_isochrone_enabled"]
        ]
        if not iso_profiles:
            tagged_msg = "[REG-VAL-12] [GLOBAL-ARC-25] No isochrone-enabled profiles in valhalla_routing_profiles_cfg.csv."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        by_mode: Dict[str, Dict[str, Any]] = {str(p["mode"]): p for p in iso_profiles}
        ordered_modes: List[str] = [str(p["mode"]) for p in iso_profiles]
        if modes_override and str(modes_override).strip():
            req_modes = [m.strip().lower() for m in str(modes_override).split(",") if m.strip()]
            unknown = [m for m in req_modes if m not in by_mode]
            if unknown:
                tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Unknown --modes value(s): {unknown}. Valid: {ordered_modes}."
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)
            return [by_mode[m] for m in req_modes]
        return [by_mode[m] for m in ordered_modes]

    @staticmethod
    def build_origin_cells(
        bbox: List[float],
        origin_res: int,
        origins_parquet: Optional[Path] = None,
    ) -> List[Tuple[int, float, float]]:
        cells: List[int] = []
        if origins_parquet is not None:
            if not origins_parquet.is_file():
                tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Missing --origins-parquet file: {origins_parquet}"
                logger.error(tagged_msg)
                raise FileNotFoundError(tagged_msg)
            tbl = pq.read_table(origins_parquet.as_posix())
            col_names = set(tbl.column_names)
            exact_col = f"h3_res{origin_res}"
            chosen_col = (
                "origin_h3"
                if "origin_h3" in col_names
                else (
                    exact_col
                    if exact_col in col_names
                    else (
                        "origin_res11"
                        if "origin_res11" in col_names
                        else ("h3_res12" if "h3_res12" in col_names else "")
                    )
                )
            )
            if not chosen_col:
                tagged_msg = (
                    f"[REG-VAL-12] [GLOBAL-ARC-27] Cannot find H3 origin column in {origins_parquet} "
                    f"(columns={sorted(col_names)})."
                )
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)
            raw_vals = tbl.column(chosen_col).to_pylist()
            unique_cells = set()
            for v in raw_vals:
                if v is None:
                    continue
                iv = int(v)
                c_res = h3_int.get_resolution(iv)
                unique_cells.add(iv if c_res == origin_res else _h3_int_to_parent(iv, origin_res))
            cells = sorted(unique_cells)
        else:
            poly_wkb = shapely.geometry.box(bbox[0], bbox[1], bbox[2], bbox[3]).wkb
            cells = h3_polyfill_udf(poly_wkb, origin_res)

        out: List[Tuple[int, float, float]] = []
        for c in cells:
            lat, lon = h3_int.cell_to_latlng(int(c))
            out.append((int(c), float(lat), float(lon)))
        return out

    @staticmethod
    def build_tile_missing_origins(
        tile_hex: str,
        profiles: Sequence[Dict[str, Any]],
        tile_path: Optional[Path] = None,
        force_rebuild: bool = False,
        replace_modes: bool = False,
    ) -> Dict[str, List[Tuple[int, float, float]]]:
        """[REG-VAL-11] & [REG-VAL-12] Computes canonical H3 Res 8/9 origins missing from an H3 Res 6 tile partition."""
        canonical = build_h3_res6_tile_origins(tile_hex)
        existing_pairs: Set[Tuple[str, int]] = set()
        if not force_rebuild and not replace_modes and tile_path is not None and tile_path.is_file():
            try:
                tbl = pq.read_table(tile_path.as_posix(), columns=["mode", "origin_h3"])
                for m_val, o_val in zip(tbl.column("mode").to_pylist(), tbl.column("origin_h3").to_pylist()):
                    if m_val is not None and o_val is not None:
                        existing_pairs.add((str(m_val), int(o_val)))
            except Exception as exc:
                tagged_msg = (
                    f"[REG-VAL-12] [GLOBAL-ARC-27] Failed reading existing tile partition {tile_path}: {exc}"
                )
                logger.error(tagged_msg)
                raise RuntimeError(tagged_msg) from exc

        missing: Dict[str, List[Tuple[int, float, float]]] = {}
        for prof in profiles:
            mode, o_res = str(prof["mode"]), int(prof["origin_res"])
            all_items = canonical[o_res]
            missing[mode] = (
                [item for item in all_items if (mode, item[0]) not in existing_pairs]
                if existing_pairs
                else list(all_items)
            )
        return missing
