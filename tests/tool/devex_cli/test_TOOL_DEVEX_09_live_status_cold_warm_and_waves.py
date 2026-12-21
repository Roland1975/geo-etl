# tests/tool/devex_cli/test_TOOL_DEVEX_09_live_status_cold_warm_and_waves.py

import contextlib
from datetime import datetime, timezone
import io
from pathlib import Path
import tempfile
from typing import Any, Dict, List
import pyarrow as pa
import pyarrow.parquet as pq

from config.settings import CONFIG
from tests.base_test import BaseGeoETLTest
from tools.live_status import LiveStatusTool
from tools.mixins.live_status import (
    EtaAndRendererMixin,
    EtlTelemetryProbeMixin,
    MAX_ASCII_BYTES,
    MAX_ASCII_LINES,
    MAX_COMPACT_BYTES,
    MAX_COMPACT_LINES,
)


class TestToolDevex09LiveStatusColdWarmAndWaves(BaseGeoETLTest):
    """[TOOL-DEVEX-09] [GLOBAL-ARC-46] Cold vs warm INFRA ETA separation & monotonic Stage 50/55 wave progress."""

    def test_TOOL_DEVEX_09_live_status_cold_warm_and_waves(self) -> None:
        stages_40_55 = [
            "infra_build_isochrones_res9",
            "infra_build_transit_isochrones",
            "infra_build_routing_pillars",
            "infra_build_transit_probes",
        ]
        ev_40_55: List[Dict[str, Any]] = [
            {"id": i + 1, "ts_utc": datetime.now(timezone.utc).isoformat(), "elapsed_s": 0.1, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": f"[{40 + 5 * i}] [{sid.upper()}] ACTIVE"}
            for i, sid in enumerate(stages_40_55)
        ]

        with tempfile.TemporaryDirectory() as tmp_str:
            root = Path(tmp_str)
            m_dir = root / "data/metrics"
            m_dir.mkdir(parents=True, exist_ok=True)
            proc_empty = root / "empty_proc"
            proc_empty.mkdir(parents=True, exist_ok=True)
            no_shm = root / "no_shm.json"

            # 1) Separation by_dag_toi_stage_cold vs by_dag_toi_stage_warm (>= 50% res6_tiles_computed) + retro-compat
            run_rows_mixed: List[Dict[str, Any]] = [
                {"run_id": "INFRA_WARM_1", "dag_name": "infra", "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 3, "wall_duration_s": 220.0},
                {"run_id": "INFRA_WARM_2", "dag_name": "infra", "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 28, "wall_duration_s": 720.0},
                {"run_id": "INFRA_COLD_1", "dag_name": "infra", "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 2534, "wall_duration_s": 23834.0},
            ]
            stg_rows_mixed: List[Dict[str, Any]] = [
                {"run_id": "INFRA_WARM_1", "stage_id": "infra_build_isochrones_res9", "wall_duration_s": 93.17},
                {"run_id": "INFRA_WARM_1", "stage_id": "infra_build_transit_isochrones", "wall_duration_s": 14.29},
                {"run_id": "INFRA_WARM_1", "stage_id": "infra_build_routing_pillars", "wall_duration_s": 108.66},
                {"run_id": "INFRA_WARM_1", "stage_id": "infra_build_transit_probes", "wall_duration_s": 8.0},
                {"run_id": "INFRA_WARM_2", "stage_id": "infra_build_isochrones_res9", "wall_duration_s": 93.15},
                {"run_id": "INFRA_WARM_2", "stage_id": "infra_build_transit_isochrones", "wall_duration_s": 14.15},
                {"run_id": "INFRA_WARM_2", "stage_id": "infra_build_routing_pillars", "wall_duration_s": 607.07},
                {"run_id": "INFRA_WARM_2", "stage_id": "infra_build_transit_probes", "wall_duration_s": 10.0},
                {"run_id": "INFRA_COLD_1", "stage_id": "infra_build_isochrones_res9", "wall_duration_s": 12489.72},
                {"run_id": "INFRA_COLD_1", "stage_id": "infra_build_transit_isochrones", "wall_duration_s": 2005.50},
                {"run_id": "INFRA_COLD_1", "stage_id": "infra_build_routing_pillars", "wall_duration_s": 9244.92},
                {"run_id": "INFRA_COLD_1", "stage_id": "infra_build_transit_probes", "wall_duration_s": 94.06},
            ]
            pq.write_table(pa.Table.from_pylist(run_rows_mixed), m_dir / "run_metrics.parquet")
            pq.write_table(pa.Table.from_pylist(stg_rows_mixed), m_dir / "stage_metrics.parquet")

            hist_mixed = EtlTelemetryProbeMixin.load_historical_stage_medians(root, CONFIG)
            k_s40 = ("infra", "benelux_fr_de", "infra_build_isochrones_res9")
            k_s50 = ("infra", "benelux_fr_de", "infra_build_routing_pillars")
            assert hist_mixed["by_dag_toi_stage_cold"][k_s40] == 12489.72
            assert hist_mixed["by_dag_toi_stage_warm"][k_s40] == 93.16
            assert hist_mixed["by_dag_toi_stage_cold"][k_s50] == 9244.92
            assert hist_mixed["by_dag_toi_stage_warm"][k_s50] == 357.87
            assert hist_mixed["by_dag_toi_stage"][k_s40] == 93.17

            w_cold = EtaAndRendererMixin.estimate_stage_and_dag_weights("infra", stages_40_55, "benelux_fr_de", CONFIG, hist_mixed, infra_cache_mode="cold")
            w_warm = EtaAndRendererMixin.estimate_stage_and_dag_weights("infra", stages_40_55, "benelux_fr_de", CONFIG, hist_mixed, infra_cache_mode="warm")
            assert w_cold["total_weight_s"] > 23000.0 and w_warm["total_weight_s"] < 1000.0

            # 2) Warm-only registry (no cold history): 4 cold signals must bypass warm medians & fall back to priors (> 20 000 s)
            pq.write_table(pa.Table.from_pylist(run_rows_mixed[:2]), m_dir / "run_metrics.parquet")
            pq.write_table(pa.Table.from_pylist(stg_rows_mixed[:8]), m_dir / "stage_metrics.parquet")
            hist_warm_only = EtlTelemetryProbeMixin.load_historical_stage_medians(root, CONFIG)
            assert hist_warm_only["by_dag_toi_stage_cold"] == {}

            base_dev: Dict[str, Any] = {"heal_active": False, "auto_resume_active": False, "spawn_active": False}
            base_batch: Dict[str, Any] = {"found": False, "queued_count": 0, "hist_medians_by_om": {}}
            base_etl: Dict[str, Any] = {
                "dag_name": "infra", "active_toi": "benelux_fr_de", "active_stages": stages_40_55,
                "stage_status": {"infra_build_isochrones_res9": "RUN"}, "stage_max_elapsed": {"infra_build_isochrones_res9": 10.0},
                "active_stage": "infra_build_isochrones_res9", "sub_step": "40.ISO shared", "run_elapsed_s": 10.0,
                "stage_elapsed_s": 10.0, "stage_progress_frac": None, "wave_total": 0, "wave_r6_size": 0,
                "iso_tiles_live": 0, "progress_done": 0, "progress_total": 0, "force_rebuild": False, "terminal_status": "",
            }
            # Signal 1: force_rebuild = True
            p_sig1 = EtaAndRendererMixin.compute_progress_and_eta(base_batch, base_dev, None, {**base_etl, "force_rebuild": True}, CONFIG, hist_warm_only)
            assert p_sig1["infra_cache_mode"] == "cold" and p_sig1["w_plan"] > 20000.0 and (p_sig1["eta_s"] or 0.0) > 20000.0
            # Signal 2: progress_total >= 50% n_tiles (2534 / 2682)
            p_sig2 = EtaAndRendererMixin.compute_progress_and_eta(base_batch, base_dev, None, {**base_etl, "progress_done": 100, "progress_total": 2534, "iso_tiles_live": 2534}, CONFIG, hist_warm_only)
            assert p_sig2["infra_cache_mode"] == "cold" and p_sig2["w_plan"] > 20000.0
            # Signal 3: 50.HTTP wave 1/40 (64 r6) -> 40 * 64 = 2560 >= 50% of 2682
            p_sig3 = EtaAndRendererMixin.compute_progress_and_eta(base_batch, base_dev, None, {**base_etl, "active_stage": "infra_build_routing_pillars", "stage_status": {"infra_build_isochrones_res9": "OK", "infra_build_transit_isochrones": "OK", "infra_build_routing_pillars": "RUN"}, "wave_total": 40, "wave_r6_size": 64}, CONFIG, hist_warm_only)
            assert p_sig3["infra_cache_mode"] == "cold" and p_sig3["w_plan"] > 20000.0
            # Signal 4: stage_elapsed_s > 2 * warm_median (93.16 * 2 = 186.32s)
            p_sig4 = EtaAndRendererMixin.compute_progress_and_eta(base_batch, base_dev, None, {**base_etl, "stage_elapsed_s": 250.0, "stage_max_elapsed": {"infra_build_isochrones_res9": 250.0}}, CONFIG, hist_warm_only)
            assert p_sig4["infra_cache_mode"] == "cold" and p_sig4["w_plan"] > 20000.0
            # Warm regime: comp=28, wave 1/1 (28 r6), elapsed=15s -> ETA in minutes, e2e_plan INFRA_40_55 synced to etl_tot
            p_warm = EtaAndRendererMixin.compute_progress_and_eta(
                base_batch, base_dev, {"phases": ["INFRA_40_55", "ISO"], "toi": "benelux_fr_de"},
                {**base_etl, "active_stage": "infra_build_routing_pillars", "stage_status": {"infra_build_isochrones_res9": "OK", "infra_build_transit_isochrones": "OK", "infra_build_routing_pillars": "RUN"}, "wave_total": 1, "wave_r6_size": 28, "stage_elapsed_s": 15.0, "stage_max_elapsed": {"infra_build_routing_pillars": 15.0}},
                CONFIG, hist_warm_only,
            )
            assert p_warm["infra_cache_mode"] == "warm" and p_warm["w_plan"] < 5000.0 and (p_warm["eta_s"] or 0.0) < 5000.0

            # 3) Strict monotonicity across Stage 50 incremental wave sequence + exec_* + elapsed_s reset + Stage 55 probes
            pq.write_table(pa.Table.from_pylist(run_rows_mixed), m_dir / "run_metrics.parquet")
            pq.write_table(pa.Table.from_pylist(stg_rows_mixed), m_dir / "stage_metrics.parquet")
            run_s50 = root / "data/runs/infra/INFRA_20261221T090000_2026-12-09_benelux_fr_de__gtfs_peak_benelux_fr_de"
            (run_s50 / "logs").mkdir(parents=True, exist_ok=True)
            (run_s50 / "settings.ini").write_text(
                "[global]\nactive_toi = benelux_fr_de\nactive_gtfs_profile = benelux_fr_de__gtfs_peak\n"
                "[infra_build_routing_pillars]\nforce_rebuild_pillars = True\n",
                encoding="utf-8",
            )
            pq.write_table(pa.Table.from_pylist(ev_40_55), run_s50 / "logs/telemetry_events.parquet")
            now_iso = datetime.now(timezone.utc).isoformat()
            base_hb = {"ts_utc": now_iso, "etl_ram_mb": 12000.0, "valhalla1_ram_mb": 8000.0, "valhalla2_ram_mb": 8000.0, "temp_spill_mb": 200.0, "rate_req_s": 50.0}
            prefix_hb: List[Dict[str, Any]] = [
                {**base_hb, "id": 1, "elapsed_s": 12489.0, "stage_id": "infra_build_isochrones_res9", "sub_step": "STAGE_END", "progress_done": 2534, "progress_total": 2534},
                {**base_hb, "id": 2, "elapsed_s": 2005.0, "stage_id": "infra_build_transit_isochrones", "sub_step": "STAGE_END", "progress_done": 2534, "progress_total": 2534},
            ]
            s50_seq: List[Dict[str, Any]] = [
                {"stage_id": "infra_build_routing_pillars", "sub_step": "STAGE_START", "elapsed_s": 1.0, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.1 Transit Snapping & NMS Fusion", "elapsed_s": 23.4, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "exec_infra_build_routing_pillars", "elapsed_s": 40.0, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.HTTP edges_res11 wave 1/40 (64 r6)", "elapsed_s": 5.0, "progress_done": 1000, "progress_total": 4000},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.HTTP edges_res11 wave 1/40 (64 r6)", "elapsed_s": 120.0, "progress_done": 4000, "progress_total": 4000},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "exec_infra_build_routing_pillars", "elapsed_s": 0.5, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.HTTP edges_res11 wave 2/40 (64 r6)", "elapsed_s": 2.0, "progress_done": 0, "progress_total": 4000},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.HTTP edges_res11 wave 20/40 (64 r6)", "elapsed_s": 4000.0, "progress_done": 2000, "progress_total": 4000},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "exec_infra_build_routing_pillars", "elapsed_s": 10.0, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.HTTP edges_res11 wave 40/40 (38 r6)", "elapsed_s": 8016.0, "progress_done": 2400, "progress_total": 2400},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.2 Sparse edges_res11 Done", "elapsed_s": 8020.0, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.HTTP macro_edges_res9 wave 1/40 (64 r6)", "elapsed_s": 3.0, "progress_done": 200, "progress_total": 800},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "exec_infra_build_routing_pillars", "elapsed_s": 1.0, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.HTTP macro_edges_res9 wave 40/40 (38 r6)", "elapsed_s": 9200.0, "progress_done": 451, "progress_total": 451},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "50.3 Macro edges_res9 Done", "elapsed_s": 9240.0, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "exec_infra_build_routing_pillars", "elapsed_s": 2.0, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_routing_pillars", "sub_step": "STAGE_END", "elapsed_s": 9244.92, "progress_done": 0, "progress_total": 0},
            ]
            tool = LiveStatusTool(root_dir=root, config=CONFIG)
            pcts: List[float] = []
            st_els: List[float] = []
            hwms: List[float] = []
            exec_mid_txt = ""
            acc_hb = list(prefix_hb)
            for idx, step_r in enumerate(s50_seq, start=3):
                acc_hb.append({**base_hb, "id": idx, **step_r})
                pq.write_table(pa.Table.from_pylist(acc_hb), run_s50 / "logs/telemetry_heartbeats.parquet")
                snap = tool.collect_status(run=run_s50.name, proc_dir=proc_empty, shm_path=no_shm)
                assert snap["etl"]["force_rebuild"] is True and snap["etl"]["infra_cache_mode"] == "cold" and snap["progress"]["infra_cache_mode"] == "cold"
                pcts.append(float(snap["progress"]["pct"]))
                st_els.append(float(snap["etl"]["stage_elapsed_s"]))
                if snap["etl"]["stage_progress_frac"] is not None:
                    hwms.append(float(snap["etl"]["stage_progress_frac"]))
                if step_r["sub_step"] == "exec_infra_build_routing_pillars" and idx == 11:
                    assert snap["etl"]["stage_progress_frac"] is not None and snap["etl"]["stage_progress_frac"] < 0.50
                    exec_mid_txt = tool.render_compact_status(snap)
            assert all(pcts[i] >= pcts[i - 1] for i in range(1, len(pcts))), f"Non-monotonic pct: {pcts}"
            assert all(st_els[i] >= st_els[i - 1] for i in range(1, len(st_els))), f"Non-monotonic stage_elapsed_s: {st_els}"
            assert all(hwms[i] >= hwms[i - 1] for i in range(1, len(hwms))), f"Non-monotonic hwm: {hwms}"
            assert pcts[-1] > pcts[0] and "[cold]" in exec_mid_txt and "exec_infra_build_routing_pillars (" in exec_mid_txt

            # Stage 55 probes wave monotonicity
            s55_pcts: List[float] = []
            for idx55, step55 in enumerate((
                {"stage_id": "infra_build_transit_probes", "sub_step": "55.1 Probes wave 1/40 (64 r6)", "elapsed_s": 2.0, "progress_done": 50, "progress_total": 100},
                {"stage_id": "infra_build_transit_probes", "sub_step": "exec_infra_build_transit_probes", "elapsed_s": 0.2, "progress_done": 0, "progress_total": 0},
                {"stage_id": "infra_build_transit_probes", "sub_step": "55.1 Probes wave 2/40 (64 r6)", "elapsed_s": 5.0, "progress_done": 10, "progress_total": 100},
            ), start=len(acc_hb) + 1):
                acc_hb.append({**base_hb, "id": idx55, **step55})
                pq.write_table(pa.Table.from_pylist(acc_hb), run_s50 / "logs/telemetry_heartbeats.parquet")
                snap55 = tool.collect_status(run=run_s50.name, proc_dir=proc_empty, shm_path=no_shm)
                s55_pcts.append(float(snap55["progress"]["pct"]))
            assert s55_pcts[1] >= s55_pcts[0] and s55_pcts[2] >= s55_pcts[1], f"Stage 55 non-monotonic: {s55_pcts}"

            # 4) Default ASCII renderer (<=48L/6KB) + compact renderer (<=16L/2KB), 0 disk writes, TOOL_DEVEX_09.yaml ceilings
            snap_before = sorted((p.relative_to(root).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*") if p.is_file())
            buf_asc, buf_cmp = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(buf_asc):
                rc_asc = tool.execute(run=run_s50.name, proc_dir=proc_empty, shm_path=no_shm)
            with contextlib.redirect_stdout(buf_cmp):
                rc_cmp = tool.execute(run=run_s50.name, compact=True, proc_dir=proc_empty, shm_path=no_shm)
            snap_after = sorted((p.relative_to(root).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*") if p.is_file())
            out_asc, out_cmp = buf_asc.getvalue(), buf_cmp.getvalue()
            assert rc_asc == 0 and rc_cmp == 0 and snap_before == snap_after
            assert len(out_asc.splitlines()) <= MAX_ASCII_LINES and len(out_asc.encode("utf-8")) <= MAX_ASCII_BYTES
            assert "[cold]" in out_asc and "+-" in out_asc and all(sid in out_asc for sid in stages_40_55)
            assert len(out_cmp.splitlines()) <= MAX_COMPACT_LINES and len(out_cmp.encode("utf-8")) <= MAX_COMPACT_BYTES
            assert "[cold]" in out_cmp

        spec_path = Path(__file__).resolve().parents[3] / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_09.yaml"
        spec_raw = spec_path.read_text(encoding="utf-8")
        assert len(spec_raw.splitlines()) <= 45 and len(spec_raw.encode("utf-8")) <= 24576
        assert "test_TOOL_DEVEX_09_live_status_cold_warm_and_waves.py" in spec_raw
