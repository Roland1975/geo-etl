# tests/test_ORCH_AGY_01_usage_and_brain_hygiene.py
"""[ORCH-AGY-01] Hermetic tests for Brain Store hygiene, safe orphan pruning, CLI guards, and /usage PII masking."""

import math, os, shutil, subprocess, time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

from tools.agy_hygiene_helpers import (
    DEFAULT_BRAIN_HYGIENE_WARN_THRESHOLD, DEFAULT_BRAIN_ORPHAN_MIN_AGE_HOURS,
    DEFAULT_BRAIN_ORPHAN_WARN_THRESHOLD, inspect_brain_store_dirs,
    prune_orphan_brain_dirs, resolve_brain_hygiene_config,
)
from tools.base_tool import resolve_orchestrator_root
from tools.batch_scheduler import BatchSchedulerTool
from tools.batch_scheduler_cli import run_cli
from tools.mixins.batch_scheduler import AgySettingsMixin, AgyUsageHygieneMixin

ORCH_ROOT: Path = resolve_orchestrator_root()


def _make_store(base: Path, conv_stems: List[str], brain_dirs: List[str]) -> Tuple[Path, Path]:
    conv_dir, brain_dir = base / "conversations", base / "brain"
    conv_dir.mkdir(parents=True, exist_ok=True); brain_dir.mkdir(parents=True, exist_ok=True)
    for stem in conv_stems:
        (conv_dir / f"{stem}.db").write_bytes(b"")
    for name in brain_dirs:
        (brain_dir / name).mkdir(exist_ok=True)
    return conv_dir, brain_dir


def _make_mini_repo(base: Path) -> Tuple[Path, Path]:
    repo, orch = base / "repo", base / "repo/orchestrator"
    (orch / "config/ini").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ORCH_ROOT / "config/agent_harness_contract.yaml", orch / "config/agent_harness_contract.yaml")
    shutil.copy2(ORCH_ROOT / "config/ini/orchestrator.ini", orch / "config/ini/orchestrator.ini")
    return repo, orch


def test_resolve_brain_hygiene_config_defaults_and_fail_fast() -> None:
    """[ORCH-AGY-01] Verifies INI defaults, 0.0 min_age boundary, missing-key KeyError, and invalid-value ValueError."""
    assert resolve_brain_hygiene_config() == {"warn_threshold": 250, "orphan_warn_threshold": 200, "min_age_hours": 24.0}
    assert (DEFAULT_BRAIN_HYGIENE_WARN_THRESHOLD, DEFAULT_BRAIN_ORPHAN_WARN_THRESHOLD, DEFAULT_BRAIN_ORPHAN_MIN_AGE_HOURS) == (250, 200, 24.0)

    valid_base: Dict[str, Any] = {
        "batch.brain_conversations_warn_threshold": 250,
        "batch.brain_orphan_warn_threshold": 200,
        "batch.brain_orphan_min_age_hours": 0.0,
    }
    assert resolve_brain_hygiene_config(valid_base)["min_age_hours"] == 0.0

    for missing_key in list(valid_base):
        with pytest.raises(KeyError, match=r"\[ORCH-AGY-01\]"):
            resolve_brain_hygiene_config({k: v for k, v in valid_base.items() if k != missing_key})

    for key in ("batch.brain_conversations_warn_threshold", "batch.brain_orphan_warn_threshold"):
        for bad_int in (0, -1, True, "250"):
            with pytest.raises(ValueError, match=r"\[ORCH-AGY-01\]"):
                resolve_brain_hygiene_config({**valid_base, key: bad_int})

    for bad_age in (-0.5, False, float("nan"), float("inf")):
        with pytest.raises(ValueError, match=r"\[ORCH-AGY-01\]"):
            resolve_brain_hygiene_config({**valid_base, "batch.brain_orphan_min_age_hours": bad_age})


def test_inspect_brain_store_set_difference_thresholds_and_pii_hygiene(tmp_path: Path) -> None:
    """[ORCH-AGY-01] Verifies exact set difference, symlink/file exclusion, 4 warning modes, missing convs, and PII safety."""
    conv_dir, brain_dir = _make_store(tmp_path / "set_case", ["c1", "c2", "c3"], ["c1", "o1", "o2"])
    (brain_dir / "stray_file.txt").write_text("ignore", encoding="utf-8")
    ext_dir, ext_db = tmp_path / "ext_dir", tmp_path / "ext.db"
    ext_dir.mkdir(); ext_db.write_bytes(b"")
    os.symlink(ext_dir, brain_dir / "sym_brain"); os.symlink(ext_db, conv_dir / "sym_conv.db")

    res_none = AgyUsageHygieneMixin.inspect_brain_store_hygiene(brain_dir=brain_dir, warn_threshold=5, orphan_warn_threshold=5)
    assert (res_none["count_scope"], res_none["conversations_count"], res_none["brain_dirs_count"], res_none["orphan_brain_dirs"]) == ("conversations_db", 3, 3, 2)
    assert res_none["needs_clean"] is False and res_none["warning"] is None

    res_conv = inspect_brain_store_dirs(brain_dir=brain_dir, warn_threshold=2, orphan_warn_threshold=5)
    assert res_conv["needs_clean"] is True and "make batch-agy-clean" in str(res_conv["warning"]) and "prune_orphans=1" not in str(res_conv["warning"])

    res_orph = inspect_brain_store_dirs(brain_dir=brain_dir, warn_threshold=5, orphan_warn_threshold=1)
    assert res_orph["needs_clean"] is True and "orphan brain dirs" in str(res_orph["warning"]) and "prune_orphans=1" in str(res_orph["warning"])

    res_both = inspect_brain_store_dirs(brain_dir=brain_dir, warn_threshold=2, orphan_warn_threshold=1)
    assert res_both["needs_clean"] is True and "AGY convs" in str(res_both["warning"]) and "orphan brain dirs" in str(res_both["warning"]) and "prune_orphans=1" in str(res_both["warning"])

    for warn_txt in (str(res_conv["warning"]), str(res_orph["warning"]), str(res_both["warning"])):
        assert "@" not in warn_txt and str(Path.home()) not in warn_txt and str(tmp_path) not in warn_txt

    no_conv_brain = tmp_path / "no_convs/brain"
    (no_conv_brain / "b1").mkdir(parents=True); (no_conv_brain / "b2").mkdir(parents=True)
    res_no_conv = inspect_brain_store_dirs(brain_dir=no_conv_brain, warn_threshold=10, orphan_warn_threshold=10)
    assert (res_no_conv["count_scope"], res_no_conv["conversations_count"], res_no_conv["brain_dirs_count"], res_no_conv["orphan_brain_dirs"]) == ("brain_dirs", 2, 2, 0)


def test_render_batch_status_emits_brain_hygiene_warning_under_4096b(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[ORCH-AGY-01] Verifies BatchSchedulerTool.render_batch_status emits Brain Hygiene alert within 4096-byte stop-loss."""
    repo, orch = _make_mini_repo(tmp_path)
    _, brain_dir = _make_store(tmp_path / "status_store", ["active_000"], [f"orphan_{i:03d}" for i in range(201)])
    monkeypatch.setenv("AGY_BRAIN_DIR", str(brain_dir))

    out = BatchSchedulerTool(repo_root=repo, orchestrator_root=orch).render_batch_status()
    assert "🧹 [BRAIN HYGIENE]" in out and "orphan brain dirs" in out and "prune_orphans=1" in out
    assert len(out.encode("utf-8")) <= 4096


def test_prune_orphan_brain_dirs_and_cli_safety_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    """[ORCH-AGY-01] Verifies dry-run, live-worker Fail-Fast, aged orphan pruning, symlink safety, and CLI AWS isolation."""
    missing_brain = tmp_path / "missing_convs/brain"
    missing_brain.mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match=r"\[ORCH-AGY-01\]"):
        prune_orphan_brain_dirs(brain_dir=missing_brain, dry_run=True)

    for bad_pid in (0, -1, True):
        with pytest.raises(ValueError, match=r"\[ORCH-AGY-01\]"):
            prune_orphan_brain_dirs(brain_dir=missing_brain, dry_run=True, active_worker_pid=bad_pid)  # type: ignore[arg-type]

    now = time.time()
    old_ts, recent_ts = now - 48.0 * 3600.0, now - 600.0
    _, brain_dir = _make_store(tmp_path / "helper_store", ["active_1"], ["active_1", "old_orphan", "recent_orphan"])
    (brain_dir / "note.txt").write_text("keep", encoding="utf-8")
    ext_target = tmp_path / "ext_target"
    ext_target.mkdir(); (ext_target / "sentinel.txt").write_text("safe", encoding="utf-8")
    os.symlink(ext_target, brain_dir / "sym_orphan")
    os.utime(brain_dir / "active_1", (old_ts, old_ts)); os.utime(brain_dir / "old_orphan", (old_ts, old_ts))
    os.utime(brain_dir / "recent_orphan", (recent_ts, recent_ts))

    dry = prune_orphan_brain_dirs(brain_dir=brain_dir, min_age_hours=24.0, dry_run=True, active_worker_pid=os.getpid(), now_ts=now)
    assert dry["status"] == "DRY_RUN" and dry["pruned_count"] == 0 and dry["blocked_by_active_worker"] is True
    assert dry["candidates"] == ["old_orphan"] and dry["skipped_recent"] == 1 and dry["skipped_symlinks"] == 1
    assert (brain_dir / "old_orphan").is_dir()

    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\]"):
        prune_orphan_brain_dirs(brain_dir=brain_dir, min_age_hours=24.0, dry_run=False, active_worker_pid=os.getpid(), now_ts=now)
    assert (brain_dir / "old_orphan").is_dir()

    real = prune_orphan_brain_dirs(brain_dir=brain_dir, min_age_hours=24.0, dry_run=False, active_worker_pid=None, now_ts=now)
    assert real["status"] == "OK" and real["pruned_count"] == 1 and real["pruned"] == ["old_orphan"] and real["skipped_symlinks"] == 1
    assert not (brain_dir / "old_orphan").exists() and (brain_dir / "active_1").is_dir()
    assert (brain_dir / "recent_orphan").is_dir() and (brain_dir / "note.txt").is_file()
    assert (brain_dir / "sym_orphan").is_symlink() and (ext_target / "sentinel.txt").read_text(encoding="utf-8") == "safe"

    # CLI run_cli integration with live batch_active.pid guard, dry-run, and AWS-isolated real execution
    repo, orch = _make_mini_repo(tmp_path / "cli_case")
    batches_dir = repo / "data/batches"; batches_dir.mkdir(parents=True)
    _, cli_brain = _make_store(tmp_path / "cli_store", ["active_cli"], ["active_cli", "old_cli", "recent_cli"])
    cli_ext = tmp_path / "cli_ext"
    cli_ext.mkdir(); (cli_ext / "keep.txt").write_text("ok", encoding="utf-8")
    os.symlink(cli_ext, cli_brain / "sym_cli")
    os.utime(cli_brain / "old_cli", (old_ts, old_ts)); os.utime(cli_brain / "recent_cli", (recent_ts, recent_ts))

    sub_calls: List[Dict[str, Any]] = []

    def _fake_subproc(cmd: List[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        sub_calls.append({"cmd": cmd, "env": kwargs.get("env", {})})
        return subprocess.CompletedProcess(cmd, 0, stdout="cleaned 1", stderr="")

    monkeypatch.setattr(AgySettingsMixin, "_resolve_agy_binary", staticmethod(lambda: "/fake/agy"))
    monkeypatch.setattr(subprocess, "run", _fake_subproc)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA" + "1234567890ABCDEF")

    pid_file = batches_dir / "batch_active.pid"
    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    base_argv = ["agy-clean", "--prune-orphan-brains", "--min-age-hours", "24", "--brain-dir", str(cli_brain), "--repo-root", str(repo), "--orchestrator-root", str(orch)]

    assert run_cli([*base_argv, "--dry-run"]) == 0
    out_dry = capsys.readouterr().out
    assert "🧹 [AGY-CLEAN] status=DRY_RUN" in out_dry and "🧹 [ORPHAN-PRUNE] status=DRY_RUN" in out_dry and "blocked_by_active_worker=True" in out_dry
    assert sub_calls == [] and (cli_brain / "old_cli").is_dir()

    with pytest.raises(RuntimeError, match=r"\[ORCH-AGY-01\]"):
        run_cli(base_argv)
    assert sub_calls == [] and (cli_brain / "old_cli").is_dir()

    pid_file.unlink()
    assert run_cli(base_argv) == 0
    out_ok = capsys.readouterr().out
    assert "🧹 [AGY-CLEAN] status=OK" in out_ok and "🧹 [ORPHAN-PRUNE] status=OK" in out_ok and len(sub_calls) == 1
    c_env = sub_calls[0]["env"]
    assert "AWS_ACCESS_KEY_ID" not in c_env and c_env["AWS_SHARED_CREDENTIALS_FILE"] == "/dev/null" and c_env["AWS_CONFIG_FILE"] == "/dev/null" and c_env["AWS_EC2_METADATA_DISABLED"] == "true"
    assert not (cli_brain / "old_cli").exists() and (cli_brain / "active_cli").is_dir() and (cli_brain / "recent_cli").is_dir()
    assert (cli_brain / "sym_cli").is_symlink() and (cli_ext / "keep.txt").is_file()


def test_format_usage_summary_structured_payloads_and_pii_redaction() -> None:
    """[ORCH-AGY-01] Verifies JSON /usage formatting across 3 schemas, NaN/bool/epoch handling, and PII stripping."""
    non_dict_samples: Tuple[Any, ...] = (None, [], "plain", 123)
    for non_dict in non_dict_samples:
        assert AgyUsageHygieneMixin.format_usage_summary(non_dict) == ""

    top_payload: Dict[str, Any] = {
        "groups": [
            {
                "name": "Models & Quota Pro",
                "buckets": [
                    {"name": "Models & Quota 5h", "remaining_fraction": 0.75, "reset_time": "2026-12-25T10:00:00Z"},
                    {"name": "bool_bkt", "remaining_fraction": True, "reset_time": "1970-01-01T00:00:00Z"},
                    {"name": "nan_bkt", "remaining_fraction": math.nan},
                    {"name": "user@example.com", "remaining_fraction": 0.5},
                ],
            },
            {"name": "Account: admin", "buckets": [{"name": "hidden", "remaining_fraction": 0.9}]},
        ]
    }
    s_top = AgyUsageHygieneMixin.format_usage_summary(top_payload)
    assert "Quota Pro | Quota 5h: 75% (remaining_fraction=0.7500) | reset=2026-12-25T10:00:00Z" in s_top
    assert "Quota Pro | bool_bkt: N/A" in s_top and "1970-01-01T00:00:00Z" not in s_top and "Quota Pro | nan_bkt: N/A" in s_top
    assert "Models & Quota" not in s_top and "user@example.com" not in s_top and "Account:" not in s_top

    s_data = AgyUsageHygieneMixin.format_usage_summary({"data": {"groups": [{"title": "Tier", "buckets": [{"window": "1d", "remaining_fraction": 0.5}]}]}})
    s_cmd = AgyUsageHygieneMixin.format_usage_summary({"command": {"data": {"groups": [{"label": "Cmd", "buckets": [{"label": "w", "remaining_fraction": 1.0}]}]}}})
    assert "Tier | 1d: 50% (remaining_fraction=0.5000)" in s_data and "Cmd | w: 100% (remaining_fraction=1.0000)" in s_cmd
    assert AgyUsageHygieneMixin.format_usage_summary({"response": "Account: secret\nModels & Quota\ncontact alice@corp.io\nRemaining: 80%\n"}) == "Remaining: 80%"
