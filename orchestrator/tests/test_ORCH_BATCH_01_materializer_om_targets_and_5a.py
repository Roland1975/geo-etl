# tests/test_ORCH_BATCH_01_materializer_om_targets_and_5a.py
"""[ORCH-BATCH-01] [ORCH-AGY-01] Hermetic tests for om_targets, KV-cache invariance, 5A guards, and JIT OM type resolution."""

import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Dict

import pyarrow.parquet as pq
import pytest

from tools.base_tool import resolve_orchestrator_root
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import OM_TARGETS_END_MARKER, OM_TARGETS_START_MARKER, AgyPromptContractMixin, BatchKvTelemetryMixin
from tools.mixins.batch_scheduler.mixin_batch_worker import _STRIP_MAKE_ENV_KEYS

ORCH_ROOT: Path = resolve_orchestrator_root()


def _om_content(rel: str, om_id: str, mode: str = "WRITE_COMMIT") -> str:
    mut = "ALLOWED" if mode == "WRITE_COMMIT" else "FORBIDDEN"
    tpl = {"WRITE_COMMIT": "om_write", "READ_ONLY_PLAN": "om_plan", "READ_ONLY": "om_read"}[mode]
    return (
        f"# {rel}\n# Mission {om_id} [{mode}] — Sample\n"
        f"<!-- MODE: {mode} | MUTATIONS: {mut} | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: {tpl} -->\n\n"
        "## Contexte\n- Context\n## Faits & Mesures\n- Fact\n## Rapports Sources\n- N/A\n"
        "## Objectif & Invariants\n- Invariant\n## Pistes d'Exploration\n- `tools/batch_scheduler.py`\n## Validation\n- `make check-q`\n"
    )


def _setup_git_orchestrator_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo, orch = tmp_path / "repo", tmp_path / "repo/orchestrator"
    for d in (orch / "config/ini", orch / "docs/missions", orch / "docs/ssot"):
        d.mkdir(parents=True)
    for rel_f in ("config/agent_harness_contract.yaml", "config/ini/orchestrator.ini", "meta_prompt.yaml", "docs/ssot/prompt_initio.txt"):
        shutil.copy2(ORCH_ROOT / rel_f, orch / rel_f)
    shutil.copytree(ORCH_ROOT / "docs/prompts", orch / "docs/prompts")
    (orch / "docs/missions/001_read_high_audit.md").write_text(_om_content("docs/missions/001_read_high_audit.md", "001", "READ_ONLY"), encoding="utf-8")
    (orch / "docs/missions/005_plan_high_sync.md").write_text(_om_content("docs/missions/005_plan_high_sync.md", "005", "READ_ONLY_PLAN"), encoding="utf-8")
    (orch / "docs/missions/050_write_sample.md").write_text(_om_content("docs/missions/050_write_sample.md", "050", "WRITE_COMMIT"), encoding="utf-8")
    (repo / ".gitignore").write_text("data/\n", encoding="utf-8")
    for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@e.com"], ["git", "config", "user.name", "T"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "init"]):
        subprocess.run(gcmd, cwd=str(repo), check=True)
    return repo, orch


def test_om_targets_validation_and_command_propagation(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies resolve_om_targets bounds 001..049 and target/om_targets propagation."""
    repo, orch = _setup_git_orchestrator_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    resolved = tool.resolve_om_targets("001, 5", target_root=orch)
    assert [(m[0], m[1]) for m in resolved] == [("001", "read_high_audit"), ("005", "plan_high_sync")]
    for bad_omt in ("000", "050", "abc", "001,001", "009"):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            tool.resolve_om_targets(bad_omt, target_root=orch)
    cmd = tool.build_batch_plan_command("050", "gemini-4-neon-high", "gemini-4-neon-medium", target="orchestrator", om_targets=["001", "005"])
    assert 'target="orchestrator"' in cmd and 'om_targets="001,005"' in cmd
    bdir = repo / "data/batches/b0001-lot1.0__orchestrator__20261223_190000"
    bdir.mkdir(parents=True)
    ctx_p = tool.write_lot_context_md(bdir, {"batch_id": bdir.name, "build_id": "b0001-lot1.0", "lot": 1, "lot_minor": 0, "target": "orchestrator", "target_root_rel": "orchestrator", "om_targets": ["001", "005"], "missions": []})
    ctx_txt = ctx_p.read_text(encoding="utf-8")
    assert "**target**: `orchestrator`" in ctx_txt and "**om_targets**: `001,005`" in ctx_txt
    replay = tool.format_batch_replay_command({"batch_id": bdir.name, "launch_command": cmd})
    assert 'target="orchestrator"' in replay and 'om_targets="001,005"' in replay


def test_materialize_om_targets_6of6_kv_invariance_and_env_purge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] [ORCH-AGY-01] Verifies Option-1 materialization, 6/6 KV-cache pfx_hash invariance, and env purge."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    monkeypatch.delenv("BATCH_RESUME", raising=False)
    repo, orch = _setup_git_orchestrator_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    bdir = tool.plan_batch("050", target="orchestrator", om_targets="001,005", materialize=True, auto_start=False)
    assert re.match(r"^b\d{4}-lot1\.0__orchestrator__\d{8}_\d{6}$", bdir.name)
    draft_txt = (bdir / "01__050_write_sample/draft.md").read_text(encoding="utf-8")
    assert OM_TARGETS_START_MARKER in draft_txt and OM_TARGETS_END_MARKER in draft_txt
    assert "001_read_high_audit.md" in draft_txt and "005_plan_high_sync.md" in draft_txt
    script_txt = (bdir / "run_batch.sh").read_text(encoding="utf-8")
    unset_line = next(ln for ln in script_txt.splitlines() if ln.startswith("unset "))
    assert "target" in unset_line.split() and "om_targets" in unset_line.split() and {"target", "om_targets"}.issubset(_STRIP_MAKE_ENV_KEYS)
    om_block = f"\n\n{OM_TARGETS_START_MARKER}\n- `001`\n{OM_TARGETS_END_MARKER}\n"
    for mode_lbl in ("READ_ONLY", "READ_ONLY_PLAN", "WRITE_COMMIT"):
        d_plain, d_omt = tmp_path / f"draft_{mode_lbl}_plain.md", tmp_path / f"draft_{mode_lbl}_omt.md"
        base_md = _om_content("docs/missions/050_sample.md", "050", mode_lbl)
        d_plain.write_text(base_md, encoding="utf-8")
        d_omt.write_text(base_md + om_block, encoding="utf-8")
        for phase in ("inv", "run"):
            kw: Dict[str, Any] = dict(prompts_dir=orch / "docs/prompts", prompt_file_rel=f"data/batches/{bdir.name}/01__050_sample/prompt_initio.txt", report_file_rel=f"data/batches/{bdir.name}/01__050_sample/final_report.md", build_id="b0001-lot1.0", root_dir=repo, contract_path=orch / "config/agent_harness_contract.yaml")
            p_plain = AgyPromptContractMixin.build_consolidated_prompt(phase, "ssot", "sample", f"data/batches/{bdir.name}/01__050_sample/{phase}_thinking.log", draft_file=d_plain, **kw)
            p_omt = AgyPromptContractMixin.build_consolidated_prompt(phase, "ssot", "sample", f"data/batches/{bdir.name}/01__050_sample/{phase}_thinking.log", draft_file=d_omt, **kw)
            h_plain, r_plain = BatchKvTelemetryMixin.compute_prefix_fingerprint(p_plain)
            h_omt, _ = BatchKvTelemetryMixin.compute_prefix_fingerprint(p_omt)
            assert h_plain == h_omt and r_plain > 0.0
            tpl_sfx = {"READ_ONLY": "read", "READ_ONLY_PLAN": "plan", "WRITE_COMMIT": "write"}[mode_lbl]
            assert BatchKvTelemetryMixin.compute_prefix_fingerprint((orch / f"docs/prompts/{phase}_{tpl_sfx}.txt").read_text(encoding="utf-8"))[1] > 85.0


def test_5a_head_before_guards_option1_commit_and_worker_sha_reconciliation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies run_batch.sh 5A HEAD_BEFORE guards, Option-1 commit format, and worker SHA reconciliation."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    monkeypatch.delenv("GEO_ETL_BUILD_ID", raising=False)
    repo, orch = _setup_git_orchestrator_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    bdir = tool.plan_batch("050", target="orchestrator", materialize=True, auto_start=False)
    script_txt = (bdir / "run_batch.sh").read_text(encoding="utf-8")
    assert "HEAD_BEFORE=$(git rev-parse HEAD" in script_txt and "HEAD_AFTER=$(git rev-parse HEAD" in script_txt
    assert '"${HEAD_AFTER}" != "${HEAD_BEFORE}"' in script_txt
    assert 'check-scope --target "${TARGET_NAME}" --from-head "${HEAD_BEFORE}"' in script_txt
    assert 'format-commit --batch-dir "${BATCH_DIR}" --slug "${SLUG}" --target "${TARGET_NAME}"' in script_txt
    assert tool.format_lot_commit_message(bdir, "write_sample", target="orchestrator") == "b0001-lot1.0: [orchestrator] write_sample"
    stub_script = (
        f'#!/usr/bin/env bash\nset -euo pipefail\necho "changed" > "{orch.as_posix()}/committed_by_stub.txt"\n'
        'git add -A && git commit -q -m "b0001-lot1.0: [orchestrator] write_sample"\n'
        f'PYTHONPATH="{ORCH_ROOT.as_posix()}" python3 "{ORCH_ROOT.as_posix()}/tools/batch_scheduler.py" '
        f'--repo-root "{repo.as_posix()}" --orchestrator-root "{orch.as_posix()}" update-state --batch-dir "{bdir.as_posix()}" --seq 01 --status DONE --exit-code 0 --commit-sha ""\n'
    )
    (bdir / "run_batch.sh").write_text(stub_script, encoding="utf-8")
    os.chmod(bdir / "run_batch.sh", 0o755)
    assert tool.run_worker_loop() == 0
    real_short_sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(repo), capture_output=True, text=True, check=True).stdout.strip()
    s_rows, q_rows = pq.read_table(bdir / "batch_state.parquet").to_pylist(), tool.read_queue_rows()
    assert s_rows[0]["commit_sha"] == real_short_sha and q_rows[0]["status"] == "DONE" and q_rows[0]["commit_sha"] == real_short_sha


def test_run_batch_script_orch_py_isolation_and_bash_syntax(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies orch_py() python3 -P isolation, zero invalid env orch_py calls, and bash -n syntax."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    repo, orch = _setup_git_orchestrator_repo(tmp_path)
    bdir = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo).plan_batch("050", target="orchestrator", materialize=True, auto_start=False)
    script_path = bdir / "run_batch.sh"
    script_txt = script_path.read_text(encoding="utf-8")
    orch_defs = [ln for ln in script_txt.splitlines() if re.match(r"^\s*orch_py\s*\(\s*\)", ln)]
    assert len(orch_defs) == 1 and "python3 -P" in orch_defs[0] and "env -u MAKEFLAGS -u MFLAGS" in orch_defs[0]
    assert re.search(r"\benv\b[^\n;|&]*\borch_py\b", script_txt) is None
    res = subprocess.run(["bash", "-n", str(script_path)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


def test_resolve_om_type_jit_queued_multitarget_and_anti_contamination(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies resolve_om_type & render_batch_status on JIT QUEUED lots across 3 targets without cross-target leaks."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    brain = tmp_path / "isolated_brain"
    brain.mkdir()
    monkeypatch.setenv("AGY_BRAIN_DIR", brain.as_posix())
    repo, orch = _setup_git_orchestrator_repo(tmp_path)
    geo_m, isf_m = repo / "docs/missions", repo / "modules/isfyou-builder/docs/missions"
    geo_m.mkdir(parents=True)
    isf_m.mkdir(parents=True)
    (isf_m / "086_plan_portal.md").write_text(_om_content("modules/isfyou-builder/docs/missions/086_plan_portal.md", "086", "READ_ONLY_PLAN"), encoding="utf-8")
    (geo_m / "086_write_etl.md").write_text(_om_content("docs/missions/086_write_etl.md", "086", "WRITE_COMMIT"), encoding="utf-8")
    (geo_m / "087_read_etl_only.md").write_text(_om_content("docs/missions/087_read_etl_only.md", "087", "READ_ONLY"), encoding="utf-8")
    (orch / "docs/missions/088_read_orch.md").write_text(_om_content("orchestrator/docs/missions/088_read_orch.md", "088", "READ_ONLY"), encoding="utf-8")
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    b_root = repo / "data/batches"
    # 1) Priority enqueued_paths resolution across 3 targets (om-plan, om-read, om-write)
    r_isf_ep: Dict[str, Any] = {"batch_id": "b0001-lot1.0__isfyou-builder__20261225_170000", "mission_ids": "086", "enqueued_paths": "modules/isfyou-builder/docs/missions/086_plan_portal.md", "materialized": False}
    r_orch_ep: Dict[str, Any] = {"batch_id": "b0002-lot2.0__orchestrator__20261225_170100", "mission_ids": "088", "enqueued_paths": "orchestrator/docs/missions/088_read_orch.md", "materialized": False}
    r_geo_ep: Dict[str, Any] = {"batch_id": "b0003-lot3.0__geo-etl__20261225_170200", "mission_ids": "086", "enqueued_paths": "docs/missions/086_write_etl.md", "materialized": False}
    r_only_ep: Dict[str, Any] = {"batch_id": "b0004-lot4.0__isfyou-builder__20261225_170300", "mission_ids": "", "enqueued_paths": "modules/isfyou-builder/docs/missions/086_plan_portal.md", "materialized": False}
    assert tool.resolve_om_type(b_root / r_isf_ep["batch_id"], row=r_isf_ep) == "om-plan"
    assert tool.resolve_om_type(b_root / r_orch_ep["batch_id"], row=r_orch_ep) == "om-read"
    assert tool.resolve_om_type(b_root / r_geo_ep["batch_id"], row=r_geo_ep) == "om-write"
    assert tool.resolve_om_type(b_root / r_only_ep["batch_id"], row=r_only_ep) == "om-plan"
    # 2) Fallback via infer_batch_target + resolve_target_spec with homonymous ID 086 (isfyou-builder=plan vs geo-etl=write)
    r_isf_fb: Dict[str, Any] = {"batch_id": "b0005-lot5.0__isfyou-builder__20261225_170400", "mission_ids": "086", "enqueued_paths": "", "materialized": False}
    r_geo_fb: Dict[str, Any] = {"batch_id": "b0006-lot6.0__geo-etl__20261225_170500", "mission_ids": "086", "enqueued_paths": "", "materialized": False}
    r_orch_fb: Dict[str, Any] = {"batch_id": "b0007-lot7.0__orchestrator__20261225_170600", "mission_ids": "088", "enqueued_paths": "", "materialized": False}
    assert tool.resolve_om_type(b_root / r_isf_fb["batch_id"], row=r_isf_fb) == "om-plan"
    assert tool.resolve_om_type(b_root / r_geo_fb["batch_id"], row=r_geo_fb) == "om-write"
    assert tool.resolve_om_type(b_root / r_orch_fb["batch_id"], row=r_orch_fb) == "om-read"
    # 3) Negative anti-cross-contamination: ID 087 exists ONLY in geo-etl (READ_ONLY), absent in isfyou-builder -> must NOT leak to om-read
    r_isf_neg: Dict[str, Any] = {"batch_id": "b0008-lot8.0__isfyou-builder__20261225_170700", "mission_ids": "087", "enqueued_paths": "", "materialized": False}
    assert tool.resolve_om_type(b_root / r_isf_neg["batch_id"], row=r_isf_neg) == "om-write"
    # 4) Verify render_batch_status() displays exact TYPE for non-materialized JIT QUEUED lots across all 3 targets
    base = {"status": "QUEUED", "missions_count": 1, "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "queued_at": "2026-12-25 17:00:00", "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "", "launch_command": "", "spawn_depth": 0, "fail_fast_lot": True, "parent_batch_id": "", "lot_minor": 0, "parent_lot": 0, "commit_sha": "", "enqueued_sha256": "", "materialized": False, "parent_report": "", "parent_seq": ""}
    q_rows = [
        {**base, **r_isf_ep, "lot": 1, "queue_rank": 100.0, "build_id": "b0001-lot1.0"},
        {**base, **r_orch_ep, "lot": 2, "queue_rank": 200.0, "build_id": "b0002-lot2.0"},
        {**base, **r_geo_ep, "lot": 3, "queue_rank": 300.0, "build_id": "b0003-lot3.0"},
        {**base, **r_isf_neg, "lot": 8, "queue_rank": 400.0, "build_id": "b0008-lot8.0"},
    ]
    tool.write_queue_parquet_atomic(q_rows)
    status_out = tool.render_batch_status()
    for row_chk, exp_t in ((r_isf_ep, "om-plan"), (r_orch_ep, "om-read"), (r_geo_ep, "om-write"), (r_isf_neg, "om-write")):
        assert re.search(rf"{re.escape(str(row_chk['batch_id']))}\s+\|\s+{re.escape(exp_t)}\s+\|", status_out)
