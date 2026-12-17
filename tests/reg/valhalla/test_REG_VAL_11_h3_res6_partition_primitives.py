# tests/reg/valhalla/test_REG_VAL_11_h3_res6_partition_primitives.py

import re
from unittest.mock import patch
import h3.api.basic_int as h3_int
import pytest
from shapely import wkt as shapely_wkt

from config.settings import load_config
from core.parquet_contracts import ParquetContractValidator
import core.utils.execution.exec_valhalla_h3_partitions as h3_part_mod
from core.utils.execution import (
    build_h3_res6_tile_origins, compute_profile_required_h3_res6, compute_required_h3_res6,
    compute_toi_required_h3_res6, format_h3_res6_partition_filename, list_h3_res6_partitions,
    load_gtfs_prune_polygons_cfg, resolve_partition_parquet_expr, resolve_profile_polygon_wkt,
    resolve_valhalla_cache_dir_names, resolve_valhalla_cache_paths,
)
from core.utils.utils_execution import (
    build_h3_res6_tile_origins as facade_build_origins, compute_profile_required_h3_res6 as facade_compute_profile_h3_res6,
    compute_required_h3_res6 as facade_compute_h3_res6, compute_toi_required_h3_res6 as facade_compute_toi_h3_res6,
    format_h3_res6_partition_filename as facade_format_v2_fn, list_h3_res6_partitions as facade_list_partitions,
    resolve_partition_parquet_expr as facade_resolve_expr, resolve_profile_polygon_wkt as facade_resolve_profile_wkt,
    resolve_valhalla_cache_dir_names as facade_resolve_v2_dirs,
)
from tests.base_test import BaseGeoETLTest


class TestRegVal11H3Res6PartitionPrimitives(BaseGeoETLTest):
    """[REG-VAL-11] Verifies H3 Res 6 cache partitioning primitives, DuckDB flat read_parquet and cache path layout."""

    def test_REG_VAL_11_h3_res6_partition_primitives(self) -> None:
        assert facade_compute_h3_res6 is compute_required_h3_res6
        assert facade_list_partitions is list_h3_res6_partitions
        assert facade_resolve_expr is resolve_partition_parquet_expr
        assert facade_build_origins is build_h3_res6_tile_origins
        assert facade_format_v2_fn is format_h3_res6_partition_filename
        assert facade_resolve_v2_dirs is resolve_valhalla_cache_dir_names

        # 1. Exact H3 Res 6 tile counts on all 9 production TOIs (p6(r8) U p6(r9))
        prod_cfg = load_config(apply_override=False)
        expected_toi_counts = {
            "uccle_churchill": 3, "uccle_commune": 6, "colfontaine_commune": 4,
            "brussels": 28, "leuven": 12, "arlon": 17, "namur": 21, "hainaut": 448, "belgium": 2347,
        }
        hex_re = re.compile(r"^[0-9a-f]{15}$")
        uccle_tiles: list[str] = []
        for toi_name, expected_cnt in expected_toi_counts.items():
            bbox = prod_cfg[f"global.toi_{toi_name}"]
            tiles = compute_required_h3_res6(bbox)
            assert len(tiles) == expected_cnt, f"TOI {toi_name}: expected {expected_cnt}, got {len(tiles)}"
            assert tiles == sorted(set(tiles))
            if toi_name in ("uccle_churchill", "brussels"):
                for t in tiles:
                    assert hex_re.match(t), f"Invalid hex format: {t}"
                    c_int = h3_int.str_to_int(t)
                    assert h3_int.is_valid_cell(c_int) and h3_int.get_resolution(c_int) == 6
            if toi_name == "uccle_churchill":
                uccle_tiles = tiles

        # 2. WKT polygon input and Fail-Fast [REG-VAL-11] rejections
        wkt_poly = "POLYGON ((4.34 50.808, 4.375 50.808, 4.375 50.818, 4.34 50.818, 4.34 50.808))"
        assert compute_required_h3_res6(wkt_poly) == uccle_tiles
        for bad_input in ("", "   ", "NOT_A_WKT", "POLYGON EMPTY", [4.37, 50.80, 4.34, 50.82], [4.34, 50.81], 12345):
            with pytest.raises(ValueError, match=r"\[REG-VAL-11\]"):
                compute_required_h3_res6(bad_input)  # type: ignore[arg-type]

        # 3. list_h3_res6_partitions: flat layout strict, ignores .tmp.*, Hive subdirs, uppercase, Res 9, invalid hex
        assert list_h3_res6_partitions(self.tmp_path / "does_not_exist") == {}
        iso_contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        tile_a, tile_b = uccle_tiles[0], uccle_tiles[1]
        r9_a = int(sorted(h3_int.cell_to_children(h3_int.str_to_int(tile_a), 9))[0])
        r9_b = int(sorted(h3_int.cell_to_children(h3_int.str_to_int(tile_b), 9))[0])
        pq_a = self.given_parquet(
            "iso_part_a", iso_contract,
            rows=[{"origin_h3": r9_a, "origin_res": 9, "target_res9": r9_a, "mode": "'pedestrian'", "min_contour_min": 5}],
            filename=f"iso_parts/h3_res6={tile_a}.parquet",
        )
        pq_b = self.given_parquet(
            "iso_part_b", iso_contract,
            rows=[{"origin_h3": r9_b, "origin_res": 9, "target_res9": r9_b, "mode": "'bicycle'", "min_contour_min": 10}],
            filename=f"iso_parts/h3_res6={tile_b}.parquet",
        )
        parts_dir = self.tmp_path / "iso_parts"
        (parts_dir / f"h3_res6={tile_a}.parquet.tmp.12345").write_bytes(b"tmp")
        (parts_dir / f"h3_res6={tile_a.upper()}.parquet").write_bytes(b"upper")
        (parts_dir / f"h3_res6={r9_a:x}.parquet").write_bytes(b"res9")
        (parts_dir / "h3_res6=000000000000000.parquet").write_bytes(b"invalid")
        hive_subdir = parts_dir / f"h3_res6={uccle_tiles[2]}"
        hive_subdir.mkdir(parents=True, exist_ok=True)
        (hive_subdir / "part-0.parquet").write_bytes(b"hive")

        found = list_h3_res6_partitions(parts_dir)
        assert found == {tile_a: pq_a, tile_b: pq_b}

        # 4. resolve_partition_parquet_expr: empty/unmatched, hive_partitioning=false, strict 5-col DuckDB scan
        assert resolve_partition_parquet_expr(self.tmp_path / "missing_dir") == (None, [])
        empty_dir = self.tmp_path / "empty_parts"
        empty_dir.mkdir(parents=True, exist_ok=True)
        assert resolve_partition_parquet_expr(empty_dir) == (None, [])
        assert resolve_partition_parquet_expr(parts_dir, required_tiles=[uccle_tiles[2]]) == (None, [])

        sql_all, paths_all = resolve_partition_parquet_expr(parts_dir)
        assert sql_all is not None and "hive_partitioning=false" in sql_all
        assert paths_all == [pq_a, pq_b]
        cur = self.db.execute(f"SELECT * FROM {sql_all}")
        cols = [d[0] for d in (cur.description or [])]
        assert cols == ["origin_h3", "origin_res", "target_res9", "mode", "min_contour_min"]
        assert "h3_res6" not in cols
        assert len(cur.fetchall()) == 2

        sql_sub, paths_sub = resolve_partition_parquet_expr(parts_dir, required_tiles=[f" {tile_b.upper()} ", tile_b])
        assert sql_sub is not None and "hive_partitioning=false" in sql_sub
        assert paths_sub == [pq_b]
        rows_sub = self.db.execute(f"SELECT origin_h3, mode FROM {sql_sub}").fetchall()
        assert rows_sub == [(r9_b, "bicycle")]

        # 5. build_h3_res6_tile_origins: 49 Res 8 + 343 Res 9 canonical centroids and Fail-Fast validation
        tile_origins = build_h3_res6_tile_origins(tile_a)
        assert set(tile_origins.keys()) == {8, 9}
        assert len(tile_origins[8]) == 49
        assert len(tile_origins[9]) == 343
        for res, items in tile_origins.items():
            for cell_int, lat, lon in items:
                assert h3_int.get_resolution(cell_int) == res
                assert f"{h3_int.cell_to_parent(cell_int, 6):x}" == tile_a
                assert 49.0 <= lat <= 52.0 and 2.0 <= lon <= 7.0
        for bad_tile in (f"{r9_a:x}", "000000000000000", "short", 123):
            with pytest.raises(ValueError, match=r"\[REG-VAL-11\]"):
                build_h3_res6_tile_origins(bad_tile)  # type: ignore[arg-type]

        # 6. h3_res6_v2 naming primitives, Fail-Fast rejections & deterministic v2 > v1 priority
        for kind in ("edges_res11", "macro_edges_res9", "transit_probes_res9", "isochrones_res9"):
            assert format_h3_res6_partition_filename(tile_a, kind, "deadbeef12345678") == f"{tile_a}__{kind}__deadbeef.parquet"
        for bad_args in (("short", "isochrones_res9", "deadbeef"), (tile_a, "bad_kind", "deadbeef"), (tile_a, "isochrones_res9", "zzzz")):
            with pytest.raises(ValueError, match=r"\[REG-VAL-11\]"):
                format_h3_res6_partition_filename(*bad_args)
        assert resolve_valhalla_cache_dir_names("benelux_fr_de__osm", "78e8b83ffab509a7", "benelux_fr_de__gtfs_peak", "db4aa24783d2b0e5") == (
            "benelux_fr_de__osm__78e8b83ffab509a7",
            "benelux_fr_de__gtfs_peak__db4aa24783d2b0e5",
        )
        for bad_dirs in (("../evil", "78e8b83ffab509a7", "prof", "db4aa24783d2b0e5"), ("bnd", "badhash", "prof", "db4aa24783d2b0e5")):
            with pytest.raises(ValueError, match=r"\[REG-VAL-11\]"):
                resolve_valhalla_cache_dir_names(*bad_dirs)
        pq_a_v2 = self.given_parquet(
            "iso_part_a_v2", iso_contract,
            rows=[{"origin_h3": r9_a, "origin_res": 9, "target_res9": r9_a, "mode": "'pedestrian'", "min_contour_min": 5}],
            filename=f"iso_parts/{tile_a}__isochrones_res9__deadbeef.parquet",
        )
        assert list_h3_res6_partitions(parts_dir) == {tile_a: pq_a_v2, tile_b: pq_b}

        # 7. resolve_valhalla_cache_paths: exposes cache_layout='h3_res6_v2', self-describing dirs & historical *_path
        cache_paths = resolve_valhalla_cache_paths(prod_cfg)
        assert cache_paths["cache_layout"] == "h3_res6_v2"
        assert cache_paths["cache_dir"].name == f"{cache_paths['osm_bundle_id']}__{cache_paths['tiles_hash']}"
        assert cache_paths["profile_cache_dir"].name == f"{cache_paths['profile_id']}__{cache_paths['gtfs_bundle_hash']}"
        assert cache_paths["edges_res11_dir"] == cache_paths["cache_dir"] / "edges_res11_cache"
        assert cache_paths["macro_edges_res9_dir"] == cache_paths["cache_dir"] / "macro_edges_res9_cache"
        assert cache_paths["transit_probes_res9_dir"] == cache_paths["profile_cache_dir"] / "transit_probes_res9_cache"
        assert cache_paths["isochrones_res9_dir"] == cache_paths["profile_cache_dir"] / "valhalla_isochrones_res9"
        for legacy_key in ("edges_res11_path", "macro_edges_res9_path", "transit_probes_res9_path", "isochrones_res9_path"):
            assert legacy_key in cache_paths

        # 8. SSOT profile polygon & clipped TOI coverage (exec_valhalla_h3_coverage)
        assert facade_resolve_profile_wkt is resolve_profile_polygon_wkt
        assert facade_compute_profile_h3_res6 is compute_profile_required_h3_res6
        assert facade_compute_toi_h3_res6 is compute_toi_required_h3_res6
        pid, prof_wkt = resolve_profile_polygon_wkt(prod_cfg)
        assert pid == "benelux_fr_de__gtfs_peak"
        prof_tiles = set(compute_profile_required_h3_res6(prod_cfg))
        assert len(prof_tiles) == 2682
        prof_poly = shapely_wkt.loads(prof_wkt)
        centroid_only = {f"{int(c):x}" for c in h3_int.polygon_to_cells(h3_int.LatLngPoly([(lat, lon) for lon, lat in prof_poly.exterior.coords]), 6)}
        assert len(centroid_only) == 2566 and len(prof_tiles - centroid_only) >= 111
        assert len(compute_required_h3_res6(load_gtfs_prune_polygons_cfg(prod_cfg)["BE_NATIONAL"]["polygon_wkt"])) == 1524
        with pytest.raises(ValueError, match=r"\[REG-GEN-DAT-01\]"):
            resolve_profile_polygon_wkt(prod_cfg, profile_id_override="weekday_peak_0800")
        expected_clipped = {
            "uccle_churchill": 3, "uccle_commune": 6, "colfontaine_commune": 4, "brussels": 28,
            "leuven": 12, "arlon": 17, "namur": 21, "hainaut": 448,
            "arlon_luxembourg": 129, "luxembourg": 184, "belgium": 2237,
        }
        for slug, exp_cnt in expected_clipped.items():
            clipped = set(compute_toi_required_h3_res6(prod_cfg, toi_slug=slug))
            assert len(clipped) == exp_cnt and clipped.issubset(prof_tiles), f"TOI {slug}: got {len(clipped)}"
        disjoint_cfg = dict(prod_cfg)
        disjoint_cfg["global.toi_far_away"] = [20.0, 40.0, 21.0, 41.0]
        for bad_slug in ("far_away", "unknown_toi_xyz", ""):
            with pytest.raises(ValueError, match=r"\[REG-VAL-11\].*\[GLOBAL-ARC-14\]"):
                compute_toi_required_h3_res6(disjoint_cfg, toi_slug=bad_slug)

        # 9. Pure bounded memoization of compute_required_h3_res6: cache hit, immutability & FIFO cap <= 256
        assert shapely_wkt.loads(wkt_poly).wkb in h3_part_mod._REQUIRED_H3_RES6_CACHE
        first = compute_required_h3_res6(wkt_poly)
        first.append("deadbeef0000000")
        first.clear()
        with patch.object(h3_part_mod, "h3_polyfill_udf", side_effect=AssertionError("unexpected cache miss")):
            second = compute_required_h3_res6(wkt_poly)
        assert second == uccle_tiles and second is not first
        assert h3_part_mod._REQUIRED_H3_RES6_CACHE_MAX == 256
        with patch.dict(h3_part_mod._REQUIRED_H3_RES6_CACHE, {}, clear=True), patch.object(
            h3_part_mod, "h3_polyfill_udf", return_value=[r9_a]
        ):
            for i in range(h3_part_mod._REQUIRED_H3_RES6_CACHE_MAX + 5):
                compute_required_h3_res6([4.30 + i * 1e-4, 50.80, 4.31 + i * 1e-4, 50.81])
            assert len(h3_part_mod._REQUIRED_H3_RES6_CACHE) == h3_part_mod._REQUIRED_H3_RES6_CACHE_MAX
