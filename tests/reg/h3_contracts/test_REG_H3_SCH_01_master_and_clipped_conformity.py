# tests/reg/h3_contracts/test_REG_H3_SCH_01_master_and_clipped_conformity.py

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Sch01MasterAndClippedConformity(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-SCH-01], [REG-H3-POLY-02] & [GLOBAL-ARC-12] OVERTURE v3 Morphology & Super Magnet Schema Conformity."""

    def test_REG_H3_SCH_01_master_and_clipped_schema_conformity(self) -> None:
        register_core_spatial_udfs(self.db)
        v3 = ParquetContractValidator(metric_crs="EPSG:3035")
        seg_row = self.db.execute(
            "SELECT len(h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_GeomFromText('LINESTRING(4.345 50.810, 4.365 50.810)')), 10))"
        ).fetchone()
        assert seg_row is not None and int(seg_row[0]) >= 5

        for cid, row in (
            ("ov_road_topology_res12", {"h3_res12": 631195506436276223, "class_prio": 1, "segment_id": "'road-1'", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093000, 3924050 3093000)'))::GEOMETRY('EPSG:3035')"}),
            ("ov_road_magnets_res12", {"h3_res12": 631195506436276223, "geometry": "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"}),
            ("super_magnet_index", {"h3_res12": 631195506436276223, "geometry": "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"}),
        ):
            ctr = v3.get_contract(cid)
            pq_p = self.given_parquet(f"sch01_{cid}", ctr, [row], filename=f"{cid}.parquet")
            assert ParquetContractValidator.validate_file(self.db, pq_p, ctr, require_misc=False, rule_tag="[REG-H3-SCH-01]")
