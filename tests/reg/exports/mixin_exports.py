# tests/reg/exports/mixin_exports.py

import json, shutil
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import h3, pyarrow.parquet as pq, pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import load_commercial_territories_cfg, validate_commercial_exports_catalog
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
