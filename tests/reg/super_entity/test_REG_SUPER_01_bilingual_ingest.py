# tests/reg/super_entity/test_REG_SUPER_01_bilingual_ingest.py
# VERSION ID: 03

from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper01BilingualIngest(SuperEntitySuiteMixin, BaseGeoETLTest):
    """[REG-SUPER-01] & [REG-FLT-SEM-01] Validation of root has_name, bilingual FR/NL & sidewalk/crosswalk pruning."""

    def test_REG_SUPER_01_bilingual_ingest_and_bilevel_filter(self) -> None:
        raw_pq = self.given_parquet(
            "mock_raw_places",
            {
                "id": "VARCHAR", "geometry": "GEOMETRY", "version": "INTEGER",
                "names": "STRUCT(primary VARCHAR)",
                "taxonomy": "STRUCT(primary VARCHAR, hierarchy VARCHAR[], alternates VARCHAR[])",
                "basic_category": "VARCHAR", "operating_status": "VARCHAR",
                "addresses": "STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR)[]",
                "websites": "VARCHAR[]", "emails": "VARCHAR[]", "socials": "VARCHAR[]", "phones": "VARCHAR[]",
                "confidence": "DOUBLE",
            },
            rows=[{
                "id": "'poi_pharma'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", "version": "1",
                "names": "{'primary': 'Pharmacie du Parc - Parkapotheek'}",
                "taxonomy": "{'primary': 'pharmacy_and_drug_store', 'hierarchy': ['health'], 'alternates': []}",
                "basic_category": "'health_care_service'", "operating_status": "'open'",
                "addresses": "[{'freeform': '40 Rue de Stalle - Stallestraat', 'locality': 'Uccle', 'postcode': 'B-1180', 'region': 'BRU'}]",
                "confidence": "0.95",
            }],
            filename="raw_places.parquet",
        )
        mapped_pq = self.tmp_path / "mapped_places.parquet"
        places_contract = next(
            c for c in ParquetContractValidator._load_yaml()["contracts"]
            if c.get("theme") == "places" and c.get("type") == "place"
        )
        SemanticMappingProcessor(self.db, config=self.config).process_raw_download(raw_pq, mapped_pq, places_contract)

        row_map = self.db.execute(
            f"SELECT has_name, misc.name_fr, misc.name_nl, misc.street_fr, misc.street_nl "
            f"FROM read_parquet('{mapped_pq.as_posix()}')"
        ).fetchone()
        assert row_map == (True, "Pharmacie du Parc", "Parkapotheek", "40 Rue de Stalle", "Stallestraat")

        self.given_master_table(
            "mock_clipped_places",
            rows=[{
                "id": "'poi_pharma_1'", "entity_id": "'poi_pharma'", "h3_cell": "617700169958293503::BIGINT",
                "has_name": "TRUE", "theme": "'places'", "type": "'place'",
                "misc": "{'basic_category': 'health_care_service', 'category': 'pharmacy_and_drug_store', 'confidence': 0.95}",
            }],
            resolutions=[9],
            include_siblings=False,
        )
        flt_proc = SemanticFilteringProcessor(self.db, config=self.config)
        flt_proc.process_feature(
            "mock_clipped_places", "out_flt_places", "places", "place",
            categories_filter=["pharmacy_and_drug_store"], confidence_threshold=0.70,
        )
        self.assert_survives("out_flt_places", "poi_pharma_1")

        self.given_master_table(
            "mock_clipped_roads",
            rows=[
                {"id": "'fw_path'", "theme": "'transportation'", "type": "'segment'", "misc": "{'class': 'footway', 'subclass': NULL, 'confidence': 0.95}"},
                {"id": "'fw_sidewalk'", "theme": "'transportation'", "type": "'segment'", "misc": "{'class': 'footway', 'subclass': 'sidewalk', 'confidence': 0.95}"},
                {"id": "'fw_crosswalk'", "theme": "'transportation'", "type": "'segment'", "misc": "{'class': 'footway', 'subclass': 'crosswalk', 'confidence': 0.95}"},
            ],
            resolutions=[9],
            include_siblings=False,
        )
        flt_proc.process_feature(
            "mock_clipped_roads", "out_flt_roads", "transportation", "segment",
            categories_filter=["footway", "residential"], confidence_threshold=0.70,
        )
        self.assert_survives("out_flt_roads", "fw_path")
        self.assert_eliminated("out_flt_roads", "fw_sidewalk")
        self.assert_eliminated("out_flt_roads", "fw_crosswalk")