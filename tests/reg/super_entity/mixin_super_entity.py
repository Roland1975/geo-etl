# tests/reg/super_entity/mixin_super_entity.py

from pathlib import Path
from typing import Dict, Tuple
import h3

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest


class SuperEntitySuiteMixin(BaseGeoETLTest):
    """[REG-SUPER-01] & [GLOBAL-ARC-28] Shared fixtures for Super Magnet H3 Res 12 consolidation tests."""

    def setup_super_entity_run_inputs(self) -> Tuple[Path, Dict[str, Path]]:
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        raw_c10 = lat_fn(50.8109, 4.3616, 10)
        c10 = raw_c10 if isinstance(raw_c10, int) else int(raw_c10, 16)
        raw_c9 = parent_fn(hex(c10)[2:], 9)
        c9 = raw_c9 if isinstance(raw_c9, int) else int(raw_c9, 16)
        raw_c8 = parent_fn(hex(c10)[2:], 8)
        c8 = raw_c8 if isinstance(raw_c8, int) else int(raw_c8, 16)
        c10_extra = c10 + 1

        run_dir = self.tmp_path / "data" / "runs" / "ISO_SUPER_TEST"
        ov_base = self.tmp_path / "data" / "in" / "overture"
        self.config["global.overture_base_dir"] = ov_base.as_posix()
        self.config["ingest_overture_transit.overture_release"] = "2026-10-21.0"
        self.config["ingest_overture_transit.overture_source_dataset"] = "test_super"
        derived_div_dir = ov_base / "2026-10-21.0" / "test_super" / "derived" / "divisions"
        derived_div_dir.mkdir(parents=True, exist_ok=True)
        flt_dir = get_stage_run_dir(self.config, run_dir, "filter_entity_store")
        flt_dir.mkdir(parents=True, exist_ok=True)
        stage_dirs: Dict[str, Path] = {"filter_entity_store": flt_dir, "derived_divisions": derived_div_dir}

        h3_base = {"h3_cell": f"{c9}::BIGINT", "h3_res8": f"[{c8}]::BIGINT[]", "h3_res9": f"[{c9}]::BIGINT[]", "h3_res10": f"[{c10}]::BIGINT[]"}
        h3_multi = {"h3_cell": f"{c9}::BIGINT", "h3_res8": f"[{c8}]::BIGINT[]", "h3_res9": f"[{c9}]::BIGINT[]", "h3_res10": f"[{c10}, {c10_extra}]::BIGINT[]"}

        self.given_master_table(
            "flt_bld",
            rows=[
                {"id": "'bld_comm_1'", "entity_id": "'bld_comm'", "has_name": "FALSE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924000 3093000, 3924000 3093020, 3924020 3093020, 3924020 3093000, 3924000 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': '', 'subtype': '', 'class': ''}", **h3_multi},
                {"id": "'bld_edu_1'", "entity_id": "'bld_edu'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924020 3093000, 3924020 3093030, 3924050 3093030, 3924050 3093000, 3924020 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': 'Collège Saint-Pierre', 'subtype': 'education', 'class': 'school'}", **h3_multi},
            ],
            resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_lu",
            rows=[{"id": "'lu_park_1'", "entity_id": "'lu_park'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924010 3093000, 3924010 3093040, 3924045 3093040, 3924045 3093000, 3924010 3093000))'))::GEOMETRY('EPSG:3035')", "theme": "'base'", "type": "'land_use'", "misc": "{'name': 'Parc de Wolvendael - Wolvendaelpark', 'subtype': 'park', 'class': 'park'}", **h3_multi}],
            resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_addr",
            rows=[
                {"id": "'addr_1'", "entity_id": "'addr_1'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924019 3093010)'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue de Stalle - Stallestraat', 'street_fr': 'Rue de Stalle', 'street_nl': 'Stallestraat', 'number': '40', 'unit': '0101', 'postcode': '1180'}", **h3_base},
                {"id": "'addr_2'", "entity_id": "'addr_2'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924019 3093011)'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue de Stalle - Stallestraat', 'street_fr': 'Rue de Stalle', 'street_nl': 'Stallestraat', 'number': '40', 'unit': '0201', 'postcode': '1180'}", **h3_base},
                {"id": "'addr_prox3'", "entity_id": "'addr_prox3'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924025 3093015)'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue de Stalle', 'street_fr': 'Rue de Stalle', 'street_nl': NULL, 'number': '42', 'unit': '', 'postcode': '1180'}", **h3_base},
                {"id": "'addr_nl_1'", "entity_id": "'addr_nl_1'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924025 3093015)'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': NULL, 'street_fr': NULL, 'street_nl': 'Kerkstraat', 'number': '10', 'unit': '', 'postcode': '3000'}", **h3_base},
                {"id": "'addr_nl_2'", "entity_id": "'addr_nl_2'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924025 3093015)'))::GEOMETRY('EPSG:3035')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': NULL, 'street_fr': NULL, 'street_nl': 'Molenstraat', 'number': '10', 'unit': '', 'postcode': '3000'}", **h3_base},
            ],
            resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_poi",
            rows=[
                {"id": "'poi_pharma_1'", "entity_id": "'poi_pharma'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924018 3093010)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Pharmacie de Stalle', 'basic_category': 'pharmacy', 'category': 'pharmacy_and_drug_store', 'street': 'Stallestraat 40', 'postcode': 'B-1180'}", **h3_base},
                {"id": "'poi_school_1'", "entity_id": "'poi_school'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924028 3093015)'))::GEOMETRY('EPSG:3035')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Collège Saint-Pierre - Sint-Pieterscollege', 'basic_category': 'school', 'category': 'high_school', 'street': '', 'postcode': '1180'}", **h3_base},
            ],
            resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_road",
            rows=[
                {"id": "'seg_stalle_1'", "entity_id": "'seg_stalle'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924030 3093000, 3924030 3093030)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Rue de Stalle - Stallestraat', 'name_fr': 'Rue de Stalle', 'name_nl': 'Stallestraat', 'class': 'secondary', 'subclass': 'street'}", **h3_base},
                {"id": "'seg_cross_1'", "entity_id": "'seg_cross'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924030 3093005, 3924031 3093025)'))::GEOMETRY('EPSG:3035')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Rue Croisée - Kruisstraat', 'name_fr': 'Rue Croisée', 'name_nl': 'Kruisstraat', 'class': 'residential', 'subclass': 'street'}", **h3_base},
            ],
            resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035",
        )
        self.given_master_table(
            "flt_route",
            rows=[{"id": "'route_tram_4_1'", "entity_id": "'route_tram_4'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924030 3093000, 3924030 3093030)'))::GEOMETRY('EPSG:3035')", "theme": "'transit'", "type": "'route'", "misc": "{'operator': 'STIB', 'route_type': '0'}", **h3_multi}],
            resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035",
        )

        for tbl, fname in (
            ("flt_bld", "buildings_building.parquet"), ("flt_lu", "base_land_use.parquet"),
            ("flt_addr", "addresses_address.parquet"), ("flt_poi", "places_place.parquet"),
            ("flt_road", "transportation_segment.parquet"), ("flt_route", "transit_route.parquet"),
        ):
            self.db.execute(f"COPY {tbl} TO '{(stage_dirs['filter_entity_store'] / fname).as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "div_bridge", ParquetContractValidator.get_overture_division_bridge_contract(),
            rows=[{
                "h3_cell": f"{c9}::BIGINT", "parent_h3_cell": f"{c8}::BIGINT", "hierarchy_level": "3",
                "division_id": "'div_uccle_l3'", "parent_division_id": "'div_bru'", "subtype": "'localadmin'",
                "country_iso2": "'BE'", "region_scope": "'BE-BRU'", "language_zone": "'FR_NL'",
                "name": "'Uccle'", "name_fr": "'Uccle'", "name_nl": "'Ukkel'",
                "name_de": "'Ukkel'", "name_lb": "'Uccle'", "name_local": "'Uccle'",
            }],
        )
        self.db.execute(f"COPY div_bridge TO '{(derived_div_dir / 'division_h3_res9_bridge.parquet').as_posix()}' (FORMAT PARQUET)")
        return run_dir, stage_dirs
