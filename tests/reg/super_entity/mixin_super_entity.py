# tests/reg/super_entity/mixin_super_entity.py
# VERSION ID: 04

from pathlib import Path
from typing import Dict, Tuple
import h3

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest


class SuperEntitySuiteMixin(BaseGeoETLTest):
    """[REG-SUPER-01] & [GLOBAL-ARC-28] Shared fixtures for SuperEntity & SuperPOI consolidation tests."""

    def setup_super_entity_run_inputs(self) -> Tuple[Path, Dict[str, Path]]:
        self.config["global.export_parquet"] = True
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        raw_c10 = lat_fn(50.812, 4.355, 10)
        c10 = raw_c10 if isinstance(raw_c10, int) else int(raw_c10, 16)
        raw_c9 = parent_fn(hex(c10)[2:], 9)
        c9 = raw_c9 if isinstance(raw_c9, int) else int(raw_c9, 16)
        raw_c8 = parent_fn(hex(c10)[2:], 8)
        c8 = raw_c8 if isinstance(raw_c8, int) else int(raw_c8, 16)
        c10_extra = c10 + 1

        run_dir = self.tmp_path / "data" / "runs" / "ISO_SUPER_TEST"
        stage_dirs: Dict[str, Path] = {}
        for stg in ("filter_entity_store", "build_division_store", "topology_face_to_face"):
            s_dir = get_stage_run_dir(self.config, run_dir, stg)
            s_dir.mkdir(parents=True, exist_ok=True)
            stage_dirs[stg] = s_dir

        h3_base = {"h3_cell": f"{c9}::BIGINT", "h3_res8": f"[{c8}]::BIGINT[]", "h3_res9": f"[{c9}]::BIGINT[]", "h3_res10": f"[{c10}]::BIGINT[]"}
        h3_multi = {"h3_cell": f"{c9}::BIGINT", "h3_res8": f"[{c8}]::BIGINT[]", "h3_res9": f"[{c9}]::BIGINT[]", "h3_res10": f"[{c10}, {c10_extra}]::BIGINT[]"}

        self.given_master_table(
            "flt_bld",
            rows=[
                {"id": "'bld_comm_1'", "entity_id": "'bld_comm'", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((649000 665000, 649000 665020, 649020 665020, 649020 665000, 649000 665000))'))::GEOMETRY('EPSG:3812')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': '', 'class': ''}", **h3_multi},
                {"id": "'bld_edu_1'", "entity_id": "'bld_edu'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((649100 665100, 649100 665130, 649130 665130, 649130 665100, 649100 665100))'))::GEOMETRY('EPSG:3812')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': 'Collège Saint-Pierre', 'subtype': 'education', 'class': 'school'}", **h3_multi},
            ],
            resolutions=[8, 9, 10], include_siblings=True,
        )
        self.given_master_table(
            "flt_lu",
            rows=[{"id": "'lu_park_1'", "entity_id": "'lu_park'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((649200 665200, 649200 665250, 649250 665250, 649250 665200, 649200 665200))'))::GEOMETRY('EPSG:3812')", "theme": "'base'", "type": "'land_use'", "misc": "{'name': 'Parc de Wolvendael - Wolvendaelpark', 'subtype': 'park', 'class': 'park'}", **h3_multi}],
            resolutions=[8, 9, 10], include_siblings=True,
        )
        self.given_master_table(
            "flt_addr",
            rows=[
                {"id": "'addr_1'", "entity_id": "'addr_1'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649024 665010)'))::GEOMETRY('EPSG:3812')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue de Stalle - Stallestraat', 'number': '40', 'unit': '', 'postcode': '1180'}", **h3_base},
                {"id": "'addr_prox3'", "entity_id": "'addr_prox3'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649132 665115)'))::GEOMETRY('EPSG:3812')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Avenue Albert', 'number': '12', 'unit': '', 'postcode': '1180'}", **h3_base},
                {"id": "'addr_orphan'", "entity_id": "'addr_orphan'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649900 665900)'))::GEOMETRY('EPSG:3812')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue Lointaine', 'number': '99', 'unit': '', 'postcode': '1180'}", **h3_base},
            ],
            resolutions=[8, 9, 10], include_siblings=True,
        )
        self.given_master_table(
            "flt_poi",
            rows=[
                {"id": "'poi_pharma_1'", "entity_id": "'poi_pharma'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649025 665010)'))::GEOMETRY('EPSG:3812')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Pharmacie de Stalle', 'basic_category': 'pharmacy', 'category': 'pharmacy_and_drug_store', 'street': 'Stallestraat 40', 'postcode': 'B-1180'}", **h3_base},
                {"id": "'poi_school_1'", "entity_id": "'poi_school'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649110 665110)'))::GEOMETRY('EPSG:3812')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Collège Saint-Pierre - Sint-Pieterscollege', 'basic_category': 'school', 'category': 'high_school', 'street': '', 'postcode': '1180'}", **h3_base},
                {"id": "'poi_park_1'", "entity_id": "'poi_park'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649210 665210)'))::GEOMETRY('EPSG:3812')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Parc de Wolvendael', 'basic_category': 'park', 'category': 'nature_reserve', 'street': '', 'postcode': '1180'}", **h3_base},
            ],
            resolutions=[8, 9, 10], include_siblings=True,
        )
        self.given_master_table(
            "flt_road",
            rows=[{"id": "'seg_stalle_1'", "entity_id": "'seg_stalle'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649030 665000, 649030 665030)'))::GEOMETRY('EPSG:3812')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Rue de Stalle - Stallestraat', 'name_fr': 'Rue de Stalle', 'name_nl': 'Stallestraat', 'class': 'secondary', 'subclass': 'street'}", **h3_base}],
            resolutions=[8, 9, 10], include_siblings=True,
        )
        self.given_master_table(
            "flt_route",
            rows=[{"id": "'route_tram_4_1'", "entity_id": "'route_tram_4'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649030 665000, 649030 665030)'))::GEOMETRY('EPSG:3812')", "theme": "'transit'", "type": "'route'", "misc": "{'operator': 'STIB', 'route_type': '0'}", **h3_multi}],
            resolutions=[8, 9, 10], include_siblings=True,
        )

        for tbl, fname in (
            ("flt_bld", "buildings_building.parquet"), ("flt_lu", "base_land_use.parquet"),
            ("flt_addr", "addresses_address.parquet"), ("flt_poi", "places_place.parquet"),
            ("flt_road", "transportation_segment.parquet"), ("flt_route", "transit_route.parquet"),
        ):
            self.db.execute(f"COPY {tbl} TO '{(stage_dirs['filter_entity_store'] / fname).as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "div_bridge", ParquetContractValidator.get_division_bridge_contract(),
            rows=[{"h3_cell": f"{c9}::BIGINT", "parent_h3_cell": f"{c8}::BIGINT", "hierarchy_level": "3", "division_id": "'div_uccle_l3'", "parent_division_id": "'div_bru'", "subtype": "'localadmin'", "name": "'Uccle'", "name_fr": "'Uccle'", "name_nl": "'Ukkel'"}],
        )
        self.db.execute(f"COPY div_bridge TO '{(stage_dirs['build_division_store'] / 'division_h3_res9_bridge.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "topo_store", ParquetContractValidator._get_contract("exec_topology_face_to_face", feature_type="store"),
            rows=[
                {"building_id": "'bld_comm'", "facing_segments": "[{'segment_id': 'seg_stalle', 'class': 'secondary', 'street_fr': 'Rue de Stalle', 'street_nl': 'Stallestraat', 'distance_pass': 1, 'distance_m': 10.0, 'anchor_h3_res14': 123::BIGINT}]"},
                {"building_id": "'bld_edu'", "facing_segments": "[{'segment_id': 'seg_stalle', 'class': 'secondary', 'street_fr': 'Rue de Stalle', 'street_nl': 'Stallestraat', 'distance_pass': 2, 'distance_m': 14.5, 'anchor_h3_res14': 123::BIGINT}]"},
            ],
        )
        self.db.execute(f"COPY topo_store TO '{(stage_dirs['topology_face_to_face'] / 'face_to_face_store.parquet').as_posix()}' (FORMAT PARQUET)")
        return run_dir, stage_dirs