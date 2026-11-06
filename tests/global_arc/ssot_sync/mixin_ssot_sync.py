# tests/global_arc/ssot_sync/mixin_ssot_sync.py
# VERSION ID: 06

import ast
from pathlib import Path
from typing import Any, Dict, List, Set
import pytest
import yaml

from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest

ALLOWED_BASE_MIXIN_DIRS: Set[str] = {
    "base_processor",
    "base_mapreduce",
    "base_executor",
}


def assert_mixins_dag_id_alignment(config: Dict[str, Any]) -> None:
    """
    [GLOBAL-ARC-30] & [GLOBAL-ARC-31] Enforces strict <dag_id> | base_* alignment
    and cross-stage import isolation across core/mixins/ and executors/mixins/.
    """
    valid_dag_ids = {
        str(e["id"]) if isinstance(e, dict) else str(e)
        for e in config["dag.execution_order"]
    }
    allowed_dirs = valid_dag_ids | ALLOWED_BASE_MIXIN_DIRS
    violations: List[str] = []

    for m_root in (Path("core/mixins"), Path("executors/mixins")):
        if not m_root.exists():
            continue
        for flat_py in sorted(m_root.glob("*.py")):
            if flat_py.name != "__init__.py":
                violations.append(f"{flat_py.as_posix()}: flat mixin at root is forbidden")
        for sub in sorted(m_root.iterdir()):
            if sub.is_dir() and sub.name != "__pycache__" and sub.name not in allowed_dirs:
                violations.append(
                    f"{sub.as_posix()}: mixin directory '{sub.name}' not in dag.execution_order or base_*"
                )

    sql_root = Path("core/sql")
    if sql_root.exists():
        for flat_sql in sorted(sql_root.glob("*.sql")):
            violations.append(f"{flat_sql.as_posix()}: flat SQL file at root is forbidden")
        for sub_sql in sorted(sql_root.iterdir()):
            if sub_sql.is_dir() and sub_sql.name not in valid_dag_ids:
                violations.append(f"{sub_sql.as_posix()}: SQL directory '{sub_sql.name}' not in dag.execution_order")

    stage_files = (
        sorted(Path("core").glob("logic_*.py"))
        + sorted(Path("executors").glob("exec_*.py"))
        + [
            p
            for r in (Path("core/mixins"), Path("executors/mixins"))
            if r.exists()
            for p in sorted(r.rglob("*.py"))
        ]
    )
    for py_file in stage_files:
        if py_file.name.startswith("logic_"):
            owner_id = py_file.stem.removeprefix("logic_")
        elif py_file.name.startswith("exec_"):
            owner_id = py_file.stem.removeprefix("exec_")
        elif len(py_file.parts) >= 3 and py_file.parts[1] == "mixins":
            owner_id = py_file.parts[2]
        else:
            continue

        if owner_id not in valid_dag_ids:
            continue

        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=py_file.as_posix())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith(("core.mixins.", "executors.mixins.")):
                    parts = node.module.split(".")
                    if len(parts) >= 3:
                        target_pkg = parts[2]
                        if target_pkg not in ({owner_id} | ALLOWED_BASE_MIXIN_DIRS):
                            violations.append(
                                f"{py_file.as_posix()}:{node.lineno}: cross-stage mixin import "
                                f"'{node.module}' from stage '{owner_id}'"
                            )

    if violations:
        pytest.fail(
            "[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Mixin <dag_id> alignment violation:\n  - "
            + "\n  - ".join(violations)
        )


class SsotSyncSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-30] Shared helpers for SSOT YAML syntax, test_binding, INI, and perimeters synchronization."""

    @staticmethod
    def latest_specs_dir() -> Path:
        return Path(f"docs/{get_latest_doc_version()}/yaml/specs")

    @staticmethod
    def latest_pipeline_dir() -> Path:
        return Path(f"docs/{get_latest_doc_version()}/yaml/pipeline")

    @classmethod
    def load_all_spec_perimeters(cls) -> Dict[str, Set[str]]:
        specs_dir = cls.latest_specs_dir()
        perimeters_map: Dict[str, Set[str]] = {}
        for yf in sorted(specs_dir.rglob("*.yaml")):
            data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
            for spec in data.get("specifications", []):
                spec_id = str(spec.get("id", ""))
                if spec_id:
                    perimeters_map[spec_id] = {
                        str(p) for p in spec.get("perimeters", []) if str(p) not in ("GLOBAL", "pre_flight")
                    }
        return perimeters_map
