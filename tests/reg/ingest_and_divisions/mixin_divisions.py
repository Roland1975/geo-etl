# tests/reg/ingest_and_divisions/mixin_divisions.py

from pathlib import Path
from typing import Dict, Tuple

from core.parquet_contracts import ParquetContractValidator
from executors.exec_overture_build_division_store import (
    run as run_overture_build_division_store,
)
from tests.base_test import BaseGeoETLTest


class DivisionStoreSuiteMixin(BaseGeoETLTest):
    """[REG-DL-01] & [GLOBAL-ARC-28] Shared fixtures for OVERTURE Stage 30 -> ISO Stage 10/18 division tests."""

    def populate_overture_raw_divisions(self, ov_ds_dir: Path, ds_name: str) -> Tuple[Path, Path]:
        ov_ds_dir.mkdir(parents=True, exist_ok=True)
        div_contract = {
            "id": "VARCHAR", "subtype": "VARCHAR", "country": "VARCHAR", "region": "VARCHAR",
            "class": "VARCHAR", "admin_level": "INTEGER", "parent_division_id": "VARCHAR",
            "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))",
            "hierarchies": "STRUCT(division_id VARCHAR, subtype VARCHAR, name VARCHAR)[][]",
            "local_type": "MAP(VARCHAR, VARCHAR)",
            "geometry": "GEOMETRY('OGC:CRS84')",
        }
        area_contract = {
            "id": "VARCHAR", "division_id": "VARCHAR", "subtype": "VARCHAR", "admin_level": "INTEGER",
            "country": "VARCHAR", "region": "VARCHAR", "class": "VARCHAR", "is_land": "BOOLEAN",
            "is_territorial": "BOOLEAN", "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))",
            "geometry": "GEOMETRY('OGC:CRS84')",
        }
        poly_be = "POLYGON((4.340 50.805, 4.340 50.820, 4.370 50.820, 4.370 50.805, 4.340 50.805))"
        poly_uccle = "POLYGON((4.345 50.809, 4.345 50.816, 4.365 50.816, 4.365 50.809, 4.345 50.809))"
        poly_ch = "POLYGON((4.348 50.810, 4.348 50.815, 4.362 50.815, 4.362 50.810, 4.348 50.810))"
        poly_far = "POLYGON((6.000 50.600, 6.000 50.650, 6.080 50.650, 6.080 50.600, 6.000 50.600))"

        div_rows = [
            {
                "id": "'div_be'", "subtype": "'country'", "country": "'BE'", "region": "NULL", "class": "'land'",
                "admin_level": "1", "parent_division_id": "NULL",
                "names": "{'primary': 'België / Belgique', 'common': MAP {'fr': 'Belgique', 'nl': 'België', 'de': 'Belgien', 'lb': 'Belsch'}}",
                "hierarchies": "[[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}]]",
                "local_type": "MAP {'fr': 'pays'}",
                "geometry": "ST_GeomFromText('POINT(4.355 50.812)')::GEOMETRY('OGC:CRS84')",
            },
            {
                "id": "'div_bru'", "subtype": "'region'", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'",
                "admin_level": "2", "parent_division_id": "'div_be'",
                "names": "{'primary': 'Bruxelles-Capitale', 'common': MAP {'fr': 'Bruxelles-Capitale', 'nl': 'Brussel-Hoofdstad', 'de': 'Brüssel-Hauptstadt', 'lb': 'Bréissel'}}",
                "hierarchies": "[[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_bru', 'subtype': 'region', 'name': 'Bruxelles-Capitale'}]]",
                "local_type": "MAP {'fr': 'région'}",
                "geometry": "ST_GeomFromText('POINT(4.355 50.812)')::GEOMETRY('OGC:CRS84')",
            },
            {
                "id": "'div_uccle'", "subtype": "'locality'", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'",
                "admin_level": "4", "parent_division_id": "'div_bru'",
                "names": "{'primary': 'Uccle - Ukkel', 'common': MAP {'fr': 'Uccle', 'nl': 'Ukkel', 'de': 'Ukkel', 'lb': 'Uccle'}}",
                "hierarchies": "[[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_bru', 'subtype': 'region', 'name': 'Bruxelles-Capitale'}, {'division_id': 'div_uccle', 'subtype': 'locality', 'name': 'Uccle'}]]",
                "local_type": "MAP {'fr': 'commune'}",
                "geometry": "ST_GeomFromText('POINT(4.355 50.812)')::GEOMETRY('OGC:CRS84')",
            },
            {
                "id": "'div_churchill'", "subtype": "'neighborhood'", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'",
                "admin_level": "10", "parent_division_id": "'div_uccle'",
                "names": "{'primary': 'Churchill', 'common': MAP {'fr': 'Quartier Churchill', 'nl': 'Churchillwijk', 'de': 'Churchillviertel', 'lb': 'Churchill'}}",
                "hierarchies": "[[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_bru', 'subtype': 'region', 'name': 'Bruxelles-Capitale'}, {'division_id': 'div_uccle', 'subtype': 'locality', 'name': 'Uccle'}, {'division_id': 'div_churchill', 'subtype': 'neighborhood', 'name': 'Churchill'}]]",
                "local_type": "MAP {'fr': 'quartier'}",
                "geometry": "ST_GeomFromText('POINT(4.355 50.812)')::GEOMETRY('OGC:CRS84')",
            },
            {
                "id": "'div_eupen'", "subtype": "'locality'", "country": "'BE'", "region": "'BE-WAL'", "class": "'land'",
                "admin_level": "4", "parent_division_id": "'div_be'",
                "names": "{'primary': 'Eupen', 'common': MAP {'fr': 'Eupen', 'nl': 'Eupen', 'de': 'Eupen', 'lb': 'Eupen'}}",
                "hierarchies": "[[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_eupen', 'subtype': 'locality', 'name': 'Eupen'}]]",
                "local_type": "MAP {'de': 'Gemeinde'}",
                "geometry": "ST_GeomFromText('POINT(6.035 50.625)')::GEOMETRY('OGC:CRS84')",
            },
        ]
        area_rows = [
            {"id": "'a_be'", "division_id": "'div_be'", "subtype": "'country'", "admin_level": "1", "country": "'BE'", "region": "NULL", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": "{'primary': 'België / Belgique', 'common': MAP {'fr': 'Belgique', 'nl': 'België', 'de': 'Belgien', 'lb': 'Belsch'}}", "geometry": f"ST_GeomFromText('{poly_be}')::GEOMETRY('OGC:CRS84')"},
            {"id": "'a_bru'", "division_id": "'div_bru'", "subtype": "'region'", "admin_level": "2", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": "{'primary': 'Bruxelles-Capitale', 'common': MAP {'fr': 'Bruxelles-Capitale', 'nl': 'Brussel-Hoofdstad', 'de': 'Brüssel-Hauptstadt', 'lb': 'Bréissel'}}", "geometry": f"ST_GeomFromText('{poly_be}')::GEOMETRY('OGC:CRS84')"},
            {"id": "'a_uccle'", "division_id": "'div_uccle'", "subtype": "'locality'", "admin_level": "4", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": "{'primary': 'Uccle - Ukkel', 'common': MAP {'fr': 'Uccle', 'nl': 'Ukkel', 'de': 'Ukkel', 'lb': 'Uccle'}}", "geometry": f"ST_GeomFromText('{poly_uccle}')::GEOMETRY('OGC:CRS84')"},
            {"id": "'a_ch'", "division_id": "'div_churchill'", "subtype": "'neighborhood'", "admin_level": "10", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": "{'primary': 'Churchill', 'common': MAP {'fr': 'Quartier Churchill', 'nl': 'Churchillwijk', 'de': 'Churchillviertel', 'lb': 'Churchill'}}", "geometry": f"ST_GeomFromText('{poly_ch}')::GEOMETRY('OGC:CRS84')"},
            {"id": "'a_eupen'", "division_id": "'div_eupen'", "subtype": "'locality'", "admin_level": "4", "country": "'BE'", "region": "'BE-WAL'", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": "{'primary': 'Eupen', 'common': MAP {'fr': 'Eupen', 'nl': 'Eupen', 'de': 'Eupen', 'lb': 'Eupen'}}", "geometry": f"ST_GeomFromText('{poly_far}')::GEOMETRY('OGC:CRS84')"},
        ]
        self.given_table("mock_ov_divs", div_contract, div_rows)
        self.given_table("mock_ov_areas", area_contract, area_rows)
        div_pq = ov_ds_dir / f"raw_divisions_division_{ds_name}.parquet"
        area_pq = ov_ds_dir / f"raw_divisions_division_area_{ds_name}.parquet"
        self.db.execute(f"COPY mock_ov_divs TO '{div_pq.as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_ov_areas TO '{area_pq.as_posix()}' (FORMAT PARQUET)")
        return div_pq, area_pq

    def build_stage30_derived_divisions(self, ov_root: Path, rel: str, ds_name: str) -> Tuple[Path, Dict[str, object]]:
        ov_ds_dir = ov_root / rel / ds_name
        self.populate_overture_raw_divisions(ov_ds_dir, ds_name)
        cfg = dict(self.config)
        cfg.update({
            "global.export_parquet": True,
            "global.metric_crs": "EPSG:3035",
            "global.overture_base_dir": ov_root.as_posix(),
            "overture_fetch_raw.candidate_release": rel,
            "overture_fetch_raw.candidate_dataset": ds_name,
            "ingest_overture_transit.overture_release": rel,
            "ingest_overture_transit.overture_source_dataset": ds_name,
        })
        ov_run = self.tmp_path / "data" / "runs" / "OVERTURE_STAGE30_DIV_TEST"
        run_overture_build_division_store(cfg, ov_run, "overture_build_division_store", {})
        derived_dir = ov_ds_dir / "derived" / "divisions"
        assert ParquetContractValidator.validate_file(
            self.db, derived_dir / "division_h3_res9_bridge.parquet",
            ParquetContractValidator.get_overture_division_bridge_contract(), require_misc=False,
        )
        return derived_dir, cfg
