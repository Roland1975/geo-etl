# tests/tool/test_TOOL_DEVEX_04_headless_exec.py
# VERSION ID: 01

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from tools.night_auditor import extract_active_inbox_questions, run_night_auditor


@patch("tools.night_auditor.subprocess.run")
def test_TOOL_DEVEX_04_inbox_short_circuit_and_headless_execution(
    mock_subproc: MagicMock,
    tmp_path: Path
) -> None:
    """
    [TOOL-DEVEX-04], [GLOBAL-ARC-4] & [GLOBAL-ARC-14] Validates that:
    1. An empty Night Inbox short-circuits without calling agy.
    2. Active missions trigger `agy`, write the Markdown report, freeze their mission YAML orders,
       and log every passed file in <run_dir>/night_audits/payload_manifest.log.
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

    night_audits_dir = run_dir / "night_audits"
    for fname in ("00_defaults.yaml", "01_mission_1.yaml", "05_inbox.yaml", "night_questions.md", "payload_manifest.log"):
        assert (night_audits_dir / fname).exists()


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

    mock_subproc.side_effect = subprocess.CalledProcessError(returncode=1, cmd=["agy"])

    with pytest.raises(subprocess.CalledProcessError):
        run_night_auditor(
            missions_str="mission_1",
            root_dir=tmp_path,
            settings_path=tmp_path / ".gemini" / "settings.json"
        )