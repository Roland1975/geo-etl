# tests/reg/exports/mixin_exports.py

import json, shutil
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import h3, pyarrow.parquet as pq, pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import load_commercial_territories_cfg, validate_commercial_exports_catalog
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from tests.base_test import BaseGeoETLTest

DATARADE_CANONICAL_PACKS: Tuple[str, ...] = (
    "pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro",
    "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full",
)
DATARADE_GEO_META_BYTES: bytes = json.dumps(
    {"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Polygon"]}}}
).encode("utf-8")


class ExportsSuiteMixin(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-28] [GLOBAL-ARC-31] Shared contractual 10-territory Datarade fixture builder."""

    def default_datarade_pts(
        self, primary_street: str = "Rue Business", include_no_rail: bool = False, include_unknown: bool = True,
    ) -> List[Tuple[Any, ...]]:
        """Build canonical 9-field sample points (lat, lon, country, scope, municipality, street, qa, rail_tc_s, far)."""
        pts: List[Tuple[Any, ...]] = [
            (50.8150, 4.3550, "BE", "BE-BRU", "Uccle - Ukkel", primary_street, "OK", 600, 1.26),
            (50.8155, 4.3555, "BE", "BE-BRU", "Uccle - Ukkel", primary_street, "OK", 600, 1.26),
            (50.8160, 4.3560, "BE", "BE-BRU", "Uccle - Ukkel", primary_street, "OK", 600, 1.26),
            (50.8120, 4.3510, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Villa", "OK", 600, 0.30),
            (50.8125, 4.3515, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Villa", "OK", 600, 0.30),
            (50.8130, 4.3520, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Villa", "OK", 600, 0.30),
            (50.8220, 4.3710, "BE", "BE-BRU", "Ixelles - Elsene", "Avenue Louise", "OK", 600, 1.26),
        ]
        if include_no_rail:
            pts.extend([
                (50.8250, 4.3650, "BE", "BE-BRU", "Uccle - Ukkel", "Rue NoRail", "OK", None, 1.26),
                (50.8255, 4.3655, "BE", "BE-BRU", "Uccle - Ukkel", "Rue NoRail", "OK", None, 1.26),
                (50.8260, 4.3660, "BE", "BE-BRU", "Uccle - Ukkel", "Rue NoRail", "OK", None, 1.26),
            ])
        pts.extend([
            (49.6830, 5.8170, "BE", "BE-WAL", "Arlon", "Rue Arlon", "ENCLAVE_BARRIER", 600, 1.26),
            (49.6600, 5.9150, "LU", "LU", "Steinfort", "Rue Lux", "OK", 600, 1.26),
        ])
        if include_unknown:
            pts.append((51.1000, 3.1000, "UNKNOWN", "BE-VLG", "Coast", "Rue UnknownMax", "QA_MISSING_ADMIN", 600, 1.26))
        pts.append((50.8170, 4.3570, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Orphan", "QA_ROUTING_ORPHAN_WALK", 600, 1.26))
        return pts

    def build_datarade_10t_fixture(
        self, prefix: str, *, primary_street: str = "Rue Business", include_no_rail: bool = False, include_unknown: bool = True,
        extra_modes: Optional[Mapping[str, Sequence[Tuple[Any, ...]]]] = None, slug_mode_map: Optional[Mapping[str, str]] = None,
        be_brussels_poi_focus: bool = False, r9_poi_base: int = 12,
    ) -> Tuple[Path, Path, Path, Dict[str, Any]]:
        """Materialize contractual 10-territory canonical packs and Res 9 rollups under tmp_path/release_v1.0."""
        v3, catalog = ParquetContractValidator(), validate_commercial_exports_catalog(root_dir=Path("."))
        pts_all = self.default_datarade_pts(primary_street=primary_street, include_no_rail=include_no_rail, include_unknown=include_unknown)
        modes: Dict[str, Sequence[Tuple[Any, ...]]] = {
            "full": pts_all, "bru": [p for p in pts_all if p[2] == "BE" and p[3] == "BE-BRU"], "arl": [p for p in pts_all if p[2] != "UNKNOWN"],
        }
        if extra_modes:
            modes.update(extra_modes)
        eff_slug_map = dict(slug_mode_map) if slug_mode_map is not None else {"sample_brussels_uccle": "bru", "sample_arlon_lux_border": "arl"}
        active_modes = {"full", *eff_slug_map.values()}
        tpl_by_mode: Dict[str, Dict[str, bytes]] = {}
        for mode_k, pts in modes.items():
            if mode_k not in active_modes:
                continue
            h12s = [h3.str_to_int(h3.latlng_to_cell(p[0], p[1], 12)) for p in pts]
            h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
            h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
            boosts = [900 if p[2] == "UNKNOWN" else (50 if p[7] is None else 0) for p in pts]
            adms = [{"country_iso2": f"'{p[2]}'", "municipality_name": f"'{p[4]}'", "street_name": f"'{p[5]}'"} for p in pts]
            gtfs_rows: List[Dict[str, Any]] = [{"h3_res12": h12s[i], **adms[i], "has_local_bus_route": False, "has_local_tram_route": False, "cat_public_transit_10m_ped_cnt": 14 + i + boosts[i], "cat_public_transit_30m_tc_cnt": 24, "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_tram_stop_walk_s": 150, "tt1_metro_stop_walk_s": 300, "tt1_rail_station_walk_s": 420, "tt1_rail_station_bike_s": 240, "tt1_rail_station_transit_s": ("NULL" if pts[i][7] is None else pts[i][7]), "tt1_rail_station_auto_s": 360, "tt1_motorway_onramp_auto_s": 240, "tt1_primary_road_auto_s": 120, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))]
            pack_rows: Dict[str, List[Dict[str, Any]]] = {
                "pack_spine_res12": [{"h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i], "lat": pts[i][0], "lon": pts[i][1], **adms[i], "language_zone": "'FR'", "region_scope": f"'{pts[i][3]}'", "region_name": "'Brussels'", "admin_province_name": "'Brussels'", "postcode": "'1180'", "is_xborder_local": True, "is_xborder_rail_hub": False, "data_confidence_score": 0.95, "conf_3d_morpho": 0.9, "conf_road_attrs": 0.9, "qa_status_code": f"'{pts[i][6]}'"} for i in range(len(pts))],
                "pack_local_res12": [{"h3_res12": h12s[i], **adms[i], "road_class": "'residential'", "n_buildings": 5 + i + boosts[i], "n_addresses": 6 + i, "n_bosa_units": 8 + i + boosts[i], "local_house_cnt": 4, "built_coverage_2d": 0.11, "floor_area_ratio_3d": pts[i][8], "residential_purity_3d": 0.8, "true_canopy_ratio": 0.11, "calm_street_ratio": 0.8, "walk_circuity_ratio": 1.35, "barrier_park_walk_ratio": 1.25, "quiet_motorway_access_ratio": 1.45, "dist_park_perim_m": 1 if pts[i][2] == "UNKNOWN" else (200 + i * 10), "local_industrial_cnt": 1 + i + boosts[i]} for i in range(len(pts))],
                "pack_magnets_res12_pro": [{"h3_res12": h12s[i], **adms[i], "local_poi_cnt": (45 if pts[i][4] == "Bruxelles - Brussel" else 0) if (be_brussels_poi_focus and mode_k == "be") else (3 + i + boosts[i]), "independent_poi_ratio": 0.65, "brand_affluence_score": 0.11, "medical_specialist_ratio": 0.1, "cat_grocery_10m_ped_cnt": 4, "cat_quarter_commercial_10m_bike_cnt": 5, "cat_restaurant_10m_bike_cnt": 15, "cat_park_10m_ped_cnt": 2, "cat_highway_access_10m_auto_cnt": 2} for i in range(len(pts))],
                "pack_poles_hierarchy_res12": [{"h3_res12": h12s[i], **adms[i], "gravity_n1_retail_score": 12.5, "gravity_n2_commercial_score": 25.11 + i + boosts[i], "gravity_n3_urban_core_score": 40.26, "tt1_n1_retail_daily_walk_s": 180, "tt1_n2_quarter_comm_walk_s": 240, "tt1_n2_quarter_comm_bike_s": 120, "tt1_n3_urban_core_transit_s": 900, "tt1_n3_urban_core_auto_s": 700, "has_cat_urban_core_30m_tc": True} for i in range(len(pts))],
                "poles_hierarchy_ref": [{"pole_id": f"'pole_{i}'", "country_iso2": f"'{pts[i][2]}'", "municipality_name": f"'{pts[i][4]}'", "pole_stratum_slug": "'N2_COMMERCE'", "pole_level_id": "'LEVEL_2_RES10_RING3'", "pole_elected_h3": h9s[i], "pole_elected_h3_res": 9, "pole_selection_regime": "'URBAN_ABS'", "pole_gravity_loco_score": 45.0 + i, "pole_entity_ring3_cnt": 15 + i, "pole_target_res11": h12s[i], "pole_target_res9": h9s[i], "pole_target_res8": h8s[i], "pole_lat": pts[i][0], "pole_lon": pts[i][1], "is_external_halo_pole": False} for i in range(len(pts))],
                "pack_gtfs_tt_res12_mob": gtfs_rows, "pack_gtfs_tt_res12_full": gtfs_rows,
            }
            seen_r9: Dict[int, int] = {}
            for i, h9 in enumerate(h9s):
                seen_r9.setdefault(h9, i)
            r9_rows: List[Dict[str, Any]] = [{"h3_res9": h9, "h3_res9_hex": f"'{h9:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1, "n_buildings_sum": 120 + i + boosts[i], "n_addresses_sum": 8, "n_bosa_units_sum": 250, "local_poi_cnt_sum": r9_poi_base + i, "local_transit_stop_cnt_sum": 3, "brand_affluence_score_avg": 0.11, "true_canopy_ratio_avg": 0.21, "built_coverage_2d_avg": 0.11, "tt1_rail_station_transit_s_med": 600, "tt1_n3_urban_core_auto_s_med": 700, "xborder_local_share_pct": 50.0} for h9, i in seen_r9.items()]
            r9_geo_rows = [{**row, "geometry": f"ST_GeomFromText('POLYGON(({row['lon']} {row['lat']},{row['lon']+0.01} {row['lat']},{row['lon']+0.01} {row['lat']+0.01},{row['lon']} {row['lat']+0.01},{row['lon']} {row['lat']}))')"} for row in r9_rows]
            bmap = {pk: self.given_parquet(f"{prefix}_{mode_k}_{pk}", v3.get_contract(pk), rows, filename=f"{prefix}_{mode_k}_{pk}.parquet").read_bytes() for pk, rows in pack_rows.items()}
            bmap["rollup_res9"] = self.given_parquet(f"{prefix}_{mode_k}_r9", v3.get_contract("rollup_res9"), r9_rows, filename=f"{prefix}_{mode_k}_r9.parquet").read_bytes()
            geo_p = self.given_parquet(f"{prefix}_{mode_k}_r9g", v3.get_contract("rollup_geo_res9"), r9_geo_rows, filename=f"{prefix}_{mode_k}_r9g.parquet")
            gt = pq.read_table(geo_p.as_posix())
            pq.write_table(gt.replace_schema_metadata({**(gt.schema.metadata or {}), b"geo": DATARADE_GEO_META_BYTES}), geo_p.as_posix(), compression="ZSTD")
            bmap["rollup_geo_res9"] = geo_p.read_bytes()
            tpl_by_mode[mode_k] = bmap
        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        for slug in catalog["territories"]:
            bm = tpl_by_mode[eff_slug_map.get(slug, "full")]
            for pk in DATARADE_CANONICAL_PACKS:
                d = c_root / pk / f"territory={slug}"; d.mkdir(parents=True, exist_ok=True)
                (d / "part-00000.parquet").write_bytes(bm[pk])
                if pk == "pack_gtfs_tt_res12_full":
                    (d / "part-00001.parquet").write_bytes(bm[pk])
            for sub_p, fn, raw_b in ((r_root / "parquet" / "rollup_res9" / f"territory={slug}", "rollup_res9.parquet", bm["rollup_res9"]), (r_root / "geoparquet" / "rollup_geo_res9" / f"territory={slug}", "rollup_geo_res9.geoparquet", bm["rollup_geo_res9"]), (r_root / "gpkg" / f"territory={slug}", "rollup_res9.gpkg", b"GPKG9"), (r_root / "csv_gz" / f"territory={slug}", "rollup_res9.csv.gz", b"CSV9")):
                sub_p.mkdir(parents=True, exist_ok=True); (sub_p / fn).write_bytes(raw_b)
        return rel_dir, c_root, r_root, catalog

    def assert_catalog_mutation_fails(
        self, base_sim: Path, rel_csv: str, prefix: str, cases: Sequence[Tuple[str, str]], *, append: bool = False,
    ) -> None:
        """Copy base_sim, apply each CSV mutation (replace or append), and assert [REG-EXP-01] ValueError."""
        for idx, (old, new) in enumerate(cases):
            sim_dir = self.tmp_path / f"{prefix}_{idx}"
            shutil.copytree(base_sim, sim_dir)
            csv_p = sim_dir / rel_csv
            raw = csv_p.read_text(encoding="utf-8")
            csv_p.write_text(f"{raw}{new}" if append else raw.replace(old, new, 1), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
                validate_commercial_exports_catalog(sim_dir)

    def build_stage30_portal_fixture(self) -> Tuple[Path, Path, Path, Path, Dict[str, Any], List[Dict[str, Any]]]:
        """Materialize 10-territory spine/r9/r8/gpkg/csv_gz & country_envelopes fixture for Stage 30 tests."""
        v3 = ParquetContractValidator()
        spine_c, r9_c, r8_c = v3.get_contract("pack_spine_res12"), v3.get_contract("rollup_res9"), v3.get_contract("rollup_res8")
        pts = [(50.815, 4.355, "BE", "BE-BRU", "Uccle"), (49.683, 5.817, "BE", "BE-WAL", "Arlon"), (49.660, 5.915, "LU", "LU", "Steinfort"), (50.629, 3.057, "FR", "FR-HDF", "Lille"), (50.851, 5.691, "NL", "NL-LI", "Maastricht"), (50.775, 6.084, "DE", "DE-NW", "Aachen")]
        synth_rows: List[Dict[str, Any]] = []
        for lat, lon, c_iso, reg, muni in pts:
            h12 = h3.str_to_int(h3.latlng_to_cell(lat, lon, 12))
            h9, h8 = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h12), 9)), h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h12), 8))
            synth_rows.append({"h3_res12": h12, "h3_res12_hex": f"'{h12:x}'", "h3_res9": h9, "h3_res8": h8, "lat": lat, "lon": lon, "country_iso2": f"'{c_iso}'", "region_scope": f"'{reg}'", "municipality_name": f"'{muni}'", "street_name": "'Rue Test'", "is_xborder_local": c_iso in ("BE", "LU"), "is_xborder_rail_hub": False, "data_confidence_score": 0.9, "qa_status_code": "'OK'"})
        territories = load_commercial_territories_cfg(Path("."))
        rel_dir = self.tmp_path / "release_v1.0"
        canonical_root, rollups_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        unk_h12 = h3.str_to_int(h3.latlng_to_cell(50.816, 4.356, 12))
        unk_row = {**synth_rows[0], "h3_res12": unk_h12, "h3_res12_hex": f"'{unk_h12:x}'", "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(unk_h12), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(unk_h12), 8)), "country_iso2": "'UNKNOWN'", "qa_status_code": "'QA_MISSING_ADMIN'"}
        slug_subs = {"benelux_fr_de_corridor": [*synth_rows, unk_row], "be_national": [r for r in synth_rows if r["country_iso2"] == "'BE'"], "lu_national": [r for r in synth_rows if r["country_iso2"] == "'LU'"], "sample_brussels_uccle": [synth_rows[0]], "lu_crossborder_basin": [r for r in synth_rows if r["country_iso2"] in ("'BE'", "'LU'")], "sample_arlon_lux_border": [r for r in synth_rows if r["country_iso2"] in ("'BE'", "'LU'")]}
        for slug in territories:
            sub = slug_subs[slug] if slug in slug_subs else ([synth_rows[3]] if "lille" in slug else ([synth_rows[4], synth_rows[5]] if "euregio" in slug else [synth_rows[0]]))
            s_dir, r9_dir, r8_dir = canonical_root / "pack_spine_res12" / f"territory={slug}", rollups_root / "parquet" / "rollup_res9" / f"territory={slug}", rollups_root / "parquet" / "rollup_res8" / f"territory={slug}"
            r9g_d, gpkg_d, csv_d = rollups_root / "geoparquet" / "rollup_geo_res9" / f"territory={slug}", rollups_root / "gpkg" / f"territory={slug}", rollups_root / "csv_gz" / f"territory={slug}"
            for d in (s_dir, r9_dir, r8_dir, r9g_d, gpkg_d, csv_d):
                d.mkdir(parents=True, exist_ok=True)
            (s_dir / "part-00000.parquet").write_bytes(self.given_parquet(f"sp_{slug}", spine_c, sub, filename=f"sp_{slug}.parquet").read_bytes())
            r9_rows = [{"h3_res9": r["h3_res9"], "h3_res9_hex": f"'{r['h3_res9']:x}'", "lat": r["lat"], "lon": r["lon"], "country_iso2_dominant": r["country_iso2"], "active_cells_res12_cnt": 1} for r in sub]
            r8_rows = [{"h3_res8": r["h3_res8"], "h3_res8_hex": f"'{r['h3_res8']:x}'", "lat": r["lat"], "lon": r["lon"], "country_iso2_dominant": r["country_iso2"], "active_cells_res12_cnt": 1} for r in sub]
            r9_bytes = self.given_parquet(f"r9_{slug}", r9_c, r9_rows, filename=f"r9_{slug}.parquet").read_bytes()
            (r9_dir / "rollup_res9.parquet").write_bytes(r9_bytes)
            (r9g_d / "rollup_geo_res9.geoparquet").write_bytes(r9_bytes)
            (r8_dir / "rollup_res8.parquet").write_bytes(self.given_parquet(f"r8_{slug}", r8_c, r8_rows, filename=f"r8_{slug}.parquet").read_bytes())
            for rk in ("res9", "res8"):
                (gpkg_d / f"rollup_{rk}.gpkg").write_bytes(b"GPKG")
                (csv_d / f"rollup_{rk}.csv.gz").write_bytes(b"CSVGZ")
        ov_div_dir = self.tmp_path / "ov_div"; ov_div_dir.mkdir(parents=True, exist_ok=True)
        (ov_div_dir / "country_envelopes.parquet").write_bytes(self.given_parquet("env_be", v3.get_contract("country_envelopes"), [{"country_iso2": "'BE'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((4.2 50.7,4.6 50.7,4.6 50.9,4.2 50.9,4.2 50.7)))')"}], filename="country_envelopes.parquet").read_bytes())
        return rel_dir, canonical_root, rollups_root, ov_div_dir, territories, synth_rows

    def build_stage10_canonical_packs_fixture(self) -> Tuple[ParquetContractValidator, List[int], Dict[str, Path], Path, Path, Path, Dict[str, Any]]:
        """[REG-EXP-01] Materialize 8-cell parent ISO + Overture v3 Parquets, lineage_manifest & config for Stage 10."""
        V, v3 = ParquetContractValidator, ParquetContractValidator()
        raw_pts = [(50.805, 4.340, 3918000.0, 3082000.0), (50.815, 4.355, 3919000.0, 3083000.0), (49.683, 5.816, 4020000.0, 2955000.0), (49.659, 5.918, 4028000.0, 2952000.0), (50.802, 6.482, 4070000.0, 3080000.0), (50.851, 4.365, 3920500.0, 3087000.0), (50.861, 4.375, 3921500.0, 3088000.0), (49.756, 6.641, 4082000.0, 2962000.0)]
        sorted_geo = sorted((h3.str_to_int(h3.latlng_to_cell(la, lo, 12)), la, lo, x, y) for la, lo, x, y in raw_pts)
        dh_by_idx = (101, 101, 102, 103, 104, 101, 0, 105)
        cells = [(g[0], g[1], g[2], dh_by_idx[i], g[3], g[4]) for i, g in enumerate(sorted_geo)]
        c12s = [c[0] for c in cells]
        r9s, r8s, r11s = ([h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), res)) for c in c12s] for res in (9, 8, 11))
        wb_ctr = {**{k: v for k, v in V.get_wide_feature_bool_res12_contract().items() if not k.startswith("<")}, **{k: "BOOLEAN" for k in (
            "is_macro_cat_education_10m_pedestrian", "is_macro_cat_grocery_10m_pedestrian", "is_macro_cat_healthcare_10m_pedestrian", "is_macro_cat_park_10m_pedestrian",
            "is_macro_cat_quarter_commercial_10m_pedestrian", "is_macro_cat_restaurant_all_10m_pedestrian", "is_macro_cat_highway_access_10m_auto", "is_macro_cat_urban_core_30m_transit", "is_macro_cat_public_transit_10m_pedestrian",
        )}}
        wc_ctr = {**{k: v for k, v in V.get_wide_feature_count_res12_contract().items() if not k.startswith("<")}, **{k: "INTEGER" for k in (
            "bld_residential__house_local_count", "bld_residential__apartments_local_count", "bld_industrial__industrial_local_count", "macro_cat_education_10m_pedestrian_count", "macro_cat_education_15m_transit_count",
            "macro_cat_grocery_10m_pedestrian_count", "macro_cat_grocery_15m_transit_count", "macro_cat_healthcare_10m_pedestrian_count", "macro_cat_healthcare_15m_transit_count", "macro_cat_park_10m_pedestrian_count",
            "macro_cat_park_15m_transit_count", "macro_cat_quarter_commercial_10m_pedestrian_count", "macro_cat_quarter_commercial_10m_bicycle_count", "macro_cat_restaurant_all_10m_pedestrian_count", "macro_cat_restaurant_all_10m_bicycle_count",
            "macro_cat_highway_access_10m_auto_count", "macro_cat_highway_access_30m_auto_count", "poi_pharmacy_and_drug_store__pharmacy_10m_pedestrian_count", "poi_food_and_beverage_store__grocery_store_10m_pedestrian_count", "poi_hospital__hospital_15m_auto_count",
            "bld_education__school_10m_pedestrian_count", "highway_motorway_onramp_10m_auto_count", "macro_cat_urban_core_30m_transit_count", "macro_cat_urban_core_15m_auto_count", "nms_n1_retail_daily_10m_pedestrian_count",
            "nms_n2_quarter_commercial_10m_bicycle_count", "nms_n3_urban_core_hub_30m_transit_count", "macro_cat_public_transit_10m_pedestrian_count", "macro_cat_public_transit_30m_transit_count", "stop_stib__stop_bus_10m_pedestrian_count",
            "stop_stib__stop_tram_10m_pedestrian_count", "stop_stib__stop_metro_10m_pedestrian_count", "stop_sncb__stop_rail_15m_pedestrian_count", "stop_sncb__stop_rail_30m_auto_count", "stop_sncb__stop_rail_30m_transit_count",
            "stop_mobiliteit_lu__stop_rail_30m_transit_count", "stop_delfi_de__stop_bus_10m_pedestrian_count",
        )}}
        mag_rows: List[Dict[str, Any]] = []
        tt_rows: List[Dict[str, Any]] = []
        pyr_rows: List[Dict[str, Any]] = []
        omap_rows: List[Dict[str, Any]] = []
        wb_rows: List[Dict[str, Any]] = []
        wc_rows: List[Dict[str, Any]] = []
        for idx, (c12, la, lo, dh, x, y) in enumerate(cells):
            wkt = f"ST_GeomFromText('MULTIPOINT(({x} {y}))')::GEOMETRY('EPSG:3035')"
            mag_rows.append({"h3_res12": c12, "h3_res11": r11s[idx], "h3_res9": r9s[idx], "h3_res8": r8s[idx], "div_hash_id": dh, "postcode": "'1180'", "street_fr": f"'Rue {idx}'", "n_buildings": 2 if idx != 6 else 0, "n_bosa_units": 3 if idx != 6 else 0, "n_stops": 1, "n_routes": 2, "has_tram": True, "has_bus": True, "daas_confidence_score": 0.9123456, "conf_3d_morpho": 0.85, "conf_road_attrs": 0.8, "geometry": wkt})
            tt_rows.append({"h3_res12": c12, "h3_res9": r9s[idx], "circuity_walk": 3.8123456 if idx == 4 else 1.2345678, "barrier_ratio_park_walk": 1.1, "tt1_sncb_rail_walk_s": 300})
            pyr_rows.append({"h3_res12": c12, "h3_res11": r11s[idx], "h3_res9": r9s[idx], "h3_res8": r8s[idx], "score_n1_retail_loco": 10.0, "score_n3_core_loco": 50.0})
            omap_rows.append({"h3_res12": c12, "origin_res11": r11s[idx], "anchor_res12": c12, "h3_res9": r9s[idx], "h3_res8": r8s[idx], "flow_direction": "'TWOWAY'", "d_orig_offset_m": 12.4})
            has_t, has_p = idx not in (0, 1), idx not in (0, 2)
            wb_rows.append({"h3_res12": c12, "h3_res9": r9s[idx], "h3_res8": r8s[idx], "div_hash_id": dh, "is_macro_cat_education_10m_pedestrian": has_p, "is_macro_cat_urban_core_30m_transit": has_t, "is_macro_cat_public_transit_10m_pedestrian": has_p})
            wc_rows.append({"h3_res12": c12, "h3_res9": r9s[idx], "h3_res8": r8s[idx], "div_hash_id": dh, "total_local_buildings_count": 2 if idx != 6 else 0, "total_local_bosa_units_count": 3 if idx != 6 else 0, "stop_stib__stop_bus_10m_pedestrian_count": 3 if idx in (3, 5) else 0, "stop_stib__stop_tram_10m_pedestrian_count": 1 if idx == 5 else 0, "stop_stib__stop_metro_10m_pedestrian_count": 2 if idx == 5 else 0, "stop_sncb__stop_rail_15m_pedestrian_count": 1 if idx == 5 else 0, "stop_sncb__stop_rail_30m_auto_count": 4 if idx == 5 else 0, "stop_sncb__stop_rail_30m_transit_count": 1 if idx == 4 else 0, "stop_mobiliteit_lu__stop_rail_30m_transit_count": 1 if idx == 4 else 0, "stop_delfi_de__stop_bus_10m_pedestrian_count": 2 if idx == 3 else 0})
        div_lkp_rows = [
            {"div_hash_id": 101, "country_iso2": "'BE'", "region_scope": "'BE-BRU'", "language_zone": "'FR_NL'", "region_local": "'Brussels'", "admin_local": "'Bruxelles'", "locality_local": "'Uccle - Ukkel'", "neighborhood_local": "'Churchill'"},
            {"div_hash_id": 102, "country_iso2": "'BE'", "region_scope": "'BE-WAL'", "language_zone": "'FR'", "region_local": "'Wallonie'", "admin_local": "'Luxembourg'", "locality_local": "'Arlon'", "neighborhood_local": "'Centre'"},
            {"div_hash_id": 103, "country_iso2": "'LU'", "region_scope": "'LU-CAP'", "language_zone": "'FR_DE_LB'", "region_local": "'Luxembourg'", "admin_local": "'Capellen'", "locality_local": "'Stengefort'", "locality_fr": "'Steinfort'", "neighborhood_local": "'Capellen'"},
            {"div_hash_id": 104, "country_iso2": "'DE'", "region_scope": "'DE-NW'", "language_zone": "'DE'", "region_local": "'NRW'", "admin_local": "'Kreis Düren'", "locality_local": "'Düren'", "neighborhood_local": "'Mitte'"},
            {"div_hash_id": 105, "country_iso2": "'DE'", "region_scope": "'DE-RP'", "language_zone": "'DE'", "region_local": "'RLP'", "admin_local": "'Trier'", "locality_local": "'Mitte-Gartenfeld'", "neighborhood_local": "'Mitte'"},
        ]
        div_br_rows = [{"h3_cell": r9s[3], "hierarchy_level": 1, "division_id": "'d_be'", "country_iso2": "'BE'"}, {"h3_cell": r9s[3], "hierarchy_level": 1, "division_id": "'d_lu'", "country_iso2": "'LU'"}]
        t0d_rows = [{"entity_id": f"'t_{i}'", "tuple_slug": "'poi_pharmacy'", "target_res11": r11s[i], "target_res12": c12s[i], "x_3812": cells[i][4] + 100.0, "y_3812": cells[i][5] + 100.0, "walk_s_m": "'600:500'", "tc_s_m": "'900:1500'"} for i in range(3)]
        far_r9, halo_r9 = h3.str_to_int(h3.latlng_to_cell(52.5, 9.0, 9)), h3.str_to_int(h3.latlng_to_cell(50.85, 4.42, 9))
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
        cfg_p = dict(self.config, **{"exp_build_canonical_packs.parent_iso_run": iso_run_dir.name, "exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "TEST_ONLY", "exp_build_canonical_packs.max_rows_per_file": 2, "exp_build_canonical_packs.chunk_threshold_mb": 0, "exp_build_canonical_packs.poles_halo_buffer_km": 15.0, "exp_build_canonical_packs.export_ascii_reports": True, "global.output_base_dir": runs_base.as_posix(), "global.overture_base_dir": ov_base.as_posix(), "global.export_parquet": True})
        return v3, c12s, src_tbls, runs_base, iso_run_dir, ov_ds, cfg_p
