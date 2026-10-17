# tests/global_arc/test_GLOBAL_ARC_31_utils.py
# VERSION ID: 14

import pytest
import ast
from pathlib import Path
from unittest.mock import patch, MagicMock
from config.settings import StrictConfig
from core.parquet_contracts import ParquetContractValidator
from core.utils_logging_cli import get_latest_doc_version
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
    [GLOBAL-ARC-31], [GLOBAL-ARC-20] & [REG-GEO-04] Static Guardrails against Code Duplication & Dead UDFs:
    1. Forbids direct .create_function( calls outside core/udfs_spatial.py (must use safe_register_udf).
    2. Forbids redefining process_resolutions_concurrently or _create_empty_relation_on in core/logic_*.py.
    3. Forbids manual 'filter_in' YAML parsing in core/logic_filter_entity_store.py and steps/qa_semantic.py.
    4. AST OOP Inheritance check: 100% of executors/exec_*.py must inherit from BaseExecutor or BaseRoutingExecutor,
       and 100% of core/logic_*.py must inherit from BaseProcessor or BaseMapReduceProcessor.
    5. Ensures obsolete scalar UDFs (_h3_polygon_to_cells_udf, _h3_cells_to_multipolygon_wkb_udf) are purged.
    """
    mappings = ParquetContractValidator.get_semantic_filter_mappings()
    assert mappings.get("places_place") == "basic_category"
    assert mappings.get("buildings_building") == "subtype"

    for folder in (Path("core"), Path("steps")):
        for py_file in sorted(folder.glob("*.py")):
            clean_code = read_code_without_comments(py_file)
            if py_file.name != "udfs_spatial.py":
                assert ".create_function(" not in clean_code, (
                    f"[GLOBAL-ARC-31] Direct '.create_function(' call detected in {py_file.as_posix()}."
                )
            for dead_udf in ("_h3_polygon_to_cells_udf", "_h3_cells_to_multipolygon_wkb_udf"):
                assert dead_udf not in clean_code, (
                    f"[GLOBAL-ARC-20] Obsolete scalar UDF '{dead_udf}' found in {py_file.as_posix()}."
                )

    for logic_file in sorted(Path("core").glob("logic_*.py")):
        clean_code = read_code_without_comments(logic_file)
        assert "def process_resolutions_concurrently" not in clean_code
        assert "def _create_empty_relation_on" not in clean_code
        tree = ast.parse(logic_file.read_text(encoding="utf-8"), filename=logic_file.as_posix())
        bases = {
            b.id for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
            for b in n.bases if isinstance(b, ast.Name)
        }
        assert bases & {"BaseProcessor", "BaseMapReduceProcessor"}, (
            f"[GLOBAL-ARC-31] {logic_file.as_posix()} must define a processor inheriting BaseProcessor or BaseMapReduceProcessor."
        )

    for exec_file in sorted(Path("executors").glob("exec_*.py")):
        tree = ast.parse(exec_file.read_text(encoding="utf-8"), filename=exec_file.as_posix())
        bases = {
            b.id for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
            for b in n.bases if isinstance(b, ast.Name)
        }
        assert bases & {"BaseExecutor", "BaseRoutingExecutor"}, (
            f"[GLOBAL-ARC-31] {exec_file.as_posix()} must define an executor inheriting BaseExecutor or BaseRoutingExecutor."
        )

    for filter_consumer in (Path("core/logic_filter_entity_store.py"), Path("steps/qa_semantic.py")):
        clean_code = read_code_without_comments(filter_consumer)
        assert '"filter_in"' not in clean_code and "'filter_in'" not in clean_code
        
def test_GLOBAL_ARC_31_base_qa_controller_and_header_guardrails() -> None:
    """
    [GLOBAL-ARC-31], [DECOUPLED_MICRO_VERSIONING] & [FRACTAL_ARCHITECTURE] Static Guardrails:
    1. Enforces BaseQAController monopoly over Jinja2 FileSystemLoader and .get_template() across steps/*.py.
    2. Enforces unified fractal file length bounds (<= 260 lines) across all production Python modules
       (config/, core/, executors/, steps/, tools/, main.py).
    3. Enforces 2-line header compliance (<prefix> <path> + <prefix> VERSION ID: XX) across production
       and test Python modules, YAML contracts/specs, INI fragments, and SQL queries.
    """
    for step_file in sorted(Path("steps").glob("*.py")):
        if step_file.name == "base_qa_controller.py":
            continue
        clean_code = read_code_without_comments(step_file)
        assert "FileSystemLoader(" not in clean_code and ".get_template(" not in clean_code, (
            f"[GLOBAL-ARC-31] Direct Jinja2 instantiation detected in {step_file.as_posix()}. "
            f"All QA HTML rendering MUST delegate to BaseQAController.render_to_file()."
        )

    prod_py_files = [Path("main.py")]
    for folder in (Path("config"), Path("core"), Path("executors"), Path("steps"), Path("tools")):
        if folder.exists():
            prod_py_files.extend(sorted(folder.glob("*.py")))

    fractal_violations = []
    for py_file in prod_py_files:
        if not py_file.exists():
            continue
        lines = py_file.read_text(encoding="utf-8").splitlines()
        max_lines = 260
        if len(lines) > max_lines:
            fractal_violations.append(f"{py_file.as_posix()}: {len(lines)} lines (exceeds ceiling of {max_lines})")

    latest_ver = get_latest_doc_version()
    header_targets = list(prod_py_files)
    header_targets.extend([p for p in sorted(Path("tests").rglob("*.py")) if p.name != "__init__.py"])
    header_targets.extend(sorted(Path("config").rglob("*.yaml")))
    header_targets.extend(sorted(Path("config/ini").glob("*.ini")))
    header_targets.extend(sorted(Path("core/sql").glob("*.sql")))
    header_targets.extend(sorted(Path("steps/sql").glob("*.sql")))
    docs_yaml_dir = Path(f"docs/{latest_ver}/yaml")
    if docs_yaml_dir.exists():
        header_targets.extend(sorted(docs_yaml_dir.rglob("*.yaml")))

    prefix_map = {".py": "#", ".yaml": "#", ".ini": ";", ".sql": "--"}
    header_violations = []

    for fpath in header_targets:
        if not fpath.exists():
            continue
        rel_path = fpath.as_posix()
        prefix = prefix_map.get(fpath.suffix, "#")
        lines = fpath.read_text(encoding="utf-8").splitlines()
        if len(lines) < 2:
            header_violations.append(f"{rel_path}: fewer than 2 lines")
            continue

        idx = 1 if (lines[0].startswith("#!") and len(lines) > 2) else 0
        expected_line1 = f"{prefix} {rel_path}"
        expected_line2_prefix = f"{prefix} VERSION ID:"

        if lines[idx].strip() != expected_line1:
            header_violations.append(f"{rel_path}: line {idx + 1} is '{lines[idx].strip()}', expected '{expected_line1}'")
        if not lines[idx + 1].strip().startswith(expected_line2_prefix):
            header_violations.append(
                f"{rel_path}: line {idx + 2} is '{lines[idx + 1].strip()}', expected '{expected_line2_prefix} XX'"
            )

    if header_violations or fractal_violations:
        msgs = []
        if header_violations:
            msgs.append("Header violations:\n  - " + "\n  - ".join(header_violations))
        if fractal_violations:
            msgs.append("Fractal size violations:\n  - " + "\n  - ".join(fractal_violations))
        pytest.fail("[GLOBAL-ARC-31] Codebase header or fractal hygiene violation:\n" + "\n".join(msgs))

def test_GLOBAL_ARC_31_strict_mvc_and_template_guardrails() -> None:
    """
    [GLOBAL-ARC-31], [TOOL-AUDIT-02], [TOOL-AUDIT-05] & [UI-PORTAL-01] Static Guardrails:
    1. Pure MVC QA Controllers (qa_semantic.py, qa_spatial.py, qa_portal.py) must remain 100% decoupled
       from DuckDB (no get_duckdb_connection, duckdb.connect, or import duckdb).
    2. Component-Driven Templates: steps/templates/components/ must isolate macros/scripts and every
       Jinja2 template in steps/templates/**/*.j2 must stay <= 360 lines.
    """
    pure_mvc_controllers = [
        Path("steps/qa_semantic.py"),
        Path("steps/qa_spatial.py"),
        Path("steps/qa_portal.py")
    ]
    mvc_violations = []
    for ctrl in pure_mvc_controllers:
        if not ctrl.exists():
            continue
        clean_code = read_code_without_comments(ctrl)
        for forbidden in ("get_duckdb_connection", "duckdb.connect", "import duckdb"):
            if forbidden in clean_code:
                mvc_violations.append(f"{ctrl.as_posix()} contains forbidden '{forbidden}'")

    template_violations = []
    templates_dir = Path("steps/templates")
    components_dir = templates_dir / "components"
    if not components_dir.exists() or len(list(components_dir.glob("*.j2"))) < 4:
        template_violations.append("steps/templates/components/ must contain isolated component/macro .j2 files")

    max_j2_lines = 360
    if templates_dir.exists():
        for j2_file in sorted(templates_dir.rglob("*.j2")):
            line_count = len(j2_file.read_text(encoding="utf-8").splitlines())
            if line_count > max_j2_lines:
                template_violations.append(
                    f"{j2_file.as_posix()}: {line_count} lines (exceeds ceiling of {max_j2_lines})"
                )

    if mvc_violations or template_violations:
        msgs = []
        if mvc_violations:
            msgs.append("Pure MVC DuckDB isolation violations:\n  - " + "\n  - ".join(mvc_violations))
        if template_violations:
            msgs.append("Component-Driven Template size violations:\n  - " + "\n  - ".join(template_violations))
        pytest.fail("[GLOBAL-ARC-31] MVC or Template guardrail violation:\n" + "\n".join(msgs))