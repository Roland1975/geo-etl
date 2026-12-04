# tests/reg/filtering/test_REG_FLT_DEDUP_02_semantic_keys.py

from typing import Any, Dict

from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegFltDedup02SemanticKeys(BaseGeoETLTest):
    """
    [REG-FLT-DEDUP-02] Validates semantic-key H3 Res 15 anti-stacking deduplication in Stage 12
    (POIs, BOSA units, DE NULL postcodes, NL postcode canonicalization) & Stage 00 address contract.
    """

    def test_REG_FLT_DEDUP_02_poi_semantic_merge_and_bosa_unit_preservation(self) -> None:
        poi_rows = [
            {
                "id": "'poi_van_buuren_b'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))",
                "theme": "'places'", "type": "'place'",
                "has_name": "TRUE",
                "misc": "{'basic_category': 'museum', 'category': 'museum', 'confidence': 0.998, 'name': 'Van Buuren Museum', 'street': 'Léo Erreralaan 41'}",
                "h3_res9": "[222]::BIGINT[]",
            },
            {
                "id": "'poi_van_buuren_a'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))",
                "theme": "'places'", "type": "'place'",
                "has_name": "TRUE",
                "misc": "{'basic_category': 'museum', 'category': 'museum', 'confidence': 0.993, 'name': 'Musée et Jardins van Buuren', 'street': 'Avenue Léo Errera'}",
                "h3_res9": "[111]::BIGINT[]",
            },
        ]
        self.given_master_table("mock_dedup02_pois", rows=poi_rows, resolutions=[9], include_siblings=False)
        proc = SemanticFilteringProcessor(self.db, config=self.config)
        proc.process_feature("mock_dedup02_pois", "out_dedup02_pois", "places", "place", ["*"], 0.0)
        self.assert_count("out_dedup02_pois", 1)
        poi_res = self.db.execute("SELECT id, siblings_ids, h3_res9 FROM out_dedup02_pois").fetchone()
        assert poi_res == ("poi_van_buuren_a", ["poi_van_buuren_b"], [111])

        addr_rows = [
            {
                "id": "'bosa_u0101_a'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649010 665010)'))",
                "theme": "'addresses'", "type": "'address'",
                "has_name": "TRUE",
                "misc": "{'postcode': '1180', 'street_fr': 'Avenue Winston Churchill', 'street_nl': 'Winston Churchilllaan', 'number': '120', 'unit': '0101'}",
            },
            {
                "id": "'bosa_u0101_dup'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649010 665010)'))",
                "theme": "'addresses'", "type": "'address'",
                "has_name": "TRUE",
                "misc": "{'postcode': '1180', 'street_fr': 'Avenue Winston Churchill', 'street_nl': 'Winston Churchilllaan', 'number': '120', 'unit': '0101'}",
            },
            {
                "id": "'bosa_u0201'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649010 665010)'))",
                "theme": "'addresses'", "type": "'address'",
                "has_name": "TRUE",
                "misc": "{'postcode': '1180', 'street_fr': 'Avenue Winston Churchill', 'street_nl': 'Winston Churchilllaan', 'number': '120', 'unit': '0201'}",
            },
            {
                "id": "'bosa_nl_kerk_a'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649020 665020)'))",
                "theme": "'addresses'", "type": "'address'",
                "has_name": "TRUE",
                "misc": "{'postcode': '3000', 'street_fr': NULL, 'street_nl': 'Kerkstraat', 'number': '10', 'unit': ''}",
            },
            {
                "id": "'bosa_nl_kerk_dup'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649020 665020)'))",
                "theme": "'addresses'", "type": "'address'",
                "has_name": "TRUE",
                "misc": "{'postcode': '3000', 'street_fr': NULL, 'street_nl': 'Kerkstraat', 'number': '10', 'unit': ''}",
            },
            {
                "id": "'bosa_nl_molen'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649020 665020)'))",
                "theme": "'addresses'", "type": "'address'",
                "has_name": "TRUE",
                "misc": "{'postcode': '3000', 'street_fr': NULL, 'street_nl': 'Molenstraat', 'number': '10', 'unit': ''}",
            },
        ]
        self.given_master_table("mock_dedup02_addrs", rows=addr_rows, resolutions=[9], include_siblings=False)
        proc.process_feature("mock_dedup02_addrs", "out_dedup02_addrs", "addresses", "address", ["*"], 0.0)
        self.assert_count("out_dedup02_addrs", 4)
        addr_res = self.db.execute(
            "SELECT id, misc.street_nl, misc.unit, siblings_ids FROM out_dedup02_addrs ORDER BY id ASC"
        ).fetchall()
        assert addr_res == [
            ("bosa_nl_kerk_a", "Kerkstraat", "", ["bosa_nl_kerk_dup"]),
            ("bosa_nl_molen", "Molenstraat", "", []),
            ("bosa_u0101_a", "Winston Churchilllaan", "0101", ["bosa_u0101_dup"]),
            ("bosa_u0201", "Winston Churchilllaan", "0201", []),
        ]

        # DE postcode IS NULL tolerance (distinct numbers survive, exact duplicate merges) + NL postcode canonicalization
        mc_addrs = [
            {"id": "'de_1a'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649030 665030)'))", "theme": "'addresses'", "type": "'address'", "has_name": "TRUE", "misc": "{'postcode': NULL, 'address_level': 'Aachen', 'street_fr': 'Hauptstraße', 'street_nl': 'Hauptstraße', 'street': 'Hauptstraße', 'number': '10', 'unit': ''}"},
            {"id": "'de_1b'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649030 665030)'))", "theme": "'addresses'", "type": "'address'", "has_name": "TRUE", "misc": "{'postcode': NULL, 'address_level': 'Aachen', 'street_fr': 'Hauptstraße', 'street_nl': 'Hauptstraße', 'street': 'Hauptstraße', 'number': '10', 'unit': ''}"},
            {"id": "'de_2'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649030 665030)'))", "theme": "'addresses'", "type": "'address'", "has_name": "TRUE", "misc": "{'postcode': NULL, 'address_level': 'Aachen', 'street_fr': 'Hauptstraße', 'street_nl': 'Hauptstraße', 'street': 'Hauptstraße', 'number': '12', 'unit': ''}"},
            {"id": "'nl_pc_a'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649040 665040)'))", "theme": "'addresses'", "type": "'address'", "has_name": "TRUE", "misc": "{'postcode': '6211AA', 'address_level': 'Maastricht', 'street_fr': 'Markt', 'street_nl': 'Markt', 'street': 'Markt', 'number': '5', 'unit': ''}"},
            {"id": "'nl_pc_b'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649040 665040)'))", "theme": "'addresses'", "type": "'address'", "has_name": "TRUE", "misc": "{'postcode': '6211 aa', 'address_level': 'Maastricht', 'street_fr': 'Markt', 'street_nl': 'Markt', 'street': 'Markt', 'number': '5', 'unit': ''}"},
        ]
        self.given_master_table("mock_dedup02_mc", rows=mc_addrs, resolutions=[9], include_siblings=False)
        proc.process_feature("mock_dedup02_mc", "out_dedup02_mc", "addresses", "address", ["6211AA", "6211 aa"], 0.0)
        mc_res = self.db.execute("SELECT id, siblings_ids FROM out_dedup02_mc ORDER BY id ASC").fetchall()
        assert mc_res == [("de_1a", ["de_1b"]), ("de_2", []), ("nl_pc_a", ["nl_pc_b"])]

        # Stage 00 contract 01_addresses_address.yaml: BE BRU split + 2-level, FR 1-level no-split, NL postcode canon, DE NULL postcode
        raw_addr_contract = {
            "id": "VARCHAR", "geometry": "GEOMETRY", "version": "INTEGER", "street": "VARCHAR",
            "number": "VARCHAR", "unit": "VARCHAR", "postcode": "VARCHAR", "country": "VARCHAR",
            "address_levels": "STRUCT(\"value\" VARCHAR)[]",
            "sources": "STRUCT(dataset VARCHAR, confidence DOUBLE)[]",
        }
        raw_addr_rows = [
            {"id": "'s0_be'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", "version": "1", "street": "'Rue Haute - Hoogstraat'", "number": "'1'", "unit": "NULL", "postcode": "'1000'", "country": "'BE'", "address_levels": "[{'value': 'BRU'}, {'value': 'Bruxelles'}]", "sources": "[{'dataset': 'BOSA', 'confidence': 1.0}]"},
            {"id": "'s0_fr'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", "version": "1", "street": "'Rue Jean - Jacques'", "number": "'2'", "unit": "NULL", "postcode": "'59000'", "country": "'FR'", "address_levels": "[{'value': 'Lille'}]", "sources": "[{'dataset': 'BAN', 'confidence': 1.0}]"},
            {"id": "'s0_nl'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", "version": "1", "street": "'Markt'", "number": "'3'", "unit": "'a'", "postcode": "'6211aa'", "country": "'NL'", "address_levels": "[{'value': 'Maastricht'}]", "sources": "[{'dataset': 'BAG', 'confidence': 1.0}]"},
            {"id": "'s0_de'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", "version": "1", "street": "'Hauptstraße'", "number": "'4'", "unit": "NULL", "postcode": "NULL", "country": "'DE'", "address_levels": "[{'value': 'NW'}, {'value': 'Aachen'}]", "sources": "[{'dataset': 'DE_OA', 'confidence': 1.0}]"},
        ]
        raw_pq = self.given_parquet("mock_raw_s0_addr", raw_addr_contract, raw_addr_rows, filename="raw_s0_addr.parquet")
        out_s0_pq = self.tmp_path / "addresses_address_s0.parquet"
        ssot = ParquetContractValidator._load_yaml()
        addr_contract: Dict[str, Any] = next(c for c in ssot["contracts"] if c.get("theme") == "addresses" and c.get("type") == "address")
        s0_proc = SemanticMappingProcessor(self.db, config=self.config)
        s0_proc.process_raw_download(raw_pq, out_s0_pq, addr_contract, schema_cfg=s0_proc.get_schemas_cfg()["addresses_address"])
        s0_res = self.db.execute(
            f"SELECT id, misc.street_fr, misc.street_nl, misc.postcode, misc.region, misc.address_level "
            f"FROM read_parquet('{out_s0_pq.as_posix()}') ORDER BY id ASC"
        ).fetchall()
        assert s0_res == [
            ("s0_be", "Rue Haute", "Hoogstraat", "1000", "BRU", "Bruxelles"),
            ("s0_de", "Hauptstraße", "Hauptstraße", None, "NW", "Aachen"),
            ("s0_fr", "Rue Jean - Jacques", "Rue Jean - Jacques", "59000", None, "Lille"),
            ("s0_nl", "Markt", "Markt", "6211 AA", None, "Maastricht"),
        ]
