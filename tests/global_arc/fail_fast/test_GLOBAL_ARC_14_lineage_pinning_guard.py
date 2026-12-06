# tests/global_arc/fail_fast/test_GLOBAL_ARC_14_lineage_pinning_guard.py

import json
from typing import Any, Dict, List
from unittest.mock import patch
import h3.api.basic_int as h3_int
import pytest

import main as etl_main
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.lineage_pinning_guard import verify_lineage_pinning
from core.utils.execution.exec_valhalla_cache_sql import (
    bind_cached_edges_view, split_edge_cache_delta, upsert_edge_cache_atomic,
)
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6, parse_pinned_res6_scope
from core.utils.execution.exec_valhalla_h3_partitions import resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_isochrone_mask import resolve_isochrones_res9_mask_info
from core.utils.execution.exec_valhalla_probe_cache import split_probe_cache_delta, upsert_probe_cache_atomic
from core.utils.utils_execution import format_h3_res6_partition_filename, resolve_valhalla_cache_paths
from tests.base_test import BaseValhallaTest


class TestGlobalArc14LineagePinningGuard(BaseValhallaTest):
    """[GLOBAL-ARC-14] & [REG-VAL-11] Lineage pinning Fail-Fast guard and strict H3 Res 6 cache isolation."""

    def test_GLOBAL_ARC_14_lineage_pinning_guard(self) -> None:
        infra_root = self.tmp_path / "data" / "infra"
        runs_root = self.tmp_path / "data" / "runs"
        runs_root.mkdir(parents=True, exist_ok=True)
        cfg: Dict[str, Any] = dict(self.config)
        cfg.update({
            "global.output_base_dir": runs_root.as_posix(),
            "global.infra_manifest_path": (infra_root / "manifests" / "infra_manifest.json").as_posix(),
            "global.valhalla_tiles_base_dir": (infra_root / "valhalla_tiles").as_posix(),
            "global.valhalla_cache_dir": (infra_root / "valhalla_cache").as_posix(),
            "global.transit_baseline_dir": (infra_root / "transit_baseline").as_posix(),
            "global.gtfs_patched_base_dir": (infra_root / "gtfs_patched").as_posix(),
            "global.active_toi": "uccle_churchill",
            "ingest_overture_transit.overture_release": "2026-10-21.0",
            "global.pinned_baseline_run": "",
            "global.pinned_graph_hash": "",
            "global.pinned_res6_scope": "",
        })

        # 1) No-op unpinned -> pinned=False and 0 disk I/O
        with patch("core.utils.dag.lineage_pinning_guard.resolve_valhalla_cache_paths", side_effect=AssertionError("no IO")):
            res_noop = verify_lineage_pinning(cfg, active_stages=["route_valhalla_sparse_res11"])
        assert res_noop == {"pinned": False, "pinned_baseline_run": "", "pinned_graph_hash": "", "pinned_res6_scope": []}

        # 2) parse_pinned_res6_scope() valid & Fail-Fast rejections
        c9_a = int(h3_int.latlng_to_cell(50.812, 4.355, 9))
        c8_a = int(h3_int.cell_to_parent(c9_a, 8))
        c11_a = int(h3_int.cell_to_center_child(c9_a, 11))
        tile_a = f"{h3_int.cell_to_parent(c9_a, 6):x}"
        c9_b = int(h3_int.latlng_to_cell(50.466, 4.867, 9))
        c11_b = int(h3_int.cell_to_center_child(c9_b, 11))
        tile_b = f"{h3_int.cell_to_parent(c9_b, 6):x}"
        assert tile_a != tile_b
        assert parse_pinned_res6_scope(None) == [] and parse_pinned_res6_scope("") == [] and parse_pinned_res6_scope([]) == []
        assert parse_pinned_res6_scope(f" {tile_b.upper()} , {tile_a} , {tile_a} ") == sorted([tile_a, tile_b])
        assert parse_pinned_res6_scope([tile_b, tile_a]) == sorted([tile_a, tile_b])
        for bad in ("not_hex", f"{c9_a:x}", f"{c11_a:x}", ",", [""], 12345):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
                parse_pinned_res6_scope(bad)

        # 3) pinned_graph_hash: accepts tiles_hash & valhalla_graph_hash, rejects drift
        ci = resolve_valhalla_cache_paths(cfg)
        tiles_hash, bundle_hash, prof_id = str(ci["tiles_hash"]), str(ci["gtfs_bundle_hash"]), str(ci["profile_id"])
        graph_hash = "abcdef0123456789"
        im_path = infra_root / "manifests" / "infra_manifest.json"
        im_path.parent.mkdir(parents=True, exist_ok=True)
        im_path.write_text(json.dumps({"valhalla_graph_hash": graph_hash, "tiles_hash": tiles_hash}), encoding="utf-8")
        assert verify_lineage_pinning(dict(cfg, **{"global.pinned_graph_hash": tiles_hash}))["pinned"] is True
        assert verify_lineage_pinning(dict(cfg, **{"global.pinned_graph_hash": graph_hash}))["pinned"] is True
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            verify_lineage_pinning(dict(cfg, **{"global.pinned_graph_hash": "0000000000000000"}))

        # 4) pinned_baseline_run: lineage_manifest.json coherence, drift per field, missing dir & legacy settings.ini
        base_run = runs_root / "ISO_20261127T204636_base"
        base_run.mkdir(parents=True, exist_ok=True)
        base_manifest = {
            "schema_version": "lineage_v1", "tiles_hash": tiles_hash, "valhalla_graph_hash": graph_hash,
            "gtfs_bundle_hash": bundle_hash, "overture_release": "2026-10-21.0", "profile": prof_id, "res6_scope": [tile_a],
        }
        (base_run / "lineage_manifest.json").write_text(json.dumps(base_manifest), encoding="utf-8")
        assert verify_lineage_pinning(dict(cfg, **{"global.pinned_baseline_run": base_run.name}))["pinned"] is True
        for field, bad_val in (
            ("gtfs_bundle_hash", "deadbeef00000000"), ("overture_release", "2025-01-01.0"),
            ("profile", "other_profile"), ("tiles_hash", "1111111111111111"),
        ):
            mutated = dict(base_manifest)
            mutated[field] = bad_val
            (base_run / "lineage_manifest.json").write_text(json.dumps(mutated), encoding="utf-8")
            with pytest.raises(ValueError, match=rf"\[GLOBAL-ARC-14\].*\[REG-VAL-11\].*{field}"):
                verify_lineage_pinning(dict(cfg, **{"global.pinned_baseline_run": base_run.name}))
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            verify_lineage_pinning(dict(cfg, **{"global.pinned_baseline_run": "ISO_MISSING_RUN"}))

        legacy_run = runs_root / "ISO_LEGACY_PRE_V1"
        legacy_run.mkdir(parents=True, exist_ok=True)
        (legacy_run / "settings.ini").write_text(
            f"[global]\nactive_gtfs_profile = \"{prof_id}\"\n[ingest_overture_transit]\noverture_release = \"2026-10-21.0\"\n",
            encoding="utf-8",
        )
        assert verify_lineage_pinning(dict(cfg, **{"global.pinned_baseline_run": legacy_run.name}))["pinned"] is True
        (legacy_run / "settings.ini").write_text(
            f"[global]\nactive_gtfs_profile = \"{prof_id}\"\n[ingest_overture_transit]\noverture_release = \"2024-01-01.0\"\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\].*overture_release"):
            verify_lineage_pinning(dict(cfg, **{"global.pinned_baseline_run": legacy_run.name}))

        # 5) pinned_res6_scope TOI coverage & main.py Fail-Fast BEFORE execute_dag_stages
        ucc_tiles: List[str] = compute_toi_required_h3_res6(cfg, toi_slug="uccle_churchill")
        assert tile_a in ucc_tiles and len(ucc_tiles) >= 2
        assert verify_lineage_pinning(dict(cfg, **{"global.pinned_res6_scope": ",".join(ucc_tiles)}))["pinned"] is True
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            verify_lineage_pinning(dict(cfg, **{"global.pinned_res6_scope": ucc_tiles[0]}))

        bad_main_cfg = dict(cfg, **{"global.pinned_graph_hash": "ffffffffffffffff"})
        with patch.object(etl_main, "freeze_run_artifacts"), patch.object(etl_main, "verify_active_footprint_preflight"), \
                patch.object(etl_main, "verify_infra_preflight"), patch.object(etl_main, "verify_overture_preflight"), \
                patch.object(etl_main, "execute_dag_stages") as mock_exec:
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
                etl_main.main(dag_name="iso", config=bad_main_cfg)
            assert mock_exec.call_count == 0

        # 6) Strict H3 Res 6 cache isolation (reads & writes: edges, probes & isochrones)
        edge_contract = ParquetContractValidator.get_valhalla_edges_res11_cache_contract()
        edges_dir = ci["edges_res11_dir"]
        edges_dir.mkdir(parents=True, exist_ok=True)
        edge_a_pq = self.given_parquet(
            "mock_edge_a", edge_contract,
            [{"origin_res11": f"{c11_a}::BIGINT", "target_res11": f"{c11_b}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "150::INTEGER"}],
            filename="edge_a.parquet", compression="ZSTD",
        )
        (edges_dir / format_h3_res6_partition_filename(tile_a, "edges_res11", tiles_hash)).write_bytes(edge_a_pq.read_bytes())
        (edges_dir / format_h3_res6_partition_filename(tile_b, "edges_res11", tiles_hash)).write_bytes(b"corrupted_out_of_scope")
        expr_pin, matched_pin = resolve_partition_parquet_expr(edges_dir, required_tiles=[tile_a, tile_b], pinned_scope=[tile_a])
        assert expr_pin is not None and len(matched_pin) == 1 and tile_a in matched_pin[0].name

        self.given_table(
            "mock_srcs_pin", {"block_res8": "BIGINT", "origin_res11": "BIGINT", "lon": "DOUBLE", "lat": "DOUBLE"},
            [{"block_res8": c8_a, "origin_res11": c11_a, "lon": 4.355, "lat": 50.812}, {"block_res8": c8_a, "origin_res11": c11_b, "lon": 4.867, "lat": 50.466}],
        )
        self.given_table(
            "mock_tgts_pin",
            {"block_res8": "BIGINT", "target_res11": "BIGINT", "lon": "DOUBLE", "lat": "DOUBLE", "elig_walk": "BOOLEAN", "elig_bike": "BOOLEAN", "elig_auto": "BOOLEAN"},
            [{"block_res8": c8_a, "target_res11": c11_b, "lon": 4.867, "lat": 50.466, "elig_walk": True, "elig_bike": False, "elig_auto": False}],
        )
        n_hits, n_delta, _ = split_edge_cache_delta(self.db, edges_dir, "origin_res11", "mock_srcs_pin", "mock_tgts_pin", True, pinned_scope=[tile_a])
        assert n_hits == 1 and n_delta == 0
        bind_cached_edges_view(self.db, "v_pin_edges", edges_dir, "origin_res11", pinned_scope=[tile_a])
        assert int((self.db.execute("SELECT COUNT(*) FROM v_pin_edges").fetchone() or (0,))[0]) == 1

        self.given_table("mock_delta_ok", edge_contract, [{"origin_res11": c11_a, "target_res11": c11_b, "mode": "'pedestrian'", "travel_time_sec": 110, "network_dist_m": 140}])
        assert upsert_edge_cache_atomic(self.db, edges_dir, "mock_delta_ok", "origin_res11", 50000, edge_contract, 32000, pinned_scope=[tile_a]) >= 1
        edge_b_p = edges_dir / format_h3_res6_partition_filename(tile_b, "edges_res11", tiles_hash)
        edge_b_p.unlink()
        self.given_table("mock_delta_oob", edge_contract, [{"origin_res11": c11_b, "target_res11": c11_a, "mode": "'pedestrian'", "travel_time_sec": 90, "network_dist_m": 120}])
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            upsert_edge_cache_atomic(self.db, edges_dir, "mock_delta_oob", "origin_res11", 50000, edge_contract, 32000, pinned_scope=[tile_a])
        assert not edge_b_p.exists()

        probe_contract = ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract()
        probes_dir = ci["transit_probes_res9_dir"]
        probes_dir.mkdir(parents=True, exist_ok=True)
        probe_a_pq = self.given_parquet(
            "mock_probe_a", probe_contract,
            [{"parent_res9": f"{c9_a}::BIGINT", "hub_res11": f"{c11_a}::BIGINT", "tt_transit_hub_s": "600::SMALLINT", "tt_auto_hub_s": "300::SMALLINT", "tc_vs_car_ratio": "2.0::DOUBLE", "d_auto_m": "5000::INTEGER"}],
            filename="probe_a.parquet", compression="ZSTD",
        )
        (probes_dir / format_h3_res6_partition_filename(tile_a, "transit_probes_res9", bundle_hash)).write_bytes(probe_a_pq.read_bytes())
        (probes_dir / format_h3_res6_partition_filename(tile_b, "transit_probes_res9", bundle_hash)).write_bytes(b"corrupted_probe_oob")
        p_hits, p_miss = split_probe_cache_delta(self.db, probes_dir, [(c9_a, 4.355, 50.812), (c9_b, 4.867, 50.466)], {c9_a: (c11_a, 50.812, 4.355), c9_b: (c11_a, 50.812, 4.355)}, 50.812, 4.355, pinned_scope=[tile_a])
        assert len(p_hits) == 1 and len(p_miss) == 1
        assert upsert_probe_cache_atomic(self.db, probes_dir, [(c9_a, c11_a, 580, 290, 2.0, 4900)], 50000, probe_contract, 32000, pinned_scope=[tile_a]) >= 1
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-11\]"):
            upsert_probe_cache_atomic(self.db, probes_dir, [(c9_b, c11_a, 700, 350, 2.0, 6000)], 50000, probe_contract, 32000, pinned_scope=[tile_a])

        iso_contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        iso_dir = ci["isochrones_res9_dir"]
        iso_dir.mkdir(parents=True, exist_ok=True)
        iso_a_pq = self.given_parquet(
            "mock_iso_a", iso_contract,
            [{"origin_h3": f"{c9_a}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_a}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"}],
            filename="iso_a.parquet", compression="ZSTD",
        )
        (iso_dir / format_h3_res6_partition_filename(tile_a, "isochrones_res9", bundle_hash)).write_bytes(iso_a_pq.read_bytes())
        (iso_dir / format_h3_res6_partition_filename(tile_b, "isochrones_res9", bundle_hash)).write_bytes(b"corrupted_iso_oob")
        self.given_table("mock_iso_orig", ParquetContractValidator().get_contract("ov_origins_res11"), [{"origin_res11": c11_a, "h3_res9": c9_a, "h3_res8": c8_a}])
        iso_expr, iso_modes = resolve_isochrones_res9_mask_info(self.db, dict(cfg, **{"global.pinned_res6_scope": tile_a}), ("pedestrian",), "mock_iso_orig", "h3_res9", "h3_res8")
        assert iso_expr is not None and tile_a in iso_expr and iso_modes == {"pedestrian": 9}
        with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-14\].*\[REG-VAL-12\]"):
            resolve_isochrones_res9_mask_info(self.db, dict(cfg, **{"global.pinned_res6_scope": tile_b}), ("pedestrian",), "mock_iso_orig", "h3_res9", "h3_res8")
