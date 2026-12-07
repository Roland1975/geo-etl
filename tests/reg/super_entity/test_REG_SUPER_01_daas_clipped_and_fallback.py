# tests/reg/super_entity/test_REG_SUPER_01_daas_clipped_and_fallback.py

from pathlib import Path

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestRegSuper01DaasClippedAndFallback(BaseGeoETLTest):
    """
    [REG-SUPER-01] & [REG-SUPER-02] Validates Stage 21 (BuildDaasIndexRes12Processor) fixes:
    1) dead_end_node_ratio deduplicates multi-cell clipped road fragments on canonical entity_id.
    2) true_canopy_ratio evaluates min_unnamed_green_area_m2 on total entity area across Res 9 fragments.
    3) Fallback branch (magnet_features_expr=None) maps misc.basic_category -> primary_cat and misc.category -> secondary_cat.
    """

    def test_REG_SUPER_01_daas_clipped_entity_id_and_poi_fallback(self) -> None:
        self.config["global.metric_crs"] = "EPSG:3035"
        register_core_spatial_udfs(self.db)
        c_row = self.db.execute(
            "SELECT h3_latlng_to_cell_udf(ST_Y(w1), ST_X(w1), 9)::BIGINT, "
            "h3_latlng_to_cell_udf(ST_Y(w1), ST_X(w1), 12)::BIGINT, "
            "h3_latlng_to_cell_udf(ST_Y(w1), ST_X(w1), 10)::BIGINT, "
            "h3_latlng_to_cell_udf(ST_Y(w2), ST_X(w2), 9)::BIGINT, "
            "h3_latlng_to_cell_udf(ST_Y(w2), ST_X(w2), 12)::BIGINT, "
            "h3_latlng_to_cell_udf(ST_Y(w2), ST_X(w2), 10)::BIGINT "
            "FROM ("
            "  SELECT ST_Transform(ST_Point(3924000, 3093000), 'EPSG:3035', 'OGC:CRS84', true) AS w1, "
            "         ST_Transform(ST_Point(3924600, 3093000), 'EPSG:3035', 'OGC:CRS84', true) AS w2"
            ")"
        ).fetchone()
        assert c_row is not None
        c9_1, c12_1, c10_1, c9_2, c12_2, c10_2 = (int(v) for v in c_row)
        assert c9_1 != c9_2
        if c9_1 < c9_2:
            c9_lo, c12_lo, c10_lo, x_lo = c9_1, c12_1, c10_1, 3924000
            c9_hi, c12_hi, c10_hi, x_hi = c9_2, c12_2, c10_2, 3924600
        else:
            c9_lo, c12_lo, c10_lo, x_lo = c9_2, c12_2, c10_2, 3924600
            c9_hi, c12_hi, c10_hi, x_hi = c9_1, c12_1, c10_1, 3924000

        self.given_table(
            "mock_road_magnets",
            ParquetContractValidator(metric_crs="EPSG:3035").get_contract("ov_road_magnets_res12"),
            rows=[
                {"magnet_id": "'mag_lo'", "h3_res12": str(c12_lo), "h3_res10": str(c10_lo), "h3_res9": str(c9_lo), "h3_res8": "1001", "road_class": "'residential'", "geometry": f"ST_Multi(ST_Point({x_lo}, 3093000))"},
                {"magnet_id": "'mag_hi'", "h3_res12": str(c12_hi), "h3_res10": str(c10_hi), "h3_res9": str(c9_hi), "h3_res8": "1001", "road_class": "'residential'", "geometry": f"ST_Multi(ST_Point({x_hi}, 3093000))"},
            ],
        )

        clip_contract_9 = {
            "id": "VARCHAR", "entity_id": "VARCHAR", "h3_cell": "BIGINT", "has_name": "BOOLEAN",
            "geometry": "GEOMETRY('EPSG:3035')", "theme": "VARCHAR", "type": "VARCHAR", "version": "INTEGER",
            "h3_res9": "BIGINT[]", "misc": "STRUCT(subtype VARCHAR, class VARCHAR)",
        }
        clip_contract_9_road = dict(clip_contract_9)
        clip_contract_9_road["misc"] = 'STRUCT(class VARCHAR, subclass VARCHAR, connectors STRUCT(connector_id VARCHAR, "at" DOUBLE)[])'
        clip_contract_9_10 = {
            **clip_contract_9, "h3_res10": "BIGINT[]",
            "misc": "STRUCT(brand VARCHAR, name VARCHAR, basic_category VARCHAR, category VARCHAR)",
        }

        # 1) Multi-cell road segment split into 2 clipped fragments sharing canonical entity_id='seg_dead_end'.
        self.given_table(
            "mock_clip_roads",
            clip_contract_9_road,
            rows=[
                {
                    "id": "'seg_dead_end_p1'", "entity_id": "'seg_dead_end'", "h3_cell": str(c9_lo),
                    "geometry": f"ST_Multi(ST_GeomFromText('LINESTRING({x_lo} 3093000, {x_lo + 40} 3093000)'))",
                    "theme": "'transportation'", "type": "'segment'",
                    "misc": "{'class': 'residential', 'subclass': '', 'connectors': [{'connector_id': 'conn_dead', 'at': 0.0}, {'connector_id': 'conn_junc', 'at': 1.0}]}",
                },
                {
                    "id": "'seg_dead_end_p2'", "entity_id": "'seg_dead_end'", "h3_cell": str(c9_hi),
                    "geometry": f"ST_Multi(ST_GeomFromText('LINESTRING({x_hi} 3093000, {x_hi + 40} 3093000)'))",
                    "theme": "'transportation'", "type": "'segment'",
                    "misc": "{'class': 'residential', 'subclass': '', 'connectors': [{'connector_id': 'conn_dead', 'at': 0.0}, {'connector_id': 'conn_junc', 'at': 1.0}]}",
                },
                {
                    "id": "'seg_other_p1'", "entity_id": "'seg_other'", "h3_cell": str(c9_lo),
                    "geometry": f"ST_Multi(ST_GeomFromText('LINESTRING({x_lo + 40} 3093000, {x_lo + 80} 3093000)'))",
                    "theme": "'transportation'", "type": "'segment'",
                    "misc": "{'class': 'residential', 'subclass': '', 'connectors': [{'connector_id': 'conn_junc', 'at': 0.0}, {'connector_id': 'conn_dead_2', 'at': 1.0}]}",
                },
            ],
        )

        # 2) Unnamed green polygon split into 2 x 600 m2 fragments (total 1200 m2 >= 1000 m2) + 400 m2 tiny unnamed green.
        self.given_table(
            "mock_flt_lu",
            clip_contract_9,
            rows=[
                {"id": "'lu_split_p1'", "entity_id": "'lu_green_split'", "h3_cell": str(c9_lo), "has_name": "FALSE", "geometry": f"ST_Multi(ST_GeomFromText('POLYGON(({x_lo} 3093000, {x_lo + 20} 3093000, {x_lo + 20} 3093030, {x_lo} 3093030, {x_lo} 3093000))'))", "theme": "'base'", "type": "'land_use'", "misc": "{'subtype': 'park', 'class': 'park'}"},
                {"id": "'lu_split_p2'", "entity_id": "'lu_green_split'", "h3_cell": str(c9_hi), "has_name": "FALSE", "geometry": f"ST_Multi(ST_GeomFromText('POLYGON(({x_hi} 3093000, {x_hi + 20} 3093000, {x_hi + 20} 3093030, {x_hi} 3093030, {x_hi} 3093000))'))", "theme": "'base'", "type": "'land_use'", "misc": "{'subtype': 'park', 'class': 'park'}"},
                {"id": "'lu_tiny_p1'", "entity_id": "'lu_green_tiny'", "h3_cell": str(c9_lo), "has_name": "FALSE", "geometry": f"ST_Multi(ST_GeomFromText('POLYGON(({x_lo + 50} 3093000, {x_lo + 70} 3093000, {x_lo + 70} 3093020, {x_lo + 50} 3093020, {x_lo + 50} 3093000))'))", "theme": "'base'", "type": "'land_use'", "misc": "{'subtype': 'park', 'class': 'park'}"},
            ],
        )

        # 3) POIs for fallback path (magnet_features_expr=None): distinct basic_category vs identical custom category.
        self.given_table(
            "mock_flt_pois",
            clip_contract_9_10,
            rows=[
                {
                    "id": "'poi_di'",
                    "entity_id": "'poi_di'",
                    "h3_cell": str(c9_lo),
                    "h3_res10": f"[{c10_lo}]::BIGINT[]",
                    "has_name": "TRUE",
                    "geometry": f"ST_Multi(ST_Point({x_lo}, 3093000))",
                    "theme": "'places'",
                    "type": "'place'",
                    "misc": "{'brand': '', 'name': 'Di Uccle', 'basic_category': 'personal_care_and_beauty_store', 'category': 'custom_venue'}",
                },
                {
                    "id": "'poi_cafe'",
                    "entity_id": "'poi_cafe'",
                    "h3_cell": str(c9_lo),
                    "h3_res10": f"[{c10_lo}]::BIGINT[]",
                    "has_name": "TRUE",
                    "geometry": f"ST_Multi(ST_Point({x_lo + 5}, 3093000))",
                    "theme": "'places'",
                    "type": "'place'",
                    "misc": "{'brand': '', 'name': 'Cafe Local', 'basic_category': 'cafe', 'category': 'custom_venue'}",
                },
                {
                    "id": "'poi_pharma'",
                    "entity_id": "'poi_pharma'",
                    "h3_cell": str(c9_lo),
                    "h3_res10": f"[{c10_lo}]::BIGINT[]",
                    "has_name": "TRUE",
                    "geometry": f"ST_Multi(ST_Point({x_lo + 10}, 3093000))",
                    "theme": "'places'",
                    "type": "'place'",
                    "misc": "{'brand': '', 'name': 'Pharmacie Centrale', 'basic_category': 'pharmacy', 'category': 'custom_venue'}",
                },
            ],
        )

        proc = BuildDaasIndexRes12Processor(self.db, config=self.config)
        proc.process_daas_index_res12(
            road_magnets_expr="mock_road_magnets",
            magnet_bosa_stats_expr=None,
            magnet_features_expr=None,
            building_3d_expr=None,
            magnet_nuisances_expr=None,
            clip_road_expr="mock_clip_roads",
            ent_bld_expr=None,
            flt_tables={"base_land_use": "mock_flt_lu", "places_place": "mock_flt_pois"},
            out_magnet_index_table="out_daas_fix",
        )

        by_mag = {
            str(r[0]): r[1:]
            for r in self.db.execute(
                "SELECT magnet_id, dead_end_node_ratio, true_canopy_ratio, poi_shannon_entropy, day_vs_night_ratio, affluence_brand_score, independent_poi_ratio "
                "FROM out_daas_fix"
            ).fetchall()
        }
        assert abs(float(by_mag["mag_lo"][0]) - 0.6667) < 1e-4
        assert abs(float(by_mag["mag_lo"][1]) - 0.0057) < 1e-4 and abs(float(by_mag["mag_hi"][1]) - 0.0057) < 1e-4
        poi_cats = {
            str(r[0]): (str(r[1]), str(r[2]))
            for r in self.db.execute("SELECT entity_id, primary_cat, secondary_cat FROM tmp_daas_pois").fetchall()
        }
        assert poi_cats["poi_di"] == ("personal_care_and_beauty_store", "custom_venue")
        assert float(by_mag["mag_lo"][2]) > 0.5 and abs(float(by_mag["mag_lo"][3]) - 1.0) < 1e-4 and float(by_mag["mag_lo"][4]) > 50.0
        assert abs(float(by_mag["mag_lo"][5]) - 0.6667) < 1e-4
        null_chain = self.db.execute("SELECT COUNT(*) FILTER (WHERE is_chain IS NULL) FROM tmp_poi_brands_classified").fetchone()
        assert null_chain is not None and int(null_chain[0]) == 0
        rep_paths = proc.generate_daas_index_audit_reports(self.tmp_path / "daas_rep", "out_daas_fix")
        rep3_txt = rep_paths[-1].read_text(encoding="utf-8")
        assert "PROBE_DAAS_SOCIO_AND_3D_SANITY" in rep3_txt and "null_is_chain_cnt=0 | zero_or_neg_floors_cnt=0" in rep3_txt and "| OK" in rep3_txt

        # 4) Zero-Raw V3 Consumer: precomputed ov_road_canopy_res9 + ov_super_magnet_features.{brand_name,brand_wikidata}, 0 raw_ in executor.
        self.given_table(
            "mock_ov_road_canopy",
            ParquetContractValidator().get_contract("ov_road_canopy_res9"),
            rows=[{"h3_res9": str(c9_lo), "calm_street_ratio": "0.75", "traffic_stress_index": "1.45", "dead_end_node_ratio": "0.25", "cobblestone_ratio": "0.125", "true_canopy_ratio": "0.3333", "conf_road_attrs": "0.875"}],
        )
        self.given_table(
            "mock_ov_mag_feats",
            ParquetContractValidator().get_contract("ov_super_magnet_features"),
            rows=[{"entity_id": "'poi_v3_delhaize'", "entity_role": "'POI'", "primary_cat": "'food_and_beverage_store'", "secondary_cat": "'supermarket'", "h3_res12": str(c12_lo), "h3_res10": str(c10_lo), "h3_res9": str(c9_lo), "name_fr": "'Supermarché Local'", "brand_name": "'Delhaize'", "brand_wikidata": "'Q1184173'", "has_explicit_brand": "TRUE"}],
        )
        for v_tmp in ("tmp_magnet_bosa_stats", "tmp_bld_3d_enriched", "tmp_magnet_nuisances", "tmp_poi_wikidata"):
            self.db.execute(f"DROP VIEW IF EXISTS {v_tmp}")
        proc.process_daas_index_res12("mock_road_magnets", None, "mock_ov_mag_feats", None, None, None, None, {}, "out_daas_zero_raw", road_canopy_expr="mock_ov_road_canopy")
        rc_row = self.db.execute(
            "SELECT calm_street_ratio, traffic_stress_index, dead_end_node_ratio, cobblestone_ratio, true_canopy_ratio, conf_road_attrs "
            "FROM out_daas_zero_raw WHERE magnet_id = 'mag_lo'"
        ).fetchone()
        assert rc_row is not None and tuple(float(x) for x in rc_row) == (0.75, 1.45, 0.25, 0.125, 0.3333, 0.875)
        br_row = self.db.execute("SELECT affluence_tier, brand_score, is_chain FROM tmp_poi_brands_classified WHERE entity_id = 'poi_v3_delhaize'").fetchone()
        assert br_row == ("premium", 85.0, True)
        assert self.db.execute("SELECT entity_id, brand_wikidata FROM tmp_poi_wikidata").fetchall() == [("poi_v3_delhaize", "Q1184173")]
        assert "raw_" not in Path("executors/exec_build_daas_index_res12.py").read_text(encoding="utf-8")
