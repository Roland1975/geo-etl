# tests/global_arc/test_GLOBAL_ARC_31_utils.py
# VERSION ID: 11

import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from config.settings import StrictConfig
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import (
    get_max_threads,
    get_stage_dir_name,
    get_stage_run_dir,
    resolve_dependencies,
    trigger_continuous_audits
)
from tests.base_test import read_code_without_comments


def test_GLOBAL_ARC_25_get_max_threads_fail_fast() -> None:
    """
    [GLOBAL-ARC-25] Strict Config Enforcement.
    Ensures get_max_threads raises a KeyError natively when missing.
    """
    config = StrictConfig()
    with pytest.raises(KeyError, match="GLOBAL-ARC-25"):
        get_max_threads(config)

    config["global.max_threads"] = 8
    assert get_max_threads(config) == 8


def test_REG_GEN_SRC_01_resolve_dependencies(tmp_path: Path) -> None:
    """
    [REG-GEN-SRC-01] Data Routing Strategy (DAG).
    Validates path resolution for both current run (prefixed with <idx:02d>_<id>)
    and fallback directories using DAG logic.
    """
    config = StrictConfig()
    run_dir = tmp_path / "runs" / "test_run"

    config["dag.execution_order"] = [
        {"idx": 10, "id": "build_entity_store"},
        {"idx": 11, "id": "filter_entity_store"},
        {"idx": 41, "id": "assemble_metrics"}
    ]
    config["filter_entity_store.depends_on"] = ["build_entity_store", "historic_stage"]
    config["filter_entity_store.load_build_entity_store_current_run"] = True
    config["filter_entity_store.load_historic_stage_current_run"] = False
    config["historic_stage.fallback_dir"] = "data/in/historic"

    assert get_stage_dir_name(config, "assemble_metrics") == "41_assemble_metrics"
    assert get_stage_run_dir(config, run_dir, "assemble_metrics") == run_dir / "41_assemble_metrics"
    assert get_stage_dir_name(config, "unlisted_stage") == "unlisted_stage"

    inputs_dict = resolve_dependencies(config, run_dir, "filter_entity_store")

    assert "build_entity_store" in inputs_dict, "Missing current run dependency resolution."
    assert inputs_dict["build_entity_store"] == run_dir / "10_build_entity_store"

    assert "historic_stage" in inputs_dict, "Missing fallback run dependency resolution."
    assert inputs_dict["historic_stage"].as_posix() == "data/in/historic"


@patch("steps.utils_audit.export_step_audit_yaml")
@patch("steps.utils_audit.generate_txt_audit_step")
@patch("core.engine.get_duckdb_connection")
def test_GLOBAL_ARC_31_trigger_continuous_audits(
    mock_get_conn: MagicMock,
    mock_txt_audit: MagicMock,
    mock_yaml_audit: MagicMock,
    tmp_path: Path
) -> None:
    mock_conn = MagicMock()
    mock_get_conn.return_value = mock_conn
    mock_txt_audit.return_value = Path("dummy.txt")
    mock_yaml_audit.return_value = Path("dummy.yaml")

    config = StrictConfig()
    run_dir = tmp_path / "runs" / "test_run"
    exported_files = [Path("file1.parquet")]

    trigger_continuous_audits(config, run_dir, "build_entity_store", exported_files)

    mock_get_conn.assert_called_once_with(config, context_id="audit_build_entity_store")
    mock_txt_audit.assert_called_once_with(
        "test_run", Path("."), mock_conn, exported_files, dag_id="build_entity_store", config=config
    )
    mock_yaml_audit.assert_called_once_with(config, run_dir, "build_entity_store", exported_files)
    mock_conn.close.assert_called_once()

def test_GLOBAL_ARC_31_code_deduplication_guardrails() -> None:
    """
    [GLOBAL-ARC-31] Static Guardrails against Code Duplication:
    1. Forbids direct .create_function( calls outside core/udfs_spatial.py (must use safe_register_udf).
    2. Forbids redefining process_resolutions_concurrently or _create_empty_relation_on in core/logic_*.py.
    3. Forbids manual 'filter_in' YAML parsing in core/logic_filter_entity_store.py and steps/qa_semantic.py.
    """
    mappings = ParquetContractValidator.get_semantic_filter_mappings()
    assert mappings.get("places_place") == "basic_category"
    assert mappings.get("buildings_building") == "subtype"

    for folder in (Path("core"), Path("steps")):
        for py_file in sorted(folder.glob("*.py")):
            if py_file.name == "udfs_spatial.py":
                continue
            clean_code = read_code_without_comments(py_file)
            assert ".create_function(" not in clean_code, (
                f"[GLOBAL-ARC-31] Direct '.create_function(' call detected in {py_file.as_posix()}. "
                f"Use safe_register_udf() from core/udfs_spatial.py instead."
            )

    for logic_file in sorted(Path("core").glob("logic_*.py")):
        clean_code = read_code_without_comments(logic_file)
        assert "def process_resolutions_concurrently" not in clean_code, (
            f"[GLOBAL-ARC-31] Duplicate 'process_resolutions_concurrently' found in {logic_file.as_posix()}. "
            f"Inherit from BaseMapReduceProcessor instead."
        )
        assert "def _create_empty_relation_on" not in clean_code, (
            f"[GLOBAL-ARC-31] Duplicate '_create_empty_relation_on' found in {logic_file.as_posix()}. "
            f"Use BaseProcessor.create_empty_contract_relation(target_conn=...) instead."
        )

    for filter_consumer in (Path("core/logic_filter_entity_store.py"), Path("steps/qa_semantic.py")):
        clean_code = read_code_without_comments(filter_consumer)
        assert '"filter_in"' not in clean_code and "'filter_in'" not in clean_code, (
            f"[GLOBAL-ARC-31] Manual 'filter_in' parsing detected in {filter_consumer.as_posix()}. "
            f"Delegate to ParquetContractValidator.get_semantic_filter_mappings() instead."
        )
def test_GLOBAL_ARC_31_base_qa_controller_and_header_guardrails() -> None:
    """
    [GLOBAL-ARC-31] & [UI-PORTAL-01] Static Guardrails:
    1. Enforces BaseQAController monopoly over Jinja2 FileSystemLoader and .get_template() across steps/*.py.
    2. Enforces 2-line header compliance (# <path> + # VERSION ID: XX) and fractal file length bounds
       across all production Python modules (config/, core/, executors/, steps/, tools/, main.py).
    """
    for step_file in sorted(Path("steps").glob("*.py")):
        if step_file.name == "base_qa_controller.py":
            continue
        clean_code = read_code_without_comments(step_file)
        assert "FileSystemLoader(" not in clean_code and ".get_template(" not in clean_code, (
            f"[GLOBAL-ARC-31] Direct Jinja2 instantiation detected in {step_file.as_posix()}. "
            f"All QA HTML rendering MUST delegate to BaseQAController.render_to_file()."
        )

    prod_files = [Path("main.py")]
    for folder in (Path("config"), Path("core"), Path("executors"), Path("steps"), Path("tools")):
        if folder.exists():
            prod_files.extend(sorted(folder.glob("*.py")))

    header_violations = []
    fractal_violations = []

    for py_file in prod_files:
        if not py_file.exists():
            continue
        rel_path = py_file.as_posix()
        lines = py_file.read_text(encoding="utf-8").splitlines()
        if len(lines) < 2:
            header_violations.append(f"{rel_path}: fewer than 2 lines")
            continue

        expected_line1 = f"# {rel_path}"
        if lines[0].strip() != expected_line1:
            header_violations.append(f"{rel_path}: line 1 is '{lines[0].strip()}', expected '{expected_line1}'")
        if not lines[1].strip().startswith("# VERSION ID:"):
            header_violations.append(f"{rel_path}: line 2 is '{lines[1].strip()}', expected '# VERSION ID: XX'")

        max_lines = 520 if rel_path.startswith("tools/") else 260
        if len(lines) > max_lines:
            fractal_violations.append(f"{rel_path}: {len(lines)} lines (exceeds ceiling of {max_lines})")

    if header_violations or fractal_violations:
        msgs = []
        if header_violations:
            msgs.append("Header violations:\n  - " + "\n  - ".join(header_violations))
        if fractal_violations:
            msgs.append("Fractal size violations:\n  - " + "\n  - ".join(fractal_violations))
        pytest.fail("[GLOBAL-ARC-31] Production codebase hygiene violation:\n" + "\n".join(msgs))