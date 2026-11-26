# tests/reg/filtering/test_REG_FLT_DEDUP_02_semantic_keys.py

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegFltDedup02SemanticKeys(BaseGeoETLTest):
    """
    [REG-FLT-DEDUP-02] Validates semantic-key H3 Res 15 anti-stacking deduplication in Stage 12:
    1) Co-located POIs sharing (basic_category, category) merge despite distinct confidence/name/street.
    2) Co-located BOSA addresses with distinct misc.unit ('0101' vs '0201') are preserved while exact duplicates merge.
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
