# tests/reg/super_entity/mixin_super_entity.py

import json
from pathlib import Path
from typing import Dict, Tuple

from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class SuperEntitySuiteMixin(BaseGeoETLTest):
    """[REG-SUPER-01] & [GLOBAL-ARC-28] Shared OVERTURE v3 + INFRA GTFS fixtures for Super Magnet Res 12 tests."""

    def setup_super_entity_run_inputs(self) -> Tuple[Path, Dict[str, Path]]:
        register_core_spatial_udfs(self.db)
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        rel, ds = "2026-11-18.0", "test_super"
        ov_base = self.tmp_path / "data" / "in" / "overture"
        ds_dir = ov_base / rel / ds
        ds_dir.mkdir(parents=True, exist_ok=True)
        runs_base = self.tmp_path / "data" / "runs"
        ov_run_dir = runs_base / "overture" / f"OVERTURE_20261222T120000_{rel}_{ds}"
        div_dir = ov_run_dir / "derived" / "divisions"
        div_dir.mkdir(parents=True, exist_ok=True)
        run_dir = runs_base / "ISO_SUPER_TEST"
        run_dir.mkdir(parents=True, exist_ok=True)
        man_path = ov_base / "manifests" / "overture_manifest.json"
        man_path.parent.mkdir(parents=True, exist_ok=True)
        man_path.write_text(json.dumps({"schema_version": "overture_v3", "active_release": rel, "datasets": {ds: {"schema_version": "overture_v3", "derived_run_id": ov_run_dir.name}}}), encoding="utf-8")

        self.config["global.output_base_dir"] = runs_base.as_posix()
        self.config["global.overture_base_dir"] = ov_base.as_posix()
        self.config["global.overture_manifest_path"] = man_path.as_posix()
        self.config["global.overture_release"] = rel
        self.config["global.overture_source_dataset"] = ds
        self.config["overture_fetch_raw.candidate_release"] = rel
        self.config["overture_fetch_raw.candidate_dataset"] = ds

        c_row = self.db.execute(
            "SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT, "
            "h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 8)::BIGINT "
            "FROM (SELECT ST_Transform(ST_Point(3924030, 3093010), 'EPSG:3035', 'OGC:CRS84', true) AS w)"
        ).fetchone()
        assert c_row is not None
        c9, c8 = int(c_row[0]), int(c_row[1])

        def to_wgs(wkt_3035: str) -> str:
            return f"ST_Transform(ST_GeomFromText('{wkt_3035}'), 'EPSG:3035', 'OGC:CRS84', true)"

        p_bld = self.given_parquet(
            "raw_se_bld",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR", "height": "DOUBLE", "num_floors": "INTEGER"},
            rows=[
                {"id": "'bld_comm'", "geometry": to_wgs("POLYGON((3924000 3093000, 3924000 3093020, 3924020 3093020, 3924020 3093000, 3924000 3093000))"), "names": "{'primary': ''}", "subtype": "''", "class": "''", "height": "NULL", "num_floors": "NULL"},
                {"id": "'bld_edu'", "geometry": to_wgs("POLYGON((3924020 3093000, 3924020 3093030, 3924050 3093030, 3924050 3093000, 3924020 3093000))"), "names": "{'primary': 'Collège Saint-Pierre'}", "subtype": "'education'", "class": "'school'", "height": "NULL", "num_floors": "NULL"},
            ],
            filename=f"se_raw_bld_{ds}.parquet",
        )
        p_lu = self.given_parquet(
            "raw_se_lu",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "subtype": "VARCHAR", "class": "VARCHAR"},
            rows=[{"id": "'lu_park'", "geometry": to_wgs("POLYGON((3924010 3093000, 3924010 3093040, 3924045 3093040, 3924045 3093000, 3924010 3093000))"), "names": "{'primary': 'Parc de Wolvendael - Wolvendaelpark'}", "subtype": "'park'", "class": "'park'"}],
            filename=f"se_raw_lu_{ds}.parquet",
        )
        p_addr = self.given_parquet(
            "raw_se_addr",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "street": "VARCHAR", "number": "VARCHAR", "unit": "VARCHAR", "postcode": "VARCHAR", "country": "VARCHAR", "address_levels": "STRUCT(value VARCHAR)[]"},
            rows=[
                {"id": "'addr_1'", "geometry": to_wgs("POINT(3924019 3093010)"), "street": "'Rue de Stalle - Stallestraat'", "number": "'40'", "unit": "'0101'", "postcode": "'1180'", "country": "'BE'", "address_levels": "[{'value': 'BRU'}]"},
                {"id": "'addr_2'", "geometry": to_wgs("POINT(3924019 3093011)"), "street": "'Rue de Stalle - Stallestraat'", "number": "'40'", "unit": "'0201'", "postcode": "'1180'", "country": "'BE'", "address_levels": "[{'value': 'BRU'}]"},
                {"id": "'addr_prox3'", "geometry": to_wgs("POINT(3924025 3093015)"), "street": "'Rue de Stalle'", "number": "'42'", "unit": "''", "postcode": "'1180'", "country": "'BE'", "address_levels": "[{'value': 'BRU'}]"},
                {"id": "'addr_nl_1'", "geometry": to_wgs("POINT(3924025 3093015)"), "street": "'Kerkstraat'", "number": "'10'", "unit": "''", "postcode": "'3000'", "country": "'BE'", "address_levels": "[{'value': 'VLG'}]"},
                {"id": "'addr_nl_2'", "geometry": to_wgs("POINT(3924025 3093015)"), "street": "'Molenstraat'", "number": "'10'", "unit": "''", "postcode": "'3000'", "country": "'BE'", "address_levels": "[{'value': 'VLG'}]"},
            ],
            filename=f"se_raw_addr_{ds}.parquet",
        )
        p_poi = self.given_parquet(
            "raw_se_poi",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "brand": "STRUCT(wikidata VARCHAR, names STRUCT(primary VARCHAR))", "basic_category": "VARCHAR", "taxonomy": "STRUCT(primary VARCHAR)", "operating_status": "VARCHAR", "confidence": "DOUBLE", "addresses": "STRUCT(freeform VARCHAR, postcode VARCHAR)[]"},
            rows=[
                {"id": "'poi_pharma'", "geometry": to_wgs("POINT(3924018 3093010)"), "names": "{'primary': 'Pharmacie de Stalle'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'pharmacy'", "taxonomy": "{'primary': 'pharmacy_and_drug_store'}", "operating_status": "'open'", "confidence": "0.95", "addresses": "[{'freeform': 'Stallestraat 40', 'postcode': 'B-1180'}]"},
                {"id": "'poi_school'", "geometry": to_wgs("POINT(3924028 3093015)"), "names": "{'primary': 'Collège Saint-Pierre - Sint-Pieterscollege'}", "brand": "{'wikidata': NULL, 'names': {'primary': NULL}}", "basic_category": "'school'", "taxonomy": "{'primary': 'high_school'}", "operating_status": "'open'", "confidence": "0.95", "addresses": "[{'freeform': '', 'postcode': '1180'}]"},
            ],
            filename=f"se_raw_poi_{ds}.parquet",
        )
        p_road = self.given_parquet(
            "raw_se_road",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR"},
            rows=[
                {"id": "'seg_stalle'", "geometry": to_wgs("LINESTRING(3924030 3093000, 3924030 3093030)"), "names": "{'primary': 'Rue de Stalle - Stallestraat'}", "class": "'secondary'", "subclass": "'street'"},
                {"id": "'seg_cross'", "geometry": to_wgs("LINESTRING(3924030 3093005, 3924031 3093025)"), "names": "{'primary': 'Rue Croisée - Kruisstraat'}", "class": "'residential'", "subclass": "'street'"},
            ],
            filename=f"se_raw_road_{ds}.parquet",
        )
        for src_p, sk in (
            (p_bld, "buildings_building"), (p_lu, "base_land_use"), (p_addr, "addresses_address"),
            (p_poi, "places_place"), (p_road, "transportation_segment"),
        ):
            (ds_dir / f"raw_{sk}_{ds}.parquet").write_bytes(src_p.read_bytes())

        p_div = self.given_parquet(
            "raw_se_div", ParquetContractValidator.get_overture_division_bridge_contract(),
            rows=[{
                "h3_cell": f"{c9}::BIGINT", "parent_h3_cell": f"{c8}::BIGINT", "hierarchy_level": "3",
                "division_id": "'div_uccle_l3'", "parent_division_id": "'div_bru'", "subtype": "'localadmin'",
                "country_iso2": "'BE'", "region_scope": "'BE-BRU'", "language_zone": "'FR_NL'",
                "name": "'Uccle'", "name_fr": "'Uccle'", "name_nl": "'Ukkel'",
                "name_de": "'Ukkel'", "name_lb": "'Uccle'", "name_local": "'Uccle'",
            }],
            filename=f"se_div_{ds}.parquet",
        )
        (div_dir / "division_h3_res9_bridge.parquet").write_bytes(p_div.read_bytes())

        tb_dir = self.tmp_path / "infra_tb"
        tb_dir.mkdir(parents=True, exist_ok=True)
        p_stop = self.given_parquet(
            "raw_se_stop", ParquetContractValidator.get_transit_stop_baseline_contract(),
            rows=[{"id": "'STIB_TRAM_1'", "geometry": to_wgs("POINT(3924030 3093010)"), "misc": "{'operator': 'STIB', 'name': 'Stalle', 'route_type': '0'}"}],
            filename="se_stop_base.parquet",
        )
        p_route = self.given_parquet(
            "raw_se_route", ParquetContractValidator.get_transit_route_baseline_contract(),
            rows=[{"id": "'STIB_R4'", "geometry": to_wgs("LINESTRING(3924030 3093000, 3924030 3093030)"), "misc": "{'operator': 'STIB', 'route_short_name': '4', 'route_long_name': 'Tram 4', 'route_type': '0'}"}],
            filename="se_route_base.parquet",
        )
        (tb_dir / "transit_stop_baseline.parquet").write_bytes(p_stop.read_bytes())
        (tb_dir / "transit_route_baseline.parquet").write_bytes(p_route.read_bytes())
        return run_dir, {"dataset_dir": ds_dir, "derived_divisions": div_dir, "overture_run_dir": ov_run_dir, "transit_baseline": tb_dir}
