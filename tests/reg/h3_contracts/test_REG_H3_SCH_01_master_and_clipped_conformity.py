# tests/reg/h3_contracts/test_REG_H3_SCH_01_master_and_clipped_conformity.py

from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Sch01MasterAndClippedConformity(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-SCH-01], [REG-H3-POLY-02], [GLOBAL-ARC-12], [GLOBAL-ARC-44] & [GLOBAL-ARC-48] End-to-end Master & Clipped Schema Enforcement."""

    def test_REG_H3_SCH_01_master_and_clipped_schema_conformity(self) -> None:
        contract_ingest = ParquetContractValidator._get_contract("exec_ingest_overture_transit")
        rows = [{
            "id": "'road-1'",
            "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(4.345 50.810, 4.365 50.810)'))",
            "theme": "'transportation'",
            "type": "'segment'",
            "version": "1",
            "misc": "{'class': 'primary', 'confidence': 0.95}",
        }]
        self.given_table("mock_roads", contract_ingest, rows)

        processor = SpatialIndexingProcessor(self.db, [4.34, 50.80, 4.37, 50.82], [8, 9, 10], config=self.config)
        processor.process_feature("mock_roads", "out_master", "transportation", "segment")

        out_file = self.tmp_path / "transportation_segment.parquet"
        self.db.execute(f"COPY out_master TO '{out_file.as_posix()}' (FORMAT PARQUET)")

        expected_contract = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)
        assert ParquetContractValidator.validate_file(
            self.db, out_file, expected_contract, require_misc=True, rule_tag="[REG-H3-SCH-01]"
        )
        s10_pq, s10_txt = processor.generate_entity_store_audit_report(
            self.tmp_path / "s10", [out_file], {"transportation_segment": 1}
        )
        assert s10_pq.exists() and "LINE_SEGMENTIZE_1N" in s10_txt.read_text(encoding="utf-8")

        parent_res10 = self.db.execute("SELECT h3_res10 FROM out_master WHERE id = 'road-1'").fetchone()[0]  # type: ignore

        clip_proc = EntityClippedStoreProcessor(self.db, config=self.config)
        try:
            clip_proc.process_feature("out_master", "out_clipped", "transportation", "segment", stream_view=True)
            out_clip_file = self.tmp_path / "s11" / "transportation_segment.parquet"
            out_clip_file.parent.mkdir(parents=True, exist_ok=True)
            self.db.sql("FROM out_clipped").write_parquet(out_clip_file.as_posix())

            expected_clipped = ParquetContractValidator.get_clipped_schema_contract([8, 9, 10])
            assert ParquetContractValidator.validate_file(
                self.db, out_clip_file, expected_clipped, require_misc=True, rule_tag="[REG-H3-SCH-01]"
            )
            s11_pq, s11_txt = clip_proc.generate_clipped_audit_report(self.tmp_path / "s11", [out_clip_file])
            assert s11_pq.exists() and "road-1" in s11_txt.read_text(encoding="utf-8")

            clip_rows = self.db.execute("SELECT id, entity_id, h3_cell, h3_res10 FROM out_clipped").fetchall()
            assert len(clip_rows) >= 2
            assert all(r[1] == "road-1" and r[0].startswith("road-1_") and r[2] > 0 for r in clip_rows)
            assert all(0 < len(r[3]) < len(parent_res10) for r in clip_rows)
        finally:
            clip_proc.cleanup()
