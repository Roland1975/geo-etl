# tests/test_ORCH_BATCH_01_queue_hierarchy_and_5b_status.py
"""[ORCH-BATCH-01] Hermetic tests for 5B Option-1 naming, queue schemas, hierarchy, status stop-loss, and run discovery."""

from pathlib import Path
import shutil, subprocess
from typing import Any, Dict, List, Tuple
import pyarrow as pa, pyarrow.parquet as pq, pytest, yaml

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


def _make_state(bid: str, count: int = 1, slug_prefix: str = "recent_step") -> List[Dict[str, Any]]:
    return [{
        "seq": f"{i + 1:02d}", "source_id": f"{100 + i}", "slug": f"{slug_prefix}_{i:02d}", "status": "DONE",
        "inv_model": "gemini-4-neon-high", "run_model": "gemini-4-neon-high",
        "started_at": "2026-12-24 13:50:00", "ended_at": "2026-12-24 13:55:00", "duration_s": 300.0,
        "commit_sha": "abc1234", "exit_code": 0, "batch_path": f"data/batches/{bid}", "launch_command": "",
    } for i in range(count)]


def _setup_mini_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch | None = None, orphans: int = 0) -> Tuple[Path, Path]:
    repo, orch = tmp_path / "repo", tmp_path / "repo/orchestrator"
    (orch / "config/ini").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ORCH_ROOT / "config/agent_harness_contract.yaml", orch / "config/agent_harness_contract.yaml")
    shutil.copy2(ORCH_ROOT / "config/ini/orchestrator.ini", orch / "config/ini/orchestrator.ini")
    if monkeypatch is not None:
        store = tmp_path / "isolated_store"
        brain, convs = store / "brain", store / "conversations"
        brain.mkdir(parents=True, exist_ok=True)
        if orphans:
            convs.mkdir(parents=True, exist_ok=True); (convs / "active_000.db").write_bytes(b"")
            for i in range(orphans): (brain / f"orphan_{i:03d}").mkdir(exist_ok=True)
        monkeypatch.setenv("AGY_BRAIN_DIR", brain.as_posix())
        monkeypatch.setenv("GEO_ETL_IGNORE_LIVE_WORKER", "1")
    return repo, orch


def test_5b_option1_build_id_parsing_and_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies format_build_id, dual Option-1/legacy lot parsing, and build_id resolution precedence."""
    assert format_build_id(794, 334, 4) == "b0794-lot334.4" and format_build_id(0, 1, 0) == "b0000-lot1.0"
    for bad in ((True, 1, 0), (-1, 1, 0), (1, -2, 0), (1, 2, False)):
        with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"): format_build_id(*bad)  # type: ignore[arg-type]
    assert parse_lot_from_name("b0794-lot334.4__orchestrator__20261223_194048") == (334, 4)
    assert parse_lot_from_name("ISO_20261223_182804_lot334.0") == (334, 0) and parse_lot_from_name("ISO_20261223_182804_lot334") == (334, 0)
    assert parse_lot_from_name("not_a_lot_dir") is None
    monkeypatch.delenv("GEO_ETL_BUILD_ID", raising=False)
    repo = tmp_path / "bid_repo"; repo.mkdir()
    assert resolve_current_build_id(repo) == "b0000-lot0.0"
    for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@e.com"], ["git", "config", "user.name", "T"]):
        subprocess.run(cmd, cwd=str(repo), check=True)
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "b0100-lot10.0: [orchestrator] init"], cwd=str(repo), check=True)
    assert resolve_current_build_id(repo) == "b0100-lot10.0"
    batches = repo / "data/batches"; batches.mkdir(parents=True)
    q_row = _make_row("b0200-lot20.1__orchestrator__20261223_190000", 20, 1, status="DONE", queue_rank=100.0, build_id="b0200-lot20.1")
    pq.write_table(pa.Table.from_pylist([q_row], schema=BATCH_QUEUE_SCHEMA), batches / "batch_queue.parquet")
    assert resolve_current_build_id(repo) == "b0200-lot20.1"
    bdir = batches / "b0300-lot30.2__orchestrator__20261223_191000"; bdir.mkdir()
    (bdir / "batch_plan.yaml").write_text(yaml.safe_dump({"build_id": "b0300-lot30.2"}), encoding="utf-8")
    assert resolve_current_build_id(repo, batch_dir=bdir) == "b0300-lot30.2"
    monkeypatch.setenv("GEO_ETL_BUILD_ID", "b0999-lot99.9")
    assert resolve_current_build_id(repo, batch_dir=bdir) == "b0999-lot99.9"


def test_parquet_schemas_bootstrap_hierarchy_and_minor_detection(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies 29/13 Parquet schemas, Option-1/legacy bootstrap, Depth-First ordering, and minor detection."""
    assert len(BATCH_QUEUE_SCHEMA) == 29 and len(BATCH_STATE_SCHEMA) == 13
    repo, orch = _setup_mini_repo(tmp_path)
    batches = repo / "data/batches"
    opt1, leg = batches / "b0010-lot334.0__orchestrator__20261223_190000", batches / "ISO_20261223_180000_lot333.0"
    opt1.mkdir(parents=True); leg.mkdir(parents=True)
    (opt1 / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "orchestrator", "lot_minor": 0, "missions": [{"source_id": "084"}]}), encoding="utf-8")
    (leg / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "geo-etl", "lot_minor": 0, "missions": [{"source_id": "080"}]}), encoding="utf-8")
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    boot = tool.bootstrap_queue_from_batches()
    assert {r["batch_id"] for r in boot} == {opt1.name, leg.name} and tool.detect_next_lot_minor(334, q_rows=boot) == 1
    p1 = _make_row("b0001-lot10.0__orchestrator__20261223_190000", 10, 0, status="DONE", queue_rank=100.0)
    p2 = _make_row("b0002-lot11.0__orchestrator__20261223_190500", 11, 0, status="QUEUED", queue_rank=200.0)
    child = _make_row("b0003-lot10.1__orchestrator__20261223_190600", 10, 1, status="QUEUED", spawn_depth=1, parent_batch_id=p1["batch_id"])
    ordered = tool.order_queue_rows([p1, p2], insert_row=child)
    assert [r["batch_id"] for r in ordered] == [p1["batch_id"], child["batch_id"], p2["batch_id"]]
    head_row = _make_row("b0004-lot12.0__orchestrator__20261223_190700", 12, 0, status="QUEUED")
    assert [r["batch_id"] for r in tool.order_queue_rows(ordered, insert_row=head_row, head=True)] == [p1["batch_id"], head_row["batch_id"], child["batch_id"], p2["batch_id"]]
    after_row = _make_row("b0005-lot13.0__orchestrator__20261223_190800", 13, 0, status="QUEUED")
    assert [r["batch_id"] for r in tool.order_queue_rows(ordered, insert_row=after_row, after_batch_id=child["batch_id"])] == [p1["batch_id"], child["batch_id"], after_row["batch_id"], p2["batch_id"]]
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"):
        tool.order_queue_rows(ordered, insert_row=after_row, head=True, after_batch_id=p1["batch_id"])
    (batches / "b0011-lot334.2__orchestrator__20261223_191500").mkdir(); (batches / "ISO_20261223_192000_lot334.3").mkdir()
    assert tool.detect_next_lot_minor(334, q_rows=boot) == 4


def test_target_column_selectors_export_and_4096b_stop_loss(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies TARGET column resolution, multi-format selectors, report export, and <=4096B stop-loss."""
    repo, orch = _setup_mini_repo(tmp_path, monkeypatch)
    tool, batches = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo), repo / "data/batches"
    batches.mkdir(parents=True)
    b1_id, b2_id = "ISO_20261223_180000_lot331.0", "ISO_20261223_181000_lot332.0"
    (batches / b1_id).mkdir(); (batches / b1_id / "batch_plan.yaml").write_text(yaml.safe_dump({"target": "isfyou-builder"}), encoding="utf-8")
    rows: List[Dict[str, Any]] = [
        _make_row(b1_id, 331, 0, status="DONE", queue_rank=100.0, build_id="b0001-lot331.0"),
        _make_row(b2_id, 332, 0, status="DONE", queue_rank=200.0, build_id="b0002-lot332.0", launch_command='make batch-plan ids="050" target="orchestrator"'),
        *[_make_row(f"b{i + 3:04d}-lot{333 + i}.0__orchestrator__20261223_19{i:02d}00", 333 + i, 0, status="QUEUED", queue_rank=float((i + 3) * 100), build_id=f"b{i + 3:04d}-lot{333 + i}.0") for i in range(15)],
    ]
    tool.write_queue_parquet_atomic(rows)
    q_rows = tool.read_queue_rows()
    assert [r["lot"] for r in tool.resolve_batch_targets(rows[2]["batch_id"], rows=q_rows)] == [333]
    assert [r["lot"] for r in tool.resolve_batch_targets("b0004-lot334.0", rows=q_rows)] == [334]
    assert [r["lot"] for r in tool.resolve_batch_targets("332", rows=q_rows)] == [332]
    assert [r["lot"] for r in tool.resolve_batch_targets("331-333", rows=q_rows)] == [331, 332, 333]
    assert len(tool.resolve_batch_targets("345,", rows=q_rows)) == 3
    status_default = tool.render_batch_status()
    assert "TARGET" in status_default and len(status_default.encode("utf-8")) <= 4096
    status_sel = tool.render_batch_status(lot_query="331-333")
    assert "isfyou-builder" in status_sel and "orchestrator" in status_sel
    exp_txt = Path(tool.export_batch_reports(lot_query="331-332", output_path="tmp/test_export.txt")["output_file"]).read_text(encoding="utf-8")
    assert "TARGET" in exp_txt and "isfyou-builder" in exp_txt and "orchestrator" in exp_txt


def test_filesystem_run_discovery_triplet_and_dual_layout_guards(tmp_path: Path) -> None:
    """[ORCH-BATCH-01] Verifies replay_policy.run_discovery_paths triplet extraction, nested/flat runs, and collision guards."""
    repo, orch = _setup_mini_repo(tmp_path)
    for d in ("config/csv", "config/ini", "data/in/overture/manifests"): (repo / d).mkdir(parents=True)
    (repo / "config/csv/perimeters_toi_cfg.csv").write_text("toi_slug,label\nbrussels_ring2_res6,Brussels\nbenelux_fr_de,Corridor\n", encoding="utf-8")
    (repo / "config/ini/global_routing_cube.ini").write_text("[global]\noverture_release = active\nactive_toi = brussels_ring2_res6\noverture_source_dataset = brussels_ring2_res6\n", encoding="utf-8")
    (repo / "data/in/overture/manifests/overture_manifest.json").write_text('{"active_release": "2026-03-18.0"}\n', encoding="utf-8")
    nested_run = repo / "data/runs/iso/ISO_20261223T120000_active_brussels_ring2_res6_brussels_ring2_res6"; nested_run.mkdir(parents=True)
    flat_run = repo / "data/runs/INFRA_20261223T110000_2026-02-18.0_benelux_fr_de_benelux_fr_de"; flat_run.mkdir(parents=True)
    tool = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo)
    geo_spec = tool.resolve_target_spec(repo, target_ref="geo-etl", orchestrator_root=orch)
    assert tool.extract_run_triplet(nested_run, repo, target_spec=geo_spec) == ("2026-03-18.0", "brussels_ring2_res6", "brussels_ring2_res6")
    resolved_auto = tool.resolve_target_runs(None, target_spec=geo_spec)
    assert len(resolved_auto) == 1 and resolved_auto[0]["run_id"] == nested_run.name
    assert [r["run_id"] for r in tool.resolve_target_runs(f"{nested_run.name},{flat_run.name}", target_spec=geo_spec)] == [nested_run.name, flat_run.name]
    bad_run = repo / "data/runs/UNKNOWN_20261223T100000_x_y"; bad_run.mkdir()
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\]"): tool.resolve_target_runs(bad_run.name, target_spec=geo_spec)
    (repo / "data/runs" / nested_run.name).mkdir()
    with pytest.raises(ValueError, match=r"\[ORCH-BATCH-01\].*collision"): tool.resolve_target_runs(nested_run.name, target_spec=geo_spec)


def test_default_status_window_shows_recent_lots_over_old_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies IDLE default_window=7 shows lot114.0..lot120.0, excludes old failures, and cuts head on stop-loss."""
    repo, orch = _setup_mini_repo(tmp_path, monkeypatch)
    tool, batches = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo), repo / "data/batches"
    batches.mkdir(parents=True)
    rows = [
        _make_row(f"b{i:04d}-lot{i}.0__orchestrator__20261224_{i // 60:02d}{i % 60:02d}00", i, 0, status="FAILED" if i == 5 else ("ABORTED" if i == 6 else ("QUEUED" if i == 120 else "DONE")), queue_rank=float(i * 100), build_id=f"b{i:04d}-lot{i}.0")
        for i in range(1, 121)
    ]
    tool.write_queue_parquet_atomic(rows)
    recent_bid = rows[118]["batch_id"]; (batches / recent_bid).mkdir()
    pq.write_table(pa.Table.from_pylist(_make_state(recent_bid, count=1), schema=BATCH_STATE_SCHEMA), batches / recent_bid / "batch_state.parquet")
    out = tool.render_batch_status()
    assert len(out.encode("utf-8")) <= 4096 and f"📋 [BATCH DETAIL] {recent_bid}" in out
    for i in range(114, 121): assert f"lot{i}.0" in out
    assert "lot113.0" not in out and recent_bid in out and rows[119]["batch_id"] in out
    for old_idx in (4, 5): assert f"lot{old_idx + 1}.0" not in out and rows[old_idx]["batch_id"] not in out
    # Bulky detail forces IDLE stop-loss head cut (oldest lot114.0 dropped, newest lot120.0 preserved)
    pq.write_table(pa.Table.from_pylist(_make_state(recent_bid, count=14, slug_prefix="long_idle_step_slug_padding_0123456789"), schema=BATCH_STATE_SCHEMA), batches / recent_bid / "batch_state.parquet")
    out_trim = tool.render_batch_status()
    assert len(out_trim.encode("utf-8")) <= 4096 and "lot114.0" not in out_trim and "lot120.0" in out_trim


def test_running_anchored_window_compact_headers_and_headroom(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies RUNNING-anchored 7-row window (>8 QUEUED), compact queue headers/ts, detail full ts, and >=500B headroom."""
    repo, orch = _setup_mini_repo(tmp_path, monkeypatch)
    tool, batches = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo), repo / "data/batches"
    batches.mkdir(parents=True)
    statuses = ["DONE"] * 3 + ["RUNNING"] + ["QUEUED"] * 10
    rows = [_make_row(f"b{500 + i:04d}-lot{500 + i}.0__orchestrator__20261225_17{i:02d}00", 500 + i, 0, status=st, queue_rank=float((i + 1) * 100), build_id=f"b{500 + i:04d}-lot{500 + i}.0") for i, st in enumerate(statuses)]
    tool.write_queue_parquet_atomic(rows)
    run_bid = rows[3]["batch_id"]; (batches / run_bid).mkdir()
    pq.write_table(pa.Table.from_pylist(_make_state(run_bid, count=1), schema=BATCH_STATE_SCHEMA), batches / run_bid / "batch_state.parquet")
    out = tool.render_batch_status()
    q_part, d_part = out.split("📋 [BATCH DETAIL]", 1)
    assert len(out.encode("utf-8")) <= 3596
    for col in ("| MIS ", "| DUR_M ", "| PAS ", "12-23 19:05"): assert col in q_part
    for col in ("DURATION_M", "PASSES", "2026-12-24 13:50:00"): assert col in d_part
    for lot_n in range(503, 510): assert f"lot{lot_n}.0" in q_part
    for hidden in (500, 501, 502, 510, 513): assert f"lot{hidden}.0" not in q_part


def test_running_aware_stop_loss_and_brain_hygiene_preservation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """[ORCH-BATCH-01] Verifies RUNNING-aware stop-loss (mid-window head->tail, head-anchored tail-only, extreme fallback) preserves RUNNING and BRAIN HYGIENE."""
    repo, orch = _setup_mini_repo(tmp_path, monkeypatch, orphans=205)
    tool, batches = BatchSchedulerTool(orchestrator_root=orch, repo_root=repo), repo / "data/batches"
    batches.mkdir(parents=True)
    # (a) RUNNING mid-window (run_pos > 0): 4 DONE + 1 RUNNING + 2 QUEUED -> head cut then tail cut
    rows_mid = [_make_row(f"b{600 + i:04d}-lot{600 + i}.0__orchestrator__20261225_17{i:02d}00", 600 + i, 0, status=st, queue_rank=float((i + 1) * 100), build_id=f"b{600 + i:04d}-lot{600 + i}.0") for i, st in enumerate(["DONE"] * 4 + ["RUNNING"] + ["QUEUED"] * 2)]
    tool.write_queue_parquet_atomic(rows_mid)
    mid_bid = rows_mid[4]["batch_id"]; (batches / mid_bid).mkdir()
    pq.write_table(pa.Table.from_pylist(_make_state(mid_bid, count=15, slug_prefix="bulky_mid_window_detail_step_padding_0123456789"), schema=BATCH_STATE_SCHEMA), batches / mid_bid / "batch_state.parquet")
    out_mid = tool.render_batch_status()
    assert len(out_mid.encode("utf-8")) <= 4096 and "🧹 [BRAIN HYGIENE]" in out_mid
    assert "lot604.0" in out_mid and "lot600.0" not in out_mid and "lot606.0" not in out_mid
    # (b) RUNNING at head (run_pos == 0) + 10 QUEUED -> tail-only cut, RUNNING never masked
    rows_head = [_make_row(f"b{700 + i:04d}-lot{700 + i}.0__orchestrator__20261225_18{i:02d}00", 700 + i, 0, status=st, queue_rank=float((i + 1) * 100), build_id=f"b{700 + i:04d}-lot{700 + i}.0") for i, st in enumerate(["RUNNING"] + ["QUEUED"] * 10)]
    tool.write_queue_parquet_atomic(rows_head)
    head_bid = rows_head[0]["batch_id"]; (batches / head_bid).mkdir()
    pq.write_table(pa.Table.from_pylist(_make_state(head_bid, count=14, slug_prefix="bulky_head_window_detail_step_padding_0123456789"), schema=BATCH_STATE_SCHEMA), batches / head_bid / "batch_state.parquet")
    out_head = tool.render_batch_status()
    assert len(out_head.encode("utf-8")) <= 4096 and "🧹 [BRAIN HYGIENE]" in out_head
    assert "lot700.0" in out_head and "lot706.0" not in out_head
    # (c) Extreme fallback (>4096B even at 1 queue row) still preserves BRAIN HYGIENE <= 4096B
    pq.write_table(pa.Table.from_pylist(_make_state(head_bid, count=30, slug_prefix="extreme_fallback_detail_step_padding_0123456789"), schema=BATCH_STATE_SCHEMA), batches / head_bid / "batch_state.parquet")
    out_ext = tool.render_batch_status()
    assert len(out_ext.encode("utf-8")) <= 4096 and "🧹 [BRAIN HYGIENE]" in out_ext and "...\n🧹 [BRAIN HYGIENE]" in out_ext
