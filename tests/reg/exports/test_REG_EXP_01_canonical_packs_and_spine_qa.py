# tests/reg/exports/test_REG_EXP_01_canonical_packs_and_spine_qa.py

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import MagicMock
import h3
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.logic_exp_build_canonical_packs import ExpBuildCanonicalPacksProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from executors.exec_exp_build_canonical_packs import ExpBuildCanonicalPacksExecutor
from tests.base_test import BaseGeoETLTest


class TestRegExp01CanonicalPacksAndSpineQa(BaseGeoETLTest):
    """[REG-EXP-01] [GLOBAL-ARC-36] [GLOBAL-ARC-43] [GLOBAL-ARC-50] Autonomous SPINE QA, 10 canonical packs, Z-Order chunking, KV_METADATA & E2E executor."""

    def test_REG_EXP_01_canonical_packs_and_spine_qa(self) -> None:
        V, v3 = ParquetContractValidator, ParquetContractValidator()
        raw_pts = [(50.805, 4.340, 3918000.0, 3082000.0), (50.815, 4.355, 3919000.0, 3083000.0), (49.683, 5.816, 4020000.0, 2955000.0), (49.659, 5.918, 4028000.0, 2952000.0), (50.802, 6.482, 4070000.0, 3080000.0), (50.851, 4.365, 3920500.0, 3087000.0), (50.861, 4.375, 3921500.0, 3088000.0), (49.756, 6.641, 4082000.0, 2962000.0)]
        sorted_geo = sorted((h3.str_to_int(h3.latlng_to_cell(la, lo, 12)), la, lo, x, y) for la, lo, x, y in raw_pts)
        dh_by_idx = (101, 101, 102, 103, 104, 101, 0, 105)
        cells = [(g[0], g[1], g[2], dh_by_idx[i], g[3], g[4]) for i, g in enumerate(sorted_geo)]
        c12s = [c[0] for c in cells]
        r9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)) for c in c12s]
        r8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8)) for c in c12s]
        r11s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 11)) for c in c12s]

        # 1) Prepare isolated parent ISO + Overture v3 source Parquets via given_parquet()
        wb_ctr = {**{k: v for k, v in V.get_wide_feature_bool_res12_contract().items() if not k.startswith("<")}, **{k: "BOOLEAN" for k in (
            "is_macro_cat_education_10m_pedestrian", "is_macro_cat_grocery_10m_pedestrian", "is_macro_cat_healthcare_10m_pedestrian",
            "is_macro_cat_park_10m_pedestrian", "is_macro_cat_quarter_commercial_10m_pedestrian", "is_macro_cat_restaurant_all_10m_pedestrian",
            "is_macro_cat_highway_access_10m_auto", "is_macro_cat_urban_core_30m_transit", "is_macro_cat_public_transit_10m_pedestrian",
        )}}
        wc_ctr = {**{k: v for k, v in V.get_wide_feature_count_res12_contract().items() if not k.startswith("<")}, **{k: "INTEGER" for k in (
            "bld_residential__house_local_count", "bld_residential__apartments_local_count", "bld_industrial__industrial_local_count",
            "macro_cat_education_10m_pedestrian_count", "macro_cat_education_15m_transit_count", "macro_cat_grocery_10m_pedestrian_count",
            "macro_cat_grocery_15m_transit_count", "macro_cat_healthcare_10m_pedestrian_count", "macro_cat_healthcare_15m_transit_count",
            "macro_cat_park_10m_pedestrian_count", "macro_cat_park_15m_transit_count", "macro_cat_quarter_commercial_10m_pedestrian_count",
            "macro_cat_quarter_commercial_10m_bicycle_count", "macro_cat_restaurant_all_10m_pedestrian_count", "macro_cat_restaurant_all_10m_bicycle_count",
            "macro_cat_highway_access_10m_auto_count", "macro_cat_highway_access_30m_auto_count", "poi_pharmacy_and_drug_store__pharmacy_10m_pedestrian_count",
            "poi_food_and_beverage_store__grocery_store_10m_pedestrian_count", "poi_hospital__hospital_15m_auto_count", "bld_education__school_10m_pedestrian_count",
            "highway_motorway_onramp_10m_auto_count", "macro_cat_urban_core_30m_transit_count", "macro_cat_urban_core_15m_auto_count",
            "nms_n1_retail_daily_10m_pedestrian_count", "nms_n2_quarter_commercial_10m_bicycle_count", "nms_n3_urban_core_hub_30m_transit_count",
            "macro_cat_public_transit_10m_pedestrian_count", "macro_cat_public_transit_30m_transit_count", "stop_stib__stop_bus_10m_pedestrian_count",
            "stop_stib__stop_tram_10m_pedestrian_count", "stop_stib__stop_metro_10m_pedestrian_count", "stop_sncb__stop_rail_15m_pedestrian_count",
            "stop_sncb__stop_rail_30m_auto_count", "stop_sncb__stop_rail_30m_transit_count", "stop_mobiliteit_lu__stop_rail_30m_transit_count", "stop_delfi_de__stop_bus_10m_pedestrian_count",
        )}}

        # Cell roles (indices 0..7): 0=ORPHAN_DUAL, 1=ORPHAN_TC, 2=ORPHAN_PED, 3=OK(LU/xborder_local), 4=ENCLAVE(DE Kreis/xborder_rail), 5=OK(BE), 6=MISSING_ADMIN, 7=OK(DE Trier)
        mag_rows, tt_rows, pyr_rows, omap_rows, wb_rows, wc_rows = [], [], [], [], [], []
        for idx, (c12, la, lo, dh, x, y) in enumerate(cells):
            wkt = f"ST_GeomFromText('MULTIPOINT(({x} {y}))')::GEOMETRY('EPSG:3035')"
            mag_rows.append({"h3_res12": c12, "h3_res11": r11s[idx], "h3_res9": r9s[idx], "h3_res8": r8s[idx], "div_hash_id": dh, "postcode": "'1180'", "street_fr": f"'Rue {idx}'", "n_buildings": 2 if idx != 6 else 0, "n_bosa_units": 3 if idx != 6 else 0, "n_stops": 1, "n_routes": 2, "has_tram": True, "has_bus": True, "daas_confidence_score": 0.9123456, "conf_3d_morpho": 0.85, "conf_road_attrs": 0.8, "geometry": wkt})
            tt_rows.append({"h3_res12": c12, "h3_res9": r9s[idx], "circuity_walk": 3.8123456 if idx == 4 else 1.2345678, "barrier_ratio_park_walk": 1.1, "tt1_sncb_rail_walk_s": 300})
            pyr_rows.append({"h3_res12": c12, "h3_res11": r11s[idx], "h3_res9": r9s[idx], "h3_res8": r8s[idx], "score_n1_retail_loco": 10.0, "score_n3_core_loco": 50.0})
            omap_rows.append({"h3_res12": c12, "origin_res11": r11s[idx], "anchor_res12": c12, "h3_res9": r9s[idx], "h3_res8": r8s[idx], "flow_direction": "'TWOWAY'", "d_orig_offset_m": 12.4})
            has_t = idx not in (0, 1)
            has_p = idx not in (0, 2)
            wb_rows.append({"h3_res12": c12, "h3_res9": r9s[idx], "h3_res8": r8s[idx], "div_hash_id": dh, "is_macro_cat_education_10m_pedestrian": has_p, "is_macro_cat_urban_core_30m_transit": has_t, "is_macro_cat_public_transit_10m_pedestrian": has_p})
            wc_rows.append({
                "h3_res12": c12, "h3_res9": r9s[idx], "h3_res8": r8s[idx], "div_hash_id": dh,
                "total_local_buildings_count": 2 if idx != 6 else 0, "total_local_bosa_units_count": 3 if idx != 6 else 0,
                "stop_stib__stop_bus_10m_pedestrian_count": 3 if idx in (3, 5) else 0,
                "stop_stib__stop_tram_10m_pedestrian_count": 1 if idx == 5 else 0,
                "stop_stib__stop_metro_10m_pedestrian_count": 2 if idx == 5 else 0,
                "stop_sncb__stop_rail_15m_pedestrian_count": 1 if idx == 5 else 0,
                "stop_sncb__stop_rail_30m_auto_count": 4 if idx == 5 else 0,
                "stop_sncb__stop_rail_30m_transit_count": 1 if idx == 4 else 0,
                "stop_mobiliteit_lu__stop_rail_30m_transit_count": 1 if idx == 4 else 0,
                "stop_delfi_de__stop_bus_10m_pedestrian_count": 2 if idx == 3 else 0,
            })

        div_lkp_rows = [
            {"div_hash_id": 101, "country_iso2": "'BE'", "region_scope": "'BE-BRU'", "language_zone": "'FR_NL'", "region_local": "'Brussels'", "admin_local": "'Bruxelles'", "locality_local": "'Uccle - Ukkel'", "neighborhood_local": "'Churchill'"},
            {"div_hash_id": 102, "country_iso2": "'BE'", "region_scope": "'BE-WAL'", "language_zone": "'FR'", "region_local": "'Wallonie'", "admin_local": "'Luxembourg'", "locality_local": "'Arlon'", "neighborhood_local": "'Centre'"},
            {"div_hash_id": 103, "country_iso2": "'LU'", "region_scope": "'LU-CAP'", "language_zone": "'FR_DE_LB'", "region_local": "'Luxembourg'", "admin_local": "'Capellen'", "locality_local": "'Stengefort'", "locality_fr": "'Steinfort'", "neighborhood_local": "'Capellen'"},
            {"div_hash_id": 104, "country_iso2": "'DE'", "region_scope": "'DE-NW'", "language_zone": "'DE'", "region_local": "'NRW'", "admin_local": "'Kreis Düren'", "locality_local": "'Düren'", "neighborhood_local": "'Mitte'"},
            {"div_hash_id": 105, "country_iso2": "'DE'", "region_scope": "'DE-RP'", "language_zone": "'DE'", "region_local": "'RLP'", "admin_local": "'Trier'", "locality_local": "'Mitte-Gartenfeld'", "neighborhood_local": "'Mitte'"},
        ]
        div_br_rows = [
            {"h3_cell": r9s[3], "hierarchy_level": 1, "division_id": "'d_be'", "country_iso2": "'BE'"},
            {"h3_cell": r9s[3], "hierarchy_level": 1, "division_id": "'d_lu'", "country_iso2": "'LU'"},
        ]
        t0d_rows = [{"entity_id": f"'t_{i}'", "tuple_slug": "'poi_pharmacy'", "target_res11": r11s[i], "target_res12": c12s[i], "x_3812": cells[i][4] + 100.0, "y_3812": cells[i][5] + 100.0, "walk_s_m": "'600:500'", "tc_s_m": "'900:1500'"} for i in range(3)]
        far_r9 = h3.str_to_int(h3.latlng_to_cell(52.5, 9.0, 9))
        halo_r9 = h3.str_to_int(h3.latlng_to_cell(50.85, 4.42, 9))
        poles_rows = [
            {"pole_id": "'p_in'", "pole_stratum_slug": "'nms_n1_retail_daily'", "level_id": "'N1'", "elected_cell_h3": r9s[0], "elected_h3_res": 9, "selection_regime": "'URBAN_ABS'", "r3_score_loco": 99.0, "entity_count_in_ring3": 12, "target_res11": r11s[0], "target_res9": r9s[0], "target_res8": r8s[0], "x_3812": cells[0][4], "y_3812": cells[0][5], "lon": cells[0][2], "lat": cells[0][1]},
            {"pole_id": "'p_halo'", "pole_stratum_slug": "'nms_n2_quarter_commercial'", "level_id": "'N2'", "elected_cell_h3": halo_r9, "elected_h3_res": 9, "selection_regime": "'URBAN_ABS'", "r3_score_loco": 88.0, "entity_count_in_ring3": 8, "target_res11": r11s[0] + 1, "target_res9": halo_r9, "target_res8": r8s[0], "x_3812": cells[0][4] + 5000.0, "y_3812": cells[0][5], "lon": 4.42, "lat": 50.85},
            {"pole_id": "'p_far'", "pole_stratum_slug": "'nms_n3_urban_core_hub'", "level_id": "'N3'", "elected_cell_h3": far_r9, "elected_h3_res": 9, "selection_regime": "'URBAN_ABS'", "r3_score_loco": 77.0, "entity_count_in_ring3": 5, "target_res11": r11s[0] + 2, "target_res9": far_r9, "target_res8": r8s[0], "x_3812": cells[0][4] + 80000.0, "y_3812": cells[0][5] + 80000.0, "lon": 9.0, "lat": 52.5},
        ]

        runs_base, ov_base = self.tmp_path / "data" / "runs", self.tmp_path / "overture"
        iso_run_dir, ov_run_dir = runs_base / "iso" / "ISO_20261213T090000_2026-11-18.0_brussels_brussels", runs_base / "overture" / "OVERTURE_20261213T080000_2026-11-18.0_brussels"
        ov_ds = ov_base / "2026-11-18.0" / "brussels"
        iso_run_dir.mkdir(parents=True, exist_ok=True); ov_ds.mkdir(parents=True, exist_ok=True)
        (iso_run_dir / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "iso", "active_toi": "brussels", "overture_release": "2026-11-18.0", "overture_dataset": "brussels", "overture_run_id": ov_run_dir.name, "res6_scope": ["861fa4047ffffff"]}), encoding="utf-8")

        src_specs: Tuple[Tuple[str, Path, Dict[str, str], List[Dict[str, Any]], str], ...] = (
            ("super_magnet_index", iso_run_dir / get_stage_dir_name(self.config, "build_daas_index_res12") / "super_magnet_index.parquet", V.get_super_magnet_index_contract(), mag_rows, "mag"),
            ("magnet_pyramid_scores_res12", iso_run_dir / get_stage_dir_name(self.config, "build_pyramid_poles_nms") / "magnet_pyramid_scores_res12.parquet", V.get_magnet_pyramid_scores_res12_contract(), pyr_rows, "pyr"),
            ("elected_nms_poles_res11", iso_run_dir / get_stage_dir_name(self.config, "build_pyramid_poles_nms") / "elected_nms_poles_res11.parquet", V.get_elected_nms_poles_res11_contract(), poles_rows, "pol"),
            ("targets_0d_point_res11", iso_run_dir / get_stage_dir_name(self.config, "prep_targets_0d_point") / "targets_0d_point_res11.parquet", V.get_targets_0d_point_res11_contract(), t0d_rows, "t0d"),
            ("res12_tt_matrix", iso_run_dir / get_stage_dir_name(self.config, "compute_tt_matrix_res12") / "res12_tt_matrix.parquet", V.get_tt_matrix_res12_contract(), tt_rows, "ttm"),
            ("wide_feature_bool_res12", iso_run_dir / get_stage_dir_name(self.config, "build_wide_feature_table_res12") / "wide_feature_bool_res12.parquet", wb_ctr, wb_rows, "wb"),
            ("wide_feature_count_res12", iso_run_dir / get_stage_dir_name(self.config, "build_wide_feature_table_res12") / "wide_feature_count_res12.parquet", wc_ctr, wc_rows, "wc"),
            ("ov_division_lookup", ov_run_dir / "derived/morphology/ov_division_lookup.parquet", v3.get_contract("ov_division_lookup"), div_lkp_rows, "dlkp"),
            ("division_h3_res9_bridge", ov_run_dir / "derived/divisions/division_h3_res9_bridge.parquet", V.get_overture_division_bridge_contract(), div_br_rows, "dbr"),
            ("ov_origin_res12_to_res11_map", ov_run_dir / "derived/routing/ov_origin_res12_to_res11_map.parquet", v3.get_contract("ov_origin_res12_to_res11_map"), omap_rows, "omap"),
            ("ov_targets_1d_line_res11", ov_run_dir / "derived/routing/ov_targets_1d_line_res11.parquet", v3.get_contract("ov_targets_1d_line_res11"), [], "t1d"),
            ("ov_targets_2d_single_street", ov_run_dir / "derived/routing/ov_targets_2d_single_street.parquet", v3.get_contract("ov_targets_2d_single_street"), [], "t2s1"),
            ("ov_targets_2d_multi_street", ov_run_dir / "derived/routing/ov_targets_2d_multi_street.parquet", v3.get_contract("ov_targets_2d_multi_street"), [], "t2sn"),
        )
        src_tbls: Dict[str, Path] = {}
        for skey, dst_p, ctr, srows, stag in src_specs:
            dst_p.parent.mkdir(parents=True, exist_ok=True)
            dst_p.write_bytes(self.given_parquet(f"t_{stag}", ctr, srows, filename=f"src_{stag}.parquet").read_bytes())
            src_tbls[skey] = dst_p

        # 2) Run processor with forced Z-Order chunking (max_rows_per_file=2, chunk_threshold_mb=0)
        cfg_p = dict(self.config, **{
            "exp_build_canonical_packs.parent_iso_run": iso_run_dir.name, "exp_build_canonical_packs.catalog_version": "v1.0",
            "exp_build_canonical_packs.release_mode": "TEST_ONLY", "exp_build_canonical_packs.max_rows_per_file": 2,
            "exp_build_canonical_packs.chunk_threshold_mb": 0, "exp_build_canonical_packs.poles_halo_buffer_km": 15.0,
            "exp_build_canonical_packs.export_ascii_reports": True, "global.output_base_dir": runs_base.as_posix(),
            "global.overture_base_dir": ov_base.as_posix(), "global.export_parquet": True,
        })
        rel_dir = self.tmp_path / "release_v1.0"
        rep_out = self.tmp_path / "stage10_out"
        proc = ExpBuildCanonicalPacksProcessor(self.db, config=cfg_p)
        proc.conn = (spy_drop := MagicMock(wraps=self.db))
        try:
            res = proc.process_canonical_packs(src_tbls, rel_dir, parent_iso_run_dir=iso_run_dir, reports_out_dir=rep_out, root_dir=Path("."))
        finally:
            proc.conn = self.db
        drop_sqls = [str(c.args[0]) for c in spy_drop.execute.call_args_list if c.args]
        i0, i1 = next(i for i, s in enumerate(drop_sqls) if "tmp_exp_spine_qa" in s), next(i for i, s in enumerate(drop_sqls) if "tmp_exp_poles_src" in s)
        assert any(all(f"DROP TABLE IF EXISTS {t}" in s for t in ("tmp_exp_pop_flags", "tmp_exp_r8_countries", "tmp_exp_tgrid", "tmp_exp_spatial_orphans")) for s in drop_sqls[i0 + 1 : i1])

        # Verify autonomous SPINE QA (all 6 codes + strict xborder disjointness)
        st = res["spine_stats"]
        assert st["spine_cells"] == 8 and st["is_xborder_local"] == 1 and st["is_xborder_rail_hub"] == 1
        assert (st["qa_orphan_dual"], st["qa_orphan_tc"], st["qa_orphan_ped"], st["qa_missing_admin"], st["qa_enclave_barrier"], st["qa_ok"]) == (1, 1, 1, 1, 1, 3)
        assert (rep_out / "reports/audit_exp_canonical_packs.parquet").is_file() and (rep_out / "reports/01_report_exp_canonical_packs.txt").is_file()

        # Verify chunking (8 rows / 2 = 4 chunks strictly ascending & disjoint), DE/LU normalization & FLOAT rounding
        corr_parts = sorted((rel_dir / "data/canonical/pack_spine_res12/territory=benelux_fr_de_corridor").glob("part-*.parquet"))
        assert [p.name for p in corr_parts] == [f"part-{i:05d}.parquet" for i in range(4)]
        prev_max, corr_by_h3 = -1, {}
        for cp in corr_parts:
            tbl = pq.read_table(cp)
            assert pa.types.is_float32(tbl.schema.field("data_confidence_score").type)
            vals = tbl["h3_res12"].to_pylist()
            assert vals == sorted(vals) and min(vals) > prev_max
            prev_max = max(vals)
            for r in tbl.to_pylist(): corr_by_h3[r["h3_res12"]] = r
        assert corr_by_h3[c12s[3]]["municipality_name"] == "Steinfort" and corr_by_h3[c12s[4]]["municipality_name"] == "Düren" and corr_by_h3[c12s[7]]["municipality_name"] == "Trier"
        assert abs(corr_by_h3[c12s[0]]["data_confidence_score"] - 0.9123) < 1e-6 and "Stengefort" not in {r["municipality_name"] for r in corr_by_h3.values()} and "Mitte-Gartenfeld" not in {r["municipality_name"] for r in corr_by_h3.values()}

        be_rows = pq.read_table(rel_dir / "data/canonical/pack_spine_res12/territory=be_national/part-00000.parquet").to_pylist()
        assert all(r["country_iso2"] == "BE" and r["qa_status_code"] != "QA_MISSING_ADMIN" for r in be_rows)
        assert pq.read_metadata(rel_dir / "data/canonical/pack_spine_res12/territory=sample_brussels_uccle/part-00000.parquet").num_rows >= 2 and pq.read_metadata(rel_dir / "data/canonical/pack_spine_res12/territory=sample_arlon_lux_border/part-00000.parquet").num_rows == 2 and pq.read_metadata(rel_dir / "data/canonical/pack_spine_res12/territory=euregio_meuse_rhin/part-00000.parquet").num_rows == 1

        # Verify denormalized admin cols (0..3), exact col counts, CDLA_2_0 license & parity vs pack_spine_res12 on all 8 packs 02..05
        admin_cols = ["h3_res12", "country_iso2", "municipality_name", "street_name"]
        spine_be_admin = [(r["h3_res12"], r["country_iso2"], r["municipality_name"], r["street_name"]) for r in be_rows]
        exp_denorm = {"pack_local_res12": 43, "pack_magnets_res12_bool": 11, "pack_magnets_res12_pro": 26, "pack_magnets_res12_ent": 31, "pack_poles_hierarchy_res12": 38, "pack_gtfs_tt_res12_bool": 7, "pack_gtfs_tt_res12_mob": 36, "pack_gtfs_tt_res12_full": 61}
        for pid, exp_cnt in exp_denorm.items():
            ctr_keys = list(v3.get_contract(pid).keys())
            assert ctr_keys[:4] == admin_cols and len(ctr_keys) == exp_cnt
            pq_be = rel_dir / f"data/canonical/{pid}/territory=be_national/part-00000.parquet"
            psch = pq.read_schema(pq_be)
            pmeta = {k.decode(): v.decode() for k, v in (psch.metadata or {}).items()}
            assert psch.names[:4] == admin_cols and len(psch.names) == exp_cnt and "CDLA_2_0" in pmeta["license"]
            assert all(pa.types.is_string(psch.field(c).type) for c in admin_cols[1:])
            assert [(r["h3_res12"], r["country_iso2"], r["municipality_name"], r["street_name"]) for r in pq.read_table(pq_be, columns=admin_cols).to_pylist()] == spine_be_admin

        # Verify FLOAT rounding on pack_local_res12 + 16-col poles_hierarchy_ref (country_iso2, municipality_name, halo)
        loc_be_tbl = pq.read_table(rel_dir / "data/canonical/pack_local_res12/territory=be_national/part-00000.parquet")
        assert pa.types.is_float32(loc_be_tbl.schema.field("walk_circuity_ratio").type) and abs(loc_be_tbl["walk_circuity_ratio"].to_pylist()[0] - 1.2346) < 1e-6
        poles_be_tbl = pq.read_table(rel_dir / "data/canonical/poles_hierarchy_ref/territory=be_national/poles_hierarchy_ref.parquet")
        assert poles_be_tbl.schema.names[:3] == ["pole_id", "country_iso2", "municipality_name"] and len(poles_be_tbl.schema.names) == 16
        poles_be = {r["pole_id"]: (r["country_iso2"], r["municipality_name"], r["is_external_halo_pole"]) for r in poles_be_tbl.to_pylist()}
        assert poles_be["p_in"] == ("BE", "Uccle - Ukkel", False) and poles_be["p_halo"][2] is True and "p_far" not in poles_be

        # Verify strict dtypes, 0 WKB, 0 forbidden col, and 4 KV_METADATA keys across every exported file
        for fp in res["exported_files"]:
            sch = pq.read_schema(fp)
            meta = {k.decode(): v.decode() for k, v in (sch.metadata or {}).items()}
            assert "geo" not in meta and all(meta.get(k) for k in ("attribution", "license", "schema_version", "catalog_version"))
            assert meta["catalog_version"] == "v1.0"
            for f in sch:
                assert not (pa.types.is_unsigned_integer(f.type) or pa.types.is_int8(f.type) or pa.types.is_int16(f.type))
                assert not any(pat.search(f.name) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS)

        # 3) Negative Fail-Fast checks on cardinality & xborder disjointness
        self.given_table("tmp_exp_spine_qa", {"h3_res12": "BIGINT", "country_iso2": "VARCHAR", "is_xborder_local": "BOOLEAN", "is_xborder_rail_hub": "BOOLEAN", "qa_status_code": "VARCHAR"}, [{"h3_res12": c12s[0], "country_iso2": "'BE'", "is_xborder_local": True, "is_xborder_rail_hub": True, "qa_status_code": "'OK'"}])
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
            proc.assert_spine_and_packs_invariants(f"read_parquet('{src_tbls['wide_feature_count_res12'].as_posix()}')", f"read_parquet('{src_tbls['super_magnet_index'].as_posix()}')", None, [], "v1.0")
        self.db.execute("DROP TABLE IF EXISTS tmp_exp_spine_qa")
        self.given_table("tmp_exp_spine_qa", {"h3_res12": "BIGINT", "country_iso2": "VARCHAR", "is_xborder_local": "BOOLEAN", "is_xborder_rail_hub": "BOOLEAN", "qa_status_code": "VARCHAR"}, [{"h3_res12": c, "country_iso2": "'BE'", "is_xborder_local": True, "is_xborder_rail_hub": True, "qa_status_code": "'OK'"} for c in c12s])
        with pytest.raises(ValueError, match=r"\[REG-EXP-01\].*Disjointness"):
            proc.assert_spine_and_packs_invariants(f"read_parquet('{src_tbls['wide_feature_count_res12'].as_posix()}')", f"read_parquet('{src_tbls['super_magnet_index'].as_posix()}')", None, [], "v1.0")

        # 4) E2E ExpBuildCanonicalPacksExecutor in isolated TEST_ONLY capsule
        exp_run_dir = runs_base / "exports" / "EXP_20261213T100000_2026-11-18.0_brussels_v1.0"
        exp_run_dir.mkdir(parents=True, exist_ok=True)
        cfg_e2e = dict(cfg_p, **{"exp_build_canonical_packs.max_rows_per_file": 2500000, "exp_build_canonical_packs.chunk_threshold_mb": 500})
        ExpBuildCanonicalPacksExecutor(cfg_e2e, exp_run_dir, "exp_build_canonical_packs", {}).execute()
        assert not (ov_ds / "derived").exists()
        assert (exp_run_dir / "release_v1.0/data/canonical/pack_spine_res12/territory=be_national/part-00000.parquet").is_file() and (exp_run_dir / "release_v1.0/data/canonical/poles_hierarchy_ref/territory=be_national/poles_hierarchy_ref.parquet").is_file() and (exp_run_dir / "10_exp_build_canonical_packs/reports/audit_exp_canonical_packs.parquet").is_file()

        # 5) Stratified ZSTD probe in _export_pack_zorder_chunked (skip part-00000 above 1.10x threshold, monolith below, error cleanup)
        probe_ctr = {"h3_res12": "BIGINT", "country_iso2": "VARCHAR"}
        probe_h3s = sorted(c12s[0] + i * 100 for i in range(12))
        self.given_table("tmp_probe_spine", {"h3_res12": "BIGINT"}, [{"h3_res12": h} for h in probe_h3s])
        self.given_table("v_probe_pack", probe_ctr, [{"h3_res12": h, "country_iso2": "'BE'"} for h in probe_h3s])
        self.given_table("tmp_probe_small", {"h3_res12": "BIGINT"}, [{"h3_res12": h} for h in probe_h3s[:3]])
        probe_kv = {"attribution": "Test", "license": "CDLA_2_0", "schema_version": "1.0.0", "catalog_version": "v1.0"}
        spy_conn = MagicMock(wraps=self.db)
        proc.conn = spy_conn
        try:
            dir_over = self.tmp_path / "probe_over/territory=corridor"
            recs_over = proc._export_pack_zorder_chunked("pack_gtfs_tt_res12_full", "v_probe_pack", "tmp_probe_spine", dir_over, probe_ctr, probe_kv, max_rows_per_file=4, chunk_threshold_mb=0.0001)
            sqls_over = [str(c.args[0]) for c in spy_conn.execute.call_args_list if c.args]
            assert any(".pack_gtfs_tt_res12_full.probe.tmp." in s for s in sqls_over) and not any(".part-00000.tmp." in s and "SEMI JOIN" in s for s in sqls_over)
            parts_over = sorted(dir_over.glob("part-*.parquet"))
            assert list(dir_over.glob(".*.tmp.*")) == [] and [p.name for p in parts_over] == ["part-00000.parquet", "part-00001.parquet", "part-00002.parquet"]
            assert sum(r["rows"] for r in recs_over) == 12 and [h for p in parts_over for h in pq.read_table(p)["h3_res12"].to_pylist()] == probe_h3s

            spy_conn.execute.reset_mock()
            dir_under = self.tmp_path / "probe_under/territory=be_national"
            recs_under = proc._export_pack_zorder_chunked("pack_gtfs_tt_res12_full", "v_probe_pack", "tmp_probe_spine", dir_under, probe_ctr, probe_kv, max_rows_per_file=4, chunk_threshold_mb=500.0)
            sqls_under = [str(c.args[0]) for c in spy_conn.execute.call_args_list if c.args]
            assert any(".pack_gtfs_tt_res12_full.probe.tmp." in s for s in sqls_under) and not any("tmp_exp_chunk_keys" in s for s in sqls_under)
            assert list(dir_under.glob(".*.tmp.*")) == [] and [p.name for p in sorted(dir_under.glob("part-*.parquet"))] == ["part-00000.parquet"] and len(recs_under) == 1 and recs_under[0]["rows"] == 12

            dir_small = self.tmp_path / "probe_small/territory=mini"
            recs_small = proc._export_pack_zorder_chunked("pack_spine_res12", "v_probe_pack", "tmp_probe_small", dir_small, probe_ctr, probe_kv, max_rows_per_file=2, chunk_threshold_mb=500.0)
            assert list(dir_small.glob(".*.tmp.*")) == [] and len(recs_small) == 1 and recs_small[0]["rows"] == 3

            dir_err = self.tmp_path / "probe_err/territory=broken"
            with pytest.raises(RuntimeError, match=r"\[REG-EXP-01\] \[GLOBAL-ARC-43\]"):
                proc._export_pack_zorder_chunked("pack_gtfs_tt_res12_full", "v_missing_probe", "tmp_probe_spine", dir_err, probe_ctr, probe_kv, max_rows_per_file=4, chunk_threshold_mb=500.0)
            assert list(dir_err.glob("*")) == []
        finally:
            proc.conn = self.db
