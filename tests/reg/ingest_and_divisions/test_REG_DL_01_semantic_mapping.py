# tests/reg/ingest_and_divisions/test_REG_DL_01_semantic_mapping.py
# VERSION ID: 03

from typing import Any, Dict

from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegDl01SemanticMapping(BaseGeoETLTest):
    """[REG-DL-01] Validates Overture 2026-10-21.0 taxonomy.primary, ST_Intersects division_area filtering & off-BBOX division node survival."""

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
        proc = SemanticMappingProcessor(self.db, config=self.config)
        proc.process_raw_download(raw_file, out_file, places_contract)

        res = self.db.execute(
            f"SELECT theme, type, misc.name, misc.category, misc.basic_category, "
            f"misc.operating_status, misc.locality, misc.postcode, misc.region "
            f"FROM read_parquet('{out_file.as_posix()}')"
        ).fetchone()
        assert res == ("places", "place", "Test Cafe", "cafe", "cafe", "open", "Uccle", "1180", "BRU")

        div_area_raw_contract = {
            "id": "VARCHAR", "division_id": "VARCHAR", "geometry": "GEOMETRY", "version": "INTEGER",
            "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "admin_level": "INTEGER",
            "class": "VARCHAR", "country": "VARCHAR", "region": "VARCHAR",
            "is_land": "BOOLEAN", "is_territorial": "BOOLEAN",
        }
        div_area_rows = [
            {
                "id": "'area_be_land'", "division_id": "'div_be'",
                "geometry": "ST_GeomFromText('POLYGON((4.34 50.80, 4.34 50.82, 4.37 50.82, 4.37 50.80, 4.34 50.80))')",
                "version": "1", "names": "{'primary': 'Belgique'}", "subtype": "'country'", "admin_level": "1",
                "class": "'land'", "country": "'BE'", "region": "NULL", "is_land": "TRUE", "is_territorial": "TRUE",
            },
            {
                "id": "'area_be_maritime'", "division_id": "'div_be_sea'",
                "geometry": "ST_GeomFromText('POLYGON((4.34 50.80, 4.34 50.82, 4.37 50.82, 4.37 50.80, 4.34 50.80))')",
                "version": "1", "names": "{'primary': 'Mer du Nord'}", "subtype": "'country'", "admin_level": "1",
                "class": "'maritime'", "country": "'BE'", "region": "NULL", "is_land": "FALSE", "is_territorial": "FALSE",
            },
            {
                "id": "'area_fr_out'", "division_id": "'div_fr'",
                "geometry": "ST_GeomFromText('POLYGON((2.0 48.0, 2.0 49.0, 3.0 49.0, 3.0 48.0, 2.0 48.0))')",
                "version": "1", "names": "{'primary': 'France'}", "subtype": "'country'", "admin_level": "1",
                "class": "'land'", "country": "'FR'", "region": "NULL", "is_land": "TRUE", "is_territorial": "TRUE",
            },
        ]
        raw_div_file = self.given_parquet("mock_raw_div", div_area_raw_contract, div_area_rows, filename="raw_div_area.parquet")
        out_div_file = self.tmp_path / "mapped_div_area.parquet"
        div_area_contract: Dict[str, Any] = next(
            c for c in ssot["contracts"] if c.get("theme") == "divisions" and c.get("type") == "division_area"
        )
        cnt_div = proc.process_raw_download(raw_div_file, out_div_file, div_area_contract)
        assert cnt_div == 1

        div_node_raw_contract = {
            "id": "VARCHAR", "geometry": "GEOMETRY", "version": "INTEGER",
            "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "admin_level": "INTEGER",
            "class": "VARCHAR", "country": "VARCHAR", "region": "VARCHAR",
            "parent_division_id": "VARCHAR", "hierarchies": "STRUCT(division_id VARCHAR, subtype VARCHAR, \"name\" VARCHAR)[][]",
        }
        div_node_rows = [{
            "id": "'div_be'", "geometry": "ST_GeomFromText('POINT(4.66 50.64)')", "version": "1",
            "names": "{'primary': 'Belgique'}", "subtype": "'country'", "admin_level": "1",
            "class": "NULL", "country": "'BE'", "region": "NULL", "parent_division_id": "NULL",
            "hierarchies": "[[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}]]",
        }]
        raw_node_file = self.given_parquet("mock_raw_div_node", div_node_raw_contract, div_node_rows, filename="raw_div_node.parquet")
        out_node_file = self.tmp_path / "mapped_div_node.parquet"
        div_node_contract: Dict[str, Any] = next(
            c for c in ssot["contracts"] if c.get("theme") == "divisions" and c.get("type") == "division"
        )
        assert proc.process_raw_download(raw_node_file, out_node_file, div_node_contract) == 1