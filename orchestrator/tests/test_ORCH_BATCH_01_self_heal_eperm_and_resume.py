# tests/test_ORCH_BATCH_01_self_heal_eperm_and_resume.py
"""[ORCH-BATCH-01] Hermetic tests for Tier-1/Tier-2 self-healing, EPERM 1x, agy 1.5.30 flags, and Layer-3 auto-resume."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List

import pytest
import yaml

from tools.base_tool import resolve_orchestrator_root
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import (
    AUTO_RESUME_ACTIVE_ENV,
    EPERM_FORK_EXEC_TOKEN,
    MAX_AUTO_RESUME_ENV,
    RESUME_CONTEXT_FILENAME,
    SELF_HEAL_ACTIVE_ENV,
    SELF_HEAL_EVENTS_FILENAME,
    AgyPromptContractMixin,
    AgySettingsMixin,
    BatchExitClassifierMixin,
    BatchKvTelemetryMixin,
    BatchResumeRecoveryMixin,
    BatchSelfHealRunnerMixin,
)

ORCH_ROOT: Path = resolve_orchestrator_root()


def _setup_heal_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo, orch = tmp_path / "repo", tmp_path / "repo/orchestrator"
    (orch / "config/ini").mkdir(parents=True); (orch / "docs/missions").mkdir(parents=True); (orch / "docs/ssot").mkdir(parents=True)
    for rel_f in ("config/agent_harness_contract.yaml", "config/ini/orchestrator.ini", "meta_prompt.yaml", "docs/ssot/prompt_initio.txt"):
        shutil.copy2(ORCH_ROOT / rel_f, orch / rel_f)
    shutil.copytree(ORCH_ROOT / "docs/prompts", orch / "docs/prompts")
    (repo / ".gitignore").write_text("data/\n", encoding="utf-8")
    (orch / "docs/missions/050_sample.md").write_text(
        "# docs/missions/050_sample.md\n# Mission 050 [WRITE_COMMIT] — Sample\n"
        "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n"
        "## Contexte\n- C\n## Faits & Mesures\n- F\n## Rapports Sources\n- N/A\n"
        "## Objectif & Invariants\n- O\n## Pistes d'Exploration\n- `tools/a.py`\n## Validation\n- `make check-q`\n",
        encoding="utf-8",
    )
    for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@e.com"], ["git", "config", "user.name", "T"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "init"]):
        subprocess.run(gcmd, cwd=str(repo), check=True)
    return repo, orch


def test_exit_classifier_taxonomy_and_om_sanitizer(monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies EPERM T1->T2 escalation, fatal guards, mechanical QA, and placeholder/section sanitizer."""
    monkeypatch.delenv(SELF_HEAL_ACTIVE_ENV, raising=False)
    assert BatchExitClassifierMixin.resolve_self_heal_max_attempts(override=2) == 2
    assert BatchExitClassifierMixin.resolve_self_heal_max_attempts(config={"batch.max_self_heal_attempts": 3}) == 3
    for bad in (True, -1):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            BatchExitClassifierMixin.resolve_self_heal_max_attempts(override=bad)  # type: ignore[arg-type]

    # EPERM -> Tier-1 at attempt=0, escalates to Tier-2 at attempt=1
    c0 = BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text=EPERM_FORK_EXEC_TOKEN, attempt=0)
    c1 = BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text=EPERM_FORK_EXEC_TOKEN, attempt=1)
    assert (c0["tier"], c0["category"]) == (1, "recoverable_deterministic")
    assert (c1["tier"], c1["category"]) == (2, "recoverable_llm")

    # Fatal cases
    for sig in (-15, 130, 137, 143):
        assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", sig)["category"] == "fatal"
    assert BatchExitClassifierMixin.classify_premature_exit("run", "READ_ONLY", 1, git_dirty=True)["reason"] == "read_only_git_dirty"
    assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1, stderr_text="TimeoutError: timed out after 60s")["reason"] == "phase_timeout"
    assert BatchExitClassifierMixin.classify_premature_exit("spawn", "READ_ONLY_PLAN", 1, stderr_text="max_spawn_depth=1")["reason"] == "max_spawn_depth_exceeded"
    monkeypatch.setenv(SELF_HEAL_ACTIVE_ENV, "1")
    assert BatchExitClassifierMixin.classify_premature_exit("run", "WRITE_COMMIT", 1)["reason"] == "self_heal_recursion_guard"
    monkeypatch.delenv(SELF_HEAL_ACTIVE_ENV, raising=False)

    # Tier-1 deterministic cases
    assert BatchExitClassifierMixin.classify_premature_exit("spawn", "READ_ONLY_PLAN", 1, stderr_text="unresolved angle placeholder")["tier"] == 1
    assert BatchExitClassifierMixin.classify_premature_exit("om_lint", "WRITE_COMMIT", 1, stderr_text="missing required section")["tier"] == 1
    assert BatchExitClassifierMixin.classify_premature_exit("qa", "WRITE_COMMIT", 1, stderr_text="[REPO TREE DRIFT] repo_tree.txt")["tier"] == 1

    # Sanitizer: neutralizes <var>, preserves <new_run_id> and HTML comments, completes missing OM sections
    raw_om = (
        "# docs/missions/050_s.md\n# Mission 050 [WRITE_COMMIT] — S\n"
        "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n"
        "## Contexte\n- Check <bad_var> and <new_run_id>\n"
    )
    fixed, changes = BatchExitClassifierMixin.sanitize_manifest_or_om_text(raw_om)
    assert "{bad_var}" in fixed and "<new_run_id>" in fixed and "<!-- MODE: WRITE_COMMIT" in fixed
    assert "## Validation" in fixed and any(c.startswith("insert_missing_section:") for c in changes)


def test_eperm_1x_agy_flags_order_confinement_and_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[ORCH-BATCH-01] Verifies EPERM 1x cap, agy 1.5.30 flag ordering, Single-Writer, confinement breaches, and summary."""
    monkeypatch.delenv(SELF_HEAL_ACTIVE_ENV, raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA" + "5555666677778888")
    repo, orch = _setup_heal_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)

    bdir = repo / "data/batches/b0001-lot340.1__orchestrator__20261223_190000"
    sdir = bdir / "01__050_sample"
    sdir.mkdir(parents=True)
    (bdir / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "orchestrator"}), encoding="utf-8")
    (sdir / "run_thinking.log").write_text("ORIGINAL_RUN_LOG\n", encoding="utf-8")

    # EPERM 1x allowed once, then refused on same (seq, phase); inspect exact agy 1.5.30 flag order
    captured_cmds: List[Dict[str, Any]] = []
    real_run = subprocess.run

    def _mock_run(cmd: List[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if isinstance(cmd, list) and cmd and cmd[0] == "/fake/agy":
            captured_cmds.append({"cmd": list(cmd), "env": dict(kwargs.get("env") or {})})
            (sdir / "final_report.md").write_text("# Healed Report\n", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="=== RAPPORT DE CLÔTURE ===\n", stderr="")
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(AgySettingsMixin, "_resolve_agy_binary", staticmethod(lambda: "/fake/agy"))
    monkeypatch.setattr(subprocess, "run", _mock_run)

    rc = tool.run_self_heal_recovery(
        bdir, "01", "sample", "run", "WRITE_COMMIT", 1,
        stderr_text=EPERM_FORK_EXEC_TOKEN, target="orchestrator",
    )
    assert rc == 0 and len(captured_cmds) == 1
    cmd0, env0 = captured_cmds[0]["cmd"], captured_cmds[0]["env"]
    assert cmd0.index("--disable-slash-commands") < cmd0.index("--print-timeout") < cmd0.index("--print")
    assert cmd0[cmd0.index("--print-timeout") + 1].endswith("s")
    assert env0[SELF_HEAL_ACTIVE_ENV] == "1"
    assert "AWS_ACCESS_KEY_ID" not in env0 and env0["AWS_EC2_METADATA_DISABLED"] == "true"
    assert (sdir / "heal_attempt1.log").is_file()
    assert (sdir / "run_thinking.log").read_text(encoding="utf-8") == "ORIGINAL_RUN_LOG\n"

    # Second Tier-1 EPERM call for same (seq, phase) is refused
    t1_again = tool.apply_tier1_deterministic_heal("run", "WRITE_COMMIT", bdir, "01", stderr_text=EPERM_FORK_EXEC_TOKEN)
    assert t1_again["healed"] is False and t1_again["action"] == "transient_eperm_retry_already_used"

    # READ_ONLY_PLAN confinement breach during Tier-2 pass
    def _dirty_ro_runner(**_kw: Any) -> int:
        (orch / "docs/missions/050_sample.md").write_text("dirty\n", encoding="utf-8")
        return 0

    rc_ro = tool.run_self_heal_recovery(
        bdir, "02", "plan_bad", "run", "READ_ONLY_PLAN", 1,
        stderr_text="missing closure", tier2_runner=_dirty_ro_runner, target="orchestrator",
    )
    assert rc_ro == 1
    evs = [json.loads(ln) for ln in (bdir / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert evs[-1]["reason"] == "read_only_plan_confinement_breach"
    subprocess.run(["git", "checkout", "--", "."], cwd=str(repo), check=True)

    # WRITE_COMMIT out-of-scope breach during Tier-2 pass
    def _out_of_scope_runner(**_kw: Any) -> int:
        (repo / "outside_root.txt").write_text("breach\n", encoding="utf-8")
        return 0

    rc_scope = tool.run_self_heal_recovery(
        bdir, "03", "wc_bad", "run", "WRITE_COMMIT", 1,
        stderr_text="missing closure", tier2_runner=_out_of_scope_runner, target="orchestrator",
    )
    assert rc_scope == 1
    evs = [json.loads(ln) for ln in (bdir / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert evs[-1]["reason"] == "target_scope_confinement_breach"
    (repo / "outside_root.txt").unlink(missing_ok=True)

    summary = BatchSelfHealRunnerMixin.summarize_batch_self_heal(bdir)
    assert summary is not None and summary.startswith("🔧 [SELF-HEAL] lot340.1: T1=") and "T2=" in summary


def test_layer3_auto_resume_eligibility_kv_context_and_worker_cycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[ORCH-BATCH-01] Verifies Layer-3 auto-resume precedence, SAME_ERROR_STOP, KV-safe context, and full worker 1x cycle."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    monkeypatch.delenv(AUTO_RESUME_ACTIVE_ENV, raising=False)
    monkeypatch.delenv(MAX_AUTO_RESUME_ENV, raising=False)
    monkeypatch.delenv("BATCH_RESUME", raising=False)

    assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={"batch.max_auto_resume": 1}) == 1
    monkeypatch.setenv(MAX_AUTO_RESUME_ENV, "3")
    assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(config={"batch.max_auto_resume": 1}) == 3
    assert BatchResumeRecoveryMixin.resolve_auto_resume_max_attempts(override=2, config={"batch.max_auto_resume": 1}) == 2
    monkeypatch.delenv(MAX_AUTO_RESUME_ENV, raising=False)

    repo, orch = _setup_heal_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    bdir = tool.plan_batch("050", target="orchestrator", materialize=True, auto_start=False)
    sdir = bdir / "01__050_sample"
    q_row = tool.read_queue_rows()[0]

    # SHA-256 fingerprint stability across timestamps & PIDs + SAME_ERROR_STOP
    (sdir / "run_thinking.log").write_text("Error at 2026-12-23 19:00:01 pid=101: boom\n", encoding="utf-8")
    e1 = tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1, attempt_count=0)
    (sdir / "run_thinking.log").write_text("Error at 2026-12-23 19:05:59 pid=999: boom\n", encoding="utf-8")
    e2 = tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1, attempt_count=0, prev_signature=e1["failure_signature"])
    assert e1["eligible"] is True and e1["failure_signature"] == e2["failure_signature"]
    assert e2["eligible"] is False and e2["verdict"] == "SAME_ERROR_STOP"

    # Guard blocks: recursion env, fatal signal, phase_timeout, quota_exhausted
    monkeypatch.setenv(AUTO_RESUME_ACTIVE_ENV, "1")
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1)["reason"] == "auto_resume_recursion_guard"
    monkeypatch.delenv(AUTO_RESUME_ACTIVE_ENV, raising=False)
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=137)["reason"] == "fatal_signal_137"
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1, error_reason="read_only_git_dirty")["reason"] == "read_only_git_dirty"
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1, attempt_count=1)["reason"] == "auto_resume_quota_exhausted"
    (sdir / "run_thinking.log").write_text("TimeoutError: global phase timeout\n", encoding="utf-8")
    assert tool.evaluate_auto_resume_eligibility(bdir, q_row, exit_code=1)["reason"] == "phase_timeout"
    (sdir / "run_thinking.log").write_text("recoverable failure\n", encoding="utf-8")

    # prepare_resume_context (<= 2500 chars) + KV-safe terminal suffix ONLY when BATCH_RESUME=1
    ctx_p = tool.prepare_resume_context(bdir, q_row, attempt_label="auto_resume_attempt_1/1", exit_code=1, error_reason="fail")
    assert ctx_p is not None and ctx_p.name == RESUME_CONTEXT_FILENAME
    assert len(ctx_p.read_text(encoding="utf-8")) <= 2500

    p_nom = AgyPromptContractMixin.build_consolidated_prompt(
        "run", "ssot", "sample", f"data/batches/{bdir.name}/01__050_sample/run_thinking.log",
        prompts_dir=orch / "docs/prompts", prompt_file_rel=f"data/batches/{bdir.name}/01__050_sample/prompt_initio.txt",
        build_id="b0001-lot1.0", root_dir=repo,
    )
    monkeypatch.setenv("BATCH_RESUME", "1")
    p_res = AgyPromptContractMixin.build_consolidated_prompt(
        "run", "ssot", "sample", f"data/batches/{bdir.name}/01__050_sample/run_thinking.log",
        prompts_dir=orch / "docs/prompts", prompt_file_rel=f"data/batches/{bdir.name}/01__050_sample/prompt_initio.txt",
        build_id="b0001-lot1.0", root_dir=repo,
    )
    monkeypatch.delenv("BATCH_RESUME", raising=False)
    assert "[RESUME CONTEXT" not in p_nom and "[RESUME CONTEXT" in p_res
    assert BatchKvTelemetryMixin.compute_prefix_fingerprint(p_nom)[0] == BatchKvTelemetryMixin.compute_prefix_fingerprint(p_res)[0]

    # Full run_worker_loop() Auto-Resume 1x cycle: fails pass 1, succeeds pass 2 -> tier=3 RECOVERED + clear_resume_contexts
    stub = (
        "#!/usr/bin/env bash\nset -euo pipefail\n"
        'if [ "${BATCH_RESUME:-0}" != "1" ]; then echo "transient fail" >&2; exit 1; fi\n'
        'test "${BATCH_AUTO_RESUME_ACTIVE:-0}" = "1"\n'
        f'test -f "{(sdir / RESUME_CONTEXT_FILENAME).as_posix()}"\n'
        'exit 0\n'
    )
    (bdir / "run_batch.sh").write_text(stub, encoding="utf-8")
    os.chmod(bdir / "run_batch.sh", 0o755)

    assert tool.run_worker_loop() == 0
    assert tool.read_queue_rows()[0]["status"] == "DONE"
    assert not (sdir / RESUME_CONTEXT_FILENAME).exists()
    evs = [json.loads(ln) for ln in (bdir / SELF_HEAL_EVENTS_FILENAME).read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert any(e["tier"] == 3 and e["verdict"] == "RECOVERED" for e in evs)
    summary = BatchSelfHealRunnerMixin.summarize_batch_self_heal(bdir)
    assert summary is not None and "AR=1/1" in summary
