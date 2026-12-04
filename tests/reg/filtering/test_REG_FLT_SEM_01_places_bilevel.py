# tests/reg/filtering/test_REG_FLT_SEM_01_places_bilevel.py

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegFltSem01PlacesBilevel(BaseGeoETLTest):
    """[REG-FLT-SEM-01], [REG-PLC-QUAL-01], [GLOBAL-ARC-12], [GLOBAL-ARC-15] & [GLOBAL-ARC-20] Bi-level Semantic Filter, BinderException WHERE 1=0 & Brand Rescue."""

    def test_REG_FLT_SEM_01_semantic(self) -> None:
        rows = [
            {
                "id": "'valid'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Trattoria Roma', 'basic_category': 'restaurant', 'category': 'italian_restaurant', 'confidence': 0.9}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'bad'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649010 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Auto Repair', 'basic_category': 'automotive_repair', 'category': 'car_repair', 'confidence': 0.9}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'rescued_brand'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649020 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Proxy Delhaize Churchill', 'basic_category': NULL, 'category': NULL, 'confidence': 0.92}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'anon_null_cat'",
                "has_name": "FALSE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649030 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': NULL, 'basic_category': NULL, 'category': NULL, 'confidence': 0.95}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'rescued_med_055'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649040 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Cabinet Kiné Uccle', 'basic_category': 'physical_medicine_and_rehabilitation', 'category': 'physical_therapy', 'confidence': 0.55}",
                "h3_res8": "[123]::BIGINT[]",
            },
            {
                "id": "'low_conf_retail_055'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649050 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Bistro LowConf', 'basic_category': 'restaurant', 'category': 'italian_restaurant', 'confidence': 0.55}",
                "h3_res8": "[123]::BIGINT[]",
            },
        ]
        self.given_master_table("mock_sem", rows=rows, resolutions=[8], include_siblings=False)

        proc = SemanticFilteringProcessor(self.db, config=self.config)
        proc.process_feature("mock_sem", "out_sem", "places", "place")

        self.assert_survives("out_sem", "valid")
        self.assert_eliminated("out_sem", "bad")
        self.assert_survives("out_sem", "rescued_brand")
        self.assert_eliminated("out_sem", "anon_null_cat")
        self.assert_survives("out_sem", "rescued_med_055")
        self.assert_eliminated("out_sem", "low_conf_retail_055")

        preserved_micro = self.db.execute("SELECT misc.category FROM out_sem WHERE id = 'valid'").fetchone()
        assert preserved_micro == ("italian_restaurant",)
        rescued_cats = self.db.execute(
            "SELECT misc.basic_category, misc.category FROM out_sem WHERE id = 'rescued_brand'"
        ).fetchone()
        assert rescued_cats == ("food_and_beverage_store", "grocery_store")

        out_pq = self.tmp_path / "places_place.parquet"
        self.db.execute(f"COPY out_sem TO '{out_pq.as_posix()}' (FORMAT PARQUET)")
        mat_pq, rep_txt = proc.generate_filter_2d_audit_report(self.tmp_path, [out_pq])
        rep_content = rep_txt.read_text(encoding="utf-8")
        assert mat_pq.exists() and (self.tmp_path / "reports" / "audit_filter_low_conf_and_brands_rescue.parquet").exists()
        assert "italian_restaurant" in rep_content
        assert "AUDIT_LOW_CONFIDENCE_RESCUE_050_070" in rep_content
        assert "AUDIT_NULL_CATEGORY_NAMED_RESCUE" in rep_content
        assert "PROBE_BRANDS_SURVIVAL_STAGE12" in rep_content

        # [GLOBAL-ARC-15] Altered misc struct lacking basic_category/category must trigger BinderException -> WHERE 1=0 (0 crash, 0 rows, valid schema)
        altered_rows = [
            {
                "id": "'corrupted_misc_1'",
                "has_name": "TRUE",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649060 665000)'))",
                "theme": "'places'", "type": "'place'", "version": "1",
                "misc": "{'name': 'Corrupted POI', 'confidence': 0.95}",
                "h3_res8": "[123]::BIGINT[]",
            }
        ]
        self.given_master_table("mock_sem_altered", rows=altered_rows, resolutions=[8], include_siblings=False)
        proc.process_feature("mock_sem_altered", "out_sem_altered", "places", "place")
        self.assert_count("out_sem_altered", 0)
        alt_cols = {r[0] for r in self.db.execute("DESCRIBE out_sem_altered").fetchall()}
        assert {"id", "geometry", "theme", "type", "misc", "siblings_ids"}.issubset(alt_cols)
