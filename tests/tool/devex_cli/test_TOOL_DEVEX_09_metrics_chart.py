# tests/tool/devex_cli/test_TOOL_DEVEX_09_metrics_chart.py

import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.logging.metrics_registry_sink import extract_run_metrics_rows
from core.utils.logging.parquet_telemetry_sink import _EVENT_SCHEMA, _HEARTBEAT_SCHEMA
from core.utils.utils_dag_routing import get_stage_dir_name
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.base_tool import BaseCLITool
from tools.metrics_forecast import MetricsForecastTool, main as metrics_main
from tools.mixins.metrics_forecast import MetricsPlotterMixin


class TestToolDevex09MetricsChart(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-09] [GLOBAL-ARC-46] Standalone dark-mode HTML5/SVG metrics dashboard and overture_v2 cost bucket."""

    def test_TOOL_DEVEX_09_metrics_chart(self) -> None:
        # 1. MRO check
        assert issubclass(MetricsForecastTool, MetricsPlotterMixin)

        runs_root = self.tmp_path / "runs"
        metrics_dir = self.tmp_path / "metrics"
        tt_contract = ParquetContractValidator.get_tt_matrix_res12_contract()
        bool_contract = ParquetContractValidator.get_wide_feature_bool_res12_contract()
        cnt_contract = ParquetContractValidator.get_wide_feature_count_res12_contract()
        tt_stage = get_stage_dir_name(self.config, "compute_tt_matrix_res12")
        wide_stage = get_stage_dir_name(self.config, "build_wide_feature_table_res12")

        # 2. Overture v2 cost_bucket reclassification (overture_build_division_store + overture_profile_territory_rules)
        ov_dir = runs_root / "OVERTURE_20261128T100000_2026-10-21.0_benelux"
        (ov_dir / "logs").mkdir(parents=True, exist_ok=True)
        (ov_dir / "settings.ini").write_text("[overture_fetch_raw]\ncandidate_release = 2026-10-21.0\ncandidate_dataset = benelux\n", encoding="utf-8")
        ov_hbs = [
            {"id": 1, "ts_utc": "2026-11-28T10:01:00Z", "elapsed_s": 42.0, "stage_id": "overture_build_division_store", "stage_name": "30", "sub_step": "STAGE_END", "etl_cpu_pct": 200.0, "etl_ram_mb": 4096.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 3, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
            {"id": 2, "ts_utc": "2026-11-28T10:02:00Z", "elapsed_s": 33.0, "stage_id": "overture_profile_territory_rules", "stage_name": "40", "sub_step": "STAGE_END", "etl_cpu_pct": 180.0, "etl_ram_mb": 5120.0, "valhalla1_cpu_pct": 0.0, "valhalla1_ram_mb": 0.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 5, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0},
        ]
        pq.write_table(pa.Table.from_pylist(ov_hbs, schema=_HEARTBEAT_SCHEMA), ov_dir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")
        ov_run_row, ov_stage_rows = extract_run_metrics_rows(ov_dir, config=self.config)
        assert {r["stage_id"]: r["cost_bucket"] for r in ov_stage_rows} == {
            "overture_build_division_store": "overture",
            "overture_profile_territory_rules": "overture",
        }
        assert ov_run_row["cost_overture_s"] == pytest.approx(75.0)

        # 3. Multi-TOI ISO capsules (ring0..ring2 + other TOIs) for full 4-chart rendering
        toi_specs = [
            ("ISO_20261128T110000_2026-10-21.0_brussels_brussels", "brussels", 4, 40.0, 2048.0, 100),
            ("ISO_20261128T120000_2026-10-21.0_brussels_brussels_ring1_res6", "brussels_ring1_res6", 8, 84.0, 3072.0, 105),
            ("ISO_20261128T123000_2026-10-21.0_brussels_brussels_ring2_res6", "brussels_ring2_res6", 12, 126.0, 3600.0, 105),
            ("ISO_20261128T130000_2026-10-21.0_benelux_antwerp_port", "antwerp_port", 6, 66.0, 2560.0, 100),
            ("ISO_20261128T140000_2026-10-21.0_benelux_custom_unknown_toi", "custom_unknown_toi", 2, 22.0, 1024.0, 100),
        ]
        for run_id, toi, n_tiles, dur_s, rss_mb, tt_val in toi_specs:
            rdir = runs_root / run_id
            (rdir / "logs").mkdir(parents=True, exist_ok=True)
            (rdir / "lineage_manifest.json").write_text(
                json.dumps({
                    "schema_version": "lineage_v1", "run_id": run_id, "dag_name": "iso",
                    "created_at_utc": "2026-11-28T11:00:00+00:00", "profile": "benelux_fr_de__gtfs_peak",
                    "active_toi": toi, "overture_dataset": "brussels", "overture_release": "2026-10-21.0",
                    "drop_date": "2026-11-26", "osm_pbf_hash": "o1", "gtfs_bundle_hash": "g1",
                    "valhalla_graph_hash": "v1", "cache_res6_hash": "c1",
                    "res6_scope": [f"861fa40{i:x}7ffffff" for i in range(n_tiles)],
                }),
                encoding="utf-8",
            )
            hbs = [{"id": 1, "ts_utc": "2026-11-28T11:00:30Z", "elapsed_s": dur_s, "stage_id": "compute_tt_matrix_res12", "stage_name": "38", "sub_step": "STAGE_END", "etl_cpu_pct": 150.0, "etl_ram_mb": rss_mb, "valhalla1_cpu_pct": 20.0, "valhalla1_ram_mb": 1024.0, "valhalla2_cpu_pct": 0.0, "valhalla2_ram_mb": 512.0, "temp_spill_files": 0, "temp_spill_mb": 0.0, "stage_out_files": 1, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0}]
            evs = [{"id": 1, "ts_utc": "2026-11-28T11:00:35Z", "elapsed_s": dur_s, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": "ETL DAG PIPELINE FINISHED"}]
            pq.write_table(pa.Table.from_pylist(hbs, schema=_HEARTBEAT_SCHEMA), rdir / "logs" / "telemetry_heartbeats.parquet", compression="zstd")
            pq.write_table(pa.Table.from_pylist(evs, schema=_EVENT_SCHEMA), rdir / "logs" / "telemetry_events.parquet", compression="zstd")
            (rdir / tt_stage).mkdir(parents=True, exist_ok=True)
            (rdir / wide_stage).mkdir(parents=True, exist_ok=True)
            tt_rows = [{"h3_res12": 631060208100000000 + i, "tt1_supermarket_walk_s": tt_val + i} for i in range(10)]
            if toi in ("brussels_ring1_res6", "brussels_ring2_res6"):
                outer_val = 200 if toi == "brussels_ring1_res6" else 290
                tt_rows.extend({"h3_res12": 631060208100000100 + i, "tt1_supermarket_walk_s": outer_val + i} for i in range(5))
            self.given_parquet(f"tt_{toi}", tt_contract, rows=tt_rows, filename=f"runs/{run_id}/{tt_stage}/res12_tt_matrix.parquet")
            bool_rows = [{"h3_res12": 631060208100000000 + i, "has_route_bus": True} for i in range(10)]
            self.given_parquet(f"wb_{toi}", bool_contract, rows=bool_rows, filename=f"runs/{run_id}/{wide_stage}/wide_feature_bool_res12.parquet")
            poi_cnt = 99 if toi == "brussels_ring2_res6" else 10
            cnt_rows = [{"h3_res12": 631060208100000000 + i, "total_local_pois_count": poi_cnt} for i in range(10)]
            self.given_parquet(f"wc_{toi}", cnt_contract, rows=cnt_rows, filename=f"runs/{run_id}/{wide_stage}/wide_feature_count_res12.parquet")

        cfg = dict(self.config)
        cfg["global.metrics_dir"] = metrics_dir.as_posix()
        cfg["global.output_base_dir"] = runs_root.as_posix()
        tool = MetricsForecastTool(root_dir=Path("."), config=cfg)

        # Backfill and verify zero "other" bucket in stage_metrics.parquet
        res_sum = tool.execute(mode="summary", backfill=True)
        assert "other" not in res_sum["summary"]["stage_buckets"]
        assert res_sum["summary"]["stage_buckets"]["overture"]["stages"] == 2

        # 4. --border-json nominal + Fail-Fast missing / invalid
        border_json = self.tmp_path / "border_conv.json"
        border_json.write_text(
            json.dumps([
                {"k": 0, "run_id": "ref", "exact_match_pct": 100.0, "max_abs_diff": 0.0, "worst_col": "-"},
                {"k": 1, "run_id": "k1", "exact_match_pct": 92.5, "max_abs_diff": 12.0, "worst_col": "wk_1_supermarket_s"},
                {"k": 2, "run_id": "k2", "exact_match_pct": 99.0, "max_abs_diff": 1.5, "worst_col": "wk_1_supermarket_s"},
            ]),
            encoding="utf-8",
        )
        out_html = self.tmp_path / "out" / "dashboard.html"
        res_chart = tool.execute(mode="chart", tiles_override=28, out_path=out_html, border_json=border_json)
        assert res_chart["out_path"] == out_html and out_html.is_file()
        assert not list(out_html.parent.glob("*.tmp.*"))
        html_txt = out_html.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in html_txt and "#0d1117" in html_txt
        assert "http://" not in html_txt and "https://" not in html_txt
        for chart_id in ("spatial_linearity", "cost_bucket_scenarios", "border_convergence"):
            assert f'<svg id="svg-{chart_id}" viewBox="0 0 640 300"' in html_txt
        assert '<svg id="svg-topological_profiles" viewBox="0 0 640 370"' in html_txt
        assert 'rotate(-35 ' in html_txt and 'text-anchor="end"' in html_txt
        assert "RAM MB/Res6" in html_txt and "■ RAM MB<" not in html_txt
        for tag in ("<circle", "<rect", "<polyline", "<line"):
            assert tag in html_txt
        profs_map = {p["active_toi"]: p for p in res_chart["chart_series"]["topological_profiles"]["profiles"]}
        assert profs_map["brussels"]["typology"] == "metropolis" and profs_map["brussels"]["ram_mb_per_res6"] == pytest.approx(512.0)
        assert profs_map["brussels_ring1_res6"]["typology"] == "metropolis"
        assert profs_map["antwerp_port"]["typology"] == "port"
        assert profs_map["custom_unknown_toi"]["typology"] == "unclassified"

        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-09\]"):
            tool.resolve_border_convergence_series(border_json_path=self.tmp_path / "missing.json")
        bad_json = self.tmp_path / "bad.json"
        bad_json.write_text('{"not": "a list"}', encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\]"):
            tool.resolve_border_convergence_series(border_json_path=bad_json)

        # 5. --border-runs consecutive ring_k vs ring_{k-1} + pinned core + atomic persistence & reload
        spec_runs = f"ref:{toi_specs[0][0]},k1:{toi_specs[1][0]},k2:{toi_specs[2][0]}"
        b_series = tool.resolve_border_convergence_series(border_runs_spec=spec_runs, runs_base_dir=runs_root, sample_size=10)
        assert len(b_series) == 3 and b_series[0]["k"] == 0 and b_series[0]["exact_match_pct"] == 100.0
        assert b_series[1]["k"] == 1 and b_series[1]["max_abs_diff"] == pytest.approx(5.0)
        assert b_series[1]["exact_match_pct"] < 100.0 and b_series[1]["worst_col"] == "tt1_supermarket_walk_s"
        assert b_series[2]["k"] == 2 and b_series[2]["exact_match_pct"] == pytest.approx(100.0)
        assert b_series[2]["max_abs_diff"] == pytest.approx(0.0) and b_series[2]["worst_col"] == "-"
        persisted_out = self.tmp_path / "out" / "persisted_border.html"
        tool.execute(mode="chart", tiles_override=28, out_path=persisted_out, border_runs=spec_runs)
        persisted_json = metrics_dir / "border_convergence.json"
        assert persisted_json.is_file() and not list(metrics_dir.glob(".border_convergence.json.tmp.*"))
        assert len(json.loads(persisted_json.read_text(encoding="utf-8"))) == 3
        reload_out = self.tmp_path / "out" / "reloaded_border.html"
        res_reload = tool.execute(mode="chart", tiles_override=28, out_path=reload_out)
        assert len(res_reload["chart_series"]["border_convergence"]["points"]) == 3
        assert "No data available for 3. Border Effect Convergence" not in reload_out.read_text(encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\]"):
            tool.resolve_border_convergence_series(border_runs_spec="k1:ONLY_NO_REF")
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\]"):
            tool.resolve_border_convergence_series(border_runs_spec="invalid_token")
        # Strict global.output_base_dir resolution when runs_base_dir=None (Fail-Fast KeyError / ValueError)
        b_auto = tool.resolve_border_convergence_series(border_runs_spec=spec_runs, runs_base_dir=None, sample_size=10)
        assert len(b_auto) == 3 and b_auto[0]["run_id"] == toi_specs[0][0]
        tool_no_out = MetricsForecastTool(root_dir=Path("."), config={k: v for k, v in cfg.items() if k != "global.output_base_dir"})
        with pytest.raises(KeyError): tool_no_out.resolve_border_convergence_series(border_runs_spec=spec_runs, runs_base_dir=None)
        tool_empty_out = MetricsForecastTool(root_dir=Path("."), config={**cfg, "global.output_base_dir": "  "})
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-25\]"): tool_empty_out.resolve_border_convergence_series(border_runs_spec=spec_runs, runs_base_dir=None)

        # 6. Graceful empty series rendering (0 exceptions, 4 valid SVGs) & BaseCLITool.atomic_write_text delegation
        empty_summary = tool.compute_unit_cost_summary([], [])
        empty_series = tool.build_chart_series([], [], empty_summary, {"tiles_count": 10, "scope_label": "explicit_tiles(10)"}, border_data=None)
        empty_html = self.tmp_path / "empty_charts.html"
        with patch.object(BaseCLITool, "atomic_write_text", wraps=BaseCLITool.atomic_write_text) as spy_atomic:
            tool.render_metrics_charts_html(empty_series, empty_html)
            assert spy_atomic.call_count == 1 and spy_atomic.call_args.kwargs["rule_tag"] == "[TOOL-DEVEX-09]"
        with patch("tools.base_tool.os.replace", side_effect=OSError("disk_full")), pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-09\] \[GLOBAL-ARC-27\]"):
            tool.render_metrics_charts_html(empty_series, self.tmp_path / "fail_charts.html")
        empty_txt = empty_html.read_text(encoding="utf-8")
        assert empty_txt.count('viewBox="0 0 640 300"') == 3 and empty_txt.count('viewBox="0 0 640 370"') == 1
        assert empty_txt.count("No data available for") == 4

        # 7. CLI main(--chart), Makefile dry-run, make help & tools/make_help.py --check
        cli_out = self.tmp_path / "cli_charts.html"
        assert metrics_main(["--chart", "--tiles", "12", "--metrics-dir", metrics_dir.as_posix(), "--out", cli_out.as_posix()]) == 0
        assert cli_out.is_file()
        mk_dry = subprocess.run(
            ["make", "-n", "metrics-chart", "toi=brussels", f"out={cli_out.as_posix()}", f"border_runs={spec_runs}", f"border_json={border_json.as_posix()}"],
            capture_output=True, text=True, check=True,
        )
        assert "--chart" in mk_dry.stdout and "--toi" in mk_dry.stdout and "--out" in mk_dry.stdout
        assert "--border-runs" in mk_dry.stdout and "--border-json" in mk_dry.stdout
        mk_help = subprocess.run(["make", "help"], capture_output=True, text=True, check=True)
        assert "make metrics-chart" in mk_help.stdout
        subprocess.run([sys.executable, "tools/make_help.py", "--check"], capture_output=True, text=True, check=True)
