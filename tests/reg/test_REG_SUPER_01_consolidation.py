# tests/reg/test_REG_SUPER_01_consolidation.py
# VERSION ID: 05

from pathlib import Path
from typing import Dict
import h3

from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from executors.exec_build_feature_store import run as run_build_feature_store
from executors.exec_build_super_entity_store import run as run_build_super_entity_store
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from steps.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest


class TestRegSuper01Consolidation(BaseGeoETLTest):
    """
    [REG-SUPER-01], [REG-FLT-SEM-01], [GLOBAL-ARC-36] & [TOOL-STATS-01]
    End-to-end validation of root has_name, bilingual FR/NL extraction, bi-level semantic filtering,
    Unified 8-Theme Dual-Table SuperEntity/SuperPOI consolidation + pre-computed topo_flags (Stage 18),
    Feature Store consumption (Stage 20), and 3-Table Anti-Empty-Shell ASCII health report (Stages 98 & 99).
    """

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
                "confidence": "DOUBLE"
            },
            rows=[{
                "id": "'poi_pharma'", "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", "version": "1",
                "names": "{'primary': 'Pharmacie du Parc - Parkapotheek'}",
                "taxonomy": "{'primary': 'pharmacy_and_drug_store', 'hierarchy': ['health'], 'alternates': []}",
                "basic_category": "'health_care_service'", "operating_status": "'open'",
                "addresses": "[{'freeform': '40 Rue de Stalle - Stallestraat', 'locality': 'Uccle', 'postcode': 'B-1180', 'region': 'BRU'}]",
                "confidence": "0.95"
            }],
            filename="raw_places.parquet"
        )
        mapped_pq = self.tmp_path / "mapped_places.parquet"
        places_contract = next(
            c for c in ParquetContractValidator._load_yaml()["contracts"]
            if c.get("theme") == "places" and c.get("type") == "place"
        )
        SemanticMappingProcessor(self.db, config=self.config).process_raw_download(raw_pq, mapped_pq, places_contract)

        row_map = self.db.execute(
            f"SELECT has_name, misc.name_fr, misc.name_nl, misc.street_fr, misc.street_nl FROM read_parquet('{mapped_pq.as_posix()}')"
        ).fetchone()
        assert row_map == (True, "Pharmacie du Parc", "Parkapotheek", "40 Rue de Stalle", "Stallestraat")

        self.given_master_table(
            "mock_clipped_places",
            rows=[{
                "id": "'poi_pharma_1'", "entity_id": "'poi_pharma'", "h3_cell": "617700169958293503::BIGINT",
                "has_name": "TRUE", "theme": "'places'", "type": "'place'",
                "misc": "{'basic_category': 'health_care_service', 'category': 'pharmacy_and_drug_store', 'confidence': 0.95}"
            }],
            resolutions=[9],
            include_siblings=False
        )
        SemanticFilteringProcessor(self.db, config=self.config).process_feature(
            "mock_clipped_places", "out_flt_places", "places", "place",
            categories_filter=["pharmacy_and_drug_store"], confidence_threshold=0.70
        )
        self.assert_survives("out_flt_places", "poi_pharma_1")

    def test_REG_SUPER_01_dual_table_superpoi_and_anti_empty_shell_reports(self) -> None:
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
                {"id": "'bld_edu_1'", "entity_id": "'bld_edu'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((649100 665100, 649100 665130, 649130 665130, 649130 665100, 649100 665100))'))::GEOMETRY('EPSG:3812')", "theme": "'buildings'", "type": "'building'", "misc": "{'name': 'Collège Saint-Pierre', 'subtype': 'education', 'class': 'school'}", **h3_multi}
            ],
            resolutions=[8, 9, 10], include_siblings=True
        )
        self.given_master_table(
            "flt_lu",
            rows=[{"id": "'lu_park_1'", "entity_id": "'lu_park'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((649200 665200, 649200 665250, 649250 665250, 649250 665200, 649200 665200))'))::GEOMETRY('EPSG:3812')", "theme": "'base'", "type": "'land_use'", "misc": "{'name': 'Parc de Wolvendael - Wolvendaelpark', 'subtype': 'park', 'class': 'park'}", **h3_multi}],
            resolutions=[8, 9, 10], include_siblings=True
        )
        self.given_master_table(
            "flt_addr",
            rows=[
                {"id": "'addr_1'", "entity_id": "'addr_1'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649024 665010)'))::GEOMETRY('EPSG:3812')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue de Stalle - Stallestraat', 'number': '40', 'unit': '', 'postcode': '1180'}", **h3_base},
                {"id": "'addr_orphan'", "entity_id": "'addr_orphan'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649900 665900)'))::GEOMETRY('EPSG:3812')", "theme": "'addresses'", "type": "'address'", "misc": "{'street': 'Rue Lointaine', 'number': '99', 'unit': '', 'postcode': '1180'}", **h3_base}
            ],
            resolutions=[8, 9, 10], include_siblings=True
        )
        self.given_master_table(
            "flt_poi",
            rows=[
                {"id": "'poi_pharma_1'", "entity_id": "'poi_pharma'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649025 665010)'))::GEOMETRY('EPSG:3812')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Pharmacie de Stalle', 'basic_category': 'pharmacy', 'category': 'pharmacy_and_drug_store', 'street': 'Stallestraat 40', 'postcode': 'B-1180'}", **h3_base},
                {"id": "'poi_school_1'", "entity_id": "'poi_school'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649110 665110)'))::GEOMETRY('EPSG:3812')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Collège Saint-Pierre - Sint-Pieterscollege', 'basic_category': 'school', 'category': 'high_school', 'street': '', 'postcode': '1180'}", **h3_base},
                {"id": "'poi_park_1'", "entity_id": "'poi_park'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('POINT(649210 665210)'))::GEOMETRY('EPSG:3812')", "theme": "'places'", "type": "'place'", "misc": "{'name': 'Parc de Wolvendael', 'basic_category': 'park', 'category': 'nature_reserve', 'street': '', 'postcode': '1180'}", **h3_base}
            ],
            resolutions=[8, 9, 10], include_siblings=True
        )
        self.given_master_table(
            "flt_road",
            rows=[{"id": "'seg_stalle_1'", "entity_id": "'seg_stalle'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649030 665000, 649030 665030)'))::GEOMETRY('EPSG:3812')", "theme": "'transportation'", "type": "'segment'", "misc": "{'name': 'Rue de Stalle - Stallestraat', 'name_fr': 'Rue de Stalle', 'name_nl': 'Stallestraat', 'class': 'secondary', 'subclass': 'street'}", **h3_base}],
            resolutions=[8, 9, 10], include_siblings=True
        )
        self.given_master_table(
            "flt_route",
            rows=[{"id": "'route_tram_4_1'", "entity_id": "'route_tram_4'", "has_name": "TRUE", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649030 665000, 649030 665030)'))::GEOMETRY('EPSG:3812')", "theme": "'transit'", "type": "'route'", "misc": "{'operator': 'STIB', 'route_type': '0'}", **h3_multi}],
            resolutions=[8, 9, 10], include_siblings=True
        )

        for tbl, fname in (("flt_bld", "buildings_building.parquet"), ("flt_lu", "base_land_use.parquet"), ("flt_addr", "addresses_address.parquet"), ("flt_poi", "places_place.parquet"), ("flt_road", "transportation_segment.parquet"), ("flt_route", "transit_route.parquet")):
            self.db.execute(f"COPY {tbl} TO '{(stage_dirs['filter_entity_store'] / fname).as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "div_bridge", ParquetContractValidator.get_division_bridge_contract(),
            rows=[{"h3_cell": f"{c9}::BIGINT", "parent_h3_cell": f"{c8}::BIGINT", "hierarchy_level": "4", "division_id": "'div_uccle'", "parent_division_id": "'div_bru'", "subtype": "'locality'", "name": "'Uccle'", "name_fr": "'Uccle'", "name_nl": "'Ukkel'"}]
        )
        self.db.execute(f"COPY div_bridge TO '{(stage_dirs['build_division_store'] / 'division_h3_res9_bridge.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "topo_store", ParquetContractValidator._get_contract("exec_topology_face_to_face", feature_type="store"),
            rows=[
                {"building_id": "'bld_comm'", "facing_segments": "[{'segment_id': 'seg_stalle', 'class': 'secondary', 'distance_pass': 1, 'anchor_h3_res14': 123::BIGINT}]"},
                {"building_id": "'bld_edu'", "facing_segments": "[{'segment_id': 'seg_stalle', 'class': 'secondary', 'distance_pass': 2, 'anchor_h3_res14': 123::BIGINT}]"}
            ]
        )
        self.db.execute(f"COPY topo_store TO '{(stage_dirs['topology_face_to_face'] / 'face_to_face_store.parquet').as_posix()}' (FORMAT PARQUET)")

        run_build_super_entity_store(self.config, run_dir, "build_super_entity_store", stage_dirs)
        super_dir = get_stage_run_dir(self.config, run_dir, "build_super_entity_store")
        stage_dirs["build_super_entity_store"] = super_dir
        atomic_pq = super_dir / "super_entities_atomic.parquet"
        sites_pq = super_dir / "super_sites_consolidated.parquet"
        assert atomic_pq.exists() and sites_pq.exists()

        bld_comm_row = self.db.execute(
            f"SELECT primary_cat, secondary_cat, topo_flags.is_face_to_secondary, topo_flags.is_facing_road_with_tram, topo_flags.has_pass_1 "
            f"FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'bld_comm'"
        ).fetchone()
        assert bld_comm_row == ("commercial", "commercial", True, True, True)

        road_row = self.db.execute(
            f"SELECT entity_role, host_target_type, match_pass FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'seg_stalle'"
        ).fetchone()
        assert road_row == ("ROAD_SEGMENT", "HAS_BUILDINGS", "SELF")

        route_row = self.db.execute(
            f"SELECT entity_role, primary_cat, secondary_cat FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'route_tram_4'"
        ).fetchone()
        assert route_row == ("TRANSIT_ROUTE", "STIB", "route_tram")

        pharma_row = self.db.execute(f"SELECT host_building_id, match_pass, house_number, postcode, is_h3_fused, len(h3_res10), divisions.locality_fr FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'poi_pharma'").fetchone()
        assert pharma_row == ("bld_comm", "PASS_2_META_10M", "40", "1180", False, 1, "Uccle")

        school_row = self.db.execute(f"SELECT host_building_id, match_pass, is_h3_fused, len(h3_res10) FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'poi_school'").fetchone()
        assert school_row == ("bld_edu", "PASS_1_CONTAINS", True, 2)

        lu_role = self.db.execute(f"SELECT entity_role, is_h3_fused FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'lu_park'").fetchone()
        assert lu_role == ("LAND_USE_ABSORBED", True)

        comm_site = self.db.execute(f"SELECT imputed_cat, len(addresses), len(pois), topo_flags.is_facing_road_with_tram FROM read_parquet('{sites_pq.as_posix()}') WHERE site_id = 'bld_comm'").fetchone()
        assert comm_site == ("commercial", 1, 1, True)

        run_build_feature_store(self.config, run_dir, "build_feature_store", {"build_super_entity_store": super_dir, "filter_entity_store": stage_dirs["filter_entity_store"]})
        fs_dir = get_stage_run_dir(self.config, run_dir, "build_feature_store")
        stage_dirs["build_feature_store"] = fs_dir
        fs_res10_pq = (fs_dir / "feature_store_res10.parquet").as_posix()
        absorbed_in_fs = self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{fs_res10_pq}') WHERE entity_id = 'lu_park'").fetchone()
        assert absorbed_in_fs is not None and int(absorbed_in_fs[0]) == 0
        null_sec_in_fs = self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{fs_res10_pq}') WHERE secondary_cat IS NULL OR (entity_id = 'route_tram_4' AND secondary_cat != 'route_tram')").fetchone()
        assert null_sec_in_fs is not None and int(null_sec_in_fs[0]) == 0

        run_map_res8_cube(self.config, run_dir, "map_res8_cube", stage_dirs)
        cube_dir = get_stage_run_dir(self.config, run_dir, "map_res8_cube")
        run_reduce_res8_reports(self.config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})
        rep_txt = (get_stage_run_dir(self.config, run_dir, "reduce_res8_reports") / "report_build_super_entity_store.txt").read_text(encoding="utf-8")
        assert "TABLE 1: 5D MATCHING & ORPHAN MATRIX" in rep_txt
        assert "TABLE 2: SEMANTIC SCORE & SPATIAL DISTANCE DISTRIBUTION" in rep_txt
        assert "PASS_4_ORPHAN" in rep_txt and "| -           | -           | -           | -           |" in rep_txt
        assert "TABLE 3: ANTI-EMPTY-SHELL HEALTH CHECK" in rep_txt