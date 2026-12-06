# tests/global_arc/geometry/test_GLOBAL_ARC_37_type_erosion.py

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.global_arc.geometry.mixin_geometry import GeometrySuiteMixin


class TestGlobalArc37TypeErosion(GeometrySuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-37] DuckDB Type Preservation (Anti-Type-Erosion) on EPSG:3035 WKB outputs."""

    def test_GLOBAL_ARC_37_anti_type_erosion(self) -> None:
        proc = BuildDaasIndexRes12Processor(self.db, config=self.config)
        proc.process_daas_index_res12(None, None, None, None, None, None, None, {}, "out_daas_3035")
        schema = {row[0]: row[1] for row in self.db.execute("DESCRIBE out_daas_3035").fetchall()}
        assert schema["geometry"] == "GEOMETRY('EPSG:3035')", (
            f"[GLOBAL-ARC-37] Type Erosion: Expected GEOMETRY('EPSG:3035'), got {schema['geometry']}."
        )
        pq_path = self.given_parquet(
            "out_daas_3035_pq",
            ParquetContractValidator.get_super_magnet_index_contract(),
            [{"h3_res12": 631195506436276223, "geometry": "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"}],
            filename="out_daas_3035.parquet",
        )
        assert ParquetContractValidator.validate_file(
            self.db, pq_path, ParquetContractValidator.get_super_magnet_index_contract(), require_misc=False
        )
