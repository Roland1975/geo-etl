# tests/global_arc/test_GLOBAL_ARC_30_ssot_yaml_syntax.py
# VERSION ID: 05

from pathlib import Path
from typing import Set, List
import pytest
import yaml

from core.utils_logging_cli import get_latest_doc_version
from steps.utils_audit import _sanitize_for_yaml
from config.settings import load_config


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


def test_GLOBAL_ARC_30_yaml_sanitization_integrity() -> None:
    """
    [GLOBAL-ARC-30] Serialization Vulnerability Shield.
    Tests the recursive sanitizer to ensure DuckDB/NumPy native types
    are safely cast to standard Python primitives before yaml.dump execution.
    """
    class MockDuckDBScalar:
        def item(self) -> int:
            return 42

    raw_duckdb_extract = {
        "tuple_key": (1, 2, 3),
        "set_key": {"alpha", "beta"},
        "nested_struct": [
            {"custom_scalar": MockDuckDBScalar()},
            (4.5, 6.7)
        ]
    }

    sanitized = _sanitize_for_yaml(raw_duckdb_extract)

    assert isinstance(sanitized["tuple_key"], list), "Tuples must be cast to lists."
    assert isinstance(sanitized["set_key"], list), "Sets must be cast to lists."
    assert isinstance(sanitized["nested_struct"][0]["custom_scalar"], int), "Scalars must be cast to primitives via .item()."
    assert sanitized["nested_struct"][0]["custom_scalar"] == 42
    assert isinstance(sanitized["nested_struct"][1], list), "Nested tuples must be cast to lists."

    try:
        yaml_str = yaml.dump(sanitized)
        assert "42" in yaml_str, "YAML dump failed to capture the extracted scalar value."
    except Exception as e:
        pytest.fail(f"[GLOBAL-ARC-30] YAML Serialization Vulnerability triggered despite sanitization: {e}")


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
    1. Verifies that every stage in dag.execution_order (config/ini/00_global.ini) has both
       a physical config/ini/<id>.ini fragment and a docs/<latest_ver>/yaml/pipeline/<id>.yaml file.
    2. Verifies that every static key declared under ini_keys in docs/<latest_ver>/yaml/pipeline/*.yaml
       (excluding dynamic keys containing '[') exists in StrictConfig or matches a valid section prefix.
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