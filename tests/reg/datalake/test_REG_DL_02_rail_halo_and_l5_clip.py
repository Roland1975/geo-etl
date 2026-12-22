# tests/reg/datalake/test_REG_DL_02_rail_halo_and_l5_clip.py

from executors.exec_overture_build_division_store import (
    run as run_overture_build_division_store,
)
from tests.base_test import BaseGeoETLTest


class TestRegDl02RailHaloAndL5Clip(BaseGeoETLTest):
    """[REG-DL-02] Validates L5 point buffer BBOX clipping and upper-level ancestor integrity in OVERTURE Stage 30."""

    def test_REG_DL_02_rail_halo_preservation_and_l5_bbox_clip(self) -> None:
        self.config["global.export_parquet"] = True
        self.config["global.toi"] = [4.340, 50.808, 4.375, 50.818]
        ov_dir = self.tmp_path / "data/in/overture/2026-10-21.0/test_halo"
        ov_dir.mkdir(parents=True, exist_ok=True)
        self.config["global.overture_base_dir"] = (self.tmp_path / "data/in/overture").as_posix()

        bbox_poly = "POLYGON((4.340 50.808, 4.340 50.818, 4.375 50.818, 4.375 50.808, 4.340 50.808))"
        hier_str = (
            "[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, "
            "{'division_id': 'div_bru', 'subtype': 'region', 'name': 'Bruxelles-Capitale'}, "
            "{'division_id': 'div_uccle', 'subtype': 'locality', 'name': 'Uccle'}, "
            "{'division_id': 'div_border_l5', 'subtype': 'neighborhood', 'name': 'Border L5'}]"
        )
        node_poly_wkt = "POLYGON((4.355 50.812, 4.355 50.8135, 4.357 50.8135, 4.357 50.812, 4.355 50.812))"
        hier_poly_str = (
            "[{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, "
            "{'division_id': 'div_bru', 'subtype': 'region', 'name': 'Bruxelles-Capitale'}, "
            "{'division_id': 'div_uccle', 'subtype': 'locality', 'name': 'Uccle'}, "
            "{'division_id': 'div_node_poly_l5', 'subtype': 'neighborhood', 'name': 'Node Poly L5'}]"
        )
        ov_div_c = {
            "id": "VARCHAR", "subtype": "VARCHAR", "country": "VARCHAR", "region": "VARCHAR",
            "class": "VARCHAR", "admin_level": "INTEGER", "parent_division_id": "VARCHAR",
            "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))",
            "hierarchies": "STRUCT(division_id VARCHAR, subtype VARCHAR, name VARCHAR)[][]",
            "local_type": "MAP(VARCHAR, VARCHAR)", "geometry": "GEOMETRY('OGC:CRS84')",
        }
        ov_area_c = {
            "id": "VARCHAR", "division_id": "VARCHAR", "subtype": "VARCHAR", "admin_level": "INTEGER",
            "country": "VARCHAR", "region": "VARCHAR", "class": "VARCHAR", "is_land": "BOOLEAN",
            "is_territorial": "BOOLEAN", "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))",
            "geometry": "GEOMETRY('OGC:CRS84')",
        }
        self.given_table("mock_ov_dl02_divs", ov_div_c, [
            {"id": "'div_border_l5'", "subtype": "'neighborhood'", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'", "admin_level": "10", "parent_division_id": "'div_uccle'", "names": "{'primary': 'Border L5', 'common': MAP {'fr': 'Border L5'}}", "hierarchies": f"[{hier_str}]", "local_type": "MAP {'fr': 'quartier'}", "geometry": "ST_GeomFromText('POINT(4.3401 50.8081)')::GEOMETRY('OGC:CRS84')"},
            {"id": "'div_node_poly_l5'", "subtype": "'neighborhood'", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'", "admin_level": "10", "parent_division_id": "'div_uccle'", "names": "{'primary': 'Node Poly L5', 'common': MAP {'fr': 'Node Poly L5'}}", "hierarchies": f"[{hier_poly_str}]", "local_type": "MAP {'fr': 'quartier'}", "geometry": f"ST_GeomFromText('{node_poly_wkt}')::GEOMETRY('OGC:CRS84')"},
        ])
        self.given_table("mock_ov_dl02_areas", ov_area_c, [
            {"id": "'a_be'", "division_id": "'div_be'", "subtype": "'country'", "admin_level": "2", "country": "'BE'", "region": "NULL", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": "{'primary': 'Belgique', 'common': MAP {'fr': 'Belgique', 'nl': 'België'}}", "geometry": f"ST_GeomFromText('{bbox_poly}')::GEOMETRY('OGC:CRS84')"},
            {"id": "'a_bru'", "division_id": "'div_bru'", "subtype": "'region'", "admin_level": "4", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": "{'primary': 'Bruxelles', 'common': MAP {'fr': 'Bruxelles', 'nl': 'Brussel'}}", "geometry": f"ST_GeomFromText('{bbox_poly}')::GEOMETRY('OGC:CRS84')"},
            {"id": "'a_bru_adm'", "division_id": "'div_bru_adm'", "subtype": "'localadmin'", "admin_level": "6", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": "{'primary': 'Bruxelles-Capitale', 'common': MAP {'fr': 'Bruxelles-Capitale', 'nl': 'Brussel-Hoofdstad'}}", "geometry": f"ST_GeomFromText('{bbox_poly}')::GEOMETRY('OGC:CRS84')"},
            {"id": "'a_uccle'", "division_id": "'div_uccle'", "subtype": "'locality'", "admin_level": "8", "country": "'BE'", "region": "'BE-BRU'", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": "{'primary': 'Uccle', 'common': MAP {'fr': 'Uccle', 'nl': 'Ukkel'}}", "geometry": f"ST_GeomFromText('{bbox_poly}')::GEOMETRY('OGC:CRS84')"},
        ])
        self.db.execute(f"COPY mock_ov_dl02_divs TO '{(ov_dir / 'raw_divisions_division_test_halo.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_ov_dl02_areas TO '{(ov_dir / 'raw_divisions_division_area_test_halo.parquet').as_posix()}' (FORMAT PARQUET)")
        ov_cfg = dict(self.config, **{"overture_fetch_raw.candidate_release": "2026-10-21.0", "overture_fetch_raw.candidate_dataset": "test_halo", "global.toi_test_halo": [4.340, 50.808, 4.375, 50.818]})
        ov_run = self.tmp_path / "data/runs/OVERTURE_DL02_TEST"
        run_overture_build_division_store(ov_cfg, ov_run, "overture_build_division_store", {})
        assert not (ov_dir / "derived").exists()
        bridge_pq = ov_run / "derived" / "divisions" / "division_h3_res9_bridge.parquet"
        orphan_l5_cells = self.db.execute(
            f"SELECT COUNT(*) FROM ("
            f"SELECT h3_cell, BOOL_OR(hierarchy_level < 5) AS has_upper "
            f"FROM read_parquet('{bridge_pq.as_posix()}') GROUP BY 1"
            f") WHERE NOT has_upper"
        ).fetchone()
        assert orphan_l5_cells == (0,)
        node_poly_cells = self.db.execute(
            f"SELECT COUNT(*) FROM read_parquet('{bridge_pq.as_posix()}') WHERE division_id = 'div_node_poly_l5'"
        ).fetchone()
        assert node_poly_cells is not None and 1 <= int(node_poly_cells[0]) <= 4
