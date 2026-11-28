# tests/reg/datalake/test_REG_DL_02_rail_halo_and_l5_clip.py

from typing import Any, Dict

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_overture_build_division_store import (
    run as run_overture_build_division_store,
)
from tests.base_test import BaseGeoETLTest


class TestRegDl02RailHaloAndL5Clip(BaseGeoETLTest):
    """
    [REG-DL-02] Validates BBOX-halo standard_gauge rail preservation across Stages 00 and 10,
    hierarchy ancestor counting in PROBE_DIV_PARENTS_OUTSIDE_TOI, and L5 point buffer BBOX clipping in OVERTURE Stage 30.
    """

    def test_REG_DL_02_rail_halo_preservation_and_l5_bbox_clip(self) -> None:
        self.config["global.export_parquet"] = True
        self.config["global.toi"] = [4.340, 50.808, 4.375, 50.818]
        ssot = ParquetContractValidator._load_yaml()
        proc_00 = SemanticMappingProcessor(self.db, config=self.config)
        cfg_rows = proc_00.get_schemas_cfg()

        ov_dir = self.tmp_path / "data/in/overture/2026-10-21.0/test_halo"
        ov_dir.mkdir(parents=True, exist_ok=True)
        self.config["global.overture_base_dir"] = (self.tmp_path / "data/in/overture").as_posix()
        self.config["ingest_overture_transit.overture_release"] = "2026-10-21.0"
        self.config["ingest_overture_transit.overture_source_dataset"] = "test_halo"

        seg_pq = ov_dir / "raw_transportation_segment_test_halo.parquet"
        self.given_table(
            "mock_halo_seg_rail",
            {
                "id": "VARCHAR", "geometry": "GEOMETRY", "version": "INTEGER",
                "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR", "service": "VARCHAR",
            },
            [
                {
                    "id": "'rail_halo_26'",
                    "geometry": "ST_GeomFromText('LINESTRING(4.335 50.810, 4.345 50.804)')",
                    "version": "1",
                    "names": "{'primary': 'Ligne 26 Halo SNCB'}",
                    "subtype": "'rail'", "class": "'standard_gauge'", "service": "NULL",
                },
                {
                    "id": "'rail_far_out'",
                    "geometry": "ST_GeomFromText('LINESTRING(3.800 50.400, 3.850 50.410)')",
                    "version": "1",
                    "names": "{'primary': 'Far Rail'}",
                    "subtype": "'rail'", "class": "'standard_gauge'", "service": "NULL",
                },
            ],
        )
        self.db.execute(f"COPY mock_halo_seg_rail TO '{seg_pq.as_posix()}' (FORMAT PARQUET)")

        tr_base_dir = self.tmp_path / "data/baselines/transit"
        tr_base_dir.mkdir(parents=True, exist_ok=True)
        tr_raw_pq = tr_base_dir / "transit_route_baseline.parquet"
        tr_contract: Dict[str, Any] = next(
            c for c in ssot["contracts"] if c.get("theme") == "transit" and c.get("type") == "route"
        )
        self.given_table(
            "mock_halo_tr_base",
            {
                "id": "VARCHAR", "geometry": "GEOMETRY", "theme": "VARCHAR", "type": "VARCHAR", "version": "INTEGER",
                "misc": "STRUCT(operator VARCHAR, route_short_name VARCHAR, route_long_name VARCHAR, route_type VARCHAR)",
            },
            [{
                "id": "'SNCB_chord_halo'",
                "geometry": "ST_GeomFromText('LINESTRING(4.30 50.75, 4.40 50.85)')",
                "theme": "'transit'", "type": "'route'", "version": "1",
                "misc": "{'operator': 'SNCB', 'route_short_name': 'S1', 'route_long_name': 'Chord', 'route_type': '2'}",
            }],
        )
        self.db.execute(f"COPY mock_halo_tr_base TO '{tr_raw_pq.as_posix()}' (FORMAT PARQUET)")

        out_tr_pq = self.tmp_path / "transit_route.parquet"
        assert proc_00.process_raw_download(tr_raw_pq, out_tr_pq, tr_contract, schema_cfg=cfg_rows["transit_route"]) == 1

        proc_10 = SpatialIndexingProcessor(self.db, config=self.config)
        proc_10.process_feature(f"read_parquet('{out_tr_pq.as_posix()}')", "idx_tr_halo", "transit", "route")
        idx_row = self.db.execute("SELECT id, len(h3_res9) > 0 FROM idx_tr_halo").fetchone()
        assert idx_row == ("SNCB_rail_halo_26", True)

        run_dir = self.tmp_path / "data/runs/ISO_DL02_TEST"
        ingest_dir = get_stage_run_dir(self.config, run_dir, "ingest_overture_transit")
        ingest_dir.mkdir(parents=True, exist_ok=True)
        div_contract = ParquetContractValidator._get_contract("exec_ingest_overture_transit", theme="divisions", feature_type="division")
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
        self.given_table(
            "mock_dl02_divs",
            div_contract,
            [{
                "id": "'div_border_l5'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.3401 50.8081)'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division'", "version": "1",
                "misc": f"{{'name': 'Border L5', 'name_fr': 'Border L5', 'name_nl': 'Border L5', 'subtype': 'neighborhood', 'admin_level': 10, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': 'div_uccle', 'hierarchy': {hier_str}}}",
            }],
        )
        div_pq = ingest_dir / "divisions_division.parquet"
        self.db.execute(f"COPY mock_dl02_divs TO '{div_pq.as_posix()}' (FORMAT PARQUET)")
        _, rep_00 = proc_00.generate_ingest_audit_report(ingest_dir, [div_pq, out_tr_pq], cfg_rows)
        assert "0 outside nodes, 3 hierarchy ancestors preserved" in rep_00.read_text(encoding="utf-8")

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
        bridge_pq = ov_dir / "derived" / "divisions" / "division_h3_res9_bridge.parquet"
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
