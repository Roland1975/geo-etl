# tests/global_arc/test_GLOBAL_ARC_35_dag_dispatcher.py
# VERSION ID: 13

import re
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

import main
from tests.conftest import get_mock_config
from tests.base_test import read_code_without_comments


def test_GLOBAL_ARC_35_dag_orchestration_success_in_memory(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-35] DAG Dispatcher Orchestration.
    Validates that `main.py` correctly iterates through `dag.execution_order`,
    stamps the full run identity `ISO_<datetime>_<release>_<dataset>_<toi>`,
    resolves dynamic module imports, and executes them successfully.
    Runs 100% In-Memory by mocking the file system and module execution.
    """
    config = get_mock_config()
    config["global.export_parquet"] = False
    config["global.output_base_dir"] = tmp_path.as_posix()

    with patch("main.CONFIG", config), \
         patch("main.freeze_run_artifacts") as mock_freeze, \
         patch("main.clean_temp_spill") as mock_clean, \
         patch("importlib.import_module") as mock_import:

        mock_exec_module = MagicMock()
        mock_import.return_value = mock_exec_module

        main.main()

        mock_freeze.assert_called_once()
        frozen_run_dir = mock_freeze.call_args[0][0]
        assert re.match(r"^ISO_\d{8}T\d{6}_2026-10-21\.0_overture_test_toi$", frozen_run_dir.name), (
            f"Run directory name '{frozen_run_dir.name}' does not match expected ISO_<datetime>_<release>_<dataset>_<toi> pattern."
        )
        mock_clean.assert_called_once()

        exec_order = config["dag.execution_order"]
        assert mock_exec_module.run.call_count == len(exec_order), (
            "DAG Dispatcher failed to execute the 'run' method on the imported modules."
        )


def test_GLOBAL_ARC_35_dag_fail_fast_on_executor_error(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-27] Strict Exception Bubbling via DAG.
    Validates that if ANY executor dynamically loaded by the DAG Dispatcher crashes,
    the exception violently bubbles up, halting the pipeline, while guaranteeing
    the temp memory spill is still cleaned and connections audited.
    """
    config = get_mock_config()
    config["global.export_parquet"] = False
    config["global.output_base_dir"] = tmp_path.as_posix()

    with patch("main.CONFIG", config), \
         patch("main.freeze_run_artifacts"), \
         patch("main.clean_temp_spill") as mock_clean, \
         patch("importlib.import_module") as mock_import:

        mock_exec_module = MagicMock()
        mock_exec_module.run.side_effect = ValueError("[GLOBAL-ARC-27] Simulated Executor Crash")
        mock_import.return_value = mock_exec_module

        with pytest.raises(ValueError, match="Simulated Executor Crash"):
            main.main()

        mock_clean.assert_called_once()


def test_GLOBAL_ARC_35_no_legacy_alias_identifiers() -> None:
    """
    [GLOBAL-ARC-35] & [PRIMARY_KEY_ID_NOMENCLATURE] Meta-Test.
    1. Scans core/, executors/, steps/, config/, tools/, docs/guides/, README.md, and active docs/vX.XX/yaml/
       to ensure zero legacy 'alias_XX__', 'alias_mapping', 'ALIAS_*', or 'assemble_metrics' identifiers remain.
    2. Scans core/, executors/, steps/, and tools/ to forbid hardcoded prefixed stage strings
       ("<idx:02d>_<stage_id>" or "stage_<idx:02d>").
    """
    legacy_pattern = re.compile(r"(alias_\d+__|alias_mapping|ALIAS_[A-Z_]+|assemble_metrics)")
    stage_ids = [
        str(entry["id"]) for entry in get_mock_config()["dag.execution_order"] if isinstance(entry, dict)
    ]
    hardcoded_idx_pattern = re.compile(
        rf"['\"](?:\d{{2}}_(?:{'|'.join(stage_ids)})|stage_\d{{2}})['\"]"
    )
    docstring_re = re.compile(r'(""".*?"""|\'\'\'.*?\'\'\')', flags=re.DOTALL)

    latest_ver = main.get_latest_doc_version()
    target_dirs = [
        Path("core"),
        Path("executors"),
        Path("steps"),
        Path("config"),
        Path("tools"),
        Path("docs/guides"),
        Path(f"docs/{latest_ver}/yaml")
    ]
    code_dirs = {Path("core"), Path("executors"), Path("steps"), Path("tools")}
    violations = []

    readme_path = Path("README.md")
    if readme_path.exists() and legacy_pattern.search(readme_path.read_text(encoding="utf-8")):
        violations.append("Content violation in README.md")

    for d in target_dirs:
        if not d.exists():
            continue
        for fpath in sorted(d.rglob("*")):
            if "__pycache__" in fpath.parts or fpath.is_dir():
                continue
            if legacy_pattern.search(fpath.name):
                violations.append(f"Filename violation: {fpath.as_posix()}")
            if fpath.suffix in {".py", ".sql", ".ini", ".yaml", ".j2", ".md"}:
                content = read_code_without_comments(fpath, strip_sql_comments=(fpath.suffix == ".sql"))
                if legacy_pattern.search(content):
                    violations.append(f"Content violation in {fpath.as_posix()}")
                if d in code_dirs and fpath.suffix in {".py", ".sql"}:
                    no_doc_content = docstring_re.sub("", content)
                    match = hardcoded_idx_pattern.search(no_doc_content)
                    if match:
                        violations.append(
                            f"Hardcoded idx/stage identifier {match.group(0)} in {fpath.as_posix()}"
                        )

    for test_file in sorted(Path("tests").rglob("*.py")):
        if legacy_pattern.search(test_file.name):
            violations.append(f"Test filename violation: {test_file.as_posix()}")
        if test_file.name != "test_GLOBAL_ARC_35_dag_dispatcher.py":
            if legacy_pattern.search(read_code_without_comments(test_file)):
                violations.append(f"Test content violation in {test_file.as_posix()}")

    if violations:
        pytest.fail(
            "[GLOBAL-ARC-35] & [PRIMARY_KEY_ID_NOMENCLATURE] Identifier violation detected:\n"
            + "\n".join(violations)
        )

def test_GLOBAL_CFG_02_granular_stage_skipping(tmp_path: Path) -> None:
    """
    [GLOBAL-CFG-2] Granular Stage Activation in DAG Dispatcher.
    Validates that when a DAG stage has `<id>.enabled = False`, `main.py` skips its
    execution and only runs enabled stages.
    """
    config = get_mock_config()
    config["global.export_parquet"] = False
    config["global.output_base_dir"] = tmp_path.as_posix()
    config["smooth_isochrones.enabled"] = False
    config["topology_face_to_face.enabled"] = False

    executed_ids = []

    with patch("main.CONFIG", config), \
         patch("main.freeze_run_artifacts"), \
         patch("main.clean_temp_spill"), \
         patch("importlib.import_module") as mock_import:

        mock_exec_module = MagicMock()
        mock_exec_module.run.side_effect = lambda cfg, r_dir, dag_id, in_dict: executed_ids.append(dag_id)
        mock_import.return_value = mock_exec_module

        main.main()

    total_stages = len(config["dag.execution_order"])
    assert len(executed_ids) == total_stages - 2
    assert "smooth_isochrones" not in executed_ids
    assert "topology_face_to_face" not in executed_ids