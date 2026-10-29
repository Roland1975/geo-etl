# tests/reg/h3_contracts/test_REG_H3_SCH_02_03_contracts_compliance.py
# VERSION ID: 01

import pytest

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Sch02And03ContractsCompliance(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-SCH-02], [REG-H3-SCH-03], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Isochrone & Origins contract tests[cite: 1]."""

    def test_REG_H3_SCH_02_03_contracts_compliance(self) -> None:
        contract_fs = ParquetContractValidator.get_node_schema_contract()
        pq_fs = self.given_parquet(
            "test_fs", contract_fs,
            [{"h3_index": "622053393961615359::BIGINT", "id": "'p1_c1'", "entity_id": "'p1'", "theme": "'places'", "type": "'place'", "primary_cat": "'restaurant'", "secondary_cat": "'cafe'"}],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_fs, contract_fs, require_misc=False)

        contract_raw = ParquetContractValidator.get_raw_isochrone_schema_contract()
        geom_3812 = "ST_Multi(ST_GeomFromText('POLYGON((649000 665000, 649000 665010, 649010 665010, 649000 665000))'))::GEOMETRY('EPSG:3812')"
        pq_raw = self.given_parquet(
            "test_raw_iso", contract_raw,
            [{"origin_h3_cell": "622053393961615359::BIGINT", "costing": "'auto'", "contour": "15", "geom_valhalla": geom_3812, "is_island": "FALSE"}],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_raw, contract_raw, require_misc=False)

        contract_raw_wgs84 = dict(contract_raw, geom_valhalla="GEOMETRY('OGC:CRS84')")
        pq_bad_crs = self.given_parquet(
            "test_raw_bad_crs", contract_raw_wgs84,
            [{"origin_h3_cell": "622053393961615359::BIGINT", "costing": "'auto'", "contour": "15", "geom_valhalla": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))'))::GEOMETRY('OGC:CRS84')", "is_island": "FALSE"}],
        )
        with pytest.raises(TypeError, match=r"CRS/Geometry mismatch for 'geom_valhalla'"):
            ParquetContractValidator.validate_file(self.db, pq_bad_crs, contract_raw, require_misc=False)

        contract_flat = ParquetContractValidator.get_flat_h3_schema_contract()
        pq_flat = self.given_parquet(
            "test_flat_iso", contract_flat,
            [
                {"origin_h3_cell": "100::BIGINT", "costing": "'auto'", "contour": "15", "isochrone_h3_cell": "200::BIGINT", "parent_h3_cell": "10::BIGINT"},
                {"origin_h3_cell": "100::BIGINT", "costing": "'auto'", "contour": "15", "isochrone_h3_cell": "205::BIGINT", "parent_h3_cell": "10::BIGINT"},
            ],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_flat, contract_flat, require_misc=False)

        pq_unsorted = self.given_parquet(
            "test_flat_unsorted", contract_flat,
            [
                {"origin_h3_cell": "100::BIGINT", "costing": "'auto'", "contour": "15", "isochrone_h3_cell": "999::BIGINT", "parent_h3_cell": "10::BIGINT"},
                {"origin_h3_cell": "100::BIGINT", "costing": "'auto'", "contour": "15", "isochrone_h3_cell": "200::BIGINT", "parent_h3_cell": "10::BIGINT"},
            ],
        )
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\] Z-Order Sorting Violation"):
            ParquetContractValidator.validate_file(self.db, pq_unsorted, contract_flat, require_misc=False)

        contract_smooth = ParquetContractValidator.get_smooth_hull_schema_contract()
        pq_smooth = self.given_parquet(
            "test_smooth_iso", contract_smooth,
            [{"origin_h3_cell": "622053393961615359::BIGINT", "costing": "'auto'", "contour": "15", "geom_h3_hull": geom_3812}],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_smooth, contract_smooth, require_misc=False)

        contract_origins = ParquetContractValidator._get_contract("exec_build_isochrone_origins")
        pq_origins = self.given_parquet(
            "test_origins", contract_origins,
            [{"origin_h3_cell": "622053393961615359::BIGINT", "origin_anchor_h3_cell": "631060593216356351::BIGINT", "infra_types": "['residential', 'route_bus']::VARCHAR[]"}],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_origins, contract_origins, require_misc=False)