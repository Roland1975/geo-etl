# tests/reg/test_REG_H3_SCH_02_03_contracts.py
# VERSION ID: 14

import pytest
from pathlib import Path
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder
from tests.conftest import get_mock_config


def test_REG_H3_SCH_02_03_contracts_compliance(tmp_path: Path) -> None:
    """
    [REG-H3-SCH-02], [REG-H3-SCH-03], [GLOBAL-ARC-10], [GLOBAL-ARC-37], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    Validation of the data contracts.
    Ensures the Spatial Feature Store (build_feature_store Option B+C), Valhalla Raw WKB (build_isochrones in EPSG:3812),
    Flat H3 Coverage Matrix (polyfill_isochrones with anti-ARRAY & Z-Ordering enforcement),
    Smooth Hulls (smooth_isochrones in EPSG:3812), and Agnostic Multi-Resolution Origins (build_isochrone_origins)
    schemas are strictly enforced via Fail-Fast mechanism.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_schema_02_03_contracts")

    try:
        conn.execute("INSTALL spatial; LOAD spatial;")

        pq_path_fs = tmp_path / "test_feature_store.parquet"
        contract_fs = ParquetContractValidator.get_node_schema_contract()
        rows_fs = [{
            "h3_index": "622053393961615359::BIGINT",
            "id": "'poi_1_cell_1'",
            "entity_id": "'poi_1'",
            "theme": "'places'",
            "type": "'place'",
            "primary_cat": "'restaurant'",
            "secondary_cat": "'cafe'"
        }]
        ContractMockBuilder.create_table(conn, "test_fs", contract_fs, rows_fs)
        conn.execute(f"COPY test_fs TO '{pq_path_fs.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_fs, contract_fs, require_misc=False), (
            "[REG-H3-SCH-02] Node Schema validation failed."
        )

        pq_path_raw = tmp_path / "test_valhalla_raw_wkb.parquet"
        contract_raw = ParquetContractValidator.get_raw_isochrone_schema_contract()
        rows_raw = [{
            "origin_h3_cell": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "15",
            "geom_valhalla": "ST_Multi(ST_GeomFromText('POLYGON((649000 665000, 649000 665010, 649010 665010, 649000 665000))'))::GEOMETRY('EPSG:3812')",
            "is_island": "FALSE"
        }]
        ContractMockBuilder.create_table(conn, "test_raw_iso", contract_raw, rows_raw)
        conn.execute(f"COPY test_raw_iso TO '{pq_path_raw.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_raw, contract_raw, require_misc=False), (
            "[GLOBAL-ARC-47] valhalla_raw_wkb validation failed."
        )

        pq_path_raw_bad_crs = tmp_path / "test_valhalla_raw_wkb_bad_crs.parquet"
        contract_raw_wgs84 = dict(contract_raw)
        contract_raw_wgs84["geom_valhalla"] = "GEOMETRY('OGC:CRS84')"
        ContractMockBuilder.create_table(conn, "test_raw_iso_bad_crs", contract_raw_wgs84, [{
            "origin_h3_cell": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "15",
            "geom_valhalla": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))'))::GEOMETRY('OGC:CRS84')",
            "is_island": "FALSE"
        }])
        conn.execute(f"COPY test_raw_iso_bad_crs TO '{pq_path_raw_bad_crs.as_posix()}' (FORMAT PARQUET)")
        with pytest.raises(TypeError, match=r"CRS/Geometry mismatch for 'geom_valhalla'"):
            ParquetContractValidator.validate_file(conn, pq_path_raw_bad_crs, contract_raw, require_misc=False)

        pq_path_flat = tmp_path / "test_valhalla_flat_h3.parquet"
        contract_flat = ParquetContractValidator.get_flat_h3_schema_contract()
        rows_flat = [
            {
                "origin_h3_cell": "100::BIGINT",
                "costing": "'auto'",
                "contour": "15",
                "isochrone_h3_cell": "200::BIGINT",
                "parent_h3_cell": "10::BIGINT"
            },
            {
                "origin_h3_cell": "100::BIGINT",
                "costing": "'auto'",
                "contour": "15",
                "isochrone_h3_cell": "205::BIGINT",
                "parent_h3_cell": "10::BIGINT"
            }
        ]
        ContractMockBuilder.create_table(conn, "test_flat_iso", contract_flat, rows_flat)
        conn.execute(f"COPY test_flat_iso TO '{pq_path_flat.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_flat, contract_flat, require_misc=False), (
            "[REG-H3-SCH-03] valhalla_flat_h3 validation failed."
        )

        pq_path_flat_unsorted = tmp_path / "test_valhalla_flat_h3_unsorted.parquet"
        rows_flat_unsorted = [
            {
                "origin_h3_cell": "100::BIGINT",
                "costing": "'auto'",
                "contour": "15",
                "isochrone_h3_cell": "999::BIGINT",
                "parent_h3_cell": "10::BIGINT"
            },
            {
                "origin_h3_cell": "100::BIGINT",
                "costing": "'auto'",
                "contour": "15",
                "isochrone_h3_cell": "200::BIGINT",
                "parent_h3_cell": "10::BIGINT"
            }
        ]
        ContractMockBuilder.create_table(conn, "test_flat_unsorted", contract_flat, rows_flat_unsorted)
        conn.execute(f"COPY test_flat_unsorted TO '{pq_path_flat_unsorted.as_posix()}' (FORMAT PARQUET)")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\] Z-Order Sorting Violation"):
            ParquetContractValidator.validate_file(conn, pq_path_flat_unsorted, contract_flat, require_misc=False)

        pq_path_smooth = tmp_path / "test_valhalla_smooth_hull.parquet"
        contract_smooth = ParquetContractValidator.get_smooth_hull_schema_contract()
        rows_smooth = [{
            "origin_h3_cell": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "15",
            "geom_h3_hull": "ST_Multi(ST_GeomFromText('POLYGON((649000 665000, 649000 665010, 649010 665010, 649000 665000))'))::GEOMETRY('EPSG:3812')"
        }]
        ContractMockBuilder.create_table(conn, "test_smooth_iso", contract_smooth, rows_smooth)
        conn.execute(f"COPY test_smooth_iso TO '{pq_path_smooth.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_smooth, contract_smooth, require_misc=False), (
            "[REG-VAL-06] valhalla_smooth_hull validation failed."
        )

        pq_path_origins = tmp_path / "test_routing_origins.parquet"
        contract_origins = ParquetContractValidator._get_contract("exec_build_isochrone_origins")
        rows_origins = [{
            "origin_h3_cell": "622053393961615359::BIGINT",
            "origin_anchor_h3_cell": "631060593216356351::BIGINT",
            "infra_types": "['residential', 'route_bus']::VARCHAR[]"
        }]
        ContractMockBuilder.create_table(conn, "test_origins", contract_origins, rows_origins)
        conn.execute(f"COPY test_origins TO '{pq_path_origins.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_origins, contract_origins, require_misc=False), (
            "Routing Origins validation failed."
        )

    finally:
        conn.close()