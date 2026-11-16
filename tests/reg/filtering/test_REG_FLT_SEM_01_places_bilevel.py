# tests/reg/filtering/test_REG_FLT_SEM_01_places_bilevel.py
# VERSION ID: 02

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegFltSem01PlacesBilevel(BaseGeoETLTest):
    """[REG-FLT-SEM-01] Bi-level Semantic Filter on places_place (misc.basic_category / misc.category)."""

    def test_REG_FLT_SEM_01_semantic(self) -> None:
        rows = [
            {
                "id": "'valid'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'basic_category': 'restaurant', 'category': 'italian_restaurant', 'confidence': 0.9}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'bad'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'basic_category': 'automotive_repair', 'category': 'car_repair', 'confidence': 0.9}",
                "h3_res8": "[123]::BIGINT[]",
            },
        ]
        self.given_master_table("mock_sem", rows=rows, resolutions=[8], include_siblings=False)

        proc = SemanticFilteringProcessor(self.db, config=self.config)
        proc.process_feature(
            "mock_sem", "out_sem", "places", "place", categories_filter=["restaurant"], confidence_threshold=0.0
        )

        self.assert_survives("out_sem", "valid")
        self.assert_eliminated("out_sem", "bad")

        preserved_micro = self.db.execute("SELECT misc.category FROM out_sem WHERE id = 'valid'").fetchone()
        assert preserved_micro == ("italian_restaurant",)

        out_pq = self.tmp_path / "places_place.parquet"
        self.db.execute(f"COPY out_sem TO '{out_pq.as_posix()}' (FORMAT PARQUET)")
        mat_pq, rep_txt = proc.generate_filter_2d_audit_report(self.tmp_path, [out_pq])
        assert mat_pq.exists() and "italian_restaurant" in rep_txt.read_text(encoding="utf-8")
