# tests/reg/ingest_and_divisions/test_REG_DL_01_semantic_mapping.py
# VERSION ID: 01

from typing import Any, Dict

from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegDl01SemanticMapping(BaseGeoETLTest):
    """[REG-DL-01] Validates Overture 2026-10-21.0 taxonomy.primary, operating_status, and address extraction."""

    def test_REG_DL_01_data_driven_semantic_mapping(self) -> None:
        out_file = self.tmp_path / "mapped_test.parquet"
        contract_raw = {
            "id": "VARCHAR", "geometry": "GEOMETRY", "version": "INTEGER",
            "names": "STRUCT(primary VARCHAR)",
            "taxonomy": "STRUCT(primary VARCHAR, hierarchy VARCHAR[], alternates VARCHAR[])",
            "basic_category": "VARCHAR", "operating_status": "VARCHAR",
            "addresses": "STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR)[]",
            "websites": "VARCHAR[]", "emails": "VARCHAR[]", "socials": "VARCHAR[]",
            "phones": "VARCHAR[]", "confidence": "DOUBLE",
        }
        rows = [{
            "id": "'uuid-1'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", "version": "1",
            "names": "{'primary': 'Test Cafe'}",
            "taxonomy": "{'primary': 'cafe', 'hierarchy': ['food_and_drink', 'cafe'], 'alternates': ['coffee_shop']}",
            "basic_category": "'cafe'", "operating_status": "'open'",
            "addresses": "[{'freeform': 'Chaussée de Waterloo 10', 'locality': 'Uccle', 'postcode': '1180', 'region': 'BRU'}]",
            "websites": "['https://cafe.be']::VARCHAR[]", "emails": "[]::VARCHAR[]",
            "socials": "[]::VARCHAR[]", "phones": "[]::VARCHAR[]", "confidence": "0.95",
        }]
        raw_file = self.given_parquet("mock_raw", contract_raw, rows, filename="raw_test.parquet")

        ssot = ParquetContractValidator._load_yaml()
        places_contract: Dict[str, Any] = next(
            c for c in ssot["contracts"] if c.get("theme") == "places" and c.get("type") == "place"
        )

        SemanticMappingProcessor(self.db).process_raw_download(raw_file, out_file, places_contract)

        res = self.db.execute(
            f"SELECT theme, type, misc.name, misc.category, misc.basic_category, "
            f"misc.operating_status, misc.locality, misc.postcode, misc.region "
            f"FROM read_parquet('{out_file.as_posix()}')"
        ).fetchone()
        assert res == ("places", "place", "Test Cafe", "cafe", "cafe", "open", "Uccle", "1180", "BRU")

        expected_schema = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="places", feature_type="place"
        )
        assert ParquetContractValidator.validate_file(self.db, out_file, expected_schema, require_misc=True)