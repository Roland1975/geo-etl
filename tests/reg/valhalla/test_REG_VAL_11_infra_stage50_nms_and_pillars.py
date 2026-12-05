# tests/reg/valhalla/test_REG_VAL_11_infra_stage50_nms_and_pillars.py

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import patch
import h3.api.basic_int as h3_int
import pyarrow.parquet as pq
import pytest

from config.settings import load_config
from core.logic_infra_build_routing_pillars import InfraBuildRoutingPillarsProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.overture_preflight_guard import verify_overture_preflight
from core.utils.execution.exec_valhalla_v3_layout import format_h3_res6_v3_partition_filename, resolve_valhalla_v3_cache_paths
from tests.base_test import BaseValhallaTest


class TestRegVal11InfraStage50NmsAndPillars(BaseValhallaTest):
    """[REG-VAL-07], [REG-VAL-08], [REG-VAL-09], [REG-VAL-11], [GLOBAL-ARC-36], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Stage 50 NMS fusion & shared routing pillars."""

    def test_REG_VAL_11_infra_stage50_nms_fusion_p3_sentinels_idempotence_and_preflight(self) -> None:
        V = ParquetContractValidator()
        cfg: Dict[str, Any] = dict(load_config(apply_override=False))
        sb = self.tmp_path / "s50_sb"
        pbf_p = sb / "osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True)
        pbf_p.write_bytes(b"STAGE50_MOCK_PBF_" * 64)
        cfg.update({
            "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.gtfs_root_dir": (sb / "gtfs").as_posix(),
            "global.valhalla_cache_dir": (sb / "valhalla_cache").as_posix(),
            "global.active_toi": "brussels",
            "infra_build_routing_pillars.h3_res6_wave_size": 4,
            "infra_build_routing_pillars.valhalla_io_workers": 2,
            "infra_build_routing_pillars.isochrone_prefilter_ring_k": 0,
        })
        (sb / "gtfs").mkdir(parents=True, exist_ok=True)
        v3_paths = resolve_valhalla_v3_cache_paths(cfg)

        # Synthetic Brussels origins & neighbor H3 Res 6 tiles (1 active + 1 empty sentinel)
        o_r11 = h3_int.latlng_to_cell(50.8466, 4.3528, 11)
        o_r10, o_r9, o_r8, o_r7, o_r6 = (h3_int.cell_to_parent(o_r11, r) for r in (10, 9, 8, 7, 6))
        t_hex = f"{o_r6:x}"
        sent_r6 = next(c for c in sorted(h3_int.grid_disk(o_r6, 1)) if c != o_r6)
        sent_hex = f"{sent_r6:x}"

        # Create 3 distinct Res 9 targets: blocked_near (closer euclid, no iso_hit), iso_far (in isochrone -> P3 winner!), rural_far (no iso_hit -> rural core fallback)
        r9_ring1 = [c for c in sorted(h3_int.grid_disk(o_r9, 1)) if c != o_r9]
        r9_ring2 = [c for c in sorted(h3_int.grid_disk(o_r9, 2)) if c not in set(h3_int.grid_disk(o_r9, 1))]
        t_blk_r11 = next(iter(sorted(h3_int.cell_to_children(r9_ring1[0], 11))))
        t_iso_r11 = next(iter(sorted(h3_int.cell_to_children(r9_ring2[0], 11))))
        t_rur_r11 = next(iter(sorted(h3_int.cell_to_children(r9_ring2[1], 11))))
        o_lat, o_lon = h3_int.cell_to_latlng(o_r11)
        b_lat, b_lon = h3_int.cell_to_latlng(t_blk_r11)
        i_lat, i_lon = h3_int.cell_to_latlng(t_iso_r11)
        r_lat, r_lon = h3_int.cell_to_latlng(t_rur_r11)
        ox, oy = 3920000.0, 3090000.0

        p_orig = self.given_parquet(
            "s50_orig", V.get_contract("ov_origins_res11"),
            [{"origin_res11": o_r11, "anchor_res12": next(iter(h3_int.cell_to_children(o_r11, 12))), "h3_res10": o_r10, "h3_res9": o_r9, "h3_res8": o_r8, "h3_res7": o_r7, "h3_res6": o_r6, "segment_id": "'seg1'", "road_class": "'residential'", "flow_direction": "'TWOWAY'", "is_true_intersection": True, "n_child_res12": 2, "x_3812": ox, "y_3812": oy, "lon": o_lon, "lat": o_lat}],
            filename="ov_origins_res11.parquet",
        )
        # 2 town_hall POIs (knn_quota=1): blocked_near at +150m vs iso_far at +600m; 1 pharmacy at +800m (no iso_hit -> rural core fallback)
        # Plus 1 rare hospital at 20 km (triggers Tier 2 progressive 30 km macro grid!)
        p_t0d = self.given_parquet(
            "s50_t0d", V.get_contract("targets_0d_overture_res11"),
            [
                {"entity_id": "'th_blocked'", "entity_role": "'POI'", "tuple_slug": "'poi_government_office__town_hall'", "label": "'Blocked'", "target_res11": t_blk_r11, "target_res9": h3_int.cell_to_parent(t_blk_r11, 9), "target_res8": h3_int.cell_to_parent(t_blk_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 5.0, "x_3812": ox + 150.0, "y_3812": oy, "lon": b_lon, "lat": b_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'900:3500'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:6000'"},
                {"entity_id": "'th_iso'", "entity_role": "'POI'", "tuple_slug": "'poi_government_office__town_hall'", "label": "'IsoOK'", "target_res11": t_iso_r11, "target_res9": h3_int.cell_to_parent(t_iso_r11, 9), "target_res8": h3_int.cell_to_parent(t_iso_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 5.0, "x_3812": ox + 600.0, "y_3812": oy, "lon": i_lon, "lat": i_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'900:3500'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:6000'"},
                {"entity_id": "'ph_rural'", "entity_role": "'POI'", "tuple_slug": "'poi_pharmacy_and_drug_store__pharmacy'", "label": "'RuralPh'", "target_res11": t_rur_r11, "target_res9": h3_int.cell_to_parent(t_rur_r11, 9), "target_res8": h3_int.cell_to_parent(t_rur_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 5.0, "x_3812": ox + 800.0, "y_3812": oy, "lon": r_lon, "lat": r_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'600:2500'", "tc_s_m": "'1200:4500'", "auto_s_m": "'600:4500'"},
                {"entity_id": "'hosp_20km'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'", "label": "'Hosp20km'", "target_res11": t_iso_r11, "target_res9": h3_int.cell_to_parent(t_iso_r11, 9), "target_res8": h3_int.cell_to_parent(t_iso_r11, 8), "is_colocated_origin_res11": False, "d_tgt_offset_m": 5.0, "x_3812": ox + 20000.0, "y_3812": oy, "lon": i_lon, "lat": i_lat, "walk_s_m": "'900:1200'", "bike_s_m": "'900:4000'", "tc_s_m": "'1800:8000'", "auto_s_m": "'900:8000'"},
            ],
            filename="targets_0d_overture_res11.parquet",
        )
        p_t1d = self.given_parquet("s50_t1d", V.get_contract("ov_targets_1d_line_res11"), [], filename="ov_targets_1d_line_res11.parquet")
        p_t2s1 = self.given_parquet("s50_t2s1", V.get_contract("ov_targets_2d_single_street"), [], filename="ov_targets_2d_single_street.parquet")
        p_t2sn = self.given_parquet("s50_t2sn", V.get_contract("ov_targets_2d_multi_street"), [], filename="ov_targets_2d_multi_street.parquet")
        p_ov_nms = self.given_parquet("s50_ovnms", V.get_contract("ov_elected_nms_poles_res11"), [], filename="ov_elected_nms_poles_res11.parquet")
        # Overture N3 mass = 59.0 (just below tau_med_urban=60.0) -> + 8 GTFS bus stops = 67.0 >= 60.0 -> elects N3_core & N1_transit (>= 7.5)!
        p_n3 = self.given_parquet(
            "s50_n3", V.get_contract("overture_n3_cell_masses_res9"),
            [{"h3_res9": o_r9, "h3_res8": o_r8, "h3_res6": o_r6, "entity_cnt": 59, "local_raw": 59.0, "local_aff": 59.0, "local_loco": 59.0}],
            filename="overture_n3_cell_masses_res9.parquet",
        )
        stop_rows = [
            {"id": f"'stib_b_{i}'", "geometry": f"ST_Multi(ST_GeomFromText('POINT({o_lon:.6f} {o_lat:.6f})'))", "theme": "'transit'", "type": "'stop'", "version": "1::INTEGER",
             "bbox": f"{{'xmin': {o_lon}, 'ymin': {o_lat}, 'xmax': {o_lon}, 'ymax': {o_lat}}}", "update_time": "'2026-12-04T08:00:00'",
             "misc": f"{{'operator': 'STIB', 'name': 'Stop{i}', 'stop_code': '{i}', 'route_type': 'stop_bus', 'route_types': ['stop_bus']::VARCHAR[]}}"}
            for i in range(8)
        ]
        p_stops = self.given_parquet("s50_stops", ParquetContractValidator.get_transit_stop_baseline_contract(), stop_rows, filename="transit_stop_baseline.parquet")

        # Synthetic v3 pyramid shared isochrone marking ONLY t_iso_r11's Res 9 cell reachable (pedestrian & auto)
        sh_iso_dir = Path(v3_paths["shared_isochrones_dir"])
        sh_iso_dir.mkdir(parents=True, exist_ok=True)
        iso_t9 = h3_int.cell_to_parent(t_iso_r11, 9)
        p_iso_src = self.given_parquet(
            "s50_iso_pyr", V.get_contract("valhalla_isochrones_pyramid"),
            [
                {"origin_h3": o_r8, "origin_res": 8, "target_h3": iso_t9, "target_res": 9, "mode": "'auto'", "min_contour_min": 10},
                {"origin_h3": o_r9, "origin_res": 9, "target_h3": iso_t9, "target_res": 9, "mode": "'pedestrian'", "min_contour_min": 10},
            ],
            filename="pyr_iso_src.parquet",
        )
        (sh_iso_dir / format_h3_res6_v3_partition_filename(t_hex, "isochrones_shared", str(v3_paths["osm_graph_hash"]))).write_bytes(p_iso_src.read_bytes())

        ov_exprs = {
            "ov_origins_res11": f"read_parquet('{p_orig.as_posix()}')", "targets_0d_overture_res11": f"read_parquet('{p_t0d.as_posix()}')",
            "ov_targets_1d_line_res11": f"read_parquet('{p_t1d.as_posix()}')", "ov_targets_2d_single_street": f"read_parquet('{p_t2s1.as_posix()}')",
            "ov_targets_2d_multi_street": f"read_parquet('{p_t2sn.as_posix()}')", "ov_elected_nms_poles_res11": f"read_parquet('{p_ov_nms.as_posix()}')",
            "overture_n3_cell_masses_res9": f"read_parquet('{p_n3.as_posix()}')",
        }
        out_tables = {"targets_0d_transit_res11": "t_s50_0d", "elected_nms_poles_infra_res11": "t_s50_nms"}
        lin_hashes = {"overture_origins_hash": "1111222233334444", "overture_targets_hash": "5555666677778888"}
        http_calls: List[Tuple[str, List[int], List[int]]] = []

        def _fake_matrix(_urls: Any, mode: str, srcs: List[Any], tgts: List[Tuple[int, float, float]], *_a: Any, **_kw: Any) -> List[Tuple[int, int, str, int, int]]:
            http_calls.append((mode, [int(s[0]) for s in srcs], [int(t[0]) for t in tgts]))
            return [(int(s[0]), int(t[0]), mode, 180, 900) for s in srcs for t in tgts if int(s[0]) != int(t[0])]

        proc = InfraBuildRoutingPillarsProcessor(self.db, config=cfg)
        rep_dir = sb / "out_stage50"
        with patch("core.logic_infra_build_routing_pillars.call_valhalla_matrix_batch", side_effect=_fake_matrix):
            res1 = proc.process_build_routing_pillars(ov_exprs, f"read_parquet('{p_stops.as_posix()}')", out_tables, lin_hashes, required_tiles=[t_hex, sent_hex], reports_out_dir=rep_dir)

        # (a)-(b) Export & validate 17c transit 0D + 25c NMS fusion (exact parity: N1_transit=8.0 >= 7.5 & N3_core=59+8=67.0 >= 60.0)
        p_out_0d, p_out_nms = sb / "out_0d_tr.parquet", sb / "out_nms_inf.parquet"
        pq.write_table(self.db.execute("SELECT * FROM t_s50_0d ORDER BY target_res11, tuple_slug, entity_id").to_arrow_table(), p_out_0d.as_posix(), compression="ZSTD")
        pq.write_table(self.db.execute("SELECT * FROM t_s50_nms ORDER BY target_res11, pole_stratum_slug, pole_id").to_arrow_table(), p_out_nms.as_posix(), compression="ZSTD")
        assert ParquetContractValidator.validate_file(self.db, p_out_0d, V.get_contract("targets_0d_transit_res11"), require_misc=False)
        assert ParquetContractValidator.validate_file(self.db, p_out_nms, V.get_contract("elected_nms_poles_infra_res11"), require_misc=False)
        assert int((self.db.execute("SELECT COUNT(*) FROM t_s50_0d").fetchone() or (0,))[0]) == 8
        nms_map = {str(r[0]): (str(r[1]), float(r[2]), int(r[3])) for r in self.db.execute("SELECT pole_stratum_slug, selection_regime, r3_score_loco, entity_count_in_ring3 FROM t_s50_nms").fetchall()}
        assert nms_map == {"nms_n1_transit_hub_surface": ("URBAN_ABS", 8.0, 8), "nms_n3_urban_core_hub": ("URBAN_ABS", 67.0, 67)}

        # (c)-(e) P3 prioritization (t_iso_r11 preferred over closer t_blk_r11 for pedestrian), rural fallback (t_rur_r11 kept), 20 km macro rare Tier 2, sentinel Complete=2/2
        sp_tile = Path(v3_paths["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(t_hex, "edges_res11", str(v3_paths["osm_graph_hash"]))
        sp_sent = Path(v3_paths["edges_res11_dir"]) / format_h3_res6_v3_partition_filename(sent_hex, "edges_res11", str(v3_paths["osm_graph_hash"]))
        mc_tile = Path(v3_paths["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(t_hex, "macro_edges_res9", str(v3_paths["osm_graph_hash"]))
        mc_sent = Path(v3_paths["macro_edges_res9_dir"]) / format_h3_res6_v3_partition_filename(sent_hex, "macro_edges_res9", str(v3_paths["osm_graph_hash"]))
        assert sp_tile.is_file() and sp_sent.is_file() and mc_tile.is_file() and mc_sent.is_file()
        assert pq.read_metadata(sp_sent.as_posix()).num_rows == 0 and pq.read_metadata(mc_sent.as_posix()).num_rows == 0
        sp_ped_tgts = {int(r[0]) for r in self.db.execute(f"SELECT target_res11 FROM read_parquet('{sp_tile.as_posix()}') WHERE mode = 'pedestrian'").fetchall()}
        assert t_iso_r11 in sp_ped_tgts and t_blk_r11 not in sp_ped_tgts and t_rur_r11 in sp_ped_tgts
        mc_auto_tgts = {int(r[0]) for r in self.db.execute(f"SELECT target_res11 FROM read_parquet('{mc_tile.as_posix()}') WHERE mode = 'auto'").fetchall()}
        assert t_iso_r11 in mc_auto_tgts
        cm_doc = json.loads(Path(v3_paths["manifest_path"]).read_text(encoding="utf-8"))
        for tbl_k in ("edges_res11_cache", "macro_edges_res9_cache"):
            assert cm_doc["tables"][tbl_k]["is_complete_n_of_n"] is True and cm_doc["tables"][tbl_k]["complete_tiles_count"] == 2
            assert cm_doc["tables"][tbl_k]["tiles"][sent_hex]["sentinel"] is True
        assert (rep_dir / "reports/01_report_infra_routing_pillars.txt").is_file()

        # (f) Idempotence: 2nd run at constant hashes -> 0 HTTP requests
        http_calls.clear()
        with patch("core.logic_infra_build_routing_pillars.call_valhalla_matrix_batch", side_effect=_fake_matrix):
            res2 = proc.process_build_routing_pillars(ov_exprs, f"read_parquet('{p_stops.as_posix()}')", out_tables, lin_hashes, required_tiles=[t_hex, sent_hex])
        assert len(http_calls) == 0 and res2["sparse"]["skipped_tiles"] == 2 and res2["macro"]["skipped_tiles"] == 2 and res1["sparse"]["complete_tiles"] == 2

        # (g) Empty state resilience: 0 habitable origins -> 0-row valid SSOT contracts
        p_empty_orig = self.given_parquet("s50_orig_empty", V.get_contract("ov_origins_res11"), [], filename="ov_origins_empty.parquet")
        empty_exprs = dict(ov_exprs, ov_origins_res11=f"read_parquet('{p_empty_orig.as_posix()}')")
        res_empty = proc.process_build_routing_pillars(empty_exprs, f"read_parquet('{p_stops.as_posix()}')", out_tables, lin_hashes, required_tiles=[sent_hex])
        assert res_empty["sparse"]["sentinels"] == 1 and int((self.db.execute("SELECT COUNT(*) FROM t_s50_0d").fetchone() or (0,))[0]) == 0
        assert int((self.db.execute("SELECT COUNT(*) FROM t_s50_nms").fetchone() or (0,))[0]) == 0

        # (h) Overture preflight trigger for infra_build_routing_pillars vs bypass on stages 00..40
        assert verify_overture_preflight(cfg, ["infra_build_isochrones_res9"])["checked"] is False
        cfg_pf = dict(cfg, **{"global.overture_base_dir": (sb / "missing_ov").as_posix(), "ingest_overture_transit.overture_release": "2026-11-18.0", "ingest_overture_transit.overture_source_dataset": "brussels"})
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-14\]"):
            verify_overture_preflight(cfg_pf, ["infra_build_routing_pillars"])
