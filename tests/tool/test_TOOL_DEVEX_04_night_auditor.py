# tests/tool/test_TOOL_DEVEX_04_night_auditor.py
# VERSION ID: 10

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
from config.settings import CONFIG
from steps.utils_execution import get_stage_run_dir

from tools.export_codebase import build_active_exclusions, is_dynamically_excluded
from tools.night_auditor import (
    DEFAULT_AGY_MODEL,
    DEFAULT_MISSIONS_DIR,
    _ensure_high_thinking_settings,
    build_mission_payload,
    extract_active_inbox_questions,
    load_night_missions_contract,
    resolve_target_run_dir,
    run_night_auditor,
)


def test_TOOL_DEVEX_04_ssot_contract_and_fractal_limits() -> None:
    """
    [TOOL-DEVEX-04], [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Validates that config/nights_missions/*.yaml
    is structured into distinct fractal files, loaded as SSOT with immutable stage primary key 'id's,
    and enforces fractal line limits (< 180 lines) across tools/night_auditor.py and tools/utils_night_auditor.py.
    """
    assert not Path("config/night_missions.yaml").exists(), (
        "Legacy monolithic config/night_missions.yaml must be removed in favor of config/nights_missions/*.yaml."
    )
    assert DEFAULT_MISSIONS_DIR.exists() and DEFAULT_MISSIONS_DIR.is_dir()

    expected_files = {
        "00_defaults.yaml",
        "01_mission_1.yaml",
        "02_mission_2.yaml",
        "03_mission_3.yaml",
        "04_mission_4.yaml",
        "05_inbox.yaml",
    }
    actual_files = {p.name for p in DEFAULT_MISSIONS_DIR.glob("*.yaml")}
    assert expected_files.issubset(actual_files)

    contract = load_night_missions_contract()
    assert contract["defaults"]["model"] == DEFAULT_AGY_MODEL
    assert contract["defaults"]["effort"] == "high"
    assert set(contract["missions"].keys()) == {"mission_1", "mission_2", "mission_3", "mission_4", "inbox"}

    for m_id, m_cfg in contract["missions"].items():
        assert m_id in contract["_source_files"]
        for stage_id in m_cfg["stages"]:
            assert not stage_id[0].isdigit(), (
                f"[PRIMARY_KEY_ID_NOMENCLATURE] Mission '{m_id}' stage '{stage_id}' must not contain an idx prefix."
            )

    for mod_path in (Path("tools/night_auditor.py"), Path("tools/utils_night_auditor.py")):
        assert mod_path.exists(), f"Missing fractal module: {mod_path.as_posix()}"
        line_count = len(mod_path.read_text(encoding="utf-8").splitlines())
        assert line_count < 180, (
            f"[FRACTAL_ARCHITECTURE] {mod_path.as_posix()} has {line_count} lines (ceiling: 180)."
        )


def test_TOOL_DEVEX_04_export_codebase_modes() -> None:
    """
    Validates the 3 export_codebase modes:
    1. Default Lean Mode: excludes tools/templates/*, README.md, docs/guides/*, and *.yaml.
    2. YAML Mode (include_yaml=True): includes *.yaml, still excludes tools/templates/*, README.md, docs/guides/*.
    3. Full Mode (include_all=True): includes all files unless explicitly passed in --excl.
    """
    lean_excl = build_active_exclusions("", include_yaml=False, include_all=False)
    assert is_dynamically_excluded("tools/templates/pipeline.html.j2", lean_excl) is True
    assert is_dynamically_excluded("README.md", lean_excl) is True
    assert is_dynamically_excluded("docs/guides/01_bare_metal_and_dood.md", lean_excl) is True
    assert is_dynamically_excluded("docs/v1.10/yaml/specs/01_global_arc_core.yaml", lean_excl) is True
    assert is_dynamically_excluded("config/contracts/contract_map_res8_cube.yaml", lean_excl) is True
    assert is_dynamically_excluded("core/engine.py", lean_excl) is False

    yaml_excl = build_active_exclusions("", include_yaml=True, include_all=False)
    assert is_dynamically_excluded("tools/templates/pipeline.html.j2", yaml_excl) is True
    assert is_dynamically_excluded("README.md", yaml_excl) is True
    assert is_dynamically_excluded("docs/guides/01_bare_metal_and_dood.md", yaml_excl) is True
    assert is_dynamically_excluded("docs/v1.10/yaml/specs/01_global_arc_core.yaml", yaml_excl) is False
    assert is_dynamically_excluded("config/contracts/contract_map_res8_cube.yaml", yaml_excl) is False

    all_excl = build_active_exclusions("", include_yaml=False, include_all=True)
    assert is_dynamically_excluded("tools/templates/pipeline.html.j2", all_excl) is False
    assert is_dynamically_excluded("README.md", all_excl) is False
    assert is_dynamically_excluded("docs/guides/01_bare_metal_and_dood.md", all_excl) is False
    assert is_dynamically_excluded("docs/v1.10/yaml/specs/01_global_arc_core.yaml", all_excl) is False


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
    and Data-Driven context payload assembly across missions 1 and 2 (execution_<run_id>.log, TXT & Cube reports).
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
    (latest_run / f"execution_{latest_run.name}.log").write_text(
        "INFO | 📊 [ctx] stage completed | geo-etl: 12.0% CPU\n", encoding="utf-8"
    )

    s_sem = get_stage_run_dir(CONFIG, latest_run, "ingest_overture_transit")
    s_sem.mkdir(parents=True, exist_ok=True)
    (s_sem / "audit_ingest_overture_transit.yaml").write_text("places_place:\n  total_rows: 42\n", encoding="utf-8")

    s_spat = get_stage_run_dir(CONFIG, latest_run, "build_isochrones")
    s_spat.mkdir(parents=True, exist_ok=True)
    (s_spat / "audit_build_isochrones.yaml").write_text("matrix: []\n", encoding="utf-8")
    (s_spat / "audit_schema_build_isochrones.txt").write_text("=== GEO ETL AUDIT REPORT ===\n", encoding="utf-8")
    (s_spat / "audit_samples_build_isochrones.txt").write_text("=== GEO ETL SAMPLES REPORT ===\n", encoding="utf-8")

    s_red = get_stage_run_dir(CONFIG, latest_run, "reduce_res8_reports")
    s_red.mkdir(parents=True, exist_ok=True)
    (s_red / "00_datamart_res8_cube_summary_res9.txt").write_text("MAP-REDUCE CUBE SUMMARY\n", encoding="utf-8")
    (s_red / "report_topology_face_to_face.txt").write_text("STAGE : topology_face_to_face\n", encoding="utf-8")

    p1 = build_mission_payload("mission_1", latest_run, root_dir=tmp_path)
    assert "ACTIVE DAG AUDIT" in p1
    assert "places_place:" in p1
    assert f"FILE : execution_{latest_run.name}.log" in p1
    assert "geo-etl: 12.0% CPU" in p1
    assert "MAP-REDUCE CUBE SUMMARY" in p1

    p2 = build_mission_payload("mission_2", latest_run, root_dir=tmp_path)
    assert "=== GEO ETL AUDIT REPORT ===" in p2
    assert "=== GEO ETL SAMPLES REPORT ===" in p2
    assert "matrix: []" in p2
    assert "MAP-REDUCE CUBE SUMMARY" in p2
    assert "STAGE : topology_face_to_face" in p2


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
    assert (night_audits_dir / "00_defaults.yaml").exists()
    assert (night_audits_dir / "01_mission_1.yaml").exists()
    assert (night_audits_dir / "05_inbox.yaml").exists()
    assert (night_audits_dir / "night_questions.md").exists()
    assert (night_audits_dir / "payload_manifest.log").exists()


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