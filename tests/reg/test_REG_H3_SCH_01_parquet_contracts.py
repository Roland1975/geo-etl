# tests/reg/test_REG_H3_SCH_01_parquet_contracts.py
# VERSION ID: 14

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegH3Sch01ParquetContracts(BaseGeoETLTest):
    """
    [REG-H3-SCH-01] GeoParquet Master & Clipped Schema Compliance & End-to-End Conformity.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Consolidated on BaseGeoETLTest.
    """

    def test_REG_H3_SCH_01_master_schema_compliance(self) -> None:
        """
        [REG-H3-SCH-01] Validates that the GeoParquet output strictly adheres
        to the SSOT build_entity_store contract (has_name at root, confidence in misc, exact EPSG:3812 CRS).
        """
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
        rows = [{
            "id": "'uuid-1234'",
            "geometry": "ST_GeomFromText('POINT(4.3 50.8)')::GEOMETRY('EPSG:3812')",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "has_name": "TRUE",
            "misc": "{'category': 'restaurant', 'confidence': 0.95}",
            "h3_res10": "[622053393961615359]::BIGINT[]"
        }]
        pq_path = self.given_parquet("test_schema", contract, rows, filename="test_master_schema.parquet")

        columns = self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
        col_dict = {col[0]: col[1] for col in columns}

        expected_core = {
            "id": "VARCHAR",
            "geometry": "GEOMETRY('EPSG:3812')",
            "theme": "VARCHAR",
            "type": "VARCHAR",
            "version": "INTEGER",
            "has_name": "BOOLEAN",
            "h3_res10": "BIGINT[]",
            "misc": "STRUCT"
        }

        for col_name, expected_type in expected_core.items():
            assert col_name in col_dict, (
                f"[REG-H3-SCH-01] Contract violation: Missing mandatory column '{col_name}'."
            )
            assert col_dict[col_name] == expected_type or col_dict[col_name].startswith(expected_type), (
                f"[REG-H3-SCH-01] Type violation for '{col_name}': Expected {expected_type}, got {col_dict[col_name]}."
            )

        assert "confidence" not in col_dict, (
            "[REG-H3-SCH-01] Violation: 'confidence' should not be at the root."
        )

    def test_REG_H3_SCH_01_master_and_clipped_schema_conformity(self) -> None:
        """
        [REG-H3-SCH-01], [GLOBAL-ARC-44] & [GLOBAL-ARC-48] End-to-end Master & Clipped Schema Enforcement
        through SpatialIndexingProcessor (10_build_entity_store) and EntityClippedStoreProcessor
        (11_build_entity_clipped_store with stream_view=True and Map-Reduce _process_chunk).
        """
        contract_ingest = ParquetContractValidator._get_contract("exec_ingest_overture_transit")
        rows = [{
            "id": "'road-1'",
            "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(4.345 50.810, 4.365 50.810)'))",
            "theme": "'transportation'",
            "type": "'segment'",
            "version": "1",
            "misc": "{'class': 'primary', 'confidence': 0.95}"
        }]
        self.given_table("mock_roads", contract_ingest, rows)

        processor = SpatialIndexingProcessor(self.db, [4.34, 50.80, 4.37, 50.82], [8, 9, 10], config=self.config)
        processor.process_feature("mock_roads", "out_master", "transportation", "segment")

        out_file = self.tmp_path / "out_master.parquet"
        self.db.execute(f"COPY out_master TO '{out_file.as_posix()}' (FORMAT PARQUET)")

        expected_contract = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=False)
        assert ParquetContractValidator.validate_file(
            self.db,
            out_file,
            expected_contract,
            require_misc=True,
            rule_tag="[REG-H3-SCH-01]"
        ), "Master Schema deviates from SSOT YAML specification."

        parent_res10 = self.db.execute("SELECT h3_res10 FROM out_master WHERE id = 'road-1'").fetchone()[0]  # type: ignore

        clip_proc = EntityClippedStoreProcessor(self.db, config=self.config)
        try:
            clip_proc.process_feature("out_master", "out_clipped", "transportation", "segment", stream_view=True)

            out_clip_file = self.tmp_path / "out_clipped.parquet"
            self.db.sql("FROM out_clipped").write_parquet(out_clip_file.as_posix())

            expected_clipped = ParquetContractValidator.get_clipped_schema_contract([8, 9, 10])
            assert ParquetContractValidator.validate_file(
                self.db,
                out_clip_file,
                expected_clipped,
                require_misc=True,
                rule_tag="[REG-H3-SCH-01]"
            ), "Clipped Schema deviates from SSOT YAML specification."

            clip_rows = self.db.execute("SELECT id, entity_id, h3_cell, h3_res10 FROM out_clipped").fetchall()
            assert len(clip_rows) >= 2, "Multi-cell road segment must be physically split into >= 2 H3 cell fragments."
            assert all(r[1] == "road-1" and r[0].startswith("road-1_") and r[2] > 0 for r in clip_rows)
            assert all(0 < len(r[3]) < len(parent_res10) for r in clip_rows), (
                "Each clipped Res 9 fragment must only carry its own local h3_res10 cells, not the full parent h3_res10 array."
            )
        finally:
            clip_proc.cleanup()