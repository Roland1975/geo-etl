# tests/reg/super_entity/test_REG_SUPER_01_crossborder_l5_country_guard.py

from typing import List

from core.logic_build_road_magnets_res12 import RoadMagnetsRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestRegSuper01CrossborderL5CountryGuard(BaseGeoETLTest):
    """
    [REG-SUPER-01], [REG-DL-02] & [GLOBAL-ARC-50] Verifies Stage 18 L5 cross-border
    country guard, NULLIF(language_zone, '*') fallback down to L1, and sentinel
    div_hash_id = 0 exclusion from division_lookup with PROBE_DIV_HASH_ZERO alert.
    """

    def test_REG_SUPER_01_crossborder_l5_country_guard(self) -> None:
        register_core_spatial_udfs(self.db)
        self.config["global.metric_crs"] = "EPSG:3035"
        self.config["build_road_magnets_res12.export_ascii_reports"] = True

        xs = [3924000, 3924600, 3925200, 3925800]
        c9s: List[int] = []
        c8s: List[int] = []
        for x in xs:
            row = self.db.execute(
                f"SELECT h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 9)::BIGINT, "
                f"h3_latlng_to_cell_udf(ST_Y(w), ST_X(w), 8)::BIGINT "
                f"FROM (SELECT ST_Transform(ST_Point({x + 5}, 3093000), 'EPSG:3035', 'OGC:CRS84', true) AS w)"
            ).fetchone()
            assert row is not None
            c9s.append(int(row[0]))
            c8s.append(int(row[1]))
        assert len(set(c9s)) == 4

        road_rows = [
            {
                "id": f"'{seg_id}_1'", "entity_id": f"'{seg_id}'", "has_name": "TRUE",
                "geometry": f"ST_Multi(ST_GeomFromText('LINESTRING({x} 3093000, {x + 10} 3093000)'))::GEOMETRY('EPSG:3035')",
                "theme": "'transportation'", "type": "'segment'",
                "misc": f"{{'name': '{seg_id}', 'name_fr': '{seg_id}', 'name_nl': '{seg_id}', 'class': 'residential', 'subclass': 'street'}}",
                "h3_cell": f"{c9}::BIGINT", "h3_res8": f"[{c8}]::BIGINT[]", "h3_res9": f"[{c9}]::BIGINT[]", "h3_res10": f"[{c9}]::BIGINT[]",
            }
            for seg_id, x, c9, c8 in zip(("seg_fr", "seg_be", "seg_nl", "seg_nodiv"), xs, c9s, c8s)
        ]
        self.given_master_table("src_roads", rows=road_rows, resolutions=[8, 9, 10], include_siblings=True, metric_crs="EPSG:3035")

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

        rep_dir = self.tmp_path / "rep18"
        RoadMagnetsRes12Processor(self.db, config=self.config).process_road_magnets_res12(
            "src_roads", "src_div_bridge", {5: "src_l5_contours"},
            "out_topo", "out_magnets", "out_div_lookup", "out_hw_targets", reports_out_dir=rep_dir,
        )

        # 1. Cross-border chimera rejected (FR L1/L4 + overlapping NL L5)
        fr_row = self.db.execute(
            "SELECT d.l5_id, d.country_iso2, d.language_zone, m.div_hash_id "
            "FROM out_magnets m JOIN out_div_lookup d ON m.div_hash_id = d.div_hash_id WHERE m.segment_id = 'seg_fr' LIMIT 1"
        ).fetchone()
        assert fr_row is not None and fr_row[0] is None and fr_row[1] == "FR" and fr_row[2] == "FR" and int(fr_row[3]) != 0
        chimera_cnt = self.db.execute("SELECT COUNT(*) FROM out_div_lookup WHERE country_iso2 = 'FR' AND language_zone = 'NL'").fetchone()
        assert chimera_cnt == (0,)

        # 2. Same-country L5 preserved over alphabetically earlier foreign L5 (BE vs LU)
        be_row = self.db.execute(
            "SELECT d.l5_id, d.country_iso2, d.language_zone, d.neighborhood_fr "
            "FROM out_magnets m JOIN out_div_lookup d ON m.div_hash_id = d.div_hash_id WHERE m.segment_id = 'seg_be' LIMIT 1"
        ).fetchone()
        assert be_row == ("div_be_l5", "BE", "FR", "Quartier Sud")

        # 3. NULLIF(language_zone, '*') fallback down to L1 (NL)
        nl_row = self.db.execute(
            "SELECT d.country_iso2, d.language_zone "
            "FROM out_magnets m JOIN out_div_lookup d ON m.div_hash_id = d.div_hash_id WHERE m.segment_id = 'seg_nl' LIMIT 1"
        ).fetchone()
        assert nl_row == ("NL", "NL")

        # 4. No-division cell -> div_hash_id = 0, excluded from division_lookup, Z-Order ASC & PROBE_DIV_HASH_ZERO WARN
        nodiv_hashes = [int(r[0]) for r in self.db.execute("SELECT DISTINCT div_hash_id FROM out_magnets WHERE segment_id = 'seg_nodiv'").fetchall()]
        assert nodiv_hashes == [0]
        empty_hash_row = self.db.execute("SELECT xxh64_int64_udf('||||')::BIGINT").fetchone()
        assert empty_hash_row is not None and int(empty_hash_row[0]) not in nodiv_hashes
        bad_lookup = self.db.execute(
            "SELECT COUNT(*) FROM out_div_lookup WHERE div_hash_id = 0 OR COALESCE(l1_id, l2_id, l3_id, l4_id, l5_id) IS NULL"
        ).fetchone()
        assert bad_lookup == (0,)
        div_ids = [int(r[0]) for r in self.db.execute("SELECT div_hash_id FROM out_div_lookup").fetchall()]
        assert len(div_ids) >= 3 and div_ids == sorted(div_ids)

        rep_txt = (rep_dir / "reports" / "01_report_road_topology_and_divisions.txt").read_text(encoding="utf-8")
        assert "PROBE_DIV_HASH_ZERO" in rep_txt and "magnets_with_div_hash_0=" in rep_txt and "WARN" in rep_txt
        assert "magnets_with_div_hash_0=0" not in rep_txt
