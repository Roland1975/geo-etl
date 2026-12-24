# tests/tool/devex_cli/test_TOOL_DEVEX_09_metrics_summary_and_forecast.py

import json, os, subprocess, sys
from pathlib import Path
import pyarrow as pa, pyarrow.parquet as pq, pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.logging.metrics_registry_sink import extract_run_metrics_rows
from core.utils.logging.parquet_telemetry_sink import _EVENT_SCHEMA, _HEARTBEAT_SCHEMA
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.make_help import MakeHelpTool
from tools.metrics_forecast import FORECAST_SCENARIOS, VALID_CACHE_MODES, MetricsForecastTool, main as metrics_main
from tools.mixins.audit_workspace import TOOL_MIXIN_SUBDIRS
from tools.mixins.metrics_forecast import MetricsAggregatorMixin, MetricsColdWarmMixin, MetricsForecasterMixin, mixin_metrics_forecaster


class TestToolDevex09MetricsSummaryAndForecast(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-09] [GLOBAL-ARC-46] [REG-VAL-11] Multi-DAG metrics-summary and N-tile metrics-forecast CLI."""

    def test_TOOL_DEVEX_09_metrics_summary_and_forecast(self) -> None:
        # 1. MRO integrity, Fail-Fast priors [GLOBAL-ARC-25] & TOOL_MIXIN_SUBDIRS registration
        assert issubclass(MetricsForecastTool, (MetricsForecasterMixin, MetricsColdWarmMixin, MetricsAggregatorMixin)) and VALID_CACHE_MODES == ("cold", "warm")
        assert "tools/mixins/metrics_forecast" in TOOL_MIXIN_SUBDIRS
        with pytest.raises(KeyError, match=r"metrics_forecast\.prior_gtfs_compile_s"): MetricsForecastTool.load_forecast_priors({})

        # 2. Build 4 hermetic capsules (ISO_, INFRA_, OVERTURE_, EXP_)
        runs_root, metrics_dir = self.tmp_path / "runs", self.tmp_path / "metrics"
        iso_dir = runs_root / "ISO_20261128T110000_2026-10-21.0_brussels_brussels"
        (iso_dir / "logs").mkdir(parents=True, exist_ok=True)
        (iso_dir / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "run_id": iso_dir.name, "dag_name": "iso", "created_at_utc": "2026-11-28T11:00:00+00:00", "profile": "benelux_fr_de__gtfs_peak", "active_toi": "brussels", "overture_dataset": "brussels", "overture_release": "2026-10-21.0", "drop_date": "2026-11-26", "osm_pbf_hash": "osm1", "gtfs_bundle_hash": "gtfs1", "valhalla_graph_hash": "val1", "cache_res6_hash": "c1", "res6_scope": ["861fa4047ffffff", "861fa4057ffffff", "861fa4067ffffff", "861fa4077ffffff"]}), encoding="utf-8")
        iso_hbs = [
            {"id": 1, "ts_utc": "2026-11-28T11:00:00Z", "elapsed_s": 12.0, "stage_id": "route_valhalla_sparse_res11", "stage_name": "35", "sub_step": "35.2_http", "etl_cpu_pct": 100.0, "etl_ram_mb": 2048.0, "valhalla1_cpu_pct": 80.0, "valhalla1_ram_mb": 3072.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 1024.0, "temp_spill_files": 0, "temp_spill_mb": 10.0, "stage_out_files": 1, "progress_done": 100, "progress_total": 100, "rate_req_s": 8.0},
            {"id": 2, "ts_utc": "2026-11-28T11:00:30Z", "elapsed_s": 28.0, "stage_id": "compute_tt_matrix_res12", "stage_name": "38", "sub_step": "STAGE_END", "etl_cpu_pct": 150.0, "etl_ram_mb": 4096.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 512.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 512.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 1, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
        ]
        iso_evs = [{"id": 1, "ts_utc": "2026-11-28T11:00:35Z", "elapsed_s": 28.0, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": "ETL DAG PIPELINE FINISHED"}]
        pq.write_table(pa.Table.from_pylist(iso_hbs, schema=_HEARTBEAT_SCHEMA), iso_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")
        pq.write_table(pa.Table.from_pylist(iso_evs, schema=_EVENT_SCHEMA), iso_dir / "logs" / "telemetry_events.parquet", compression="zstd")
        (iso_dir / "38_compute_tt_matrix_res12").mkdir(parents=True, exist_ok=True)
        self.given_parquet("res12_tt_matrix", ParquetContractValidator.get_tt_matrix_res12_contract(), rows=[{"h3_res12": 631060208100000000 + i} for i in range(40)], filename=f"runs/{iso_dir.name}/38_compute_tt_matrix_res12/res12_tt_matrix.parquet")

        infra_dir = runs_root / "INFRA_20261127T180000_2026-11-26_benelux_fr_de__gtfs_peak"
        (infra_dir / "logs").mkdir(parents=True, exist_ok=True)
        (infra_dir / "settings.ini").write_text("[global]\nactive_gtfs_profile = benelux_fr_de__gtfs_peak\nactive_infra_drop = 2026-11-26\n", encoding="utf-8")
        infra_hbs = [
            {"id": 1, "ts_utc": "2026-11-27T18:00:05Z", "elapsed_s": 10.0, "stage_id": "infra_prep_gtfs", "stage_name": "02", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
            {"id": 2, "ts_utc": "2026-11-27T18:02:00Z", "elapsed_s": 200.0, "stage_id": "infra_build_valhalla_graph", "stage_name": "04", "sub_step": "STAGE_END", "etl_cpu_pct": 400.0, "etl_ram_mb": 8192.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
            {"id": 3, "ts_utc": "2026-11-27T18:03:00Z", "elapsed_s": 80.0, "stage_id": "infra_build_isochrones_res9", "stage_name": "06", "sub_step": "STAGE_END", "etl_cpu_pct": 200.0, "etl_ram_mb": 1024.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 8, "progress_total": 8, "rate_req_s": 0.0},
        ]
        pq.write_table(pa.Table.from_pylist(infra_hbs, schema=_HEARTBEAT_SCHEMA), infra_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")

        ov_dir = runs_root / "OVERTURE_20261126T120000_2026-10-21.0_benelux"
        (ov_dir / "logs").mkdir(parents=True, exist_ok=True)
        (ov_dir / "settings.ini").write_text("[overture_fetch_raw]\ncandidate_release = 2026-10-21.0\ncandidate_dataset = benelux\n", encoding="utf-8")
        ov_hbs = [{"id": 1, "ts_utc": "2026-11-26T12:00:50Z", "elapsed_s": 60.0, "stage_id": "overture_fetch_raw", "stage_name": "01", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0}]
        pq.write_table(pa.Table.from_pylist(ov_hbs, schema=_HEARTBEAT_SCHEMA), ov_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")

        exp_dir = runs_root / "EXP_20261129T120000_2026-10-21.0_benelux_fr_de"
        (exp_dir / "logs").mkdir(parents=True, exist_ok=True)
        (exp_dir / "settings.ini").write_text("[global]\nactive_toi = benelux_fr_de\n", encoding="utf-8")
        exp_hbs = [
            {"id": 1, "ts_utc": "2026-11-29T12:00:10Z", "elapsed_s": 15.0, "stage_id": "exp_build_canonical_packs", "stage_name": "10", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
            {"id": 2, "ts_utc": "2026-11-29T12:00:25Z", "elapsed_s": 12.0, "stage_id": "exp_assemble_portal_kits_and_map", "stage_name": "30", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 256.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
        ]
        pq.write_table(pa.Table.from_pylist(exp_hbs, schema=_HEARTBEAT_SCHEMA), exp_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")

        # 3. Fail-Fast on missing registry, then --summary --backfill & filters
        cfg = {**self.config, "global.metrics_dir": metrics_dir.as_posix(), "global.output_base_dir": runs_root.as_posix()}
        tool = MetricsForecastTool(root_dir=Path("."), config=cfg)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-09\]"): tool.execute(mode="summary")

        res_sum = tool.execute(mode="summary", backfill=True)
        assert res_sum["backfill"]["scanned"] == 4 and res_sum["backfill"]["recorded"] == 4
        assert res_sum["summary"]["counts_by_dag"] == {"total": 4, "iso": 1, "infra": 1, "overture": 1, "exports": 1}
        m = res_sum["summary"]["metrics"]
        assert m["cost_gtfs_compile_s"]["median"] == pytest.approx(10.0) and m["cost_valhalla_build_s"]["median"] == pytest.approx(200.0)
        assert m["cost_cache_res6_s_per_tile"]["median"] == pytest.approx(6.5) and m["cost_overture_s"]["median"] == pytest.approx(60.0)
        assert m["cost_iso_s_per_res6"]["median"] == pytest.approx(10.0) and m["max_rss_mb"]["max"] == pytest.approx(8192.0)
        assert m["valhalla_max_rss_mb"]["max"] == pytest.approx(3072.0) and m["res12_per_res6_density"]["median"] == pytest.approx(10.0) and m["iso_disk_mb_per_res6"]["median"] > 0.0
        assert res_sum["summary"]["stage_buckets"]["exports"]["stages"] == 2
        assert "Cost_Bucket" in res_sum["report"] and "Backfill: scanned=4" in res_sum["report"] and "exports=1" in res_sum["report"]

        res_iso = tool.execute(mode="summary", dag_filter="iso", profile_override="benelux_fr_de__gtfs_peak")
        assert res_iso["summary"]["counts_by_dag"]["total"] == 1 and res_iso["summary"]["counts_by_dag"]["iso"] == 1
        res_exp = tool.execute(mode="summary", dag_filter="exports")
        assert res_exp["summary"]["counts_by_dag"]["total"] == 1 and res_exp["summary"]["counts_by_dag"]["exports"] == 1

        # 4. --forecast target resolution: explicit --tiles, --toi brussels (28), --profile benelux_fr_de__gtfs_peak (2682)
        fc_tiles = tool.execute(mode="forecast", tiles_override=1524)
        assert fc_tiles["target"]["tiles_count"] == 1524 and fc_tiles["target"]["scope_kind"] == "explicit_tiles"
        fc_toi = tool.execute(mode="forecast", toi_override="brussels")
        assert fc_toi["target"]["tiles_count"] == 28 and fc_toi["target"]["scope_kind"] == "toi"
        fc_prof = tool.execute(mode="forecast", profile_override="benelux_fr_de__gtfs_peak")
        assert fc_prof["target"]["tiles_count"] == 2682 and fc_prof["target"]["scope_kind"] == "profile"

        # 5. Four renewal scenarios matrix (stage-separated), coupling note [REG-VAL-11] & --scenario filter
        priors = tool.load_forecast_priors(cfg)
        by_sc = {r["scenario"]: r for r in fc_tiles["matrix"]}
        assert tuple(by_sc.keys()) == FORECAST_SCENARIOS
        assert by_sc["full_rebuild"]["delta_vs_full_s"] == 0.0 and by_sc["full_rebuild"]["cache_mode"] == "cold"
        assert set(by_sc["full_rebuild"]["stage_components"].keys()) == {"iso_shared_s", "iso_transit_s", "pillars_s", "probes_s"}
        exp_gtfs_cache = (priors["prior_iso_transit_s_per_tile"] + priors["prior_probes_s_per_tile"] + 0.05 * priors["prior_pillars_s_per_tile"]) * 1524
        exp_ov_cache = 0.12 * (priors["prior_pillars_s_per_tile"] + priors["prior_probes_s_per_tile"]) * 1524
        assert by_sc["gtfs_only"]["components"]["valhalla_s"] == pytest.approx(200.0)
        assert by_sc["gtfs_only"]["components"]["cache_res6_s"] == pytest.approx(exp_gtfs_cache, rel=1e-3)
        assert by_sc["gtfs_only"]["stage_components"]["iso_shared_s"] == 0.0 and by_sc["gtfs_only"]["components"]["overture_s"] == 0.0
        assert by_sc["gtfs_only"]["preserved"] == "Overture+S40(100%)+S50(95%)"
        assert by_sc["osm_pbf_only"]["components"]["gtfs_s"] == 0.0
        assert by_sc["overture_only"]["components"]["valhalla_s"] == 0.0
        assert by_sc["overture_only"]["components"]["cache_res6_s"] == pytest.approx(exp_ov_cache, rel=1e-3)
        assert by_sc["overture_only"]["preserved"] == "GTFS+Valhalla+S40+S45+88%(S50+S55)"
        assert by_sc["overture_only"]["total_s"] < by_sc["full_rebuild"]["total_s"] and by_sc["overture_only"]["delta_vs_full_pct"] < 0.0
        assert "[REG-VAL-11]" in fc_tiles["report"] and "h3_res6_v3" in fc_tiles["report"] and "CacheMode=cold" in fc_tiles["report"] and "Delta_vs_Full_Rebuild" in fc_tiles["report"]
        assert "[OPS-TIMEOUT-GUARD]" in fc_tiles["report"] and "Ops_Guard" in fc_tiles["report"]
        assert fc_toi["matrix"][0]["timeout_guard_verdict"] == "OK" and fc_prof["matrix"][0]["timeout_guard_verdict"] == "SPLIT_REQUIRED"
        assert fc_toi["matrix"][0]["qa_total_s"] == pytest.approx(fc_toi["matrix"][0]["total_s"] * 1.35, rel=1e-3)

        fc_ov = tool.execute(mode="forecast", tiles_override=100, scenario="overture_only")
        assert len(fc_ov["matrix"]) == 1 and fc_ov["matrix"][0]["scenario"] == "overture_only"

        # 6. Stage 50 res6_tiles_computed extraction, cold/warm anti-outlier calibration & post-purge priors
        s50_dir = self.tmp_path / "INFRA_20261209T181530_2026-12-09_benelux_fr_de__gtfs_peak"
        (s50_dir / "logs").mkdir(parents=True, exist_ok=True)
        s50_hbs = [
            {"id": 1, "ts_utc": "2026-12-09T18:16:00Z", "elapsed_s": 100.0, "stage_id": "infra_build_routing_pillars", "stage_name": "50", "sub_step": "50.HTTP edges_res11 wave 1/2 (4 r6)", "etl_cpu_pct": 100.0, "etl_ram_mb": 1024.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 999, "progress_total": 999, "rate_req_s": 0.0},
            {"id": 2, "ts_utc": "2026-12-09T18:18:00Z", "elapsed_s": 240.0, "stage_id": "infra_build_routing_pillars", "stage_name": "50", "sub_step": "50.HTTP edges_res11 wave 2/2 (2 r6)", "etl_cpu_pct": 100.0, "etl_ram_mb": 1024.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 999, "progress_total": 999, "rate_req_s": 0.0},
        ]
        pq.write_table(pa.Table.from_pylist(s50_hbs, schema=_HEARTBEAT_SCHEMA), s50_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")
        s50_row, _ = extract_run_metrics_rows(s50_dir, config=cfg)
        assert s50_row["res6_tiles_computed"] == 6
        s50_fb = self.tmp_path / "INFRA_20261209T190000_2026-12-09_benelux_fr_de__gtfs_peak"
        (s50_fb / "logs").mkdir(parents=True, exist_ok=True)
        (s50_fb / "lineage_manifest.json").write_text(json.dumps({"dag_name": "infra", "res6_scope": ["861fa4047ffffff", "861fa4057ffffff", "861fa4067ffffff", "861fa4077ffffff"]}), encoding="utf-8")
        pq.write_table(pa.Table.from_pylist([{"id": 1, "ts_utc": "2026-12-09T19:01:00Z", "elapsed_s": 40.0, "stage_id": "infra_build_routing_pillars", "stage_name": "50", "sub_step": "STAGE_END", "etl_cpu_pct": 100.0, "etl_ram_mb": 512.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0}], schema=_HEARTBEAT_SCHEMA), s50_fb / "logs" / "telemetry_heartbeats.parquet", compression="zstd")
        assert extract_run_metrics_rows(s50_fb, config=cfg)[0]["res6_tiles_computed"] == 4

        base_r = {"dag_name": "infra", "cost_gtfs_compile_s": 0.0, "cost_valhalla_build_s": 0.0, "cost_valhalla_build_s_per_gb_pbf": 0.0, "cost_valhalla_build_s_per_res6": 0.0, "cost_cache_res6_s_per_tile": 0.0, "cost_overture_s": 0.0, "cost_iso_s_per_res6": 0.0, "cost_iso_s_per_10k_res12": 0.0, "max_rss_mb": 1024.0, "valhalla_max_rss_mb": 512.0, "temp_spill_peak_mb": 0.0, "osm_pbf_size_mb": 0.0, "disk_output_mb": 0.0, "res12_cells_count": 0}
        cw_runs = [{**base_r, "run_id": "r_big", "res6_tiles_count": 100, "res6_tiles_computed": 100}, {**base_r, "run_id": "r_dense", "res6_tiles_count": 2, "res6_tiles_computed": 2}, {**base_r, "run_id": "r_warm", "res6_tiles_count": 100, "res6_tiles_computed": 2}]
        cw_stgs = [
            {"run_id": "r_big", "stage_id": "infra_build_routing_pillars", "cost_bucket": "cache_res6", "wall_duration_s": 400.0, "max_rss_mb": 1024.0, "valhalla_max_rss_mb": 512.0, "output_size_mb": 0.0},
            {"run_id": "r_dense", "stage_id": "infra_build_routing_pillars", "cost_bucket": "cache_res6", "wall_duration_s": 50.0, "max_rss_mb": 1024.0, "valhalla_max_rss_mb": 512.0, "output_size_mb": 0.0},
            {"run_id": "r_warm", "stage_id": "infra_build_isochrones_res9", "cost_bucket": "cache_res6", "wall_duration_s": 4.0, "max_rss_mb": 512.0, "valhalla_max_rss_mb": 256.0, "output_size_mb": 0.0},
            {"run_id": "r_warm", "stage_id": "infra_build_routing_pillars", "cost_bucket": "cache_res6", "wall_duration_s": 10.0, "max_rss_mb": 512.0, "valhalla_max_rss_mb": 256.0, "output_size_mb": 0.0},
        ]
        cw_sum = tool.compute_unit_cost_summary(cw_runs, cw_stgs)
        eff_c = tool.resolve_effective_unit_costs(cw_sum, cache_mode="cold", priors=priors)
        assert eff_c["rates"]["pillars_s_per_tile"] == pytest.approx(4.0) and eff_c["sources"]["pillars_s_per_tile"] == "empirical_cold"
        assert eff_c["rates"]["iso_shared_s_per_tile"] == pytest.approx(priors["prior_iso_shared_s_per_tile"]) and eff_c["sources"]["iso_shared_s_per_tile"] == "prior"
        max_to = float(cfg["batch.max_timeout_sec"])
        mat_cold = tool.build_four_scenarios_matrix(100, cw_sum, max_timeout_sec=max_to, cache_mode="cold", priors=priors)
        mat_warm = tool.build_four_scenarios_matrix(100, cw_sum, max_timeout_sec=max_to, cache_mode="warm", priors=priors)
        assert mat_cold[0]["total_s"] > mat_warm[0]["total_s"] and mat_warm[0]["cache_mode"] == "warm"

        pp_sum = tool.compute_unit_cost_summary([{**base_r, "run_id": "iso_only", "dag_name": "iso", "res6_tiles_count": 28, "res6_tiles_computed": 0, "cost_iso_s_per_res6": 1.0}], [])
        pp_mat = tool.build_four_scenarios_matrix(28, pp_sum, max_timeout_sec=max_to, cache_mode="cold", priors=priors)
        assert all(r["total_s"] > 0.0 for r in pp_mat) and "prior" in pp_mat[0]["sources"].values()
        assert "PriorsFallback=" in tool.render_metrics_forecast({"tiles_count": 28, "scope_label": "toi=brussels"}, pp_mat, pp_sum, cache_mode="cold")

        # 7. Fail-Fast validation errors [TOOL-DEVEX-09] & [OPS-TIMEOUT-GUARD]
        assert not hasattr(mixin_metrics_forecaster, "DEFAULT_BATCH_MAX_TIMEOUT_SEC")
        with pytest.raises(TypeError, match=r"max_timeout_sec"): tool.estimate_scenario_costs("full_rebuild", 10, res_sum["summary"])  # type: ignore[call-arg]
        with pytest.raises(TypeError, match=r"max_timeout_sec"): tool.build_four_scenarios_matrix(10, res_sum["summary"])  # type: ignore[call-arg]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\].*\[GLOBAL-ARC-25\]"): tool.render_metrics_forecast({"tiles_count": 10, "scope_label": "explicit_tiles(10)"}, [], res_sum["summary"])
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\]"): tool.execute(mode="summary", dag_filter="invalid_dag")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\]"): tool.execute(mode="forecast", tiles_override=0)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\]"): tool.execute(mode="forecast", tiles_override=10, scenario="bogus_scenario")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\]"): tool.execute(mode="forecast", tiles_override=10, cache_mode="bogus")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\]"): tool.estimate_scenario_costs("full_rebuild", 10, res_sum["summary"], max_timeout_sec=0.0)
        cfg_no_to = {k: v for k, v in cfg.items() if k != "batch.max_timeout_sec"}
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*batch\.max_timeout_sec"): MetricsForecastTool(root_dir=Path("."), config=cfg_no_to).execute(mode="forecast", tiles_override=10)
        with pytest.raises(KeyError, match=r"batch\.max_timeout_sec"): MetricsForecastTool(root_dir=Path("."), config=cfg_no_to).build_chart_series([], [], res_sum["summary"], {"tiles_count": 10, "scope_label": "explicit_tiles(10)"})

        # 8. CLI main(), Makefile dry-runs, make help & direct execution without PYTHONPATH
        assert metrics_main(["--summary", "--metrics-dir", metrics_dir.as_posix()]) == 0
        assert metrics_main(["--forecast", "--tiles", "10", "--metrics-dir", metrics_dir.as_posix()]) == 0
        assert metrics_main(["--forecast", "--tiles", "10", "--cache-mode", "warm", "--metrics-dir", metrics_dir.as_posix()]) == 0
        mk_bf1 = subprocess.run(["make", "-n", "metrics-summary", "backfill=1"], capture_output=True, text=True, check=True)
        assert "--backfill" in mk_bf1.stdout
        mk_bf0 = subprocess.run(["make", "-n", "metrics-summary", "backfill=0"], capture_output=True, text=True, check=True)
        assert "--backfill" not in mk_bf0.stdout
        mk_fc = subprocess.run(["make", "-n", "metrics-forecast", "toi=brussels", "scenario=overture_only", "cache_mode=warm"], capture_output=True, text=True, check=True)
        assert "--forecast" in mk_fc.stdout and "--toi" in mk_fc.stdout and "--scenario" in mk_fc.stdout and "--cache-mode" in mk_fc.stdout and "warm" in mk_fc.stdout
        help_txt = MakeHelpTool(root_dir=Path(".")).render_help()
        assert "make metrics-summary" in help_txt and "make metrics-forecast" in help_txt
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        direct_help = subprocess.run([sys.executable, "tools/metrics_forecast.py", "--help"], capture_output=True, text=True, env=clean_env, check=True)
        assert "--forecast" in direct_help.stdout and "--cache-mode" in direct_help.stdout
