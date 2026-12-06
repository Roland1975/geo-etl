# tests/reg/super_entity/test_REG_SUPER_01_crossborder_l5_country_guard.py

from typing import List

from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestRegSuper01CrossborderL5CountryGuard(BaseGeoETLTest):
    """
    [REG-SUPER-01], [REG-DL-02] & [GLOBAL-ARC-50] Verifies OVERTURE Stage 50 L5 cross-border
    country guard, NULLIF(language_zone, '*') fallback down to L1, and sentinel div_hash_id = 0
    exclusion from ov_division_lookup.
    """

    def test_REG_SUPER_01_crossborder_l5_country_guard(self) -> None:
        register_core_spatial_udfs(self.db)
        self.config["global.metric_crs"] = "EPSG:3035"
        xs = [3924000, 3924600, 3925200, 3925800]
        c9s: List[int] = []
        c8s: List[int] = []
        wgs_lines: List[str] = []
        for x in xs:
            row = self.db.execute(
                f"SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT, "
                f"h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 8)::BIGINT, "
                f"ST_AsText(ST_Transform(ST_GeomFromText('LINESTRING({x} 3093000, {x + 10} 3093000)'), 'EPSG:3035', 'OGC:CRS84', true)) "
                f"FROM (SELECT ST_Transform(ST_Point({x + 5}, 3093000), 'EPSG:3035', 'OGC:CRS84', true) AS w)"
            ).fetchone()
            assert row is not None
            c9s.append(int(row[0]))
            c8s.append(int(row[1]))
            wgs_lines.append(str(row[2]))
        assert len(set(c9s)) == 4

        self.given_table(
            "raw_roads",
            {"id": "VARCHAR", "geometry": "GEOMETRY", "names": "STRUCT(primary VARCHAR)", "class": "VARCHAR", "subclass": "VARCHAR"},
            rows=[
                {"id": f"'{seg_id}'", "geometry": f"ST_GeomFromText('{ln}')", "names": f"{{'primary': '{seg_id}'}}", "class": "'residential'", "subclass": "'street'"}
                for seg_id, ln in zip(("seg_fr", "seg_be", "seg_nl", "seg_nodiv"), wgs_lines)
            ],
        )
        for empty_t in ("raw_lu", "raw_bl", "raw_ad", "raw_pl"):
            self.given_table(empty_t, {"id": "VARCHAR", "geometry": "GEOMETRY"}, [])

        self.given_table(
            "src_div_bridge",
            ParquetContractValidator.get_overture_division_bridge_contract(),
            rows=[
                {"h3_cell": f"{c9s[0]}::BIGINT", "parent_h3_cell": f"{c8s[0]}::BIGINT", "hierarchy_level": "1", "division_id": "'div_fr_l1'", "parent_division_id": "NULL", "subtype": "'country'", "country_iso2": "'FR'", "region_scope": "NULL", "language_zone": "'FR'", "name": "'France'", "name_fr": "'France'", "name_nl": "'Frankrijk'", "name_de": "'Frankreich'", "name_lb": "'Frankräich'", "name_local": "'France'"},
                {"h3_cell": f"{c9s[0]}::BIGINT", "parent_h3_cell": f"{c8s[0]}::BIGINT", "hierarchy_level": "4", "division_id": "'div_fr_l4'", "parent_division_id": "'div_fr_l1'", "subtype": "'locality'", "country_iso2": "'FR'", "region_scope": "'FR-HDF'", "language_zone": "'FR'", "name": "'Lille'", "name_fr": "'Lille'", "name_nl": "'Rijsel'", "name_de": "'Lille'", "name_lb": "'Lille'", "name_local": "'Lille'"},
                {"h3_cell": f"{c9s[1]}::BIGINT", "parent_h3_cell": f"{c8s[1]}::BIGINT", "hierarchy_level": "4", "division_id": "'div_be_l4'", "parent_division_id": "'div_be_l1'", "subtype": "'locality'", "country_iso2": "'BE'", "region_scope": "'BE-WAL'", "language_zone": "'FR'", "name": "'Arlon'", "name_fr": "'Arlon'", "name_nl": "'Aarlen'", "name_de": "'Arel'", "name_lb": "'Arel'", "name_local": "'Arlon'"},
                {"h3_cell": f"{c9s[2]}::BIGINT", "parent_h3_cell": f"{c8s[2]}::BIGINT", "hierarchy_level": "1", "division_id": "'div_nl_l1'", "parent_division_id": "NULL", "subtype": "'country'", "country_iso2": "'NL'", "region_scope": "NULL", "language_zone": "'NL'", "name": "'Nederland'", "name_fr": "'Pays-Bas'", "name_nl": "'Nederland'", "name_de": "'Niederlande'", "name_lb": "'Holland'", "name_local": "'Nederland'"},
                {"h3_cell": f"{c9s[2]}::BIGINT", "parent_h3_cell": f"{c8s[2]}::BIGINT", "hierarchy_level": "2", "division_id": "'div_nl_l2'", "parent_division_id": "'div_nl_l1'", "subtype": "'region'", "country_iso2": "'NL'", "region_scope": "'NL-ZE'", "language_zone": "'*'", "name": "'Zeeland'", "name_fr": "'Zélande'", "name_nl": "'Zeeland'", "name_de": "'Zeeland'", "name_lb": "'Zeeland'", "name_local": "'Zeeland'"},
            ],
        )

        self.given_table(
            "src_l5_contours",
            ParquetContractValidator.get_overture_division_contour_contract(metric_crs="EPSG:3035"),
            rows=[
                {"division_id": "'div_nl_l5_spill'", "parent_division_id": "'div_nl_l1'", "hierarchy_level": "5", "subtype": "'neighborhood'", "admin_level": "10", "country": "'NL'", "region": "'NL-NB'", "language_zone": "'NL'", "name": "'Spill NL'", "name_fr": "'Spill NL'", "name_nl": "'Spill NL'", "name_de": "'Spill NL'", "name_lb": "'Spill NL'", "name_local": "'Spill NL'", "local_type": "'neighborhood'", "geometry": f"ST_Multi(ST_GeomFromText('POLYGON(({xs[0] - 50} 3092950, {xs[0] + 60} 3092950, {xs[0] + 60} 3093050, {xs[0] - 50} 3093050, {xs[0] - 50} 3092950))'))::GEOMETRY('EPSG:3035')"},
                {"division_id": "'div_a_lu_l5'", "parent_division_id": "'div_lu_l1'", "hierarchy_level": "5", "subtype": "'neighborhood'", "admin_level": "10", "country": "'LU'", "region": "'LU-CA'", "language_zone": "'FR_DE_LB'", "name": "'Spill LU'", "name_fr": "'Spill LU'", "name_nl": "'Spill LU'", "name_de": "'Spill LU'", "name_lb": "'Spill LU'", "name_local": "'Spill LU'", "local_type": "'neighborhood'", "geometry": f"ST_Multi(ST_GeomFromText('POLYGON(({xs[1] - 50} 3092950, {xs[1] + 60} 3092950, {xs[1] + 60} 3093050, {xs[1] - 50} 3093050, {xs[1] - 50} 3092950))'))::GEOMETRY('EPSG:3035')"},
                {"division_id": "'div_be_l5'", "parent_division_id": "'div_be_l4'", "hierarchy_level": "5", "subtype": "'neighborhood'", "admin_level": "10", "country": "'BE'", "region": "'BE-WAL'", "language_zone": "'FR'", "name": "'Quartier Sud'", "name_fr": "'Quartier Sud'", "name_nl": "'Zuidwijk'", "name_de": "'Südviertel'", "name_lb": "'Quartier Sud'", "name_local": "'Quartier Sud'", "local_type": "'neighborhood'", "geometry": f"ST_Multi(ST_GeomFromText('POLYGON(({xs[1] - 50} 3092950, {xs[1] + 60} 3092950, {xs[1] + 60} 3093050, {xs[1] - 50} 3093050, {xs[1] - 50} 3092950))'))::GEOMETRY('EPSG:3035')"},
            ],
        )

        out_tables = {
            "ov_road_topology_res12": "ov_topo", "ov_road_magnets_res12": "ov_mag",
            "ov_building_3d_bosa_res12": "ov_b3d", "ov_division_lookup": "ov_div",
            "ov_highway_access_targets": "ov_hw", "ov_super_magnet_features": "ov_feat",
            "ov_magnet_bosa_stats_res12": "ov_stats", "ov_magnet_nuisances_res12": "ov_nuis",
        }
        OvertureMorphologyStoreProcessor(self.db, config=self.config).process_overture_morphology(
            {"transportation_segment": "raw_roads", "base_land_use": "raw_lu", "buildings_building": "raw_bl", "addresses_address": "raw_ad", "places_place": "raw_pl"},
            "src_div_bridge", {5: "src_l5_contours"}, None, out_tables,
        )

        fr_row = self.db.execute(
            "SELECT d.l5_id, d.country_iso2, d.language_zone, m.div_hash_id "
            "FROM ov_mag m JOIN ov_div d ON m.div_hash_id = d.div_hash_id WHERE m.segment_id = 'seg_fr' LIMIT 1"
        ).fetchone()
        assert fr_row is not None and fr_row[0] is None and fr_row[1] == "FR" and fr_row[2] == "FR" and int(fr_row[3]) != 0
        assert self.db.execute("SELECT COUNT(*) FROM ov_div WHERE country_iso2 = 'FR' AND language_zone = 'NL'").fetchone() == (0,)

        be_row = self.db.execute(
            "SELECT d.l5_id, d.country_iso2, d.language_zone, d.neighborhood_fr "
            "FROM ov_mag m JOIN ov_div d ON m.div_hash_id = d.div_hash_id WHERE m.segment_id = 'seg_be' LIMIT 1"
        ).fetchone()
        assert be_row == ("div_be_l5", "BE", "FR", "Quartier Sud")

        nl_row = self.db.execute(
            "SELECT d.country_iso2, d.language_zone "
            "FROM ov_mag m JOIN ov_div d ON m.div_hash_id = d.div_hash_id WHERE m.segment_id = 'seg_nl' LIMIT 1"
        ).fetchone()
        assert nl_row == ("NL", "NL")

        nodiv_hashes = [int(r[0]) for r in self.db.execute("SELECT DISTINCT div_hash_id FROM ov_mag WHERE segment_id = 'seg_nodiv'").fetchall()]
        assert nodiv_hashes == [0]
        empty_hash_row = self.db.execute("SELECT xxh64_int64_udf('||||')::BIGINT").fetchone()
        assert empty_hash_row is not None and int(empty_hash_row[0]) not in nodiv_hashes
        assert self.db.execute("SELECT COUNT(*) FROM ov_div WHERE div_hash_id = 0 OR COALESCE(l1_id, l2_id, l3_id, l4_id, l5_id) IS NULL").fetchone() == (0,)
        div_ids = [int(r[0]) for r in self.db.execute("SELECT div_hash_id FROM ov_div").fetchall()]
        assert len(div_ids) >= 3 and div_ids == sorted(div_ids)
