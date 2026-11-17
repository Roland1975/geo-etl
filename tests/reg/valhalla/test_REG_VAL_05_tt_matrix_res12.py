# tests/reg/valhalla/test_REG_VAL_05_tt_matrix_res12.py
# VERSION ID: 09

from typing import Any
from unittest.mock import MagicMock, patch
import h3

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_compute_tt_matrix_res12 import (
    run as run_compute_tt_matrix_res12,
)
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal05TtMatrixRes12(ValhallaSuiteMixin, BaseValhallaTest):
    """
    [REG-VAL-05], [GLOBAL-ARC-36], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Validates Stages 30..34 & 35
    (prep_origins_res11, prep_targets_0d..2d & compute_tt_matrix_res12).
    """

    @patch("requests.Session.post")
    def test_REG_VAL_05_hierarchical_res12_tt_matrix_computation(self, mock_post: MagicMock) -> None:
        self.config["global.export_parquet"] = True
        run_dir = self.tmp_path / "data" / "runs" / "ISO_TT_RES12_TEST"
        rm_dir = get_stage_run_dir(self.config, run_dir, "build_road_magnets_res12")
        snap_dir = get_stage_run_dir(self.config, run_dir, "snap_facade_entities_res12")
        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        rm_dir.mkdir(parents=True, exist_ok=True)
        snap_dir.mkdir(parents=True, exist_ok=True)
        daas_dir.mkdir(parents=True, exist_ok=True)

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        raw_a = lat_fn(50.8120, 4.3550, 12)
        raw_b = lat_fn(50.8124, 4.3556, 12)
        c12_a = raw_a if isinstance(raw_a, int) else int(raw_a, 16)
        c12_b = raw_b if isinstance(raw_b, int) else int(raw_b, 16)
        if c12_a > c12_b:
            c12_a, c12_b = c12_b, c12_a
        raw_c9 = parent_fn(hex(c12_a)[2:], 9)
        c9 = raw_c9 if isinstance(raw_c9, int) else int(raw_c9, 16)
        raw_c8 = parent_fn(hex(c12_a)[2:], 8)
        c8 = raw_c8 if isinstance(raw_c8, int) else int(raw_c8, 16)
        pt_a = "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))::GEOMETRY('EPSG:3812')"
        pt_b = "ST_Multi(ST_GeomFromText('POINT(649080 665060)'))::GEOMETRY('EPSG:3812')"

        self.given_table(
            "mock_mag_idx",
            ParquetContractValidator.get_super_magnet_index_contract(),
            [
                {"magnet_id": f"'{hex(c12_a)[2:]}'", "h3_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res11_h3_res12": f"{c12_a}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "street_fr": "'Rue A'", "road_class": "'residential'", "dist_motorway_track_m": "1200.0", "dist_primary_track_m": "300.0", "geometry": pt_a},
                {"magnet_id": f"'{hex(c12_b)[2:]}'", "h3_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "anchor_res11_h3_res12": f"{c12_a}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "street_fr": "'Rue B'", "road_class": "'secondary'", "dist_motorway_track_m": "1100.0", "dist_primary_track_m": "250.0", "geometry": pt_b},
            ],
        )
        self.db.execute(f"COPY mock_mag_idx TO '{(daas_dir / 'super_magnet_index.parquet').as_posix()}' (FORMAT PARQUET)")
        self.verify_prep_stages_30_to_34(run_dir, c12_a, c12_b, c9, c8)

        self.given_table(
            "mock_mag_feat",
            ParquetContractValidator.get_super_magnet_features_contract(),
            [
                {"entity_id": "'park_1'", "entity_role": "'LAND_USE'", "primary_cat": "'park'", "secondary_cat": "'park'", "tuple_slug": "'lu_park__park'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'groc_1'", "entity_role": "'POI'", "primary_cat": "'food_and_beverage_store'", "secondary_cat": "'grocery_store'", "tuple_slug": "'poi_food_and_beverage_store__grocery_store'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'sncb_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'SNCB'", "secondary_cat": "'stop_rail'", "tuple_slug": "'stop_sncb__stop_rail'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'tram_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_tram'", "tuple_slug": "'stop_stib__stop_tram'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
                {"entity_id": "'bus_1'", "entity_role": "'TRANSIT_STOP'", "primary_cat": "'STIB'", "secondary_cat": "'stop_bus'", "tuple_slug": "'stop_stib__stop_bus'", "magnet_id": f"'{hex(c12_b)[2:]}'", "magnet_ids": f"['{hex(c12_b)[2:]}']::VARCHAR[]", "h3_res12": f"{c12_b}::BIGINT", "h3_res9": f"{c9}::BIGINT"},
            ],
        )
        self.db.execute(f"COPY mock_mag_feat TO '{(snap_dir / 'super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_hw_tgt",
            ParquetContractValidator.get_highway_access_targets_contract(),
            [{"target_res12": f"{c12_b}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_slug": "'highway_motorway_onramp'", "entity_id": "'mw_1'", "x_3812": "649080.0", "y_3812": "665060.0", "lon": "4.355", "lat": "50.812"}],
        )
        self.db.execute(f"COPY mock_hw_tgt TO '{(rm_dir / 'highway_access_targets.parquet').as_posix()}' (FORMAT PARQUET)")

        source_counts = []
        called_hosts = set()

        def _side_effect(url: str, json: Any = None, timeout: int = 30) -> MagicMock:
            called_hosts.add(url.split("/")[2])
            resp = MagicMock(status_code=200)
            if url.endswith("/sources_to_targets") and isinstance(json, dict):
                n_s, n_t = len(json.get("sources", [])), len(json.get("targets", []))
                source_counts.append(n_s)
                resp.json.return_value = {
                    "sources_to_targets": [[{"to_index": ti, "time": 120 + si * 10 + ti * 5, "distance": 0.15} for ti in range(n_t)] for si in range(n_s)]
                }
            else:
                resp.json.return_value = {"trip": {"summary": {"time": 600}}}
            return resp

        mock_post.side_effect = _side_effect
        self.verify_routing_stages_35_to_37(run_dir)
        run_compute_tt_matrix_res12(
            self.config, run_dir, "compute_tt_matrix_res12",
            {"build_road_magnets_res12": rm_dir, "snap_facade_entities_res12": snap_dir, "build_daas_index_res12": daas_dir},
        )
        tt_dir = get_stage_run_dir(self.config, run_dir, "compute_tt_matrix_res12")
        tt_pq = tt_dir / "res12_tt_matrix.parquet"
        edges_pq = tt_dir / "res12_tt_edges.parquet"
        assert tt_pq.exists() and edges_pq.exists()
        assert ParquetContractValidator.validate_file(
            self.db, tt_pq, ParquetContractValidator.get_tt_matrix_res12_contract(), require_misc=False
        )
        assert ParquetContractValidator.validate_file(
            self.db, edges_pq, ParquetContractValidator.get_tt_edges_res12_contract(), require_misc=False
        )
        row = self.db.execute(
            f"SELECT COUNT(*), MIN(tt1_park_walk_s), MIN(tt1_park_transit_s) <= MIN(tt1_park_walk_s), "
            f"MIN(tt1_tram_stop_walk_s) > 0, MIN(tt1_bus_stop_walk_s) > 0, MIN(tt1_sncb_rail_transit_s) > 0, "
            f"MIN(quiet_tram_access_ratio) > 0, MAX(gravity_food_walk) > 0, MIN(tc_vs_car_ratio) "
            f"FROM read_parquet('{tt_pq.as_posix()}')"
        ).fetchone()
        assert row == (2, 120, True, True, True, True, True, True, 1.0)
        assert source_counts and all(c >= 1 for c in source_counts)
        assert {"mock", "mock-2"}.issubset(called_hosts)
