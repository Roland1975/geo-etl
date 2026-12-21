# tests/global_arc/scale_up/test_GLOBAL_ARC_46_metrics_registry_parquet.py

import json
from pathlib import Path
import shutil
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_registry import get_all_dag_stage_ids
from core.utils.logging.metrics_registry_prune import prune_metrics_registry_to_disk_runs
from core.utils.logging.metrics_registry_sink import (
    _RUN_METRICS_SCHEMA, _SPILL_RUN_COLS, _SPILL_STAGE_COLS, _STAGE_COST_BUCKETS, _STAGE_METRICS_SCHEMA, _TRACEABILITY_COLS,
    backfill_metrics_registry, extract_run_metrics_rows, record_run_metrics,
)
from core.utils.logging.parquet_telemetry_sink import _EVENT_SCHEMA, _HEARTBEAT_SCHEMA
import main as main_mod
from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc46MetricsRegistryParquet(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-46] [GLOBAL-ARC-50] Multi-DAG Parquet metrics registry contract, Z-Order, extraction & atomic upsert."""

    def test_GLOBAL_ARC_46_metrics_registry_parquet(self) -> None:
        # 1. 1-to-1 SSOT alignment: YAML <-> ParquetContractValidator <-> PyArrow schemas
        yaml_data = yaml.safe_load(Path("config/contracts/contract_metrics_registry.yaml").read_text(encoding="utf-8"))
        by_cid = {c["contract_id"]: c for c in yaml_data["contracts"]}
        assert set(by_cid.keys()) == {"run_metrics", "stage_metrics", "crescendo_matrix"}
        run_c, stg_c, mat_c = ParquetContractValidator.get_run_metrics_contract(), ParquetContractValidator.get_stage_metrics_contract(), ParquetContractValidator.get_crescendo_matrix_contract()
        assert len(run_c) == 39 and len(stg_c) == 16 and len(mat_c) == 22
        assert {c["name"]: c["type"] for c in by_cid["run_metrics"]["columns"]} == run_c and {c["name"]: c["type"] for c in by_cid["stage_metrics"]["columns"]} == stg_c
        type_map = {"VARCHAR": "string", "INTEGER": "int32", "BIGINT": "int64", "DOUBLE": "double"}
        assert {f.name: str(f.type) for f in _RUN_METRICS_SCHEMA} == {k: type_map[v] for k, v in run_c.items()}
        assert {f.name: str(f.type) for f in _STAGE_METRICS_SCHEMA} == {k: type_map[v] for k, v in stg_c.items()}
        assert [f.name for f in _RUN_METRICS_SCHEMA] == list(run_c.keys()) and [f.name for f in _STAGE_METRICS_SCHEMA] == list(stg_c.keys())

        # 2. Build 3 hermetic capsules (ISO_, INFRA_ legacy settings.ini + yaml/pipeline.yaml, OVERTURE_)
        runs_root = self.tmp_path / "runs"
        iso_dir = runs_root / "ISO_20261128T100000_2026-10-21.0_brussels_brussels"
        (iso_dir / "logs").mkdir(parents=True, exist_ok=True)
        (iso_dir / "reports").mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({"x": [1]}), iso_dir / "reports" / "dummy.parquet", compression="zstd")
        iso_trace = {"build_id": "b335-lot185.2", "lot_id": "lot185.2", "batch_id": "ISO_20261207_222631_lot185.2", "git_commit": "df6d6a50"}
        (iso_dir / "lineage_manifest.json").write_text(
            json.dumps({
                "schema_version": "lineage_v1", "run_id": iso_dir.name, "dag_name": "iso", "created_at_utc": "2026-11-28T10:00:00+00:00",
                "profile": "gtfs_peak_brussels", "active_toi": "brussels", "overture_dataset": "brussels", "overture_release": "2026-10-21.0",
                "drop_date": "2026-11-26", "osm_pbf_hash": "osm_h1", "gtfs_bundle_hash": "gtfs_h1", "valhalla_graph_hash": "val_h1",
                "cache_res6_hash": "cache_h1", "res6_scope": ["861fa4047ffffff", "861fa4057ffffff", "861fa4067ffffff", "861fa4077ffffff"], **iso_trace,
            }),
            encoding="utf-8",
        )
        iso_hbs = [
            {"id": 1, "ts_utc": "2026-11-28T10:00:00Z", "elapsed_s": 0.0, "stage_id": "route_valhalla_sparse_res11", "stage_name": "35", "sub_step": "STAGE_START", "etl_cpu_pct": 100.0, "etl_ram_mb": 1024.0, "valhalla1_cpu_pct": 50.0, "valhalla1_ram_mb": 2048.0, "valhalla2_cpu_pct": 50.0, "valhalla2_ram_mb": 1500.0, "temp_spill_files": 0, "temp_spill_mb": 12.5, "duckdb_spill_mb": 2.5, "app_chunks_mb": 10.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
            {"id": 2, "ts_utc": "2026-11-28T10:00:10Z", "elapsed_s": 10.0, "stage_id": "route_valhalla_sparse_res11", "stage_name": "35", "sub_step": "35.2_http", "etl_cpu_pct": 100.0, "etl_ram_mb": 2048.0, "valhalla1_cpu_pct": 100.0, "valhalla1_ram_mb": 3072.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 1024.0, "temp_spill_files": 1, "temp_spill_mb": 25.0, "duckdb_spill_mb": 5.0, "app_chunks_mb": 20.0, "stage_out_files": 1, "progress_done": 100, "progress_total": 100, "rate_req_s": 10.0},
            {"id": 3, "ts_utc": "2026-11-28T10:00:15Z", "elapsed_s": 20.0, "stage_id": "compute_tt_matrix_res12", "stage_name": "38", "sub_step": "STAGE_END", "etl_cpu_pct": 200.0, "etl_ram_mb": 4096.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 512.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 512.0, "temp_spill_files": 0, "temp_spill_mb": 15.0, "duckdb_spill_mb": 1.5, "app_chunks_mb": 13.5, "stage_out_files": 1, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
        ]
        iso_evs = [{"id": 1, "ts_utc": "2026-11-28T10:00:20Z", "elapsed_s": 20.0, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": "ETL DAG PIPELINE FINISHED"}]
        pq.write_table(pa.Table.from_pylist(iso_hbs, schema=_HEARTBEAT_SCHEMA), iso_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")
        pq.write_table(pa.Table.from_pylist(iso_evs, schema=_EVENT_SCHEMA), iso_dir / "logs" / "telemetry_events.parquet", compression="zstd")
        (iso_dir / "38_compute_tt_matrix_res12").mkdir(parents=True, exist_ok=True)
        self.given_parquet("res12_tt_matrix", ParquetContractValidator.get_tt_matrix_res12_contract(), rows=[{"h3_res12": 631060208100000000 + i} for i in range(20)], filename=f"runs/{iso_dir.name}/38_compute_tt_matrix_res12/res12_tt_matrix.parquet")

        infra_dir = runs_root / "INFRA_20261127T180000_2026-11-26_benelux__gtfs_peak_brussels"
        for sub_d in ("logs", "yaml"): (infra_dir / sub_d).mkdir(parents=True, exist_ok=True)
        (infra_dir / "yaml" / "pipeline.yaml").write_text("build_id: b310-lot178\n", encoding="utf-8")
        (infra_dir / "settings.ini").write_text("[global]\nactive_gtfs_profile = gtfs_peak_brussels\nactive_infra_drop = 2026-11-26\n", encoding="utf-8")
        infra_hbs = [
            {"id": 1, "ts_utc": "2026-11-27T18:00:00Z", "elapsed_s": 3.0, "stage_id": "infra_prep_gtfs", "stage_name": "02", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
            {"id": 2, "ts_utc": "2026-11-27T18:01:00Z", "elapsed_s": 120.0, "stage_id": "infra_build_valhalla_graph", "stage_name": "04", "sub_step": "STAGE_END", "etl_cpu_pct": 400.0, "etl_ram_mb": 8192.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
            {"id": 3, "ts_utc": "2026-11-27T18:02:00Z", "elapsed_s": 40.0, "stage_id": "infra_build_isochrones_res9", "stage_name": "06", "sub_step": "STAGE_END", "etl_cpu_pct": 200.0, "etl_ram_mb": 1024.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 8, "progress_total": 8, "rate_req_s": 0.0},
        ]
        pq.write_table(pa.Table.from_pylist(infra_hbs, schema=_HEARTBEAT_SCHEMA), infra_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")

        ov_dir = runs_root / "OVERTURE_20261126T120000_2026-10-21.0_benelux"
        (ov_dir / "logs").mkdir(parents=True, exist_ok=True)
        (ov_dir / "settings.ini").write_text("[overture_fetch_raw]\ncandidate_release = 2026-10-21.0\ncandidate_dataset = benelux\n", encoding="utf-8")
        ov_hbs = [
            {"id": 1, "ts_utc": "2026-11-26T12:00:00Z", "elapsed_s": 50.0, "stage_id": "overture_fetch_raw", "stage_name": "01", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
            {"id": 2, "ts_utc": "2026-11-26T12:01:00Z", "elapsed_s": 12.0, "stage_id": "overture_build_road_network", "stage_name": "48", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
            {"id": 3, "ts_utc": "2026-11-26T12:02:00Z", "elapsed_s": 8.0, "stage_id": "overture_build_habitable_origins", "stage_name": "58", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
        ]
        pq.write_table(pa.Table.from_pylist(ov_hbs, schema=pa.schema(list(_HEARTBEAT_SCHEMA)[:29])), ov_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")

        # 3. Verify multi-DAG extraction & unit costs
        fake_pbf = self.tmp_path / "sample.osm.pbf"
        fake_pbf.write_bytes(b"0" * (1024 * 1024))
        metrics_dir = self.tmp_path / "metrics"
        cfg = {"global.metrics_dir": metrics_dir.as_posix(), "global.valhalla_osm_pbf_path": fake_pbf.as_posix()}

        iso_run, iso_stgs = extract_run_metrics_rows(iso_dir, config=cfg)
        assert iso_run["dag_name"] == "iso" and iso_run["status"] == "SUCCESS"
        assert iso_run["res6_tiles_count"] == 4 and iso_run["res12_cells_count"] == 20
        assert iso_run["cost_iso_s"] == pytest.approx(30.0) and iso_run["cost_cache_res6_s"] == pytest.approx(10.0)
        assert iso_run["cost_iso_s_per_res6"] == pytest.approx(7.5) and iso_run["cpu_time_s"] == pytest.approx(20.0)
        assert iso_run["max_rss_mb"] == pytest.approx(4096.0) and iso_run["valhalla_max_rss_mb"] == pytest.approx(3072.0)
        assert iso_run["temp_spill_peak_mb"] == pytest.approx(25.0) and iso_run["duckdb_spill_peak_mb"] == pytest.approx(5.0) and iso_run["app_chunks_peak_mb"] == pytest.approx(20.0)
        stg_by_id = {s["stage_id"]: s for s in iso_stgs}
        assert stg_by_id["route_valhalla_sparse_res11"]["duckdb_spill_mb"] == pytest.approx(5.0) and stg_by_id["route_valhalla_sparse_res11"]["app_chunks_mb"] == pytest.approx(20.0)
        assert stg_by_id["compute_tt_matrix_res12"]["duckdb_spill_mb"] == pytest.approx(1.5) and stg_by_id["compute_tt_matrix_res12"]["app_chunks_mb"] == pytest.approx(13.5)
        assert {s["stage_id"]: s["cost_bucket"] for s in iso_stgs} == {"compute_tt_matrix_res12": "iso", "route_valhalla_sparse_res11": "iso"}
        assert "reports" not in {s["stage_id"] for s in iso_stgs}
        assert all(iso_run[k] == v for k, v in iso_trace.items()) and all(all(s[k] == v for k, v in iso_trace.items()) for s in iso_stgs)

        infra_run, infra_stgs = extract_run_metrics_rows(infra_dir, config=cfg)
        assert infra_run["dag_name"] == "infra" and infra_run["cost_gtfs_compile_s"] == pytest.approx(3.0)
        assert infra_run["cost_valhalla_build_s"] == pytest.approx(120.0) and infra_run["res6_tiles_computed"] == 8
        assert infra_run["cost_cache_res6_s_per_tile"] == pytest.approx(5.0)
        assert any(s["cost_bucket"] == "valhalla_build" for s in infra_stgs)
        assert infra_run["build_id"] == "b310-lot178" and infra_run["lot_id"] == "lot178.0" and infra_run["batch_id"] == "" and infra_run["git_commit"] == ""
        assert all(s["build_id"] == "b310-lot178" and s["lot_id"] == "lot178.0" for s in infra_stgs)

        # 3b. Exhaustive 29/29 Multi-DAG _STAGE_COST_BUCKETS + Stage 45/55 & 48/58 extraction
        all_dag_ids = set(get_all_dag_stage_ids(self.config))
        assert len(all_dag_ids) == 29 and all_dag_ids.issubset(_STAGE_COST_BUCKETS.keys())
        assert _STAGE_COST_BUCKETS["overture_build_road_network"] == "overture" and _STAGE_COST_BUCKETS["overture_build_habitable_origins"] == "overture"
        assert _STAGE_COST_BUCKETS["infra_build_transit_isochrones"] == "cache_res6" and _STAGE_COST_BUCKETS["infra_build_transit_probes"] == "cache_res6"
        assert all(_STAGE_COST_BUCKETS[s] == "exports" for s in ("exp_build_canonical_packs", "exp_build_rollups_and_gis", "exp_assemble_portal_kits_and_map", "exp_validate_sandbox_and_publish"))
        ov_run, ov_stgs = extract_run_metrics_rows(ov_dir, config=cfg)
        assert ov_run["cost_overture_s"] == pytest.approx(70.0) and all(s["cost_bucket"] == "overture" for s in ov_stgs)
        assert ov_run["duckdb_spill_peak_mb"] == 0.0 and ov_run["app_chunks_peak_mb"] == 0.0 and all(s["duckdb_spill_mb"] == 0.0 and s["app_chunks_mb"] == 0.0 for s in ov_stgs)
        s45_dir = self.tmp_path / "INFRA_20261207T190000_2026-12-04_benelux_fr_de__gtfs_peak_brussels"
        (s45_dir / "logs").mkdir(parents=True, exist_ok=True)
        s45_hbs = [
            {"id": 1, "ts_utc": "2026-12-07T19:00:00Z", "elapsed_s": 18.0, "stage_id": "infra_build_transit_isochrones", "stage_name": "45", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 6, "progress_total": 6, "rate_req_s": 0.0},
            {"id": 2, "ts_utc": "2026-12-07T19:00:30Z", "elapsed_s": 12.0, "stage_id": "infra_build_transit_probes", "stage_name": "55", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
        ]
        pq.write_table(pa.Table.from_pylist(s45_hbs, schema=pa.schema(list(_HEARTBEAT_SCHEMA)[:18])), s45_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")
        s45_run, s45_stgs = extract_run_metrics_rows(s45_dir, config=cfg)
        assert s45_run["cost_cache_res6_s"] == pytest.approx(30.0) and s45_run["res6_tiles_computed"] == 6 and s45_run["cost_cache_res6_s_per_tile"] == pytest.approx(5.0)
        assert s45_run["duckdb_spill_peak_mb"] == 0.0 and s45_run["app_chunks_peak_mb"] == 0.0 and all(s["duckdb_spill_mb"] == 0.0 and s["app_chunks_mb"] == 0.0 for s in s45_stgs)
        assert {s["stage_id"]: s["cost_bucket"] for s in s45_stgs} == {"infra_build_transit_isochrones": "cache_res6", "infra_build_transit_probes": "cache_res6"}

        # 4. Atomic idempotent upsert + flock + ZSTD + backfill Z-Order
        run_p, stg_p = record_run_metrics(iso_dir, cfg)
        record_run_metrics(iso_dir, cfg)
        assert pq.read_table(run_p).num_rows == 1 and (metrics_dir / ".metrics.lock").is_file()
        assert not list(metrics_dir.glob(".*.tmp.*"))
        assert pq.ParquetFile(run_p).metadata.row_group(0).column(0).compression == "ZSTD"
        assert pq.ParquetFile(stg_p).metadata.row_group(0).column(0).compression == "ZSTD"

        bf = backfill_metrics_registry(runs_root, metrics_dir, config=cfg)
        assert bf["scanned"] == 3 and bf["recorded"] == 3 and bf["skipped"] == 0
        t_runs = pq.read_table(run_p).to_pylist()
        assert [r["dag_name"] for r in t_runs] == ["overture", "infra", "iso"]

        # 4b. Partitioned multi-DAG backfill + noise dir ignored + dual-layout collision Fail-Fast [GLOBAL-ARC-52]
        runs_part = self.tmp_path / "runs_part"
        for sub, src in (("iso", iso_dir), ("infra", infra_dir), ("overture", ov_dir)):
            shutil.copytree(src, runs_part / sub / src.name)
        (runs_part / "run_disk").mkdir(parents=True, exist_ok=True)
        m_part = self.tmp_path / "metrics_part"
        bf_part = backfill_metrics_registry(runs_part, m_part, config=cfg)
        assert bf_part["scanned"] == 3 and bf_part["recorded"] == 3 and bf_part["skipped"] == 0
        assert [r["dag_name"] for r in pq.read_table(m_part / "run_metrics.parquet").to_pylist()] == ["overture", "infra", "iso"]
        assert ParquetContractValidator.validate_file(self.db, m_part / "run_metrics.parquet", run_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        shutil.copytree(iso_dir, runs_part / iso_dir.name)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-52\].*collision"):
            backfill_metrics_registry(runs_part, m_part, config=cfg)

        # 5. Z-Order [GLOBAL-ARC-50] & Flat [GLOBAL-ARC-45] validation under preserve_insertion_order=false
        self.db.execute("PRAGMA preserve_insertion_order=false")
        assert ParquetContractValidator.validate_file(self.db, run_p, run_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        assert ParquetContractValidator.validate_file(self.db, stg_p, stg_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        bad_run_p = self.tmp_path / "bad_run_metrics.parquet"
        pq.write_table(pa.Table.from_pylist(list(reversed(t_runs)), schema=_RUN_METRICS_SCHEMA), bad_run_p, compression="zstd")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
            ParquetContractValidator.validate_file(self.db, bad_run_p, run_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        bad_stg_p = self.tmp_path / "bad_stage_metrics.parquet"
        t_stgs = pq.read_table(stg_p).to_pylist()
        pq.write_table(pa.Table.from_pylist(list(reversed(t_stgs)), schema=_STAGE_METRICS_SCHEMA), bad_stg_p, compression="zstd")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
            ParquetContractValidator.validate_file(self.db, bad_stg_p, stg_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        nested_p = self.tmp_path / "nested_metrics.parquet"
        nested_tbl = pa.table({"run_id": ["r1"], "stage_id": ["s1"], "cost_bucket": ["iso"], "tags": [["a"]]})
        pq.write_table(nested_tbl, nested_p, compression="zstd")
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-45\]"):
            ParquetContractValidator.validate_file(self.db, nested_p, stg_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")

        # 5b. Transparent migration from legacy 33c/10c & 37c/14c Parquets -> 39c/16c (0 NULL, Z-Order OK)
        mig_dir = self.tmp_path / "metrics_mig"
        mig_dir.mkdir(parents=True, exist_ok=True)
        drop_33 = set(_TRACEABILITY_COLS) | set(_SPILL_RUN_COLS)
        drop_10 = set(_TRACEABILITY_COLS) | set(_SPILL_STAGE_COLS)
        leg33_run_sch, leg10_stg_sch = pa.schema([f for f in _RUN_METRICS_SCHEMA if f.name not in drop_33]), pa.schema([f for f in _STAGE_METRICS_SCHEMA if f.name not in drop_10])
        pq.write_table(pa.Table.from_pylist([{k: v for k, v in ov_run.items() if k not in drop_33}], schema=leg33_run_sch), mig_dir / "run_metrics.parquet", compression="zstd")
        pq.write_table(pa.Table.from_pylist([{k: v for k, v in ov_stgs[0].items() if k not in drop_10}], schema=leg10_stg_sch), mig_dir / "stage_metrics.parquet", compression="zstd")
        m_run_p, m_stg_p = record_run_metrics(iso_dir, {**cfg, "global.metrics_dir": mig_dir.as_posix()})
        m_runs, m_stgs = pq.read_table(m_run_p), pq.read_table(m_stg_p)
        assert len(m_runs.schema) == 39 and m_runs.num_rows == 2 and len(m_stgs.schema) == 16
        by_mrun = {r["run_id"]: r for r in m_runs.to_pylist()}
        assert all(by_mrun[ov_dir.name][c] == "" for c in _TRACEABILITY_COLS) and all(by_mrun[ov_dir.name][c] == 0.0 for c in _SPILL_RUN_COLS)
        assert all(by_mrun[iso_dir.name][c] == iso_trace[c] for c in _TRACEABILITY_COLS) and by_mrun[iso_dir.name]["duckdb_spill_peak_mb"] == pytest.approx(5.0) and by_mrun[iso_dir.name]["app_chunks_peak_mb"] == pytest.approx(20.0)
        assert all(r[c] is not None for r in m_stgs.to_pylist() for c in (*_TRACEABILITY_COLS, *_SPILL_STAGE_COLS))
        assert ParquetContractValidator.validate_file(self.db, m_run_p, run_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        assert ParquetContractValidator.validate_file(self.db, m_stg_p, stg_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")

        # 5c. Transparent 37c/14c -> 39c/16c migration via prune_metrics_registry_to_disk_runs()
        mig37_dir = self.tmp_path / "metrics_mig37"
        mig37_dir.mkdir(parents=True, exist_ok=True)
        leg37_run_sch, leg14_stg_sch = pa.schema([f for f in _RUN_METRICS_SCHEMA if f.name not in _SPILL_RUN_COLS]), pa.schema([f for f in _STAGE_METRICS_SCHEMA if f.name not in _SPILL_STAGE_COLS])
        pq.write_table(pa.Table.from_pylist([{k: v for k, v in r.items() if k not in _SPILL_RUN_COLS} for r in (ov_run, iso_run)], schema=leg37_run_sch), mig37_dir / "run_metrics.parquet", compression="zstd")
        pq.write_table(pa.Table.from_pylist([{k: v for k, v in s.items() if k not in _SPILL_STAGE_COLS} for s in (*ov_stgs, *iso_stgs)], schema=leg14_stg_sch), mig37_dir / "stage_metrics.parquet", compression="zstd")
        pr_res = prune_metrics_registry_to_disk_runs(mig37_dir, runs_root, config=self.config, dry_run=False)
        assert pr_res["kept_runs"] == 2 and pr_res["pruned_runs"] == 0
        p_runs, p_stgs = pq.read_table(mig37_dir / "run_metrics.parquet"), pq.read_table(mig37_dir / "stage_metrics.parquet")
        assert len(p_runs.schema) == 39 and len(p_stgs.schema) == 16
        assert all(r[c] == 0.0 for r in p_runs.to_pylist() for c in _SPILL_RUN_COLS) and all(r[c] == 0.0 for r in p_stgs.to_pylist() for c in _SPILL_STAGE_COLS)
        assert ParquetContractValidator.validate_file(self.db, mig37_dir / "run_metrics.parquet", run_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        assert ParquetContractValidator.validate_file(self.db, mig37_dir / "stage_metrics.parquet", stg_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")

        # 6. Fail-Fast [GLOBAL-ARC-25] & main.py hermetic guard (absolute base_dir + relative metrics_dir)
        with pytest.raises(KeyError, match=r"global\.metrics_dir"):
            record_run_metrics(iso_dir, {})
        mock_cfg = {**self.config, "global.output_base_dir": (self.tmp_path / "abs_runs").as_posix(), "global.metrics_dir": "data/metrics", **{k: False for k in self.config if k.endswith(".enabled")}}
        with patch.object(main_mod, "freeze_run_artifacts"), patch.object(main_mod, "verify_active_footprint_preflight"), patch.object(main_mod, "verify_infra_preflight"), patch.object(main_mod, "verify_overture_preflight"), patch.object(main_mod, "verify_lineage_pinning"), patch.object(main_mod, "execute_dag_stages"), patch.object(main_mod, "export_infra_maps"), patch.object(main_mod, "record_run_metrics") as mock_rec:
            main_mod.main(dag_name="iso", config=mock_cfg)
            mock_rec.assert_not_called()
        assert len(list((self.tmp_path / "abs_runs" / "iso").glob("ISO_*"))) == 1 and list((self.tmp_path / "abs_runs").glob("ISO_*")) == []
