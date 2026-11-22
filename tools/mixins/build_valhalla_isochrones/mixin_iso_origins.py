# tools/mixins/build_valhalla_isochrones/mixin_iso_origins.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq
import shapely.geometry

from core.udfs.udfs_polyfill_flat import _h3_int_to_parent, h3_polyfill_udf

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
        raw_profiles = config["global.valhalla_isochrone_profiles"]
        if not isinstance(raw_profiles, list) or not raw_profiles:
            tagged_msg = "[REG-VAL-12] [GLOBAL-ARC-25] 'global.valhalla_isochrone_profiles' must be a non-empty list."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)

        by_mode: Dict[str, Dict[str, Any]] = {}
        ordered_modes: List[str] = []
        for entry in raw_profiles:
            mode = str(entry["mode"]).strip().lower()
            contours = [int(c) for c in entry["contours"]]
            if not (1 <= len(contours) <= 4):
                tagged_msg = (
                    f"[REG-VAL-10] [REG-VAL-12] [GLOBAL-ARC-27] Profile '{mode}' has {len(contours)} contours; "
                    f"Valhalla 3.5.1 service_limits.isochrone.max_contours requires 1 <= len(contours) <= 4."
                )
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)
            origin_res = int(entry["origin_res"])
            target_res = int(entry["target_res"])
            if origin_res not in (8, 9) or target_res != 9:
                tagged_msg = (
                    f"[REG-VAL-12] [GLOBAL-ARC-27] Unsupported H3 resolutions for '{mode}': "
                    f"origin_res={origin_res}, target_res={target_res}."
                )
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)
            by_mode[mode] = {
                "mode": mode,
                "costing": str(entry["costing"]).strip(),
                "origin_res": origin_res,
                "target_res": target_res,
                "contours": sorted(set(contours)),
                "denoise": float(entry["denoise"]),
                "generalize": float(entry["generalize"]),
                "costing_options": dict(entry["costing_options"]),
            }
            ordered_modes.append(mode)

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
