# tests/test_ORCH_BATCH_01_auto_spawn_noop_and_cross_target.py
"""[ORCH-BATCH-01] Hermetic tests for NO_OP_CLEAN, declarative replay_policy, cross-target auto-spawn, and SSOT CLI hook."""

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
from tools.batch_spawn_plan import main as spawn_main
from tools.mixins.batch_scheduler import (
    AUTO_PLAN_END_MARKER,
    AUTO_PLAN_START_MARKER,
    BatchAutoSpawnMixin,
)

ORCH_ROOT: Path = resolve_orchestrator_root()


def _wrap_manifest(payload: Dict[str, Any]) -> str:
    return (
        "# Audit Report\n\n"
        f"{AUTO_PLAN_START_MARKER}\n```yaml\n"
        f"{yaml.safe_dump(payload, sort_keys=False)}"
        f"```\n{AUTO_PLAN_END_MARKER}\n"
    )


def _setup_cross_target_repo(tmp_path: Path, fail_hook: bool = False) -> tuple[Path, Path, Path]:
    repo, orch = tmp_path / "repo", tmp_path / "repo/orchestrator"
    for d in (orch / "config/ini", orch / "docs/missions", orch / "docs/ssot", repo / "docs/missions", repo / "docs/ssot/yaml/specs", repo / "tools"):
        d.mkdir(parents=True)
    for rel_f in ("config/ini/orchestrator.ini", "meta_prompt.yaml", "docs/ssot/prompt_initio.txt"):
        shutil.copy2(ORCH_ROOT / rel_f, orch / rel_f)
    shutil.copytree(ORCH_ROOT / "docs/prompts", orch / "docs/prompts")

    hook_log, pub_stub = tmp_path / "hooks.log", repo / "tools/stub_publish_ssot.py"
    pub_stub.write_text(
        "import json, os, sys\n"
        "assert 'AWS_ACCESS_KEY_ID' not in os.environ and os.environ.get('AWS_EC2_METADATA_DISABLED') == 'true' and '--json' in sys.argv\n"
        "bid = sys.argv[sys.argv.index('--build-id') + 1] if '--build-id' in sys.argv else 'b0001-lot1.0'\n"
        "print(json.dumps({'status': 'published', 'target_dir': 'data/ssot', 'manifest': {'build_id': bid, 'source_scope': 'full', 'bundle_sha256': 'a' * 64}}))\n",
        encoding="utf-8",
    )
    contract = yaml.safe_load((ORCH_ROOT / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
    for t_name in ("geo-etl", "orchestrator"):
        t_cfg = contract["workspace_targets"]["targets"][t_name]
        t_cfg["sync_headers_command"] = f'echo "sync:{t_name}" >> "{hook_log.as_posix()}"'
        t_cfg["tree_command"] = "exit 9" if (fail_hook and t_name == "orchestrator") else f'echo "tree:{t_name}" >> "{hook_log.as_posix()}"'
    contract["workspace_targets"]["targets"]["geo-etl"]["ssot_publish_command"] = f"python3 {pub_stub.as_posix()}"
    (orch / "config/agent_harness_contract.yaml").write_text(yaml.safe_dump(contract, sort_keys=False), encoding="utf-8")
    (repo / ".gitignore").write_text("data/\ndocs/missions/0[5-9][0-9]_*.md\norchestrator/docs/missions/0[5-9][0-9]_*.md\n", encoding="utf-8")
    (repo / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
    for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@e.com"], ["git", "config", "user.name", "T"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "init"]):
        subprocess.run(gcmd, cwd=str(repo), check=True)
    return repo, orch, hook_log


def _make_parent_plan_batch(repo: Path, batch_id: str, report_text: str, target: str = "orchestrator", spawn_depth: int = 0) -> tuple[Path, Path]:
    bdir = repo / "data/batches" / batch_id
    sdir = bdir / "01__050_plan_parent"
    sdir.mkdir(parents=True)
    (sdir / "draft.md").write_text("<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->\n", encoding="utf-8")
    rep_p = sdir / "final_report.md"
    rep_p.write_text(report_text, encoding="utf-8")
    (bdir / "batch_plan.yaml").write_text(
        yaml.safe_dump({
            "batch_id": batch_id, "lot": 340, "lot_minor": 0, "target": target, "spawn_depth": spawn_depth,
            "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium",
            "missions": [{"seq": "01", "source_id": "050", "slug": "plan_parent", "report_file": f"data/batches/{batch_id}/01__050_plan_parent/final_report.md"}],
        }),
        encoding="utf-8",
    )
    return bdir, rep_p


def test_no_op_clean_manifest_and_cli_exit_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies NO_OP_CLEAN validation, zero side effects, and batch_spawn_plan CLI EXIT 0."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    repo, orch, _ = _setup_cross_target_repo(tmp_path)
    ok_md = _wrap_manifest({"mode": "WRITE_COMMIT", "status": "NO_OP_CLEAN", "missions": [], "reason": "All invariants verified."})
    parsed = BatchAutoSpawnMixin.extract_auto_plan_manifest(ok_md, root_dir=repo, orchestrator_root=orch)
    assert parsed is not None and parsed["status"] == "NO_OP_CLEAN"

    for bad_payload in (
        {"mode": "WRITE_COMMIT", "status": "NO_OP_CLEAN", "missions": [{"slug": "x"}], "reason": "bad"},
        {"mode": "WRITE_COMMIT", "status": "NO_OP_CLEAN", "missions": [], "reason": ""},
    ):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            BatchAutoSpawnMixin.extract_auto_plan_manifest(_wrap_manifest(bad_payload), root_dir=repo, orchestrator_root=orch)

    bdir, rep_p = _make_parent_plan_batch(repo, "b0001-lot340.0__orchestrator__20261223_190000", ok_md)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    res = tool.spawn_plan_from_report(bdir, "01", report_path=rep_p)
    assert res is not None and res["no_op_clean"] is True and res["child_batch_ids"] == []
    assert list((orch / "docs/missions").glob("*.md")) == []
    assert spawn_main(["--repo-root", str(repo), "--orchestrator-root", str(orch), "--batch-dir", str(bdir), "--seq", "01", "--report-file", str(rep_p)]) == 0


def test_declarative_replay_policy_dags_exemptions_and_module_only() -> None:
    """[ORCH-BATCH-01] Verifies replay_policy matrix across DEVEX, EXPORTS, INFRA, OVERTURE, ISO, exemptions, and MODULE_ONLY."""
    tool = BatchSchedulerTool(orchestrator_root=ORCH_ROOT, repo_root=ORCH_ROOT.parent)
    geo = tool.resolve_target_spec(ORCH_ROOT.parent, target_ref="geo-etl", orchestrator_root=ORCH_ROOT)
    orch = tool.resolve_target_spec(ORCH_ROOT.parent, target_ref="orchestrator", orchestrator_root=ORCH_ROOT)
    chk = BatchAutoSpawnMixin._validate_replay_and_validation_cmd

    # DEVEX_ONLY OK vs pipeline file with false rejected
    assert "README.md" in geo["replay_policy"]["devex_exact_files"]
    chk(1, {"requires_etl_replay": False, "target_files": ["tools/a.py"], "validation_cmd": "make check-q"}, geo)
    chk(1, {"requires_etl_replay": False, "target_files": ["README.md"], "validation_cmd": "make check-q"}, geo)
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        chk(1, {"requires_etl_replay": False, "target_files": ["README.md"], "validation_cmd": "pytest -q"}, geo)
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        chk(1, {"requires_etl_replay": False, "target_files": ["core/logic_iso_x.py"], "validation_cmd": "make check-q"}, geo)

    # EXPORTS (required + alt), INFRA, OVERTURE, ISO
    chk(1, {"requires_etl_replay": True, "target_files": ["core/logic_exp_x.py"], "validation_cmd": "make exp-activate && make exports"}, geo)
    chk(1, {"requires_etl_replay": True, "target_files": ["core/logic_exp_x.py"], "validation_cmd": "make exp-docs"}, geo)
    chk(1, {"requires_etl_replay": True, "target_files": ["core/logic_infra_x.py"], "validation_cmd": "make infra-activate && make infra"}, geo)
    chk(1, {"requires_etl_replay": True, "target_files": ["core/logic_overture_x.py"], "validation_cmd": "make overture-activate && make overture"}, geo)
    chk(1, {"requires_etl_replay": True, "target_files": ["core/logic_iso_x.py"], "validation_cmd": "make iso-activate && make etl && make capsule-inspect compare=ISO_1"}, geo)

    # Excluded nano-sentinel rejected
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\].*nano-sentinel"):
        chk(1, {"requires_etl_replay": True, "target_files": ["core/logic_iso_x.py"], "validation_cmd": "make iso-activate toi=uccle_churchill && make etl && make capsule-inspect compare=ISO_1"}, geo)

    # Exemptions: release_closure and docker_compose_module
    chk(1, {"requires_etl_replay": False, "target_files": ["config/ini/exp_build_canonical_packs.ini"], "validation_cmd": "make pin && make check-q"}, geo)
    chk(1, {"requires_etl_replay": False, "target_files": ["docker-compose.yml"], "docker_compose_scope": "module_service_only", "validation_cmd": "docker compose config && make check-q"}, geo)

    # MODULE_ONLY (orchestrator)
    chk(1, {"requires_etl_replay": False, "target_files": ["orchestrator/tools/a.py"], "validation_cmd": "make check-q"}, orch)
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\].*MODULE_ONLY"):
        chk(1, {"requires_etl_replay": True, "target_files": ["orchestrator/tools/a.py"], "validation_cmd": "make check-q"}, orch)


def test_cross_target_auto_spawn_idempotence_depth_and_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[ORCH-BATCH-01] Verifies cross-target mission creation, CLI hooks, idempotence, MAX_SPAWN_DEPTH, and rollback."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    repo, orch, hook_log = _setup_cross_target_repo(tmp_path)
    manifest = {
        "mode": "WRITE_COMMIT",
        "missions": [
            {
                "slug": "orch_task", "target": "orchestrator", "title": "Orch Task",
                "context_source": "parent", "objectives": ["Fix orch"],
                "target_files": ["orchestrator/tools/a.py"], "ssot_specs": ["ORCH-BATCH-01"],
                "requires_etl_replay": False, "validation_cmd": "make check-q",
            },
            {
                "slug": "geo_devex_task", "target": "geo-etl", "title": "Geo DevEx Task",
                "context_source": "parent", "objectives": ["Fix geo devex"],
                "target_files": ["tools/b.py"], "ssot_specs": ["TOOL-DEVEX-17"],
                "requires_etl_replay": False, "validation_cmd": "make check-q",
            },
        ],
    }
    bdir, rep_p = _make_parent_plan_batch(repo, "b0001-lot340.0__orchestrator__20261223_190000", _wrap_manifest(manifest))
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)

    res = tool.spawn_plan_from_report(bdir, "01", report_path=rep_p)
    assert res is not None and len(res["child_batch_ids"]) == 2 and res["spawn_depth"] == 1
    assert (orch / "docs/missions/050_orch_task.md").is_file()
    assert (repo / "docs/missions/050_geo_devex_task.md").is_file()
    hooks_ran = hook_log.read_text(encoding="utf-8")
    assert "sync:orchestrator" in hooks_ran and "tree:orchestrator" in hooks_ran and "tree:geo-etl" in hooks_ran

    # Idempotence: second call returns existing children without creating duplicates
    res2 = tool.spawn_plan_from_report(bdir, "01", report_path=rep_p)
    assert res2 is not None and res2["already_spawned"] is True and res2["child_batch_ids"] == res["child_batch_ids"]

    # MAX_SPAWN_DEPTH guard
    deep_bdir, deep_rep = _make_parent_plan_batch(repo, "b0009-lot340.9__orchestrator__20261223_195000", _wrap_manifest(manifest), spawn_depth=1)
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\].*max_spawn_depth"):
        tool.spawn_plan_from_report(deep_bdir, "01", report_path=deep_rep)

    # Rollback on failing hook removes partial mission files cleanly
    rb_repo, rb_orch, _ = _setup_cross_target_repo(tmp_path / "rb", fail_hook=True)
    rb_bdir, rb_rep = _make_parent_plan_batch(rb_repo, "b0001-lot341.0__orchestrator__20261223_200000", _wrap_manifest(manifest))
    rb_tool = BatchSchedulerTool(orchestrator_root=rb_orch, repo_root=rb_repo)
    with pytest.raises(RuntimeError, match=r"\[ORCH-BATCH-01\].*rollback"):
        rb_tool.spawn_plan_from_report(rb_bdir, "01", report_path=rb_rep)
    assert list((rb_orch / "docs/missions").glob("*.md")) == []
    assert list((rb_repo / "docs/missions").glob("*.md")) == []


def test_ssot_auto_publish_cli_hook_and_skip_guards(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[ORCH-BATCH-01] Verifies maybe_auto_publish_ssot skip guards and AWS-isolated --json CLI hook invocation."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA" + "1111222233334444")
    monkeypatch.delenv("BATCH_AUTO_PUBLISH_SSOT", raising=False)
    repo, orch, _ = _setup_cross_target_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    pre_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo), capture_output=True, text=True, check=True).stdout.strip()

    # 1) module_target skip
    mod_dir = repo / "data/batches/b0001-lot1.0__orchestrator__20261223_190000"
    mod_dir.mkdir(parents=True)
    (mod_dir / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "orchestrator"}), encoding="utf-8")
    assert tool.maybe_auto_publish_ssot(mod_dir.name, mod_dir, pre_head)["reason"] == "module_target"

    # 2) disabled via env
    geo_dir = repo / "data/batches/b0002-lot2.0__geo-etl__20261223_190500"
    geo_dir.mkdir(parents=True)
    (geo_dir / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "geo-etl"}), encoding="utf-8")
    monkeypatch.setenv("BATCH_AUTO_PUBLISH_SSOT", "0")
    assert tool.maybe_auto_publish_ssot(geo_dir.name, geo_dir, pre_head)["reason"] == "disabled"
    monkeypatch.delenv("BATCH_AUTO_PUBLISH_SSOT", raising=False)

    # 3) no_write_commit (READ_ONLY)
    tool.write_state_parquet_atomic(geo_dir, [{
        "seq": "01", "source_id": "050", "slug": "ro", "status": "DONE",
        "inv_model": "m", "run_model": "m", "started_at": "", "ended_at": "",
        "duration_s": 1.0, "commit_sha": "READ_ONLY", "exit_code": 0, "batch_path": "", "launch_command": "",
    }])
    assert tool.maybe_auto_publish_ssot(geo_dir.name, geo_dir, pre_head)["reason"] == "no_write_commit"

    # 4) non_ssot_diff skip
    tool.write_state_parquet_atomic(geo_dir, [{
        "seq": "01", "source_id": "050", "slug": "wc", "status": "DONE",
        "inv_model": "m", "run_model": "m", "started_at": "", "ended_at": "",
        "duration_s": 1.0, "commit_sha": "abc1234", "exit_code": 0, "batch_path": "", "launch_command": "",
    }])
    (repo / "notes.txt").write_text("non ssot\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "non ssot"], cwd=str(repo), check=True)
    assert tool.maybe_auto_publish_ssot(geo_dir.name, geo_dir, pre_head)["reason"] == "non_ssot_diff"

    # 5) SSOT trigger file (AGENTS.md) invokes stub CLI hook with isolated AWS env and --json
    (repo / "AGENTS.md").write_text("# AGENTS updated\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "update agents"], cwd=str(repo), check=True)
    pub_res = tool.maybe_auto_publish_ssot(geo_dir.name, geo_dir, pre_head, build_id="b0002-lot2.0")
    assert pub_res["status"] == "published" and "AGENTS.md" in pub_res["matched_files"]
