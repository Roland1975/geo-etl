# tests/test_ORCH_BATCH_01_om_manager_and_scope.py
"""[ORCH-BATCH-01] Hermetic tests for OmManagerTool, OmLinterMixin, BatchTargetScopeMixin, and 5A check-scope."""

import json, os, shutil, subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
import pyarrow as pa
import pyarrow.parquet as pq
import pytest, yaml

from tools.base_tool import resolve_orchestrator_root
from tools.batch_runs_script_renderer import write_run_batch_script
from tools.batch_scheduler import BatchSchedulerTool, main as batch_main
from tools.mixins.batch_scheduler import BATCH_QUEUE_SCHEMA, BatchTargetScopeMixin
from tools.om_manager import OmManagerTool

ORCH_ROOT: Path = resolve_orchestrator_root()


def _valid_om_text(
    rel_path: str, om_id: str = "050", mode: str = "WRITE_COMMIT", mutations: str = "ALLOWED", tpl: str = "om_write",
    reports_body: str = "- N/A", validation_body: str = "- `make check-q` (`<new_run_id>` ok)", extra_body: str = "- Check target scope.",
) -> str:
    return (
        f"# {rel_path}\n# Mission {om_id} [{mode}] — Sample Title\n"
        f"<!-- MODE: {mode} | MUTATIONS: {mutations} | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: {tpl} -->\n\n"
        "## Contexte\n- **Date** : 2026-12-23 | **Branche** : `main` | **HEAD** : `abc1234`\n\n"
        f"## Faits & Mesures\n- Baseline verified.\n\n## Rapports Sources\n{reports_body}\n\n"
        f"## Objectif & Invariants\n{extra_body}\n\n## Pistes d'Exploration\n- `tools/om_manager.py`\n\n"
        f"## Validation\n{validation_body}\n"
    )


def _write_queue_parquet(batches_dir: Path, rows: List[Dict[str, Any]]) -> None:
    batches_dir.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=BATCH_QUEUE_SCHEMA), batches_dir / "batch_queue.parquet")


def _queue_row(batch_id: str, lot: int, status: str, mission_ids: str = "050", enqueued_paths: str = "") -> Dict[str, Any]:
    return {
        "batch_id": batch_id, "lot": lot, "status": status, "missions_count": 1, "mission_ids": mission_ids,
        "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "queued_at": "2026-12-23 19:00:00",
        "started_at": "", "ended_at": "", "duration_s": 0.0, "pid": 0, "exit_code": 0, "error_reason": "",
        "batch_path": f"data/batches/{batch_id}", "launch_command": "", "spawn_depth": 0, "fail_fast_lot": True,
        "parent_batch_id": "", "lot_minor": 0, "parent_lot": 0, "queue_rank": 100.0, "commit_sha": "",
        "build_id": f"b0001-lot{lot}.0", "enqueued_paths": enqueued_paths, "enqueued_sha256": "",
        "materialized": False, "parent_report": "", "parent_seq": "",
    }


def _init_git_repo(repo: Path) -> str:
    (repo / "README.md").write_text("root\n", encoding="utf-8")
    (repo / "orchestrator/config/ini").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ORCH_ROOT / "config/agent_harness_contract.yaml", repo / "orchestrator/config/agent_harness_contract.yaml")
    shutil.copy2(ORCH_ROOT / "config/ini/orchestrator.ini", repo / "orchestrator/config/ini/orchestrator.ini")
    for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@e.com"], ["git", "config", "user.name", "T"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "init"]):
        subprocess.run(gcmd, cwd=str(repo), check=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo), capture_output=True, text=True, check=True).stdout.strip()


def test_om_manager_scaffold_from_lot_and_batches_base_precedence(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies ID allocation >=050, dryrun/write assembly, dual from_lot, and repo_root batches_base precedence."""
    repo, orch = tmp_path / "repo", tmp_path / "repo/orchestrator"
    (orch / "config").mkdir(parents=True); (orch / "docs/missions/_archive").mkdir(parents=True)
    shutil.copy2(ORCH_ROOT / "config/agent_harness_contract.yaml", orch / "config/agent_harness_contract.yaml")
    shutil.copytree(ORCH_ROOT / "docs/prompts", orch / "docs/prompts")
    (orch / "docs/missions/_archive/051_archived_sample.md").write_text("# archived\n", encoding="utf-8")

    batches = repo / "data/batches"
    for rel_rep, body in (
        ("b0794-lot334.4__orchestrator__20261223_194048/01__084_sample/final_report.md", "# Option-1 report\n"),
        ("ISO_20261223_182804_lot333.0/01__080_legacy/final_report.md", "# Legacy report\n"),
    ):
        p = batches / rel_rep; p.parent.mkdir(parents=True); p.write_text(body, encoding="utf-8")
    _write_queue_parquet(batches, [_queue_row("b0795-lot335.0__orchestrator__20261223_200000", 335, "QUEUED", "052", "orchestrator/docs/missions/052_pending_demo.md")])

    # Anti-regression: parasite orchestrator/data/batches/batch_queue.lock MUST NOT shadow repo_root/data/batches
    parasite = orch / "data/batches/batch_queue.lock"; parasite.parent.mkdir(parents=True); parasite.write_text("", encoding="utf-8")

    tool = OmManagerTool(target="orchestrator", orchestrator_root=orch, repo_root=repo)
    assert tool.allocate_next_om_id() == "052"
    by_lot = {r["lot"]: r for r in tool.resolve_from_lot_reports("334.4,333.0,335.0")}
    assert by_lot["lot334.4"]["status"] == "DONE" and by_lot["lot333.0"]["status"] == "DONE"
    assert by_lot["lot335.0"]["status"] == "PENDING" and "01__052_pending_demo/final_report.md" in by_lot["lot335.0"]["report_path"]

    om_txt = _valid_om_text(
        "docs/missions/052_demo.md", om_id="052",
        reports_body=(
            "- `data/batches/b0794-lot334.4__orchestrator__20261223_194048/01__084_sample/final_report.md`\n"
            "- `data/batches/b0795-lot335.0__orchestrator__20261223_200000/01__052_pending_demo/final_report.md`"
        ),
    )
    assert tool.lint_mission_text("docs/missions/052_demo.md", om_txt) == []

    dry = tool.assemble_mission_markdown("read", "audit_check", from_lot="334.4", dryrun=True)
    assert dry["dryrun"] is True and dry["written"] is False and dry["id"] == "052"
    assert "MODE: READ_ONLY | MUTATIONS: FORBIDDEN" in dry["content"] and not (orch / dry["rel_path"]).exists()

    body_p = tmp_path / "body.md"
    body_p.write_text(
        "## Contexte\n- Context\n## Faits & Mesures\n- Fact\n## Rapports Sources\n- N/A\n"
        "## Objectif & Invariants\n- Obj\n## Pistes d'Exploration\n- `tools/om_manager.py`\n## Validation\n- `make check-q`\n",
        encoding="utf-8",
    )
    written_plan = tool.assemble_mission_markdown("plan", "plan_axis", body_path=body_p, from_lot="333.0", dryrun=False)
    assert written_plan["written"] is True and (orch / written_plan["rel_path"]).is_file() and "OM_TEMPLATE: om_plan" in written_plan["content"]
    written_write = tool.assemble_mission_markdown("write", "fix_axis", body_path=body_p, dryrun=False)
    assert written_write["id"] == "053" and "MODE: WRITE_COMMIT | MUTATIONS: ALLOWED" in written_write["content"]


def test_om_linter_headers_sections_placeholders_nano_and_reports(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies OmLinterMixin strict rules on headers, sections, placeholders, nano-sentinels, and reports."""
    repo = tmp_path / "repo"; (repo / "docs/missions").mkdir(parents=True)
    _write_queue_parquet(repo / "data/batches", [
        _queue_row("b0001-lot10.0__orchestrator__20261223_190000", 10, "QUEUED", "050", "docs/missions/050_ok.md"),
        _queue_row("b0002-lot11.0__orchestrator__20261223_190500", 11, "FAILED", "051", "docs/missions/051_fail.md"),
    ])
    linter, rel = OmManagerTool(root_dir=repo, orchestrator_root=ORCH_ROOT, repo_root=repo), "docs/missions/050_sample.md"
    assert linter.lint_mission_text(rel, _valid_om_text(rel)) == []

    bad_hdr = _valid_om_text("docs/missions/999_wrong.md", om_id="050", mode="READ_ONLY", mutations="ALLOWED", tpl="om_write")
    hdr_issues = " | ".join(linter.lint_mission_text(rel, bad_hdr))
    assert all(tok in hdr_issues for tok in ("invalid L1 fractal header", "inconsistent MUTATIONS", "inconsistent OM_TEMPLATE"))

    hdr_pfx = f"# {rel}\n# Mission 050 [WRITE_COMMIT] — Check\n<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n"
    bad_sec = hdr_pfx + "## Faits & Mesures\n\n## Contexte\n- ok\n## Contexte\n- dup\n## Rapports Sources\n- N/A\n## Objectif & Invariants\n- ok\n## Validation\n- `make check-q`\n"
    sec_issues = " | ".join(linter.lint_mission_text(rel, bad_sec))
    assert all(tok in sec_issues for tok in ("duplicate section", "missing required section", "empty section '## Faits & Mesures'"))

    out_of_order = hdr_pfx + "## Faits & Mesures\n- f\n## Contexte\n- c\n## Rapports Sources\n- N/A\n## Objectif & Invariants\n- o\n## Pistes d'Exploration\n- p\n## Validation\n- `make check-q`\n"
    assert any("out of order" in m for m in linter.lint_mission_text(rel, out_of_order))

    ok_vars = _valid_om_text(rel, extra_body="- Sync `{release_id}`, `<release_id>`, `<build_id>`, `<new_run_id>`, `<RUN_ID>`.")
    assert linter.lint_mission_text(rel, ok_vars) == []

    bad_ph = _valid_om_text(rel, extra_body="- TODO à compléter <Titre> <id> <path/to/file> <bad placeholder>\n...", validation_body="- `make iso-activate toi=uccle_churchill` `<new_run_id>`")
    ph_issues = " | ".join(linter.lint_mission_text(rel, bad_ph))
    for tok in ("L16: unresolved placeholder keyword", "TODO", "à compléter", "L17: unresolved ellipsis", "<Titre>", "<id>", "<path/to/file>", "<bad placeholder>", "L23: excluded nano-sentinel", "uccle_churchill"):
        assert tok in ph_issues, f"Missing expected lint token '{tok}' in: {ph_issues}"
    assert "<new_run_id>" not in ph_issues

    # Multi-block policy: isfyou-builder rejects git & ETL, orchestrator rejects ETL (allows git)
    mb_repo, mb_orch, mb_bld = tmp_path / "mb", tmp_path / "mb/orchestrator", tmp_path / "mb/modules/isfyou-builder"
    for d in (mb_orch / "config", mb_orch / "docs/missions", mb_bld / "docs/prompts", mb_bld / "docs/missions"):
        d.mkdir(parents=True)
    shutil.copy2(ORCH_ROOT / "config/agent_harness_contract.yaml", mb_orch / "config/agent_harness_contract.yaml")
    shutil.copytree(ORCH_ROOT / "docs/prompts", mb_orch / "docs/prompts")
    (mb_bld / "docs/prompts/om_write.txt").write_text((ORCH_ROOT / "docs/prompts/om_write.txt").read_text(encoding="utf-8").replace("`0` accès/mutation AWS", "`0` commande `git`, `0` accès AWS"), encoding="utf-8")
    bld_linter = OmManagerTool(target="isfyou-builder", orchestrator_root=mb_orch, repo_root=mb_repo)
    bld_issues = " | ".join(bld_linter.lint_mission_text(rel, _valid_om_text(rel, validation_body="- `git status --short` && `make etl`")))
    assert "forbidden git command" in bld_issues and "forbidden ETL command 'make etl'" in bld_issues
    orch_linter = OmManagerTool(target="orchestrator", orchestrator_root=mb_orch, repo_root=mb_repo)
    assert orch_linter.lint_mission_text(rel, _valid_om_text(rel, validation_body="- `git -C /app status -sb` && `make check-q`")) == []
    assert any("forbidden ETL command 'make etl'" in m for m in orch_linter.lint_mission_text(rel, _valid_om_text(rel, validation_body="- `make etl`")))

    # JIT 0XX ID fallback: unique rename OK, duplicate & dir drift Fail-Fast
    sched = BatchSchedulerTool(orchestrator_root=mb_orch, repo_root=mb_repo)
    (mb_orch / "docs/missions/050_new_slug.md").write_text(_valid_om_text("docs/missions/050_new_slug.md", om_id="050"), encoding="utf-8")
    row_jit = {**_queue_row("b0003-lot12.0__orchestrator__20261223_191000", 12, "QUEUED", "050", "orchestrator/docs/missions/050_old_slug.md"), "launch_command": 'target="orchestrator"'}
    assert sched.validate_and_resolve_dequeue_missions(row_jit)[0][2] == "new_slug"
    with pytest.raises(ValueError, match="mission_path_drift_at_dequeue"):
        sched.validate_and_resolve_dequeue_missions({**row_jit, "enqueued_paths": "docs/missions/050_old_slug.md"})
    (mb_orch / "docs/missions/050_dup_slug.md").write_text(_valid_om_text("docs/missions/050_dup_slug.md", om_id="050"), encoding="utf-8")
    with pytest.raises(ValueError, match="mission_path_drift_at_dequeue"):
        sched.validate_and_resolve_dequeue_missions(row_jit)

    # Source reports: QUEUED pending allowed, FAILED/missing rejected
    rep_pending = _valid_om_text(rel, reports_body="- `data/batches/b0001-lot10.0__orchestrator__20261223_190000/01__050_ok/final_report.md`")
    assert linter.lint_mission_text(rel, rep_pending) == []
    rep_missing = _valid_om_text(rel, reports_body="- `data/batches/b0002-lot11.0__orchestrator__20261223_190500/01__051_fail/final_report.md`")
    assert any("missing source report" in m and "FAILED" in m for m in linter.lint_mission_text(rel, rep_missing))


def test_target_scope_validation_and_5a_check_scope_confinement(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies workspace_targets schema, path rules, and 5A check-scope dirty + committed confinement."""
    catalog = BatchTargetScopeMixin.load_workspace_targets(ORCH_ROOT.parent, orchestrator_root=ORCH_ROOT)
    assert set(catalog["targets"].keys()) == {"geo-etl", "isfyou-builder", "orchestrator"}
    assert catalog["batch_dir_prefixes"] == ["ISO", "INFRA", "OVERTURE", "EXP"]
    assert all(len({k for k in t_entry if k != "replay_policy"}) == 14 for t_entry in catalog["targets"].values())

    raw_contract = yaml.safe_load((ORCH_ROOT / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
    for mut_name, mut_fn in (
        ("missing_key", lambda d: d["workspace_targets"]["targets"]["orchestrator"].pop("qa_command")),
        ("traversal", lambda d: d["workspace_targets"]["targets"]["orchestrator"].__setitem__("root_rel", "../escape")),
        ("bad_regex", lambda d: d["workspace_targets"]["targets"]["geo-etl"]["replay_policy"]["dags"]["exports"].__setitem__("path_regex", "[unclosed")),
    ):
        bad_doc = yaml.safe_load(yaml.safe_dump(raw_contract)); mut_fn(bad_doc)
        bad_p = tmp_path / f"bad_{mut_name}.yaml"; bad_p.write_text(yaml.safe_dump(bad_doc), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            BatchTargetScopeMixin.load_workspace_targets(tmp_path, contract_path=bad_p)

    spec_geo = BatchTargetScopeMixin.resolve_target_spec(ORCH_ROOT.parent, target_ref="geo-etl", orchestrator_root=ORCH_ROOT)
    spec_orch = BatchTargetScopeMixin.resolve_target_spec(ORCH_ROOT.parent, target_ref="orchestrator", orchestrator_root=ORCH_ROOT)
    assert spec_geo["supports_etl_replay"] is True and spec_orch["supports_etl_replay"] is False
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        BatchTargetScopeMixin.resolve_target_spec(ORCH_ROOT.parent, target_ref="unknown-target", orchestrator_root=ORCH_ROOT)

    assert BatchTargetScopeMixin.validate_target_file_paths(spec_orch, ["orchestrator/tools/a.py"]) == ["orchestrator/tools/a.py"]
    for spec_obj, bad_paths in ((spec_orch, ("tools/a.py", "/etc/passwd", "orchestrator/../escape.py")), (spec_geo, ("orchestrator/tools/a.py", "modules/isfyou-builder/app.py"))):
        for bad_p_str in bad_paths:
            with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
                BatchTargetScopeMixin.validate_target_file_paths(spec_obj, [bad_p_str])

    repo = tmp_path / "git_repo"; repo.mkdir(); head_before = _init_git_repo(repo); orch_repo = repo / "orchestrator"
    t_orch = BatchTargetScopeMixin.resolve_target_spec(repo, target_ref="orchestrator", orchestrator_root=orch_repo)
    check_argv = ["--repo-root", str(repo), "--orchestrator-root", str(orch_repo), "check-scope", "--target", "orchestrator", "--from-head", head_before]

    (orch_repo / "ok.txt").write_text("in scope\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True); subprocess.run(["git", "commit", "-q", "-m", "in scope"], cwd=str(repo), check=True)
    assert BatchTargetScopeMixin.assert_git_scope_confinement(repo, t_orch, from_head=head_before) == ["orchestrator/ok.txt"]
    assert batch_main(check_argv) == 0

    (repo / "outside_dirty.txt").write_text("bad\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        BatchTargetScopeMixin.assert_git_scope_confinement(repo, t_orch, from_head=head_before)

    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True); subprocess.run(["git", "commit", "-q", "-m", "out of scope"], cwd=str(repo), check=True)
    for fn in (lambda: BatchTargetScopeMixin.assert_git_scope_confinement(repo, t_orch, from_head=head_before), lambda: batch_main(check_argv)):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            fn()


def test_worker_and_run_batch_script_aws_and_python_p_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies python3 -P & AWS isolation in spawn_detached_worker, run_worker_loop, and run_batch.sh."""
    expected_aws = {"AWS_SHARED_CREDENTIALS_FILE": "/dev/null", "AWS_CONFIG_FILE": "/dev/null", "AWS_EC2_METADATA_DISABLED": "true"}
    for k, v in (("AWS_ACCESS_KEY_ID", "AKIA" + "1111222233334444"), ("aws_secret_access_key", "SyntheticSec"), ("Aws_Session_Token", "SyntheticTok"), ("MAKEFLAGS", "-j4")):
        monkeypatch.setenv(k, v)
    repo = tmp_path / "iso_repo"; repo.mkdir(); (repo / ".gitignore").write_text("data/\n", encoding="utf-8"); _init_git_repo(repo); orch = repo / "orchestrator"
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    popen_calls: List[Dict[str, Any]] = []; real_popen = subprocess.Popen

    def _fake_popen(cmd: List[str], **kw: Any) -> Any:
        if not kw.get("start_new_session"): return real_popen(cmd, **kw)
        popen_calls.append({"cmd": cmd, "kw": kw})
        return SimpleNamespace(pid=4242, wait=lambda: 0, poll=lambda: 0)

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    assert tool.spawn_detached_worker() == 4242
    sp_cmd, sp_env = popen_calls[0]["cmd"], popen_calls[0]["kw"]["env"]
    assert sp_cmd[1] == "-P" and "MAKEFLAGS" not in sp_env and sp_env["PYTHONPATH"] == str(orch.resolve())
    assert {k: v for k, v in sp_env.items() if k.upper().startswith("AWS_")} == expected_aws and os.environ["AWS_ACCESS_KEY_ID"].startswith("AKIA") and os.environ["aws_secret_access_key"] == "SyntheticSec"
    bid = "b0001-lot1.0__orchestrator__20261225_235000"; bdir = repo / "data/batches" / bid; bdir.mkdir(parents=True)
    t_spec = BatchTargetScopeMixin.resolve_target_spec(repo, target_ref="orchestrator", orchestrator_root=orch)
    script_p = write_run_batch_script(bdir, clean_ver="ssot", build_id="b0001-lot1.0", orch_pos=orch.as_posix(), root_pos=repo.as_posix(), batch_pos=bdir.as_posix(), ssot_pos=(orch / "docs/ssot").as_posix(), t_spec=t_spec, t_pypath=orch.as_posix(), c_inv_m="gemini-4-neon-high", c_run_m="gemini-4-neon-high", def_inv_eff="high", def_run_eff="high", def_to="600", def_ito="120", queue=[("01", "050", "demo", bdir / "01__050_demo/draft.md")])
    _write_queue_parquet(repo / "data/batches", [{**_queue_row(bid, 1, "QUEUED", "050"), "materialized": True}])
    assert tool.run_worker_loop() == 0
    loop_env = popen_calls[1]["kw"]["env"]
    assert popen_calls[1]["cmd"][0] == "bash" and "MAKEFLAGS" not in loop_env and {k: v for k, v in loop_env.items() if k.upper().startswith("AWS_")} == expected_aws
    assert subprocess.run(["bash", "-n", str(script_p)], capture_output=True, text=True, check=False).returncode == 0
    hdr = "\n".join(script_p.read_text(encoding="utf-8").splitlines()[:6])
    probe = subprocess.run(["bash", "-c", hdr + '\npython3 -c "import json,os; print(json.dumps(dict(os.environ)))"'], env={**os.environ, "AWS_ACCESS_KEY_ID": "AKIA" + "9999888877776666", "aws_secret_access_key": "Leak1", "Aws_Session_Token": "Leak2"}, capture_output=True, text=True, check=True)
    assert {k: v for k, v in json.loads(probe.stdout).items() if k.upper().startswith("AWS_")} == expected_aws
