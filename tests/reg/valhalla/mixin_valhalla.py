# tests/reg/valhalla/mixin_valhalla.py
# VERSION ID: 04

from pathlib import Path
from typing import Any, Dict, Tuple
import h3
import shapely.geometry
import shapely.wkb

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_backprop_tt_edges_res12 import run as run_backprop_tt_edges_res12
from executors.exec_prep_origins_res11 import run as run_prep_origins_res11
from executors.exec_prep_targets_0d_point import run as run_prep_targets_0d_point
from executors.exec_prep_targets_1d_line import run as run_prep_targets_1d_line
from executors.exec_prep_targets_2d_multi_street import (
    run as run_prep_targets_2d_multi_street,
)
from executors.exec_prep_targets_2d_single_street import (
    run as run_prep_targets_2d_single_street,
)
from executors.exec_probe_regional_macro_routes import (
    run as run_probe_regional_macro_routes,
)
from executors.exec_route_valhalla_sparse_res11 import (
    run as run_route_valhalla_sparse_res11,
)
from tests.base_test import BaseValhallaTest


class ValhallaSuiteMixin(BaseValhallaTest):
    """[REG-VAL-04..06] & [GLOBAL-ARC-28] Shared fixtures for Valhalla routing, origins, and hull tests[cite: 1]."""

    @staticmethod
    def sample_hull_profiles_config() -> Dict[str, Any]:
        return {
            "smooth_isochrones.isochrone_hull_profiles": {
                "auto": {
                    5: {"method": "concave", "ratio": 0.15, "tolerance": 25.0},
                    10: {"method": "concave", "ratio": 0.05, "tolerance": 25.0},
                },
                "transit": {
                    15: {"method": "convex"},
                    30: {"method": "concave", "ratio": 0.05, "tolerance": 25.0},
                },
            }
        }

    @staticmethod
    def build_u_shape_multipolygon() -> Tuple[shapely.geometry.MultiPolygon, bytes]:
        squares = []
        for x in range(650000, 656000, 1000):
            for y in range(660000, 670000, 1000):
                if 652000 <= x < 654000 and y >= 663000:
                    continue
                squares.append(shapely.geometry.box(x, y, x + 1000, y + 1000))
        u_shape = shapely.geometry.MultiPolygon(squares)
        return u_shape, shapely.wkb.dumps(u_shape)

    def verify_prep_stages_30_to_34(
        self, run_dir: Path, c12_a: int, c12_b: int, c9: int, c8: int
    ) -> None:
        """[REG-VAL-05] Validates DAG stages 30 -> 31 -> 32 -> 33 -> 34 and their Parquet/ASCII reports."""
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        raw_c = lat_fn(50.8180, 4.3650, 12)
        c12_c = raw_c if isinstance(raw_c, int) else int(raw_c, 16)
        r11_a = parent_fn(hex(c12_a)[2:], 11)
        r11_c = parent_fn(hex(c12_c)[2:], 11)
        c11_a = r11_a if isinstance(r11_a, int) else int(r11_a, 16)
        c11_c = r11_c if isinstance(r11_c, int) else int(r11_c, 16)

        ent_dir = get_stage_run_dir(self.config, run_dir, "build_entity_store")
        flt_dir = get_stage_run_dir(self.config, run_dir, "filter_entity_store")
        rm_dir = get_stage_run_dir(self.config, run_dir, "build_road_magnets_res12")
        snap_dir = get_stage_run_dir(self.config, run_dir, "snap_facade_entities_res12")
        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        for d in (ent_dir, flt_dir, rm_dir, snap_dir, daas_dir):
            d.mkdir(parents=True, exist_ok=True)

        ln_a = "ST_Multi(ST_GeomFromText('LINESTRING(649000 665000, 649010 665000)'))::GEOMETRY('EPSG:3812')"
        ln_a2 = "ST_Multi(ST_GeomFromText('LINESTRING(649010 665000, 649020 665000)'))::GEOMETRY('EPSG:3812')"
        ln_b = "ST_Multi(ST_GeomFromText('LINESTRING(649000 665020, 649020 665020)'))::GEOMETRY('EPSG:3812')"
        self.given_table(
            "mock_p30_topo",
            ParquetContractValidator.get_road_topology_res12_contract(),
            [
                {"h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "segment_id": "'seg_a'", "street_fr": "'Rue A'", "street_norm_fr": "'rue_a'", "road_class": "'primary'", "class_prio": "1::SMALLINT", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "dist_to_cell_center_m": "2.0", "geometry": ln_a},
                {"h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "segment_id": "'seg_a2'", "street_fr": "'Rue A'", "street_norm_fr": "'rue_a'", "road_class": "'secondary'", "class_prio": "2::SMALLINT", "flow_direction": "'ONEWAY_FWD'", "is_true_intersection": "FALSE", "dist_to_cell_center_m": "8.0", "geometry": ln_a2},
                {"h3_res12": f"{c12_c}::BIGINT", "h3_res11": f"{c11_c}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "segment_id": "'seg_b'", "street_fr": "'Rue B'", "street_norm_fr": "'rue_b'", "road_class": "'secondary'", "class_prio": "2::SMALLINT", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "dist_to_cell_center_m": "3.0", "geometry": ln_b},
            ],
        )
        self.db.execute(f"COPY mock_p30_topo TO '{(rm_dir / 'road_topology_res12.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_mag_idx TO '{(daas_dir / 'super_magnet_index.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p32_hw",
            ParquetContractValidator.get_highway_access_targets_contract(),
            [
                {"target_res12": f"{c12_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_slug": "'highway_motorway_onramp'", "entity_id": "'onramp_1'", "x_3812": "649005.0", "y_3812": "665000.0", "lon": "4.355", "lat": "50.812"},
                {"target_res12": f"{c12_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_slug": "'highway_motorway_axis'", "entity_id": "'axis_ok'", "x_3812": "649010.0", "y_3812": "665000.0", "lon": "4.355", "lat": "50.812"},
                {"target_res12": f"{c12_c}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_slug": "'highway_motorway_axis'", "entity_id": "'axis_viaduct'", "x_3812": "651000.0", "y_3812": "667000.0", "lon": "4.380", "lat": "50.830"},
            ],
        )
        self.db.execute(f"COPY mock_p32_hw TO '{(rm_dir / 'highway_access_targets.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p31_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'th_valid'", "entity_role": "'POI'", "primary_cat": "'government_office'", "secondary_cat": "'town_hall'", "tuple_slug": "'poi_government_office__town_hall'", "name_fr": "'Maison Communale d Uccle'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "dist_facade_m": "4.0", "x_3812": "649005.0", "y_3812": "665000.0", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'th_bogus'", "entity_role": "'POI'", "primary_cat": "'government_office'", "secondary_cat": "'town_hall'", "tuple_slug": "'poi_government_office__town_hall'", "name_fr": "'Commune de Bruxelles'", "has_name": "TRUE", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "dist_facade_m": "5.0", "x_3812": "649015.0", "y_3812": "665000.0", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'hosp_bogus'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "name_fr": "'Clinique Dentaire Smile'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "dist_facade_m": "3.0", "x_3812": "649005.0", "y_3812": "665000.0", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'hosp_valid'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "name_fr": "'Hopital Saint-Pierre'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "dist_facade_m": "3.0", "x_3812": "649005.0", "y_3812": "665000.0", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'bld_school_1'", "entity_role": "'BUILDING'", "primary_cat": "'education'", "secondary_cat": "'school'", "tuple_slug": "'bld_education__school'", "name_fr": "'Ecole Uccle'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT"},
                {"entity_id": "'lu_park_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "name_fr": "'Parc Brugmann'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT"},
            ],
        )
        self.db.execute(f"COPY mock_p31_feat TO '{(snap_dir / 'super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")

        c_ent = ParquetContractValidator.get_clipped_schema_contract([12])
        self.given_table(
            "mock_p33_bld", c_ent,
            [{"id": "'bld_school_1'", "entity_id": "'bld_school_1'", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((649000 664980, 649010 664980, 649010 664990, 649000 664990, 649000 664980))'))::GEOMETRY('EPSG:3812')"}],
        )
        self.db.execute(f"COPY mock_p33_bld TO '{(ent_dir / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_p33_bld TO '{(flt_dir / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p34_lu", c_ent,
            [{"id": "'lu_park_1'", "entity_id": "'lu_park_1'", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((649000 665002, 649020 665002, 649020 665018, 649000 665018, 649000 665002))'))::GEOMETRY('EPSG:3812')"}],
        )
        self.db.execute(f"COPY mock_p34_lu TO '{(flt_dir / 'base_land_use.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p33_addr", c_ent,
            [
                {"id": "'addr_ok'", "entity_id": "'addr_ok'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649005 664992)'))::GEOMETRY('EPSG:3812')"},
                {"id": "'addr_far'", "entity_id": "'addr_far'", "geometry": "ST_Multi(ST_GeomFromText('POINT(649005 665016)'))::GEOMETRY('EPSG:3812')"},
            ],
        )
        self.db.execute(f"COPY mock_p33_addr TO '{(flt_dir / 'addresses_address.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p34_seg", c_ent,
            [{"id": "'seg_p1'", "entity_id": "'seg_p1'", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(649005 665000, 649005 665005)'))::GEOMETRY('EPSG:3812')"}],
        )
        self.db.execute(f"COPY mock_p34_seg TO '{(flt_dir / 'transportation_segment.parquet').as_posix()}' (FORMAT PARQUET)")

        p30_dir = get_stage_run_dir(self.config, run_dir, "prep_origins_res11")
        run_prep_origins_res11(self.config, run_dir, "prep_origins_res11", {"build_road_magnets_res12": rm_dir, "build_daas_index_res12": daas_dir})
        run_prep_targets_0d_point(self.config, run_dir, "prep_targets_0d_point", {"build_road_magnets_res12": rm_dir, "snap_facade_entities_res12": snap_dir, "prep_origins_res11": p30_dir})
        run_prep_targets_1d_line(self.config, run_dir, "prep_targets_1d_line", {"build_road_magnets_res12": rm_dir, "prep_origins_res11": p30_dir})
        deps_2d = {"build_entity_store": ent_dir, "filter_entity_store": flt_dir, "build_road_magnets_res12": rm_dir, "snap_facade_entities_res12": snap_dir, "prep_origins_res11": p30_dir}
        run_prep_targets_2d_single_street(self.config, run_dir, "prep_targets_2d_single_street", deps_2d)
        run_prep_targets_2d_multi_street(self.config, run_dir, "prep_targets_2d_multi_street", deps_2d)

        t0d_pq = get_stage_run_dir(self.config, run_dir, "prep_targets_0d_point") / "targets_0d_point_res11.parquet"
        t1d_pq = get_stage_run_dir(self.config, run_dir, "prep_targets_1d_line") / "targets_1d_line_res11.parquet"
        t2d_s1_pq = get_stage_run_dir(self.config, run_dir, "prep_targets_2d_single_street") / "targets_2d_single_street.parquet"
        t2d_sn_pq = get_stage_run_dir(self.config, run_dir, "prep_targets_2d_multi_street") / "targets_2d_multi_street.parquet"
        ids_0d = {r[0] for r in self.db.execute(f"SELECT entity_id FROM read_parquet('{t0d_pq.as_posix()}')").fetchall()}
        assert ids_0d == {"th_valid", "hosp_valid"}
        ids_1d = {r[0] for r in self.db.execute(f"SELECT entity_id FROM read_parquet('{t1d_pq.as_posix()}')").fetchall()}
        assert "axis_viaduct" not in ids_1d and {"onramp_1", "axis_ok"}.issubset(ids_1d)
        r_s1 = self.db.execute(f"SELECT entity_id, n_adjacent_streets, has_true_bosa_door, tier_rule FROM read_parquet('{t2d_s1_pq.as_posix()}')").fetchone()
        assert r_s1 == ("bld_school_1", 1, True, "R1_1_AT_RES11")
        r_sn = self.db.execute(f"SELECT entity_id, n_adjacent_streets, has_path_crossing FROM read_parquet('{t2d_sn_pq.as_posix()}')").fetchone()
        assert r_sn == ("lu_park_1", 2, True)

    def verify_routing_stages_35_to_37(self, run_dir: Path) -> None:
        """[REG-VAL-05] Validates DAG stages 35 -> 36 -> 37 and their GeoParquets + ASCII reports."""
        p30 = get_stage_run_dir(self.config, run_dir, "prep_origins_res11")
        p31 = get_stage_run_dir(self.config, run_dir, "prep_targets_0d_point")
        p32 = get_stage_run_dir(self.config, run_dir, "prep_targets_1d_line")
        p33 = get_stage_run_dir(self.config, run_dir, "prep_targets_2d_single_street")
        p34 = get_stage_run_dir(self.config, run_dir, "prep_targets_2d_multi_street")
        p35 = get_stage_run_dir(self.config, run_dir, "route_valhalla_sparse_res11")
        p36 = get_stage_run_dir(self.config, run_dir, "probe_regional_macro_routes")
        p37 = get_stage_run_dir(self.config, run_dir, "backprop_tt_edges_res12")
        deps_30_34 = {
            "prep_origins_res11": p30,
            "prep_targets_0d_point": p31,
            "prep_targets_1d_line": p32,
            "prep_targets_2d_single_street": p33,
            "prep_targets_2d_multi_street": p34,
        }
        run_route_valhalla_sparse_res11(self.config, run_dir, "route_valhalla_sparse_res11", deps_30_34)
        run_probe_regional_macro_routes(self.config, run_dir, "probe_regional_macro_routes", deps_30_34)
        deps_37 = {**deps_30_34, "route_valhalla_sparse_res11": p35, "probe_regional_macro_routes": p36}
        run_backprop_tt_edges_res12(self.config, run_dir, "backprop_tt_edges_res12", deps_37)

        pq_35 = p35 / "sparse_edges_res11.parquet"
        pq_36_mac = p36 / "macro_edges_res9.parquet"
        pq_36_prb = p36 / "transit_hub_probes_res9.parquet"
        pq_37 = p37 / "res12_tt_edges.parquet"
        assert pq_35.exists() and pq_36_mac.exists() and pq_36_prb.exists() and pq_37.exists()
        assert (p35 / "reports/01_report_valhalla_sparse_and_shortcircuits.txt").exists()
        assert (p36 / "reports/01_report_macro_routes_and_transit_probes.txt").exists()
        assert (p37 / "reports/01_report_backprop_res12_and_modes.txt").exists()
        assert ParquetContractValidator.validate_file(self.db, pq_35, ParquetContractValidator.get_sparse_edges_res11_contract(), require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, pq_36_mac, ParquetContractValidator.get_macro_edges_res9_contract(), require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, pq_36_prb, ParquetContractValidator.get_transit_hub_probes_res9_contract(), require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, pq_37, ParquetContractValidator.get_tt_edges_res12_contract(), require_misc=False)
        r35 = self.db.execute(f"SELECT COUNT(*), BOOL_OR(is_short_circuit_d0) FROM read_parquet('{pq_35.as_posix()}')").fetchone()
        assert r35 is not None and int(r35[0]) > 0 and bool(r35[1]) is True
        modes_37 = {r[0] for r in self.db.execute(f"SELECT DISTINCT mode FROM read_parquet('{pq_37.as_posix()}')").fetchall()}
        assert {"pedestrian", "transit", "auto"}.issubset(modes_37)
