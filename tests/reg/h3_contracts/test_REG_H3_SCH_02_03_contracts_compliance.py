# tests/reg/h3_contracts/test_REG_H3_SCH_02_03_contracts_compliance.py

import pytest

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Sch02And03ContractsCompliance(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-SCH-03], [REG-H3-RES-01], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Division Bridge & TT Edges Res 12 contract tests."""

    def test_REG_H3_SCH_02_03_contracts_compliance(self) -> None:
        contract_contour = ParquetContractValidator.get_overture_division_contour_contract(metric_crs="EPSG:3035")
        geom_3035 = "ST_Multi(ST_GeomFromText('POLYGON((3924000 3093000, 3924000 3093010, 3924010 3093010, 3924000 3093000))'))::GEOMETRY('EPSG:3035')"
        pq_contour = self.given_parquet(
            "test_div_contour", contract_contour,
            [{"division_id": "'div_1'", "hierarchy_level": "1", "geometry": geom_3035}],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_contour, contract_contour, require_misc=False)

        contract_wgs84 = dict(contract_contour, geometry="GEOMETRY('OGC:CRS84')")
        pq_bad_crs = self.given_parquet(
            "test_div_bad_crs", contract_wgs84,
            [{"division_id": "'div_1'", "hierarchy_level": "1", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))'))::GEOMETRY('OGC:CRS84')"}],
        )
        with pytest.raises(TypeError, match=r"CRS/Geometry mismatch for 'geometry'"):
            ParquetContractValidator.validate_file(self.db, pq_bad_crs, contract_contour, require_misc=False)

        contract_edges = ParquetContractValidator.get_tt_edges_res12_contract()
        pq_edges = self.given_parquet(
            "test_tt_edges", contract_edges,
            [
                {"origin_res12": "100::BIGINT", "target_res12": "200::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "150"},
                {"origin_res12": "105::BIGINT", "target_res12": "200::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "140::SMALLINT", "network_dist_m": "170"},
            ],
        )
        assert ParquetContractValidator.validate_file(self.db, pq_edges, contract_edges, require_misc=False)

        pq_unsorted = self.given_parquet(
            "test_tt_edges_unsorted", contract_edges,
            [
                {"origin_res12": "500::BIGINT", "target_res12": "200::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "150"},
                {"origin_res12": "100::BIGINT", "target_res12": "200::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "140::SMALLINT", "network_dist_m": "170"},
            ],
        )
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\] Z-Order Sorting Violation"):
            ParquetContractValidator.validate_file(self.db, pq_unsorted, contract_edges, require_misc=False)
