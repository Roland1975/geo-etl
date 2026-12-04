# tests/reg/valhalla/test_REG_VAL_11_valhalla_incremental_cache.py

import os
from pathlib import Path
import time
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import h3

from config.settings import load_config
from core.logic_probe_regional_macro_routes import ProbeRegionalMacroRoutesProcessor
from core.logic_route_valhalla_sparse_res11 import RouteValhallaSparseRes11Processor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_matrix import _h3_int_to_parent
from core.utils.utils_execution import (
    compute_valhalla_graph_fingerprint, list_h3_res6_partitions,
    prune_valhalla_cache, resolve_active_gtfs_profile, resolve_valhalla_cache_paths,
)
from tests.base_test import BaseValhallaTest


class TestRegVal11ValhallaIncrementalCache(BaseValhallaTest):
    """[REG-VAL-11] Validates deterministic graph fingerprinting, Cold->Hot->Delta caching (Stages 35 & 36), negative caching & CLI pruning."""

    def test_REG_VAL_11_valhalla_incremental_cache_lifecycle(self) -> None:
        prod_cfg = load_config(apply_override=False)
        assert prod_cfg["route_valhalla_sparse_res11.use_valhalla_cache"] is True
        assert prod_cfg["probe_regional_macro_routes.use_valhalla_cache"] is True
        assert any("prune-valhalla-cache:" in p.read_text(encoding="utf-8") for p in sorted(Path("makefiles").glob("*.mk")))

        pbf_dir = self.tmp_path / "datalake" / str(self.config["global.active_infra_drop"]).strip().strip('"').strip("'")
        pbf_dir.mkdir(parents=True, exist_ok=True)
        osm_pbf = pbf_dir / "benelux_fr_de__osm.osm.pbf"
        osm_pbf.write_bytes(b"OSM_PBF_PAYLOAD_V1" * 100)

        cfg: Dict[str, Any] = dict(self.config)
        cfg["global.infra_prepared_dir"] = (self.tmp_path / "datalake").as_posix()
        cfg["global.valhalla_osm_pbf_path"] = osm_pbf.as_posix()
        cfg["global.valhalla_cache_dir"] = (self.tmp_path / "valhalla_cache").as_posix()
        cfg["route_valhalla_sparse_res11.use_valhalla_cache"] = True
        cfg["probe_regional_macro_routes.use_valhalla_cache"] = True

        fp1, _ = compute_valhalla_graph_fingerprint(cfg)
        fp1_repeat, _ = compute_valhalla_graph_fingerprint(cfg)
        assert len(fp1) == 16 and fp1 == fp1_repeat

        p_alt, ref_d = self.tmp_path / "gtfs_profiles_alt.csv", str(resolve_active_gtfs_profile(cfg)["transit_reference_date"])
        p_alt.write_text(Path(str(cfg["global.gtfs_profiles_cfg_csv"]).strip('"')).read_text(encoding="utf-8").replace(f",{ref_d},", f",{'2027-01-15' if ref_d == '2026-12-31' else '2026-12-31'},"), encoding="utf-8")
        assert compute_valhalla_graph_fingerprint({**cfg, "global.gtfs_profiles_cfg_csv": p_alt.as_posix()})[0] != fp1

        osm_pbf.write_bytes(b"OSM_PBF_PAYLOAD_V2_UPDATED" * 120)
        fp2, _ = compute_valhalla_graph_fingerprint(cfg)
        assert fp2 != fp1

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        raw_cells = [
            lat_fn(50.8120, 4.3550, 11),
            lat_fn(50.8140, 4.3580, 11),
            lat_fn(50.8160, 4.3610, 11),
            lat_fn(50.8180, 4.3640, 11),
            lat_fn(50.8350, 4.3800, 11),
        ]
        c_orig, c_ok1, c_unreach, c_ok2, c_hub = [c if isinstance(c, int) else int(str(c), 16) for c in raw_cells]
        c9_par, c8_blk = _h3_int_to_parent(c_orig, 9), _h3_int_to_parent(c_orig, 8)

        orig_tbl = self.given_table(
            "mock_val11_origins",
            ParquetContractValidator.get_origins_res11_contract(),
            [{
                "origin_res11": f"{c_orig}::BIGINT", "h3_res9": f"{c9_par}::BIGINT", "h3_res8": f"{c8_blk}::BIGINT",
                "x_3812": "650000.0", "y_3812": "665000.0", "lon": "4.3550", "lat": "50.8120",
                "is_true_intersection": "TRUE", "flow_direction": "'TWOWAY'", "n_child_res12": "3",
            }],
        )
        t0d_run1 = self.given_table(
            "mock_val11_t0d_r1",
            ParquetContractValidator.get_targets_0d_point_res11_contract(),
            [
                {"entity_id": "'poi_ok_1'", "tuple_slug": "'poi_government_office__town_hall'", "target_res11": f"{c_ok1}::BIGINT", "x_3812": "650300.0", "y_3812": "665200.0", "lon": "4.3580", "lat": "50.8140"},
                {"entity_id": "'poi_unreach'", "tuple_slug": "'poi_government_office__town_hall'", "target_res11": f"{c_unreach}::BIGINT", "x_3812": "650600.0", "y_3812": "665400.0", "lon": "4.3610", "lat": "50.8160"},
                {"entity_id": "'sncb_hub_1'", "tuple_slug": "'stop_rail__stop_rail'", "target_res11": f"{c_hub}::BIGINT", "x_3812": "652500.0", "y_3812": "667500.0", "lon": "4.3800", "lat": "50.8350"},
            ],
        )

        matrix_side_effect = lambda url, json, timeout=30: MagicMock(  # noqa: E731
            status_code=200,
            json=lambda j=json: {
                "sources_to_targets": [
                    [
                        (
                            {"to_index": ti, "time": None, "distance": None}
                            if abs(float(t["lon"]) - 4.3610) < 1e-4
                            else {"to_index": ti, "time": 180 + ti * 30, "distance": 1.2 + ti * 0.2}
                        )
                        for ti, t in enumerate(j["targets"])
                    ]
                    for _ in j["sources"]
                ]
            },
        )

        proc35 = RouteValhallaSparseRes11Processor(self.db, config=cfg)
        proc36 = ProbeRegionalMacroRoutesProcessor(self.db, config=cfg)
        try:
            with patch("requests.Session.post", side_effect=matrix_side_effect) as mock_post_1:
                proc35.process_sparse_valhalla_res11(orig_tbl, t0d_run1, None, None, None, "out_sp_r1")
                assert mock_post_1.call_count > 0

            cache_info = resolve_valhalla_cache_paths(cfg)
            c6_hex = f"{_h3_int_to_parent(c_orig, 6):x}"
            edge_part = list_h3_res6_partitions(cache_info["edges_res11_dir"])[c6_hex]
            assert edge_part.is_file() and cache_info["manifest_path"].is_file()
            ParquetContractValidator.validate_file(
                self.db, edge_part,
                ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), require_misc=False, rule_tag="[REG-VAL-11]",
            )
            neg_cnt = self.db.execute(
                f"SELECT COUNT(*) FROM read_parquet('{edge_part.as_posix()}', hive_partitioning=false) "
                f"WHERE target_res11 = {c_unreach} AND travel_time_sec = -1"
            ).fetchone()
            assert neg_cnt is not None and int(neg_cnt[0]) >= 1

            rows_r1 = self.db.execute("SELECT * FROM out_sp_r1 ORDER BY origin_res11, target_res11, mode").fetchall()
            assert len(rows_r1) >= 1 and all(int(r[1]) != c_unreach for r in rows_r1)

            for v_name in ("tmp_empty_35_t0d", "tmp_empty_35_t1d", "tmp_empty_35_t2d_s1", "tmp_empty_35_t2d_sn"):
                self.db.execute(f"DROP VIEW IF EXISTS {v_name}")
            with patch("requests.Session.post", side_effect=matrix_side_effect) as mock_post_2:
                proc35.process_sparse_valhalla_res11(orig_tbl, t0d_run1, None, None, None, "out_sp_r2")
                assert mock_post_2.call_count == 0
            rows_r2 = self.db.execute("SELECT * FROM out_sp_r2 ORDER BY origin_res11, target_res11, mode").fetchall()
            assert rows_r2 == rows_r1

            t0d_run3 = self.given_table(
                "mock_val11_t0d_r3",
                ParquetContractValidator.get_targets_0d_point_res11_contract(),
                [
                    {"entity_id": "'poi_ok_1'", "tuple_slug": "'poi_government_office__town_hall'", "target_res11": f"{c_ok1}::BIGINT", "x_3812": "650300.0", "y_3812": "665200.0", "lon": "4.3580", "lat": "50.8140"},
                    {"entity_id": "'poi_ok_2'", "tuple_slug": "'poi_government_office__town_hall'", "target_res11": f"{c_ok2}::BIGINT", "x_3812": "650900.0", "y_3812": "665600.0", "lon": "4.3640", "lat": "50.8180"},
                ],
            )
            delta_targets_seen: List[float] = []
            delta_side_effect = lambda url, json, timeout=30: (  # noqa: E731
                delta_targets_seen.__iadd__([float(t["lon"]) for t in json["targets"]]),
                matrix_side_effect(url, json, timeout),
            )[1]
            for v_name in ("tmp_empty_35_t0d", "tmp_empty_35_t1d", "tmp_empty_35_t2d_s1", "tmp_empty_35_t2d_sn", "v_sparse_valhalla_delta", "v_sparse_valhalla_raw"):
                self.db.execute(f"DROP VIEW IF EXISTS {v_name}")
            with patch("requests.Session.post", side_effect=delta_side_effect) as mock_post_3:
                proc35.process_sparse_valhalla_res11(orig_tbl, t0d_run3, None, None, None, "out_sp_r3")
                assert mock_post_3.call_count > 0
            assert all(abs(lon - 4.3640) < 1e-4 for lon in delta_targets_seen)
            t_r3 = {int(r[0]) for r in self.db.execute("SELECT target_res11 FROM out_sp_r3").fetchall()}
            assert {c_ok1, c_ok2}.issubset(t_r3)

            macro_side_effect = lambda url, json, timeout=30: (  # noqa: E731
                matrix_side_effect(url, json, timeout)
                if url.endswith("/sources_to_targets")
                else (
                    MagicMock(status_code=200, json=lambda: {"trip": {"summary": {"time": 320, "length": 3.1}}})
                    if json.get("costing") == "auto"
                    else MagicMock(status_code=400, json=lambda: {"error": "no transit"})
                )
            )
            with patch("requests.Session.post", side_effect=macro_side_effect) as mock_m1:
                proc36.process_regional_macro_routes(orig_tbl, t0d_run1, None, None, None, "out_mc_r1", "out_pr_r1")
                assert mock_m1.call_count > 0
            macro_part, probe_part = list_h3_res6_partitions(cache_info["macro_edges_res9_dir"])[c6_hex], list_h3_res6_partitions(cache_info["transit_probes_res9_dir"])[c6_hex]
            assert macro_part.is_file() and probe_part.is_file() and cache_info["transit_probes_res9_dir"].parent == cache_info["profile_cache_dir"] and cache_info["profile_manifest_path"].is_file()
            ParquetContractValidator.validate_file(
                self.db, macro_part,
                ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), require_misc=False, rule_tag="[REG-VAL-11]",
            )
            ParquetContractValidator.validate_file(
                self.db, probe_part,
                ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), require_misc=False, rule_tag="[REG-VAL-11]",
            )
            mc_r1 = self.db.execute("SELECT * FROM out_mc_r1 ORDER BY parent_res9, target_res11, mode, entity_id").fetchall()
            pr_r1 = self.db.execute("SELECT * FROM out_pr_r1 ORDER BY parent_res9").fetchall()

            for v_name in ("tmp_empty_36_t0d", "tmp_empty_36_t1d", "tmp_empty_36_t2d_s1", "tmp_empty_36_t2d_sn", "v_macro_valhalla_delta", "v_macro_valhalla_raw"):
                self.db.execute(f"DROP VIEW IF EXISTS {v_name}")
            with patch("requests.Session.post", side_effect=macro_side_effect) as mock_m2:
                proc36.process_regional_macro_routes(orig_tbl, t0d_run1, None, None, None, "out_mc_r2", "out_pr_r2")
                assert mock_m2.call_count == 0
            assert self.db.execute("SELECT * FROM out_mc_r2 ORDER BY parent_res9, target_res11, mode, entity_id").fetchall() == mc_r1
            assert self.db.execute("SELECT * FROM out_pr_r2 ORDER BY parent_res9").fetchall() == pr_r1
        finally:
            proc35.cleanup()
            proc36.cleanup()

        stale_dir = Path(cfg["global.valhalla_cache_dir"]) / "0000000000000000"
        stale_dir.mkdir(parents=True, exist_ok=True)
        (stale_dir / "old.parquet").write_bytes(b"stale")
        pruned_keep = prune_valhalla_cache(cfg, prune_all=False)
        assert cache_info["cache_dir"].name in pruned_keep["kept"] and "0000000000000000" in pruned_keep["removed"] and not stale_dir.exists()

        old_ts = time.time() - 5 * 86400
        os.utime(cache_info["manifest_path"], (old_ts, old_ts))
        cfg_ttl = dict(cfg, **{"global.valhalla_cache_ttl_days": 2})
        pruned_ttl = prune_valhalla_cache(cfg_ttl, prune_all=False)
        assert cache_info["cache_dir"].name in pruned_ttl["removed"] and not cache_info["cache_dir"].exists()

        resp_442 = MagicMock(status_code=400, json=lambda: {"error_code": 442, "error": "No path"})
        with patch("requests.Session.post", return_value=resp_442):
            neg_rows = RouteValhallaSparseRes11Processor._call_valhalla_sparse_batch(
                ["http://mock"], "auto", [(c_orig, 4.355, 50.812)], [(c_ok1, 4.358, 50.814)], 5, 10, 10, 0, True,
                cfg["global.valhalla_negative_cache_error_codes"],
            )
        assert neg_rows == [(c_orig, c_ok1, "auto", -1, -1)]
