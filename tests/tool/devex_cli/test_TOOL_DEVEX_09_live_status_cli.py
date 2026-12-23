# tests/tool/devex_cli/test_TOOL_DEVEX_09_live_status_cli.py

import ast, contextlib, io, json, os, subprocess, sys, tempfile, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
import pyarrow as pa, pyarrow.parquet as pq
import pytest, yaml

from config.settings import CONFIG, StrictConfig
from tests.base_test import BaseGeoETLTest
from tools.base_tool import BaseCLITool
from tools.live_status import LiveStatusTool
from tools.make_help import MakeHelpTool
from tools.mixins.audit_workspace import EXPECTED_MIXIN_SUBDIRS
from tools.mixins.batch_scheduler.mixin_batch_queue import BATCH_QUEUE_SCHEMA
from tools.batch_scheduler import BATCH_STATE_SCHEMA, BatchSchedulerTool
from tools.mixins.live_status import (
    AsciiRendererMixin, CommandResolverMixin, DEFAULT_SHM_STATS_PATH, EtaAndRendererMixin,
    EtlTelemetryProbeMixin, MAX_ASCII_BYTES, MAX_ASCII_LINES, MAX_COMPACT_BYTES, MAX_COMPACT_LINES, ProcAndBatchProbeMixin,
)


class TestToolDevex09LiveStatusCli(BaseGeoETLTest):
    """[TOOL-DEVEX-09] [TOOL-DEVEX-16] [GLOBAL-ARC-46] Isolated tests for LiveStatusTool & its 5 read-only mixins."""

    def test_TOOL_DEVEX_09_live_status_cli(self) -> None:
        # 1) MRO, TOOL_MIXIN_SUBDIRS registration, 0 psutil/sqlite3/duckdb, Fail-Fast [GLOBAL-ARC-25]
        assert issubclass(LiveStatusTool, (ProcAndBatchProbeMixin, EtlTelemetryProbeMixin, CommandResolverMixin, EtaAndRendererMixin, AsciiRendererMixin, BaseCLITool))
        assert "tools/mixins/live_status" in EXPECTED_MIXIN_SUBDIRS
        for rel in ("tools/live_status.py", "tools/mixins/live_status/__init__.py", "tools/mixins/live_status/mixin_proc_and_batch_probe.py", "tools/mixins/live_status/mixin_etl_telemetry_probe.py", "tools/mixins/live_status/mixin_command_resolver.py", "tools/mixins/live_status/mixin_eta_and_renderer.py", "tools/mixins/live_status/mixin_ascii_renderer.py"):
            tree = ast.parse(Path(rel).read_text(encoding="utf-8"), filename=rel)
            imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
            full_imp = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {f"{n.module or ''}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
            assert not ({"psutil", "sqlite3", "duckdb"} & imported), f"Forbidden import in {rel}: {imported}"
            assert not any("batch_scheduler" in m for m in full_imp), f"Forbidden batch_scheduler import in {rel}: {full_imp}"

        with pytest.raises(KeyError):
            ProcAndBatchProbeMixin.detect_live_deviations({"found": False}, {}, StrictConfig({}))
        with pytest.raises(KeyError):
            EtaAndRendererMixin.estimate_stage_and_dag_weights("iso", ["build_wide_feature_table_res12"], "brussels", StrictConfig({}), {})

        # 2) Short nominal lot (om-write, RUNNING_RUN, batch_queue + batch_state + batch_plan + run_thinking.log + fake /proc)
        with tempfile.TemporaryDirectory() as tmp_str:
            root = Path(tmp_str)
            b_root = root / "data/batches"
            bid = "ISO_20261220_120000_lot288.2"
            bdir = b_root / bid
            sdir = bdir / "01__674_live_status_core_cli_and_mixins"
            sdir.mkdir(parents=True, exist_ok=True)
            (b_root / "batch_active.pid").write_text("1001\n", encoding="utf-8")
            (bdir / "batch.pid").write_text("1002\n", encoding="utf-8")
            (bdir / "batch_plan.yaml").write_text("build_id: b655-lot288.2\nmode: WRITE_COMMIT\nom_type: om-write\n", encoding="utf-8")
            (sdir / "inv_thinking.log").write_text("● Ran ignored_pre\n=================================\n● Ran probe\n--- [USAGE FIN] ---\n● Ran ignored_post\n", encoding="utf-8")
            (sdir / "run_thinking.log").write_text("header\n=================================\n● Ran check-fast\n● Ran budget\n", encoding="utf-8")
            (sdir / "heal_attempt1.log").write_text("h\n=================================\n○ Ran retry\n○ Ran retry\n", encoding="utf-8")

            q_base: Dict[str, Any] = {"missions_count": 1, "inv_model": "m1", "run_model": "m2", "exit_code": 0, "error_reason": "", "launch_command": "make batch-plan om=om-write", "spawn_depth": 1, "fail_fast_lot": True, "parent_batch_id": "", "enqueued_paths": "", "enqueued_sha256": "", "materialized": True, "parent_report": "", "parent_seq": ""}
            q_rows: List[Dict[str, Any]] = [
                {**q_base, "batch_id": "ISO_20261219_100000_lot287.1", "lot": 287, "status": "DONE", "mission_ids": "670", "queued_at": "2026-12-19 10:00:00", "started_at": "2026-12-19 10:00:05", "ended_at": "2026-12-19 10:10:05", "duration_s": 600.0, "pid": 0, "batch_path": "data/batches/ISO_20261219_100000_lot287.1", "lot_minor": 1, "parent_lot": 287, "queue_rank": 1.0, "commit_sha": "abc", "build_id": "b650-lot287.1"},
                {**q_base, "batch_id": bid, "lot": 288, "status": "RUNNING", "mission_ids": "674", "queued_at": "2026-12-20 12:00:00", "started_at": "2026-12-20 12:00:05", "ended_at": "", "duration_s": 0.0, "pid": 1002, "batch_path": f"data/batches/{bid}", "lot_minor": 2, "parent_lot": 288, "queue_rank": 2.0, "commit_sha": "", "build_id": "b655-lot288.2"},
            ]
            pq.write_table(pa.Table.from_pylist(q_rows, schema=BATCH_QUEUE_SCHEMA), b_root / "batch_queue.parquet")
            st_rows: List[Dict[str, Any]] = [{"seq": "01", "source_id": "674", "slug": "live_status_core_cli_and_mixins", "status": "RUNNING_RUN", "inv_model": "m1", "run_model": "m2", "started_at": "2026-12-20 12:00:05", "ended_at": "", "duration_s": 0.0, "commit_sha": "", "exit_code": 0, "batch_path": f"data/batches/{bid}", "launch_command": "make batch-plan om=om-write"}]
            pq.write_table(pa.Table.from_pylist(st_rows, schema=BATCH_STATE_SCHEMA), bdir / "batch_state.parquet")

            proc_dir = root / "fake_proc"
            proc_dir.mkdir(parents=True, exist_ok=True)
            clk = float(os.sysconf("SC_CLK_TCK"))
            (proc_dir / "uptime").write_text("5000.00 1000.00\n", encoding="utf-8")
            for pid_i, ppid_i, age_i, cmd_l, env_b in (
                (1001, 1, 300.0, ["python3", "tools/batch_scheduler.py", "worker"], b"PATH=/usr/bin\x00"),
                (1002, 1001, 180.0, ["bash", f"{bdir.as_posix()}/run_batch.sh"], b"PATH=/usr/bin\x00"),
                (1003, 1002, 120.0, ["python3", "tools/agy_run.py", "--phase", "run"], b"AWS_SECRET_ACCESS_KEY=should_never_leak\x00"),
            ):
                pdir = proc_dir / str(pid_i)
                pdir.mkdir(parents=True, exist_ok=True)
                (pdir / "cmdline").write_bytes(b"\x00".join(c.encode("utf-8") for c in cmd_l) + b"\x00")
                st_ticks = int((5000.0 - age_i) * clk)
                (pdir / "stat").write_text(f"{pid_i} (proc) S {ppid_i} " + "0 " * 17 + f"{st_ticks} 0\n", encoding="utf-8")
                (pdir / "environ").write_bytes(env_b)

            tool = LiveStatusTool(root_dir=root, config=CONFIG)
            snap_before = sorted((p.relative_to(root).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*") if p.is_file())
            buf_asc, buf_cmp, buf_js = io.StringIO(), io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(buf_asc): rc_asc = tool.execute(proc_dir=proc_dir, shm_path=root / "missing_shm.json")
            with contextlib.redirect_stdout(buf_cmp): rc_cmp = tool.execute(compact=True, proc_dir=proc_dir, shm_path=root / "missing_shm.json")
            with contextlib.redirect_stdout(buf_js): rc_js = tool.execute(json_output=True, proc_dir=proc_dir, shm_path=root / "missing_shm.json")
            snap_after = sorted((p.relative_to(root).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*") if p.is_file())
            assert rc_asc == 0 and rc_cmp == 0 and rc_js == 0 and snap_before == snap_after
            out_asc, out_txt = buf_asc.getvalue(), buf_cmp.getvalue()
            assert "should_never_leak" not in out_asc and "should_never_leak" not in out_txt and "should_never_leak" not in buf_js.getvalue()
            assert all(tok in out_asc for tok in ("SUMMARY", "PLAN", "ACTIVE", "+-", "none (batch)", "make batch-plan om=om-write", "| INV", "| RUN", "| QA"))
            assert len(out_asc.splitlines()) <= MAX_ASCII_LINES and len(out_asc.encode("utf-8")) <= MAX_ASCII_BYTES
            assert all(blk in out_txt for blk in ("LOT    :", "GLOBAL :", "PLAN   :", "ACTIVE :"))
            assert len(out_txt.splitlines()) <= MAX_COMPACT_LINES and len(out_txt.encode("utf-8")) <= MAX_COMPACT_BYTES
            assert "INV:OK" in out_txt and "RUN:RUN" in out_txt and "QA:PEND" in out_txt
            payload_js, exp_tel = json.loads(buf_js.getvalue()), BatchSchedulerTool(root_dir=root).summarize_batch_telemetry(bdir, step_row=st_rows[0])
            assert payload_js["batch"]["duration_s"] > 0.0 and (payload_js["batch"]["passes"], payload_js["batch"]["est_tok"]) == exp_tel == ("4", exp_tel[1]) and payload_js["batch"]["est_tok"].startswith("~")

            # 3) E2E multi-DAG via reproduce_e2e_forward.sh + ProgressTracker INFRA 40/45 + fresh /dev/shm (<5s)
            (sdir / "reproduce_e2e_forward.sh").write_text(
                '#!/usr/bin/env bash\nTOI="${TOI:-arlon_luxembourg}"\nDATASET="${DATASET:-benelux_border_corridor}"\n'
                'RELEASE="${RELEASE:-2026-11-18.0}"\nPROFILE="${PROFILE:-gtfs_peak}"\n'
                'RUN_OVERTURE="${RUN_OVERTURE:-1}"\nRUN_INFRA_0_30="${RUN_INFRA_0_30:-1}"\n'
                'RUN_INFRA_40_55="${RUN_INFRA_40_55:-1}"\nRUN_ISO="${RUN_ISO:-1}"\nRUN_EXPORTS="${RUN_EXPORTS:-0}"\n',
                encoding="utf-8",
            )
            infra_run = root / "data/runs/infra/INFRA_20261220T121000_2026-12-04_gtfs_peak_arlon_luxembourg"
            (infra_run / "logs").mkdir(parents=True, exist_ok=True)
            (infra_run / "settings.ini").write_text("[global]\nactive_toi = arlon_luxembourg\nactive_gtfs_profile = gtfs_peak\n", encoding="utf-8")
            now_iso = datetime.now(timezone.utc).isoformat()
            hb_rows = [
                {"id": 1, "ts_utc": now_iso, "elapsed_s": 50.0, "stage_id": "infra_build_isochrones_res9", "sub_step": "STAGE_END", "etl_ram_mb": 4000.0, "valhalla1_ram_mb": 5000.0, "valhalla2_ram_mb": 5000.0, "temp_spill_mb": 120.0, "duckdb_spill_mb": 20.0, "app_chunks_mb": 100.0, "progress_done": 129, "progress_total": 129, "rate_req_s": 2.5},
                {"id": 2, "ts_utc": now_iso, "elapsed_s": 30.0, "stage_id": "infra_build_transit_isochrones", "sub_step": "45.ISO transit (129 r6)", "etl_ram_mb": 4100.0, "valhalla1_ram_mb": 5100.0, "valhalla2_ram_mb": 5100.0, "temp_spill_mb": 150.0, "duckdb_spill_mb": 15.0, "app_chunks_mb": 135.0, "progress_done": 65, "progress_total": 129, "rate_req_s": 3.4},
            ]
            ev_rows = [
                {"id": 1, "ts_utc": now_iso, "elapsed_s": 1.0, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": "[40] [infra_build_isochrones_res9] ACTIVE"},
                {"id": 2, "ts_utc": now_iso, "elapsed_s": 1.0, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": "[45] [infra_build_transit_isochrones] ACTIVE"},
            ]
            pq.write_table(pa.Table.from_pylist(hb_rows), infra_run / "logs/telemetry_heartbeats.parquet")
            pq.write_table(pa.Table.from_pylist(ev_rows), infra_run / "logs/telemetry_events.parquet")
            shm_f = root / "fresh_shm.json"
            shm_f.write_text(json.dumps({"timestamp": time.time(), "geo-etl": {"ram_mb": 6000.0}, "valhalla": {"ram_mb": 7000.0}, "valhalla-2": {"ram_mb": 8000.0}}), encoding="utf-8")
            e2e_snap = tool.collect_status(proc_dir=proc_dir, shm_path=shm_f)
            e2e_txt, buf_e2e_js = tool.render_compact_status(e2e_snap), io.StringIO()
            with contextlib.redirect_stdout(buf_e2e_js): assert tool.execute(json_output=True, proc_dir=proc_dir, shm_path=shm_f) == 0
            e2e_js = json.loads(buf_e2e_js.getvalue())
            assert e2e_snap["etl"]["shm_fresh"] is True and e2e_snap["etl"]["ram_3c_mb"] == 21000.0 and e2e_snap["etl"]["duckdb_spill_mb"] == 15.0 and e2e_snap["etl"]["app_chunks_mb"] == 135.0
            assert e2e_js["etl"]["duckdb_spill_mb"] == 15.0 and e2e_js["etl"]["app_chunks_mb"] == 135.0 and e2e_snap["etl"]["progress_done"] == 65 and e2e_snap["etl"]["progress_total"] == 129 and e2e_snap["etl"]["rate_req_s"] == 3.4
            assert "INFRA_40_55:RUN" in e2e_txt and "[infra]" in e2e_txt and "65/129 (3.4/s)" in e2e_txt and "RAM3C=21000MB SHM" in e2e_txt and "spill=150MB(ddb=15/chk=135)" in e2e_txt
            assert len(e2e_txt.splitlines()) <= MAX_COMPACT_LINES and len(e2e_txt.encode("utf-8")) <= MAX_COMPACT_BYTES

            # 4) Live deviations: Tier-2 heal + 99% spawn cap (even when batch_state == DONE) + Layer-3 auto_resume
            (bdir / "self_heal_events.jsonl").write_text(json.dumps({"seq": "01", "phase": "qa", "tier": 2, "duration_s": 45.0, "verdict": "RETRY"}) + "\n", encoding="utf-8")
            pq.write_table(pa.Table.from_pylist([{**st_rows[0], "status": "DONE"}], schema=BATCH_STATE_SCHEMA), bdir / "batch_state.parquet")
            p_heal = proc_dir / "1004"
            p_heal.mkdir(parents=True, exist_ok=True)
            (p_heal / "cmdline").write_bytes(b"\x00".join([b"python3", b"tools/batch_scheduler.py", b"heal", b"--phase", b"qa", b"--seq", b"01"]) + b"\x00")
            (p_heal / "stat").write_text(f"1004 (heal) S 1002 " + "0 " * 17 + f"{int((5000.0 - 40.0) * clk)} 0\n", encoding="utf-8")
            (p_heal / "environ").write_bytes(b"BATCH_SELF_HEAL_ACTIVE=1\x00")
            heal_snap = tool.collect_status(proc_dir=proc_dir, shm_path=shm_f)
            assert heal_snap["deviations"]["heal_active"] is True and heal_snap["deviations"]["heal_attempt"] == 2
            assert "[RUNNING_HEAL | HEAL #2/" in heal_snap["progress"]["badge"] and "[est. +heal]" in heal_snap["progress"]["eta_label"]
            assert heal_snap["progress"]["pct"] <= 99.0

            (p_heal / "cmdline").write_bytes(b"\x00".join([b"python3", b"tools/batch_spawn_plan.py", bdir.as_posix().encode("utf-8")]) + b"\x00")
            (sdir / "resume_context.md").write_text("resume ctx\n", encoding="utf-8")
            (proc_dir / "1003/environ").write_bytes(b"BATCH_AUTO_RESUME_ACTIVE=1\x00")
            ar_snap = tool.collect_status(proc_dir=proc_dir, shm_path=shm_f)
            assert ar_snap["deviations"]["spawn_active"] is True and ar_snap["deviations"]["auto_resume_active"] is True
            assert ar_snap["progress"]["cap_99"] is True and ar_snap["progress"]["pct"] <= 99.0
            assert "[RUNNING_AUTO_RESUME | AR #1/" in ar_snap["progress"]["badge"]

        # 5) Standalone ETL (main.py --dag iso without active batch)
        with tempfile.TemporaryDirectory() as tmp2:
            root2 = Path(tmp2)
            iso_run = root2 / "data/runs/iso/ISO_20261220T123000_2026-11-18.0_benelux_border_corridor_arlon_luxembourg"
            (iso_run / "logs").mkdir(parents=True, exist_ok=True)
            (iso_run / "settings.ini").write_text("[global]\nactive_toi = arlon_luxembourg\n", encoding="utf-8")
            now_iso = datetime.now(timezone.utc).isoformat()
            pq.write_table(pa.Table.from_pylist([{"id": 1, "ts_utc": now_iso, "elapsed_s": 25.0, "stage_id": "build_wide_feature_table_res12", "sub_step": "STAGE_START", "etl_ram_mb": 3200.0, "valhalla1_ram_mb": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_mb": 10.0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0}]), iso_run / "logs/telemetry_heartbeats.parquet")
            pq.write_table(pa.Table.from_pylist([{"id": 1, "ts_utc": now_iso, "elapsed_s": 1.0, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": "[52] [build_wide_feature_table_res12] ACTIVE"}]), iso_run / "logs/telemetry_events.parquet")
            p2 = root2 / "proc"
            (p2 / "2001").mkdir(parents=True, exist_ok=True)
            (p2 / "uptime").write_text("1000.0 500.0\n", encoding="utf-8")
            (p2 / "2001/cmdline").write_bytes(b"python3\x00main.py\x00--dag\x00iso\x00")
            (p2 / "2001/stat").write_text("2001 (python3) S 1 " + "0 " * 17 + "90000 0\n", encoding="utf-8")
            st_snap = LiveStatusTool(root_dir=root2, config=CONFIG).collect_status(proc_dir=p2, shm_path=root2 / "no.json")
            st_txt = EtaAndRendererMixin.render_compact_status(st_snap)
            assert st_snap["batch"]["found"] is False and st_snap["etl"]["is_standalone"] is True and st_snap["etl"]["dag_name"] == "iso" and st_snap["etl"]["duckdb_spill_mb"] == 0.0 and st_snap["etl"]["app_chunks_mb"] == 0.0
            assert "STANDALONE ETL" in st_txt and "iso.build_wide_feature_table_res12" in st_txt and "spill=10MB(ddb=0/chk=0)" in st_txt and len(st_txt.splitlines()) <= MAX_COMPACT_LINES and len(st_txt.encode("utf-8")) <= MAX_COMPACT_BYTES

        # 6) Subprocess CLI --help without PYTHONPATH
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        res = subprocess.run([sys.executable, "tools/live_status.py", "--help"], capture_output=True, text=True, env=clean_env, check=False)
        assert res.returncode == 0 and "--lot" in res.stdout and "--compact" in res.stdout and "--json" in res.stdout and DEFAULT_SHM_STATS_PATH.name == "geo_etl_docker_stats.json"

        # 7) Makefile target make status, origin command line guards, make help parity & SSOT/docs sync
        repo_root = Path(__file__).resolve().parents[3]
        mk0_lines = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8").splitlines()
        phony_00 = [t for ln in mk0_lines if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
        assert "status" in phony_00 and len(phony_00) == 41
        mh = MakeHelpTool(root_dir=repo_root)
        assert mh.validate_makefile_docs() == []
        assert "make status" in mh.render_help()
        help_ex = mh.render_help(show_examples=True)
        assert "$ make status" in help_ex and "$ make status compact=1" in help_ex and "$ make status json=1" in help_ex

        dry_base = subprocess.run(["make", "-n", "status"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "python3 tools/live_status.py" in dry_base and "docker exec" not in dry_base and "--lot" not in dry_base and "--run" not in dry_base and "--compact" not in dry_base and "--json" not in dry_base
        dry_env = subprocess.run(["make", "-n", "status"], cwd=str(repo_root), env={**os.environ, "lot": "ENV_LOT", "run": "ENV_RUN", "compact": "1", "json": "1"}, capture_output=True, text=True, check=True).stdout
        assert "--lot" not in dry_env and "--run" not in dry_env and "--compact" not in dry_env and "--json" not in dry_env
        dry_opts = subprocess.run(["make", "-n", "status", "lot=286.2", "run=ISO_DEMO", "compact=1", "json=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert '--lot "286.2"' in dry_opts and '--run "ISO_DEMO"' in dry_opts and "--compact" in dry_opts and "--json" in dry_opts
        dry_no_flags = subprocess.run(["make", "-n", "status", "compact=0", "json=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--compact" not in dry_no_flags and "--json" not in dry_no_flags

        mp_raw = (repo_root / "meta_prompt.yaml").read_text(encoding="utf-8")
        assert len(mp_raw.splitlines()) <= 135 and len(mp_raw.encode("utf-8")) <= 14000
        mp_doc = yaml.safe_load(mp_raw)
        assert any("make status" in str(v) and "compact=1" in str(v) for v in mp_doc["cli_investigation_routing"].values())

        spec09_raw = (repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_09.yaml").read_text(encoding="utf-8")
        assert len(spec09_raw.splitlines()) <= 45 and len(spec09_raw.encode("utf-8")) <= 24576 and "make status" in spec09_raw and "compact=1" in spec09_raw
        guide_raw = (repo_root / "docs/guides/devex_batch/agy_batch_debugging_and_recovery.md").read_text(encoding="utf-8")
        assert "make status" in guide_raw and "compact=1" in guide_raw

        # 8) Uppercase events matching, FINISHED terminal convergence, --run isolation & RUNNING_INV phase guard
        with tempfile.TemporaryDirectory() as tmp3:
            r3, b3_id = Path(tmp3), "ISO_20261220_130000_lot288.3"
            b3_root, b3_dir, s3_dir = Path(tmp3) / "data/batches", Path(tmp3) / "data/batches" / b3_id, Path(tmp3) / "data/batches" / b3_id / "01__675_make_status_target_and_help_parity"
            s3_dir.mkdir(parents=True, exist_ok=True)
            (b3_dir / "batch_plan.yaml").write_text("build_id: b656-lot288.3\nmode: WRITE_COMMIT\nom_type: om-write\n", encoding="utf-8")
            (s3_dir / "run_thinking.log").write_text("h\n===\n● Ran check\n", encoding="utf-8")
            pq.write_table(pa.Table.from_pylist([{**q_rows[0], "batch_id": b3_id, "lot": 288, "lot_minor": 3, "status": "DONE", "build_id": "b656-lot288.3", "batch_path": f"data/batches/{b3_id}", "duration_s": 120.0}], schema=BATCH_QUEUE_SCHEMA), b3_root / "batch_queue.parquet")
            pq.write_table(pa.Table.from_pylist([{**st_rows[0], "source_id": "675", "slug": "make_status_target_and_help_parity", "status": "DONE", "batch_path": f"data/batches/{b3_id}", "duration_s": 120.0}], schema=BATCH_STATE_SCHEMA), b3_dir / "batch_state.parquet")
            iso_fin = r3 / "data/runs/iso/ISO_20261220T115952_2026-11-18.0_benelux_border_corridor_arlon_luxembourg"
            (iso_fin / "logs").mkdir(parents=True, exist_ok=True)
            (iso_fin / "settings.ini").write_text("[global]\nactive_toi = arlon_luxembourg\n", encoding="utf-8")
            t_iso = datetime.now(timezone.utc).isoformat()
            hb0 = {"id": 1, "ts_utc": t_iso, "elapsed_s": 12.0, "stage_id": "enrich_gtfs_layer_res12", "sub_step": "STAGE_END", "etl_ram_mb": 2000.0, "valhalla1_ram_mb": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_mb": 0.0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0}
            ev0 = {"id": 1, "ts_utc": t_iso, "elapsed_s": 0.1, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": "[15] [ENRICH_GTFS_LAYER_RES12] ACTIVE"}
            pq.write_table(pa.Table.from_pylist([hb0, {**hb0, "id": 2, "elapsed_s": 40.0, "stage_id": "build_wide_feature_table_res12"}]), iso_fin / "logs/telemetry_heartbeats.parquet")
            pq.write_table(pa.Table.from_pylist([ev0, {**ev0, "id": 2, "message": "[52] [BUILD_WIDE_FEATURE_TABLE_RES12] ACTIVE"}, {**ev0, "id": 3, "elapsed_s": 52.0, "message": "ETL DAG PIPELINE FINISHED"}]), iso_fin / "logs/telemetry_events.parquet")
            p3 = r3 / "empty_proc"
            p3.mkdir(parents=True, exist_ok=True)
            t3, buf3 = LiveStatusTool(root_dir=r3, config=CONFIG), io.StringIO()
            sn3_b = sorted((p.relative_to(r3).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in r3.rglob("*") if p.is_file())
            with contextlib.redirect_stdout(buf3):
                assert t3.execute(run=iso_fin.name, proc_dir=p3, shm_path=r3 / "no.json") == 0
            fin_snap = t3.collect_status(run=iso_fin.name, proc_dir=p3, shm_path=r3 / "no.json")
            assert sn3_b == sorted((p.relative_to(r3).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in r3.rglob("*") if p.is_file())
            txt3 = buf3.getvalue()
            assert fin_snap["batch"]["found"] is False and fin_snap["etl"]["is_standalone"] is True and fin_snap["e2e_plan"] is None
            assert fin_snap["progress"]["pct"] == 100.0 and fin_snap["progress"]["eta_s"] == 0.0 and fin_snap["progress"]["eta_label"] == "0s"
            assert all(it["status"] == "OK" for it in fin_snap["progress"]["plan_items"]) and len(fin_snap["progress"]["plan_items"]) == 2
            assert "STANDALONE ETL" in txt3 and "100.0%" in txt3 and "ETA 0s" in txt3 and "+-" in txt3 and "b656-lot288.3" not in txt3 and "passes=" not in txt3 and "tok=" not in txt3
            assert len(txt3.splitlines()) <= MAX_ASCII_LINES and len(txt3.encode("utf-8")) <= MAX_ASCII_BYTES
            iso_wip = r3 / "data/runs/iso/ISO_20261220T130500_2026-11-18.0_benelux_border_corridor_arlon_luxembourg"
            (iso_wip / "logs").mkdir(parents=True, exist_ok=True)
            (iso_wip / "settings.ini").write_text("[global]\nactive_toi = arlon_luxembourg\n", encoding="utf-8")
            pq.write_table(pa.Table.from_pylist([hb0, {**hb0, "id": 2, "stage_id": "build_daas_index_res12", "sub_step": "STAGE_START", "elapsed_s": 5.0}]), iso_wip / "logs/telemetry_heartbeats.parquet")
            pq.write_table(pa.Table.from_pylist([ev0, {**ev0, "id": 2, "message": "[20] [BUILD_DAAS_INDEX_RES12] ACTIVE"}, {**ev0, "id": 3, "message": "[52] [BUILD_WIDE_FEATURE_TABLE_RES12] ACTIVE"}]), iso_wip / "logs/telemetry_events.parquet")
            wip_snap = t3.collect_status(run=iso_wip.name, proc_dir=p3, shm_path=r3 / "no.json")
            assert [(it["name"], it["status"]) for it in wip_snap["progress"]["plan_items"]] == [("enrich_gtfs_layer_res12", "OK"), ("build_daas_index_res12", "RUN"), ("build_wide_feature_table_res12", "PEND")]
            assert 0.0 < wip_snap["progress"]["pct"] < 100.0 and (wip_snap["progress"]["eta_s"] or 0.0) > 0.0
            lot_snap = t3.collect_status(lot="288.3", proc_dir=p3, shm_path=r3 / "no.json")
            assert lot_snap["batch"]["found"] is True and lot_snap["batch"]["build_id"] == "b656-lot288.3"
            inv_prog = EtaAndRendererMixin.compute_progress_and_eta({"found": True, "mode": "WRITE_COMMIT", "om_type": "om-write", "active_step": {"status": "RUNNING_INV"}, "hist_medians_by_om": {"om-write": 100.0}}, {"heal_active": False, "auto_resume_active": False, "spawn_active": False}, None, None, CONFIG, {})
            assert [(it["name"], it["status"]) for it in inv_prog["plan_items"]] == [("INV", "RUN"), ("RUN", "PEND"), ("QA", "PEND")] and inv_prog["pct"] == 17.5
