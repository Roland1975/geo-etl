# tests/global_arc/test_GLOBAL_ARC_31_utils.py
# VERSION ID: 18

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
        {"idx": 11, "id": "build_entity_clipped_store"},
        {"idx": 12, "id": "filter_entity_store"},
        {"idx": 41, "id": "assemble_metrics"}
    ]
    config["filter_entity_store.depends_on"] = ["build_entity_clipped_store", "historic_stage"]
    config["filter_entity_store.load_build_entity_clipped_store_current_run"] = True
    config["filter_entity_store.load_historic_stage_current_run"] = False
    config["historic_stage.fallback_dir"] = "data/in/historic"

    assert get_stage_dir_name(config, "assemble_metrics") == "41_assemble_metrics"
    assert get_stage_run_dir(config, run_dir, "assemble_metrics") == run_dir / "41_assemble_metrics"
    assert get_stage_dir_name(config, "unlisted_stage") == "unlisted_stage"

    inputs_dict = resolve_dependencies(config, run_dir, "filter_entity_store")

    assert "build_entity_clipped_store" in inputs_dict, "Missing current run dependency resolution."
    assert inputs_dict["build_entity_clipped_store"] == run_dir / "11_build_entity_clipped_store"

    assert "historic_stage" in inputs_dict, "Missing fallback run dependency resolution."
    assert inputs_dict["historic_stage"].as_posix() == "data/in/historic"


@patch("steps.utils_audit_txt.generate_txt_audit_step")
@patch("core.engine.get_duckdb_connection")
def test_GLOBAL_ARC_31_trigger_continuous_audits(
    mock_get_conn: MagicMock,
    mock_txt_audit: MagicMock,
    tmp_path: Path
) -> None:
    mock_conn = MagicMock()
    mock_get_conn.return_value = mock_conn
    mock_txt_audit.return_value = Path("dummy.txt")

    config = StrictConfig()
    run_dir = tmp_path / "runs" / "test_run"
    exported_files = [Path("file1.parquet")]

    trigger_continuous_audits(config, run_dir, "build_entity_store", exported_files)

    mock_get_conn.assert_called_once_with(config, context_id="audit_build_entity_store")
    mock_txt_audit.assert_called_once_with(
        "test_run", Path("."), mock_conn, exported_files, dag_id="build_entity_store", config=config
    )
    mock_conn.close.assert_called_once()


def test_GLOBAL_ARC_31_code_deduplication_guardrails() -> None:
    """
    [GLOBAL-ARC-31], [GLOBAL-ARC-20], [GLOBAL-ARC-49] & [REG-GEO-04] Static Guardrails:
    1. Forbids direct .create_function( calls outside core/udfs_spatial.py.
    2. Verifies that 100% of UDFs registered in register_core_spatial_udfs use type='arrow' [GLOBAL-ARC-20/49].
    3. Forbids manual 'DESCRIBE SELECT *' in core/logic_*.py (must use self.get_relation_columns).
    4. Forbids direct 'get_duckdb_connection(' in executors/exec_*.py (must use self.managed_processor).
    5. AST OOP Inheritance check across core/logic_*.py and executors/exec_*.py.
    """
    mappings = ParquetContractValidator.get_semantic_filter_mappings()
    assert mappings.get("places_place") == "basic_category"
    assert mappings.get("buildings_building") == "subtype"

    udfs_tree = ast.parse(Path("core/udfs_spatial.py").read_text(encoding="utf-8"))
    for node in ast.walk(udfs_tree):
        if isinstance(node, ast.FunctionDef) and node.name == "register_core_spatial_udfs":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "safe_register_udf":
                    has_arrow_kw = any(
                        kw.arg == "type" and isinstance(kw.value, ast.Constant) and kw.value.value == "arrow"
                        for kw in sub.keywords
                    )
                    assert has_arrow_kw, (
                        f"[GLOBAL-ARC-20] & [GLOBAL-ARC-49] Scalar UDF registration detected at line {sub.lineno} "
                        f"in core/udfs_spatial.py (all core spatial UDFs must use type='arrow')."
                    )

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
        assert "def _create_empty_context_store" not in clean_code
        if logic_file.name != "logic_build_feature_store.py":
            assert "DESCRIBE SELECT *" not in clean_code, (
                f"[GLOBAL-ARC-31] Manual 'DESCRIBE SELECT *' found in {logic_file.as_posix()} (use self.get_relation_columns)."
            )
        else:
            assert clean_code.count("DESCRIBE SELECT *") <= 1, (
                f"[GLOBAL-ARC-31] Unnecessary 'DESCRIBE SELECT *' found in {logic_file.as_posix()}."
            )
        tree = ast.parse(logic_file.read_text(encoding="utf-8"), filename=logic_file.as_posix())
        bases = {
            b.id for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
            for b in n.bases if isinstance(b, ast.Name)
        }
        assert bases & {"BaseProcessor", "BaseMapReduceProcessor", "BaseWideContextProcessor"}, (
            f"[GLOBAL-ARC-31] {logic_file.as_posix()} must define a processor inheriting BaseProcessor, BaseMapReduceProcessor, or BaseWideContextProcessor."
        )

    for exec_file in sorted(Path("executors").glob("exec_*.py")):
        clean_exec = read_code_without_comments(exec_file)
        assert "get_duckdb_connection(" not in clean_exec, (
            f"[GLOBAL-ARC-31] Direct 'get_duckdb_connection(' call detected in {exec_file.as_posix()} "
            f"(use self.managed_processor or self.run_multi_resolution_workers)."
        )
        assert "self.managed_processor(" in clean_exec or "self.run_multi_resolution_workers(" in clean_exec, (
            f"[GLOBAL-ARC-31] {exec_file.as_posix()} must use self.managed_processor or self.run_multi_resolution_workers."
        )
        tree = ast.parse(exec_file.read_text(encoding="utf-8"), filename=exec_file.as_posix())
        bases = {
            b.id for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
            for b in n.bases if isinstance(b, ast.Name)
        }
        assert bases & {"BaseExecutor", "BaseRoutingExecutor"}, (
            f"[GLOBAL-ARC-31] {exec_file.as_posix()} must define an executor inheriting BaseExecutor or BaseRoutingExecutor."
        )

    clean_flt = read_code_without_comments(Path("core/logic_filter_entity_store.py"))
    assert '"filter_in"' not in clean_flt and "'filter_in'" not in clean_flt


def test_GLOBAL_ARC_31_fractal_and_header_guardrails() -> None:
    """
    [GLOBAL-ARC-31], [DECOUPLED_MICRO_VERSIONING] & [FRACTAL_ARCHITECTURE] Static Guardrails:
    1. Enforces unified fractal file length bounds (<= 210 lines) across all production Python modules
       (config/, core/, executors/, steps/, tools/, main.py).
    2. Enforces 2-line header compliance (<prefix> <path> + <prefix> VERSION ID: XX) across production
       and test Python modules, YAML contracts/specs, INI fragments, and SQL queries.
    """
    prod_py_files = [Path("main.py")]
    for folder in (Path("config"), Path("core"), Path("executors"), Path("steps"), Path("tools")):
        if folder.exists():
            prod_py_files.extend(sorted(folder.glob("*.py")))

    fractal_violations = []
    for py_file in prod_py_files:
        if not py_file.exists():
            continue
        lines = py_file.read_text(encoding="utf-8").splitlines()
        max_lines = 210
        if len(lines) > max_lines:
            fractal_violations.append(f"{py_file.as_posix()}: {len(lines)} lines (exceeds ceiling of {max_lines})")

    latest_ver = get_latest_doc_version()
    header_targets = list(prod_py_files)
    header_targets.extend([p for p in sorted(Path("tests").rglob("*.py")) if p.name != "__init__.py"])
    header_targets.extend(sorted(Path("config").rglob("*.yaml")))
    header_targets.extend(sorted(Path("config/ini").glob("*.ini")))
    header_targets.extend(sorted(Path("core/sql").glob("*.sql")))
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