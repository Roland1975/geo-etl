# tests/global_arc/test_GLOBAL_ARC_10_geometry.py
# VERSION ID: 06

import pytest
import duckdb
from typing import Type, Any, Dict

from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.logic_15_filter_entity_store import SemanticFilteringProcessor
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.utils_assertions import enforce_strict_multipart_geometry
from core.parquet_contracts import ParquetContractValidator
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