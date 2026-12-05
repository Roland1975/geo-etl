# tests/reg/valhalla/mixin_valhalla.py

from pathlib import Path
import h3

from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_v3_layout import (
    format_h3_res6_v3_partition_filename,
    resolve_valhalla_v3_cache_paths,
)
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
from tests.base_test import BaseValhallaTest


class ValhallaSuiteMixin(BaseValhallaTest):
    """[REG-VAL-05] & [GLOBAL-ARC-28] Shared fixtures for Valhalla routing, origins, and target preparation tests."""

    def verify_prep_stages_30_to_34(
        self, run_dir: Path, c12_a: int, c12_b: int, c9: int, c8: int
    ) -> None:
        """[REG-VAL-05] Validates DAG stages 30 -> 31 -> 32 -> 33 -> 34 and their Parquet/ASCII reports."""
        self.config["global.metric_crs"] = "EPSG:3035"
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

        ln_a = "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093000, 3924010 3093000)'))::GEOMETRY('EPSG:3035')"
        ln_a2 = "ST_Multi(ST_GeomFromText('LINESTRING(3924010 3093000, 3924020 3093000)'))::GEOMETRY('EPSG:3035')"
        ln_b = "ST_Multi(ST_GeomFromText('LINESTRING(3924000 3093020, 3924020 3093020)'))::GEOMETRY('EPSG:3035')"
        self.given_table(
            "mock_p30_topo",
            ParquetContractValidator.get_road_topology_res12_contract(metric_crs="EPSG:3035"),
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
                {"target_res12": f"{c12_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_slug": "'highway_motorway_onramp'", "entity_id": "'onramp_1'", "x_3812": "3924005.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"target_res12": f"{c12_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_slug": "'highway_motorway_axis'", "entity_id": "'axis_ok'", "x_3812": "3924010.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"target_res12": f"{c12_c}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_slug": "'highway_motorway_axis'", "entity_id": "'axis_viaduct'", "x_3812": "3926000.0", "y_3812": "3095000.0", "lon": "4.380", "lat": "50.830"},
            ],
        )
        self.db.execute(f"COPY mock_p32_hw TO '{(rm_dir / 'highway_access_targets.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p31_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'th_valid'", "entity_role": "'POI'", "primary_cat": "'government_office'", "secondary_cat": "'town_hall'", "tuple_slug": "'poi_government_office__town_hall'", "name_fr": "'Maison Communale d Uccle'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "dist_facade_m": "4.0", "x_3812": "3924005.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'th_bogus'", "entity_role": "'POI'", "primary_cat": "'government_office'", "secondary_cat": "'town_hall'", "tuple_slug": "'poi_government_office__town_hall'", "name_fr": "'Commune de Bruxelles'", "has_name": "TRUE", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "dist_facade_m": "5.0", "x_3812": "3924015.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'hosp_bogus'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "name_fr": "'Clinique Dentaire Smile'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "dist_facade_m": "3.0", "x_3812": "3924005.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'hosp_valid'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "name_fr": "'Hopital Saint-Pierre'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "dist_facade_m": "3.0", "x_3812": "3924005.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"entity_id": "'bld_school_1'", "entity_role": "'BUILDING'", "primary_cat": "'education'", "secondary_cat": "'school'", "tuple_slug": "'bld_education__school'", "name_fr": "'Ecole Uccle'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT"},
                {"entity_id": "'lu_park_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "name_fr": "'Parc Brugmann'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT"},
                {"entity_id": "'lu_park_2'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "name_fr": "'Parc Sans Sentier'", "has_name": "TRUE", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT"},
            ],
        )
        self.db.execute(f"COPY mock_p31_feat TO '{(snap_dir / 'super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")

        c_ent = ParquetContractValidator.get_clipped_schema_contract([12], metric_crs="EPSG:3035")
        self.given_table(
            "mock_p33_bld", c_ent,
            [{"id": "'bld_school_1'", "entity_id": "'bld_school_1'", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924000 3092980, 3924010 3092980, 3924010 3092990, 3924000 3092990, 3924000 3092980))'))::GEOMETRY('EPSG:3035')"}],
        )
        self.db.execute(f"COPY mock_p33_bld TO '{(ent_dir / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_p33_bld TO '{(flt_dir / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p34_lu", c_ent,
            [
                {"id": "'lu_park_1'", "entity_id": "'lu_park_1'", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924000 3093002, 3925300 3093002, 3925300 3093010, 3924000 3093010, 3924000 3093002))'))::GEOMETRY('EPSG:3035')"},
                {"id": "'lu_park_2'", "entity_id": "'lu_park_2'", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((3924012 3093008, 3926612 3093008, 3926612 3093012, 3924012 3093012, 3924012 3093008))'))::GEOMETRY('EPSG:3035')"},
            ],
        )
        self.db.execute(f"COPY mock_p34_lu TO '{(flt_dir / 'base_land_use.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p33_addr", c_ent,
            [
                {"id": "'addr_ok'", "entity_id": "'addr_ok'", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924005 3092992)'))::GEOMETRY('EPSG:3035')"},
                {"id": "'addr_far'", "entity_id": "'addr_far'", "geometry": "ST_Multi(ST_GeomFromText('POINT(3924005 3093016)'))::GEOMETRY('EPSG:3035')"},
            ],
        )
        self.db.execute(f"COPY mock_p33_addr TO '{(flt_dir / 'addresses_address.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p34_seg", c_ent,
            [{"id": "'seg_p1'", "entity_id": "'seg_p1'", "geometry": "ST_Multi(ST_GeomFromText('LINESTRING(3924005 3093000, 3924005 3093005)'))::GEOMETRY('EPSG:3035')"}],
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
        r_sn_rows = self.db.execute(
            f"SELECT entity_id, n_adjacent_streets, has_path_crossing FROM read_parquet('{t2d_sn_pq.as_posix()}') ORDER BY entity_id ASC, has_path_crossing DESC"
        ).fetchall()
        assert [r for r in r_sn_rows if r[0] == "lu_park_1"] == [("lu_park_1", 2, True)]
        p2_rows = [r for r in r_sn_rows if r[0] == "lu_park_2"]
        assert len(p2_rows) == 2 and all(r == ("lu_park_2", 2, False) for r in p2_rows)

    def verify_routing_stages_35_to_37(self, run_dir: Path) -> None:
        """[REG-VAL-05] Materializes INFRA v3 H3 Res 6 pillars and runs Zero-HTTP Stage 37 backpropagation."""
        p30, p31, p32, p33, p34, p37 = (
            get_stage_run_dir(self.config, run_dir, s)
            for s in ("prep_origins_res11", "prep_targets_0d_point", "prep_targets_1d_line", "prep_targets_2d_single_street", "prep_targets_2d_multi_street", "backprop_tt_edges_res12")
        )
        deps_30_34 = {"prep_origins_res11": p30, "prep_targets_0d_point": p31, "prep_targets_1d_line": p32, "prep_targets_2d_single_street": p33, "prep_targets_2d_multi_street": p34}
        orig_rows = self.db.execute(f"SELECT DISTINCT origin_res11::BIGINT, h3_res9::BIGINT FROM read_parquet('{(p30 / 'origins_res11.parquet').as_posix()}')").fetchall()
        tgt_r11 = {int(r[0]) for pq_p, col in ((p31 / "targets_0d_point_res11.parquet", "target_res11"), (p32 / "targets_1d_line_res11.parquet", "target_res11"), (p33 / "targets_2d_single_street.parquet", "target_node_id"), (p34 / "targets_2d_multi_street.parquet", "target_node_id")) if pq_p.exists() for r in self.db.execute(f"SELECT DISTINCT {col}::BIGINT FROM read_parquet('{pq_p.as_posix()}')").fetchall()}
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        tiles = sorted({str(parent_fn(f"{int(o):x}", 6)) for o, _ in orig_rows})
        self.config["global.pinned_res6_scope"] = ",".join(tiles)
        v3p = resolve_valhalla_v3_cache_paths(self.config)
        for dk in ("edges_res11_dir", "macro_edges_res9_dir", "transit_probes_res9_dir"):
            Path(v3p[dk]).mkdir(parents=True, exist_ok=True)
        for idx_t, tile_hex in enumerate(tiles):
            tile_origs = [(int(o), int(r9)) for o, r9 in orig_rows if str(parent_fn(f"{int(o):x}", 6)) == tile_hex]
            sp_rows = [{"origin_res11": o, "target_res11": t, "mode": f"'{m}'", "travel_time_sec": 120, "network_dist_m": 150} for o, _ in sorted(set(tile_origs)) for t in sorted(tgt_r11) for m in ("auto", "bicycle", "pedestrian") if o != t]
            mc_rows = [{"parent_res9": r9, "target_res11": t, "mode": f"'{m}'", "travel_time_sec": 150, "network_dist_m": 200} for r9 in sorted({r9 for _, r9 in tile_origs}) for t in sorted(tgt_r11) for m in ("auto", "bicycle", "pedestrian")]
            pr_rows = [{"parent_res9": r9, "hub_res11": o, "tt_transit_hub_s": 600, "tt_auto_hub_s": 600, "tc_vs_car_ratio": 1.0, "d_auto_m": 5000} for r9, o in sorted({r9: o for o, r9 in tile_origs}.items())]
            p_sp = self.given_parquet(f"v3_m_sp_{idx_t}", ParquetContractValidator.get_valhalla_edges_res11_cache_contract(), sp_rows, filename=f"v3_m_sp_{idx_t}.parquet")
            p_mc = self.given_parquet(f"v3_m_mc_{idx_t}", ParquetContractValidator.get_valhalla_macro_edges_res9_cache_contract(), mc_rows, filename=f"v3_m_mc_{idx_t}.parquet")
            p_pr = self.given_parquet(f"v3_m_pr_{idx_t}", ParquetContractValidator.get_valhalla_transit_probes_res9_cache_contract(), pr_rows, filename=f"v3_m_pr_{idx_t}.parquet")
            (Path(v3p["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "edges_res11", str(v3p["osm_graph_hash"]))).write_bytes(p_sp.read_bytes())
            (Path(v3p["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "macro_edges_res9", str(v3p["osm_graph_hash"]))).write_bytes(p_mc.read_bytes())
            (Path(v3p["transit_probes_res9_dir"]) / format_h3_res6_v3_partition_filename(tile_hex, "transit_probes_res9", str(v3p["gtfs_bundle_hash"]))).write_bytes(p_pr.read_bytes())
        run_backprop_tt_edges_res12(self.config, run_dir, "backprop_tt_edges_res12", deps_30_34)
        pq_37 = p37 / "res12_tt_edges.parquet"
        assert pq_37.exists() and (p37 / "reports/01_report_backprop_res12_and_modes.txt").exists()
        assert ParquetContractValidator.validate_file(self.db, pq_37, ParquetContractValidator.get_tt_edges_res12_contract(), require_misc=False)
        modes_37 = {r[0] for r in self.db.execute(f"SELECT DISTINCT mode FROM read_parquet('{pq_37.as_posix()}')").fetchall()}
        assert {"pedestrian", "transit", "auto"}.issubset(modes_37)
