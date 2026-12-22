# tests/reg/valhalla/mixin_valhalla.py

import json
from pathlib import Path
from typing import Any, Dict, Tuple
import h3

from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_overture_derived import resolve_overture_derived_root
from core.utils.execution.exec_valhalla_v3_layout import (
    format_h3_res6_v3_partition_filename,
    resolve_valhalla_v3_cache_paths,
)
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_backprop_tt_edges_res12 import run as run_backprop_tt_edges_res12
from executors.exec_prep_targets_0d_point import run as run_prep_targets_0d_point
from tests.base_test import BaseValhallaTest


class ValhallaSuiteMixin(BaseValhallaTest):
    """[REG-VAL-05] & [GLOBAL-ARC-28] Shared fixtures for Valhalla routing, OVERTURE v3 origins/targets, and Stage 31/37 tests."""

    def verify_prep_stages_30_to_34(
        self, run_dir: Path, c12_a: int, c12_b: int, c9: int, c8: int
    ) -> None:
        """[REG-VAL-05] Hydrates OVERTURE v3 derived/{morphology,routing} artifacts and validates Stage 31 (prep_targets_0d_point)."""
        self.config["global.metric_crs"] = "EPSG:3035"
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        raw_c = lat_fn(50.8180, 4.3650, 12)
        c12_c = raw_c if isinstance(raw_c, int) else int(raw_c, 16)
        r11_a, r11_c = parent_fn(hex(c12_a)[2:], 11), parent_fn(hex(c12_c)[2:], 11)
        c11_a = r11_a if isinstance(r11_a, int) else int(r11_a, 16)
        c11_c = r11_c if isinstance(r11_c, int) else int(r11_c, 16)
        r6_a, r6_c = parent_fn(hex(c12_a)[2:], 6), parent_fn(hex(c12_c)[2:], 6)
        c6_a = r6_a if isinstance(r6_a, int) else int(r6_a, 16)
        c6_c = r6_c if isinstance(r6_c, int) else int(r6_c, 16)
        r9_c, r8_c = parent_fn(hex(c12_c)[2:], 9), parent_fn(hex(c12_c)[2:], 8)
        c9_c = r9_c if isinstance(r9_c, int) else int(r9_c, 16)
        c8_c = r8_c if isinstance(r8_c, int) else int(r8_c, 16)

        ov_root = self.tmp_path / "ov_v3_mixin"
        runs_base = self.tmp_path / "data" / "runs"
        ov_rel = "2026-11-18.0"
        ov_cap = runs_base / "overture" / f"OVERTURE_20261222T120000_{ov_rel}_brussels"
        man_path = ov_root / "manifests" / "overture_manifest.json"
        man_path.parent.mkdir(parents=True, exist_ok=True)
        man_path.write_text(json.dumps({"schema_version": "overture_v3", "active_release": ov_rel, "datasets": {"brussels": {"schema_version": "overture_v3", "derived_run_id": ov_cap.name}}}), encoding="utf-8")
        self.config["global.overture_base_dir"] = ov_root.as_posix()
        self.config["global.output_base_dir"] = runs_base.as_posix()
        self.config["global.overture_manifest_path"] = man_path.as_posix()
        self.config["global.overture_release"] = ov_rel
        self.config["global.overture_source_dataset"] = "brussels"
        ov_morph = ov_cap / "derived" / "morphology"
        ov_rt = ov_cap / "derived" / "routing"
        daas_dir = get_stage_run_dir(self.config, run_dir, "build_daas_index_res12")
        for d in (ov_morph, ov_rt, daas_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.db.execute(f"COPY mock_mag_idx TO '{(daas_dir / 'super_magnet_index.parquet').as_posix()}' (FORMAT PARQUET)")

        v3 = ParquetContractValidator(metric_crs="EPSG:3035")
        self.given_table(
            "mock_ov_orig", v3.get_contract("ov_origins_res11"),
            [
                {"origin_res11": f"{c11_a}::BIGINT", "anchor_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "h3_res6": f"{c6_a}::BIGINT", "road_class": "'primary'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "2::SMALLINT", "x_3812": "3924000.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"origin_res11": f"{c11_c}::BIGINT", "anchor_res12": f"{c12_c}::BIGINT", "h3_res9": f"{c9_c}::BIGINT", "h3_res8": f"{c8_c}::BIGINT", "h3_res6": f"{c6_c}::BIGINT", "road_class": "'secondary'", "flow_direction": "'TWOWAY'", "is_true_intersection": "TRUE", "n_child_res12": "1::SMALLINT", "x_3812": "3924010.0", "y_3812": "3093020.0", "lon": "4.365", "lat": "50.818"},
            ],
        )
        self.db.execute(f"COPY mock_ov_orig TO '{(ov_rt / 'ov_origins_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_ov_omap", v3.get_contract("ov_origin_res12_to_res11_map"),
            [
                {"h3_res12": f"{c12_a}::BIGINT", "origin_res11": f"{c11_a}::BIGINT", "anchor_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "h3_res6": f"{c6_a}::BIGINT", "flow_direction": "'TWOWAY'", "d_orig_offset_m": "0.0"},
                {"h3_res12": f"{c12_b}::BIGINT", "origin_res11": f"{c11_a}::BIGINT", "anchor_res12": f"{c12_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "h3_res8": f"{c8}::BIGINT", "h3_res6": f"{c6_a}::BIGINT", "flow_direction": "'ONEWAY_FWD'", "d_orig_offset_m": "10.0"},
            ],
        )
        self.db.execute(f"COPY mock_ov_omap TO '{(ov_rt / 'ov_origin_res12_to_res11_map.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_p32_hw", ParquetContractValidator().get_contract("ov_highway_access_targets"),
            [
                {"target_res12": f"{c12_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_slug": "'highway_motorway_onramp'", "entity_id": "'onramp_1'", "x_3812": "3924005.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
                {"target_res12": f"{c12_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_slug": "'highway_motorway_axis'", "entity_id": "'axis_ok'", "x_3812": "3924010.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812"},
            ],
        )
        self.db.execute(f"COPY mock_p32_hw TO '{(ov_morph / 'ov_highway_access_targets.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_ov_t1d", v3.get_contract("ov_targets_1d_line_res11"),
            [
                {"entity_id": "'onramp_1'", "tuple_slug": "'highway_motorway_onramp'", "entry_strategy": "'ONRAMP_JUNCTION_RES11'", "target_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "x_3812": "3924005.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812", "walk_s_m": "'0:0'", "bike_s_m": "'0:0'", "tc_s_m": "'0:0'", "auto_s_m": "'900:8000'"},
                {"entity_id": "'axis_ok'", "tuple_slug": "'highway_motorway_axis'", "entry_strategy": "'TRUE_INTERSECTION_RES11'", "target_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "x_3812": "3924010.0", "y_3812": "3093000.0", "lon": "4.355", "lat": "50.812", "walk_s_m": "'0:0'", "bike_s_m": "'0:0'", "tc_s_m": "'0:0'", "auto_s_m": "'900:8000'"},
            ],
        )
        self.db.execute(f"COPY mock_ov_t1d TO '{(ov_rt / 'ov_targets_1d_line_res11.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_ov_t2s1", v3.get_contract("ov_targets_2d_single_street"),
            [{"entity_id": "'bld_school_1'", "entity_role": "'BUILDING'", "tuple_slug": "'bld_education__school'", "label": "'Ecole Uccle'", "target_node_id": f"{c11_a}::BIGINT", "anchor_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_h3_res": "11::SMALLINT", "n_adjacent_streets": "1::INTEGER", "has_true_bosa_door": "TRUE", "tier_rule": "'R1_1_AT_RES11'", "x_3812": "3924005.0", "y_3812": "3092990.0", "lon": "4.355", "lat": "50.812", "walk_s_m": "'900:1200'", "bike_s_m": "'600:2500'", "tc_s_m": "'1200:4500'", "auto_s_m": "'600:4500'"}],
        )
        self.db.execute(f"COPY mock_ov_t2s1 TO '{(ov_rt / 'ov_targets_2d_single_street.parquet').as_posix()}' (FORMAT PARQUET)")
        self.given_table(
            "mock_ov_t2sn", v3.get_contract("ov_targets_2d_multi_street"),
            [{"entity_id": "'lu_park_1'", "entity_role": "'LAND_USE'", "tuple_slug": "'lu_park__park'", "label": "'Parc Brugmann'", "target_node_id": f"{c11_a}::BIGINT", "anchor_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9}::BIGINT", "target_res8": f"{c8}::BIGINT", "target_h3_res": "11::SMALLINT", "n_adjacent_streets": "2::INTEGER", "has_path_crossing": "TRUE", "tier_rule": "'R1_1_AT_RES11'", "x_3812": "3924005.0", "y_3812": "3093005.0", "lon": "4.355", "lat": "50.812", "walk_s_m": "'900:1200'", "bike_s_m": "'600:2500'", "tc_s_m": "'1200:4500'", "auto_s_m": "'600:4500'"}],
        )
        self.db.execute(f"COPY mock_ov_t2sn TO '{(ov_rt / 'ov_targets_2d_multi_street.parquet').as_posix()}' (FORMAT PARQUET)")

        self.given_table(
            "mock_p31_feat", v3.get_contract("ov_super_magnet_features"),
            [
                {"entity_id": "'th_valid'", "entity_role": "'POI'", "primary_cat": "'government_office'", "secondary_cat": "'town_hall'", "tuple_slug": "'poi_government_office__town_hall'", "name_fr": "'Maison Communale d Uccle'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "dist_facade_m": "4.0"},
                {"entity_id": "'th_bogus'", "entity_role": "'POI'", "primary_cat": "'government_office'", "secondary_cat": "'town_hall'", "tuple_slug": "'poi_government_office__town_hall'", "name_fr": "'Commune de Bruxelles'", "has_name": "TRUE", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "dist_facade_m": "5.0"},
                {"entity_id": "'hosp_bogus'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "name_fr": "'Clinique Dentaire Smile'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "dist_facade_m": "3.0"},
                {"entity_id": "'hosp_valid'", "entity_role": "'POI'", "primary_cat": "'hospital'", "secondary_cat": "'hospital'", "tuple_slug": "'poi_hospital__hospital'", "name_fr": "'Hopital Saint-Pierre'", "has_name": "TRUE", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9}::BIGINT", "dist_facade_m": "3.0"},
            ],
        )
        self.db.execute(f"COPY mock_p31_feat TO '{(ov_morph / 'ov_super_magnet_features.parquet').as_posix()}' (FORMAT PARQUET)")
        run_prep_targets_0d_point(self.config, run_dir, "prep_targets_0d_point", {})
        t0d_pq = get_stage_run_dir(self.config, run_dir, "prep_targets_0d_point") / "targets_0d_point_res11.parquet"
        ids_0d = {r[0] for r in self.db.execute(f"SELECT entity_id FROM read_parquet('{t0d_pq.as_posix()}')").fetchall()}
        assert ids_0d == {"th_valid", "hosp_valid"}

    def verify_routing_stages_35_to_37(self, run_dir: Path) -> None:
        """[REG-VAL-05] Materializes INFRA v3 H3 Res 6 pillars and runs Zero-HTTP Stage 37 backpropagation."""
        ov_rt = resolve_overture_derived_root(self.config, release="2026-11-18.0", dataset="brussels") / "routing"
        p31, p37 = (get_stage_run_dir(self.config, run_dir, s) for s in ("prep_targets_0d_point", "backprop_tt_edges_res12"))
        orig_rows = self.db.execute(f"SELECT DISTINCT origin_res11::BIGINT, h3_res9::BIGINT FROM read_parquet('{(ov_rt / 'ov_origins_res11.parquet').as_posix()}')").fetchall()
        tgt_r11 = {int(r[0]) for pq_p, col in ((p31 / "targets_0d_point_res11.parquet", "target_res11"), (ov_rt / "ov_targets_1d_line_res11.parquet", "target_res11"), (ov_rt / "ov_targets_2d_single_street.parquet", "target_node_id"), (ov_rt / "ov_targets_2d_multi_street.parquet", "target_node_id")) if pq_p.exists() for r in self.db.execute(f"SELECT DISTINCT {col}::BIGINT FROM read_parquet('{pq_p.as_posix()}')").fetchall()}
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
        run_backprop_tt_edges_res12(self.config, run_dir, "backprop_tt_edges_res12", {"prep_targets_0d_point": p31})
        pq_37 = p37 / "res12_tt_edges.parquet"
        assert pq_37.exists() and (p37 / "reports/01_report_backprop_res12_and_modes.txt").exists()
        assert ParquetContractValidator.validate_file(self.db, pq_37, ParquetContractValidator.get_tt_edges_res12_contract(), require_misc=False)
        modes_37 = {r[0] for r in self.db.execute(f"SELECT DISTINCT mode FROM read_parquet('{pq_37.as_posix()}')").fetchall()}
        assert {"pedestrian", "transit", "auto"}.issubset(modes_37)

    def setup_v3_layout_cfg_fixture(self) -> Tuple[Path, Path, Path, Path, Path, Dict[str, Any], Dict[str, Any]]:
        """Create isolated PBF, routing/OSM/GTFS CSVs, and peak/offpeak configs for h3_res6_v3 tests."""
        pbf_p = self.tmp_path / "osm" / "belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True)
        pbf_p.write_bytes(b"OSM_V3_PBF_PAYLOAD_" * 4000)
        csv_dir = self.tmp_path / "cfg_csv"
        csv_dir.mkdir(parents=True, exist_ok=True)
        csv_prof = csv_dir / "valhalla_routing_profiles_cfg.csv"
        csv_prof.write_text(Path("config/csv/valhalla_routing_profiles_cfg.csv").read_text(encoding="utf-8"), encoding="utf-8")
        csv_osm = csv_dir / "osm_sources_cfg.csv"
        csv_osm.write_text("osm_source_id,osm_bundle_id,country_iso2,pbf_filename,geofabrik_region,merge_order,enabled,contract_ref,code_entrypoint\nOSM_BE,be_national,BE,belgium.osm.pbf,europe/belgium,1,true,NONE,NONE\n", encoding="utf-8")
        csv_gprof = csv_dir / "gtfs_profiles_cfg.csv"
        csv_gprof.write_text(
            "profile_id,country_iso2,transit_reference_date,transit_reference_time,prune_polygon_scope,gtfs_min_stops_per_trip,calendar_patch_start_date,calendar_patch_end_date,stop_times_window,osm_bundle_id,enabled,contract_ref,code_entrypoint\n"
            "be_peak,BE,2026-12-10,08:00,BE_NATIONAL,2,20260101,20261231,ALL_DAY,be_national,true,NONE,NONE\n"
            "be_offpeak,BE,2026-12-10,14:00,BE_NATIONAL,2,20260101,20261231,ALL_DAY,be_national,true,NONE,NONE\n",
            encoding="utf-8",
        )
        cfg_peak: Dict[str, Any] = {
            **self.config,
            "global.valhalla_osm_pbf_path": pbf_p.as_posix(),
            "global.valhalla_routing_profiles_cfg_csv": csv_prof.as_posix(),
            "global.osm_sources_cfg_csv": csv_osm.as_posix(),
            "global.gtfs_profiles_cfg_csv": csv_gprof.as_posix(),
            "global.active_osm_bundle": "be_national",
            "global.active_gtfs_profile": "be_peak",
            "global.valhalla_cache_dir": (self.tmp_path / "vc_v3").as_posix(),
        }
        return pbf_p, csv_dir, csv_prof, csv_osm, csv_gprof, cfg_peak, dict(cfg_peak, **{"global.active_gtfs_profile": "be_offpeak"})
