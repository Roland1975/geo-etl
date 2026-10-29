# tests/reg/ingest_and_divisions/mixin_divisions.py
# VERSION ID: 01

from pathlib import Path

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class DivisionStoreSuiteMixin(BaseGeoETLTest):
    """[REG-DL-01] & [GLOBAL-ARC-28] Shared fixtures for bilingual administrative division tests."""

    def populate_mock_divisions_and_areas(self, ingest_dir: Path) -> None:
        div_contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="divisions", feature_type="division"
        )
        area_contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="divisions", feature_type="division_area"
        )

        poly_be = "POLYGON((4.340 50.805, 4.340 50.820, 4.370 50.820, 4.370 50.805, 4.340 50.805))"
        poly_ixelles = "POLYGON((4.362 50.816, 4.362 50.819, 4.368 50.819, 4.368 50.816, 4.362 50.816))"
        poly_uccle = "POLYGON((4.345 50.809, 4.345 50.815, 4.360 50.815, 4.360 50.809, 4.345 50.809))"

        div_rows = [
            {
                "id": "'div_be'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.81)'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division'", "version": "1",
                "misc": "{'name': 'België / Belgique', 'name_fr': 'Belgique', 'name_nl': 'België', 'subtype': 'country', 'admin_level': 1, 'class': NULL, 'country': 'BE', 'region': NULL, 'parent_division_id': NULL, 'hierarchy': [{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}]}",
            },
            {
                "id": "'div_ixelles'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.365 50.817)'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division'", "version": "1",
                "misc": "{'name': 'Ixelles - Elsene', 'name_fr': 'Ixelles', 'name_nl': 'Elsene', 'subtype': 'localadmin', 'admin_level': 4, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': 'div_be', 'hierarchy': [{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_ixelles', 'subtype': 'localadmin', 'name': 'Ixelles'}]}",
            },
            {
                "id": "'div_uccle'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.81)'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division'", "version": "1",
                "misc": "{'name': 'Uccle - Ukkel', 'name_fr': 'Uccle', 'name_nl': 'Ukkel', 'subtype': 'localadmin', 'admin_level': 4, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': 'div_be', 'hierarchy': [{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_uccle', 'subtype': 'localadmin', 'name': 'Uccle'}]}",
            },
            {
                "id": "'div_churchill'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.352 50.812)'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division'", "version": "1",
                "misc": "{'name': 'Churchill', 'name_fr': 'Quartier Churchill', 'name_nl': 'Churchillwijk', 'subtype': 'neighborhood', 'admin_level': 10, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': NULL, 'hierarchy': NULL}",
            },
        ]
        area_rows = [
            {
                "id": "'area_be'",
                "geometry": f"ST_Multi(ST_GeomFromText('{poly_be}'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "misc": "{'division_id': 'div_be', 'name': 'België / Belgique', 'name_fr': 'Belgique', 'name_nl': 'België', 'subtype': 'country', 'admin_level': 1, 'class': 'land', 'country': 'BE', 'region': NULL, 'is_land': TRUE, 'is_territorial': TRUE}",
            },
            {
                "id": "'area_ixelles'",
                "geometry": f"ST_Multi(ST_GeomFromText('{poly_ixelles}'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "misc": "{'division_id': 'div_ixelles', 'name': 'Ixelles - Elsene', 'name_fr': 'Ixelles', 'name_nl': 'Elsene', 'subtype': 'localadmin', 'admin_level': 4, 'class': 'land', 'country': 'BE', 'region': 'BE-BRU', 'is_land': TRUE, 'is_territorial': TRUE}",
            },
            {
                "id": "'area_uccle'",
                "geometry": f"ST_Multi(ST_GeomFromText('{poly_uccle}'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "misc": "{'division_id': 'div_uccle', 'name': 'Uccle - Ukkel', 'name_fr': 'Uccle', 'name_nl': 'Ukkel', 'subtype': 'localadmin', 'admin_level': 4, 'class': 'land', 'country': 'BE', 'region': 'BE-BRU', 'is_land': TRUE, 'is_territorial': TRUE}",
            },
        ]

        self.given_table("mock_divs", div_contract, div_rows)
        self.given_table("mock_areas", area_contract, area_rows)
        self.db.execute(f"COPY mock_divs TO '{(ingest_dir / 'divisions_division.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_areas TO '{(ingest_dir / 'divisions_division_area.parquet').as_posix()}' (FORMAT PARQUET)")