# tests/reg/valhalla/test_REG_VAL_11_valhalla_incremental_cache.py

import json
import os
from pathlib import Path
import time
from typing import Any, Dict
from unittest.mock import MagicMock, patch
import h3
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_matrix import _h3_int_to_parent
from core.utils.utils_execution import (
    call_valhalla_matrix_batch,
    compute_valhalla_graph_fingerprint,
    list_h3_res6_partitions,
    prune_valhalla_cache,
    resolve_active_gtfs_profile,
    resolve_protected_valhalla_tiles_hashes,
    resolve_valhalla_cache_paths,
    resolve_valhalla_v3_cache_paths,
    split_edge_cache_delta,
    split_probe_cache_delta,
    upsert_edge_cache_atomic,
    upsert_probe_cache_atomic,
    write_valhalla_cache_manifest,
)
from tests.base_test import BaseValhallaTest


class TestRegVal11ValhallaIncrementalCache(BaseValhallaTest):
    """[REG-VAL-11] Validates deterministic graph fingerprinting, Cold->Hot->Delta edge/probe caching, negative caching (-1 / 442) & TTL pruning."""

    def test_REG_VAL_11_valhalla_incremental_cache_lifecycle(self) -> None:
        assert any("prune-valhalla-cache:" in p.read_text(encoding="utf-8") for p in sorted(Path("makefiles").glob("*.mk")))

        pbf_dir = self.tmp_path / "datalake" / str(self.config["global.active_infra_drop"]).strip().strip('"').strip("'")
        pbf_dir.mkdir(parents=True, exist_ok=True)
        osm_pbf = pbf_dir / "benelux_fr_de__osm.osm.pbf"
        osm_pbf.write_bytes(b"OSM_PBF_PAYLOAD_V1" * 100)

        cfg: Dict[str, Any] = dict(self.config)
        cfg["global.infra_prepared_dir"] = (self.tmp_path / "datalake").as_posix()
        cfg["global.valhalla_osm_pbf_path"] = osm_pbf.as_posix()
        cfg["global.valhalla_cache_dir"] = (self.tmp_path / "valhalla_cache").as_posix()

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
        raw_cells = [lat_fn(la, lo, 11) for la, lo in ((50.8120, 4.3550), (50.8140, 4.3580), (50.8160, 4.3610), (50.8180, 4.3640), (50.8350, 4.3800))]
        c_orig, c_ok1, c_unreach, c_ok2, c_hub = [c if isinstance(c, int) else int(str(c), 16) for c in raw_cells]
        c9_par, c8_blk = _h3_int_to_parent(c_orig, 9), _h3_int_to_parent(c_orig, 8)
        c6_hex = f"{_h3_int_to_parent(c_orig, 6):x}"

        cache_info = resolve_valhalla_cache_paths(cfg)
        write_valhalla_cache_manifest(cache_info, {"source": "test"})
        rg_size = int(cfg["global.parquet_row_group_size"])
        max_tt = int(cfg["global.valhalla_max_stored_tt_sec"])

        # 1) Edge cache Cold -> Upsert (with negative -1) -> Hot (0 delta) -> Incremental Delta
        self.given_table("v11_srcs", {"block_res8": "BIGINT", "origin_res11": "BIGINT", "lon": "DOUBLE", "lat": "DOUBLE"}, [
            {"block_res8": c8_blk, "origin_res11": c_orig, "lon": 4.3550, "lat": 50.8120},
        ])
        tgt_schema = {"block_res8": "BIGINT", "target_res11": "BIGINT", "lon": "DOUBLE", "lat": "DOUBLE", "elig_walk": "BOOLEAN", "elig_bike": "BOOLEAN", "elig_auto": "BOOLEAN"}
        self.given_table("v11_tgts_r1", tgt_schema, [
            {"block_res8": c8_blk, "target_res11": c_ok1, "lon": 4.3580, "lat": 50.8140, "elig_walk": False, "elig_bike": False, "elig_auto": True},
            {"block_res8": c8_blk, "target_res11": c_unreach, "lon": 4.3610, "lat": 50.8160, "elig_walk": False, "elig_bike": False, "elig_auto": True},
        ])
        h_cold, d_cold, items_cold = split_edge_cache_delta(self.db, cache_info["edges_res11_dir"], "origin_res11", "v11_srcs", "v11_tgts_r1", True)
        assert h_cold == 0 and d_cold == 2 and len(items_cold) == 1

        self.given_table("v11_delta_r1", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), [
            {"origin_res11": c_orig, "target_res11": c_ok1, "mode": "'auto'", "travel_time_sec": 180, "network_dist_m": 1200},
            {"origin_res11": c_orig, "target_res11": c_unreach, "mode": "'auto'", "travel_time_sec": -1, "network_dist_m": -1},
        ])
        n_up1 = upsert_edge_cache_atomic(
            self.db, cache_info["edges_res11_dir"], "v11_delta_r1", "origin_res11", rg_size,
            ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), max_tt,
            cache_layout=cache_info["cache_layout"], short_hash=cache_info["tiles_hash"],
        )
        edge_part = list_h3_res6_partitions(cache_info["edges_res11_dir"])[c6_hex]
        assert n_up1 == 2 and edge_part.is_file() and cache_info["manifest_path"].is_file()
        ParquetContractValidator.validate_file(
            self.db, edge_part, ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), require_misc=False, rule_tag="[REG-VAL-11]",
        )
        neg_cnt = self.db.execute(
            f"SELECT COUNT(*) FROM read_parquet('{edge_part.as_posix()}', hive_partitioning=false) WHERE target_res11 = {c_unreach} AND travel_time_sec = -1"
        ).fetchone()
        assert neg_cnt == (1,)

        h_hot, d_hot, items_hot = split_edge_cache_delta(self.db, cache_info["edges_res11_dir"], "origin_res11", "v11_srcs", "v11_tgts_r1", True)
        assert h_hot == 2 and d_hot == 0 and items_hot == []

        self.given_table("v11_tgts_r3", tgt_schema, [
            {"block_res8": c8_blk, "target_res11": c_ok1, "lon": 4.3580, "lat": 50.8140, "elig_walk": False, "elig_bike": False, "elig_auto": True},
            {"block_res8": c8_blk, "target_res11": c_ok2, "lon": 4.3640, "lat": 50.8180, "elig_walk": False, "elig_bike": False, "elig_auto": True},
        ])
        h_inc, d_inc, items_inc = split_edge_cache_delta(self.db, cache_info["edges_res11_dir"], "origin_res11", "v11_srcs", "v11_tgts_r3", True)
        assert h_inc == 1 and d_inc == 1 and [t[0] for t in items_inc[0][3]] == [c_ok2]

        # 2) Probe cache Cold -> Upsert -> Hot
        probe_origs = [(c9_par, 4.3550, 50.8120)]
        hub_map = {c9_par: (c_hub, 50.8350, 4.3800)}
        p_hits_0, p_miss_0 = split_probe_cache_delta(self.db, cache_info["transit_probes_res9_dir"], probe_origs, hub_map, 50.8456, 4.3571)
        assert p_hits_0 == [] and len(p_miss_0) == 1
        n_prb = upsert_probe_cache_atomic(
            self.db, cache_info["transit_probes_res9_dir"], [(c9_par, c_hub, 640, 320, 2.0, 3100)], rg_size,
            ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), max_tt,
            cache_layout=cache_info["cache_layout"], short_hash=cache_info["gtfs_bundle_hash"],
        )
        probe_part = list_h3_res6_partitions(cache_info["transit_probes_res9_dir"])[c6_hex]
        assert n_prb == 1 and probe_part.is_file() and cache_info["transit_probes_res9_dir"].parent == cache_info["profile_cache_dir"]
        ParquetContractValidator.validate_file(
            self.db, probe_part, ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), require_misc=False, rule_tag="[REG-VAL-11]",
        )
        p_hits_1, p_miss_1 = split_probe_cache_delta(self.db, cache_info["transit_probes_res9_dir"], probe_origs, hub_map, 50.8456, 4.3571)
        assert len(p_hits_1) == 1 and p_hits_1[0][0] == c9_par and p_miss_1 == []

        # 3) Stale & TTL pruning + h3_res6_v3 protection (lazy import zero cycle, osm_graph_hash & valhalla_v3_cache) + HTTP 442
        stale_dir = Path(cfg["global.valhalla_cache_dir"]) / "0000000000000000"
        stale_dir.mkdir(parents=True, exist_ok=True)
        (stale_dir / "old.parquet").write_bytes(b"stale")
        v3_info = resolve_valhalla_v3_cache_paths(cfg)
        v3_cdir = Path(v3_info["cache_dir"])
        (v3_cdir / "shared_isochrones").mkdir(parents=True, exist_ok=True)
        (v3_cdir / "cache_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "osm_graph_hash": v3_info["osm_graph_hash"]}), encoding="utf-8")
        v3_tmp = v3_cdir / "shared_isochrones" / "orphan.parquet.tmp.99999"
        v3_tmp.write_bytes(b"tmp")
        v3_ref_dir = Path(cfg["global.valhalla_cache_dir"]) / f"{v3_info['osm_bundle_id']}__abcdef0123456789"
        v3_ref_dir.mkdir(parents=True, exist_ok=True)
        (v3_ref_dir / "cache_manifest.json").write_text("{}", encoding="utf-8")
        v3_obs_dir = Path(cfg["global.valhalla_cache_dir"]) / f"{v3_info['osm_bundle_id']}__9999999988888888"
        v3_obs_dir.mkdir(parents=True, exist_ok=True)
        man_v3 = self.tmp_path / "infra_manifest_v3_refs.json"
        man_v3.write_text(json.dumps({"osm_bundle_id": v3_info["osm_bundle_id"], "osm_graph_hash": "abcdef0123456789", "active_artifacts": {"valhalla_v3_cache": v3_ref_dir.as_posix()}}), encoding="utf-8")
        pruned_keep = prune_valhalla_cache({**cfg, "global.infra_manifest_path": man_v3.as_posix()}, prune_all=False)
        assert cache_info["cache_dir"].name in pruned_keep["kept"] and v3_cdir.name in pruned_keep["kept"] and v3_ref_dir.name in pruned_keep["kept"]
        assert "abcdef0123456789" in pruned_keep["protected_fingerprints"] and str(v3_info["osm_graph_hash"]) in pruned_keep["protected_fingerprints"]
        assert not v3_tmp.exists() and f"{v3_cdir.name}/shared_isochrones/orphan.parquet.tmp.99999" in pruned_keep["removed"]
        assert "0000000000000000" in pruned_keep["removed"] and not stale_dir.exists() and v3_obs_dir.name in pruned_keep["removed"] and not v3_obs_dir.exists()

        old_ts = time.time() - 5 * 86400
        os.utime(cache_info["manifest_path"], (old_ts, old_ts))
        cfg_ttl = dict(cfg, **{"global.valhalla_cache_ttl_days": 2})
        pruned_ttl = prune_valhalla_cache(cfg_ttl, prune_all=False)
        assert cache_info["cache_dir"].name in pruned_ttl["removed"] and not cache_info["cache_dir"].exists()

        resp_442 = MagicMock(status_code=400, json=lambda: {"error_code": 442, "error": "No path"})
        with patch("requests.Session.post", return_value=resp_442):
            neg_rows = call_valhalla_matrix_batch(
                ["http://mock"], "auto", [(c_orig, 4.355, 50.812)], [(c_ok1, 4.358, 50.814)], 5, 10, 10, 0,
                include_unreachable=True, negative_cache_error_codes=cfg["global.valhalla_negative_cache_error_codes"],
            )
        assert neg_rows == [(c_orig, c_ok1, "auto", -1, -1)]

        # 4) [GLOBAL-ARC-25] [REG-VAL-11] Fail-Fast strict key & CSV map access in resolve_protected_valhalla_tiles_hashes
        with pytest.raises(KeyError, match=r"global\.infra_manifest_path"):
            resolve_protected_valhalla_tiles_hashes({k: v for k, v in cfg.items() if k != "global.infra_manifest_path"}, fp2, lambda _c: ("", {}))
        with pytest.raises(KeyError, match=r"global\.perimeters_toi_cfg_csv"):
            resolve_protected_valhalla_tiles_hashes({k: v for k, v in cfg.items() if k != "global.perimeters_toi_cfg_csv"}, fp2, lambda _c: ("", {}))
        with pytest.raises(KeyError, match=r"infra_manifest_v3_refs\.json"):
            resolve_protected_valhalla_tiles_hashes({**cfg, "global.perimeters_toi_cfg_csv": man_v3.as_posix()}, fp2, lambda _c: ("", {}))
