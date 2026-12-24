# tests/test_ORCH_BATCH_01_queue_hierarchy_and_5b_status.py
"""[ORCH-BATCH-01] Hermetic tests for 5B Option-1 naming, queue schemas, hierarchy, status stop-loss, and run discovery."""

from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from tools.base_tool import format_build_id, parse_lot_from_name, resolve_current_build_id, resolve_orchestrator_root
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool

ORCH_ROOT: Path = resolve_orchestrator_root()


def _make_row(
    batch_id: str, lot: int, lot_minor: int = 0, status: str = "QUEUED", spawn_depth: int = 0,
    parent_batch_id: str = "", queue_rank: float = 0.0, launch_command: str = "", build_id: str = "",
) -> Dict[str, Any]:
    return {
        "batch_id": batch_id, "lot": lot, "status": status, "missions_count": 1, "mission_ids": "050",
        "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-medium", "queued_at": "2026-12-23 19:00:00",
        "started_at": "2026-12-23 19:05:00" if status != "QUEUED" else "", "ended_at": "", "duration_s": 60.0,
        "pid": 0, "exit_code": 0, "error_reason": "", "batch_path": f"data/batches/{batch_id}",
        "launch_command": launch_command, "spawn_depth": spawn_depth, "fail_fast_lot": True,
        "parent_batch_id": parent_batch_id, "lot_minor": lot_minor, "parent_lot": lot if spawn_depth else 0,
        "queue_rank": queue_rank, "commit_sha": "", "build_id": build_id,
        "enqueued_paths": "", "enqueued_sha256": "", "materialized": True, "parent_report": "", "parent_seq": "",
    }


def _setup_mini_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    orch = repo / "orchestrator"
    (orch / "config/ini").mkdir(parents=True)
    shutil.copy2(ORCH_ROOT / "config/agent_harness_contract.yaml", orch / "config/agent_harness_contract.yaml")
    shutil.copy2(ORCH_ROOT / "config/ini/orchestrator.ini", orch / "config/ini/orchestrator.ini")
    return repo, orch


def test_5b_option1_build_id_parsing_and_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies format_build_id, dual Option-1/legacy lot parsing, and build_id resolution precedence."""
    assert format_build_id(794, 334, 4) == "b0794-lot334.4"
    assert format_build_id(0, 1, 0) == "b0000-lot1.0"
    for bad in ((True, 1, 0), (-1, 1, 0), (1, -2, 0), (1, 2, False)):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
            format_build_id(*bad)  # type: ignore[arg-type]

    assert parse_lot_from_name("b0794-lot334.4__orchestrator__20261223_194048") == (334, 4)
    assert parse_lot_from_name("ISO_20261223_182804_lot334.0") == (334, 0)
    assert parse_lot_from_name("ISO_20261223_182804_lot334") == (334, 0)
    assert parse_lot_from_name("not_a_lot_dir") is None

    monkeypatch.delenv("GEO_ETL_BUILD_ID", raising=False)
    repo = tmp_path / "bid_repo"
    repo.mkdir()
    assert resolve_current_build_id(repo) == "b0000-lot0.0"

    # Git commit subject fallback
    subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=str(repo), check=True)
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "b0100-lot10.0: [orchestrator] init"], cwd=str(repo), check=True)
    assert resolve_current_build_id(repo) == "b0100-lot10.0"

    # batch_queue.parquet overrides git
    batches = repo / "data/batches"
    batches.mkdir(parents=True)
    q_row = _make_row("b0200-lot20.1__orchestrator__20261223_190000", 20, 1, status="DONE", queue_rank=100.0, build_id="b0200-lot20.1")
    pq.write_table(pa.Table.from_pylist([q_row], schema=BATCH_QUEUE_SCHEMA), batches / "batch_queue.parquet")
    assert resolve_current_build_id(repo) == "b0200-lot20.1"

    # batch_plan.yaml overrides batch_queue.parquet
    bdir = batches / "b0300-lot30.2__orchestrator__20261223_191000"
    bdir.mkdir()
    (bdir / "batch_plan.yaml").write_text(yaml.safe_dump({"build_id": "b0300-lot30.2"}), encoding="utf-8")
    assert resolve_current_build_id(repo, batch_dir=bdir) == "b0300-lot30.2"

    # GEO_ETL_BUILD_ID overrides all
    monkeypatch.setenv("GEO_ETL_BUILD_ID", "b0999-lot99.9")
    assert resolve_current_build_id(repo, batch_dir=bdir) == "b0999-lot99.9"


def test_parquet_schemas_bootstrap_hierarchy_and_minor_detection(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies 29/13 Parquet schemas, Option-1/legacy bootstrap, Depth-First ordering, and minor detection."""
    assert len(BATCH_QUEUE_SCHEMA) == 29
    assert len(BATCH_STATE_SCHEMA) == 13

    repo, orch = _setup_mini_repo(tmp_path)
    batches = repo / "data/batches"
    opt1 = batches / "b0010-lot334.0__orchestrator__20261223_190000"
    leg = batches / "ISO_20261223_180000_lot333.0"
    opt1.mkdir(parents=True)
    leg.mkdir(parents=True)
    (opt1 / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "orchestrator", "lot_minor": 0, "missions": [{"source_id": "084"}]}), encoding="utf-8")
    (leg / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "geo-etl", "lot_minor": 0, "missions": [{"source_id": "080"}]}), encoding="utf-8")
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    boot = tool.bootstrap_queue_from_batches()
    assert {r["batch_id"] for r in boot} == {opt1.name, leg.name}
    assert tool.detect_next_lot_minor(334, q_rows=boot) == 1

    # Depth-First child ordering, head=True, after_batch_id, and mutual exclusion
    p1 = _make_row("b0001-lot10.0__orchestrator__20261223_190000", 10, 0, status="DONE", queue_rank=100.0)
    p2 = _make_row("b0002-lot11.0__orchestrator__20261223_190500", 11, 0, status="QUEUED", queue_rank=200.0)
    child = _make_row("b0003-lot10.1__orchestrator__20261223_190600", 10, 1, status="QUEUED", spawn_depth=1, parent_batch_id=p1["batch_id"])
    ordered = tool.order_queue_rows([p1, p2], insert_row=child)
    assert [r["batch_id"] for r in ordered] == [p1["batch_id"], child["batch_id"], p2["batch_id"]]

    head_row = _make_row("b0004-lot12.0__orchestrator__20261223_190700", 12, 0, status="QUEUED")
    with_head = tool.order_queue_rows(ordered, insert_row=head_row, head=True)
    assert [r["batch_id"] for r in with_head] == [p1["batch_id"], head_row["batch_id"], child["batch_id"], p2["batch_id"]]

    after_row = _make_row("b0005-lot13.0__orchestrator__20261223_190800", 13, 0, status="QUEUED")
    with_after = tool.order_queue_rows(ordered, insert_row=after_row, after_batch_id=child["batch_id"])
    assert [r["batch_id"] for r in with_after] == [p1["batch_id"], child["batch_id"], after_row["batch_id"], p2["batch_id"]]

    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        tool.order_queue_rows(ordered, insert_row=after_row, head=True, after_batch_id=p1["batch_id"])

    # Dual-format minor detection with Option-1 and legacy dir on disk
    (batches / "b0011-lot334.2__orchestrator__20261223_191500").mkdir()
    (batches / "ISO_20261223_192000_lot334.3").mkdir()
    assert tool.detect_next_lot_minor(334, q_rows=boot) == 4


def test_target_column_selectors_export_and_4096b_stop_loss(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies TARGET column resolution, multi-format selectors, report export, and <=4096B stop-loss."""
    repo, orch = _setup_mini_repo(tmp_path)
    brain = tmp_path / "isolated_brain"
    brain.mkdir()
    monkeypatch.setenv("AGY_BRAIN_DIR", brain.as_posix())
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")

    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    batches = repo / "data/batches"
    batches.mkdir(parents=True)

    rows: List[Dict[str, Any]] = []
    # Lot 331: target from batch_plan.yaml; Lot 332: from launch_command; Lot 333..347: from Option-1 suffix
    b1_id = "ISO_20261223_180000_lot331.0"
    (batches / b1_id).mkdir()
    (batches / b1_id / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "isfyou-builder"}), encoding="utf-8")
    rows.append(_make_row(b1_id, 331, 0, status="DONE", queue_rank=100.0, build_id="b0001-lot331.0"))

    b2_id = "ISO_20261223_181000_lot332.0"
    rows.append(_make_row(b2_id, 332, 0, status="DONE", queue_rank=200.0, build_id="b0002-lot332.0", launch_command='make batch-plan ids="050" target="orchestrator"'))

    for idx in range(15):
        lot_n = 333 + idx
        bid = f"b{idx + 3:04d}-lot{lot_n}.0__orchestrator__20261223_19{idx:02d}00"
        rows.append(_make_row(bid, lot_n, 0, status="QUEUED", queue_rank=float((idx + 3) * 100), build_id=f"b{idx + 3:04d}-lot{lot_n}.0"))

    tool.write_queue_parquet_atomic(rows)
    q_rows = tool.read_queue_rows()

    # Selectors: Option-1 batch_id, build_id, lot, range, open-ended
    assert [r["lot"] for r in tool.resolve_batch_targets(rows[2]["batch_id"], rows=q_rows)] == [333]
    assert [r["lot"] for r in tool.resolve_batch_targets("b0004-lot334.0", rows=q_rows)] == [334]
    assert [r["lot"] for r in tool.resolve_batch_targets("332", rows=q_rows)] == [332]
    assert [r["lot"] for r in tool.resolve_batch_targets("331-333", rows=q_rows)] == [331, 332, 333]
    assert len(tool.resolve_batch_targets("345,", rows=q_rows)) == 3

    status_default = tool.render_batch_status()
    assert "TARGET" in status_default
    assert len(status_default.encode("utf-8")) <= 4096

    status_sel = tool.render_batch_status(lot_query="331-333")
    assert "isfyou-builder" in status_sel and "orchestrator" in status_sel

    exp = tool.export_batch_reports(lot_query="331-332", output_path="tmp/test_export.txt")
    exp_txt = Path(exp["output_file"]).read_text(encoding="utf-8")
    assert "TARGET" in exp_txt and "isfyou-builder" in exp_txt and "orchestrator" in exp_txt


def test_filesystem_run_discovery_triplet_and_dual_layout_guards(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies replay_policy.run_discovery_paths triplet extraction, nested/flat runs, and collision guards."""
    repo, orch = _setup_mini_repo(tmp_path)
    (repo / "config/csv").mkdir(parents=True)
    (repo / "config/ini").mkdir(parents=True)
    (repo / "data/in/overture/manifests").mkdir(parents=True)
    (repo / "config/csv/perimeters_toi_cfg.csv").write_text("toi_slug,label\nbrussels_ring2_res6,Brussels\nbenelux_fr_de,Corridor\n", encoding="utf-8")
    (repo / "config/ini/global_routing_cube.ini").write_text("[global]\noverture_release = active\nactive_toi = brussels_ring2_res6\noverture_source_dataset = brussels_ring2_res6\n", encoding="utf-8")
    (repo / "data/in/overture/manifests/overture_manifest.json").write_text('{"active_release": "2026-03-18.0"}\n', encoding="utf-8")
    nested_run = repo / "data/runs/iso/ISO_20261223T120000_active_brussels_ring2_res6_brussels_ring2_res6"
    nested_run.mkdir(parents=True)
    flat_run = repo / "data/runs/INFRA_20261223T110000_2026-02-18.0_benelux_fr_de_benelux_fr_de"
    flat_run.mkdir(parents=True)

    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    geo_spec = tool.resolve_target_spec(repo, target_ref="geo-etl", orchestrator_root=orch)

    rel, ds, toi = tool.extract_run_triplet(nested_run, repo, target_spec=geo_spec)
    assert (rel, ds, toi) == ("2026-03-18.0", "brussels_ring2_res6", "brussels_ring2_res6")

    resolved_auto = tool.resolve_target_runs(None, target_spec=geo_spec)
    assert len(resolved_auto) == 1 and resolved_auto[0]["run_id"] == nested_run.name
    resolved_both = tool.resolve_target_runs(f"{nested_run.name},{flat_run.name}", target_spec=geo_spec)
    assert [r["run_id"] for r in resolved_both] == [nested_run.name, flat_run.name]

    # Unknown DAG prefix rejected
    bad_run = repo / "data/runs/UNKNOWN_20261223T100000_x_y"
    bad_run.mkdir()
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        tool.resolve_target_runs(bad_run.name, target_spec=geo_spec)

    # Dual-layout collision rejected
    (repo / "data/runs" / nested_run.name).mkdir()
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\].*collision"):
        tool.resolve_target_runs(nested_run.name, target_spec=geo_spec)


def test_default_status_window_shows_recent_lots_over_old_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies default render_batch_status() displays most recent tail lots instead of old FAILED/ABORTED anchors."""
    repo, orch = _setup_mini_repo(tmp_path)
    brain = tmp_path / "isolated_brain"
    brain.mkdir()
    monkeypatch.setenv("AGY_BRAIN_DIR", brain.as_posix())
    monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    batches = repo / "data/batches"
    batches.mkdir(parents=True)
    rows: List[Dict[str, Any]] = []
    for idx in range(1, 121):
        status = "FAILED" if idx == 5 else ("ABORTED" if idx == 6 else ("QUEUED" if idx == 120 else "DONE"))
        bid = f"b{idx:04d}-lot{idx}.0__orchestrator__20261224_{idx // 60:02d}{idx % 60:02d}00"
        rows.append(_make_row(bid, idx, 0, status=status, queue_rank=float(idx * 100), build_id=f"b{idx:04d}-lot{idx}.0"))
    tool.write_queue_parquet_atomic(rows)
    recent_bid = rows[118]["batch_id"]
    (batches / recent_bid).mkdir()
    state_row = {
        "seq": "01", "source_id": "102", "slug": "recent_step", "status": "DONE",
        "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-high",
        "started_at": "2026-12-24 13:50:00", "ended_at": "2026-12-24 13:55:00", "duration_s": 300.0,
        "commit_sha": "abc1234", "exit_code": 0, "batch_path": f"data/batches/{recent_bid}", "launch_command": "",
    }
    pq.write_table(pa.Table.from_pylist([state_row], schema=BATCH_STATE_SCHEMA), batches / recent_bid / "batch_state.parquet")
    out = tool.render_batch_status()
    assert len(out.encode("utf-8")) <= 4096
    assert "lot119.0" in out and "lot120.0" in out and recent_bid in out and rows[119]["batch_id"] in out
    for old_idx in (4, 5):
        assert f"lot{old_idx + 1}.0" not in out and rows[old_idx]["batch_id"] not in out
    assert f"📋 [BATCH DETAIL] {recent_bid}" in out
