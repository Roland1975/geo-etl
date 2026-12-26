# tests/test_ORCH_BATCH_01_self_heal_eperm_and_resume.py
"""[ORCH-BATCH-01] Hermetic tests for T1/T2 self-heal, cross-block isolation, failure_diagnosis, KV Tier-2, and Layer-3 resume."""

import json, os, shutil, subprocess, time
from pathlib import Path
from typing import Any, Dict, List
import pytest, yaml

from tools.base_tool import now_brussels, resolve_orchestrator_root
from tools.batch_heal_helpers import FAILURE_DIAGNOSIS_FILENAME, collect_heal_diagnostics, read_fresh_target_error_report, write_failure_diagnosis
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import (
    AGY_BRAIN_DIR_ENV, AUTO_RESUME_ACTIVE_ENV, EPERM_FORK_EXEC_TOKEN, KV_TELEMETRY_FILENAME, MAX_AUTO_RESUME_ENV,
    PTY_STARTUP_STALL_MARKER, PTY_WORKSPACE_TRUST_MARKER, RESUME_CONTEXT_FILENAME, SELF_HEAL_ACTIVE_ENV,
    SELF_HEAL_EVENTS_FILENAME, AgyPromptContractMixin, AgySettingsMixin, BatchExitClassifierMixin,
    BatchKvTelemetryMixin, BatchResumeRecoveryMixin, BatchSelfHealRunnerMixin, BatchTelemetryMixin,
)

ORCH_ROOT: Path = resolve_orchestrator_root()

def _setup_heal_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo, orch = tmp_path / "repo", tmp_path / "repo/orchestrator"
    for d in (orch / "config/ini", orch / "docs/missions", orch / "docs/ssot"): d.mkdir(parents=True)
    for rel_f in ("config/agent_harness_contract.yaml", "config/ini/orchestrator.ini", "meta_prompt.yaml", "docs/ssot/prompt_initio.txt"):
        shutil.copy2(ORCH_ROOT / rel_f, orch / rel_f)
    shutil.copytree(ORCH_ROOT / "docs/prompts", orch / "docs/prompts")
    (repo / ".gitignore").write_text("data/\ntmp/\norchestrator/tmp/\nmodules/\n", encoding="utf-8")
    (orch / "docs/missions/050_sample.md").write_text("# docs/missions/050_sample.md\n# Mission 050 [WRITE_COMMIT] — Sample\n<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n## Contexte\n- C\n## Faits & Mesures\n- F\n## Rapports Sources\n- N/A\n## Objectif & Invariants\n- O\n## Pistes d'Exploration\n- `tools/a.py`\n## Validation\n- `make check-q`\n", encoding="utf-8")
    for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@e.com"], ["git", "config", "user.name", "T"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "init"]):
        subprocess.run(gcmd, cwd=str(repo), check=True)
    return repo, orch

def test_exit_classifier_taxonomy_and_om_sanitizer(monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies EPERM T1->T2 escalation, fatal guards, mechanical QA, and placeholder/section sanitizer."""
    monkeypatch.delenv(SELF_HEAL_ACTIVE_ENV, raising=False)
    assert BatchExitClassifierMixin.resolve_self_heal_max_attempts(override=2) == 2
    assert BatchExitClassifierMixin.resolve_self_heal_max_attempts(config={"batch.max_self_heal_attempts": 3}) == 3
    for bad in (True, -1):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"): BatchExitClassifierMixin.resolve_self_heal_max_attempts(override=bad)  # type: ignore[arg-type]
    c0 = BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text=EPERM_FORK_EXEC_TOKEN, attempt=0)
    c1 = BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text=EPERM_FORK_EXEC_TOKEN, attempt=1)
    assert (c0["tier"], c0["category"]) == (1, "recoverable_deterministic") and (c1["tier"], c1["category"]) == (2, "recoverable_llm")
    assert all(BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", sig)["category"] == "fatal" for sig in (-15, 130, 137, 143))
    assert BatchExitClassifierMixin.classify_premature_exit("run", "READ_ONLY", 1, git_dirty=True)["reason"] == "read_only_git_dirty"
    assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text="TimeoutError: timed out after 60s")["reason"] == "phase_timeout"
    assert BatchExitClassifierMixin.classify_premature_exit("spawn", "READ_ONLY_PLAN", 1, stderr_text="max_spawn_depth=1")["reason"] == "max_spawn_depth_exceeded"
    monkeypatch.setenv(SELF_HEAL_ACTIVE_ENV, "1")
    assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1)["reason"] == "self_heal_recursion_guard"
    monkeypatch.delenv(SELF_HEAL_ACTIVE_ENV, raising=False)
    assert BatchExitClassifierMixin.classify_premature_exit("spawn", "READ_ONLY_PLAN", 1, stderr_text="unresolved angle placeholder")["tier"] == 1
    assert BatchExitClassifierMixin.classify_premature_exit("om_lint", "WRITE_COMMIT", 1, stderr_text="missing required section")["tier"] == 1
    assert BatchExitClassifierMixin.classify_premature_exit("qa", "WRITE_COMMIT", 1, stderr_text="[REPO TREE DRIFT] repo_tree.txt")["tier"] == 1
    raw_om = "# docs/missions/050_s.md\n# Mission 050 [WRITE_COMMIT] — S\n<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n## Contexte\n- Check <bad_var> and <new_run_id>\n"
    fixed, changes = BatchExitClassifierMixin.sanitize_manifest_or_om_text(raw_om)
    assert "{bad_var}" in fixed and "<new_run_id>" in fixed and "<!-- MODE: WRITE_COMMIT" in fixed and "## Validation" in fixed and any(c.startswith("insert_missing_section:") for c in changes)

def test_eperm_1x_agy_flags_order_confinement_and_summary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies EPERM 1x cap, agy 1.5.30 flag ordering, Single-Writer, confinement breaches, and summary."""
    monkeypatch.delenv(SELF_HEAL_ACTIVE_ENV, raising=False); monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA" + "5555666677778888")
    monkeypatch.setenv(AGY_BRAIN_DIR_ENV, (tmp_path / "empty_brain").as_posix())
    repo, orch = _setup_heal_repo(tmp_path); tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    bdir = repo / "data/batches/b0001-lot340.1__orchestrator__20261223_190000"
    sdir = bdir / "01__050_sample"; sdir.mkdir(parents=True)
    (bdir / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "orchestrator"}), encoding="utf-8")
    (sdir / "run_thinking.log").write_text("ORIGINAL_RUN_LOG\n", encoding="utf-8")
    captured_cmds: List[Dict[str, Any]] = []; real_run = subprocess.run

    def _mock_run(cmd: List[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if isinstance(cmd, list) and cmd and cmd[0] == "/fake/agy":
            captured_cmds.append({"cmd": list(cmd), "env": dict(kwargs.get("env") or {})})
            (sdir / "final_report.md").write_text("# Healed Report\n", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="=== RAPPORT DE CLÔTURE ===\n", stderr="")
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(AgySettingsMixin, "_resolve_agy_binary", staticmethod(lambda: "/fake/agy"))
    monkeypatch.setattr(subprocess, "run", _mock_run)
    assert tool.run_self_heal_recovery(bdir, "01", "sample", "run", "WRITE_COMMIT", 1, stderr_text=EPERM_FORK_EXEC_TOKEN, target="orchestrator") == 0 and len(captured_cmds) == 1
    cmd0, env0 = captured_cmds[0]["cmd"], captured_cmds[0]["env"]
    assert cmd0.index("--disable-slash-commands") < cmd0.index("--print-timeout") < cmd0.index("--print") and cmd0[cmd0.index("--print-timeout") + 1].endswith("s")
    assert env0[SELF_HEAL_ACTIVE_ENV] == "1" and "AWS_ACCESS_KEY_ID" not in env0 and env0["AWS_EC2_METADATA_DISABLED"] == "true"
    assert (sdir / "heal_attempt1.log").is_file() and (sdir / "run_thinking.log").read_text(encoding="utf-8") == "ORIGINAL_RUN_LOG\n"
    t1_again = tool.apply_tier1_deterministic_heal("run", "WRITE_COMMIT", bdir, "01", stderr_text=EPERM_FORK_EXEC_TOKEN)
    assert t1_again["healed"] is False and t1_again["action"] == "transient_eperm_retry_already_used"

    def _dirty_ro(**_kw: Any) -> int:
        (orch / "docs/missions/050_sample.md").write_text("dirty\n", encoding="utf-8"); return 0
    assert tool.run_self_heal_recovery(bdir, "02", "plan_bad", "run", "READ_ONLY_PLAN", 1, stderr_text="missing closure", tier2_runner=_dirty_ro, target="orchestrator") == 1
    assert [json.loads(ln) for ln in (bdir / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()][-1]["reason"] == "read_only_plan_confinement_breach"
    subprocess.run(["git", "checkout", "--", "."], cwd=str(repo), check=True)
    def _out_of_scope(**_kw: Any) -> int:
        (repo / "outside_root.txt").write_text("breach\n", encoding="utf-8"); return 0
    assert tool.run_self_heal_recovery(bdir, "03", "wc_bad", "run", "WRITE_COMMIT", 1, stderr_text="missing closure", tier2_runner=_out_of_scope, target="orchestrator") == 1
    assert [json.loads(ln) for ln in (bdir / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()][-1]["reason"] == "target_scope_confinement_breach"
    (repo / "outside_root.txt").unlink(missing_ok=True)
    s4 = bdir / "04__050_t1_bad"; s4.mkdir(parents=True); t1_calls = {"n": 0}
    def _t1_out(prompt: str, log_path: Path, **_kw: Any) -> int:
        _ = prompt; t1_calls["n"] += 1; (repo / "outside_t1_eperm.txt").write_text("x\n", encoding="utf-8"); (s4 / "final_report.md").write_text("# R\n", encoding="utf-8"); log_path.write_text("=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8"); return 0
    try:
        assert tool.run_self_heal_recovery(bdir, "04", "t1_bad", "run", "WRITE_COMMIT", 1, stderr_text=EPERM_FORK_EXEC_TOKEN, tier2_runner=_t1_out, target="orchestrator") == 1 and t1_calls["n"] == 1
        ev4 = json.loads((bdir / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines()[-1])
        assert (ev4["tier"], ev4["verdict"], ev4["reason"], ev4["action"]) == (1, "FATAL", "target_scope_confinement_breach", "abort_scope_confinement_breach")
    finally: (repo / "outside_t1_eperm.txt").unlink(missing_ok=True)
    summary = BatchSelfHealRunnerMixin.summarize_batch_self_heal(bdir)
    assert summary is not None and summary.startswith("🔧 [SELF-HEAL] lot340.1: T1=") and "T2=" in summary

def test_layer3_auto_resume_eligibility_kv_context_and_worker_cycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies Layer-3 auto-resume precedence, SAME_ERROR_STOP, KV-safe context, and full worker 1x cycle."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    for env_k in (AUTO_RESUME_ACTIVE_ENV, MAX_AUTO_RESUME_ENV, "BATCH_RESUME"): monkeypatch.delenv(env_k, raising=False)
    assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={"batch.max_auto_resume": 1}) == 1
    monkeypatch.setenv(MAX_AUTO_RESUME_ENV, "3")
    assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={"batch.max_auto_resume": 1}) == 3 and BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(override=2, config={"batch.max_auto_resume": 1}) == 2
    monkeypatch.delenv(MAX_AUTO_RESUME_ENV, raising=False)
    repo, orch = _setup_heal_repo(tmp_path); tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    bdir = tool.plan_batch("050", target="orchestrator", materialize=True, auto_start=False)
    sdir, q_row = bdir / "01__050_sample", tool.read_queue_rows()[0]
    (sdir / "run_thinking.log").write_text("Error at 2026-12-23 19:00:01 pid=101: boom\n", encoding="utf-8")
    e1 = tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1, attempt_count=0)
    (sdir / "run_thinking.log").write_text("Error at 2026-12-23 19:05:59 pid=999: boom\n", encoding="utf-8")
    e2 = tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1, attempt_count=0, prev_signature=e1["failure_signature"])
    assert e1["eligible"] is True and e1["failure_signature"] == e2["failure_signature"] and e2["eligible"] is False and e2["verdict"] == "SAME_ERROR_STOP"
    monkeypatch.setenv(AUTO_RESUME_ACTIVE_ENV, "1")
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1)["reason"] == "auto_resume_recursion_guard"
    monkeypatch.delenv(AUTO_RESUME_ACTIVE_ENV, raising=False)
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=137)["reason"] == "fatal_signal_137"
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1, error_reason="read_only_git_dirty")["reason"] == "read_only_git_dirty"
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1, attempt_count=1)["reason"] == "auto_resume_quota_exhausted"
    (sdir / "run_thinking.log").write_text("TimeoutError: global phase timeout\n", encoding="utf-8")
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1)["reason"] == "phase_timeout"
    (sdir / "run_thinking.log").write_text("recoverable failure\n", encoding="utf-8")
    ctx_p = tool.prepare_resume_context(bdir, q_row, attempt_label="auto_resume_attempt_1/1", exit_code=1, error_reason="fail")
    assert ctx_p is not None and ctx_p.name == RESUME_CONTEXT_FILENAME and len(ctx_p.read_text(encoding="utf-8")) <= 2500
    kw: Dict[str, Any] = dict(prompts_dir=orch / "docs/prompts", prompt_file_rel=f"data/batches/{bdir.name}/01__050_sample/prompt_initio.txt", build_id="b0001-lot1.0", root_dir=repo)
    p_nom = AgyPromptContractMixin.build_consolidated_prompt("run", "ssot", "sample", f"data/batches/{bdir.name}/01__050_sample/run_thinking.log", **kw)
    monkeypatch.setenv("BATCH_RESUME", "1")
    p_res = AgyPromptContractMixin.build_consolidated_prompt("run", "ssot", "sample", f"data/batches/{bdir.name}/01__050_sample/run_thinking.log", **kw)
    monkeypatch.delenv("BATCH_RESUME", raising=False)
    assert "[RESUME CONTEXT" not in p_nom and "[RESUME CONTEXT" in p_res and BatchKvTelemetryMixin.compute_prefix_fingerprint(p_nom)[0] == BatchKvTelemetryMixin.compute_prefix_fingerprint(p_res)[0]
    (bdir / "run_batch.sh").write_text(f'#!/usr/bin/env bash\nset -euo pipefail\nif [ "${{BATCH_RESUME:-0}}" != "1" ]; then echo "transient fail" >&2; exit 1; fi\ntest "${{BATCH_AUTO_RESUME_ACTIVE:-0}}" = "1"\ntest -f "{(sdir / RESUME_CONTEXT_FILENAME).as_posix()}"\nexit 0\n', encoding="utf-8")
    os.chmod(bdir / "run_batch.sh", 0o755)
    assert tool.run_worker_loop() == 0 and tool.read_queue_rows()[0]["status"] == "DONE" and not (sdir / RESUME_CONTEXT_FILENAME).exists()
    evs = [json.loads(ln) for ln in (bdir / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert any(e["tier"] == 3 and e["verdict"] == "RECOVERED" for e in evs) and "AR=1/1" in (BatchSelfHealRunnerMixin.summarize_batch_self_heal(bdir) or "")

def test_cross_block_isolation_freshness_and_native_resume_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies target isolation, mtime>=started_at freshness, and native artifact priority in resume/heal."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    repo, orch = _setup_heal_repo(tmp_path); isf_root = repo / "modules/isfyou-builder"
    for td in (repo / "tmp", orch / "tmp", isf_root / "tmp"): td.mkdir(parents=True)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    bdir = tool.plan_batch("050", target="orchestrator", materialize=True, auto_start=False)
    sdir, now_ep = bdir / "01__050_sample", time.time()
    q_row = {**tool.read_queue_rows()[0], "started_at": now_brussels(now_ep).strftime("%Y-%m-%d %H:%M:%S")}
    geo_rep = repo / "tmp/last_error_report.txt"; geo_rep.write_text("GEO_ETL_LEAK_TOKEN\n", encoding="utf-8"); os.utime(geo_rep, (now_ep + 30, now_ep + 30))
    orch_rep = orch / "tmp/last_error_report.txt"; orch_rep.write_text("STALE_ORCH_QA_ERR\n", encoding="utf-8"); os.utime(orch_rep, (now_ep - 120, now_ep - 120))
    assert read_fresh_target_error_report(orch, bdir, q_row=q_row) == "" and read_fresh_target_error_report(isf_root, bdir, q_row=q_row) == ""
    t_spec = tool.resolve_target_spec(repo, target_ref="orchestrator", orchestrator_root=orch)
    assert "GEO_ETL_LEAK_TOKEN" not in BatchSelfHealRunnerMixin.build_self_heal_prompt("qa", "WRITE_COMMIT", "01", "sample", bdir, 1, root_dir=repo, target_spec=t_spec)
    assert collect_heal_diagnostics(phase_norm="qa", mode_norm="WRITE_COMMIT", stderr_text="", error_report_text="", bdir=bdir, step_dir=sdir, rep_target=sdir / "final_report.md", rel_target="docs/missions/050_sample.md", t_root=orch, repo_root=repo, orch_root=orch, ssot_dir=None, eff_target="orchestrator", p_doc={"created_at": q_row["started_at"]}, max_stderr_chars=2000, extract_manifest_fn=tool.extract_auto_plan_manifest)[1] == ""
    (sdir / "draft.md").write_text("<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN -->\n", encoding="utf-8")
    (sdir / "inv_thinking.log").write_text("INV_NATIVE_ERR\n", encoding="utf-8"); (sdir / "run_thinking.log").write_text("RUN_SECONDARY_ERR\n", encoding="utf-8")
    (bdir / "batch_master.log").write_text("OLD\n=================================\nMASTER_NATIVE_ERR\n", encoding="utf-8")
    (bdir / "dequeue_error.md").write_text("DEQUEUE_NATIVE_ERR\n", encoding="utf-8")
    sig_stale = tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1)["failure_signature"]
    geo_rep.write_text("GEO_ETL_CHANGED_LEAK\n", encoding="utf-8"); os.utime(geo_rep, (now_ep + 60, now_ep + 60))
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1)["failure_signature"] == sig_stale
    ctx_stale = (tool.prepare_resume_context(bdir, q_row, exit_code=1) or sdir / RESUME_CONTEXT_FILENAME).read_text(encoding="utf-8")
    assert all(tok not in ctx_stale for tok in ("GEO_ETL_CHANGED_LEAK", "STALE_ORCH_QA_ERR")) and ctx_stale.index("DEQUEUE_NATIVE_ERR") < ctx_stale.index("MASTER_NATIVE_ERR") < ctx_stale.index("INV_NATIVE_ERR")
    orch_rep.write_text("FRESH_ORCH_QA_ERR\n", encoding="utf-8"); os.utime(orch_rep, (now_ep + 60, now_ep + 60))
    assert read_fresh_target_error_report(orch, bdir, q_row=q_row) == "FRESH_ORCH_QA_ERR"
    ctx_fresh = (tool.prepare_resume_context(bdir, q_row, exit_code=1) or sdir / RESUME_CONTEXT_FILENAME).read_text(encoding="utf-8")
    assert ctx_fresh.index("INV_NATIVE_ERR") < ctx_fresh.index("FRESH_ORCH_QA_ERR") and "GEO_ETL_CHANGED_LEAK" not in ctx_fresh
    ak, sk, st = "AKIA" + "1234567890ABCDEF", "superSecretVal99", "sessTokVal88"; raw_t = (ak, sk, st); leak = f"{ak} aws_secret_access_key={sk} aws_session_token={st}"
    orch_rep.write_text(f"FRESH_QA {leak}\n" + ("x" * 1400) + f" {ak}\n", encoding="utf-8"); os.utime(orch_rep, (now_ep + 90, now_ep + 90))
    ctx_red = (tool.prepare_resume_context(bdir, q_row, exit_code=1, error_reason=f"fail {leak}") or sdir / RESUME_CONTEXT_FILENAME).read_text(encoding="utf-8")
    assert len(ctx_red) <= 2500 and "### Recovery Directives" in ctx_red and "[REDACTED_AWS_ACCESS_KEY_ID]" in ctx_red and "[REDACTED_AWS_SECRET]" in ctx_red and "AKIA" not in ctx_red and all(t not in ctx_red for t in raw_t)
    p_dir = BatchSelfHealRunnerMixin.build_self_heal_prompt("run", "WRITE_COMMIT", "01", "sample", bdir, 1, stderr_text=f"e {ak}", error_report_text=f"aws_secret_access_key={sk}", root_dir=repo, target_spec=t_spec)
    p_qa = BatchSelfHealRunnerMixin.build_self_heal_prompt("qa", "WRITE_COMMIT", "01", "sample", bdir, 1, root_dir=repo, target_spec=t_spec)
    assert all("[REDACTED_AWS_ACCESS_KEY_ID]" in p and "[REDACTED_AWS_SECRET]" in p and all(t not in p for t in raw_t) for p in (p_dir, p_qa))
    ev_red = json.loads(BatchSelfHealRunnerMixin._append_self_heal_event(bdir, {"seq": "01", "phase": "run", "mode": "WRITE_COMMIT", "tier": 2, "reason": f"r {ak}", "action": f"aws_secret_access_key={sk}", "changes": [f"aws_session_token={st}"]}).read_text(encoding="utf-8").splitlines()[-1])
    assert "[REDACTED_AWS_ACCESS_KEY_ID]" in ev_red["reason"] and "[REDACTED_AWS_SECRET]" in ev_red["action"] and "[REDACTED_AWS_SECRET]" in ev_red["changes"][0] and all(t not in json.dumps(ev_red) for t in raw_t)
    isf_bdir = repo / "data/batches/b0009-lot9.0__isfyou-builder__20261226_010000"; isf_bdir.mkdir(parents=True)
    assert "GEO_ETL_CHANGED_LEAK" not in str(write_failure_diagnosis(isf_bdir, {"batch_id": isf_bdir.name, "lot": 9}, exit_code=1, error_reason="om_lint_failed_at_dequeue", repo_root=repo)["excerpt"])

def test_failure_diagnosis_taxonomy_and_worker_fail_fast_dequeue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies failure_diagnosis.json taxonomy, redaction, strict worker Fail-Fast, and rc==0 cleanup."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1"); monkeypatch.setenv("BATCH_DEQUEUE_DIAG_ACTIVE", "1")
    repo, orch = _setup_heal_repo(tmp_path); tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    diag_dir = tmp_path / "diag_only_capsule"; diag_dir.mkdir(parents=True)
    cases = [
        ("om_lint_failed_at_dequeue", 1, "", "pre_boot_harness", "dequeue_lint"), ("git_dirty", 1, "git working tree is not clean", "pre_boot_harness", "git_dirty"),
        ("missing_run_script", 1, "", "pre_boot_harness", "missing_run_script"), ("batch_script_failed", 1, f"{PTY_WORKSPACE_TRUST_MARKER} Do you trust", "pre_boot_harness", "pty_preboot_guard"),
        ("batch_script_failed", 1, f"{PTY_STARTUP_STALL_MARKER} stalled", "pre_boot_harness", "pty_startup_stall"), ("batch_script_failed", 1, "Docker container is not running", "pre_boot_harness", "docker_not_running"),
        ("batch_script_failed", 1, "mypy failed during make check-q", "runtime_qa", "qa_failure"), ("batch_script_failed", 1, "AUTO_PLAN_MANIFEST invalid", "runtime_qa", "spawn_manifest_error"),
        ("batch_script_failed", 1, "missing closure for final_report.md", "runtime_qa", "deliverable_incomplete"), ("batch_script_failed", 124, "TimeoutError: global phase timeout", "runtime_qa", "phase_timeout"),
        ("batch_script_failed", 1, "Weekly Limit Remaining 0%", "runtime_qa", "quota_exhausted"), ("batch_script_failed", 137, "killed", "runtime_qa", "signal_abort"),
        ("read_only_git_dirty", 1, "read_only_plan_confinement_breach", "runtime_qa", "read_only_confinement_breach"), ("batch_script_failed", 1, "AKIAIOSFODNN7EXAMPLE aws_secret_access_key=supersecret", "runtime_qa", "runtime_error"),
    ]
    for err_r, rc_v, raw_e, exp_c, exp_s in cases:
        d_res = write_failure_diagnosis(diag_dir, {"batch_id": "b0001-lot1.0__orchestrator__20261226_010000", "build_id": "b0001-lot1.0", "lot": 1, "lot_minor": 0}, exit_code=rc_v, error_reason=err_r, repo_root=repo, target_root=orch, raw_error=raw_e)
        assert (d_res["failure_class"], d_res["failure_subtype"], d_res["schema_version"]) == (exp_c, exp_s, 1)
    saved = json.loads((diag_dir / FAILURE_DIAGNOSIS_FILENAME).read_text(encoding="utf-8"))
    assert "AKIAIOSFODNN7EXAMPLE" not in saved["excerpt"] and "[REDACTED_AWS_ACCESS_KEY_ID]" in saved["excerpt"] and "[REDACTED_AWS_SECRET]" in saved["excerpt"]
    (orch / "docs/missions/051_ok.md").write_text((orch / "docs/missions/050_sample.md").read_text(encoding="utf-8").replace("050_sample", "051_ok").replace("Mission 050", "Mission 051"), encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True); subprocess.run(["git", "commit", "-q", "-m", "add 051"], cwd=str(repo), check=True)
    b1 = tool.plan_batch("050", target="orchestrator", materialize=False, auto_start=False)
    b2 = tool.plan_batch("051", target="orchestrator", materialize=False, auto_start=False)
    (orch / "docs/missions/050_sample.md").write_text((orch / "docs/missions/050_sample.md").read_text(encoding="utf-8").replace("\n- O\n", "\n- TODO broken\n"), encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True); subprocess.run(["git", "commit", "-q", "-m", "break 050"], cwd=str(repo), check=True)
    assert tool.run_worker_loop() == 1
    q_map = {r["batch_id"]: r for r in tool.read_queue_rows()}
    assert q_map[b1.name]["status"] == "FAILED" and q_map[b1.name]["error_reason"] == "om_lint_failed_at_dequeue" and q_map[b2.name]["status"] == "QUEUED"
    assert (json.loads((b1 / FAILURE_DIAGNOSIS_FILENAME).read_text(encoding="utf-8"))["failure_class"], json.loads((b1 / FAILURE_DIAGNOSIS_FILENAME).read_text(encoding="utf-8"))["failure_subtype"]) == ("pre_boot_harness", "dequeue_lint")
    tool.cancel_batch(b2.name)
    b3 = tool.plan_batch("051", target="orchestrator", materialize=True, auto_start=False)
    (b3 / "run_batch.sh").write_text('#!/usr/bin/env bash\nset -euo pipefail\necho "mypy failed" >&2\nexit 137\n', encoding="utf-8"); os.chmod(b3 / "run_batch.sh", 0o755)
    assert tool.run_worker_loop(start_batch_id=b3.name) == 137 and (b3 / FAILURE_DIAGNOSIS_FILENAME).is_file()
    (b3 / "run_batch.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8"); os.chmod(b3 / "run_batch.sh", 0o755)
    assert tool.run_worker_loop(start_batch_id=b3.name, resume=True) == 0 and not (b3 / FAILURE_DIAGNOSIS_FILENAME).exists()

def test_tier1_tier2_kv_telemetry_capture_and_passes_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies Tier-1/Tier-2 kv_telemetry.json capture, heal detail summary, and PASSES fallback."""
    monkeypatch.delenv(SELF_HEAL_ACTIVE_ENV, raising=False)
    brain_dir = tmp_path / "brain"; (brain_dir / "old-conv").mkdir(parents=True)
    monkeypatch.setenv(AGY_BRAIN_DIR_ENV, brain_dir.as_posix())
    repo, orch = _setup_heal_repo(tmp_path); tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    bdir = repo / "data/batches/b0005-lot389.1__orchestrator__20261226_010000"; sdir = bdir / "01__050_sample"; sdir.mkdir(parents=True)
    (bdir / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "orchestrator", "build_id": "b0005-lot389.1"}), encoding="utf-8")
    (sdir / "run_thinking.log").write_text("ORIG\n", encoding="utf-8")
    call_n = {"i": 0}
    def _runner(prompt: str, log_path: Path, **_kw: Any) -> int:
        call_n["i"] += 1; idx = call_n["i"]
        log_path.write_text("heal output without ran bullet\n=== RAPPORT DE CLÔTURE ===\n", encoding="utf-8")
        if idx in (1, 2):
            cdir = brain_dir / f"fresh-conv-{idx}/.system_generated/logs"; cdir.mkdir(parents=True)
            lines = [json.dumps({"type": "USER_INPUT", "content": prompt}), json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 200, "cache_read_tokens": 800, "output_tokens": 100, "model": "gemini-4-neon-high"})]
            (cdir / "transcript_full.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8"); (cdir / "transcript.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        if idx == 2: (sdir / "final_report.md").write_text("# Closed\n", encoding="utf-8")
        return 0
    assert tool.run_self_heal_recovery(bdir, "01", "sample", "run", "WRITE_COMMIT", 1, stderr_text=EPERM_FORK_EXEC_TOKEN, tier2_runner=_runner, target="orchestrator") == 0
    assert (sdir / "run_thinking.log").read_text(encoding="utf-8") == "ORIG\n"
    kv_doc = json.loads((sdir / KV_TELEMETRY_FILENAME).read_text(encoding="utf-8"))
    assert kv_doc["kv_src"] == "agy_transcript" and "heal_t1" in kv_doc["phases"] and "heal_t2_1" in kv_doc["phases"]
    det = tool.summarize_batch_kv_telemetry(bdir, detail=True) or ""
    assert "heal_t1=80%" in det and "heal_t2_1=80%" in det
    sdir_pfx = bdir / "02__051_pfx"; sdir_pfx.mkdir(parents=True)
    BatchKvTelemetryMixin.capture_phase_kv_telemetry(sdir_pfx, "heal_t2_1", "prompt\n- BUILD=b1", "step_dir=nonexistent/path", brain_dir=brain_dir)
    assert json.loads((sdir_pfx / KV_TELEMETRY_FILENAME).read_text(encoding="utf-8"))["kv_src"] == "proxy_pfx"
    sd_kv = tmp_path / "step_kv"; sd_kv.mkdir()
    (sd_kv / KV_TELEMETRY_FILENAME).write_text(json.dumps({"turns": 4, "cached_tok": 1000, "uncached_tok": 250, "output_tok": 50}), encoding="utf-8")
    assert BatchTelemetryMixin.summarize_step_telemetry(sd_kv) == (4, 1300)
    sd_hl = tmp_path / "step_hl"; sd_hl.mkdir()
    (sd_hl / "heal_attempt1.log").write_text("tier2 pass one\n", encoding="utf-8"); (sd_hl / "heal_attempt2.log").write_text("tier2 pass two\n", encoding="utf-8"); (sd_hl / "heal_attempt3.log").write_text("", encoding="utf-8")
    assert BatchTelemetryMixin.summarize_step_telemetry(sd_hl)[0] == 2
