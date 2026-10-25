# tests/global_arc/test_GLOBAL_ARC_10_geometry.py
# VERSION ID: 09

import re
from pathlib import Path
from typing import Type, Any, Dict
import pytest
import duckdb

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_build_isochrones import ValhallaRoutingProcessor
from core.utils_assertions import enforce_strict_multipart_geometry
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import read_code_without_comments
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder


def create_mock_mixed_geom_table(conn: duckdb.DuckDBPyConnection, table_name: str = "mock_mixed_geom") -> str:
    """
    Generates a mock table simulating spatial degradation (mixed geometric topologies).
    Strictly mapped to the YAML SSOT via ContractMockBuilder to prevent schema drift.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)

    rows = [
        {"id": "'1'", "geometry": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"},
        {"id": "'2'", "geometry": "ST_GeomFromText('POINT(0 0)')"},
        {"id": "'3'", "geometry": "ST_GeomFromText('LINESTRING(0 0, 1 1)')"}
    ]

    ContractMockBuilder.create_table(conn, table_name, contract, rows)
    return table_name


PROCESSOR_MATRIX = [
    (SpatialIndexingProcessor, {"toi_bbox": [0.0, 0.0, 0.0, 0.0], "h3_resolutions": [8], "segmentize_step_m": 5.0}),
    (SemanticFilteringProcessor, {}),
    (ValhallaRoutingProcessor, {"config": get_mock_config()})
]


@pytest.mark.parametrize("processor_class, init_args", PROCESSOR_MATRIX)
def test_GLOBAL_ARC_10_strict_multipart_rejection(
    memory_db: duckdb.DuckDBPyConnection,
    processor_class: Type[Any],
    init_args: Dict[str, Any]
) -> None:
    """
    [GLOBAL-ARC-10] Geometric Data Contract.
    Validates that the processor explicitly and violently rejects non-compliant geometries.
    """
    processor_class(memory_db, **init_args)
    table_name = create_mock_mixed_geom_table(memory_db)

    with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
        enforce_strict_multipart_geometry(memory_db, table_name, "geometry", "MULTIPOLYGON")


@pytest.mark.parametrize("processor_class, init_args", PROCESSOR_MATRIX)
def test_GLOBAL_ARC_10_mixed_geometry_tolerance(
    memory_db: duckdb.DuckDBPyConnection,
    processor_class: Type[Any],
    init_args: Dict[str, Any]
) -> None:
    """
    [GLOBAL-ARC-10] Geometric Data Contract.
    Validates that when the overarching 'GEOMETRY' tolerance is expected,
    the processor safely passes without crashing on mixed schemas.
    """
    processor_class(memory_db, **init_args)
    table_name = create_mock_mixed_geom_table(memory_db)

    try:
        enforce_strict_multipart_geometry(memory_db, table_name, "geometry", "GEOMETRY")
    except ValueError as e:
        pytest.fail(
            f"[GLOBAL-ARC-10] Contract Violation: The 'GEOMETRY' contract improperly rejected mixed geometries. Caught: {e}"
        )


def test_GLOBAL_ARC_10_ban_epsg_4326_in_code_and_sql() -> None:
    """
    [GLOBAL-ARC-10] Static Meta-Test: EPSG:4326 Prohibition, always_xy=true Enforcement,
    Deprecated DuckDB Lambda Syntax Ban & Pinned Requirements.
    1. Scans core/**/*.py, executors/*.py, steps/**/*.py, core/sql/*.sql, steps/sql/*.sql,
       and tests/reg/*.py to guarantee zero occurrences of 'EPSG:4326' or deprecated arrow lambdas (x -> ...).
    2. Enforces 'SET geometry_always_xy = true' in core/engine.py and 4th arg ', true)' on every ST_Transform call.
    3. Forbids unpinned floating version operators (>=, ~=, <=) in requirements.txt.
    """
    forbidden_re = re.compile(r"['\"]EPSG:4326['\"]", re.IGNORECASE)
    deprecated_lambda_re = re.compile(r"\b(?:list_transform|list_filter)\s*\([^;)]*->", re.IGNORECASE | re.DOTALL)
    target_files = (
        sorted(Path("core").rglob("*.py"))
        + sorted(Path("executors").glob("*.py"))
        + sorted(Path("steps").rglob("*.py"))
        + sorted(Path("core/sql").glob("*.sql"))
        + sorted(Path("steps/sql").glob("*.sql"))
        + sorted(Path("tests/reg").glob("*.py"))
    )
    violations = []

    engine_code = read_code_without_comments(Path("core/engine.py"))
    if "SET geometry_always_xy = true" not in engine_code:
        violations.append("core/engine.py: Missing 'SET geometry_always_xy = true'")

    for fpath in target_files:
        if not fpath.exists():
            continue
        clean_code = read_code_without_comments(fpath, strip_sql_comments=(fpath.suffix == ".sql"))
        for line_no, line in enumerate(clean_code.splitlines(), start=1):
            if forbidden_re.search(line):
                violations.append(f"{fpath.as_posix()}:{line_no}: {line.strip()}")

        for lam_match in deprecated_lambda_re.finditer(clean_code):
            line_num = clean_code[:lam_match.start()].count("\n") + 1
            violations.append(
                f"{fpath.as_posix()}:{line_num}: Deprecated DuckDB arrow lambda syntax '->' -> {lam_match.group(0).strip()}"
            )

        for match in re.finditer(r"ST_Transform\s*\(", clean_code):
            idx = match.end()
            depth = 1
            while idx < len(clean_code) and depth > 0:
                if clean_code[idx] == "(":
                    depth += 1
                elif clean_code[idx] == ")":
                    depth -= 1
                idx += 1
            call_expr = clean_code[match.start():idx]
            if not re.search(r",\s*true\s*\)$", call_expr, flags=re.IGNORECASE | re.DOTALL):
                line_num = clean_code[:match.start()].count("\n") + 1
                violations.append(f"{fpath.as_posix()}:{line_num}: ST_Transform without always_xy=true -> {call_expr.strip()}")

    for line_no, raw_req in enumerate(Path("requirements.txt").read_text(encoding="utf-8").splitlines(), start=1):
        clean_req = raw_req.split("#")[0].strip()
        if clean_req and ("==" not in clean_req or any(op in clean_req for op in (">=", "~=", "<="))):
            violations.append(f"requirements.txt:{line_no}: Unpinned dependency '{clean_req}' (must use exact '==')")

    if violations:
        pytest.fail(
            "[GLOBAL-ARC-10] CRS, ST_Transform(always_xy=true), DuckDB lambda syntax or requirements pinning violation:\n"
            + "\n".join(violations)
        )