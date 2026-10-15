# tests/reg/test_REG_H3_SCH_02_03_contracts.py
# VERSION ID: 10
import pytest
from pathlib import Path
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder
from tests.conftest import get_mock_config


def test_REG_H3_SCH_02_03_contracts_compliance(tmp_path: Path) -> None:
    """
    [REG-H3-SCH-02], [REG-H3-SCH-03], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Validation of the data contracts.
    Ensures the Spatial Feature Store (Flat Relational Node Schema), Valhalla Raw WKB (Alias 25),
    Flat H3 Coverage Matrix (Alias 26 with anti-ARRAY & Z-Ordering enforcement), Smooth Hulls (Alias 27),
    and Agnostic Multi-Resolution Origins (Alias 22) schemas are strictly enforced via Fail-Fast mechanism.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_schema_02_03_contracts")

    try:
        conn.execute("INSTALL spatial; LOAD spatial;")

        # ---------------------------------------------------------
        # 1. Alias 20 Contract Emulation (Feature Store Vertical Flat) [GLOBAL-ARC-45]
        # ---------------------------------------------------------
        pq_path_20 = tmp_path / "test_feature_store.parquet"
        contract_20 = ParquetContractValidator.get_node_schema_contract()
        rows_20 = [{
            "h3_index": "622053393961615359::BIGINT",
            "entity_id": "'poi_1'",
            "theme": "'places'",
            "type": "'place'"
        }]
        ContractMockBuilder.create_table(conn, "test_alias20", contract_20, rows_20)
        conn.execute(f"COPY test_alias20 TO '{pq_path_20.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_20, contract_20, require_misc=False), (
            "[REG-H3-SCH-02] Node Schema validation failed."
        )

        # ---------------------------------------------------------
        # 2. Alias 25 Contract Emulation (valhalla_raw_wkb) [GLOBAL-ARC-47]
        # ---------------------------------------------------------
        pq_path_25 = tmp_path / "test_valhalla_raw_wkb.parquet"
        contract_25 = ParquetContractValidator.get_raw_isochrone_schema_contract()
        rows_25 = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "15",
            "geom_valhalla": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))'))",
            "is_island": "FALSE"
        }]
        ContractMockBuilder.create_table(conn, "test_alias25", contract_25, rows_25)
        conn.execute(f"COPY test_alias25 TO '{pq_path_25.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_25, contract_25, require_misc=False), (
            "[GLOBAL-ARC-47] valhalla_raw_wkb validation failed."
        )

        # ---------------------------------------------------------
        # 3. Alias 26 Contract Emulation (valhalla_flat_h3 + Z-Order) [GLOBAL-ARC-45] [GLOBAL-ARC-50]
        # ---------------------------------------------------------
        pq_path_26 = tmp_path / "test_valhalla_flat_h3.parquet"
        contract_26 = ParquetContractValidator.get_flat_h3_schema_contract()
        rows_26 = [
            {
                "origin_h3_res10": "100::BIGINT",
                "costing": "'auto'",
                "contour": "15",
                "isochrone_h3_cell": "200::BIGINT",
                "parent_h3_res9": "10::BIGINT"
            },
            {
                "origin_h3_res10": "100::BIGINT",
                "costing": "'auto'",
                "contour": "15",
                "isochrone_h3_cell": "205::BIGINT",
                "parent_h3_res9": "10::BIGINT"
            }
        ]
        ContractMockBuilder.create_table(conn, "test_alias26", contract_26, rows_26)
        conn.execute(f"COPY test_alias26 TO '{pq_path_26.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_26, contract_26, require_misc=False), (
            "[REG-H3-SCH-03] valhalla_flat_h3 validation failed."
        )

        # Negative test: Z-Order violation on valhalla_flat_h3 must fail fast [GLOBAL-ARC-50]
        pq_path_26_unsorted = tmp_path / "test_valhalla_flat_h3_unsorted.parquet"
        rows_26_unsorted = [
            {
                "origin_h3_res10": "100::BIGINT",
                "costing": "'auto'",
                "contour": "15",
                "isochrone_h3_cell": "999::BIGINT",
                "parent_h3_res9": "10::BIGINT"
            },
            {
                "origin_h3_res10": "100::BIGINT",
                "costing": "'auto'",
                "contour": "15",
                "isochrone_h3_cell": "200::BIGINT",
                "parent_h3_res9": "10::BIGINT"
            }
        ]
        ContractMockBuilder.create_table(conn, "test_alias26_unsorted", contract_26, rows_26_unsorted)
        conn.execute(f"COPY test_alias26_unsorted TO '{pq_path_26_unsorted.as_posix()}' (FORMAT PARQUET)")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\] Z-Order Sorting Violation"):
            ParquetContractValidator.validate_file(conn, pq_path_26_unsorted, contract_26, require_misc=False)

        # ---------------------------------------------------------
        # 4. Alias 27 Contract Emulation (valhalla_smooth_hull) [REG-VAL-06]
        # ---------------------------------------------------------
        pq_path_27 = tmp_path / "test_valhalla_smooth_hull.parquet"
        contract_27 = ParquetContractValidator.get_smooth_hull_schema_contract()
        rows_27 = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "15",
            "geom_h3_hull": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))'))"
        }]
        ContractMockBuilder.create_table(conn, "test_alias27", contract_27, rows_27)
        conn.execute(f"COPY test_alias27 TO '{pq_path_27.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_27, contract_27, require_misc=False), (
            "[REG-VAL-06] valhalla_smooth_hull validation failed."
        )

        # ---------------------------------------------------------
        # 5. Alias 22 Emulation (Agnostic Routing Origins) [REG-VAL-04] [REG-VAL-08]
        # ---------------------------------------------------------
        pq_path_22 = tmp_path / "test_routing_origins.parquet"
        contract_22 = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
        rows_22 = [{
            "origin_h3_cell": "622053393961615359::BIGINT",
            "origin_anchor_h3_cell": "631060593216356351::BIGINT",
            "infra_types": "['residential', 'transit_3']::VARCHAR[]"
        }]
        ContractMockBuilder.create_table(conn, "test_alias22", contract_22, rows_22)
        conn.execute(f"COPY test_alias22 TO '{pq_path_22.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_22, contract_22, require_misc=False), (
            "Routing Origins validation failed."
        )

    finally:
        conn.close()
    