# tests/test_ORCH_BATCH_01_om_manager_and_scope.py
"""[ORCH-BATCH-01] Hermetic tests for OmManagerTool, OmLinterMixin, BatchTargetScopeMixin, and 5A check-scope."""

from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from tools.base_tool import resolve_orchestrator_root
from tools.batch_scheduler import BatchSchedulerTool, main as batch_main
from tools.mixins.batch_scheduler import BATCH_QUEUE_SCHEMA, BatchTargetScopeMixin
from tools.om_manager import OmManagerTool

ORCH_ROOT: Path = resolve_orchestrator_root()


def _valid_om_text(
    rel_path: str,
    om_id: str = "050",
    mode: str = "WRITE_COMMIT",
    mutations: str = "ALLOWED",
    tpl: str = "om_write",
    reports_body: str = "- N/A",
    validation_body: str = "- `make check-q` (`<new_run_id>` ok)",
    extra_body: str = "- Check target scope.",
) -> str:
    return (
        f"# {rel_path}\n"
        f"# Mission {om_id} [{mode}] — Sample Title\n"
        f"<!-- MODE: {mode} | MUTATIONS: {mutations} | DELIVERABLE: final_report.md -->\n"
        f"<!-- OM_TEMPLATE: {tpl} -->\n\n"
        "## Contexte\n- **Date** : 2026-12-23 | **Branche** : `main` | **HEAD** : `abc1234`\n\n"
        "## Faits & Mesures\n- Baseline verified.\n\n"
        f"## Rapports Sources\n{reports_body}\n\n"
        f"## Objectif & Invariants\n{extra_body}\n\n"
        "## Pistes d'Exploration\n- `tools/om_manager.py`\n\n"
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
    opt1_rep = batches / "b0794-lot334.4__orchestrator__20261223_194048/01__084_sample/final_report.md"
    opt1_rep.parent.mkdir(parents=True); opt1_rep.write_text("# Option-1 report\n", encoding="utf-8")
    leg_rep = batches / "ISO_20261223_182804_lot333.0/01__080_legacy/final_report.md"
    leg_rep.parent.mkdir(parents=True); leg_rep.write_text("# Legacy report\n", encoding="utf-8")
    _write_queue_parquet(batches, [_queue_row("b0795-lot335.0__orchestrator__20261223_200000", 335, "QUEUED", "052", "orchestrator/docs/missions/052_pending_demo.md")])

    # Anti-regression: parasite orchestrator/data/batches/batch_queue.lock MUST NOT shadow repo_root/data/batches
    parasite = orch / "data/batches/batch_queue.lock"
    parasite.parent.mkdir(parents=True); parasite.write_text("", encoding="utf-8")

    tool = OmManagerTool(target="orchestrator", orchestrator_root=orch, repo_root=repo)
    assert tool.allocate_next_om_id() == "052"
    by_lot = {r["lot"]: r for r in tool.resolve_from_lot_reports("334.4,333.0,335.0")}
    assert by_lot["lot334.4"]["status"] == "DONE" and by_lot["lot333.0"]["status"] == "DONE"
    assert by_lot["lot335.0"]["status"] == "PENDING" and "01__052_pending_demo/final_report.md" in by_lot["lot335.0"]["report_path"]

    # Lint resolves data/batches/... report against repo_root despite parasite orchestrator/data/batches
    om_txt = _valid_om_text(
        "docs/missions/052_demo.md",
        om_id="052",
        reports_body=(
            "- `data/batches/b0794-lot334.4__orchestrator__20261223_194048/01__084_sample/final_report.md`\n"
            "- `data/batches/b0795-lot335.0__orchestrator__20261223_200000/01__052_pending_demo/final_report.md`"
        ),
    )
    assert tool.lint_mission_text("docs/missions/052_demo.md", om_txt) == []

    # Assemble read/plan/write with dryrun and real write
    dry = tool.assemble_mission_markdown("read", "audit_check", from_lot="334.4", dryrun=True)
    assert dry["dryrun"] is True and dry["written"] is False and dry["id"] == "052"
    assert "MODE: READ_ONLY | MUTATIONS: FORBIDDEN" in dry["content"]
    assert not (orch / dry["rel_path"]).exists()

    body_p = tmp_path / "body.md"
    body_p.write_text(
        "## Contexte\n- Context\n## Faits & Mesures\n- Fact\n## Rapports Sources\n- N/A\n"
        "## Objectif & Invariants\n- Obj\n## Pistes d'Exploration\n- `tools/om_manager.py`\n## Validation\n- `make check-q`\n",
        encoding="utf-8",
    )
    written_plan = tool.assemble_mission_markdown("plan", "plan_axis", body_path=body_p, from_lot="333.0", dryrun=False)
    assert written_plan["written"] is True and (orch / written_plan["rel_path"]).is_file()
    assert "OM_TEMPLATE: om_plan" in written_plan["content"]
    written_write = tool.assemble_mission_markdown("write", "fix_axis", body_path=body_p, dryrun=False)
    assert written_write["id"] == "053" and "MODE: WRITE_COMMIT | MUTATIONS: ALLOWED" in written_write["content"]


def test_om_linter_headers_sections_placeholders_nano_and_reports(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies OmLinterMixin strict rules on headers, sections, placeholders, nano-sentinels, and reports."""
    repo = tmp_path / "repo"
    (repo / "docs/missions").mkdir(parents=True)
    _write_queue_parquet(
        repo / "data/batches",
        [
            _queue_row("b0001-lot10.0__orchestrator__20261223_190000", 10, "QUEUED", "050", "docs/missions/050_ok.md"),
            _queue_row("b0002-lot11.0__orchestrator__20261223_190500", 11, "FAILED", "051", "docs/missions/051_fail.md"),
        ],
    )
    linter = OmManagerTool(root_dir=repo, orchestrator_root=ORCH_ROOT, repo_root=repo)
    rel = "docs/missions/050_sample.md"

    assert linter.lint_mission_text(rel, _valid_om_text(rel)) == []

    # L1/L2/L3/MUTATIONS/OM_TEMPLATE mismatches
    bad_hdr = _valid_om_text("docs/missions/999_wrong.md", om_id="050", mode="READ_ONLY", mutations="ALLOWED", tpl="om_write")
    hdr_issues = " | ".join(linter.lint_mission_text(rel, bad_hdr))
    assert "invalid L1 fractal header" in hdr_issues
    assert "inconsistent MUTATIONS" in hdr_issues
    assert "inconsistent OM_TEMPLATE" in hdr_issues

    # Duplicate, missing, out-of-order, and empty sections
    bad_sec = (
        f"# {rel}\n# Mission 050 [WRITE_COMMIT] — Bad\n"
        "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n"
        "## Faits & Mesures\n\n## Contexte\n- ok\n## Contexte\n- dup\n"
        "## Rapports Sources\n- N/A\n## Objectif & Invariants\n- ok\n## Validation\n- `make check-q`\n"
    )
    sec_issues = " | ".join(linter.lint_mission_text(rel, bad_sec))
    assert "duplicate section" in sec_issues and "missing required section" in sec_issues
    assert "empty section '## Faits & Mesures'" in sec_issues

    out_of_order = (
        f"# {rel}\n# Mission 050 [WRITE_COMMIT] — Order\n"
        "<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n"
        "## Faits & Mesures\n- f\n## Contexte\n- c\n## Rapports Sources\n- N/A\n"
        "## Objectif & Invariants\n- o\n## Pistes d'Exploration\n- p\n## Validation\n- `make check-q`\n"
    )
    assert any("out of order" in m for m in linter.lint_mission_text(rel, out_of_order))

    # Double notation accepted ({release_id}, <release_id>, <build_id>, <new_run_id>) -> 0 placeholder issues
    ok_vars = _valid_om_text(
        rel,
        extra_body="- Sync `{release_id}`, `<release_id>`, `<build_id>`, `<new_run_id>`, `<RUN_ID>`.",
    )
    assert linter.lint_mission_text(rel, ok_vars) == []

    # Fail-Fast rejection with L<n>: line numbers on keywords, ellipsis, unfilled angles, and excluded nano-sentinel
    bad_ph = _valid_om_text(
        rel,
        extra_body="- TODO à compléter <Titre> <id> <path/to/file> <bad placeholder>\n...",
        validation_body="- `make iso-activate toi=uccle_churchill` `<new_run_id>`",
    )
    ph_issues = " | ".join(linter.lint_mission_text(rel, bad_ph))
    for tok in ("L16: unresolved placeholder keyword", "TODO", "à compléter", "L17: unresolved ellipsis", "<Titre>", "<id>", "<path/to/file>", "<bad placeholder>", "L23: excluded nano-sentinel", "uccle_churchill"):
        assert tok in ph_issues, f"Missing expected lint token '{tok}' in: {ph_issues}"
    assert "<new_run_id>" not in ph_issues

    # Multi-block policy: isfyou-builder rejects git & ETL, orchestrator rejects ETL (allows git), geo-etl rejects nano
    mb_repo, mb_orch, mb_bld = tmp_path / "mb", tmp_path / "mb/orchestrator", tmp_path / "mb/modules/isfyou-builder"
    (mb_orch / "config").mkdir(parents=True); (mb_orch / "docs/missions").mkdir(parents=True); (mb_bld / "docs/prompts").mkdir(parents=True); (mb_bld / "docs/missions").mkdir(parents=True)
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
    for t_entry in catalog["targets"].values():
        assert len({k for k in t_entry if k != "replay_policy"}) == 14

    # Fail-Fast invalid contracts: missing key, path traversal .., bad regex
    raw_contract = yaml.safe_load((ORCH_ROOT / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
    for mut_name, mut_fn in (
        ("missing_key", lambda d: d["workspace_targets"]["targets"]["orchestrator"].pop("qa_command")),
        ("traversal", lambda d: d["workspace_targets"]["targets"]["orchestrator"].__setitem__("root_rel", "../escape")),
        ("bad_regex", lambda d: d["workspace_targets"]["targets"]["geo-etl"]["replay_policy"]["dags"]["exports"].__setitem__("path_regex", "[unclosed")),
    ):
        bad_doc = yaml.safe_load(yaml.safe_dump(raw_contract))
        mut_fn(bad_doc)
        bad_p = tmp_path / f"bad_{mut_name}.yaml"
        bad_p.write_text(yaml.safe_dump(bad_doc), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            BatchTargetScopeMixin.load_workspace_targets(tmp_path, contract_path=bad_p)

    spec_geo = BatchTargetScopeMixin.resolve_target_spec(ORCH_ROOT.parent, target_ref="geo-etl", orchestrator_root=ORCH_ROOT)
    spec_orch = BatchTargetScopeMixin.resolve_target_spec(ORCH_ROOT.parent, target_ref="orchestrator", orchestrator_root=ORCH_ROOT)
    assert spec_geo["supports_etl_replay"] is True and spec_orch["supports_etl_replay"] is False
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        BatchTargetScopeMixin.resolve_target_spec(ORCH_ROOT.parent, target_ref="unknown-target", orchestrator_root=ORCH_ROOT)

    assert BatchTargetScopeMixin.validate_target_file_paths(spec_orch, ["orchestrator/tools/a.py"]) == ["orchestrator/tools/a.py"]
    for bad_p_str in ("tools/a.py", "/etc/passwd", "orchestrator/../escape.py"):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            BatchTargetScopeMixin.validate_target_file_paths(spec_orch, [bad_p_str])
    for bad_geo in ("orchestrator/tools/a.py", "modules/isfyou-builder/app.py"):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            BatchTargetScopeMixin.validate_target_file_paths(spec_geo, [bad_geo])

    # Ephemeral Git repo: 5A check-scope (dirty + committed HEAD_BEFORE..HEAD)
    repo = tmp_path / "git_repo"
    repo.mkdir()
    head_before = _init_git_repo(repo)
    orch_repo = repo / "orchestrator"
    t_orch = BatchTargetScopeMixin.resolve_target_spec(repo, target_ref="orchestrator", orchestrator_root=orch_repo)

    # In-scope commit passes
    (orch_repo / "ok.txt").write_text("in scope\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "in scope"], cwd=str(repo), check=True)
    assert BatchTargetScopeMixin.assert_git_scope_confinement(repo, t_orch, from_head=head_before) == ["orchestrator/ok.txt"]
    assert batch_main(["--repo-root", str(repo), "--orchestrator-root", str(orch_repo), "check-scope", "--target", "orchestrator", "--from-head", head_before]) == 0

    # Dirty out-of-scope file fails
    (repo / "outside_dirty.txt").write_text("bad\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        BatchTargetScopeMixin.assert_git_scope_confinement(repo, t_orch, from_head=head_before)

    # Committed out-of-scope file STILL fails on clean working tree via HEAD_BEFORE..HEAD
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "out of scope"], cwd=str(repo), check=True)
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        BatchTargetScopeMixin.assert_git_scope_confinement(repo, t_orch, from_head=head_before)
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        batch_main(["--repo-root", str(repo), "--orchestrator-root", str(orch_repo), "check-scope", "--target", "orchestrator", "--from-head", head_before])
