# tests/global_arc/test_GLOBAL_ARC_30_ssot_yaml_syntax.py
# VERSION ID: 04

from pathlib import Path
from typing import Set, List
import pytest
import yaml

from core.utils_logging_cli import get_latest_doc_version
from steps.utils_audit import _sanitize_for_yaml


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