# tests/reg/wide_tables/test_REG_WIDE_01_res10_res11_contracts.py
# VERSION ID: 01

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide01Res10Res11Contracts(WideTablesSuiteMixin, BaseGeoETLTest):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-45] Validates Stage 51 (Res 10) and Stage 52 (Res 11) contracts[cite: 1]."""

    def test_REG_WIDE_01_context_store_res10_and_wide_table_res11_contracts(self) -> None:
        _, _, _, _, stage_dirs = self.build_wide_res10_res11_fixture()

        pq_ctx = stage_dirs["build_context_store_res10"] / "context_store_res10.parquet"
        contract_51 = ParquetContractValidator.get_context_store_res10_contract()
        assert ParquetContractValidator.validate_file(
            self.db, pq_ctx, contract_51, require_misc=False, rule_tag="[REG-WIDE-01]"
        )

        row_51 = self.db.execute("""
            SELECT
                is_eligible_for_res11,
                building_type.has_bld_residential,
                building_type.has_bld_unclassified,
                topology_type.is_face_to_secondary,
                topology_type.is_facing_road_with_tram,
                topology_type.is_facing_road_with_bus,
                topology_type.has_pass_2,
                topology_type.has_orphan_address,
                topology_type.has_orphan_poi,
                topology_type.is_isolated_habited_bld,
                topology_type.has_fused_superpoi,
                transportation_type.has_road_secondary,
                transportation_type.has_route_tram,
                transportation_type.has_stop_bus,
                map_extract(accessibility_flags, 'is_park_5_pedestrian')[1]
            FROM out_ctx_res10
        """).fetchone()
        assert row_51 == (True, True, True, True, True, True, True, True, True, True, True, True, True, True, True)

        pq_wide = stage_dirs["build_wide_feature_table_res11"] / "wide_feature_table_res11.parquet"
        contract_52 = ParquetContractValidator.get_wide_feature_table_res11_contract(self.config)
        assert ParquetContractValidator.validate_file(
            self.db, pq_wide, contract_52, require_misc=False, rule_tag="[REG-WIDE-01]"
        )
        self.assert_count("out_wide_res11", 7)

        row_52 = self.db.execute(
            "SELECT has_orphan_address, has_orphan_poi, is_isolated_habited_bld, has_fused_superpoi FROM out_wide_res11 LIMIT 1"
        ).fetchone()
        assert row_52 == (True, True, True, True)