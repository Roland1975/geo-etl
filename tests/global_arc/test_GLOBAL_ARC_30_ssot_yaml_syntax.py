# tests/global_arc/test_GLOBAL_ARC_30_ssot_yaml_syntax.py
# VERSION ID: 12

from pathlib import Path
from typing import List, Set
import pytest
import yaml

from config.settings import load_config
from core.utils_logging_cli import get_latest_doc_version


def test_GLOBAL_ARC_30_yaml_syntax_integrity() -> None:
    """
    [GLOBAL-ARC-30] Contract-Driven Runtime (Meta-Test).
    Verifies that ALL YAML files (SSOT Contracts, Night Missions, Specs, Pipelines)
    are syntactically valid and can be parsed by yaml.safe_load.
    """
    yaml_files = [yf for d in (Path("config"), Path("docs")) if d.exists() for yf in d.rglob("*.yaml")]
    assert len(yaml_files) > 0, "No YAML files found for audit."

    violations = []
    for yf in yaml_files:
        try:
            yaml.safe_load(yf.read_text(encoding="utf-8"))
        except Exception as e:
            violations.append(f"- {yf.as_posix()}: {str(e).strip()}")

    if violations:
        pytest.fail("[GLOBAL-ARC-30] YAML syntax violation detected:\n" + "\n".join(violations))


def test_GLOBAL_ARC_30_test_binding_files_exist() -> None:
    """
    [GLOBAL-ARC-30] Bidirectional SSOT Specification <-> Pytest Suite Synchronization.
    1. Verifies that every file referenced in 'test_binding' across docs/<latest_version>/yaml/specs/**/*.yaml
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

    for spec_file in sorted(specs_dir.rglob("*.yaml")):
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
        pytest.fail(
            f"[GLOBAL-ARC-30] SSOT test_binding sync violation: missing={missing_targets}, orphans={orphan_tests}"
        )


def test_GLOBAL_ARC_30_pipeline_yaml_and_ini_sync() -> None:
    """
    [GLOBAL-ARC-30] & [GLOBAL-ARC-35] Bidirectional Pipeline YAML <-> INI Synchronization.
    """
    cfg = load_config(apply_override=False)
    latest_ver = get_latest_doc_version()
    pipeline_yaml_dir = Path(f"docs/{latest_ver}/yaml/pipeline")
    ini_dir = Path("config/ini")
    assert pipeline_yaml_dir.exists() and ini_dir.exists()

    missing_stage_files: List[str] = []
    for entry in cfg["dag.execution_order"]:
        dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
        if not (ini_dir / f"{dag_id}.ini").exists():
            missing_stage_files.append(f"{dag_id}.ini")
        if not (pipeline_yaml_dir / f"{dag_id}.yaml").exists():
            missing_stage_files.append(f"{dag_id}.yaml")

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
                if key_name not in cfg and not any(k.startswith(f"{key_name}.") for k in cfg.keys()):
                    missing_ini_keys.append(f"{yf.name} [{step_id}] -> '{key_name}'")

    if missing_stage_files or missing_ini_keys:
        pytest.fail(
            f"[GLOBAL-ARC-30] Pipeline YAML <-> INI sync violation: files={missing_stage_files}, keys={missing_ini_keys}"
        )