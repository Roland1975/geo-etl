# core/mixins/infra_build_isochrones_res9/mixin_iso_origins.py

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
        config: Dict[str, Any], modes_override: Optional[str] = None, scope: str = "legacy_v2",
    ) -> List[Dict[str, Any]]:
        iso_profiles = [
            p for p in load_valhalla_routing_profiles_csv(config, scope=scope) if p["is_isochrone_enabled"]
        ]
        if not iso_profiles:
            tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-25] No isochrone-enabled profiles for scope '{scope}' in valhalla_routing_profiles_cfg.csv."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        by_mode: Dict[str, List[Dict[str, Any]]] = {}
        by_tier: Dict[str, Dict[str, Any]] = {}
        for prof in iso_profiles:
            by_mode.setdefault(str(prof["mode"]), []).append(prof)
            by_tier[str(prof["tier_id"]).lower()] = prof
        if modes_override and str(modes_override).strip():
            req_tokens = [m.strip().lower() for m in str(modes_override).split(",") if m.strip()]
            unknown = [tok for tok in req_tokens if tok not in by_mode and tok not in by_tier]
            if unknown:
                tagged_msg = (
                    f"[REG-VAL-12] [GLOBAL-ARC-27] Unknown --modes value(s): {unknown}. "
                    f"Valid modes={list(by_mode.keys())}, tiers={list(by_tier.keys())}."
                )
                logger.error(tagged_msg)
                raise ValueError(tagged_msg)
            selected: List[Dict[str, Any]] = []
            seen_tiers: Set[str] = set()
            for tok in req_tokens:
                batch = by_mode[tok] if tok in by_mode else [by_tier[tok]]
                for prof in batch:
                    tid = str(prof["tier_id"])
                    if tid not in seen_tiers:
                        seen_tiers.add(tid)
                        selected.append(prof)
            return selected
        return list(iso_profiles)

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
        habitable_origins_parquet: Optional[Path] = None,
        key_by_tier: bool = False,
        habitable_origins_index: Optional[Dict[str, Dict[int, List[Tuple[int, float, float]]]]] = None,
    ) -> Dict[str, List[Tuple[int, float, float]]]:
        """[REG-VAL-11] & [REG-VAL-12] Computes canonical or habitable H3 origins missing from an H3 Res 6 tile partition."""
        req_res = tuple(sorted({int(p["origin_res"]) for p in profiles}))
        if habitable_origins_index is not None:
            tile_map = habitable_origins_index.get(tile_hex.strip().lower(), {})
            canonical = {r: list(tile_map.get(r, [])) for r in req_res}
        elif habitable_origins_parquet is None and set(req_res).issubset({8, 9}):
            canonical = build_h3_res6_tile_origins(tile_hex)
        else:
            canonical = build_h3_res6_tile_origins(tile_hex, resolutions=req_res, habitable_origins_parquet=habitable_origins_parquet)
        existing_pairs: Set[Tuple[str, int]] = set()
        existing_pyr: Dict[Tuple[str, int, int, int], int] = {}
        is_pyr_file = False
        if not force_rebuild and not replace_modes and tile_path is not None and tile_path.is_file():
            try:
                s_names = set(pq.read_schema(tile_path.as_posix()).names)
                if "target_res" in s_names:
                    is_pyr_file = True
                    tbl = pq.read_table(tile_path.as_posix(), columns=["mode", "origin_res", "target_res", "origin_h3", "min_contour_min"])
                    for m_v, or_v, tr_v, o_v, c_v in zip(
                        tbl.column("mode").to_pylist(), tbl.column("origin_res").to_pylist(),
                        tbl.column("target_res").to_pylist(), tbl.column("origin_h3").to_pylist(),
                        tbl.column("min_contour_min").to_pylist(),
                    ):
                        if m_v is not None and or_v is not None and tr_v is not None and o_v is not None and c_v is not None:
                            k4 = (str(m_v), int(or_v), int(tr_v), int(o_v))
                            existing_pyr[k4] = max(existing_pyr.get(k4, -1), int(c_v))
                else:
                    tbl = pq.read_table(tile_path.as_posix(), columns=["mode", "origin_h3"])
                    for m_val, o_val in zip(tbl.column("mode").to_pylist(), tbl.column("origin_h3").to_pylist()):
                        if m_val is not None and o_val is not None:
                            existing_pairs.add((str(m_val), int(o_val)))
            except Exception as exc:
                tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-27] Failed reading existing tile partition {tile_path}: {exc}"
                logger.error(tagged_msg)
                raise RuntimeError(tagged_msg) from exc

        triple_counts: Dict[Tuple[str, int, int], int] = {}
        for prof in profiles:
            tk = (str(prof["mode"]), int(prof["origin_res"]), int(prof["target_res"]))
            triple_counts[tk] = triple_counts.get(tk, 0) + 1
        missing: Dict[str, List[Tuple[int, float, float]]] = {}
        for prof in profiles:
            mode, o_res, t_res = str(prof["mode"]), int(prof["origin_res"]), int(prof["target_res"])
            out_key = str(prof["tier_id"]) if key_by_tier else mode
            all_items = canonical[o_res]
            if is_pyr_file and existing_pyr:
                min_c = min(int(c) for c in prof["contours"])
                multi_batch = triple_counts[(mode, o_res, t_res)] > 1
                missing[out_key] = [
                    item for item in all_items
                    if (mode, o_res, t_res, item[0]) not in existing_pyr
                    or (multi_batch and existing_pyr[(mode, o_res, t_res, item[0])] < min_c)
                ]
            elif existing_pairs:
                missing[out_key] = [item for item in all_items if (mode, item[0]) not in existing_pairs]
            else:
                missing[out_key] = list(all_items)
        return missing
