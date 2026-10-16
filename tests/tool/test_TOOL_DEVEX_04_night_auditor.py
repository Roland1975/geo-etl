# tests/tool/test_TOOL_DEVEX_04_night_auditor.py
# VERSION ID: 04

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from tools.night_auditor import (
    DEFAULT_AGY_MODEL,
    _ensure_high_thinking_settings,
    build_mission_payload,
    extract_active_inbox_questions,
    resolve_target_run_dir,
    run_night_auditor,
)


def test_TOOL_DEVEX_04_ensure_high_thinking_settings_idempotent(tmp_path: Path) -> None:
    """
    [TOOL-DEVEX-04] Validates that _ensure_high_thinking_settings idempotently configures
    both default high-effort models (gemini-4-argon-high) and lightweight test models
    (gemini-3.8-flash-low with effort="low") without overwriting existing OAuth keys.
    """
    settings_file = tmp_path / ".gemini" / "settings.json"
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    initial_payload = {
        "selectedAuthType": "oauth-personal",
        "oauth": {"refresh_token": "ultra_oauth_secret_token"},
        "theme": "Dark"
    }
    settings_file.write_text(json.dumps(initial_payload), encoding="utf-8")

    _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="high", settings_path=settings_file)
    _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="high", settings_path=settings_file)

    updated = json.loads(settings_file.read_text(encoding="utf-8"))
    assert updated["selectedAuthType"] == "oauth-personal"
    assert updated["oauth"]["refresh_token"] == "ultra_oauth_secret_token"
    assert updated["model"] == "gemini-4-argon-high"
    assert updated["effort"] == "high"
    assert updated["temperature"] == 0.1
    assert updated["thinkingConfig"] == {"includeThoughts": False, "thinkingLevel": "HIGH"}

    _ensure_high_thinking_settings(model="gemini-3.8-flash-low", effort="low", settings_path=settings_file)
    updated_low = json.loads(settings_file.read_text(encoding="utf-8"))
    assert updated_low["model"] == "gemini-3.8-flash-low"
    assert updated_low["effort"] == "low"
    assert updated_low["thinkingConfig"] == {"includeThoughts": False, "thinkingLevel": "LOW"}

    with pytest.raises(ValueError, match="Invalid effort level"):
        _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="invalid_level", settings_path=settings_file)


def test_TOOL_DEVEX_04_resolve_latest_run_and_payload_assembly(tmp_path: Path) -> None:
    """
    [TOOL-DEVEX-04] Validates automatic detection of the latest ISO_* run directory
    and context payload assembly across missions 1 to 4.
    """
    runs_dir = tmp_path / "data" / "runs"
    old_run = runs_dir / "ISO_20261015T120000"
    latest_run = runs_dir / "ISO_20261016T220000"
    old_run.mkdir(parents=True)
    latest_run.mkdir(parents=True)

    resolved = resolve_target_run_dir(None, runs_base_dir=runs_dir)
    assert resolved == latest_run

    (tmp_path / "meta_prompt.yaml").write_text("# meta_prompt\n", encoding="utf-8")
    (latest_run / "dag_routing_audit.txt").write_text("ACTIVE DAG AUDIT\n", encoding="utf-8")
    (latest_run / "execution.log").write_text("INFO | 📊 [ctx] stage completed | geo-etl: 12.0% CPU\n", encoding="utf-8")

    s_sem = latest_run / "00_ingest_overture_transit"
    s_sem.mkdir()
    (s_sem / "audit_ingest_overture_transit.yaml").write_text("places_place:\n  total_rows: 42\n", encoding="utf-8")

    s_spat = latest_run / "31_build_isochrones"
    s_spat.mkdir()
    (s_spat / "audit_build_isochrones.yaml").write_text("matrix: []\n", encoding="utf-8")
    (s_spat / "audit_build_isochrones.txt").write_text("=== GEO ETL AUDIT REPORT ===\n", encoding="utf-8")

    p1 = build_mission_payload("mission_1", latest_run, root_dir=tmp_path)
    assert "ACTIVE DAG AUDIT" in p1
    assert "places_place:" in p1
    assert "geo-etl: 12.0% CPU" in p1

    p2 = build_mission_payload("mission_2", latest_run, root_dir=tmp_path)
    assert "=== GEO ETL AUDIT REPORT ===" in p2
    assert "matrix: []" in p2


@patch("tools.night_auditor.subprocess.run")
def test_TOOL_DEVEX_04_inbox_short_circuit_and_headless_execution(
    mock_subproc: MagicMock,
    tmp_path: Path
) -> None:
    """
    [TOOL-DEVEX-04] & [GLOBAL-ARC-14] Validates that:
    1. An empty Night Inbox (containing only HTML comments and headings) short-circuits without calling agy.
    2. An active Night Inbox triggers `agy` with the requested `--model` and `--effort` and writes the Markdown report.
    """
    run_dir = tmp_path / "data" / "runs" / "ISO_20261016T230000"
    run_dir.mkdir(parents=True)
    (tmp_path / "meta_prompt.yaml").write_text("# meta_prompt\n", encoding="utf-8")
    settings_file = tmp_path / ".gemini" / "settings.json"
    inbox_file = tmp_path / "docs" / "night_questions.md"
    inbox_file.parent.mkdir(parents=True)

    inbox_file.write_text(
        "# docs/night_questions.md\n<!-- comment only -->\n## Active Questions\n",
        encoding="utf-8"
    )
    assert extract_active_inbox_questions(inbox_file) == ""

    reports_empty = run_night_auditor(
        missions_str="inbox",
        root_dir=tmp_path,
        settings_path=settings_file,
        inbox_path=inbox_file
    )
    assert reports_empty == []
    assert mock_subproc.call_count == 0

    inbox_file.write_text(
        "# docs/night_questions.md\n## Active Questions\n- How can we optimize Z-Order range skipping in compute_metrics?\n",
        encoding="utf-8"
    )
    mock_subproc.return_value = MagicMock(stdout="# Deep Architectural Answer\nValidated [GLOBAL-ARC-50].")

    reports_active = run_night_auditor(
        missions_str="mission_1,inbox",
        model="gemini-3.8-flash-low",
        effort="low",
        root_dir=tmp_path,
        settings_path=settings_file,
        inbox_path=inbox_file
    )
    assert len(reports_active) == 2
    assert mock_subproc.call_count == 2

    first_cmd = mock_subproc.call_args_list[0][0][0]
    assert first_cmd[0].endswith("agy")
    assert "--disable-slash-commands" in first_cmd
    assert "--dangerously-skip-permissions" in first_cmd
    effort_idx = first_cmd.index("--effort")
    assert first_cmd[effort_idx + 1] == "low"
    model_idx = first_cmd.index("--model")
    assert first_cmd[model_idx + 1] == "gemini-3.8-flash-low"
    assert "-p" in first_cmd
    assert first_cmd[-1].startswith("/NIGHT_AUDIT")
    assert "geo_etl_night_audit_payload.txt" in first_cmd[-1]

    inbox_report = run_dir / "night_audits" / "05_night_inbox_answers.md"
    assert inbox_report.exists()
    assert "[GLOBAL-ARC-50]" in inbox_report.read_text(encoding="utf-8")


@patch("tools.night_auditor.subprocess.run")
def test_TOOL_DEVEX_04_fail_fast_on_agy_cli_error(
    mock_subproc: MagicMock,
    tmp_path: Path
) -> None:
    """
    [GLOBAL-ARC-27] Validates Fail-Fast exception bubbling when the agy CLI binary returns a non-zero exit code.
    """
    run_dir = tmp_path / "data" / "runs" / "ISO_20261016T235900"
    run_dir.mkdir(parents=True)
    (tmp_path / "meta_prompt.yaml").write_text("# meta_prompt\n", encoding="utf-8")
    settings_file = tmp_path / ".gemini" / "settings.json"

    mock_subproc.side_effect = subprocess.CalledProcessError(returncode=1, cmd=["agy"])

    with pytest.raises(subprocess.CalledProcessError):
        run_night_auditor(
            missions_str="mission_1",
            root_dir=tmp_path,
            settings_path=settings_file
        )