# tests/test_ORCH_BATCH_01_multiblock_lint_and_dequeue_diag.py
"""[ORCH-BATCH-01] [ORCH-AGY-01] Hermetic tests for multi-block om-lint, JIT 0XX fallback, and AGY dequeue diagnostics."""

from pathlib import Path
import shutil, subprocess
from types import SimpleNamespace
from typing import Any, Dict, List
import pytest, yaml

from tools.base_tool import resolve_orchestrator_root
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import DEQUEUE_DIAG_ACTIVE_ENV, DEQUEUE_ERROR_FILENAME, DEQUEUE_REPORT_FILENAME
from tools.mixins.om_manager import FORBIDDEN_PLACEHOLDER_KEYWORDS
from tools.mixins.om_manager.mixin_om_linter import _ALLOWED_CLI_ANGLES, _ANGLE_PLACEHOLDER_RE
from tools.om_manager import OmManagerTool

ORCH_ROOT: Path = resolve_orchestrator_root()


def _om_md(rel: str, om_id: str = "050", mode: str = "WRITE_COMMIT", extra: str = "- Keep target scope strict.", val: str = "- `make check-q`") -> str:
    mut = "ALLOWED" if mode == "WRITE_COMMIT" else "FORBIDDEN"
    tpl = {"WRITE_COMMIT": "om_write", "READ_ONLY_PLAN": "om_plan", "READ_ONLY": "om_read"}[mode]
    return (
        f"# {rel}\n# Mission {om_id} [{mode}] — Sample Mission\n"
        f"<!-- MODE: {mode} | MUTATIONS: {mut} | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: {tpl} -->\n\n"
        "## Contexte\n- Context\n\n## Faits & Mesures\n- Baseline\n\n## Rapports Sources\n- N/A\n\n"
        f"## Objectif & Invariants\n{extra}\n\n## Pistes d'Exploration\n- `tools/batch_scheduler.py`\n\n## Validation\n{val}\n"
    )


def _setup_multiblock_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo, orch = tmp_path / "repo", tmp_path / "repo/orchestrator"
    for d in (
        orch / "config/ini", orch / "docs/missions", orch / "docs/ssot", repo / "docs/prompts", repo / "docs/missions",
        repo / "modules/isfyou-builder/docs/prompts", repo / "modules/isfyou-builder/docs/missions",
        repo / "modules/demo/docs/prompts", repo / "modules/demo/docs/missions", repo / "modules/fallback_demo/docs/missions",
    ):
        d.mkdir(parents=True)
    shutil.copy2(ORCH_ROOT / "config/ini/orchestrator.ini", orch / "config/ini/orchestrator.ini")
    shutil.copy2(ORCH_ROOT / "meta_prompt.yaml", orch / "meta_prompt.yaml")
    shutil.copy2(ORCH_ROOT / "docs/ssot/prompt_initio.txt", orch / "docs/ssot/prompt_initio.txt")
    shutil.copytree(ORCH_ROOT / "docs/prompts", orch / "docs/prompts")

    base_om = (ORCH_ROOT / "docs/prompts/om_write.txt").read_text(encoding="utf-8")
    (repo / "docs/prompts/om_write.txt").write_text(base_om, encoding="utf-8")
    (repo / "modules/isfyou-builder/docs/prompts/om_write.txt").write_text(base_om.replace("`0` accès/mutation AWS", "`0` commande `git`, `0` accès AWS"), encoding="utf-8")
    (repo / "modules/demo/docs/prompts/om_write.txt").write_text(base_om.replace("## Pistes d'Exploration", "## Pistes Demo").replace("`0` accès/mutation AWS", "`0` commande `git`"), encoding="utf-8")

    contract: Dict[str, Any] = yaml.safe_load((ORCH_ROOT / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
    for name, rel_root in (("demo", "modules/demo"), ("fallback_demo", "modules/fallback_demo")):
        contract["workspace_targets"]["targets"][name] = {
            **contract["workspace_targets"]["targets"]["orchestrator"],
            "root_rel": rel_root, "missions_rel": f"{rel_root}/docs/missions",
            "allowed_git_prefixes": [f"{rel_root}/"], "pythonpath_rel": rel_root, "prompts_rel": f"{rel_root}/docs/prompts",
        }
    (orch / "config/agent_harness_contract.yaml").write_text(yaml.safe_dump(contract, sort_keys=False), encoding="utf-8")
    (orch / "docs/missions/001_read_generic.md").write_text(_om_md("docs/missions/001_read_generic.md", "001", "READ_ONLY"), encoding="utf-8")
    (orch / "docs/missions/050_sample.md").write_text(_om_md("docs/missions/050_sample.md", "050"), encoding="utf-8")
    (repo / ".gitignore").write_text("data/\ntmp/\n", encoding="utf-8")
    for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@e.com"], ["git", "config", "user.name", "T"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "init"]):
        subprocess.run(cmd, cwd=str(repo), check=True)
    return repo, orch


def test_double_notation_placeholders_and_multiblock_policy(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies dual {var}/<var> notation, Fail-Fast placeholder lines, and 5-block policy resolution."""
    repo, orch = _setup_multiblock_repo(tmp_path)
    rel = "docs/missions/050_sample.md"
    orch_linter = OmManagerTool(target="orchestrator", orchestrator_root=orch, repo_root=repo)

    assert _ANGLE_PLACEHOLDER_RE.search("<release_id>") is not None
    assert "<new_run_id>" in _ALLOWED_CLI_ANGLES and "<RUN_ID>" in _ALLOWED_CLI_ANGLES

    ok_md = _om_md(rel, extra="- Use `{release_id}`, `<release_id>`, `<build_id>`, `<target>`, `<slug>`, `<batch_id>`, `<new_run_id>`, `<RUN_ID>`.")
    assert orch_linter.lint_mission_text(rel, ok_md) == []

    kw_blob = " ".join(FORBIDDEN_PLACEHOLDER_KEYWORDS)
    bad_md = _om_md(rel, extra=f"- {kw_blob}\n...\n- <Titre> <Title> <id> <path/to/file> <bad space>\n- edit path/to/file directly")
    issues = " | ".join(orch_linter.lint_mission_text(rel, bad_md))
    for tok in ("L16:", "TODO", "TBD", "FIXME", "XXX", "à compléter", "a completer", "L17:", "L18:", "<Titre>", "<Title>", "<id>", "<path/to/file>", "<bad space>", "L19:", "path/to/file"):
        assert tok in issues, f"Missing expected token '{tok}' in: {issues}"

    geo_l = OmManagerTool(target="geo-etl", orchestrator_root=orch, repo_root=repo)
    bld_l = OmManagerTool(target="isfyou-builder", orchestrator_root=orch, repo_root=repo)
    demo_l = OmManagerTool(target="demo", orchestrator_root=orch, repo_root=repo)
    fb_l = OmManagerTool(target="fallback_demo", orchestrator_root=orch, repo_root=repo)

    assert geo_l.load_block_om_policy("om_write")["supports_etl_replay"] is True
    assert any("uccle_churchill" in i for i in geo_l.lint_mission_text(rel, _om_md(rel, val="- `make iso-activate toi=uccle_churchill`")))

    bld_pol = bld_l.load_block_om_policy("om_write")
    assert bld_pol["is_fallback"] is False and bld_pol["forbids_git"] is True and bld_pol["supports_etl_replay"] is False
    bld_err = " | ".join(bld_l.lint_mission_text(rel, _om_md(rel, val="- `git status --short` && `make etl`")))
    assert "forbidden git command" in bld_err and "forbidden ETL command" in bld_err

    assert orch_linter.lint_mission_text(rel, _om_md(rel, val="- `git -C /app status -sb` && `make check-q`")) == []
    assert any("forbidden ETL command" in i for i in orch_linter.lint_mission_text(rel, _om_md(rel, val="- `make exports`")))

    demo_pol = demo_l.load_block_om_policy("om_write")
    assert demo_pol["is_fallback"] is False and demo_pol["forbids_git"] is True and "Pistes Demo" in demo_pol["sections"]
    assert any("missing required section" in i and "Pistes Demo" in i for i in demo_l.lint_mission_text(rel, _om_md(rel)))

    fb_pol = fb_l.load_block_om_policy("om_write")
    assert fb_pol["is_fallback"] is True and fb_pol["template_path"] == orch / "docs/prompts/om_write.txt"


def test_jit_id_fallback_rename_duplicate_missing_and_dir_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """[ORCH-BATCH-01] Verifies JIT 0XX fallback on unique rename and Fail-Fast on duplicate, missing, or dir drift."""
    repo, orch = _setup_multiblock_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    (orch / "docs/missions/050_sample.md").unlink()
    (orch / "docs/missions/050_renamed_slug.md").write_text(_om_md("docs/missions/050_renamed_slug.md", "050"), encoding="utf-8")

    row = {
        "batch_id": "b0001-lot1.0__orchestrator__20261224_085500", "lot": 1, "lot_minor": 0, "mission_ids": "050",
        "enqueued_paths": "orchestrator/docs/missions/050_sample.md", "launch_command": 'target="orchestrator"',
    }
    assert tool.validate_and_resolve_dequeue_missions(row)[0][2] == "renamed_slug"
    assert "🔄 [JIT ID FALLBACK]" in capsys.readouterr().out

    with pytest.raises(ValueError, match="mission_path_drift_at_dequeue"):
        tool.validate_and_resolve_dequeue_missions({**row, "enqueued_paths": "docs/missions/050_sample.md"})

    (orch / "docs/missions/050_second_slug.md").write_text(_om_md("docs/missions/050_second_slug.md", "050"), encoding="utf-8")
    with pytest.raises(ValueError, match="mission_path_drift_at_dequeue"):
        tool.validate_and_resolve_dequeue_missions(row)

    (orch / "docs/missions/050_renamed_slug.md").unlink()
    (orch / "docs/missions/050_second_slug.md").unlink()
    with pytest.raises(FileNotFoundError, match="missing_mission_at_dequeue"):
        tool.validate_and_resolve_dequeue_missions(row)


def test_dequeue_agy_flags_aws_isolation_and_fallbacks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] [ORCH-AGY-01] Verifies agy 1.5.30 flag order, AWS isolation/redaction, and non-raising fallbacks."""
    repo, orch = _setup_multiblock_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAIOSFODNN7EXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "super_secret_token_value")
    monkeypatch.delenv(DEQUEUE_DIAG_ACTIVE_ENV, raising=False)

    captured: Dict[str, Any] = {}

    def _stub_ok(*, cmd: List[str], env: Dict[str, str], timeout_s: float, prompt: str) -> Any:
        captured.update({"cmd": cmd, "env": env, "timeout_s": timeout_s, "prompt": prompt})
        return SimpleNamespace(returncode=0, stdout="Fix line 16 AKIAIOSFODNN7EXAMPLE aws_secret_access_key=topsecret")

    bad_exc = ValueError("[ORCH-BATCH-01] om_lint_failed_at_dequeue: Fail-Fast pre-flight lint failed for 'docs/missions/050_sample.md': L16: unresolved placeholder keyword(s): ['TODO'] AKIAIOSFODNN7EXAMPLE")
    bid = "b0001-lot2.0__orchestrator__20261224_085600"
    row: Dict[str, Any] = {"batch_id": bid, "build_id": "b0001-lot2.0", "lot": 2, "lot_minor": 0, "run_model": "gemini-4-neon", "launch_command": 'target="orchestrator"'}
    res = tool.write_dequeue_failure_artifacts(bid, row, bad_exc, timeout_s=12.0, agy_runner=_stub_ok)

    cmd, env = captured["cmd"], captured["env"]
    assert cmd[1] == "--dangerously-skip-permissions" and "--model" in cmd and "--effort" in cmd
    assert cmd.index("--disable-slash-commands") < cmd.index("--print-timeout") < cmd.index("--print")
    assert cmd[cmd.index("--print-timeout") + 1] == "12s"
    assert "AWS_ACCESS_KEY_ID" not in env and "AWS_SECRET_ACCESS_KEY" not in env
    assert env["AWS_SHARED_CREDENTIALS_FILE"] == "/dev/null" and env["AWS_CONFIG_FILE"] == "/dev/null"
    assert env["AWS_EC2_METADATA_DISABLED"] == "true" and env[DEQUEUE_DIAG_ACTIVE_ENV] == "1"

    err_txt = res["dequeue_error_path"].read_text(encoding="utf-8")
    rep_txt = res["final_report_path"].read_text(encoding="utf-8")
    assert res["agy_status"] == "agy_ok" and rep_txt.startswith("<!-- REPORT_FILE -->\n")
    assert "AKIAIOSFODNN7EXAMPLE" not in err_txt and "topsecret" not in err_txt
    assert "[REDACTED_AWS_ACCESS_KEY_ID]" in err_txt and "[REDACTED_AWS_SECRET]" in rep_txt and "**line_no**: `16`" in err_txt

    diag = res["diag"]
    c_to, s_to = tool.generate_dequeue_agy_comment(diag, agy_runner=lambda **_: (_ for _ in ()).throw(subprocess.TimeoutExpired("agy", 5)))
    c_un, s_un = tool.generate_dequeue_agy_comment(diag, agy_runner=lambda **_: (_ for _ in ()).throw(FileNotFoundError("no agy")))
    c_er, s_er = tool.generate_dequeue_agy_comment(diag, agy_runner=lambda **_: SimpleNamespace(returncode=2, stdout=""))
    assert s_to == "fallback_timeout" and s_un == "fallback_unavailable" and s_er == "fallback_error"
    assert all("Deterministic fallback" in txt for txt in (c_to, c_un, c_er))
    monkeypatch.setenv(DEQUEUE_DIAG_ACTIVE_ENV, "1")
    assert tool.generate_dequeue_agy_comment(diag, agy_runner=_stub_ok)[1] == "fallback_recursion_guard"


def test_worker_jit_failures_resume_bootstrap_and_export_reports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies worker/materializer diag artifacts, no duplication, resume cleanup, bootstrap, and report export."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    repo, orch = _setup_multiblock_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    orig_run = subprocess.run

    def _safe_run(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(cmd, list) and cmd and "--print" in cmd and "--disable-slash-commands" in cmd:
            return SimpleNamespace(returncode=0, stdout="AGY stub: fix the offending line and run make batch-resume.", stderr="")
        return orig_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _safe_run)

    bdir = tool.plan_batch("050", target="orchestrator", materialize=False, auto_start=False)
    om_path = orch / "docs/missions/050_sample.md"
    om_path.write_text(_om_md("docs/missions/050_sample.md", "050", extra="- TODO broken line"), encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "break om"], cwd=str(repo), check=True)

    diag_calls: List[str] = []
    orig_write = tool.write_dequeue_failure_artifacts

    def _spy_write(bid: str, *a: Any, **kw: Any) -> Dict[str, Any]:
        diag_calls.append(bid)
        return orig_write(bid, *a, **kw)

    monkeypatch.setattr(tool, "write_dequeue_failure_artifacts", _spy_write)

    assert tool.run_worker_loop() == 1 and diag_calls == [bdir.name]
    assert (bdir / DEQUEUE_ERROR_FILENAME).is_file() and (bdir / DEQUEUE_REPORT_FILENAME).is_file()
    assert not (bdir / "batch_plan.yaml").exists() and not (bdir / "batch_state.parquet").exists() and not (bdir / "run_batch.sh").exists()
    err_body = (bdir / DEQUEUE_ERROR_FILENAME).read_text(encoding="utf-8")
    assert "om_lint_failed_at_dequeue" in err_body and "TODO broken line" in err_body and "AGY stub:" in err_body

    q_row = tool.read_queue_rows()[0]
    assert q_row["status"] == "FAILED" and q_row["materialized"] is False and q_row["error_reason"] == "om_lint_failed_at_dequeue"

    boot_map = {r["batch_id"]: r for r in tool.bootstrap_queue_from_batches()}
    assert boot_map[bdir.name]["status"] == "FAILED" and boot_map[bdir.name]["exit_code"] == 1
    assert boot_map[bdir.name]["error_reason"] == "om_lint_failed_at_dequeue" and boot_map[bdir.name]["materialized"] is False

    exp1 = tool.export_batch_reports(lot_query=bdir.name)
    assert exp1["reports_found"] == 1 and exp1["reports_missing"] == 0 and "AGY stub:" in exp1["output_file"].read_text(encoding="utf-8")
    (bdir / DEQUEUE_REPORT_FILENAME).unlink()
    exp2 = tool.export_batch_reports(lot_query=bdir.name)
    assert exp2["reports_found"] == 1 and exp2["reports_missing"] == 0 and "om_lint_failed_at_dequeue" in exp2["output_file"].read_text(encoding="utf-8")

    bad_t_row = {**q_row, "batch_id": "b0002-lot2.0__ghost__20261224_085700", "lot": 2, "launch_command": 'target="ghost"'}
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        tool.materialize_batch(bad_t_row, update_queue=False)
    assert "target_resolution_failed_at_dequeue" in (repo / "data/batches" / bad_t_row["batch_id"] / DEQUEUE_ERROR_FILENAME).read_text(encoding="utf-8")

    bad_omt_row = {**q_row, "batch_id": "b0003-lot3.0__orchestrator__20261224_085800", "lot": 3, "launch_command": 'target="orchestrator" om_targets="099"'}
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        tool.materialize_batch(bad_omt_row, update_queue=False)
    assert "om_targets_failed_at_dequeue" in (repo / "data/batches" / bad_omt_row["batch_id"] / DEQUEUE_ERROR_FILENAME).read_text(encoding="utf-8")

    om_path.write_text(_om_md("docs/missions/050_sample.md", "050"), encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "fix om"], cwd=str(repo), check=True)
    tool.materialize_batch(q_row, live_build_id="b0001-lot1.0", update_queue=True)
    assert not (bdir / DEQUEUE_ERROR_FILENAME).exists() and not (bdir / DEQUEUE_REPORT_FILENAME).exists()
    assert (bdir / "run_batch.sh").is_file() and tool.read_queue_rows()[0]["materialized"] is True

    bdir_dirty = tool.plan_batch("050", target="orchestrator", materialize=False, auto_start=False)
    (orch / "dirty_untracked.txt").write_text("dirty\n", encoding="utf-8")
    assert tool.run_worker_loop() == 1
    assert "preflight_failed_at_dequeue" in (bdir_dirty / DEQUEUE_ERROR_FILENAME).read_text(encoding="utf-8")
    assert next(r for r in tool.read_queue_rows() if r["batch_id"] == bdir_dirty.name)["error_reason"] == "git_dirty"
