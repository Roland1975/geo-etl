# tests/reg/valhalla/test_REG_VAL_12_valhalla_isochrones_offline_res9.py

import json
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import h3.api.basic_int as h3_int
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely.geometry
import yaml

from config.settings import load_config
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths, write_valhalla_cache_manifest
from core.utils.execution.exec_valhalla_isochrone_mask import load_valhalla_routing_profiles_csv
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseValhallaTest
from tools.build_valhalla_isochrones import ValhallaIsochronesTool


class TestRegVal12ValhallaIsochronesOfflineRes9(BaseValhallaTest):
    """[REG-VAL-12], [REG-VAL-10] & [GLOBAL-ARC-50] End-to-end validation of offline H3 Res 9 isochrone generator."""

    def test_REG_VAL_12_offline_isochrones_res9_pipeline_and_contract(self) -> None:
        prod_cfg = load_config(apply_override=False)
        profs = load_valhalla_routing_profiles_csv(prod_cfg)
        assert [p["mode"] for p in profs] == ["pedestrian", "bicycle", "transit", "auto"]
        for p in profs:
            assert 1 <= len(p["contours"]) <= int(prod_cfg["global.valhalla_isochrone_max_contours"])
        assert [p["contours"] for p in profs] == [[5, 10, 15], [5, 10, 15, 20], [15, 30, 45], [5, 10, 15]]
        assert {p["mode"]: p["origin_res"] for p in profs} == {"pedestrian": 9, "bicycle": 9, "transit": 9, "auto": 8}
        matrix_profs = [p for p in profs if p["is_matrix_routable"]]
        assert [p["mode"] for p in matrix_profs] == ["pedestrian", "bicycle", "auto"]

        assert "build-valhalla-isochrones:" in Path("makefiles/02_datalake_valhalla.mk").read_text(encoding="utf-8")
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
        assert cache_info["isochrones_res9_path"].parent == cache_info["profile_cache_dir"]
        assert cache_info["isochrones_res9_path"].name == "valhalla_isochrones_res9.parquet"
        write_valhalla_cache_manifest(cache_info, {"edges_res11_cache": {"rows": 12345}})

        tool = ValhallaIsochronesTool(config=cfg)
        with patch(
            "tools.build_valhalla_isochrones.TransitBaselineTool.check_valhalla_multimodal_health",
            side_effect=RuntimeError("[REG-VAL-06] Valhalla unhealthy"),
        ):
            with pytest.raises(RuntimeError, match="REG-VAL-06"):
                tool.execute(toi_override="mini_iso", skip_health_check=False, config_override=cfg)

        def _fake_iso_post(url: str, json: Dict[str, Any], timeout: int = 30) -> MagicMock:  # noqa: A002
            loc = json["locations"][0]
            lon, lat = float(loc["lon"]), float(loc["lat"])
            costing = str(json["costing"])
            scale = {"pedestrian": 0.0008, "bicycle": 0.0018, "multimodal": 0.0035, "auto": 0.0040}[costing]
            feats: List[Dict[str, Any]] = []
            for idx_c, c_obj in enumerate(json["contours"]):
                c_min = int(c_obj["time"])
                r = scale * (idx_c + 1)
                poly = shapely.geometry.box(lon - r, lat - r, lon + r, lat + r)
                feats.append({"type": "Feature", "properties": {"contour": c_min}, "geometry": shapely.geometry.mapping(poly)})
            return MagicMock(status_code=200, json=lambda f=feats: {"type": "FeatureCollection", "features": f})

        with patch("requests.Session.post", side_effect=_fake_iso_post):
            res = tool.execute(toi_override="mini_iso", skip_health_check=True, config_override=cfg)

        out_path: Path = res["output_path"]
        assert out_path.is_file()
        assert set(res["mode_stats"].keys()) == {"auto", "bicycle", "pedestrian", "transit"}
        assert res["transit_vs_pedestrian_ratio"] is not None and res["transit_vs_pedestrian_ratio"] > 1.0

        contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        assert ParquetContractValidator.validate_file(
            self.db, out_path, contract, require_misc=False, rule_tag="[REG-VAL-12]"
        )

        dup_cnt = self.db.execute(
            f"SELECT COUNT(*) - COUNT(DISTINCT (origin_h3, origin_res, target_res9, mode)) "
            f"FROM read_parquet('{out_path.as_posix()}')"
        ).fetchone()
        assert dup_cnt is not None and dup_cnt[0] == 0

        ped_origins = self.db.execute(
            f"SELECT DISTINCT origin_h3 FROM read_parquet('{out_path.as_posix()}') WHERE mode = 'pedestrian'"
        ).fetchall()
        assert len(ped_origins) > 0
        for (o_r9,) in ped_origins:
            self_row = self.db.execute(
                f"SELECT min_contour_min FROM read_parquet('{out_path.as_posix()}') "
                f"WHERE mode = 'pedestrian' AND origin_h3 = {o_r9} AND target_res9 = {o_r9}"
            ).fetchone()
            assert self_row is not None and self_row[0] == 5

        auto_origins = self.db.execute(
            f"SELECT DISTINCT origin_h3 FROM read_parquet('{out_path.as_posix()}') WHERE mode = 'auto'"
        ).fetchall()
        assert len(auto_origins) > 0
        for (o_r8,) in auto_origins:
            expected_children = {int(c) for c in h3_int.cell_to_children(int(o_r8), 9)}
            found_children = {
                int(r[0])
                for r in self.db.execute(
                    f"SELECT target_res9 FROM read_parquet('{out_path.as_posix()}') "
                    f"WHERE mode = 'auto' AND origin_h3 = {o_r8} AND min_contour_min = 5"
                ).fetchall()
            }
            assert expected_children.issubset(found_children)

        manifest_doc = json.loads(cache_info["manifest_path"].read_text(encoding="utf-8"))
        assert manifest_doc["schema_version"] == "infra_v3" and "edges_res11_cache" in manifest_doc["tables"]
        assert cache_info["profile_id"] in manifest_doc["profiles"]
        prof_doc = json.loads(cache_info["profile_manifest_path"].read_text(encoding="utf-8"))
        assert prof_doc["schema_version"] == "infra_v3" and prof_doc["profile_id"] == cache_info["profile_id"]
        assert prof_doc["tiles_hash"] == cache_info["tiles_hash"] and prof_doc["gtfs_bundle_hash"] == cache_info["gtfs_bundle_hash"]
        assert prof_doc["tables"]["valhalla_isochrones_res9"]["toi"] == "mini_iso"

        with patch("requests.Session.post", side_effect=_fake_iso_post):
            res_partial = tool.execute(
                toi_override="mini_iso", modes_override="pedestrian", skip_health_check=True, config_override=cfg
            )
        assert set(res_partial["mode_stats"].keys()) == {"auto", "bicycle", "pedestrian", "transit"}

        min_tr_ratio = float(prod_cfg["global.valhalla_isochrone_min_transit_vs_ped_ratio"])
        with pytest.raises(RuntimeError, match="REG-VAL-10"):
            tool.verify_multimodal_gtfs_coverage({
                "pedestrian": {"origins": 10, "avg_targets_per_origin": 40.0},
                "transit": {"origins": 10, "avg_targets_per_origin": 35.0},
            }, min_ratio=min_tr_ratio)
        with pytest.raises(RuntimeError, match="REG-VAL-10"):
            tool.verify_multimodal_gtfs_coverage({
                "pedestrian": {"origins": 10, "avg_targets_per_origin": 40.0},
                "transit": {"origins": 10, "avg_targets_per_origin": 60.0},
            }, min_ratio=2.0)

        bad_pq = self.tmp_path / "unsorted_iso.parquet"
        bad_tbl = pa.Table.from_pydict({
            "origin_h3": pa.array([int(ped_origins[0][0]), int(ped_origins[0][0])], type=pa.int64()),
            "origin_res": pa.array([9, 9], type=pa.int16()),
            "target_res9": pa.array([int(ped_origins[0][0]), int(ped_origins[0][0])], type=pa.int64()),
            "mode": pa.array(["transit", "auto"], type=pa.string()),
            "min_contour_min": pa.array([15, 5], type=pa.int16()),
        })
        pq.write_table(bad_tbl, bad_pq.as_posix(), compression="zstd")
        with pytest.raises(ValueError, match="GLOBAL-ARC-50"):
            ParquetContractValidator.validate_file(
                self.db, bad_pq, contract, require_misc=False, rule_tag="[REG-VAL-12]"
            )

        # Verify resp.close() in IsoFetcherMixin._fetch_single_origin_wkb and tmp_chunks_dir cleanup on failure
        r_iso_400 = MagicMock(status_code=400, text="unreachable")
        with patch("requests.Session.post", return_value=r_iso_400):
            rows_400, ok_400, was_400 = tool._fetch_single_origin_wkb(
                ["http://v1:8002"], (int(ped_origins[0][0]), 50.812, 4.356), profs[0], "2026-05-12T08:00", 10, 0
            )
        assert rows_400 == [] and not ok_400 and was_400
        r_iso_400.close.assert_called_once()

        with patch.object(tool, "fetch_isochrone_wkb_chunk", side_effect=RuntimeError("simulated fetch boom")):
            with pytest.raises(RuntimeError, match="simulated fetch boom"):
                tool.execute(toi_override="mini_iso", modes_override="pedestrian", skip_health_check=True, config_override=cfg)
        assert not list(cache_info["cache_dir"].glob(".iso_chunks_*"))
