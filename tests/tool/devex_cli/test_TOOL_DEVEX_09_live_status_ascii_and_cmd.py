# tests/tool/devex_cli/test_TOOL_DEVEX_09_live_status_ascii_and_cmd.py

import ast, contextlib, io, json, tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from config.settings import CONFIG, StrictConfig
from core.utils.utils_dag_routing import get_dag_spec
from tests.base_test import BaseGeoETLTest
from tools.batch_scheduler import BATCH_STATE_SCHEMA
from tools.live_status import LiveStatusTool
from tools.mixins.batch_scheduler.mixin_batch_queue import BATCH_QUEUE_SCHEMA
from tools.mixins.live_status import (
    AsciiRendererMixin, CommandResolverMixin, MAX_ASCII_BYTES, MAX_ASCII_LINES, MAX_COMPACT_BYTES, MAX_COMPACT_LINES,
)


class TestToolDevex09LiveStatusAsciiAndCmd(BaseGeoETLTest):
    """[TOOL-DEVEX-09] [TOOL-DEVEX-13] [GLOBAL-ARC-25] [GLOBAL-ARC-31] Tests for CommandResolverMixin & AsciiRendererMixin."""

    def test_TOOL_DEVEX_09_live_status_ascii_and_cmd(self) -> None:
        # 1) MRO, AST invariants (0 base class, 1..4 defs, 0 nested def, 0 psutil/sqlite3/duckdb) & Fail-Fast KeyError
        assert issubclass(LiveStatusTool, (CommandResolverMixin, AsciiRendererMixin))
        assert LiveStatusTool.ASCII_MAX_LINES == MAX_ASCII_LINES and LiveStatusTool.ASCII_MAX_BYTES == MAX_ASCII_BYTES
        for cls_name, rel in (
            ("CommandResolverMixin", "tools/mixins/live_status/mixin_command_resolver.py"),
            ("AsciiRendererMixin", "tools/mixins/live_status/mixin_ascii_renderer.py"),
        ):
            tree = ast.parse(Path(rel).read_text(encoding="utf-8"), filename=rel)
            imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
            assert not ({"psutil", "sqlite3", "duckdb"} & imported), f"Forbidden import in {rel}: {imported}"
            if cls_name == "AsciiRendererMixin":
                assert any(isinstance(n, ast.ImportFrom) and n.module == "tools.base_tool" and any(a.name == "format_ascii_table" for a in n.names) for n in ast.walk(tree))
            cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
            assert len(cls_nodes) == 1 and cls_nodes[0].name == cls_name and len(cls_nodes[0].bases) == 0
            method_nodes = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
            assert 1 <= len(method_nodes) <= 4
            for fn in method_nodes:
                assert not [c for c in ast.walk(fn) if c is not fn and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))]

        with pytest.raises(KeyError):
            CommandResolverMixin.format_stages_spec("iso", [], StrictConfig({}))
        with pytest.raises(KeyError):
            CommandResolverMixin.resolve_capsule_make_command(Path("."), "iso", [], StrictConfig({}))

        # 2) format_stages_spec() across all 4 DAGs (full, 1 stage, 2 stages, >=3 contiguous, non-contiguous, stage_indices)
        iso_order = list(get_dag_spec(CONFIG, "iso")["execution_order"])
        ov_order = list(get_dag_spec(CONFIG, "overture")["execution_order"])
        inf_order = list(get_dag_spec(CONFIG, "infra")["execution_order"])
        exp_order = list(get_dag_spec(CONFIG, "exports")["execution_order"])

        spec_iso_all, idx_iso = CommandResolverMixin.format_stages_spec("iso", [str(s["id"]) for s in iso_order], CONFIG)
        assert spec_iso_all == "0-100" and len(idx_iso) == len(iso_order)
        assert CommandResolverMixin.format_stages_spec("iso", [], CONFIG)[0] == "0-100"
        assert CommandResolverMixin.format_stages_spec("iso", [str(iso_order[0]["id"])], CONFIG)[0] == str(iso_order[0]["idx"])
        assert CommandResolverMixin.format_stages_spec("iso", [str(iso_order[0]["id"]), str(iso_order[1]["id"])], CONFIG)[0] == f"{iso_order[0]['idx']},{iso_order[1]['idx']}"
        assert CommandResolverMixin.format_stages_spec("iso", [str(iso_order[0]["id"]), str(iso_order[2]["id"]), str(iso_order[4]["id"])], CONFIG)[0] == f"{iso_order[0]['idx']},{iso_order[2]['idx']},{iso_order[4]['idx']}"

        spec_ov_all, idx_ov = CommandResolverMixin.format_stages_spec("overture", [str(s["id"]) for s in ov_order], CONFIG)
        assert spec_ov_all == "0-60" and len(idx_ov) == len(ov_order)
        ov_30_60 = [str(s["id"]) for s in ov_order if int(s["idx"]) >= 30]
        assert CommandResolverMixin.format_stages_spec("overture", ov_30_60, CONFIG)[0] == "30-60"

        spec_inf_all, idx_inf = CommandResolverMixin.format_stages_spec("infra", [str(s["id"]) for s in inf_order], CONFIG)
        assert spec_inf_all == "0-55" and len(idx_inf) == len(inf_order)
        inf_40_55 = [str(s["id"]) for s in inf_order if int(s["idx"]) >= 40]
        assert CommandResolverMixin.format_stages_spec("infra", inf_40_55, CONFIG)[0] == "40-55"

        spec_exp_all, idx_exp = CommandResolverMixin.format_stages_spec("exports", [str(s["id"]) for s in exp_order], CONFIG)
        assert spec_exp_all == "10-40" and len(idx_exp) == len(exp_order)
        assert CommandResolverMixin.format_stages_spec("exports", [str(exp_order[0]["id"]), str(exp_order[2]["id"])], CONFIG)[0] == f"{exp_order[0]['idx']},{exp_order[2]['idx']}"

        # 3) resolve_capsule_make_command() across all 4 DAGs
        with tempfile.TemporaryDirectory() as tmp_str:
            root = Path(tmp_str)

            # 3a) OVERTURE: 0-60 + lean=1 without skip_schema_check, then 30-60 with skip_schema_check=1
            ov_dir = root / "ov_run"
            ov_dir.mkdir(parents=True, exist_ok=True)
            (ov_dir / "settings.ini").write_text(
                "[overture_fetch_raw]\ncandidate_release = 2026-11-18.0\ncandidate_dataset = benelux_border_corridor\nlean_mode = true\n",
                encoding="utf-8",
            )
            ov_full = CommandResolverMixin.resolve_capsule_make_command(ov_dir, "overture", [str(s["id"]) for s in ov_order], CONFIG)
            assert ov_full["stages_spec"] == "0-60" and ov_full["lean_mode"] is True
            assert ov_full["make_command"] == 'make overture-activate stages="0-60" release="2026-11-18.0" dataset="benelux_border_corridor" lean=1 && make overture'
            ov_part = CommandResolverMixin.resolve_capsule_make_command(ov_dir, "overture", ov_30_60, CONFIG)
            assert ov_part["stages_spec"] == "30-60"
            assert ov_part["make_command"] == 'make overture-activate stages="30-60" release="2026-11-18.0" dataset="benelux_border_corridor" skip_schema_check=1 lean=1 && make overture'

            # 3b) INFRA: 40-55 + drop/toi/dataset/release/profile + pinning (list in JSON)
            inf_dir = root / "inf_run"
            inf_dir.mkdir(parents=True, exist_ok=True)
            (inf_dir / "lineage_manifest.json").write_text(json.dumps({
                "dag_name": "infra", "drop_date": "2026-12-09", "active_toi": "brussels_ring2_res6",
                "overture_dataset": "benelux_border_corridor", "overture_release": "2026-11-18.0",
                "profile": "benelux_fr_de__gtfs_peak", "pinned_baseline_run": "ISO_BASE_1",
                "pinned_graph_hash": "deadbeef1234", "pinned_res6_scope": ["861f1a407ffffff", "861f1a417ffffff"],
            }), encoding="utf-8")
            inf_res = CommandResolverMixin.resolve_capsule_make_command(inf_dir, "infra", inf_40_55, CONFIG)
            assert inf_res["stages_spec"] == "40-55" and inf_res["drop_date"] == "2026-12-09" and inf_res["pinned_res6_scope"] == "861f1a407ffffff,861f1a417ffffff"
            assert inf_res["make_command"] == (
                'make infra-activate stages="40-55" drop="2026-12-09" toi="brussels_ring2_res6" '
                'dataset="benelux_border_corridor" release="2026-11-18.0" profile="benelux_fr_de__gtfs_peak" '
                'baseline_run="ISO_BASE_1" graph_hash="deadbeef1234" res6_scope="861f1a407ffffff,861f1a417ffffff" && make infra'
            )

            # 3c) ISO: 0-100 + priority lineage_manifest.json > override.ini > settings.ini + omission of empty keys
            iso_dir = root / "iso_run"
            iso_dir.mkdir(parents=True, exist_ok=True)
            (iso_dir / "settings.ini").write_text('[global]\noverture_release = "2026-01-01.0"\noverture_source_dataset = "old_ds"\nactive_toi = "settings_toi"\nactive_gtfs_profile = "settings_prof"\nactive_infra_drop = "2026-10-01"\n', encoding="utf-8")
            (iso_dir / "ISO_20261221_override.ini").write_text('[global]\noverture_source_dataset = "override_ds"\nactive_toi = "override_toi"\nactive_infra_drop = "2026-12-09"\n', encoding="utf-8")
            (iso_dir / "lineage_manifest.json").write_text(json.dumps({"overture_release": "2026-11-18.0", "active_toi": "manifest_toi"}), encoding="utf-8")
            iso_res = CommandResolverMixin.resolve_capsule_make_command(iso_dir, "iso", [str(s["id"]) for s in iso_order], CONFIG)
            assert iso_res["stages_spec"] == "0-100" and iso_res["drop_date"] == "2026-12-09"
            assert iso_res["make_command"] == 'make iso-activate stages="0-100" release="2026-11-18.0" dataset="override_ds" toi="manifest_toi" profile="settings_prof" && make etl'
            assert "baseline_run=" not in iso_res["make_command"] and "graph_hash=" not in iso_res["make_command"]

            # 3d) EXPORTS: 10-40 + parent_run from lineage_manifest.json and fallback EXP_*_override.ini
            exp_lin_dir = root / "exp_lin"
            exp_lin_dir.mkdir(parents=True, exist_ok=True)
            (exp_lin_dir / "lineage_manifest.json").write_text(json.dumps({"parent_iso_run_id": "ISO_PARENT_LIN"}), encoding="utf-8")
            exp_res1 = CommandResolverMixin.resolve_capsule_make_command(exp_lin_dir, "exports", [str(s["id"]) for s in exp_order], CONFIG)
            assert exp_res1["stages_spec"] == "10-40" and exp_res1["parent_iso_run"] == "ISO_PARENT_LIN"
            assert exp_res1["make_command"] == 'make exp-activate stages="10-40" parent_run="ISO_PARENT_LIN" && make exports'

            exp_ini_dir = root / "exp_ini"
            exp_ini_dir.mkdir(parents=True, exist_ok=True)
            (exp_ini_dir / "EXP_20261221_override.ini").write_text("[exp_build_canonical_packs]\nparent_iso_run = ISO_PARENT_INI\n", encoding="utf-8")
            exp_res2 = CommandResolverMixin.resolve_capsule_make_command(exp_ini_dir, "exports", [str(s["id"]) for s in exp_order], CONFIG)
            assert exp_res2["parent_iso_run"] == "ISO_PARENT_INI"
            assert exp_res2["make_command"] == 'make exp-activate stages="10-40" parent_run="ISO_PARENT_INI" && make exports'

            # 4) collect_status() & execute(json_output=True): IDLE, Batch-only, Active ETL/--run + 0 disk writes
            empty_proc = root / "empty_proc"
            empty_proc.mkdir(parents=True, exist_ok=True)
            ws_idle = root / "ws_idle"
            ws_idle.mkdir(parents=True, exist_ok=True)
            t_idle = LiveStatusTool(root_dir=ws_idle, config=CONFIG)
            idle_snap = t_idle.collect_status(proc_dir=empty_proc, shm_path=root / "no.json")
            assert idle_snap["active_dag"] is None and idle_snap["make_command"] == "" and idle_snap["batch"]["launch_command"] == ""

            # 4b) Batch only -> active_dag=None, make_command falls back to batch.launch_command
            ws_batch = root / "ws_batch"
            b_root = ws_batch / "data/batches"
            bid = "ISO_20261221_195827_lot302.1"
            sdir = b_root / bid / "01__720_live_status_active_dag_and_make_command"
            sdir.mkdir(parents=True, exist_ok=True)
            (b_root / bid / "batch_plan.yaml").write_text("build_id: b697-lot302.1\nmode: WRITE_COMMIT\nom_type: om-write\n", encoding="utf-8")
            q_row: Dict[str, Any] = {
                "batch_id": bid, "lot": 302, "status": "RUNNING", "missions_count": 1, "mission_ids": "720",
                "inv_model": "m1", "run_model": "m2", "queued_at": "2026-12-21 19:58:27", "started_at": "2026-12-21 19:58:30",
                "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "",
                "batch_path": f"data/batches/{bid}", "launch_command": "make batch-plan om=om-write ids=720",
                "lot_minor": 1, "parent_lot": 302, "spawn_depth": 1, "queue_rank": 1.0, "commit_sha": "",
                "build_id": "b697-lot302.1", "fail_fast_lot": True, "parent_batch_id": "", "enqueued_paths": "",
                "enqueued_sha256": "", "materialized": True, "parent_report": "", "parent_seq": "",
            }
            pq.write_table(pa.Table.from_pylist([q_row], schema=BATCH_QUEUE_SCHEMA), b_root / "batch_queue.parquet")
            st_row: Dict[str, Any] = {
                "seq": "01", "source_id": "720", "slug": "live_status_active_dag_and_make_command", "status": "RUNNING_RUN",
                "inv_model": "m1", "run_model": "m2", "started_at": "2026-12-21 19:58:30", "ended_at": "", "duration_s": 0.0,
                "commit_sha": "", "exit_code": 0, "batch_path": f"data/batches/{bid}", "launch_command": "make batch-plan om=om-write ids=720",
            }
            pq.write_table(pa.Table.from_pylist([st_row], schema=BATCH_STATE_SCHEMA), b_root / bid / "batch_state.parquet")
            t_batch = LiveStatusTool(root_dir=ws_batch, config=CONFIG)
            b_snap = t_batch.collect_status(proc_dir=empty_proc, shm_path=root / "no.json")
            assert b_snap["active_dag"] is None and b_snap["batch"]["launch_command"] == "make batch-plan om=om-write ids=720"
            assert b_snap["make_command"] == "make batch-plan om=om-write ids=720"

            # 4c) Active ETL / --run with spill preservation & 0 disk writes
            run_id = "ISO_20261221T182329_2026-11-18.0_benelux_border_corridor_brussels_ring2_res6"
            run_dir = ws_batch / "data/runs/iso" / run_id
            (run_dir / "logs").mkdir(parents=True, exist_ok=True)
            (run_dir / "settings.ini").write_text("[global]\nactive_toi = brussels_ring2_res6\nactive_gtfs_profile = benelux_fr_de__gtfs_peak\noverture_source_dataset = benelux_border_corridor\noverture_release = 2026-11-18.0\nactive_infra_drop = 2026-12-09\n", encoding="utf-8")
            (run_dir / "lineage_manifest.json").write_text(json.dumps({"dag_name": "iso", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "active_toi": "brussels_ring2_res6", "profile": "benelux_fr_de__gtfs_peak", "drop_date": "2026-12-09"}), encoding="utf-8")
            now_iso = datetime.now(timezone.utc).isoformat()
            hb_rows: List[Dict[str, Any]] = [{"id": 1, "ts_utc": now_iso, "elapsed_s": 10.0, "stage_id": "build_wide_feature_table_res12", "sub_step": "STAGE_END", "etl_ram_mb": 4200.0, "valhalla1_ram_mb": 0.0, "valhalla2_ram_mb": 0.0, "temp_spill_mb": 140.0, "duckdb_spill_mb": 30.0, "app_chunks_mb": 110.0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0}]
            ev_rows: List[Dict[str, Any]] = [{"id": i + 1, "ts_utc": now_iso, "elapsed_s": 0.1, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": f"[{s['idx']}] [{str(s['id']).upper()}] ACTIVE"} for i, s in enumerate(iso_order)] + [{"id": len(iso_order) + 1, "ts_utc": now_iso, "elapsed_s": 10.0, "stage_id": "GLOBAL", "level": "INFO", "logger_name": "main", "message": "ETL DAG PIPELINE FINISHED"}]
            pq.write_table(pa.Table.from_pylist(hb_rows), run_dir / "logs/telemetry_heartbeats.parquet")
            pq.write_table(pa.Table.from_pylist(ev_rows), run_dir / "logs/telemetry_events.parquet")

            snap_before = sorted((p.relative_to(ws_batch).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in ws_batch.rglob("*") if p.is_file())
            buf_js, buf_asc, buf_cmp = io.StringIO(), io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(buf_js): rc_js = t_batch.execute(run=run_id, json_output=True, proc_dir=empty_proc, shm_path=root / "no.json")
            with contextlib.redirect_stdout(buf_asc): rc_asc = t_batch.execute(run=run_id, proc_dir=empty_proc, shm_path=root / "no.json")
            with contextlib.redirect_stdout(buf_cmp): rc_cmp = t_batch.execute(run=run_id, compact=True, proc_dir=empty_proc, shm_path=root / "no.json")
            snap_after = sorted((p.relative_to(ws_batch).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in ws_batch.rglob("*") if p.is_file())
            assert rc_js == 0 and rc_asc == 0 and rc_cmp == 0 and snap_before == snap_after
            js, asc_iso, cmp_iso = json.loads(buf_js.getvalue()), buf_asc.getvalue(), buf_cmp.getvalue()
            expected_cmd = 'make iso-activate stages="0-100" release="2026-11-18.0" dataset="benelux_border_corridor" toi="brussels_ring2_res6" profile="benelux_fr_de__gtfs_peak" && make etl'
            assert js["active_dag"] == "iso" and js["make_command"] == expected_cmd and js["batch"]["launch_command"] == ""
            assert js["etl"]["stages_spec"] == "0-100" and js["etl"]["drop_date"] == "2026-12-09" and js["etl"]["parent_iso_run"] == ""
            assert js["etl"]["make_command"] == expected_cmd and len(js["etl"]["stage_indices"]) == len(iso_order)
            assert js["etl"]["duckdb_spill_mb"] == 30.0 and js["etl"]["app_chunks_mb"] == 110.0

            # 4d) Multi-table ASCII renderer: IDLE, batch-only, 4 DAGs (incl. 9-stage overture/infra 0 truncation), E2E, SHM, spill & compact
            asc_idle = AsciiRendererMixin.render_ascii_status(idle_snap)
            assert "SUMMARY" in asc_idle and "IDLE" in asc_idle and "PLAN" not in asc_idle and len(asc_idle.splitlines()) <= MAX_ASCII_LINES
            asc_b = AsciiRendererMixin.render_ascii_status(b_snap)
            assert "SUMMARY" in asc_b and "PLAN" in asc_b and "ACTIVE" in asc_b and "none (batch)" in asc_b and "make batch-plan om=om-write ids=720" in asc_b
            assert expected_cmd in asc_iso and "140MB (ddb=30/chk=110)" in asc_iso and all(str(s["id"]) in asc_iso for s in iso_order)
            assert len(asc_iso.splitlines()) <= MAX_ASCII_LINES and len(asc_iso.encode("utf-8")) <= MAX_ASCII_BYTES
            assert len(cmp_iso.splitlines()) <= MAX_COMPACT_LINES and len(cmp_iso.encode("utf-8")) <= MAX_COMPACT_BYTES
            for dag_n, order, cmd_ex in (("overture", ov_order, ov_full["make_command"]), ("infra", inf_order, inf_res["make_command"]), ("exports", exp_order, exp_res1["make_command"])):
                p_dag: Dict[str, Any] = {
                    "active_dag": dag_n, "make_command": cmd_ex, "batch": {"found": False, "queued_count": 0},
                    "etl": {"dag_name": dag_n, "run_id": f"{dag_n.upper()}_DEMO", "active_stage": str(order[-1]["id"]), "sub_step": "STAGE_END", "run_elapsed_s": 95.0, "stage_indices": {str(s["id"]): int(s["idx"]) for s in order}, "stage_max_elapsed": {str(s["id"]): 10.0 for s in order}, "ram_3c_mb": 12000.0, "shm_fresh": True, "spill_mb": 140.0, "duckdb_spill_mb": 30.0, "app_chunks_mb": 110.0, "hb_age_s": 2.0, "progress_done": 0, "progress_total": 0, "rate_req_s": 0.0, "infra_cache_mode": "cold" if dag_n == "infra" else None},
                    "progress": {"pct": 88.5, "eta_label": "1m10s", "badge": "", "plan_items": [{"name": str(s["id"]), "status": "OK"} for s in order], "sub_plan_items": [{"name": str(s["id"]), "status": "OK"} for s in order]},
                }
                asc_d = AsciiRendererMixin.render_ascii_status(p_dag)
                assert all(str(s["id"]) in asc_d for s in order) and cmd_ex in asc_d and "12000MB SHM" in asc_d and "ddb=30/chk=110" in asc_d
                assert len(asc_d.splitlines()) <= MAX_ASCII_LINES and len(asc_d.encode("utf-8")) <= MAX_ASCII_BYTES
            e2e_phases = ["OVERTURE", "INFRA_0_30", "INFRA_40_55", "ISO", "EXPORTS"]
            p_e2e: Dict[str, Any] = {
                "active_dag": "infra", "make_command": inf_res["make_command"], "batch": b_snap["batch"],
                "etl": {"dag_name": "infra", "run_id": "INFRA_E2E_DEMO", "active_stage": str(inf_order[-1]["id"]), "sub_step": "55.1 Probes", "run_elapsed_s": 420.0, "stage_indices": {str(s["id"]): int(s["idx"]) for s in inf_order}, "stage_max_elapsed": {str(s["id"]): 15.0 for s in inf_order}, "ram_3c_mb": 21000.0, "shm_fresh": True, "spill_mb": 140.0, "duckdb_spill_mb": 30.0, "app_chunks_mb": 110.0, "hb_age_s": 1.0, "progress_done": 65, "progress_total": 129, "rate_req_s": 3.4, "infra_cache_mode": "cold"},
                "progress": {"pct": 52.0, "eta_label": "4m00s", "badge": "", "plan_items": [{"name": ph, "status": "RUN" if ph == "INFRA_40_55" else ("OK" if ph in ("OVERTURE", "INFRA_0_30") else "PEND")} for ph in e2e_phases], "sub_plan_items": [{"name": str(s["id"]), "status": "OK"} for s in inf_order]},
            }
            asc_e2e = AsciiRendererMixin.render_ascii_status(p_e2e)
            assert all(ph in asc_e2e for ph in e2e_phases) and all(str(s["id"]) in asc_e2e for s in inf_order) and "M1" in asc_e2e and "65/129 (3.4/s)" in asc_e2e and "21000MB SHM" in asc_e2e
            assert len(asc_e2e.splitlines()) <= MAX_ASCII_LINES and len(asc_e2e.encode("utf-8")) <= MAX_ASCII_BYTES

        # 5) SSOT spec TOOL_DEVEX_09.yaml ceilings & test_binding
        repo_root = Path(__file__).resolve().parents[3]
        spec_raw = (repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_09.yaml").read_text(encoding="utf-8")
        assert len(spec_raw.splitlines()) <= 45 and len(spec_raw.encode("utf-8")) <= 24576
        assert "test_TOOL_DEVEX_09_live_status_ascii_and_cmd.py" in spec_raw
