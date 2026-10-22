# tests/tool/test_TOOL_DEVEX_04_night_auditor.py
# VERSION ID: 15

import json
from pathlib import Path
import pytest

from config.settings import CONFIG
from core.utils_logging_cli import get_latest_doc_version
from steps.utils_execution import get_stage_run_dir
from tools.export_codebase import (
    build_active_exclusions,
    export_codebase,
    is_dynamically_excluded,
    is_dynamically_included,
)
from tools.night_auditor import (
    DEFAULT_AGY_MODEL,
    DEFAULT_MISSIONS_DIR,
    _ensure_high_thinking_settings,
    build_mission_payload,
    load_night_missions_contract,
    resolve_target_run_dir,
)
from tools.sync_headers import validate_file_header


def test_TOOL_DEVEX_04_ssot_contract_and_fractal_limits() -> None:
    """
    [TOOL-DEVEX-04], [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Validates that config/nights_missions/*.yaml
    is structured into distinct fractal files, loaded as SSOT with immutable stage primary key 'id's,
    and enforces fractal line limits (< 180 lines) across tools/night_auditor.py and tools/utils_night_auditor.py.
    """
    assert not Path("config/night_missions.yaml").exists()
    assert DEFAULT_MISSIONS_DIR.exists() and DEFAULT_MISSIONS_DIR.is_dir()

    expected_files = {
        "00_defaults.yaml", "01_mission_1.yaml", "02_mission_2.yaml",
        "03_mission_3.yaml", "04_mission_4.yaml", "05_inbox.yaml",
    }
    assert expected_files.issubset({p.name for p in DEFAULT_MISSIONS_DIR.glob("*.yaml")})

    contract = load_night_missions_contract()
    assert contract["defaults"]["model"] == DEFAULT_AGY_MODEL and contract["defaults"]["effort"] == "high"
    assert set(contract["missions"].keys()) == {"mission_1", "mission_2", "mission_3", "mission_4", "inbox"}

    for m_id, m_cfg in contract["missions"].items():
        assert m_id in contract["_source_files"]
        for stage_id in m_cfg["stages"]:
            assert not stage_id[0].isdigit()

    for mod_path in (Path("tools/night_auditor.py"), Path("tools/utils_night_auditor.py")):
        assert mod_path.exists()
        line_count = len(mod_path.read_text(encoding="utf-8").splitlines())
        assert line_count < 180, f"[FRACTAL_ARCHITECTURE] {mod_path.as_posix()} has {line_count} lines (ceiling: 180)."


def test_TOOL_DEVEX_04_export_codebase_modes_and_header_validation() -> None:
    """
    Validates Lean, YAML, Full, and --inc / --excl modes of export_codebase.py,
    verifies compact output (zero 40-char '====\\nFILE :' banners), and checks Fail-Fast header validation.
    """
    lean_excl = build_active_exclusions("", include_yaml=False, include_all=False)
    assert is_dynamically_excluded("tools/templates/pipeline.html.j2", lean_excl) is True
    assert is_dynamically_excluded("README.md", lean_excl) is True
    assert is_dynamically_excluded("docs/guides/01_bare_metal_and_dood.md", lean_excl) is True
    assert is_dynamically_excluded("docs/v1.21/yaml/specs/global_arc/GLOBAL_ARC_01.yaml", lean_excl) is True
    assert is_dynamically_excluded("config/contracts/contract_map_res8_cube.yaml", lean_excl) is True
    assert is_dynamically_excluded("core/engine.py", lean_excl) is False

    yaml_excl = build_active_exclusions("", include_yaml=True, include_all=False)
    assert is_dynamically_excluded("tools/templates/pipeline.html.j2", yaml_excl) is True
    assert is_dynamically_excluded("docs/v1.21/yaml/specs/global_arc/GLOBAL_ARC_01.yaml", yaml_excl) is False

    all_excl = build_active_exclusions("", include_yaml=False, include_all=True)
    assert is_dynamically_excluded("tools/templates/pipeline.html.j2", all_excl) is False
    assert is_dynamically_excluded("README.md", all_excl) is False

    inc_pats = ["core/engine.py", "tests/reg/*"]
    assert is_dynamically_included("core/engine.py", inc_pats) is True
    assert is_dynamically_included("tests/reg/test_REG_WIDE_01_res10_res11.py", inc_pats) is True
    assert is_dynamically_included("executors/base_executor.py", inc_pats) is False

    with pytest.raises(ValueError, match="Fail-Fast Header Violation"):
        validate_file_header("core/dummy.py", "import os\nprint('missing header')\n")

    with pytest.raises(ValueError, match="Duplicate Header Violation"):
        validate_file_header("core/dummy.py", "# core/dummy.py\n# VERSION ID: 01\nx = 1\n# VERSION ID: 02\n")

    ver = get_latest_doc_version()
    export_codebase(ver, inc_str="core/engine.py")
    export_txt = Path(f"data/export_geo-etl_full_{ver}.txt").read_text(encoding="utf-8")
    assert f"{'=' * 40}\nFILE :" not in export_txt
    assert "# core/engine.py\n# VERSION ID:" in export_txt


def test_TOOL_DEVEX_04_ensure_high_thinking_settings_idempotent(tmp_path: Path) -> None:
    settings_file = tmp_path / ".gemini" / "settings.json"
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    settings_file.write_text(json.dumps({
        "selectedAuthType": "oauth-personal",
        "oauth": {"refresh_token": "ultra_oauth_secret_token"},
        "theme": "Dark"
    }), encoding="utf-8")

    _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="high", settings_path=settings_file)
    _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="high", settings_path=settings_file)

    updated = json.loads(settings_file.read_text(encoding="utf-8"))
    assert updated["selectedAuthType"] == "oauth-personal"
    assert updated["oauth"]["refresh_token"] == "ultra_oauth_secret_token"
    assert updated["model"] == "gemini-4-argon-high" and updated["effort"] == "high"
    assert updated["thinkingConfig"] == {"includeThoughts": False, "thinkingLevel": "HIGH"}

    _ensure_high_thinking_settings(model="gemini-3.8-flash-low", effort="low", settings_path=settings_file)
    updated_low = json.loads(settings_file.read_text(encoding="utf-8"))
    assert updated_low["model"] == "gemini-3.8-flash-low" and updated_low["effort"] == "low"
    assert updated_low["thinkingConfig"] == {"includeThoughts": False, "thinkingLevel": "LOW"}

    with pytest.raises(ValueError, match="Invalid effort level"):
        _ensure_high_thinking_settings(model=DEFAULT_AGY_MODEL, effort="invalid_level", settings_path=settings_file)


def test_TOOL_DEVEX_04_resolve_latest_run_and_payload_assembly(tmp_path: Path) -> None:
    runs_dir = tmp_path / "data" / "runs"
    old_run, latest_run = runs_dir / "ISO_20261015T120000", runs_dir / "ISO_20261016T220000"
    old_run.mkdir(parents=True)
    latest_run.mkdir(parents=True)
    assert resolve_target_run_dir(None, runs_base_dir=runs_dir) == latest_run

    (tmp_path / "meta_prompt.yaml").write_text("# meta_prompt\n", encoding="utf-8")
    (latest_run / "dag_routing_audit.txt").write_text("ACTIVE DAG AUDIT\n", encoding="utf-8")
    (latest_run / f"execution_{latest_run.name}.log").write_text("INFO | 📊 [ctx] stage | geo-etl: 12.0% CPU\n", encoding="utf-8")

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
    assert "ACTIVE DAG AUDIT" in p1 and "places_place:" in p1 and "MAP-REDUCE CUBE SUMMARY" in p1

    p2 = build_mission_payload("mission_2", latest_run, root_dir=tmp_path)
    assert "=== GEO ETL AUDIT REPORT ===" in p2 and "STAGE : topology_face_to_face" in p2