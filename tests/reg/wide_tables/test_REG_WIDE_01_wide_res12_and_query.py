# tests/reg/wide_tables/test_REG_WIDE_01_wide_res12_and_query.py
# VERSION ID: 08

import h3
import pytest

from core.logic_wide_query import WideTableQueryEngine
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_wide_feature_table_res12 import (
    run as run_build_wide_feature_table_res12,
)
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide01WideRes12AndQuery(WideTablesSuiteMixin, BaseGeoETLTest):
    """
    [REG-WIDE-01], [GLOBAL-ARC-34], [GLOBAL-ARC-36], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Validates Stage 52
    (build_wide_feature_table_res12 driven by wide_isochrone_tuples_cfg.csv) and WideTableQueryEngine.
    """

    def test_REG_WIDE_01_dual_wide_res12_tables_and_query_engine(self) -> None:
        self.config["global.export_parquet"] = True
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")

        raw_c12 = lat_fn(50.812, 4.355, 12)
        c12 = raw_c12 if isinstance(raw_c12, int) else int(raw_c12, 16)
        raw_c12_b = lat_fn(50.8125, 4.3558, 12)
        c12_b = raw_c12_b if isinstance(raw_c12_b, int) else int(raw_c12_b, 16)
        raw_c11 = parent_fn(hex(c12)[2:], 11)
        c11 = raw_c11 if isinstance(raw_c11, int) else int(raw_c11, 16)
        raw_c9 = parent_fn(hex(c12)[2:], 9)
        c9 = raw_c9 if isinstance(raw_c9, int) else int(raw_c9, 16)
        raw_c8 = parent_fn(hex(c12)[2:], 8)
        c8 = raw_c8 if isinstance(raw_c8, int) else int(raw_c8, 16)
        mag_hex = hex(c12)[2:]

        run_dir = self.tmp_path / "data" / "runs" / "ISO_WIDE_RES12_TEST"
        snap_dir = get_stage_run_dir(self.config, run_dir, "snap_facade_entities_res12")
        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        bp_dir = get_stage_run_dir(self.config, run_dir, "backprop_tt_edges_res12")
        for d in (snap_dir, daas_dir, bp_dir):
            d.mkdir(parents=True, exist_ok=True)

        self.given_table(
            "mock_w12_idx",
            ParquetContractValidator.get_super_magnet_index_contract(),
            [{
                "magnet_id": f"'{mag_hex}'", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT",
                "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT",
                "anchor_res11_h3_res12": f"{c12}::BIGINT", "anchor_res9_h3_res12": f"{c12}::BIGINT",
                "div_hash_id": "42::BIGINT", "segment_id": "'seg_1'",
                "road_class": "'secondary'", "road_subclass": "'street'",
                "has_tram": "TRUE", "has_bus": "TRUE", "n_buildings": "2::SMALLINT",
                "n_house_numbers": "4::SMALLINT", "n_bosa_units": "8::SMALLINT",
                "n_addresses": "10::SMALLINT", "n_pois": "1::SMALLINT",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))::GEOMETRY('EPSG:3812')",
            }],
        )
        self.db.execute(f"COPY mock_w12_idx TO '{(daas_dir / 'super_magnet_index.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_w12_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'bld_1'", "entity_role": "'BUILDING'", "primary_cat": "'residential'", "secondary_cat": "'house'", "tuple_slug": "'bld_residential__house'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'poi_1'", "entity_role": "'POI'", "primary_cat": "'pharmacy_and_drug_store'", "secondary_cat": "'pharmacy'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'park_multi_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{mag_hex}'", "magnet_ids": f"['{mag_hex}']::VARCHAR[]", "h3_res12": f"{c12}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'park_multi_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
            ],
        )
        self.db.execute(f"COPY mock_w12_feat TO '{(snap_dir / 'super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_w12_edges",
            ParquetContractValidator.get_tt_edges_res12_contract(),
            [
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "120::SMALLINT", "network_dist_m": "150"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12_b}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "180::SMALLINT", "network_dist_m": "220"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'bicycle'", "travel_time_sec": "90::SMALLINT", "network_dist_m": "250"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'transit'", "travel_time_sec": "240::SMALLINT", "network_dist_m": "400"},
                {"origin_res12": f"{c12}::BIGINT", "target_res12": f"{c12}::BIGINT", "mode": "'auto'", "travel_time_sec": "240::SMALLINT", "network_dist_m": "1500"},
            ],
        )
        self.db.execute(f"COPY mock_w12_edges TO '{(bp_dir / 'res12_tt_edges.parquet').as_posix()}' (FORMAT PARQUET)")

        run_build_wide_feature_table_res12(
            self.config, run_dir, "build_wide_feature_table_res12",
            {"snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir, "backprop_tt_edges_res12": bp_dir},
        )
        w12_dir = get_stage_run_dir(self.config, run_dir, "build_wide_feature_table_res12")
        pq_bool = w12_dir / "wide_feature_bool_res12.parquet"
        pq_cnt = w12_dir / "wide_feature_count_res12.parquet"
        audit_pq = w12_dir / "reports/audit_wide_features_coverage.parquet"
        rep_txt = w12_dir / "reports/01_report_wide_res12_monotonicity_and_coverage.txt"
        assert pq_bool.exists() and pq_cnt.exists() and audit_pq.exists() and rep_txt.exists()
        rep_content = rep_txt.read_text(encoding="utf-8")
        assert "CROSS_SUMMARY_WIDE_FEATURES_BY_STRATUM_AND_GROUP" in rep_content
        assert "PROBE_ISOCHRONE_MONOTONICITY" in rep_content and "PROBE_DEAD_OR_SATURATED_COLUMNS" in rep_content
        assert "DEAD_ZERO_COL=0 (none)" in rep_content

        qe = WideTableQueryEngine(self.db, config=self.config)
        iso_res = qe.query_by_isochrone(
            f"read_parquet('{pq_bool.as_posix()}')", f"read_parquet('{(bp_dir / 'res12_tt_edges.parquet').as_posix()}')",
            c12, "pedestrian", 5, {"has_bld_residential__house": True, "is_poi_pharmacy_and_drug_store__pharmacy_5m_pedestrian": True, "has_macro_cat_healthcare": True},
        )
        assert iso_res.num_rows == 1
        poly_res = qe.query_by_polygon(
            f"read_parquet('{pq_bool.as_posix()}')", [4.350, 50.810, 4.360, 50.815], ["has_route_tram", "has_bld_residential__house"]
        )
        assert poly_res.num_rows == 1
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-34\]"):
            qe.query_by_isochrone(f"read_parquet('{pq_bool.as_posix()}')", f"read_parquet('{(bp_dir / 'res12_tt_edges.parquet').as_posix()}')", c12, "invalid_mode", 5)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-34\]"):
            qe.query_by_isochrone(f"read_parquet('{pq_bool.as_posix()}')", f"read_parquet('{(bp_dir / 'res12_tt_edges.parquet').as_posix()}')", c12, "pedestrian", 0)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-34\]"):
            qe.query_by_isochrone(f"read_parquet('{pq_bool.as_posix()}')", f"read_parquet('{(bp_dir / 'res12_tt_edges.parquet').as_posix()}')", "not_hex", "pedestrian", 5)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-34\]"):
            qe.query_by_polygon(f"read_parquet('{pq_bool.as_posix()}')", [4.360, 50.815, 4.350, 50.810])
        cnt_row = self.db.execute(
            f"SELECT poi_pharmacy_and_drug_store__pharmacy_5m_auto_count, "
            f"poi_pharmacy_and_drug_store__pharmacy_10m_auto_count, "
            f"lu_park__park_5m_pedestrian_count, "
            f"macro_cat_healthcare_5m_pedestrian_count "
            f"FROM read_parquet('{pq_cnt.as_posix()}')"
        ).fetchone()
        assert cnt_row == (1, 1, 1, 1)
