# tests/test_ORCH_BATCH_01_auto_spawn_noop_and_cross_target.py
"""[ORCH-BATCH-01] Hermetic tests for NO_OP_CLEAN, replay_policy, cross-target auto-spawn, bNNNN uniqueness, and SSOT hook."""

import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from tools.base_tool import allocate_next_build_seq, parse_build_seq, resolve_orchestrator_root
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BatchSchedulerTool
from tools.batch_spawn_plan import main as spawn_main
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, BatchAutoSpawnMixin

ORCH_ROOT: Path = resolve_orchestrator_root()


def _wrap_manifest(payload: Dict[str, Any]) -> str:
    return f"# Audit Report\n\n{AUTO_PLAN_START_MARKER}\n```yaml\n{yaml.safe_dump(payload, sort_keys=False)}```\n{AUTO_PLAN_END_MARKER}\n"


def _setup_cross_target_repo(tmp_path: Path, fail_hook: bool = False) -> tuple[Path, Path, Path]:
    repo, orch = tmp_path / "repo", tmp_path / "repo/orchestrator"
    for d in (orch / "config/ini", orch / "docs/missions", orch / "docs/ssot", repo / "docs/missions", repo / "docs/ssot/yaml/specs", repo / "tools"):
        d.mkdir(parents=True)
    for rel_f in ("config/ini/orchestrator.ini", "meta_prompt.yaml", "docs/ssot/prompt_initio.txt"):
        shutil.copy2(ORCH_ROOT / rel_f, orch / rel_f)
    shutil.copytree(ORCH_ROOT / "docs/prompts", orch / "docs/prompts")
    hook_log, pub_stub = tmp_path / "hooks.log", repo / "tools/stub_publish_ssot.py"
    pub_stub.write_text(
        "import json, os, sys\nassert 'AWS_ACCESS_KEY_ID' not in os.environ and os.environ.get('AWS_EC2_METADATA_DISABLED') == 'true' and '--json' in sys.argv\n"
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
        yaml.safe_dump({"batch_id": batch_id, "lot": 340, "lot_minor": 0, "target": target, "spawn_depth": spawn_depth, "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "missions": [{"seq": "01", "source_id": "050", "slug": "plan_parent", "report_file": f"data/batches/{batch_id}/01__050_plan_parent/final_report.md"}]}),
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
    for bad_payload in ({"mode": "WRITE_COMMIT", "status": "NO_OP_CLEAN", "missions": [{"slug": "x"}], "reason": "bad"}, {"mode": "WRITE_COMMIT", "status": "NO_OP_CLEAN", "missions": [], "reason": ""}):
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
    assert "README.md" in geo["replay_policy"]["devex_exact_files"]
    chk(1, {"requires_etl_replay": False, "target_files": ["tools/a.py"], "validation_cmd": "make check-q"}, geo)
    chk(1, {"requires_etl_replay": False, "target_files": ["README.md"], "validation_cmd": "make check-q"}, geo)
    for bad_m in ({"requires_etl_replay": False, "target_files": ["README.md"], "validation_cmd": "pytest -q"}, {"requires_etl_replay": False, "target_files": ["core/logic_iso_x.py"], "validation_cmd": "make check-q"}):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            chk(1, bad_m, geo)
    for ok_m in (
        {"requires_etl_replay": True, "target_files": ["core/logic_exp_x.py"], "validation_cmd": "make exp-activate && make exports"},
        {"requires_etl_replay": True, "target_files": ["core/logic_exp_x.py"], "validation_cmd": "make exp-docs"},
        {"requires_etl_replay": True, "target_files": ["core/logic_infra_x.py"], "validation_cmd": "make infra-activate && make infra"},
        {"requires_etl_replay": True, "target_files": ["core/logic_overture_x.py"], "validation_cmd": "make overture-activate && make overture"},
        {"requires_etl_replay": True, "target_files": ["core/logic_iso_x.py"], "validation_cmd": "make iso-activate && make etl && make capsule-inspect compare=ISO_1"},
        {"requires_etl_replay": False, "target_files": ["config/ini/exp_build_canonical_packs.ini"], "validation_cmd": "make pin && make check-q"},
        {"requires_etl_replay": False, "target_files": ["docker-compose.yml"], "docker_compose_scope": "module_service_only", "validation_cmd": "docker compose config && make check-q"},
    ):
        chk(1, ok_m, geo)
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\].*nano-sentinel"):
        chk(1, {"requires_etl_replay": True, "target_files": ["core/logic_iso_x.py"], "validation_cmd": "make iso-activate toi=uccle_churchill && make etl && make capsule-inspect compare=ISO_1"}, geo)
    chk(1, {"requires_etl_replay": False, "target_files": ["orchestrator/tools/a.py"], "validation_cmd": "make check-q"}, orch)
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\].*MODULE_ONLY"):
        chk(1, {"requires_etl_replay": True, "target_files": ["orchestrator/tools/a.py"], "validation_cmd": "make check-q"}, orch)


def test_cross_target_auto_spawn_idempotence_depth_and_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies cross-target mission creation, CLI hooks, idempotence, MAX_SPAWN_DEPTH, and rollback."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    repo, orch, hook_log = _setup_cross_target_repo(tmp_path)
    manifest = {
        "mode": "WRITE_COMMIT",
        "missions": [
            {"slug": "orch_task", "target": "orchestrator", "title": "Orch Task", "context_source": "parent", "objectives": ["Fix orch"], "target_files": ["orchestrator/tools/a.py"], "ssot_specs": ["ORCH-BATCH-01"], "requires_etl_replay": False, "validation_cmd": "make check-q"},
            {"slug": "geo_devex_task", "target": "geo-etl", "title": "Geo DevEx Task", "context_source": "parent", "objectives": ["Fix geo devex"], "target_files": ["tools/b.py"], "ssot_specs": ["TOOL-DEVEX-17"], "requires_etl_replay": False, "validation_cmd": "make check-q"},
        ],
    }
    bdir, rep_p = _make_parent_plan_batch(repo, "b0001-lot340.0__orchestrator__20261223_190000", _wrap_manifest(manifest))
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    res = tool.spawn_plan_from_report(bdir, "01", report_path=rep_p)
    assert res is not None and len(res["child_batch_ids"]) == 2 and res["spawn_depth"] == 1
    assert (orch / "docs/missions/050_orch_task.md").is_file() and (repo / "docs/missions/050_geo_devex_task.md").is_file()
    hooks_ran = hook_log.read_text(encoding="utf-8")
    assert "sync:orchestrator" in hooks_ran and "tree:orchestrator" in hooks_ran and "tree:geo-etl" in hooks_ran
    res2 = tool.spawn_plan_from_report(bdir, "01", report_path=rep_p)
    assert res2 is not None and res2["already_spawned"] is True and res2["child_batch_ids"] == res["child_batch_ids"]
    deep_bdir, deep_rep = _make_parent_plan_batch(repo, "b0009-lot340.9__orchestrator__20261223_195000", _wrap_manifest(manifest), spawn_depth=1)
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\].*max_spawn_depth"):
        tool.spawn_plan_from_report(deep_bdir, "01", report_path=deep_rep)
    rb_repo, rb_orch, _ = _setup_cross_target_repo(tmp_path / "rb", fail_hook=True)
    rb_bdir, rb_rep = _make_parent_plan_batch(rb_repo, "b0001-lot341.0__orchestrator__20261223_200000", _wrap_manifest(manifest))
    with pytest.raises(RuntimeError, match=r"\[ORCH-BATCH-01\].*rollback"):
        BatchSchedulerTool(orchestrator_root=rb_orch, repo_root=rb_repo).spawn_plan_from_report(rb_bdir, "01", report_path=rb_rep)
    assert list((rb_orch / "docs/missions").glob("*.md")) == [] and list((rb_repo / "docs/missions").glob("*.md")) == []


def test_ssot_auto_publish_cli_hook_and_skip_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies maybe_auto_publish_ssot skip guards and AWS-isolated --json CLI hook invocation."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA" + "1111222233334444")
    monkeypatch.delenv("BATCH_AUTO_PUBLISH_SSOT", raising=False)
    repo, orch, _ = _setup_cross_target_repo(tmp_path)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    pre_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo), capture_output=True, text=True, check=True).stdout.strip()
    mod_dir = repo / "data/batches/b0001-lot1.0__orchestrator__20261223_190000"
    mod_dir.mkdir(parents=True)
    (mod_dir / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "orchestrator"}), encoding="utf-8")
    assert tool.maybe_auto_publish_ssot(mod_dir.name, mod_dir, pre_head)["reason"] == "module_target"
    geo_dir = repo / "data/batches/b0002-lot2.0__geo-etl__20261223_190500"
    geo_dir.mkdir(parents=True)
    (geo_dir / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "geo-etl"}), encoding="utf-8")
    monkeypatch.setenv("BATCH_AUTO_PUBLISH_SSOT", "0")
    assert tool.maybe_auto_publish_ssot(geo_dir.name, geo_dir, pre_head)["reason"] == "disabled"
    monkeypatch.delenv("BATCH_AUTO_PUBLISH_SSOT", raising=False)
    base_s = {"seq": "01", "source_id": "050", "status": "DONE", "inv_model": "m", "run_model": "m", "started_at": "", "ended_at": "", "duration_s": 1.0, "exit_code": 0, "batch_path": "", "launch_command": ""}
    tool.write_state_parquet_atomic(geo_dir, [{**base_s, "slug": "ro", "commit_sha": "READ_ONLY"}])
    assert tool.maybe_auto_publish_ssot(geo_dir.name, geo_dir, pre_head)["reason"] == "no_write_commit"
    tool.write_state_parquet_atomic(geo_dir, [{**base_s, "slug": "wc", "commit_sha": "abc1234"}])
    (repo / "notes.txt").write_text("non ssot\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "non ssot"], cwd=str(repo), check=True)
    assert tool.maybe_auto_publish_ssot(geo_dir.name, geo_dir, pre_head)["reason"] == "non_ssot_diff"
    (repo / "AGENTS.md").write_text("# AGENTS updated\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "update agents"], cwd=str(repo), check=True)
    pub_res = tool.maybe_auto_publish_ssot(geo_dir.name, geo_dir, pre_head, build_id="b0002-lot2.0")
    assert pub_res["status"] == "published" and "AGENTS.md" in pub_res["matched_files"]


def test_autospawn_build_seq_uniqueness_and_worker_preservation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies monotonic bNNNN allocation, zero collision on Depth-First/head/after, and worker preservation."""
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    assert parse_build_seq("b0042-lot10.1__orchestrator__20261225_170000") == 42
    assert parse_build_seq("data/batches/b0007-lot2.0/") == 7 and parse_build_seq("b0000-lot0.0") == 0
    assert parse_build_seq("ISO_20261223_180000_lot10.0") is None and parse_build_seq("") is None
    assert allocate_next_build_seq([]) == 1
    assert allocate_next_build_seq([{"batch_id": "ISO_20261223_180000_lot1.0", "build_id": ""}, {"batch_id": "__PENDING_OPTION1_BATCH_ID__", "build_id": ""}]) == 2
    b_scan = tmp_path / "scan_batches"
    for sub in ("b0003-lot1.0__orchestrator__20261225_090000", "_archive/b0009-lot2.0__geo-etl__20261225_100000", "archived/b0012-lot3.0__orchestrator__20261225_110000"):
        (b_scan / sub).mkdir(parents=True)
    assert allocate_next_build_seq([{"batch_id": "b0004-lot4.0__orchestrator__20261225_120000", "build_id": "b0004-lot4.0"}], batches_dir=b_scan) == 13
    repo, orch, _ = _setup_cross_target_repo(tmp_path)
    om_tpl = lambda i, sl: f"# docs/missions/{i}_{sl}.md\n# Mission {i} [WRITE_COMMIT] — {sl}\n<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->\n<!-- OM_TEMPLATE: om_write -->\n\n## Contexte\n- c\n## Faits & Mesures\n- f\n## Rapports Sources\n- N/A\n## Objectif & Invariants\n- o\n## Pistes d'Exploration\n- `tools/batch_scheduler.py`\n## Validation\n- `make check-q`\n"
    for mid, slug in (("051", "queued_a"), ("052", "queued_b"), ("053", "head_job"), ("054", "after_job")):
        (orch / f"docs/missions/{mid}_{slug}.md").write_text(om_tpl(mid, slug), encoding="utf-8")
    (orch / "docs/missions/050_plan_parent.md").write_text(om_tpl("050", "plan_parent").replace("WRITE_COMMIT", "READ_ONLY_PLAN").replace("ALLOWED", "FORBIDDEN").replace("om_write", "om_plan"), encoding="utf-8")
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    p_dir = tool.plan_batch("050", target="orchestrator", lot_override=340, materialize=True, auto_start=False)
    qa_dir = tool.plan_batch("051", target="orchestrator", auto_start=False)
    qb_dir = tool.plan_batch("052", target="orchestrator", auto_start=False)
    tool.mutate_queue_row(p_dir.name, updates={"status": "DONE"})
    manifest = {
        "mode": "WRITE_COMMIT",
        "missions": [
            {"slug": "child_one", "target": "orchestrator", "title": "Child 1", "context_source": "parent", "objectives": ["C1"], "target_files": ["orchestrator/tools/a.py"], "ssot_specs": ["ORCH-BATCH-01"], "requires_etl_replay": False, "validation_cmd": "make check-q"},
            {"slug": "child_two", "target": "orchestrator", "title": "Child 2", "context_source": "parent", "objectives": ["C2"], "target_files": ["orchestrator/tools/b.py"], "ssot_specs": ["ORCH-BATCH-01"], "requires_etl_replay": False, "validation_cmd": "make check-q"},
        ],
    }
    rep_p = p_dir / "01__050_plan_parent/final_report.md"
    rep_p.write_text(_wrap_manifest(manifest), encoding="utf-8")
    spawned = tool.spawn_plan_from_report(p_dir, "01", report_path=rep_p)
    assert spawned is not None and len(spawned["child_batch_ids"]) == 2
    c1_id, c2_id = spawned["child_batch_ids"]
    h_dir = tool.plan_batch("053", target="orchestrator", head=True, auto_start=False)
    a_dir = tool.plan_batch("054", target="orchestrator", after=c1_id, auto_start=False)
    rows = tool.read_queue_rows()
    assert [r["batch_id"] for r in rows] == [p_dir.name, h_dir.name, c1_id, a_dir.name, c2_id, qa_dir.name, qb_dir.name]
    b_seqs = [parse_build_seq(str(r["batch_id"])) for r in rows]
    assert all(s is not None for s in b_seqs) and len(b_seqs) == len(set(b_seqs)) and set(b_seqs) == {1, 2, 3, 4, 5, 6, 7}
    assert all(str(r["batch_id"]).startswith(f"{r['build_id']}__") for r in rows)
    reordered = tool.order_queue_rows(rows)
    assert [r["build_id"] for r in reordered] == [r["build_id"] for r in rows]
    # read_queue_rows recovers bNNNN from batch_id when build_id is blank
    q_path = repo / "data/batches/batch_queue.parquet"
    raw_rows = pq.read_table(q_path).to_pylist()
    raw_rows[1]["build_id"] = ""
    pq.write_table(pa.Table.from_pylist(raw_rows, schema=BATCH_QUEUE_SCHEMA), q_path)
    recovered = tool.read_queue_rows()
    assert recovered[1]["build_id"] == f"b{parse_build_seq(h_dir.name):04d}-lot{recovered[1]['lot']}.0"
    # run_worker_loop preserves live_build_id on QUEUED lot whose bNNNN != rank_idx
    h_row = next(r for r in recovered if r["batch_id"] == h_dir.name)
    tool.materialize_batch(h_row, live_build_id=h_row["build_id"], validate_dequeue=False, update_queue=True)
    probe_f = tmp_path / "worker_bid.txt"
    (h_dir / "run_batch.sh").write_text(f"#!/usr/bin/env bash\nprintf '%s' \"$BATCH_BUILD_ID\" > \"{probe_f.as_posix()}\"\n", encoding="utf-8")
    os.chmod(h_dir / "run_batch.sh", 0o755)
    for r in tool.read_queue_rows():
        if r["batch_id"] not in (p_dir.name, h_dir.name):
            tool.mutate_queue_row(r["batch_id"], updates={"status": "CANCELLED"})
    assert tool.run_worker_loop() == 0
    assert probe_f.read_text(encoding="utf-8") == h_row["build_id"]
    assert yaml.safe_load((h_dir / "batch_plan.yaml").read_text(encoding="utf-8"))["build_id"] == h_row["build_id"]
    assert next(r for r in tool.read_queue_rows() if r["batch_id"] == h_dir.name)["build_id"] == h_row["build_id"]
