# tests/reg/exports/test_REG_EXP_03_datarade_business_sql.py

import ast, copy, hashlib, html, json, os, re
from pathlib import Path
from typing import Any, Dict, List
import h3, pyarrow.parquet as pq, pytest, yaml

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    BANNED_VIOLET_HEX_CODES, BUSINESS_SQL_DOC_FILENAME, DATARADE_PACK_THEME_MAP, DATARADE_SKU_FLAT_PACKS,
    PORTAL_ASSETS_SUBDIR, ROLLUP_RES9_THEME_SLUG, THEME_TO_CONTRACT_ID,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS, validate_commercial_exports_catalog
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_STR = "EPSG" + ":4326"
_SQL_FENCE_RE = re.compile(r"```sql\n(.*?)\n```", re.DOTALL)
_UNRESOLVED_PH_RE = re.compile(r"\{[A-Za-z0-9_]+\}")
_SAMPLE_LEAK_RE = re.compile(r"\b(?:arlon|luxembourg(?:ish)?|be-lu|uccle|ixelles|brussels|stib|cfl|rgtr)\b", re.IGNORECASE)


class TestRegExp03DataradeBusinessSql(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] [GLOBAL-ARC-27] [GLOBAL-ARC-31] 15+9 multi-table / 50-SQL / 42-SVG Datarade B2B SQL & DuckDB execution."""

    def test_REG_EXP_03_datarade_business_sql(self) -> None:
        # 1) AST & fractal checks on mixin_datarade_business_sql.py (<= 295 L, 1 class, 0 base, 4 defs, 0 nested/free def, 0 violet/CRS)
        mixin_p = Path("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_business_sql.py")
        src = mixin_p.read_text(encoding="utf-8")
        assert len(src.splitlines()) <= 295 and _BANNED_CRS_STR not in src.upper()
        assert not any(hx.upper() in src.upper() for hx in BANNED_VIOLET_HEX_CODES)
        tree = ast.parse(src)
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "DataradeBusinessSqlMixin" and not cls_nodes[0].bases
        meth_nodes = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
        assert len(meth_nodes) == 4 and not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        assert all(not any(isinstance(sub, ast.FunctionDef) for sub in ast.walk(m) if sub is not m) for m in meth_nodes)
        assert len(THEME_TO_CONTRACT_ID) == 8 and ROLLUP_RES9_THEME_SLUG in THEME_TO_CONTRACT_ID and PORTAL_ASSETS_SUBDIR == "portal/assets"

        # 2) Validate real SSOT 15-model ML-ready multi-table YAML catalog (6/3/1 topology, 7..14 L, 0 04_urban_poles_ref on PRO_FULL & FREE_SAMPLE dissociation)
        tpl = yaml.safe_load(Path("config/templates/exports/datarade_business_sql_templates.yaml").read_text(encoding="utf-8"))
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        stats = proc.validate_business_sql_templates(tpl)
        assert stats == {"skus_count": 8, "active_tables_count": 0, "table_queries_count": 0, "multi_table_queries_count": 15, "alt_queries_count": 9, "total_queries_count": 24, "territory_contexts_count": 8}
        for sku_k, sc in tpl["skus"].items():
            assert sc["tables"] == {}
            for e in sc["multi_table"]:
                for sq in [str(e["sql"]), *([str(e["quick_alternative_sql"])] if "quick_alternative_sql" in e else [])]:
                    assert 7 <= len([ln for ln in sq.splitlines() if ln.strip()]) <= 14 and all(bad not in sq.upper() for bad in ("R9_ADM", "SELECT * FROM (", "ROW_NUMBER", "QUALIFY", "SPLIT_PART(", "NULLIF(TRIM(", "COALESCE(", "::DOUBLE"))
                assert str(e["business_value"]).startswith("This demonstrates") and (sku_k != "PRO_FULL" or "04_urban_poles_ref" not in e["required_tables"])
        fs = tpl["skus"]["FREE_SAMPLE"]
        fs_layers = {t for e in fs["multi_table"] for t in e["required_tables"]}
        assert fs_layers == {"01_address_grid_res12", "02_buildings_street_res12", "03_commerce_poi_res12", "04_urban_poles_res12", "05_transit_mobility_res12", "06_neighborhood_res9"}
        fs_blob = "\n".join([str(fs["sku_label"]), str(fs["decision_focus"]), *(f"{e['question']}\n{e['business_value']}\n{e['technical_qa_proof']}\n{e['sql']}\n{e['quick_alternative_question']}\n{e['quick_alternative_business_value']}\n{e['quick_alternative_sql']}\n" + "\n".join(e["sector_angles"].values()) for e in fs["multi_table"])])
        assert not _SAMPLE_LEAK_RE.search(fs_blob) and "Cross-Border" not in fs["multi_table"][0]["sector_angles"] and "anti-leakage" not in str(tpl["territory_context"]["sample_brussels_uccle"]).lower()
        by_id = {str(e["id"]): e for sc in tpl["skus"].values() for e in sc["multi_table"]}
        verbatim_exp = {"sample_m1": ("buildings_sum", "33fa61d29370bef6"), "sample_m2": ("total_pois", "29e67b0f5fe0a2cf"), "sample_m3": ("local_poi_cnt_sum", "d85a36726950f231"), "sample_m4": ("avg_calm_ratio", "82e611f1bbed578c"), "sample_m5": ("min_motorway_drive_s", "95a83bb808f7ded4"), "sample_m6": ("sample_weight", "063d6aa942bb4ce9")}
        for sid, (exp_mc, exp_h) in verbatim_exp.items():
            e = by_id[sid]
            got_v = (e["metric_col"], e["question"], e["business_value"], e["quick_alternative_question"], e["quick_alternative_business_value"], " ".join(str(e["sql"]).split()), " ".join(str(e["quick_alternative_sql"]).split()))
            assert e["metric_col"] == exp_mc and hashlib.sha256("\n".join(got_v).encode("utf-8")).hexdigest()[:16] == exp_h, f"Verbatim drift on {sid}"
        assert by_id["pro_full_m2"]["metric_col"] == "total_pois" and "SUM(p.local_poi_cnt) >= 10" in str(by_id["pro_full_m2"]["sql"]) and "avg_hub_walk_s" in str(by_id["pro_full_m2"]["sql"]) and "medical_specialist_ratio" not in str(by_id["pro_full_m2"]["sql"]) and "SUM(b.local_house_cnt) >= 10" in str(by_id["sample_m1"]["quick_alternative_sql"]) and "ORDER BY avg_stops_30m_transit DESC, houses_sum DESC" in str(by_id["sample_m1"]["quick_alternative_sql"]) and "SUM(p.local_poi_cnt) >= 10" in str(by_id["sample_m2"]["quick_alternative_sql"]) and "n_buildings_sum >= 100" in str(by_id["sample_m3"]["quick_alternative_sql"]) and "max_gtfs_countries" in str(by_id["sample_m3"]["sql"]) and "tt1_rail_station_walk_s <= 900" in str(by_id["sample_m4"]["quick_alternative_sql"]) and "min_rail_tram_walk_s" in str(by_id["sample_m4"]["quick_alternative_sql"]) and "ORDER BY avg_canopy DESC, min_park_straight_m ASC, min_rail_tram_walk_s ASC" in str(by_id["sample_m4"]["quick_alternative_sql"]) and "avg_non_res_share" in str(by_id["sample_m5"]["sql"]) and "ORDER BY min_motorway_drive_s ASC, min_ev_drive_s ASC, total_blds DESC" in str(by_id["sample_m5"]["sql"]) and "metric_unit" not in by_id["sample_m5"] and "ORDER BY avg_quiet_motorway_ratio DESC, min_motorway_drive_s ASC" in str(by_id["sample_m5"]["quick_alternative_sql"]) and "tt1_rail_station_bike_s" in str(by_id["sample_m6"]["sql"]) and all("medical_specialist_ratio" not in str(by_id["sample_m2"][k]) for k in ("sql", "quick_alternative_sql")) and all(re.search(r"SELECT\s+DISTINCT\s+ON\s*\([^)]+\)\s+s\.h3_res12,", str(by_id["sample_m6"][k])) and "s.street_name IS NOT NULL" in str(by_id["sample_m6"][k]) for k in ("sql", "quick_alternative_sql")) and all("UNKNOWN" not in str(e[k]) for e in fs["multi_table"] for k in ("sql", "quick_alternative_sql"))
        pf = tpl["skus"]["PRO_FULL"]; pf_prose = "\n".join([str(pf["sku_label"]), str(pf["decision_focus"]), *(f"{e['question']}\n{e['business_value']}\n{e['quick_alternative_question']}\n{e['quick_alternative_business_value']}\n" + "\n".join(e["sector_angles"].values()) for e in pf["multi_table"])])
        assert all(tok in str(by_id["pro_full_m1"]["sql"]) for tok in ("DISTINCT ON", ">= 0.80", "<= 900")) and all(tok in str(by_id["pro_full_m1"]["quick_alternative_sql"]) for tok in ("walk_circuity_ratio", "tt1_rail_station_walk_s", "tt1_rail_station_bike_s", "tt1_rail_station_transit_s", "tt1_rail_station_auto_s")) and all(tok in str(by_id["pro_full_m3"]["sql"]) for tok in ("cat_public_transit_10m_ped_cnt > 0", "max_gtfs_ops", "max_gtfs_countries")) and all(tok in str(by_id["pro_full_m3"]["quick_alternative_sql"]) for tok in ("max_gtfs_ops", "max_gtfs_countries")) and all("ENCLAVE_BARRIER" not in f"{e['sql']}\n{e['quick_alternative_sql']}".upper() for e in pf["multi_table"]) and not re.search(r"\b(?:tt1_[a-z0-9_]+|3d|corridor)\b", pf_prose, re.IGNORECASE)

        # 3) Build enriched contractual fixture covering 50/50 DuckDB queries (QA_MISSING_ADMIN on UNKNOWN, low-FAR Rue Villa, >=14 transit stops, 16-col poles_ref)
        v3, catalog = ParquetContractValidator(), validate_commercial_exports_catalog(root_dir=Path("."))
        pts_all = [
            (50.8150, 4.3550, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Business", "OK", 600, 1.26),
            (50.8155, 4.3555, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Business", "OK", 600, 1.26),
            (50.8160, 4.3560, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Business", "OK", 600, 1.26),
            (50.8120, 4.3510, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Villa", "OK", 600, 0.30),
            (50.8125, 4.3515, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Villa", "OK", 600, 0.30),
            (50.8130, 4.3520, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Villa", "OK", 600, 0.30),
            (50.8220, 4.3710, "BE", "BE-BRU", "Ixelles - Elsene", "Avenue Louise", "OK", 600, 1.26),
            (50.8250, 4.3650, "BE", "BE-BRU", "Uccle - Ukkel", "Rue NoRail", "OK", None, 1.26),
            (50.8255, 4.3655, "BE", "BE-BRU", "Uccle - Ukkel", "Rue NoRail", "OK", None, 1.26),
            (50.8260, 4.3660, "BE", "BE-BRU", "Uccle - Ukkel", "Rue NoRail", "OK", None, 1.26),
            (49.6830, 5.8170, "BE", "BE-WAL", "Arlon", "Rue Arlon", "ENCLAVE_BARRIER", 600, 1.26),
            (49.6600, 5.9150, "LU", "LU", "Steinfort", "Rue Lux", "OK", 600, 1.26),
            (51.1000, 3.1000, "UNKNOWN", "BE-VLG", "Coast", "Rue UnknownMax", "QA_MISSING_ADMIN", 600, 1.26),
            (50.8170, 4.3570, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Orphan", "QA_ROUTING_ORPHAN_WALK", 600, 1.26),
        ]
        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        geo_meta = json.dumps({"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Polygon"]}}}).encode("utf-8")
        tpl_by_mode: Dict[str, Dict[str, bytes]] = {}
        for mode_k, pts in (("full", pts_all), ("bru", [p for p in pts_all if p[2] == "BE" and p[3] == "BE-BRU"]), ("arl", [p for p in pts_all if p[2] != "UNKNOWN"])):
            h12s = [h3.str_to_int(h3.latlng_to_cell(lat, lon, 12)) for lat, lon, *_ in pts]
            h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
            h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
            adm = lambda i: {"country_iso2": f"'{pts[i][2]}'", "municipality_name": f"'{pts[i][4]}'", "street_name": f"'{pts[i][5]}'"}
            boost = lambda i: 900 if pts[i][2] == "UNKNOWN" else (50 if pts[i][7] is None else 0)
            pack_rows: Dict[str, List[Dict[str, Any]]] = {
                "pack_spine_res12": [{"h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i], "lat": pts[i][0], "lon": pts[i][1], **adm(i), "language_zone": "'FR'", "region_scope": f"'{pts[i][3]}'", "region_name": "'Brussels'", "admin_province_name": "'Brussels'", "postcode": "'1180'", "is_xborder_local": True, "is_xborder_rail_hub": False, "data_confidence_score": 0.95, "conf_3d_morpho": 0.9, "conf_road_attrs": 0.9, "qa_status_code": f"'{pts[i][6]}'"} for i in range(len(pts))],
                "pack_local_res12": [{"h3_res12": h12s[i], **adm(i), "road_class": "'residential'", "n_buildings": 5 + i + boost(i), "n_addresses": 6 + i, "n_bosa_units": 8 + i + boost(i), "local_house_cnt": 4, "built_coverage_2d": 0.11, "floor_area_ratio_3d": pts[i][8], "residential_purity_3d": 0.8, "true_canopy_ratio": 0.11, "calm_street_ratio": 0.8, "walk_circuity_ratio": 1.35, "barrier_park_walk_ratio": 1.25, "quiet_motorway_access_ratio": 1.45, "dist_park_perim_m": 1 if pts[i][2] == "UNKNOWN" else (200 + i * 10), "local_industrial_cnt": 1 + i + boost(i)} for i in range(len(pts))],
                "pack_magnets_res12_pro": [{"h3_res12": h12s[i], **adm(i), "local_poi_cnt": 3 + i + boost(i), "independent_poi_ratio": 0.65, "brand_affluence_score": 0.11, "medical_specialist_ratio": 0.1, "cat_grocery_10m_ped_cnt": 4, "cat_quarter_commercial_10m_bike_cnt": 5, "cat_restaurant_10m_bike_cnt": 15, "cat_park_10m_ped_cnt": 2, "cat_highway_access_10m_auto_cnt": 2} for i in range(len(pts))],
                "pack_poles_hierarchy_res12": [{"h3_res12": h12s[i], **adm(i), "gravity_n1_retail_score": 12.5, "gravity_n2_commercial_score": 25.11 + i + boost(i), "gravity_n3_urban_core_score": 40.26, "tt1_n1_retail_daily_walk_s": 180, "tt1_n2_quarter_comm_walk_s": 240, "tt1_n2_quarter_comm_bike_s": 120, "tt1_n3_urban_core_transit_s": 900, "tt1_n3_urban_core_auto_s": 700, "has_cat_urban_core_30m_tc": True} for i in range(len(pts))],
                "poles_hierarchy_ref": [{"pole_id": f"'pole_{i}'", "country_iso2": f"'{pts[i][2]}'", "municipality_name": f"'{pts[i][4]}'", "pole_stratum_slug": "'N2_COMMERCE'", "pole_level_id": "'LEVEL_2_RES10_RING3'", "pole_elected_h3": h9s[i], "pole_elected_h3_res": 9, "pole_selection_regime": "'URBAN_ABS'", "pole_gravity_loco_score": 45.0 + i, "pole_entity_ring3_cnt": 15 + i, "pole_target_res11": h12s[i], "pole_target_res9": h9s[i], "pole_target_res8": h8s[i], "pole_lat": pts[i][0], "pole_lon": pts[i][1], "is_external_halo_pole": False} for i in range(len(pts))],
                "pack_gtfs_tt_res12_mob": [{"h3_res12": h12s[i], **adm(i), "has_local_bus_route": False, "has_local_tram_route": False, "cat_public_transit_10m_ped_cnt": 14 + i + boost(i), "cat_public_transit_30m_tc_cnt": 24, "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_tram_stop_walk_s": 150, "tt1_metro_stop_walk_s": 300, "tt1_rail_station_walk_s": 420, "tt1_rail_station_bike_s": 240, "tt1_rail_station_transit_s": ("NULL" if pts[i][7] is None else pts[i][7]), "tt1_rail_station_auto_s": 360, "tt1_motorway_onramp_auto_s": 240, "tt1_primary_road_auto_s": 120, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))],
                "pack_gtfs_tt_res12_full": [{"h3_res12": h12s[i], **adm(i), "has_local_bus_route": False, "has_local_tram_route": False, "cat_public_transit_10m_ped_cnt": 14 + i + boost(i), "cat_public_transit_30m_tc_cnt": 24, "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_tram_stop_walk_s": 150, "tt1_metro_stop_walk_s": 300, "tt1_rail_station_walk_s": 420, "tt1_rail_station_bike_s": 240, "tt1_rail_station_transit_s": ("NULL" if pts[i][7] is None else pts[i][7]), "tt1_rail_station_auto_s": 360, "tt1_motorway_onramp_auto_s": 240, "tt1_primary_road_auto_s": 120, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))],
            }
            seen_r9: Dict[int, int] = {}
            for i, h9 in enumerate(h9s): seen_r9.setdefault(h9, i)
            r9_rows: List[Dict[str, Any]] = [{"h3_res9": h9, "h3_res9_hex": f"'{h9:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1, "n_buildings_sum": 120 + i + boost(i), "n_addresses_sum": 8, "n_bosa_units_sum": 250, "local_poi_cnt_sum": 12 + i, "local_transit_stop_cnt_sum": 3, "brand_affluence_score_avg": 0.11, "true_canopy_ratio_avg": 0.21, "built_coverage_2d_avg": 0.11, "tt1_rail_station_transit_s_med": 600, "tt1_n3_urban_core_auto_s_med": 700, "xborder_local_share_pct": 50.0} for h9, i in seen_r9.items()]
            r9_geo_rows = [{**row, "geometry": f"ST_GeomFromText('POLYGON(({row['lon']} {row['lat']},{row['lon']+0.01} {row['lat']},{row['lon']+0.01} {row['lat']+0.01},{row['lon']} {row['lat']+0.01},{row['lon']} {row['lat']}))')"} for row in r9_rows]
            bmap = {pk: self.given_parquet(f"bs_{mode_k}_{pk}", v3.get_contract(pk), rows, filename=f"bs_{mode_k}_{pk}.parquet").read_bytes() for pk, rows in pack_rows.items()}
            bmap["rollup_res9"] = self.given_parquet(f"bs_{mode_k}_r9", v3.get_contract("rollup_res9"), r9_rows, filename=f"bs_{mode_k}_r9.parquet").read_bytes()
            geo_p = self.given_parquet(f"bs_{mode_k}_r9g", v3.get_contract("rollup_geo_res9"), r9_geo_rows, filename=f"bs_{mode_k}_r9g.parquet")
            gt = pq.read_table(geo_p.as_posix())
            pq.write_table(gt.replace_schema_metadata({**(gt.schema.metadata or {}), b"geo": geo_meta}), geo_p.as_posix(), compression="ZSTD")
            bmap["rollup_geo_res9"] = geo_p.read_bytes()
            tpl_by_mode[mode_k] = bmap
        for slug in catalog["territories"]:
            bm = tpl_by_mode["bru" if slug == "sample_brussels_uccle" else ("arl" if slug == "sample_arlon_lux_border" else "full")]
            for pk in ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full"):
                d = c_root / pk / f"territory={slug}"
                d.mkdir(parents=True, exist_ok=True)
                (d / "part-00000.parquet").write_bytes(bm[pk])
                if pk == "pack_gtfs_tt_res12_full":
                    (d / "part-00001.parquet").write_bytes(bm[pk])
            for sub_p, fn, raw_b in ((r_root / "parquet" / "rollup_res9" / f"territory={slug}", "rollup_res9.parquet", bm["rollup_res9"]), (r_root / "geoparquet" / "rollup_geo_res9" / f"territory={slug}", "rollup_geo_res9.geoparquet", bm["rollup_geo_res9"]), (r_root / "gpkg" / f"territory={slug}", "rollup_res9.gpkg", b"GPKG9"), (r_root / "csv_gz" / f"territory={slug}", "rollup_res9.csv.gz", b"CSV9")):
                sub_p.mkdir(parents=True, exist_ok=True)
                (sub_p / fn).write_bytes(raw_b)

        # 4) Run Stage 30 & verify purge of legacy portal/routes/, 50 SQL / 42 SVGs, 42 showcase blocks, 13 HTML links & mono-country isolation
        (rel_dir / "datarade/docs/portal/routes").mkdir(parents=True, exist_ok=True); (rel_dir / "datarade/docs/portal/routes/stale.md").write_text("legacy", encoding="utf-8")
        lin_meta = {"parent_iso_run_id": "ISO_REF", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"}
        res = proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir, reports_out_dir=self.tmp_path / "s30_out", run_reports_dir=self.tmp_path / "run_rep", lineage_meta=lin_meta, root_dir=Path("."))
        p_dir, biz_doc = rel_dir / "datarade", rel_dir / "datarade" / "docs" / BUSINESS_SQL_DOC_FILENAME
        assert res["datarade_business_sql_doc"] == biz_doc and biz_doc.is_file() and res["summary_metrics"]["business_sql_queries_count"] == 50 and res["summary_metrics"]["business_sql_minimap_svgs_count"] == 42 and "business_sql_split_files_count" not in res["summary_metrics"] and "datarade_business_sql_route_docs" not in res
        idx_txt = biz_doc.read_text(encoding="utf-8")
        assert _BANNED_CRS_STR not in idx_txt.upper() and not _UNRESOLVED_PH_RE.search(idx_txt) and "portal/routes/" not in idx_txt and not (p_dir / "docs/business_sql").exists() and not (p_dir / "docs/portal/routes").exists()
        assert "[datarade_business_sql_templates.yaml](datarade_business_sql_templates.yaml)" in idx_txt and "[HTML Catalog Portal](portal/index.html)" in idx_txt and len(_SQL_FENCE_RE.findall(idx_txt)) == 42 and len(re.findall(r"!\[Visual Preview — [^\]]+\]\(portal/assets/[^)]+\.svg\)", idx_txt)) == 42
        assert "## Showcase Questions & Value Matrix (21 Queries)" in idx_txt and "## Showcase SQL & Top-10 Previews (42 Blocks)" in idx_txt and len(re.findall(r"(?m)^\| --- \|", idx_txt)) == 42 and all(bad not in idx_txt for bad in ("| UNKNOWN |", "Rue UnknownMax", "0.109999", "1.259999")) and "SELECT * FROM (" not in idx_txt.upper()
        dr_routes, cat_map = res["portal_scopes"]["datarade"]["routes"], {"PUBLIC_LISTING": "public", "PRIVATE_OFFER": "private", "FREE_SAMPLE": "free_sample"}
        html_links = re.findall(r"\[`([^`]+)`\]\((portal/[^/\s]+/(?:public|private|free_sample)/[^/\s]+/index\.html)\)", idx_txt)
        assert len(html_links) == 13 and all(f"[`{r['route_id']}`](portal/{r['territory_slug']}/{cat_map[str(r['exposure_mode'])]}/{r['sku_id']}/index.html)" in idx_txt and (p_dir / "docs" / f"portal/{r['territory_slug']}/{cat_map[str(r['exposure_mode'])]}/{r['sku_id']}/index.html").is_file() for r in dr_routes)
        bru_secs = re.findall(r"(?ms)^###\s+\[dr_sample_brussels_free\]\s+(\S+)\s+—\s+([^\n]+)\n(.*?)(?=^###\s+\[|\Z)", idx_txt); bru_txt = "\n".join(f"{t}\n{b}" for _, t, b in bru_secs)
        assert len(bru_secs) == 12 and "luxembourg" not in bru_txt.lower() and "cross-border" not in bru_txt.lower() and "sample_weight" in bru_txt and "calm_street_ratio" in bru_txt and bru_txt.count("_alt.svg)") == 6 and by_id["sample_m1"]["quick_alternative_business_value"] in bru_txt and by_id["sample_m1"]["quick_alternative_business_value"] != by_id["sample_m1"]["business_value"]
        assert '<div class="tbl-wrap sql-preview-wrap"><table class="sql-preview-tbl">' in (p_dir / "docs/portal/sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html").read_text(encoding="utf-8") and "Rue NoRail" not in (p_dir / "docs/portal/be_national/private/V1_PROPTECH_RESIDENTIAL/index.html").read_text(encoding="utf-8") and "Rue NoRail" not in idx_txt.split("### [dr_corridor_public] pro_full_m1")[1].split("### [dr_corridor_public] pro_full_m2")[0]
        for mf_p, rel_pfx in ((p_dir / "manifests/release_manifest.json", "docs/"), (rel_dir / "manifests/release_manifest.json", "datarade/docs/")):
            roles = {f["path"]: f["artifact_role"] for f in json.loads(mf_p.read_text(encoding="utf-8"))["files"]}
            assert roles[f"{rel_pfx}{BUSINESS_SQL_DOC_FILENAME}"] == "portal_kit_doc" and not any("portal/routes/" in k for k in roles)

        # 5) Real DuckDB execution of 50/50 SQL blocks (42 MD showcase + 8 private HTML L4) & native PRO_FULL quick_alternative_* HTML check
        showcase_sqls = [(r_id, _SQL_FENCE_RE.findall(body)[0]) for r_id, _, body in re.findall(r"(?ms)^###\s+\[([^\]]+)\]\s+\S+\s+—\s+([^\n]+)\n(.*?)(?=^###\s+\[|\Z)", idx_txt)]
        priv_sqls = [(str(r["route_id"]), html.unescape(m)) for r in dr_routes if r["exposure_mode"] == "PRIVATE_OFFER" for m in re.findall(r'<pre class="sql-block"><code>(.*?)</code></pre>', (p_dir / "docs/portal" / str(r["territory_slug"]) / "private" / str(r["sku_id"]) / "index.html").read_text(encoding="utf-8"), re.DOTALL)]
        route_sqls = [*showcase_sqls, *priv_sqls]; assert len(showcase_sqls) == 42 and len(priv_sqls) == 8 and len(route_sqls) == 50
        arlon_be_lu_ok, prev_cwd = False, Path.cwd()
        try:
            os.chdir(p_dir)
            for idx, (rid, sql_q) in enumerate(route_sqls, start=1):
                q_s, q_u = sql_q.strip(), sql_q.strip().upper()
                assert q_s.endswith("LIMIT 10;") and "JOIN" in q_u and 7 <= len([ln for ln in q_s.splitlines() if ln.strip()]) <= 14
                assert all(bad not in q_u for bad in ("R9_ADM", "SELECT * FROM (", "ROW_NUMBER", "QUALIFY", "SPLIT_PART(", "NULLIF(TRIM(", "COALESCE(", "::DOUBLE"))
                cur = self.db.execute(q_s)
                cols, rows = [d[0] for d in (cur.description or [])], cur.fetchall()
                assert 1 <= len(rows) <= 10 and (cols[0] not in ("h3_res12", "h3_res9_hex") or "sample_weight" in cols), f"Query #{idx} ({rid}) invalid cols={cols} rows={len(rows)}"
                if "country_iso2" in cols:
                    assert all(r[cols.index("country_iso2")] != "UNKNOWN" for r in rows)
                if "GROUP BY 1, 2, 3" in q_u and cols[:3] == ["country_iso2", "municipality_name", "street_name"]:
                    assert len({(r[0], r[1], r[2]) for r in rows}) == len(rows)
                if "avg_rail_tc_s" in cols:
                    assert all(r[cols.index("avg_rail_tc_s")] is not None and float(r[cols.index("avg_rail_tc_s")]) <= 1800.0 for r in rows)
                if rid == "dr_be_v1_proptech" and "tt1_rail_station_transit_s" in cols:
                    assert all(r[cols.index("tt1_rail_station_transit_s")] is not None and float(r[cols.index("tt1_rail_station_transit_s")]) <= 1800.0 for r in rows)
                r0 = dict(zip(cols, rows[0]))
                assert any((k in r0 and r0[k] is not None) for k in ("h3_res12", "h3_res9_hex", "rep_h3_res12")) or ("pole_lat" in r0 and "pole_lon" in r0 and r0["pole_lat"] is not None) or ("centroid_lat" in r0 and "centroid_lon" in r0 and r0["centroid_lat"] is not None)
                if rid == "dr_sample_arlon_lux_border" and "country_iso2" in cols and "sample_weight" in cols and {"BE", "LU"}.issubset({r[cols.index("country_iso2")] for r in rows}):
                    arlon_be_lu_ok = True
        finally:
            os.chdir(prev_cwd)
        assert arlon_be_lu_ok
        pf_html = (p_dir / "docs/portal/be_national/public/PRO_FULL/index.html").read_text(encoding="utf-8"); assert pf_html.count('<div class="sql-alt">') == 3 and all(by_id[f"pro_full_m{i}"]["quick_alternative_business_value"] in pf_html for i in (1, 2, 3))

        # 6) Negative Fail-Fast [REG-EXP-03] template guards (7..14 L, 'This demonstrates', forbidden SQL syntax & preview_rows < 1 / bool)
        muts: List[Any] = [
            lambda c: c["territory_context"].clear(),
            lambda c: c["territory_context"].__setitem__("sample_brussels_uccle", "Cross-border Arlon Luxembourg slice."),
            lambda c: c["skus"].pop("PRO_FULL"),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"].pop(),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"].pop(),
            lambda c: c["skus"]["PRO_FULL"]["tables"].__setitem__("02_buildings_street_res12", [copy.deepcopy(c["skus"]["PRO_FULL"]["multi_table"][0])]),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1]["required_tables"].append("04_urban_poles_ref"),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].pop("metric_col"),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("business_value", "This demonstrates GeoParquet schema QA for evaluators."),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("business_value", "Highlights prime urban housing streets without prefix."),
            lambda c: c["skus"]["FREE_SAMPLE"].__setitem__("sku_label", "Free Sample Uccle & Arlon"),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0]["sector_angles"].__setitem__("Cross-Border", "Border footprint."),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", "SELECT p.country_iso2, p.local_poi_cnt, p.h3_res12 FROM read_parquet('{tbl_03_commerce_poi_res12}') p JOIN read_parquet('{tbl_04_urban_poles_res12}') u USING (h3_res12) WHERE p.country_iso2 != 'UNKNOWN' LIMIT {preview_limit};"),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][1]["sql"]).replace("p.municipality_name", "split_part(p.municipality_name, ' - ', 1)")),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][1]["sql"]).replace("p.brand_affluence_score", "p.brand_affluence_score::DOUBLE")),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][1]["sql"]).replace("ORDER BY", "QUALIFY ROW_NUMBER() OVER (ORDER BY p.h3_res12) = 1\nORDER BY")),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][1].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][1]["sql"]).replace("p.country_iso2 != 'UNKNOWN' AND ", "")),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][0]["sql"]).replace(" AND t.tt1_rail_station_transit_s IS NOT NULL", "")),
            lambda c: c["skus"]["V1_PROPTECH_RESIDENTIAL"]["multi_table"][0].__setitem__("sql", "SELECT * FROM (\n" + str(c["skus"]["V1_PROPTECH_RESIDENTIAL"]["multi_table"][0]["sql"]).replace("LIMIT {preview_limit};", ")\nLIMIT {preview_limit};")),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].pop("quick_alternative_sql"),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_sql", "SELECT s.country_iso2, s.h3_res12 FROM read_parquet('{tbl_01_address_grid_res12}') s JOIN read_parquet('{tbl_02_buildings_street_res12}') b USING (h3_res12) WHERE s.qa_status_code = 'OK' LIMIT {preview_limit};"),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_sql", "\n".join(["SELECT", "s.country_iso2,", "s.street_name,", "s.h3_res12", "FROM read_parquet('{tbl_01_address_grid_res12}') s", "WHERE s.qa_status_code = 'OK'", "LIMIT {preview_limit};"])),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_sql", str(c["skus"]["FREE_SAMPLE"]["multi_table"][0]["quick_alternative_sql"]).replace("{tbl_05_transit_mobility_res12}", "{tbl_05_transit_travel_times_res12}")),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_question", "Which Arlon residential streets have houses?"),
            lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][3]["sector_angles"].__setitem__("Mobility", "Walk to stop (tt1_bus_stop_walk_s)."), lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("business_value", "This demonstrates 3D building density."), lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0]["sector_angles"].__setitem__("PropTech", "Ranks 3D residential streets."), lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_business_value", "This demonstrates schema QA audit."), lambda c: c["skus"]["FREE_SAMPLE"]["multi_table"][0].__setitem__("quick_alternative_business_value", "Missing prefix on alt value."), lambda c: c["skus"]["V1_PROPTECH_RESIDENTIAL"]["multi_table"][0].__setitem__("quick_alternative_business_value", "This demonstrates orphan alt value."), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0]["sector_angles"].__setitem__("Mobility", "Rail time (tt1_rail_station_transit_s)."), lambda c: c["skus"]["PRO_FULL"].__setitem__("sku_label", "Pro Full 3D Morphology"), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("business_value", "This demonstrates 3D density."), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("sql", str(c["skus"]["PRO_FULL"]["multi_table"][0]["sql"]).replace("= 'OK'", "IN ('OK', 'ENCLAVE_BARRIER')")), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].pop("quick_alternative_sql"), lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].pop("quick_alternative_business_value"),
        ]
        for mut in muts:
            bad_tpl = copy.deepcopy(tpl); mut(bad_tpl)
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"): proc.validate_business_sql_templates(bad_tpl)
        for bad_lim in (0, -1, True):
            bad_proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=dict(cfg_s30, **{"exp_assemble_portal_kits_and_map.business_sql_preview_rows": bad_lim}))
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"): bad_proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=self.tmp_path / f"bad_{bad_lim}", root_dir=Path("."))
        assert set(DATARADE_SKU_FLAT_PACKS.keys()) == set(tpl["skus"].keys()) and len(DATARADE_PACK_THEME_MAP) == 7 and all(not any(pat.search(c) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS) for c in ("h3_res12", "h3_res9", "pole_target_res9"))
