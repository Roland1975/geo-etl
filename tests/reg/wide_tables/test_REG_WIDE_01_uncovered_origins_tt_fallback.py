# tests/reg/wide_tables/test_REG_WIDE_01_uncovered_origins_tt_fallback.py

from unittest.mock import patch
import h3.api.basic_int as h3_int

from core.logic_build_wide_feature_table_res12 import WideFeatureTableRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import format_h3_res6_partition_filename, get_stage_run_dir, resolve_valhalla_cache_paths
from executors.exec_build_wide_feature_table_res12 import run as run_build_wide_feature_table_res12
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide01UncoveredOriginsTtFallback(WideTablesSuiteMixin, BaseGeoETLTest):
    """
    [REG-WIDE-01] & [REG-VAL-12] Validates Stage 52 selective fallback to res12_tt_edges for out-of-halo
    uncovered origins across 4 modes (Res 9 + Res 8 auto), np.maximum merge, zero-overhead when uncov=0,
    and graceful degradation when res12_tt_edges is absent.
    """

    def test_REG_WIDE_01_uncovered_origins_tt_fallback(self) -> None:
        self.config["global.export_parquet"] = True
        self.config["global.metric_crs"] = "EPSG:3035"
        self.config["global.active_toi"] = "test_ooh"
        self.config["global.active_gtfs_profile"] = "benelux_fr_de__gtfs_peak"
        self.config["global.valhalla_cache_dir"] = (self.tmp_path / "w12_ooh_iso_cache").as_posix()
        self.config["build_wide_feature_table_res12.use_isochrones_res9_mask"] = True
        morph_dir, _ = self.init_overture_v3_dirs("ov_ooh")

        # Intra-halo covered cell (Brussels) and out-of-halo uncovered cell (Groesbeek NE corner of P3_A1)
        c12_in, c11_in, c9_in, c8_in, mag_in_hex = self.resolve_h3_hierarchy(50.812, 4.355)
        c12_out, c11_out, c9_out, c8_out, mag_out_hex = self.resolve_h3_hierarchy(51.78291, 5.93787)
        c9_out_nbr = int(next(iter(h3_int.grid_ring(c9_out, 1))))
        c12_out_nbr = int(h3_int.cell_to_center_child(c9_out_nbr, 12))
        c11_out_nbr = int(h3_int.cell_to_parent(c12_out_nbr, 11))
        mag_out_nbr_hex = hex(c12_out_nbr)[2:]

        run_dir, dirs = self.create_wide_stage_dirs(
            "ISO_WIDE_OOH_FALLBACK", ("build_daas_index_res12", "backprop_tt_edges_res12")
        )
        daas_dir, bp_dir = dirs["build_daas_index_res12"], dirs["backprop_tt_edges_res12"]

        idx_in_row = {
            "magnet_id": f"'{mag_in_hex}'", "h3_res12": f"{c12_in}::BIGINT", "h3_res11": f"{c11_in}::BIGINT",
            "h3_res9": f"{c9_in}::BIGINT", "h3_res8": f"{c8_in}::BIGINT", "anchor_res11_h3_res12": f"{c12_in}::BIGINT",
            "anchor_res9_h3_res12": f"{c12_in}::BIGINT", "div_hash_id": "42::BIGINT", "segment_id": "'seg_in'",
            "road_class": "'secondary'", "road_subclass": "'street'", "has_tram": "TRUE", "has_bus": "TRUE",
            "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT", "n_bosa_units": "2::SMALLINT",
            "n_addresses": "2::SMALLINT", "n_pois": "1::SMALLINT",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')",
        }
        idx_out_row = {
            "magnet_id": f"'{mag_out_hex}'", "h3_res12": f"{c12_out}::BIGINT", "h3_res11": f"{c11_out}::BIGINT",
            "h3_res9": f"{c9_out}::BIGINT", "h3_res8": f"{c8_out}::BIGINT", "anchor_res11_h3_res12": f"{c12_out}::BIGINT",
            "anchor_res9_h3_res12": f"{c12_out}::BIGINT", "div_hash_id": "99::BIGINT", "segment_id": "'seg_out'",
            "road_class": "'tertiary'", "road_subclass": "'street'", "has_tram": "FALSE", "has_bus": "FALSE",
            "n_buildings": "1::SMALLINT", "n_house_numbers": "1::SMALLINT", "n_bosa_units": "1::SMALLINT",
            "n_addresses": "1::SMALLINT", "n_pois": "0::SMALLINT",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(4041000 3194000)'))::GEOMETRY('EPSG:3035')",
        }
        idx_contract = ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035")
        self.write_contract_parquet("mock_ooh_idx", idx_contract, [idx_in_row, idx_out_row], daas_dir / "super_magnet_index.parquet")
        self.write_contract_parquet(
            "mock_ooh_feat",
            ParquetContractValidator().get_contract("ov_super_magnet_features"),
            [
                {"entity_id": "'poi_in'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "magnet_id": f"'{mag_in_hex}'", "magnet_ids": f"['{mag_in_hex}']::VARCHAR[]", "h3_res12": f"{c12_in}::BIGINT", "h3_res11": f"{c11_in}::BIGINT", "h3_res9": f"{c9_in}::BIGINT"},
                {"entity_id": "'poi_out_nbr'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "magnet_id": f"'{mag_out_nbr_hex}'", "magnet_ids": f"['{mag_out_nbr_hex}']::VARCHAR[]", "h3_res12": f"{c12_out_nbr}::BIGINT", "h3_res11": f"{c11_out_nbr}::BIGINT", "h3_res9": f"{c9_out_nbr}::BIGINT"},
                {"entity_id": "'park_out_local'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{mag_out_hex}'", "magnet_ids": f"['{mag_out_hex}']::VARCHAR[]", "h3_res12": f"{c12_out}::BIGINT", "h3_res11": f"{c11_out}::BIGINT", "h3_res9": f"{c9_out}::BIGINT"},
            ],
            morph_dir / "ov_super_magnet_features.parquet",
        )
        self.write_contract_parquet(
            "mock_ooh_edges",
            ParquetContractValidator.get_tt_edges_res12_contract(),
            [
                {"origin_res12": f"{c12_out}::BIGINT", "target_res12": f"{c12_out_nbr}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "240::SMALLINT", "network_dist_m": "300"},
                {"origin_res12": f"{c12_out}::BIGINT", "target_res12": f"{c12_out_nbr}::BIGINT", "mode": "'bicycle'", "travel_time_sec": "240::SMALLINT", "network_dist_m": "1000"},
                {"origin_res12": f"{c12_out}::BIGINT", "target_res12": f"{c12_out_nbr}::BIGINT", "mode": "'transit'", "travel_time_sec": "600::SMALLINT", "network_dist_m": "2000"},
                {"origin_res12": f"{c12_out}::BIGINT", "target_res12": f"{c12_out_nbr}::BIGINT", "mode": "'auto'", "travel_time_sec": "240::SMALLINT", "network_dist_m": "1500"},
                {"origin_res12": f"{c12_in}::BIGINT", "target_res12": f"{c12_out_nbr}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "200"},
            ],
            bp_dir / "res12_tt_edges.parquet",
        )

        # Isochrone partition exists ONLY for c6_in (c6_out is out-of-halo)
        c6_in_hex = f"{h3_int.cell_to_parent(c9_in, 6):x}"
        ci_iso = resolve_valhalla_cache_paths(self.config)
        iso_part = ci_iso["isochrones_res9_dir"] / format_h3_res6_partition_filename(c6_in_hex, "isochrones_res9", str(ci_iso["gtfs_bundle_hash"]))
        iso_part.parent.mkdir(parents=True, exist_ok=True)
        self.write_contract_parquet(
            "mock_ooh_iso",
            ParquetContractValidator.get_valhalla_isochrones_res9_contract(),
            [
                {"origin_h3": f"{c9_in}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_in}::BIGINT", "mode": "'pedestrian'", "min_contour_min": "5::SMALLINT"},
                {"origin_h3": f"{c9_in}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_in}::BIGINT", "mode": "'bicycle'", "min_contour_min": "5::SMALLINT"},
                {"origin_h3": f"{c9_in}::BIGINT", "origin_res": "9::SMALLINT", "target_res9": f"{c9_in}::BIGINT", "mode": "'transit'", "min_contour_min": "15::SMALLINT"},
                {"origin_h3": f"{c8_in}::BIGINT", "origin_res": "8::SMALLINT", "target_res9": f"{c9_in}::BIGINT", "mode": "'auto'", "min_contour_min": "5::SMALLINT"},
            ],
            iso_part,
        )

        # 1. End-to-end 4-mode fallback + np.maximum local preservation + zero intra-halo pollution
        run_build_wide_feature_table_res12(self.config, run_dir, "build_wide_feature_table_res12", dirs)
        pq_cnt = get_stage_run_dir(self.config, run_dir, "build_wide_feature_table_res12") / "wide_feature_count_res12.parquet"
        out_row = self.db.execute(
            f"SELECT poi_pharmacy_and_drug_store__pharmacy_5m_pedestrian_count, "
            f"poi_pharmacy_and_drug_store__pharmacy_10m_pedestrian_count, "
            f"poi_pharmacy_and_drug_store__pharmacy_15m_pedestrian_count, "
            f"poi_pharmacy_and_drug_store__pharmacy_5m_bicycle_count, "
            f"poi_pharmacy_and_drug_store__pharmacy_15m_transit_count, "
            f"poi_pharmacy_and_drug_store__pharmacy_5m_auto_count, "
            f"macro_cat_healthcare_15m_transit_count, lu_park__park_5m_pedestrian_count "
            f"FROM read_parquet('{pq_cnt.as_posix()}') WHERE h3_res12 = {c12_out}"
        ).fetchone()
        assert out_row == (1, 1, 1, 1, 1, 1, 1, 1)
        in_row = self.db.execute(
            f"SELECT poi_pharmacy_and_drug_store__pharmacy_5m_pedestrian_count "
            f"FROM read_parquet('{pq_cnt.as_posix()}') WHERE h3_res12 = {c12_in}"
        ).fetchone()
        assert in_row == (1,)

        # 2. Per-chunk selectivity (chunk_rows=1 -> 1 call only on c_out) & zero overhead when uncov=0
        idx_e = f"read_parquet('{(daas_dir / 'super_magnet_index.parquet').as_posix()}')"
        feat_e = f"read_parquet('{(morph_dir / 'ov_super_magnet_features.parquet').as_posix()}')"
        edge_e = f"read_parquet('{(bp_dir / 'res12_tt_edges.parquet').as_posix()}')"
        orig_fn = WideFeatureTableRes12Processor._compute_mode_profile_matrices
        proc = WideFeatureTableRes12Processor(self.db, config=self.config)
        try:
            with patch.object(WideFeatureTableRes12Processor, "_compute_mode_profile_matrices", autospec=True, side_effect=orig_fn) as spy:
                proc.process_wide_tables_res12(idx_e, feat_e, edge_e, "v_ooh_b", "v_ooh_c", chunk_rows=1)
                assert spy.call_count == 1
            for v in ("orig", "omap", "t0d", "t1d", "t2d_s1", "t2d_sn", "epoles"):
                self.db.execute(f"DROP VIEW IF EXISTS tmp_empty_52_{v}")
            idx_in_only = daas_dir / "super_magnet_index_in_only.parquet"
            self.write_contract_parquet("mock_ooh_idx_in", idx_contract, [idx_in_row], idx_in_only)
            with patch.object(WideFeatureTableRes12Processor, "_compute_mode_profile_matrices", autospec=True, side_effect=orig_fn) as spy0:
                proc.process_wide_tables_res12(f"read_parquet('{idx_in_only.as_posix()}')", feat_e, edge_e, "v_in_b", "v_in_c", chunk_rows=1)
                assert spy0.call_count == 0
        finally:
            proc.cleanup()

        # 3. Graceful degradation without res12_tt_edges (tt_edges_expr=None)
        run_dir_no_e = self.tmp_path / "data" / "runs" / "ISO_WIDE_OOH_NO_EDGES"
        run_build_wide_feature_table_res12(
            self.config, run_dir_no_e, "build_wide_feature_table_res12",
            {"build_daas_index_res12": daas_dir},
        )
        pq_cnt_no_e = get_stage_run_dir(self.config, run_dir_no_e, "build_wide_feature_table_res12") / "wide_feature_count_res12.parquet"
        no_e_row = self.db.execute(
            f"SELECT lu_park__park_5m_pedestrian_count, poi_pharmacy_and_drug_store__pharmacy_5m_pedestrian_count "
            f"FROM read_parquet('{pq_cnt_no_e.as_posix()}') WHERE h3_res12 = {c12_out}"
        ).fetchone()
        assert no_e_row == (1, 0)
