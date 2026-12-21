# tests/reg/valhalla/test_REG_VAL_12_valhalla_isochrones_offline_res9.py

from contextlib import contextmanager
import json, os, threading
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int, pyarrow.parquet as pq, pytest, shapely.geometry, yaml

from config.settings import load_config
from core.mixins.infra_build_isochrones_res9.mixin_iso_exporter import IsoExporterMixin
from core.mixins.infra_build_isochrones_res9.mixin_iso_pyramid import IsoPyramidMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution import exec_batch_runner
from core.utils.execution.exec_infra_locks import valhalla_cache_write_lock
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths, write_valhalla_cache_manifest
from core.utils.execution.exec_valhalla_h3_partitions import build_h3_res6_tile_origins, list_h3_res6_partitions, resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_isochrone_mask import load_valhalla_routing_profiles_csv
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseValhallaTest
from tools.build_valhalla_isochrones import ValhallaIsochronesTool


class TestRegVal12ValhallaIsochronesOfflineRes9(BaseValhallaTest):
    """[REG-VAL-12], [REG-VAL-10] & [GLOBAL-ARC-50] End-to-end validation of partitioned offline H3 Res 9 isochrone generator."""

    def test_REG_VAL_12_offline_isochrones_res9_pipeline_and_contract(self) -> None:
        prod_cfg = load_config(apply_override=False)
        assert int(prod_cfg["global.valhalla_isochrone_tile_pipeline"]) == 10
        assert int(prod_cfg["global.valhalla_isochrone_http_workers"]) == 28 and int(prod_cfg["global.valhalla_isochrone_polyfill_workers"]) == 12 and int(prod_cfg["global.valhalla_isochrone_chunk_size"]) == 256
        profs = load_valhalla_routing_profiles_csv(prod_cfg)
        assert [p["mode"] for p in profs] == ["pedestrian", "bicycle", "transit", "auto"]
        for p in profs:
            assert 1 <= len(p["contours"]) <= int(prod_cfg["global.valhalla_isochrone_max_contours"])
        assert [p["contours"] for p in profs] == [[5, 10, 15], [5, 10, 15, 20], [15, 30, 45], [5, 10, 15]]
        assert {p["mode"]: p["origin_res"] for p in profs} == {"pedestrian": 9, "bicycle": 9, "transit": 9, "auto": 8}
        assert [p["mode"] for p in profs if p["is_matrix_routable"]] == ["pedestrian", "bicycle", "auto"]

        assert any("build-valhalla-isochrones:" in p.read_text(encoding="utf-8") for p in sorted(Path("makefiles").glob("*.mk")))
        spec_p = Path(f"docs/{get_latest_doc_version()}/yaml/specs/reg/REG_VAL_12.yaml")
        spec_lines = spec_p.read_text(encoding="utf-8").splitlines()
        assert len(spec_lines) <= 45
        spec_entry = yaml.safe_load("\n".join(spec_lines))["specifications"][0]
        assert spec_entry["id"] == "REG-VAL-12"
        assert set(spec_entry.keys()) == {"id", "perimeters", "title", "description", "implementation", "test_binding"}

        tiles_dir = self.tmp_path / "valhalla_tiles"
        tiles_dir.mkdir(parents=True, exist_ok=True)
        tiles_tar = tiles_dir / "valhalla_tiles.tar"
        tiles_tar.write_bytes(b"ISO_MOCK_TILES_V1" * 64)
        (tiles_dir / "valhalla.json").write_text('{"service_limits":{"isochrone":{"max_contours":4}}}', encoding="utf-8")

        cfg: Dict[str, Any] = dict(self.config)
        cfg["global.valhalla_tiles_tar_path"] = tiles_tar.as_posix()
        cfg["global.valhalla_cache_dir"] = (self.tmp_path / "valhalla_cache").as_posix()
        cfg["global.toi_mini_iso"] = [4.3550, 50.8120, 4.3575, 50.8135]
        cfg["global.valhalla_isochrone_http_workers"] = 2
        cfg["global.valhalla_isochrone_polyfill_workers"] = 2
        cfg["global.valhalla_isochrone_chunk_size"] = 8

        cache_info = resolve_valhalla_cache_paths(cfg)
        assert cache_info["cache_layout"] in ("h3_res6_v1", "h3_res6_v2") and cache_info["isochrones_res9_dir"].parent == cache_info["profile_cache_dir"]
        assert cache_info["isochrones_res9_dir"].name == "valhalla_isochrones_res9"
        write_valhalla_cache_manifest(cache_info, {"edges_res11_cache": {"rows": 12345}})

        tool = ValhallaIsochronesTool(config=cfg)
        with patch(
            "core.logic_infra_build_isochrones_res9.check_valhalla_multimodal_health",
            side_effect=RuntimeError("[REG-VAL-06] Valhalla unhealthy"),
        ):
            with pytest.raises(RuntimeError, match="REG-VAL-06"):
                tool.execute(toi_override="mini_iso", skip_health_check=False, config_override=cfg)

        def _fake_iso_post(url: str, json: Dict[str, Any], timeout: int = 30) -> MagicMock:  # noqa: A002
            loc = json["locations"][0]
            lon, lat = float(loc["lon"]), float(loc["lat"])
            scale = {"pedestrian": 0.0008, "bicycle": 0.0018, "multimodal": 0.0035, "auto": 0.0040}[str(json["costing"])]
            feats = [
                {
                    "type": "Feature",
                    "properties": {"contour": int(c_obj["time"])},
                    "geometry": shapely.geometry.mapping(shapely.geometry.box(lon - scale * (i + 1), lat - scale * (i + 1), lon + scale * (i + 1), lat + scale * (i + 1))),
                }
                for i, c_obj in enumerate(json["contours"])
            ]
            return MagicMock(status_code=200, json=lambda f=feats: {"type": "FeatureCollection", "features": f})

        def _mini_tile_origins(tile_hex: str) -> Dict[int, List[Tuple[int, float, float]]]:
            full = build_h3_res6_tile_origins(tile_hex)
            return {8: full[8][:2], 9: full[9][:3]}

        with patch("core.mixins.infra_build_isochrones_res9.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_mini_tile_origins), \
                patch("requests.Session.post", side_effect=_fake_iso_post):
            res = tool.execute(toi_override="mini_iso", skip_health_check=True, config_override=cfg)

        out_dir: Path = res["output_dir"]
        assert out_dir.is_dir() and res["output_path"] == out_dir
        parts_map = list_h3_res6_partitions(out_dir)
        assert parts_map and set(parts_map.keys()) == set(res["required_tiles"])
        assert set(res["mode_stats"].keys()) == {"auto", "bicycle", "pedestrian", "transit"}
        assert res["transit_vs_pedestrian_ratio"] is not None and res["transit_vs_pedestrian_ratio"] > 1.0

        contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        for part_p in parts_map.values():
            assert ParquetContractValidator.validate_file(self.db, part_p, contract, require_misc=False, rule_tag="[REG-VAL-12]")
            assert len(pq.read_schema(part_p.as_posix()).names) == 5

        pq_expr, _ = resolve_partition_parquet_expr(out_dir)
        assert pq_expr is not None and "hive_partitioning=false" in pq_expr
        dup_cnt = self.db.execute(
            f"SELECT COUNT(*) - COUNT(DISTINCT (origin_h3, origin_res, target_res9, mode)) FROM {pq_expr}"
        ).fetchone()
        assert dup_cnt is not None and dup_cnt[0] == 0

        ped_origins = self.db.execute(f"SELECT DISTINCT origin_h3 FROM {pq_expr} WHERE mode = 'pedestrian'").fetchall()
        assert len(ped_origins) > 0
        for (o_r9,) in ped_origins:
            self_row = self.db.execute(
                f"SELECT min_contour_min FROM {pq_expr} WHERE mode = 'pedestrian' AND origin_h3 = {o_r9} AND target_res9 = {o_r9}"
            ).fetchone()
            assert self_row is not None and self_row[0] == 5

        auto_origins = self.db.execute(f"SELECT DISTINCT origin_h3 FROM {pq_expr} WHERE mode = 'auto'").fetchall()
        assert len(auto_origins) > 0
        for (o_r8,) in auto_origins:
            expected_children = {int(c) for c in h3_int.cell_to_children(int(o_r8), 9)}
            found_children = {
                int(r[0])
                for r in self.db.execute(
                    f"SELECT target_res9 FROM {pq_expr} WHERE mode = 'auto' AND origin_h3 = {o_r8} AND min_contour_min = 5"
                ).fetchall()
            }
            assert expected_children.issubset(found_children)

        manifest_doc = json.loads(cache_info["manifest_path"].read_text(encoding="utf-8"))
        assert manifest_doc["schema_version"] == "infra_v3" and manifest_doc["cache_layout"] == cache_info["cache_layout"]
        assert "edges_res11_cache" in manifest_doc["tables"] and cache_info["profile_id"] in manifest_doc["profiles"]
        prof_doc = json.loads(cache_info["profile_manifest_path"].read_text(encoding="utf-8"))
        assert prof_doc["schema_version"] == "infra_v3" and prof_doc["cache_layout"] == cache_info["cache_layout"]
        iso_entry = prof_doc["tables"]["valhalla_isochrones_res9"]
        assert iso_entry["dir"] == "valhalla_isochrones_res9" and "toi" not in iso_entry
        assert set(iso_entry["tiles"].keys()) == set(parts_map.keys())
        assert all(v["status"] == "complete" for v in iso_entry["tiles"].values())

        with patch("core.mixins.infra_build_isochrones_res9.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_mini_tile_origins), \
                patch("requests.Session.post", side_effect=_fake_iso_post):
            res_partial = tool.execute(
                toi_override="mini_iso", modes_override="pedestrian", skip_health_check=True, config_override=cfg
            )
        assert set(res_partial["mode_stats"].keys()) == {"auto", "bicycle", "pedestrian", "transit"}
        assert len(exec_batch_runner._ACTIVE_SESSIONS) == 0

        seen_pools: List[Any] = []
        fetch_lk = threading.Lock(); tile_act: Dict[str, int] = {}; tile_max: Dict[str, int] = {}
        tile_bars: Dict[str, Tuple[int, threading.Barrier]] = {}
        orig_fetch = tool.fetch_isochrone_wkb_chunk

        def _spy_fetch(*args: Any, **kwargs: Any) -> Any:
            seen_pools.append(kwargs.get("http_pool"))
            t_k = f"{h3_int.cell_to_parent(args[1][0][0], 6):x}"
            with fetch_lk:
                tile_act[t_k] = tile_act.get(t_k, 0) + 1
                tile_max[t_k] = max(tile_max.get(t_k, 0), tile_act[t_k])
                seen_n, bar = tile_bars.get(t_k, (0, threading.Barrier(2, timeout=5.0)))
                seen_n += 1; tile_bars[t_k] = (seen_n, bar)
            if seen_n <= 2:
                bar.wait()
            try: return orig_fetch(*args, **kwargs)
            finally:
                with fetch_lk: tile_act[t_k] -= 1

        cfg_mc = dict(cfg, **{"global.valhalla_isochrone_chunk_size": 1, "global.valhalla_isochrone_tile_pipeline": 2})
        with patch("core.mixins.infra_build_isochrones_res9.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_mini_tile_origins), \
                patch("requests.Session.post", side_effect=_fake_iso_post), \
                patch.object(tool, "fetch_isochrone_wkb_chunk", side_effect=_spy_fetch):
            tool.execute(toi_override="mini_iso", modes_override="pedestrian", skip_health_check=True, config_override=cfg_mc)
        assert len(seen_pools) >= 2 and all(p is not None and p is seen_pools[0] for p in seen_pools)
        assert tile_max and max(tile_max.values()) == 2 and all(v <= 2 for v in tile_max.values())
        assert len(exec_batch_runner._ACTIVE_SESSIONS) == 0

        empty_chunks = self.tmp_path / "lock_probe_chunks"; empty_chunks.mkdir(parents=True, exist_ok=True)
        orig_val, orig_rep = ParquetContractValidator.validate_file, os.replace
        for fn_kind, lock_mod, call_fn in (
            ("exp", "core.mixins.infra_build_isochrones_res9.mixin_iso_exporter.valhalla_cache_write_lock", lambda p: IsoExporterMixin.reduce_and_export_isochrones_atomic(cfg, empty_chunks, p, ("pedestrian",), merge_existing=False, lock_dir=empty_chunks)),
            ("pyr", "core.mixins.infra_build_isochrones_res9.mixin_iso_pyramid.valhalla_cache_write_lock", lambda p: IsoPyramidMixin.reduce_and_export_pyramid_atomic(cfg, empty_chunks, p, (("pedestrian", 9, 9),), merge_existing=False, lock_dir=empty_chunks)),
        ):
            out_p, lk_held = self.tmp_path / f"lock_probe_{fn_kind}.parquet", [False]; ev_seq: List[str] = []

            @contextmanager
            def _spy_lock(c_dir: Path, timeout_sec: float = 0.0, _out: Path = out_p, _ev: List[str] = ev_seq, _h: List[bool] = lk_held) -> Iterator[Path]:
                with valhalla_cache_write_lock(c_dir, timeout_sec=timeout_sec) as lp:
                    tmps = list(_out.parent.glob(f".{_out.name}.tmp.*"))
                    assert len(tmps) == 1 and f".{threading.get_ident()}." in tmps[0].name
                    _h[0] = True; _ev.append("lock_enter")
                    try: yield lp
                    finally: _h[0] = False; _ev.append("lock_exit")

            def _spy_val(*a: Any, _ev: List[str] = ev_seq, _h: List[bool] = lk_held, **kw: Any) -> Any:
                assert not _h[0]; _ev.append("validate")
                return orig_val(*a, **kw)

            def _spy_rep(src: Any, dst: Any, _ev: List[str] = ev_seq, _h: List[bool] = lk_held) -> None:
                assert _h[0]; _ev.append("replace"); orig_rep(src, dst)

            with patch(lock_mod, side_effect=_spy_lock), patch.object(ParquetContractValidator, "validate_file", side_effect=_spy_val), patch("os.replace", side_effect=_spy_rep):
                call_fn(out_p)
            assert ev_seq == ["validate", "lock_enter", "replace", "lock_exit"] and out_p.is_file() and not list(out_p.parent.glob(f".{out_p.name}.tmp.*"))
        cfg_bad_pipe = dict(cfg)
        cfg_bad_pipe["global.valhalla_isochrone_tile_pipeline"] = 0
        with pytest.raises(ValueError, match="REG-VAL-12"):
            tool.execute(toi_override="mini_iso", modes_override="pedestrian", skip_health_check=True, config_override=cfg_bad_pipe)

        min_tr_ratio = float(prod_cfg["global.valhalla_isochrone_min_transit_vs_ped_ratio"])
        with pytest.raises(RuntimeError, match="REG-VAL-10"):
            tool.verify_multimodal_gtfs_coverage({
                "pedestrian": {"origins": 10, "avg_targets_per_origin": 40.0},
                "transit": {"origins": 10, "avg_targets_per_origin": 35.0},
            }, min_ratio=min_tr_ratio)

        ped_o0 = int(ped_origins[0][0])
        bad_pq = self.given_parquet(
            "mock_unsorted_iso", contract,
            [
                {"origin_h3": ped_o0, "origin_res": 9, "target_res9": ped_o0, "mode": "'transit'", "min_contour_min": 15},
                {"origin_h3": ped_o0, "origin_res": 9, "target_res9": ped_o0, "mode": "'auto'", "min_contour_min": 5},
            ],
            filename="unsorted_iso.parquet",
        )
        with pytest.raises(ValueError, match="GLOBAL-ARC-50"):
            ParquetContractValidator.validate_file(self.db, bad_pq, contract, require_misc=False, rule_tag="[REG-VAL-12]")

        r_iso_400 = MagicMock(status_code=400, text="unreachable")
        with patch("requests.Session.post", return_value=r_iso_400):
            rows_400, ok_400, was_400 = tool._fetch_single_origin_wkb(
                ["http://v1:8002"], (int(ped_origins[0][0]), 50.812, 4.356), profs[0], "2026-05-12T08:00", 10, 0
            )
        assert rows_400 == [] and not ok_400 and was_400
        r_iso_400.close.assert_called_once()

        with patch("core.mixins.infra_build_isochrones_res9.mixin_iso_origins.build_h3_res6_tile_origins", side_effect=_mini_tile_origins), \
                patch.object(tool, "fetch_isochrone_wkb_chunk", side_effect=RuntimeError("simulated fetch boom")):
            with pytest.raises(RuntimeError, match="simulated fetch boom"):
                tool.execute(toi_override="mini_iso", modes_override="pedestrian", skip_health_check=True, config_override=cfg)
        assert not list(cache_info["cache_dir"].glob(".iso_chunks_*"))
