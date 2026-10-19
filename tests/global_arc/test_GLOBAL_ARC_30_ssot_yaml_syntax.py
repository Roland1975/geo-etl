# tests/global_arc/test_GLOBAL_ARC_30_ssot_yaml_syntax.py
# VERSION ID: 09

import re
from pathlib import Path
from typing import Set, List, Dict
import pytest
import yaml

from core.utils_logging_cli import get_latest_doc_version
from config.settings import load_config
from tests.base_test import read_code_without_comments


def _load_all_spec_perimeters(specs_dir: Path) -> Dict[str, Set[str]]:
    perimeters_map: Dict[str, Set[str]] = {}
    for yf in sorted(specs_dir.glob("*.yaml")):
        data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
        for spec in data.get("specifications", []):
            spec_id = str(spec.get("id", ""))
            if spec_id:
                perimeters_map[spec_id] = {
                    str(p) for p in spec.get("perimeters", []) if str(p) not in ("GLOBAL", "pre_flight")
                }
    return perimeters_map


def test_GLOBAL_ARC_30_yaml_syntax_integrity() -> None:
    """
    [GLOBAL-ARC-30] Contract-Driven Runtime (Meta-Test).
    Verifies that ALL YAML files (SSOT Contracts, Night Missions, Specs, Pipelines) in the project
    are syntactically valid and can be parsed by yaml.safe_load.
    """
    yaml_dirs = [Path("config"), Path("docs")]

    yaml_files = []
    for d in yaml_dirs:
        if d.exists():
            yaml_files.extend(list(d.rglob("*.yaml")))

    assert len(yaml_files) > 0, "No YAML files found for audit."

    violations = []
    for yf in yaml_files:
        try:
            with open(yf, "r", encoding="utf-8") as f:
                yaml.safe_load(f)
        except Exception as e:
            violations.append(f"- {yf.as_posix()}:\n  {str(e).strip()}")

    if violations:
        violation_str = "\n\n".join(violations)
        pytest.fail(
            f"[GLOBAL-ARC-30] YAML syntax violation detected!\n"
            f"The following files are corrupted and will crash the pipeline:\n"
            f"{violation_str}"
        )


def test_GLOBAL_ARC_30_test_binding_files_exist() -> None:
    """
    [GLOBAL-ARC-30] Bidirectional SSOT Specification <-> Pytest Suite Synchronization.
    1. Verifies that every file referenced in 'test_binding' across docs/<latest_version>/yaml/specs/*.yaml
       physically exists on disk.
    2. Verifies that every physical test_*.py file under tests/ is bound to at least one SSOT specification.
    """
    latest_ver = get_latest_doc_version()
    specs_dir = Path(f"docs/{latest_ver}/yaml/specs")
    assert specs_dir.exists(), f"Specs directory missing: {specs_dir.as_posix()}"

    tests_dir = Path("tests")
    physical_test_files = {p.name: p for p in tests_dir.rglob("test_*.py")}
    assert len(physical_test_files) > 0, "No test_*.py files found in tests/."

    missing_targets: List[str] = []
    bound_test_names: Set[str] = set()

    for spec_file in sorted(specs_dir.glob("*.yaml")):
        data = yaml.safe_load(spec_file.read_text(encoding="utf-8")) or {}
        for spec in data.get("specifications", []):
            spec_id = str(spec.get("id", "UNKNOWN"))
            raw_binding = str(spec.get("test_binding", "N/A")).strip()
            if not raw_binding or raw_binding.upper() == "N/A":
                continue

            for token in [t.strip() for t in raw_binding.split(",") if t.strip()]:
                if "/" in token:
                    target_path = Path(token)
                    if not target_path.exists():
                        missing_targets.append(f"{spec_file.name} [{spec_id}] -> '{token}' (path not found)")
                    elif target_path.name.startswith("test_"):
                        bound_test_names.add(target_path.name)
                else:
                    matches = list(tests_dir.rglob(token))
                    if not matches:
                        missing_targets.append(f"{spec_file.name} [{spec_id}] -> '{token}' (not found in tests/)")
                    else:
                        bound_test_names.add(token)

    orphan_tests = sorted(set(physical_test_files.keys()) - bound_test_names)

    if missing_targets or orphan_tests:
        err_parts = []
        if missing_targets:
            err_parts.append("Missing test_binding targets:\n  - " + "\n  - ".join(missing_targets))
        if orphan_tests:
            err_parts.append("Orphan test_*.py files not bound in specs:\n  - " + "\n  - ".join(orphan_tests))
        pytest.fail("[GLOBAL-ARC-30] SSOT test_binding synchronization violation:\n" + "\n".join(err_parts))


def test_GLOBAL_ARC_30_pipeline_yaml_and_ini_sync() -> None:
    """
    [GLOBAL-ARC-30] & [GLOBAL-ARC-35] Bidirectional Pipeline YAML <-> INI Synchronization.
    """
    cfg = load_config(apply_override=False)
    latest_ver = get_latest_doc_version()
    pipeline_yaml_dir = Path(f"docs/{latest_ver}/yaml/pipeline")
    ini_dir = Path("config/ini")

    assert pipeline_yaml_dir.exists(), f"Pipeline YAML directory missing: {pipeline_yaml_dir.as_posix()}"
    assert ini_dir.exists(), f"INI directory missing: {ini_dir.as_posix()}"

    exec_order = cfg["dag.execution_order"]
    missing_stage_files: List[str] = []

    for entry in exec_order:
        dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
        ini_path = ini_dir / f"{dag_id}.ini"
        yaml_path = pipeline_yaml_dir / f"{dag_id}.yaml"
        if not ini_path.exists():
            missing_stage_files.append(f"Missing INI fragment for stage '{dag_id}': {ini_path.as_posix()}")
        if not yaml_path.exists():
            missing_stage_files.append(f"Missing pipeline YAML for stage '{dag_id}': {yaml_path.as_posix()}")

    missing_ini_keys: List[str] = []
    for yf in sorted(pipeline_yaml_dir.glob("*.yaml")):
        data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
        for step in data.get("steps", []):
            step_id = str(step.get("id", yf.stem))
            for k_obj in step.get("ini_keys", []):
                if not isinstance(k_obj, dict) or "key" not in k_obj:
                    continue
                key_name = str(k_obj["key"]).strip()
                if "[" in key_name or "]" in key_name:
                    continue
                has_exact = key_name in cfg
                has_prefix = any(cfg_k.startswith(f"{key_name}.") for cfg_k in cfg.keys())
                if not (has_exact or has_prefix):
                    missing_ini_keys.append(f"{yf.name} [{step_id}] -> '{key_name}' missing from StrictConfig")

    if missing_stage_files or missing_ini_keys:
        err_parts = []
        if missing_stage_files:
            err_parts.append("Missing stage files:\n  - " + "\n  - ".join(missing_stage_files))
        if missing_ini_keys:
            err_parts.append("Phantom ini_keys not found in config/ini/*.ini:\n  - " + "\n  - ".join(missing_ini_keys))
        pytest.fail("[GLOBAL-ARC-30] & [GLOBAL-ARC-35] Pipeline YAML <-> INI synchronization violation:\n" + "\n".join(err_parts))


def test_GLOBAL_ARC_30_bidirectional_perimeters_sync() -> None:
    """
    [GLOBAL-ARC-30] Bidirectional Code <-> SSOT YAML `perimeters` Synchronization:
    Verifies dynamically that code implementations and YAML `perimeters` match for:
    - GLOBAL-ARC-36 (Zero Trust Pre-Export Validation)
    - GLOBAL-ARC-43 (Parquet Writer Throttling)
    - GLOBAL-ARC-44 (Zero-RAM Virtual VIEW over Map-Reduce chunks)
    - GLOBAL-ARC-48 (Spawn Multi-Processing)
    - GLOBAL-ARC-49 (Vectorized PyArrow UDFs & Zero-Copy IPC)
    """
    cfg = load_config(apply_override=False)
    dag_ids = [str(e["id"]) if isinstance(e, dict) else str(e) for e in cfg["dag.execution_order"]]
    latest_ver = get_latest_doc_version()
    perimeters = _load_all_spec_perimeters(Path(f"docs/{latest_ver}/yaml/specs"))

    code_arc_36: Set[str] = set()
    code_arc_43: Set[str] = set()
    code_arc_44: Set[str] = set()
    code_arc_48: Set[str] = set()
    code_arc_49: Set[str] = set()

    udf_pattern = re.compile(
        r"\b(ST_Segmentize_UDF|ST_DumpPoints_UDF|ST_ExtractMultiParts_UDF|h3_latlng_to_cell_udf|"
        r"h3_to_parent_udf|h3_to_children_udf|h3_cell_to_res15_centroid_udf|h3_polygon_wkb_to_cells_udf|"
        r"h3_to_polygon_wkt|h3_cell_to_lat_udf|h3_cell_to_lng_udf|valhalla_isochrone_wkb_udf|"
        r"adaptive_hull_arrow_udf|to_arrow_table|from_arrays)\b"
    )
    chunk_view_re = re.compile(
        r"create_chunks_view\s*\(|CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+)?VIEW\s+\S+\s+AS\s+SELECT\s+\*\s+FROM\s+read_parquet\([^;]*\*\.parquet",
        re.IGNORECASE | re.DOTALL
    )

    for stage_id in dag_ids:
        exec_p = Path(f"executors/exec_{stage_id}.py")
        logic_p = Path(f"core/logic_{stage_id}.py")
        sql_files = list(Path("core/sql").glob(f"{stage_id}*.sql"))

        exec_code = read_code_without_comments(exec_p) if exec_p.exists() else ""
        logic_code = read_code_without_comments(logic_p) if logic_p.exists() else ""
        sql_code = "\n".join(read_code_without_comments(sf, strip_sql_comments=True) for sf in sql_files)
        combined = f"{exec_code}\n{logic_code}\n{sql_code}"

        if "export_and_validate(" in exec_code or "ParquetContractValidator.validate_file(" in exec_code:
            code_arc_36.add(stage_id)
        if "strict_row_group=True" in exec_code or "ROW_GROUP_SIZE" in logic_code:
            code_arc_43.add(stage_id)
        if chunk_view_re.search(logic_code):
            code_arc_44.add(stage_id)
        if "run_spawn_process_pool(" in logic_code:
            code_arc_48.add(stage_id)
        if udf_pattern.search(combined):
            code_arc_49.add(stage_id)

    expected_vs_actual = [
        ("GLOBAL-ARC-36", code_arc_36),
        ("GLOBAL-ARC-43", code_arc_43),
        ("GLOBAL-ARC-44", code_arc_44),
        ("GLOBAL-ARC-48", code_arc_48),
        ("GLOBAL-ARC-49", code_arc_49),
    ]

    violations: List[str] = []
    for spec_id, code_stages in expected_vs_actual:
        yaml_stages = perimeters.get(spec_id, set())
        if not yaml_stages:
            continue
        missing_in_yaml = sorted(code_stages - yaml_stages)
        extra_in_yaml = sorted(yaml_stages - code_stages)
        if missing_in_yaml or extra_in_yaml:
            violations.append(
                f"{spec_id}: missing_in_yaml={missing_in_yaml}, extra_in_yaml={extra_in_yaml}"
            )

    if violations:
        pytest.fail("[GLOBAL-ARC-30] Bidirectional Code <-> YAML perimeters drift detected:\n  - " + "\n  - ".join(violations))