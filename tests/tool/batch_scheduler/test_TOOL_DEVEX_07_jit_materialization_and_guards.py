# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_jit_materialization_and_guards.py

from contextlib import redirect_stdout
import io, os
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pyarrow as pa, pyarrow.parquet as pq, pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BatchSchedulerTool, main as batch_main
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER
from tools.om_manager import OmManagerTool

_VCMD = 'python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-11-18.0 dataset=benelux_border_corridor toi=arlon_luxembourg && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261214T144235_2026-11-18.0_benelux_border_corridor_arlon_luxembourg'


class TestToolDevex07JitMaterializationAndGuards(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates pure JIT default queueing, CLI/OM non-materialized ops, [JIT REFRESH], lotX.1->lotX.2 chaining, 3 dequeue guards & 24-col backward compat."""

    def test_TOOL_DEVEX_07_jit_materialization_and_guards(self) -> None:
        sim_root = self.tmp_path / "jit_repo"
        for sub in ("docs/ssot", "docs/prompts", "docs/missions", "data/batches", "data/runs"):
            (sim_root / sub).mkdir(parents=True, exist_ok=True)
        for pn in ("inv.txt", "run.txt", "inv_write.txt", "run_write.txt", "inv_plan.txt", "run_plan.txt"):
            (sim_root / "docs/prompts" / pn).write_text("PROMPT {OM_SLUG}\n", encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\n", encoding="utf-8")

        def _mk_om(mid: str, slug: str, mode: str = "WRITE_COMMIT", note: str = "Initial fact") -> Path:
            rel = f"docs/missions/{mid}_{slug}.md"
            p = sim_root / rel
            p.write_text(render_canonical_om(rel, mid, mode=mode, title=f"Mission {mid}", note=note), encoding="utf-8")
            return p

        om050 = _mk_om("050", "alpha_jit")
        _mk_om("051", "beta_cli")
        _mk_om("009", "parent_plan", mode="READ_ONLY_PLAN")
        tool, om_tool = BatchSchedulerTool(root_dir=sim_root), OmManagerTool(root_dir=sim_root)
        clean_proc = MagicMock(returncode=0, stdout="", stderr="")

        # 1. Pure JIT enqueue at t0 via plan_batch() default, CLI plan --no-start & spawn_plan_from_report()
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            b30 = tool.plan_batch("050", lot_override=30, auto_start=False)
            with patch.dict(os.environ, {"GEO_ETL_BATCH_ROOT": (sim_root / "data/batches").as_posix()}):
                assert batch_main(["plan", "--ids", "051", "--lot", "31", "--no-start"]) == 0
            parent_dir = tool.plan_batch("009", lot_override=32, auto_start=False, materialize=True)
        tool.update_step_state(parent_dir, "01", "DONE", exit_code=0, commit_sha="READ_ONLY_PLAN")
        parent_rep = parent_dir / "01__009_parent_plan/final_report.md"
        parent_rep.write_text(
            f"<!-- final_report.md -->\n{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n"
            f"  - slug: child_jit_one\n    title: Child JIT One\n    context_source: Audit 009\n    objectives: [Do child work]\n"
            f"    target_files: [tools/batch_scheduler.py]\n    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: true\n    validation_cmd: '{_VCMD}'\n{AUTO_PLAN_END_MARKER}\n",
            encoding="utf-8",
        )
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            sp_res = tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, auto_start=False)
        assert sp_res is not None
        child_dir = Path(sp_res["child_batch_dirs"][0])
        rows_t0 = tool.read_queue_rows(ensure_exists=True)
        q_tbl = pq.read_table(sim_root / "data/batches/batch_queue.parquet")
        assert q_tbl.schema.equals(BATCH_QUEUE_SCHEMA) and len(q_tbl.schema) == 29
        r30 = next(r for r in rows_t0 if r["batch_id"] == b30.name)
        r31 = next(r for r in rows_t0 if int(r["lot"]) == 31)
        rc1 = next(r for r in rows_t0 if r["batch_id"] == child_dir.name)
        assert not b30.exists() and not (sim_root / "data/batches" / r31["batch_id"]).exists() and not child_dir.exists()
        assert r30["materialized"] is False and r30["enqueued_paths"] == "docs/missions/050_alpha_jit.md" and len(r30["enqueued_sha256"]) == 64
        assert r31["materialized"] is False and rc1["materialized"] is False and rc1["parent_seq"] == "01" and rc1["parent_report"].endswith("final_report.md")

        # 2. CLI & OM operations on non-materialized JIT lots
        st_txt = tool.render_batch_status(lot_query=b30.name)
        assert f"📋 [BATCH DETAIL] {b30.name}" in st_txt and "⏳ [JIT QUEUED]" in st_txt and "missions=050" in st_txt and "docs/missions/050_alpha_jit.md" in st_txt
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-07\].*not materialized yet"):
            tool.resolve_batch_log_path(b30.name)
        pred_reps = om_tool.resolve_from_lot_reports("30")
        assert len(pred_reps) == 1 and pred_reps[0]["status"] == "PENDING" and pred_reps[0]["report_path"] == f"data/batches/{b30.name}/01__050_alpha_jit/final_report.md"
        body_f = self.tmp_path / "body_jit.md"
        body_f.write_text("## Contexte\n- JIT test\n## Faits & Mesures\n- M1\n## Rapports Sources\n- N/A\n## Objectif & Invariants\n- Obj\n## Pistes d'Exploration\n- P1\n## Validation\n- `make check-q`\n", encoding="utf-8")
        asm = om_tool.assemble_mission_markdown("write", "followup_jit", body_path=body_f, from_lot="30", dryrun=True)
        assert asm["issues"] == [] and pred_reps[0]["report_path"] in asm["content"]
        assert om_tool.lint_mission_text("docs/missions/500_ok.md", asm["content"].replace("docs/missions/053_followup_jit.md", "docs/missions/500_ok.md").replace("Mission 053", "Mission 500"), preflight=True) == []
        bad_step_md = asm["content"].replace("01__050_alpha_jit", "99__999_fake")
        assert any("missing source report on disk" in msg for msg in om_tool.lint_mission_text(asm["rel_path"], bad_step_md, preflight=False))
        tool.update_batch_status(r31["batch_id"], "FAILED")
        term_md = asm["content"].replace(pred_reps[0]["report_path"], f"data/batches/{r31['batch_id']}/01__051_beta_cli/final_report.md")
        assert any("terminal batch status: FAILED" in msg for msg in om_tool.lint_mission_text(asm["rel_path"], term_md, preflight=False))
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            idem = tool.spawn_plan_from_report(parent_dir, "01", report_path=parent_rep, auto_start=False)
        assert idem is not None and idem["already_spawned"] is True and idem["mission_ids"] == ["052"] and idem["mission_files"] == ["docs/missions/052_child_jit_one.md"]
        tool.update_batch_status(r31["batch_id"], "QUEUED")
        tool.cancel_batch(r31["batch_id"])
        tool.archive_batches(r31["batch_id"], dry_run=False)
        tool.delete_batch(r31["batch_id"])
        tool.mutate_queue_row(parent_dir.name, updates={"status": "RUNNING"})
        tool.stop_active_batch(lot_query="32")
        assert next(r for r in tool.read_queue_rows() if r["batch_id"] == child_dir.name)["status"] == "CANCELLED"
        tool.delete_batch(child_dir.name)
        tool.delete_batch(parent_dir.name)

        # 3. JIT materialization at t1 + [JIT REFRESH] + resume_batch on non-materialized JIT lot
        om050.write_text(render_canonical_om("docs/missions/050_alpha_jit.md", "050", mode="WRITE_COMMIT", title="Mission 050", note="REFRESHED_FROM_HEAD_V2"), encoding="utf-8")
        popen_calls: List[List[str]] = []
        def _fake_popen(cmd: List[str], **_kw: Any) -> MagicMock:
            popen_calls.append(cmd)
            m = MagicMock(); m.wait.return_value = 0; m.poll.return_value = 0; m.pid = 99999
            return m
        buf = io.StringIO()
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), patch("tools.mixins.batch_scheduler.mixin_batch_worker.subprocess.Popen", side_effect=_fake_popen), redirect_stdout(buf):
            rc_res = tool.resume_batch(batch_id=b30.name, bg=False)
        assert rc_res == 0 and "🔄 [JIT REFRESH]" in buf.getvalue() and "REFRESHED_FROM_HEAD_V2" in (b30 / "01__050_alpha_jit/draft.md").read_text(encoding="utf-8")
        r30_done = next(r for r in tool.read_queue_rows() if r["batch_id"] == b30.name)
        assert r30_done["materialized"] is True and r30_done["status"] == "DONE" and len(popen_calls) == 1

        # 4. Sequential chaining lot40.1 -> lot40.2 reloading updated HEAD at t1
        _mk_om("060", "chain_step_one")
        om061 = _mk_om("061", "chain_step_two", note="BEFORE_LOT40_1")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            b40_1 = tool.plan_batch("060", lot_override=40, lot_minor_override=1, auto_start=False)
            b40_2 = tool.plan_batch("061", lot_override=40, lot_minor_override=2, auto_start=False)
        assert not b40_1.exists() and not b40_2.exists()
        chain_seen: Dict[str, bool] = {"b40_2_existed_during_1": True}
        def _chain_popen(cmd: List[str], **_kw: Any) -> MagicMock:
            if b40_1.name in cmd[1]:
                chain_seen["b40_2_existed_during_1"] = b40_2.exists()
                om061.write_text(render_canonical_om("docs/missions/061_chain_step_two.md", "061", mode="WRITE_COMMIT", title="Mission 061", note="UPDATED_BY_LOT40_1"), encoding="utf-8")
            m = MagicMock(); m.wait.return_value = 0; m.poll.return_value = 0; m.pid = 99998
            return m
        buf_c = io.StringIO()
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), patch("tools.mixins.batch_scheduler.mixin_batch_worker.subprocess.Popen", side_effect=_chain_popen), redirect_stdout(buf_c):
            assert tool.run_worker_loop() == 0
        assert chain_seen["b40_2_existed_during_1"] is False and "🔄 [JIT REFRESH]" in buf_c.getvalue()
        assert "UPDATED_BY_LOT40_1" in (b40_2 / "01__061_chain_step_two/draft.md").read_text(encoding="utf-8")
        assert all(r["status"] == "DONE" and r["materialized"] is True for r in tool.read_queue_rows() if r["batch_id"] in (b40_1.name, b40_2.name))

        # 5. Three non-blocking Fail-Fast dequeue guards + 4th healthy lot still runs to DONE
        om070, om071, om072, _ = _mk_om("070", "will_delete"), _mk_om("071", "will_rename"), _mk_om("072", "will_corrupt"), _mk_om("073", "healthy_fourth")
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc):
            b50 = tool.plan_batch("070", lot_override=50, auto_start=False)
            b51 = tool.plan_batch("071", lot_override=51, auto_start=False)
            b52 = tool.plan_batch("072", lot_override=52, auto_start=False)
            b53 = tool.plan_batch("073", lot_override=53, auto_start=False)
        om070.unlink()
        om071.rename(sim_root / "docs/missions/071_renamed_slug.md")
        om072.write_text(render_canonical_om("docs/missions/072_will_corrupt.md", "072", mode="WRITE_COMMIT", title="Mission 072", note="TODO <placeholder>"), encoding="utf-8")
        guard_popen_calls: List[List[str]] = []
        def _guard_popen(cmd: List[str], **_kw: Any) -> MagicMock:
            guard_popen_calls.append(cmd)
            m = MagicMock(); m.wait.return_value = 0; m.poll.return_value = 0; m.pid = 99997
            return m
        with patch("tools.batch_scheduler.subprocess.run", return_value=clean_proc), patch("tools.mixins.batch_scheduler.mixin_batch_worker.subprocess.Popen", side_effect=_guard_popen):
            rc_g = tool.run_worker_loop()
        assert rc_g == 1 and len(guard_popen_calls) == 1 and b53.name in guard_popen_calls[0][1]
        by_id = {r["batch_id"]: r for r in tool.read_queue_rows()}
        for bdir, exp_err in ((b50, "missing_mission_at_dequeue"), (b51, "mission_path_drift_at_dequeue"), (b52, "om_lint_failed_at_dequeue")):
            assert not bdir.exists() and by_id[bdir.name]["status"] == "FAILED" and by_id[bdir.name]["exit_code"] == 1 and by_id[bdir.name]["error_reason"] == exp_err and by_id[bdir.name]["materialized"] is False
            fail_st = tool.render_batch_status(lot_query=bdir.name)
            assert "⏳ [JIT FAILED]" in fail_st and f"error={exp_err}" in fail_st
        assert b53.is_dir() and by_id[b53.name]["status"] == "DONE" and by_id[b53.name]["materialized"] is True

        # 6. Backward compatibility with legacy 24-column batch_queue.parquet
        leg_root = self.tmp_path / "legacy_24_repo"
        for sub in ("docs/missions", "data/batches/ISO_20261214_120000_lot60.0/01__080_leg_om"):
            (leg_root / sub).mkdir(parents=True, exist_ok=True)
        leg_schema_24 = pa.schema(list(BATCH_QUEUE_SCHEMA)[:24])
        leg_row = {f.name: ("" if pa.types.is_string(f.type) else (0 if pa.types.is_integer(f.type) else (0.0 if pa.types.is_floating(f.type) else True))) for f in leg_schema_24}
        leg_row.update({"batch_id": "ISO_20261214_120000_lot60.0", "lot": 60, "status": "QUEUED", "missions_count": 1, "mission_ids": "080", "batch_path": "data/batches/ISO_20261214_120000_lot60.0", "queue_rank": 100.0})
        pq.write_table(pa.Table.from_pylist([leg_row], schema=leg_schema_24), leg_root / "data/batches/batch_queue.parquet", compression="ZSTD")
        leg_tool, leg_om = BatchSchedulerTool(root_dir=leg_root), OmManagerTool(root_dir=leg_root)
        leg_rows = leg_tool.read_queue_rows(ensure_exists=True)
        assert len(leg_rows) == 1 and leg_rows[0]["materialized"] is True and leg_rows[0]["enqueued_paths"] == ""
        leg_reps = leg_om.resolve_from_lot_reports("60")
        assert len(leg_reps) == 1 and leg_reps[0]["status"] == "PENDING"
        leg_om_txt = render_canonical_om("docs/missions/501_leg_check.md", "501", mode="WRITE_COMMIT", title="Legacy Check").replace("- N/A", f"- `{leg_reps[0]['report_path']}`")
        assert leg_om.lint_mission_text("docs/missions/501_leg_check.md", leg_om_txt, preflight=True) == []
