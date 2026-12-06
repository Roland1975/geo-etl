# tests/reg/valhalla/test_REG_VAL_12_isochrone_mask_profile_polygon_filter.py

import json
from pathlib import Path
from typing import Any, Dict, List
import h3.api.basic_int as h3_int
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_profile_required_h3_res6
from core.utils.execution.exec_valhalla_isochrone_mask import resolve_isochrones_res9_mask_info
from core.utils.execution.exec_valhalla_manifest_refs import format_h3_res6_partition_filename
from tests.base_test import BaseValhallaTest


class TestRegVal12IsochroneMaskProfilePolygonFilter(BaseValhallaTest):
    """
    [REG-VAL-12] & [GLOBAL-ARC-14] Validates cross-border GTFS profile polygon intersection in
    resolve_isochrones_res9_mask_info(): outside-polygon skip, partial-overlap cov_tile_filter,
    and inside-polygon Fail-Fast RuntimeError below min_coverage_ratio.
    """

    def test_REG_VAL_12_isochrone_mask_profile_polygon_filter(self) -> None:
        infra_root = self.tmp_path / "data" / "infra"
        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.valhalla_cache_dir": (infra_root / "valhalla_cache").as_posix(),
            "global.valhalla_tiles_base_dir": (infra_root / "valhalla_tiles").as_posix(),
            "global.valhalla_isochrone_min_coverage_ratio": 0.5,
        })

        ci = resolve_valhalla_cache_paths(cfg)
        iso_dir = Path(ci["isochrones_res9_dir"])
        iso_dir.mkdir(parents=True, exist_ok=True)
        prof_manifest = Path(ci["profile_manifest_path"])
        prof_manifest.parent.mkdir(parents=True, exist_ok=True)
        prof_manifest.write_text(
            json.dumps({
                "schema_version": "infra_v3",
                "cache_layout": str(ci["cache_layout"]),
                "profile_id": str(ci["profile_id"]),
                "tiles_hash": str(ci["tiles_hash"]),
                "gtfs_bundle_hash": str(ci["gtfs_bundle_hash"]),
            }),
            encoding="utf-8",
        )

        prof_tiles = set(compute_profile_required_h3_res6(cfg))
        assert len(prof_tiles) > 0

        # Inside GTFS profile polygon: Brussels (50.812, 4.355)
        c9_in_base = int(h3_int.latlng_to_cell(50.812, 4.355, 9))
        c8_in = int(h3_int.cell_to_parent(c9_in_base, 8))
        c6_in = f"{int(h3_int.cell_to_parent(c9_in_base, 6)):x}"
        assert c6_in in prof_tiles
        in_children: List[int] = [int(c) for c in sorted(h3_int.cell_to_children(c8_in, 9))]
        c9_in_1, c9_in_2, c9_in_3 = in_children[0], in_children[1], in_children[2]

        # Outside GTFS profile polygon: Paris (48.8566, 2.3522)
        c9_out_base = int(h3_int.latlng_to_cell(48.8566, 2.3522, 9))
        c8_out = int(h3_int.cell_to_parent(c9_out_base, 8))
        c6_out = f"{int(h3_int.cell_to_parent(c9_out_base, 6)):x}"
        assert c6_out not in prof_tiles
        out_children: List[int] = [int(c) for c in sorted(h3_int.cell_to_children(c8_out, 9))[:4]]

        iso_contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        iso_src = self.given_parquet(
            "mock_iso_in",
            iso_contract,
            rows=[
                {"origin_h3": f"{c9_in_1}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_in_1}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"},
                {"origin_h3": f"{c8_in}::BIGINT", "origin_res": "8::SMALLINT", "target_res9": f"{c9_in_1}::BIGINT", "mode": "'auto'", "min_contour_min": "5::SMALLINT"},
            ],
            filename="iso_in_partition.parquet",
            compression="ZSTD",
        )
        part_name = format_h3_res6_partition_filename(c6_in, "isochrones_res9", str(ci["gtfs_bundle_hash"]))
        (iso_dir / part_name).write_bytes(iso_src.read_bytes())

        orig_contract = ParquetContractValidator().get_contract("ov_origins_res11")

        # Branch 1: 0 wave tiles inside GTFS profile polygon -> clean skip (None, {})
        self.given_table(
            "orig_outside",
            orig_contract,
            rows=[
                {"h3_res9": f"{out_children[0]}::BIGINT", "h3_res8": f"{c8_out}::BIGINT"},
                {"h3_res9": f"{out_children[1]}::BIGINT", "h3_res8": f"{c8_out}::BIGINT"},
            ],
        )
        assert resolve_isochrones_res9_mask_info(
            self.db, cfg, ("pedestrian", "auto"), "orig_outside", "h3_res9", "h3_res8"
        ) == (None, {})

        # Branch 2: Partial overlap (1/5 = 20% global < 50%, but 1/1 = 100% inside polygon -> passes via cov_tile_filter)
        self.given_table(
            "orig_partial",
            orig_contract,
            rows=[{"h3_res9": f"{c9_in_1}::BIGINT", "h3_res8": f"{c8_in}::BIGINT"}]
            + [{"h3_res9": f"{c9_o}::BIGINT", "h3_res8": f"{c8_out}::BIGINT"} for c9_o in out_children],
        )
        iso_expr, mode_map = resolve_isochrones_res9_mask_info(
            self.db, cfg, ("pedestrian", "auto"), "orig_partial", "h3_res9", "h3_res8"
        )
        assert iso_expr is not None
        assert c6_in in iso_expr and c6_out not in iso_expr
        assert mode_map == {"pedestrian": 9, "auto": 8}

        # Branch 3: Inside-polygon coverage 1/3 (33.3%) < 50% -> Fail-Fast RuntimeError citing 1/3 (not 1/5)
        self.given_table(
            "orig_low_cov",
            orig_contract,
            rows=[
                {"h3_res9": f"{c9_in_1}::BIGINT", "h3_res8": f"{c8_in}::BIGINT"},
                {"h3_res9": f"{c9_in_2}::BIGINT", "h3_res8": f"{c8_in}::BIGINT"},
                {"h3_res9": f"{c9_in_3}::BIGINT", "h3_res8": f"{c8_in}::BIGINT"},
                {"h3_res9": f"{out_children[0]}::BIGINT", "h3_res8": f"{c8_out}::BIGINT"},
                {"h3_res9": f"{out_children[1]}::BIGINT", "h3_res8": f"{c8_out}::BIGINT"},
            ],
        )
        with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\].*pedestrian.*1/3"):
            resolve_isochrones_res9_mask_info(
                self.db, cfg, ("pedestrian", "auto"), "orig_low_cov", "h3_res9", "h3_res8"
            )
