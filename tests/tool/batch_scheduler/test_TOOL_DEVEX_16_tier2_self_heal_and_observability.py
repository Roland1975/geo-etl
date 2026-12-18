# tests/tool/batch_scheduler/test_TOOL_DEVEX_16_tier2_self_heal_and_observability.py

import json, os, re, subprocess
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pytest, yaml

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool, main as batch_main
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, SELF_HEAL_ACTIVE_ENV, SELF_HEAL_EVENTS_FILENAME, BatchSelfHealRunnerMixin


class TestToolDevex16Tier2SelfHealAndObservability(BaseGeoETLTest):
    """[TOOL-DEVEX-16] Validates bounded Tier-2 LLM self-healing, READ_ONLY_PLAN confinement, CLI heal, run_batch.sh wiring, batch-status observability and SSOT sync."""

    def test_TOOL_DEVEX_16_tier2_self_heal_and_observability(self, capsys: pytest.CaptureFixture[str]) -> None:
        # 1. MRO, Parquet schema preservation (29c / 13c) & real git repo sandbox setup
        assert issubclass(BatchSchedulerTool, BatchSelfHealRunnerMixin)
        assert len(BATCH_QUEUE_SCHEMA) == 29 and len(BATCH_STATE_SCHEMA) == 13
        sim_root = self.tmp_path / "sim_tier2_repo"
        for sub in ("docs/missions", "docs/prompts", "docs/ssot", "tmp"): (sim_root / sub).mkdir(parents=True, exist_ok=True)
        for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"]): subprocess.run(gcmd, cwd=str(sim_root), check=True)
        (sim_root / "docs/missions/011_plan_audit.md").write_text(render_canonical_om("docs/missions/011_plan_audit.md", "011", mode="READ_ONLY_PLAN", title="Plan Audit"), encoding="utf-8")
        (sim_root / "docs/missions/012_write_fix.md").write_text(render_canonical_om("docs/missions/012_write_fix.md", "012", mode="WRITE_COMMIT", title="Write Fix"), encoding="utf-8")
        for fn in ("inv.txt", "run.txt", "inv_plan.txt", "run_plan.txt", "inv_write.txt", "run_write.txt"): (sim_root / "docs/prompts" / fn).write_text("PROMPT {OM_SLUG}\n", encoding="utf-8")
        (sim_root / "docs/ssot/prompt_initio.txt").write_text("# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n", encoding="utf-8")
        (sim_root / "meta_prompt.yaml").write_text("# meta_prompt.yaml\ndocument:\n  title: test\n", encoding="utf-8"); (sim_root / "tracked.py").write_text("# tracked.py\nVAL = 1\n", encoding="utf-8"); (sim_root / ".gitignore").write_text("data/\ntmp/\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=str(sim_root), check=True); subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(sim_root), check=True)

        tool = BatchSchedulerTool(root_dir=sim_root)
        b_wc, b_rop = tool.plan_batch("012", lot_override=60, auto_start=False, materialize=True), tool.plan_batch("011", lot_override=61, auto_start=False, materialize=True)
        s_wc, s_rop = b_wc / "01__012_write_fix", b_rop / "01__011_plan_audit"
        (s_wc / "run_thinking.log").write_text("ORIGINAL_SINGLE_WRITER_LOG\n", encoding="utf-8")

        # 2. build_self_heal_prompt: stderr truncation, auto-read tmp/last_error_report.txt, spawn diag, READ_ONLY_PLAN confinement & Single-Writer
        (sim_root / "tmp/last_error_report.txt").write_text("MYPY error: incompatible type at tools/x.py:10\n", encoding="utf-8")
        long_err = "E" * 3500
        p_qa = tool.build_self_heal_prompt("qa", "WRITE_COMMIT", "01", "write_fix", b_wc, 1, attempt=1, max_attempts=2, stderr_text=long_err, root_dir=sim_root)
        assert "...[truncated]" in p_qa and "E" * 2100 not in p_qa
        assert "MYPY error: incompatible type at tools/x.py:10" in p_qa and "run_thinking.log" in p_qa and "STRICT CONFINEMENT" not in p_qa
        p_rop = tool.build_self_heal_prompt("spawn", "READ_ONLY_PLAN", "01", "plan_audit", b_rop, 1, attempt=1, max_attempts=2, stderr_text="Invalid YAML in AUTO_PLAN_MANIFEST", root_dir=sim_root)
        assert "STRICT CONFINEMENT (READ_ONLY_PLAN)" in p_rop and "git status --porcelain" in p_rop and "run_thinking.log" in p_rop and "Invalid YAML" in p_rop and "docs/missions/050..999_*.md" not in p_rop

        # 3. summarize_batch_self_heal & BatchControlMixin.render_batch_status (None when absent, formatted line when present)
        assert tool.summarize_batch_self_heal(b_wc) is None
        status_clean = tool.render_batch_status(lot_query="60.0")
        assert "[SELF-HEAL]" not in status_clean
        tool._append_self_heal_event(b_wc, {"seq": "01", "phase": "qa", "mode": "WRITE_COMMIT", "tier": 1, "category": "recoverable_deterministic", "reason": "qa_mechanical_header_or_tree_drift", "action": "sync_headers_and_repo_tree", "attempt": 1, "max_attempts": 1, "duration_s": 0.12, "verdict": "RECOVERED", "changes": ["sync_all_headers"]})
        tool._append_self_heal_event(b_wc, {"seq": "01", "phase": "qa", "mode": "WRITE_COMMIT", "tier": 2, "category": "recoverable_llm", "reason": "qa_failure_llm_heal", "action": "tier2_llm_attempt_1", "attempt": 1, "max_attempts": 2, "duration_s": 1.5, "verdict": "RECOVERED", "changes": ["heal_attempt1.log"]})
        assert tool.summarize_batch_self_heal(b_wc) == "🔧 [SELF-HEAL] lot60.0: T1=1/1 T2=1/1 (RECOVERED)"
        status_healed = tool.render_batch_status(lot_query="60.0")
        assert "🔧 [SELF-HEAL] lot60.0: T1=1/1 T2=1/1 (RECOVERED)" in status_healed
        (b_wc / SELF_HEAL_EVENTS_FILENAME).unlink()

        # 4 & 5. Anti-recursion guard (BATCH_SELF_HEAL_ACTIVE=1) & max_attempts=0 -> FATAL, 0 Tier-2 calls
        t2_calls: List[Dict[str, Any]] = []
        def _fake_runner_ok(**kw: Any) -> int:
            t2_calls.append(dict(kw)); kw["log_path"].write_text("Tier-2 output\n=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8"); return 0
        with patch.dict(os.environ, {SELF_HEAL_ACTIVE_ENV: "1"}, clear=False):
            assert tool.run_self_heal_recovery(b_wc, "01", "write_fix", "qa", "WRITE_COMMIT", 1, error_report_text="MYPY fail", tier2_runner=_fake_runner_ok) == 1
        evs_rec = [json.loads(ln) for ln in (b_wc / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(t2_calls) == 0 and evs_rec[-1]["reason"] == "self_heal_recursion_guard" and evs_rec[-1]["verdict"] == "FATAL"
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            assert tool.run_self_heal_recovery(b_wc, "01", "write_fix", "qa", "WRITE_COMMIT", 1, error_report_text="MYPY fail", max_attempts=0, tier2_runner=_fake_runner_ok) == 1
        assert len(t2_calls) == 0

        # 6. Bounded Tier-2 on qa: attempt 1 fails, attempt 2 succeeds -> rc=0, env guard set, dedicated logs, run_thinking.log intact
        qa_results = iter([MagicMock(returncode=1, stdout="", stderr="MYPY fail #1"), MagicMock(returncode=0, stdout="4/4 OK", stderr="")])
        with patch.dict(os.environ, {}, clear=False), patch("tools.mixins.batch_scheduler.mixin_batch_self_heal_runner.sync_all_headers"), patch("tools.mixins.batch_scheduler.mixin_batch_self_heal_runner.sync_repo_tree"), patch("tools.mixins.batch_scheduler.mixin_batch_self_heal_runner.subprocess.run", side_effect=lambda *a, **k: next(qa_results)):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            rc_qa = tool.run_self_heal_recovery(b_wc, "01", "write_fix", "qa", "WRITE_COMMIT", 1, error_report_text="MYPY fail", max_attempts=2, tier2_runner=_fake_runner_ok)
        assert rc_qa == 0 and len(t2_calls) == 2
        assert all(c["env"][SELF_HEAL_ACTIVE_ENV] == "1" for c in t2_calls)
        assert (s_wc / "heal_attempt1.log").is_file() and (s_wc / "heal_attempt2.log").is_file()
        assert (s_wc / "run_thinking.log").read_text(encoding="utf-8") == "ORIGINAL_SINGLE_WRITER_LOG\n"
        # Quota exhaustion -> rc=1, verdict=EXHAUSTED
        t2_calls.clear()
        with patch.dict(os.environ, {}, clear=False), patch("tools.mixins.batch_scheduler.mixin_batch_self_heal_runner.sync_all_headers"), patch("tools.mixins.batch_scheduler.mixin_batch_self_heal_runner.sync_repo_tree"), patch("tools.mixins.batch_scheduler.mixin_batch_self_heal_runner.subprocess.run", return_value=MagicMock(returncode=1, stdout="", stderr="PYTEST still failing")):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            rc_exh = tool.run_self_heal_recovery(b_wc, "01", "write_fix", "qa", "WRITE_COMMIT", 1, error_report_text="PYTEST fail", max_attempts=2, tier2_runner=_fake_runner_ok)
        assert rc_exh == 1 and len(t2_calls) == 2
        evs_wc = [json.loads(ln) for ln in (b_wc / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert evs_wc[-1]["verdict"] == "EXHAUSTED"

        # 7. READ_ONLY_PLAN pre-pass git_dirty -> FATAL (0 Tier-1/Tier-2) & post-pass confinement breach -> FATAL
        t2_calls.clear(); (sim_root / "tracked.py").write_text("# dirty pre\nVAL = 2\n", encoding="utf-8")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            assert tool.run_self_heal_recovery(b_rop, "01", "plan_audit", "run", "READ_ONLY_PLAN", 1, tier2_runner=_fake_runner_ok) == 1 and len(t2_calls) == 0
        (sim_root / "tracked.py").write_text("# tracked.py\nVAL = 1\n", encoding="utf-8")
        def _breach_runner(**kw: Any) -> int:
            t2_calls.append(dict(kw)); (sim_root / "tracked.py").write_text("# mutated during tier2\nVAL = 99\n", encoding="utf-8")
            (s_rop / "final_report.md").write_text(f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\n{AUTO_PLAN_END_MARKER}\n", encoding="utf-8")
            kw["log_path"].write_text("=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8"); return 0
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            assert tool.run_self_heal_recovery(b_rop, "01", "plan_audit", "run", "READ_ONLY_PLAN", 1, tier2_runner=_breach_runner) == 1 and len(t2_calls) == 1
        evs_rop = [json.loads(ln) for ln in (b_rop / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert evs_rop[-1]["reason"] == "read_only_plan_confinement_breach" and evs_rop[-1]["verdict"] == "FATAL"
        (sim_root / "tracked.py").write_text("# tracked.py\nVAL = 1\n", encoding="utf-8")

        # 8. Hardening: phase=run log tail & prompt guard, phase=spawn T1 dedup, strict plan_ok, monophase model in run_batch.sh
        (s_rop / "inv_thinking.log").write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=================================\nTimeoutError: phase exceeded limit\n", encoding="utf-8")
        (b_rop / "batch_master.log").write_text("", encoding="utf-8"); t2_calls.clear()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            assert tool.run_self_heal_recovery(b_rop, "01", "plan_audit", "run", "READ_ONLY_PLAN", 1, tier2_runner=_fake_runner_ok) == 1
        evs_to1 = [json.loads(ln) for ln in (b_rop / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(t2_calls) == 0 and evs_to1[-1]["reason"] == "phase_timeout" and evs_to1[-1]["verdict"] == "FATAL"
        for act_body in ("", "Session active without timeout\n"):
            (s_rop / "inv_thinking.log").write_text(act_body, encoding="utf-8")
            (b_rop / "batch_master.log").write_text("Traceback (most recent call last):\nTimeoutError: agy_run hard timeout\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
                assert tool.run_self_heal_recovery(b_rop, "01", "plan_audit", "run", "READ_ONLY_PLAN", 1, tier2_runner=_fake_runner_ok) == 1
            evs_to2 = [json.loads(ln) for ln in (b_rop / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
            assert len(t2_calls) == 0 and evs_to2[-1]["reason"] == "phase_timeout" and evs_to2[-1]["verdict"] == "FATAL"
        (b_rop / "batch_master.log").write_text("", encoding="utf-8"); (s_wc / "run_thinking.log").write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\nmax_timeout_sec=43200\n=================================\nRuntimeError: missing closure block\n", encoding="utf-8")
        (s_wc / "final_report.md").write_text("# Report\n", encoding="utf-8")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            assert tool.run_self_heal_recovery(b_wc, "01", "write_fix", "run", "WRITE_COMMIT", 1, max_attempts=1, tier2_runner=_fake_runner_ok) == 0
        assert len(t2_calls) == 1 and "RuntimeError: missing closure block" in t2_calls[0]["prompt"] and "max_timeout_sec" not in t2_calls[0]["prompt"]
        # phase=spawn Tier-1 deduplication (existing T1 event -> skip T1, escalate directly to T2 or fatal if max_attempts=0)
        valid_yml = 'mode: WRITE_COMMIT\nmissions:\n  - slug: "fix_ok"\n    title: "Fix OK"\n    context_source: "Audit"\n    objectives: ["Fix"]\n    target_files: ["tools/x.py"]\n    ssot_specs: ["TOOL-DEVEX-16"]\n    requires_etl_replay: true\n    validation_cmd: "make iso-activate stages=\\"0-100\\" && make etl && make capsule-inspect run=<new_run_id> compare=ISO_ref"\n'
        (s_rop / "final_report.md").write_text(f"# Plan\n{AUTO_PLAN_START_MARKER}\n```yaml\nmode: WRITE_COMMIT\nmissions:\n  - slug: \"s\"\n    title: \"Fix <stage>\"\n    context_source: \"A\"\n    objectives: [\"O\"]\n    target_files: [\"t.py\"]\n    ssot_specs: [\"TOOL-DEVEX-16\"]\n    requires_etl_replay: true\n    validation_cmd: \"make iso-activate && make etl && make capsule-inspect compare=X\"\n```\n{AUTO_PLAN_END_MARKER}\n", encoding="utf-8")
        (b_rop / SELF_HEAL_EVENTS_FILENAME).unlink()
        tool._append_self_heal_event(b_rop, {"seq": "01", "phase": "spawn", "mode": "READ_ONLY_PLAN", "tier": 1, "category": "recoverable_deterministic", "reason": "unresolved_angle_placeholder", "action": "sanitize_rejected_post_validation", "attempt": 1, "max_attempts": 1, "duration_s": 0.01, "verdict": "NOOP", "changes": []})
        t2_calls.clear()
        with patch.dict(os.environ, {}, clear=False), patch.object(tool, "apply_tier1_deterministic_heal") as m_t1, patch.object(tool, "spawn_plan_from_report", return_value=[{"slug": "fix_ok"}]):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            assert tool.run_self_heal_recovery(b_rop, "01", "plan_audit", "spawn", "READ_ONLY_PLAN", 1, max_attempts=0, tier2_runner=_fake_runner_ok) == 1
            assert m_t1.call_count == 0 and len(t2_calls) == 0
            evs_sp0 = [json.loads(ln) for ln in (b_rop / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
            assert sum(1 for e in evs_sp0 if e["tier"] == 1) == 1 and evs_sp0[-1]["reason"] == "self_heal_quota_exhausted"
            (b_rop / SELF_HEAL_EVENTS_FILENAME).write_text(json.dumps(evs_sp0[0]) + "\n", encoding="utf-8")
            assert tool.run_self_heal_recovery(b_rop, "01", "plan_audit", "spawn", "READ_ONLY_PLAN", 1, max_attempts=1, tier2_runner=_fake_runner_ok) == 0
            assert m_t1.call_count == 0 and len(t2_calls) == 1
            evs_sp1 = [json.loads(ln) for ln in (b_rop / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
            assert sum(1 for e in evs_sp1 if e["tier"] == 1) == 1 and evs_sp1[-1]["reason"] == "tier1_residual_escalated_to_llm" and evs_sp1[-1]["verdict"] == "RECOVERED"
        # Strict plan_ok in phase=run / READ_ONLY_PLAN: attempt 1 invalid YAML -> RETRY + [TOOL-DEVEX-07] in attempt 2 prompt -> RECOVERED
        (s_rop / "inv_thinking.log").write_text("=================================\n", encoding="utf-8"); t2_calls.clear()
        def _t2_plan_retry(**kw: Any) -> int:
            t2_calls.append(dict(kw)); kw["log_path"].write_text("=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
            body = f"mode: WRITE_COMMIT\n" if kw["attempt"] == 1 else valid_yml
            (s_rop / "final_report.md").write_text(f"# Plan\n{AUTO_PLAN_START_MARKER}\n```yaml\n{body}```\n{AUTO_PLAN_END_MARKER}\n", encoding="utf-8")
            return 0
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            assert tool.run_self_heal_recovery(b_rop, "01", "plan_audit", "run", "READ_ONLY_PLAN", 1, max_attempts=2, tier2_runner=_t2_plan_retry) == 0
        assert len(t2_calls) == 2 and "[TOOL-DEVEX-07]" in t2_calls[1]["prompt"]
        evs_pk = [json.loads(ln) for ln in (b_rop / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert evs_pk[-2]["verdict"] == "RETRY" and evs_pk[-1]["verdict"] == "RECOVERED"
        # Closure parity (preamble/USAGE FIN/TÉLÉMÉTRIE FIN END= stripped + whitespace-only report rejected) & spawn_depth/batch_master.log fatal
        (s_wc / "run_thinking.log").write_text("=== [PROMPT CONSOLIDÉ ENVOYÉ] ===\n=== RAPPORT DE CLÔTURE ===\n[TÉLÉMÉTRIE FIN]\n=================================\nPartial output\n--- [USAGE FIN] ---\n=== [TÉLÉMÉTRIE FIN] END=2026-12-17\n", encoding="utf-8")
        (s_wc / "final_report.md").write_text("# Report\n", encoding="utf-8"); t2_calls.clear()
        def _t2_fail_noclose(**kw: Any) -> int:
            t2_calls.append(dict(kw)); kw["log_path"].write_text("still incomplete\n", encoding="utf-8"); return 1
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
            assert tool.run_self_heal_recovery(b_wc, "01", "write_fix", "run", "WRITE_COMMIT", 1, max_attempts=1, tier2_runner=_t2_fail_noclose) == 1
            (s_wc / "final_report.md").write_text("  \n\t\n", encoding="utf-8")
            assert tool.run_self_heal_recovery(b_wc, "01", "write_fix", "run", "WRITE_COMMIT", 1, max_attempts=1, tier2_runner=_fake_runner_ok) == 1
        evs_cl = [json.loads(ln) for ln in (b_wc / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert evs_cl[-2]["verdict"] == "EXHAUSTED" and evs_cl[-1]["verdict"] == "EXHAUSTED"
        (s_rop / "final_report.md").write_text(f"# Plan\n{AUTO_PLAN_START_MARKER}\n```yaml\n{valid_yml}```\n{AUTO_PLAN_END_MARKER}\n", encoding="utf-8")
        plan_p = b_rop / "batch_plan.yaml"; orig_plan = plan_p.read_text(encoding="utf-8"); t2_calls.clear()
        for dep_val, mst_body in ((1, ""), (0, "=================================\n[TOOL-DEVEX-07] Fail-Fast: max_spawn_depth=1 exceeded\n")):
            p_obj = yaml.safe_load(orig_plan); p_obj["spawn_depth"] = dep_val; plan_p.write_text(yaml.safe_dump(p_obj), encoding="utf-8")
            (b_rop / "batch_master.log").write_text(mst_body, encoding="utf-8")
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop(SELF_HEAL_ACTIVE_ENV, None)
                assert tool.run_self_heal_recovery(b_rop, "01", "plan_audit", "spawn", "READ_ONLY_PLAN", 1, max_attempts=2, tier2_runner=_fake_runner_ok) == 1
            evs_dp = [json.loads(ln) for ln in (b_rop / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
            assert len(t2_calls) == 0 and evs_dp[-1]["reason"] == "max_spawn_depth_exceeded" and evs_dp[-1]["verdict"] == "FATAL"
        plan_p.write_text(orig_plan, encoding="utf-8")
        # CLI subcommand 'heal' dispatch & run_batch.sh wiring (bash -n, monophase BATCH_INV_MODEL vs WRITE_COMMIT BATCH_RUN_MODEL)
        with patch("tools.batch_scheduler.BatchSchedulerTool", return_value=tool), patch.object(BatchSchedulerTool, "run_self_heal_recovery", return_value=0) as m_heal:
            assert batch_main(["heal", "--batch-dir", b_wc.as_posix(), "--seq", "01", "--slug", "write_fix", "--phase", "qa", "--mode", "WRITE_COMMIT", "--exit-code", "1", "--max-attempts", "2", "--timeout", "300"]) == 0
            assert m_heal.call_count == 1
        sh_path = b_rop / "run_batch.sh"
        subprocess.run(["bash", "-n", sh_path.as_posix()], check=True)
        sh_txt = sh_path.read_text(encoding="utf-8"); sh_lines = sh_txt.splitlines()
        assert all(tok in sh_txt for tok in ('STEP_MODE="WRITE_COMMIT"', 'STEP_MODE="READ_ONLY_PLAN"', "--phase run --mode", "--phase qa --mode", "--phase spawn --mode", "tools/batch_scheduler.py heal", "[SKIP QA STAMP]", "[SKIP QA] Clean Git tree (NO_CHANGES)"))
        run_heal_lns = [ln for ln in sh_lines if "batch_scheduler.py heal" in ln and "--phase run --mode" in ln]
        spawn_heal_ln = next(ln for ln in sh_lines if "batch_scheduler.py heal" in ln and "--phase spawn --mode" in ln)
        qa_heal_ln = next(ln for ln in sh_lines if "batch_scheduler.py heal" in ln and "--phase qa --mode" in ln)
        inv_flag, run_flag = '--run-model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"}', '--run-model "${BATCH_RUN_MODEL}" ${RUN_EFFORT_ARGS[@]+"${RUN_EFFORT_ARGS[@]}"}'
        assert len(run_heal_lns) == 2 and inv_flag in run_heal_lns[0] and inv_flag in spawn_heal_ln and run_flag in run_heal_lns[1] and run_flag in qa_heal_ln
        ro_dirty_line = next(ln for ln in sh_lines if "READ_ONLY mission mutated workspace" in ln)
        assert "batch_scheduler.py heal" not in ro_dirty_line and "exit 1" in ro_dirty_line

        # 9. SSOT coherence: TOOL_DEVEX_16.yaml (<=35L), meta_prompt.yaml (<=220L & <=32000B), AGENTS.md, 05_batch.mk (11 .PHONY English), guide
        repo_root = Path(__file__).resolve().parents[3]
        spec_txt = (repo_root / "docs/ssot/yaml/specs/tool/TOOL_DEVEX_16.yaml").read_text(encoding="utf-8")
        spec_doc = yaml.safe_load(spec_txt)["specifications"][0]
        assert len(spec_txt.splitlines()) <= 35 and "test_TOOL_DEVEX_16_tier2_self_heal_and_observability.py" in spec_doc["test_binding"] and "mixin_batch_self_heal_runner.py" in spec_doc["implementation"]
        mp_path = repo_root / "meta_prompt.yaml"
        mp_txt = mp_path.read_text(encoding="utf-8")
        assert len(mp_txt.splitlines()) <= 220 and mp_path.stat().st_size <= 32000 and "TOOL-DEVEX-16" in mp_txt and "BATCH_HARNESS_TWO_TIER_SELF_HEALING" in mp_txt
        agents_txt = (repo_root / "AGENTS.md").read_text(encoding="utf-8")
        assert "[TOOL-DEVEX-16]" in agents_txt and "TOOL_DEVEX_16.yaml" in agents_txt and "docs/guides/devex_batch/agy_batch_debugging_and_recovery.md" in agents_txt
        mk_txt = (repo_root / "makefiles/05_batch.mk").read_text(encoding="utf-8")
        phony_line = next(ln for ln in mk_txt.splitlines() if ln.startswith(".PHONY:"))
        assert len(phony_line.split(":", 1)[1].split()) == 11 and "TOOL-DEVEX-04/07/16" in mk_txt and "SELF-HEAL T1/T2" in mk_txt
        assert not re.search(r"[àâäçéèêëîïôöùûüÿœæÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŸŒÆ]", "\n".join(ln for ln in mk_txt.splitlines() if ln.lstrip().startswith("#")))
        guide_txt = (repo_root / "docs/guides/devex_batch/agy_batch_debugging_and_recovery.md").read_text(encoding="utf-8")
        assert all(tok in guide_txt for tok in ("[TOOL-DEVEX-16]", "[AUTO-HEAL TIER-1]", "[AUTO-HEAL TIER-2]", "self_heal_events.jsonl", "heal_attempt<k>.log", "max_self_heal_attempts", "self_heal_timeout_sec"))
        assert "[AUTO-HEAL TIER-2]" in capsys.readouterr().out
