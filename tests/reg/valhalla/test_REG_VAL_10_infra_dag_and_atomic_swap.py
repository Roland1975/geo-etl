# tests/reg/valhalla/test_REG_VAL_10_infra_dag_and_atomic_swap.py

import json
import os
from pathlib import Path
from typing import Any, Dict
from unittest.mock import patch
import pytest

from config.settings import load_config
from core.logic_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Processor
from core.logic_infra_build_valhalla_graph import InfraBuildValhallaGraphProcessor
from core.logic_infra_swap_and_healthcheck import InfraSwapAndHealthcheckProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_h3_partitions import compute_required_h3_res6
from core.utils.execution.exec_valhalla_v3_layout import (
    format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths, write_valhalla_v3_manifests_atomic,
)
from core.utils.utils_dag_routing import get_dag_spec, list_registered_dags, resolve_stage_dag
from core.utils.utils_execution import (
    compute_gtfs_bundle_fingerprint, compute_valhalla_graph_fingerprint,
    infra_swap_lock, resolve_infra_swap_lock_path, resolve_valhalla_cache_paths, upsert_edge_cache_atomic,
    upsert_probe_cache_atomic, valhalla_cache_write_lock, write_valhalla_cache_manifest,
)
from tests.base_test import BaseValhallaTest
from tools.build_transit_baseline import TransitBaselineTool
from tools.toggle_aliases import generate_override_file, parse_aliases


class TestRegVal10InfraDagAndAtomicSwap(BaseValhallaTest):
    """[REG-VAL-10] & [GLOBAL-ARC-52] End-to-end validation of INFRA DAG, transit_baseline contracts, flock locks, atomic swap & rollback."""

    def test_REG_VAL_10_infra_dag_contracts_locks_swap_rollback_and_fallback(self) -> None:
        # 1) Real INI multi-DAG registration & 9 canonical INFRA stages
        prod_cfg = load_config(apply_override=False)
        assert "infra" in list_registered_dags(prod_cfg) and "iso" in list_registered_dags(prod_cfg)
        infra_spec = get_dag_spec(prod_cfg, "infra")
        infra_ids = [str(e["id"]) for e in infra_spec["execution_order"]]
        assert infra_ids == ["infra_audit_drop", "infra_prep_gtfs", "infra_build_transit_baseline", "infra_build_valhalla_graph", "infra_swap_and_healthcheck", "infra_build_isochrones_res9", "infra_build_transit_isochrones", "infra_build_routing_pillars", "infra_build_transit_probes"]
        for sid in infra_ids:
            assert resolve_stage_dag(prod_cfg, sid) == "infra"

        # 2) SSOT contracts for transit_stop_baseline & transit_route_baseline
        stop_c = ParquetContractValidator.get_transit_stop_baseline_contract()
        route_c = ParquetContractValidator.get_transit_route_baseline_contract()
        stop_pq = self.given_parquet(
            "t_stop_ok", stop_c,
            [{"id": "'stib_1'", "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.84)'))", "theme": "'transit'", "type": "'stop'", "version": "1::INTEGER",
              "bbox": "{'xmin': 4.35, 'ymin': 50.84, 'xmax': 4.35, 'ymax': 50.84}", "update_time": "'2026-10-13T08:00:00'",
              "misc": "{'operator': 'STIB', 'name': 'Gare', 'stop_code': '101', 'route_type': 'stop_metro', 'route_types': ['stop_metro']::VARCHAR[]}"}],
            filename="transit_stop_baseline.parquet",
        )
        route_pq = self.given_parquet(
            "t_route_ok", route_c,
            [{"id": "'stib_r1'", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(4.35 50.84, 4.36 50.85)'))", "theme": "'transit'", "type": "'route'", "version": "1::INTEGER",
              "bbox": "{'xmin': 4.35, 'ymin': 50.84, 'xmax': 4.36, 'ymax': 50.85}", "update_time": "'2026-10-13T08:00:00'",
              "misc": "{'operator': 'STIB', 'route_short_name': '1', 'route_long_name': 'L1', 'route_type': 'route_metro'}"}],
            filename="transit_route_baseline.parquet",
        )
        assert ParquetContractValidator.validate_file(self.db, stop_pq, stop_c, require_misc=True, rule_tag="[REG-GTFS-01]")
        assert ParquetContractValidator.validate_file(self.db, route_pq, route_c, require_misc=True, rule_tag="[REG-GTFS-01]")

        bad_pq = self.given_parquet("t_stop_bad", {"id": "VARCHAR", "theme": "VARCHAR"}, [{"id": "'x'", "theme": "'transit'"}], filename="bad_stop.parquet")
        with pytest.raises(ValueError, match="REG-GTFS-01"):
            ParquetContractValidator.validate_file(self.db, bad_pq, stop_c, require_misc=True, rule_tag="[REG-GTFS-01]")

        # 3) POSIX fcntl.flock isolation (LOCK_EX exclusion, LOCK_SH concurrency, cache write lock)
        sb = self.tmp_path / "infra_sb"
        cfg: Dict[str, Any] = dict(prod_cfg)
        pbf_p = sb / "in/osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True)
        pbf_p.write_bytes(b"MOCK_OSM_PBF_INFRA_TEST_" * 100)
        cfg["global.valhalla_osm_pbf_path"] = pbf_p.as_posix()
        cfg["global.gtfs_root_dir"] = (sb / "in/gtfs").as_posix()
        (sb / "in/gtfs").mkdir(parents=True, exist_ok=True)
        cfg["global.gtfs_patched_base_dir"] = (sb / "infra/gtfs_patched").as_posix()
        cfg["global.transit_baseline_dir"] = (sb / "infra/transit_baseline").as_posix()
        cfg["global.valhalla_tiles_base_dir"] = (sb / "infra/valhalla_tiles").as_posix()
        cfg["global.valhalla_cache_dir"] = (sb / "infra/valhalla_cache").as_posix()
        cfg["global.infra_manifest_path"] = (sb / "infra/manifests/infra_manifest.json").as_posix()
        cfg["global.active_toi"] = "brussels"
        cfg["infra_swap_and_healthcheck.skip_docker_recreate"] = True
        cfg["infra_swap_and_healthcheck.health_wait_max_sec"] = 0
        cfg["infra_swap_and_healthcheck.health_retry_interval_sec"] = 1

        swap_lock_p = resolve_infra_swap_lock_path(cfg)
        with infra_swap_lock(swap_lock_p, exclusive=True):
            with pytest.raises(TimeoutError, match=r"\[GLOBAL-ARC-52\]"):
                with infra_swap_lock(swap_lock_p, exclusive=True, timeout_sec=0.15):
                    pass
        with infra_swap_lock(swap_lock_p, exclusive=False):
            with infra_swap_lock(swap_lock_p, exclusive=False, timeout_sec=0.2):
                pass

        cache_info = resolve_valhalla_cache_paths(cfg)
        with valhalla_cache_write_lock(cache_info["cache_dir"]):
            with pytest.raises(TimeoutError, match=r"\[GLOBAL-ARC-52\]"):
                with valhalla_cache_write_lock(cache_info["cache_dir"], timeout_sec=0.15):
                    pass
        self.given_table(
            "v_delta_lock_test",
            ParquetContractValidator.get_valhalla_edges_res11_cache_contract(),
            [{"origin_res11": "10::BIGINT", "target_res11": "20::BIGINT", "mode": "'auto'", "travel_time_sec": "42::SMALLINT", "network_dist_m": "300::INTEGER"}],
        )
        assert upsert_edge_cache_atomic(
            self.db, cache_info["edges_res11_path"], "v_delta_lock_test", "origin_res11", 1000,
            ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), 32000,
        ) == 1
        assert upsert_probe_cache_atomic(
            self.db, cache_info["transit_probes_res9_path"], [(100, 200, 600, 300, 2.0, 5000)], 1000,
            ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), 32000,
        ) == 1
        cm_written = write_valhalla_cache_manifest(cache_info, {"edges_res11_cache": {"rows": 1}})
        assert cm_written.is_file() and json.loads(cm_written.read_text(encoding="utf-8"))["schema_version"] == "infra_v3"

        # 4) Atomic symlink swap + automatic rollback on health probe failure
        graph_hash = compute_valhalla_graph_fingerprint(cfg)[0]
        tiles_base = Path(cfg["global.valhalla_tiles_base_dir"])
        prev_hash = "0000111122223333"
        (tiles_base / prev_hash).mkdir(parents=True, exist_ok=True)
        (tiles_base / graph_hash).mkdir(parents=True, exist_ok=True)
        (tiles_base / graph_hash / "valhalla_tiles.tar").write_bytes(b"MOCK_TAR_BYTES")
        (tiles_base / graph_hash / "valhalla.json").write_text('{"mjolnir":{}}\n', encoding="utf-8")
        (tiles_base / graph_hash / "valhalla_tiles_manifest.json").write_text(
            json.dumps({"graph_hash": graph_hash, "schema_version": "infra_v2"}), encoding="utf-8"
        )
        active_link = tiles_base / "active"
        os.symlink(prev_hash, active_link)

        run_dir = sb / "runs/INFRA_20261123T100000_2026-09-09_20261002_brussels"
        swap_out = run_dir / "30_infra_swap_and_healthcheck"
        swap_proc = InfraSwapAndHealthcheckProcessor(self.db, config=cfg)
        with patch(
            "core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.TransitBaselineTool.check_valhalla_multimodal_health",
            side_effect=RuntimeError("[REG-VAL-06] /transit_available istransit=False"),
        ):
            with pytest.raises(RuntimeError, match=r"\[REG-VAL-06\]"):
                swap_proc.process_swap_and_healthcheck(run_dir, swap_out)
        assert os.readlink(active_link) == prev_hash, "Failed swap must roll back active symlink to prev_hash"

        with patch(
            "core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.TransitBaselineTool.check_valhalla_multimodal_health",
            side_effect=[RuntimeError("[REG-VAL-06] boot"), {"prereqs_ok": True, "endpoints": {"http://valhalla:8002": {"istransit": True, "multimodal_time_s": 420.0}}}],
        ) as mock_hc, patch("core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap.time.sleep"):
            cfg_retry = dict(cfg, **{"infra_swap_and_healthcheck.health_wait_max_sec": 5})
            swap_res = InfraSwapAndHealthcheckProcessor(self.db, config=cfg_retry).process_swap_and_healthcheck(run_dir, swap_out)
            assert mock_hc.call_count == 2 and all(c.kwargs.get("quiet_errors") is True for c in mock_hc.call_args_list)
        assert swap_res["graph_hash"] == graph_hash and os.readlink(active_link) == graph_hash
        assert "health_verified_at_utc" in json.loads((tiles_base / graph_hash / "valhalla_tiles_manifest.json").read_text(encoding="utf-8"))

        # 5) Graph idempotence, atomic infra_manifest.json hash isolation & toggle_aliases persistent fallback
        graph_proc = InfraBuildValhallaGraphProcessor(self.db, config=cfg)
        with patch.object(graph_proc, "run_valhalla_docker_substep") as mock_docker:
            g_res = graph_proc.process_build_valhalla_graph(run_dir, run_dir / "20_infra_build_valhalla_graph")
            assert g_res["status"] == "skipped_idempotent" and mock_docker.call_count == 0

        v3_paths = resolve_valhalla_v3_cache_paths(cfg)
        pyr_c = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        sh_pq = self.given_parquet("t_iso_sh", pyr_c, [{"origin_h3": "617700169958293503::BIGINT", "origin_res": "9::SMALLINT", "target_h3": "617700169958293503::BIGINT", "target_res": "9::SMALLINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"}], filename="sh_iso.parquet")
        tr_pq = self.given_parquet("t_iso_tr", pyr_c, [{"origin_h3": "617700169958293503::BIGINT", "origin_res": "9::SMALLINT", "target_h3": "617700169958293503::BIGINT", "target_res": "9::SMALLINT", "mode": "'transit'", "min_contour_min": "5::SMALLINT"}, {"origin_h3": "617700169958293503::BIGINT", "origin_res": "9::SMALLINT", "target_h3": "617700169958293504::BIGINT", "target_res": "9::SMALLINT", "mode": "'transit'", "min_contour_min": "10::SMALLINT"}], filename="tr_iso.parquet")
        req_tiles = compute_required_h3_res6(cfg["global.toi_brussels"])
        sh_dir, tr_dir = Path(v3_paths["shared_isochrones_dir"]), Path(v3_paths["transit_isochrones_dir"])
        sh_dir.mkdir(parents=True, exist_ok=True); tr_dir.mkdir(parents=True, exist_ok=True)
        sh_b, tr_b = sh_pq.read_bytes(), tr_pq.read_bytes()
        for t_hex in req_tiles:
            (sh_dir / format_h3_res6_v3_partition_filename(t_hex, "isochrones_shared", str(v3_paths["osm_graph_hash"]))).write_bytes(sh_b)
            (tr_dir / format_h3_res6_v3_partition_filename(t_hex, "isochrones_transit", str(v3_paths["gtfs_bundle_hash"]))).write_bytes(tr_b)
        write_valhalla_v3_manifests_atomic(v3_paths, {"shared_isochrones": {"tiles": {t: {"status": "complete", "rows": 1, "size_bytes": len(sh_b)} for t in req_tiles}}, "transit_isochrones": {"tiles": {t: {"status": "complete", "rows": 2, "size_bytes": len(tr_b)} for t in req_tiles}}})
        im_path = Path(cfg["global.infra_manifest_path"]); im_path.parent.mkdir(parents=True, exist_ok=True)
        im_path.write_text(json.dumps({"graph_hash": "oldhash000000000", "legacy_fingerprint": "oldlegacy", "isochrones_coverage_tois": ["namur"]}), encoding="utf-8")
        iso_res = InfraBuildIsochronesRes9Processor(self.db, config=cfg).process_build_isochrones_res9(run_dir, run_dir / "40_infra_build_isochrones_res9")
        assert iso_res["status"] == "skipped_idempotent" and iso_res["cache_layout"] == "h3_res6_v3" and Path(v3_paths["profile_manifest_path"]).is_file()
        im_doc = json.loads(im_path.read_text(encoding="utf-8"))
        assert im_doc["schema_version"] == "infra_v3" and im_doc["cache_layout"] == "h3_res6_v3" and im_doc["active_gtfs_profile"] == "benelux_fr_de__gtfs_peak"
        assert im_doc["graph_hash"] == graph_hash and im_doc["isochrones_coverage_tois"] == ["brussels"] and "legacy_fingerprint" not in im_doc

        gtfs_rel, gtfs_bundle_hash = str(cfg["global.gtfs_release"]), compute_gtfs_bundle_fingerprint(cfg)[0]
        (Path(cfg["global.transit_baseline_dir"]) / gtfs_bundle_hash).mkdir(parents=True, exist_ok=True)
        (Path(cfg["global.transit_baseline_dir"]) / gtfs_rel).mkdir(parents=True, exist_ok=True)
        prev_cap = sb / "prior_runs" / f"INFRA_20261123T090000_{cfg['global.osm_release']}_{gtfs_rel}_brussels" / "logs"
        prev_cap.mkdir(parents=True, exist_ok=True)
        (prev_cap / "telemetry_events.parquet").write_bytes(b"PAR1")
        ov_dir = sb / "override"
        with patch("tools.mixins.toggle_aliases.mixin_cli_actions.load_config", return_value=dict(cfg)):
            ov_p = generate_override_file(
                parse_aliases("30,40,45", infra_spec["execution_order"]), infra_spec["execution_order"],
                override_dir=ov_dir, toi_override="brussels", runs_base_dir=sb / "prior_runs", dag_name="infra",
            )
        ov_txt = ov_p.read_text(encoding="utf-8")
        assert f"fallback_infra_build_valhalla_graph_dir = {(tiles_base / graph_hash).as_posix()}" in ov_txt
        assert f"fallback_infra_build_transit_baseline_dir = {(Path(cfg['global.transit_baseline_dir']) / gtfs_bundle_hash).as_posix()}" in ov_txt
        from tools.mixins.toggle_aliases.mixin_stage_resolver import StageFallbackResolverMixin
        assert StageFallbackResolverMixin._resolve_persistent_fallback("infra_build_isochrones_res9", cfg) == cache_info["profile_cache_dir"] and StageFallbackResolverMixin._resolve_persistent_fallback("infra_build_transit_isochrones", cfg) == cache_info["profile_cache_dir"] and StageFallbackResolverMixin._resolve_persistent_fallback("infra_build_transit_probes", cfg) == cache_info["profile_cache_dir"]

        # 6) run_infra_check() validates cache_manifest.json & ZSTD compression on transit_baseline
        tb_dir = Path(cfg["global.transit_baseline_dir"]) / gtfs_bundle_hash
        (tb_dir / "transit_baseline_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "gtfs_bundle_hash": gtfs_bundle_hash}), encoding="utf-8")
        cm_p = cache_info["manifest_path"]
        cm_bak = cm_p.read_text(encoding="utf-8")
        cm_p.unlink()
        with pytest.raises(RuntimeError, match=r"Missing cache_manifest\.json"):
            TransitBaselineTool.run_infra_check(cfg)
        cm_p.write_text('{"graph_fingerprint":"badhash"}', encoding="utf-8")
        with pytest.raises(RuntimeError, match=r"cache_manifest graph_fingerprint"):
            TransitBaselineTool.run_infra_check(cfg)
        cm_p.write_text(cm_bak, encoding="utf-8")
        snappy_tb = self.given_parquet("t_stop_snappy", stop_c, [{"id": "'stib_1'", "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.84)'))", "theme": "'transit'", "type": "'stop'", "version": "1::INTEGER", "bbox": "{'xmin': 4.35, 'ymin': 50.84, 'xmax': 4.35, 'ymax': 50.84}", "update_time": "'2026-10-13T08:00:00'", "misc": "{'operator': 'STIB', 'name': 'Gare', 'stop_code': '101', 'route_type': 'stop_metro', 'route_types': ['stop_metro']::VARCHAR[]}"}], filename="snappy_stop.parquet", compression="SNAPPY")
        (tb_dir / "transit_stop_baseline.parquet").write_bytes(snappy_tb.read_bytes())
        with pytest.raises(RuntimeError, match=r"Non-ZSTD compression"):
            TransitBaselineTool.run_infra_check(cfg)
