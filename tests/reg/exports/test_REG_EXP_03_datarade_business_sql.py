# tests/reg/exports/test_REG_EXP_03_datarade_business_sql.py

import ast, copy, json, os, re
from pathlib import Path
from typing import Any, Dict, List
import h3, pyarrow.parquet as pq, pytest, yaml

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    BANNED_VIOLET_HEX_CODES, BUSINESS_SQL_ASSETS_SUBDIR, BUSINESS_SQL_DIRNAME, BUSINESS_SQL_DOC_FILENAME,
    DATARADE_PACK_THEME_MAP, DATARADE_SKU_FLAT_PACKS, ROLLUP_RES9_THEME_SLUG, THEME_TO_CONTRACT_ID,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS, validate_commercial_exports_catalog
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_STR = "EPSG" + ":4326"
_SQL_FENCE_RE = re.compile(r"```sql\n(.*?)\n```", re.DOTALL)
_UNRESOLVED_PH_RE = re.compile(r"\{[A-Za-z0-9_]+\}")
_SAMPLE_LEAK_RE = re.compile(r"\b(?:arlon|luxembourg(?:ish)?|be-lu|uccle|ixelles|brussels|stib|cfl|rgtr)\b", re.IGNORECASE)


class TestRegExp03DataradeBusinessSql(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-25] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Datarade B2B SQL YAML, anti-clustering, commercial copy & DuckDB execution."""

    def test_REG_EXP_03_datarade_business_sql(self) -> None:
        # 1) AST & fractal checks on mixin_datarade_business_sql.py (<= 290 L, 1 class, 0 base, 4 defs, 0 nested/free def, 0 violet/CRS)
        mixin_p = Path("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_business_sql.py")
        src = mixin_p.read_text(encoding="utf-8")
        assert len(src.splitlines()) <= 290 and _BANNED_CRS_STR not in src.upper()
        assert not any(hx.upper() in src.upper() for hx in BANNED_VIOLET_HEX_CODES)
        tree = ast.parse(src)
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "DataradeBusinessSqlMixin" and not cls_nodes[0].bases
        meth_nodes = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
        assert len(meth_nodes) == 4 and not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        assert all(not any(isinstance(sub, ast.FunctionDef) for sub in ast.walk(m) if sub is not m) for m in meth_nodes)
        assert len(THEME_TO_CONTRACT_ID) == 8 and ROLLUP_RES9_THEME_SLUG in THEME_TO_CONTRACT_ID

        # 2) Validate real SSOT YAML catalog + anti-clustering, built/POI filters, street filter & FREE_SAMPLE editorial dissociation
        tpl = yaml.safe_load(Path("config/templates/exports/datarade_business_sql_templates.yaml").read_text(encoding="utf-8"))
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        stats = proc.validate_business_sql_templates(tpl)
        assert stats == {"skus_count": 8, "table_pairs_count": 45, "table_queries_count": 90, "multi_table_queries_count": 16, "total_queries_count": 106, "territory_contexts_count": 8}
        for q_id, sku_k, tbl_k, idx_q in (("sample_t01_q1", "FREE_SAMPLE", "01_address_grid_res12", 0), ("v2_t01_q2", "V2_RETAIL_FRANCHISE", "01_address_grid_res12", 1)):
            s_sql = str(tpl["skus"][sku_k]["tables"][tbl_k][idx_q]["sql"])
            assert "NULLIF(TRIM(street_name), '') IS NOT NULL" in s_sql and "UNNAMED_STREET" not in s_sql, f"Street filter missing on {q_id}"
        for sku_k, sc in tpl["skus"].items():
            for th_k, rx_f in (("02_buildings_street_res12", r"COALESCE\([a-z]+\.n_buildings, 0\) > 0"), ("03_commerce_poi_res12", r"COALESCE\([a-z]+\.local_poi_cnt, 0\) > 0")):
                if th_k in sc["tables"]:
                    rank_qs = [e for e in sc["tables"][th_k] if "GROUP BY" not in str(e["sql"]).upper() and "COUNT(*)" not in str(e["sql"]).upper()]
                    assert len(rank_qs) == 1 and re.search(rx_f, str(rank_qs[0]["sql"])) and "QUALIFY ROW_NUMBER() OVER" in str(rank_qs[0]["sql"])
        fs = tpl["skus"]["FREE_SAMPLE"]
        fs_blob = "\n".join([str(fs["sku_label"]), str(fs["decision_focus"]), *(f"{e['question']}\n{e['business_value']}\n{e['technical_qa_proof']}\n{e['sql']}\n" + "\n".join(e["sector_angles"].values()) for e in [*(x for qs in fs["tables"].values() for x in qs), *fs["multi_table"]])])
        assert not _SAMPLE_LEAK_RE.search(fs_blob)

        # 3) Build contractual fixture (>= 3 cells sharing municipality/street/country for HAVING >= 3 + ENCLAVE_BARRIER + LU + QA_ROUTING_ORPHAN_WALK)
        v3, catalog = ParquetContractValidator(), validate_commercial_exports_catalog(root_dir=Path("."))
        pts = [
            (50.8150, 4.3550, "BE", "BE-BRU", "Uccle", "Rue Business", "OK"),
            (50.8155, 4.3555, "BE", "BE-BRU", "Uccle", "Rue Business", "OK"),
            (50.8160, 4.3560, "BE", "BE-BRU", "Uccle", "Rue Business", "OK"),
            (49.6830, 5.8170, "BE", "BE-WAL", "Arlon", "Rue Arlon", "ENCLAVE_BARRIER"),
            (49.6600, 5.9150, "LU", "LU", "Steinfort", "Rue Lux", "OK"),
            (50.8170, 4.3570, "BE", "BE-BRU", "Uccle", "Rue Orphan", "QA_ROUTING_ORPHAN_WALK"),
        ]
        h12s = [h3.str_to_int(h3.latlng_to_cell(lat, lon, 12)) for lat, lon, *_ in pts]
        assert len(set(h12s)) == len(pts)
        h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
        h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
        spine_rows = [{"h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i], "lat": pts[i][0], "lon": pts[i][1], "country_iso2": f"'{pts[i][2]}'", "language_zone": "'FR'", "region_scope": f"'{pts[i][3]}'", "region_name": "'Wallonia'", "admin_province_name": "'Luxembourg'", "municipality_name": f"'{pts[i][4]}'", "postcode": "'1180'", "street_name": f"'{pts[i][5]}'", "is_xborder_local": True, "is_xborder_rail_hub": False, "data_confidence_score": 0.95, "conf_3d_morpho": 0.9, "conf_road_attrs": 0.9, "qa_status_code": f"'{pts[i][6]}'"} for i in range(len(pts))]
        local_rows = [{"h3_res12": h12s[i], "road_class": "'residential'", "n_buildings": 4 + i, "n_addresses": 6 + i, "n_bosa_units": 8 + i, "built_coverage_2d": 0.35, "floor_area_ratio_3d": 1.2, "true_canopy_ratio": 0.22, "calm_street_ratio": 0.8, "dist_park_perim_m": 200, "local_industrial_cnt": 1 + i} for i in range(len(pts))]
        mag_rows = [{"h3_res12": h12s[i], "local_poi_cnt": 3 + i, "brand_affluence_score": 0.65, "cat_grocery_10m_ped_cnt": 4, "cat_park_10m_ped_cnt": 2, "cat_highway_access_10m_auto_cnt": 2} for i in range(len(pts))]
        pole_r12_rows = [{"h3_res12": h12s[i], "gravity_n1_retail_score": 12.5, "gravity_n2_commercial_score": 25.0, "gravity_n3_urban_core_score": 40.0, "tt1_n3_urban_core_transit_s": 900, "tt1_n3_urban_core_auto_s": 700, "has_cat_urban_core_30m_tc": True} for i in range(len(pts))]
        poles_ref_rows = [{"pole_id": f"'pole_{i}'", "pole_stratum_slug": "'N2_COMMERCE'", "pole_level_id": "'LEVEL_2_RES10_RING3'", "pole_elected_h3": h9s[i], "pole_elected_h3_res": 9, "pole_selection_regime": "'URBAN_ABS'", "pole_gravity_loco_score": 45.0 + i, "pole_entity_ring3_cnt": 15 + i, "pole_target_res11": h12s[i], "pole_target_res9": h9s[i], "pole_target_res8": h8s[i], "pole_lat": pts[i][0], "pole_lon": pts[i][1], "is_external_halo_pole": False} for i in range(len(pts))]
        gtfs_rows = [{"h3_res12": h12s[i], "cat_public_transit_10m_ped_cnt": 5 + i, "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_rail_station_transit_s": 600, "tt1_motorway_onramp_auto_s": 240, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))]
        seen_r9: Dict[int, int] = {}
        for i, h9 in enumerate(h9s):
            seen_r9.setdefault(h9, i)
        r9_rows: List[Dict[str, Any]] = [{"h3_res9": h9, "h3_res9_hex": f"'{h9:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1, "n_buildings_sum": 5, "n_addresses_sum": 8, "n_bosa_units_sum": 10, "local_poi_cnt_sum": 4, "local_transit_stop_cnt_sum": 3, "brand_affluence_score_avg": 0.65, "true_canopy_ratio_avg": 0.22, "built_coverage_2d_avg": 0.35, "tt1_rail_station_transit_s_med": 600, "tt1_n3_urban_core_auto_s_med": 700, "xborder_local_share_pct": 50.0} for h9, i in seen_r9.items()]
        r9_geo_rows = [{**row, "geometry": f"ST_GeomFromText('POLYGON(({row['lon']} {row['lat']},{row['lon']+0.01} {row['lat']},{row['lon']+0.01} {row['lat']+0.01},{row['lon']} {row['lat']+0.01},{row['lon']} {row['lat']}))')"} for row in r9_rows]

        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        pack_rows_map: Dict[str, List[Dict[str, Any]]] = {"pack_spine_res12": spine_rows, "pack_local_res12": local_rows, "pack_magnets_res12_pro": mag_rows, "pack_poles_hierarchy_res12": pole_r12_rows, "poles_hierarchy_ref": poles_ref_rows, "pack_gtfs_tt_res12_mob": gtfs_rows, "pack_gtfs_tt_res12_full": gtfs_rows}
        tpl_bytes = {pk: self.given_parquet(f"bs_{pk}", v3.get_contract(pk), rows, filename=f"bs_{pk}.parquet").read_bytes() for pk, rows in pack_rows_map.items()}
        r9_pq_b = self.given_parquet("bs_r9", v3.get_contract("rollup_res9"), r9_rows, filename="bs_r9.parquet").read_bytes()
        geo_p = self.given_parquet("bs_r9_geo", v3.get_contract("rollup_geo_res9"), r9_geo_rows, filename="bs_r9_geo.parquet")
        geo_tbl = pq.read_table(geo_p.as_posix())
        geo_meta = json.dumps({"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Polygon"]}}}).encode("utf-8")
        pq.write_table(geo_tbl.replace_schema_metadata({**(geo_tbl.schema.metadata or {}), b"geo": geo_meta}), geo_p.as_posix(), compression="ZSTD")
        geo_b = geo_p.read_bytes()
        for slug in catalog["territories"]:
            for pk, raw_b in tpl_bytes.items():
                d = c_root / pk / f"territory={slug}"
                d.mkdir(parents=True, exist_ok=True)
                (d / "part-00000.parquet").write_bytes(raw_b)
                if pk == "pack_gtfs_tt_res12_full":
                    (d / "part-00001.parquet").write_bytes(raw_b)
            for sub_p, fn, raw_b in ((r_root / "parquet" / "rollup_res9" / f"territory={slug}", "rollup_res9.parquet", r9_pq_b), (r_root / "geoparquet" / "rollup_geo_res9" / f"territory={slug}", "rollup_geo_res9.geoparquet", geo_b), (r_root / "gpkg" / f"territory={slug}", "rollup_res9.gpkg", b"GPKG9"), (r_root / "csv_gz" / f"territory={slug}", "rollup_res9.csv.gz", b"CSV9")):
                sub_p.mkdir(parents=True, exist_ok=True)
                (sub_p / fn).write_bytes(raw_b)

        # 4) Run Stage 30 & verify split Markdown index (0 SQL, 13 links) + 13 route sheets, Top-N tables, SVG links & manifests
        lin_meta = {"parent_iso_run_id": "ISO_REF", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"}
        res = proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir, reports_out_dir=self.tmp_path / "s30_out", run_reports_dir=self.tmp_path / "run_rep", lineage_meta=lin_meta, root_dir=Path("."))
        p_dir, biz_doc = rel_dir / "datarade", rel_dir / "datarade" / "docs" / BUSINESS_SQL_DOC_FILENAME
        assert res["datarade_business_sql_doc"] == biz_doc and biz_doc.is_file() and res["summary_metrics"]["business_sql_queries_count"] == 174
        assert res["summary_metrics"]["business_sql_split_files_count"] == 13 and res["summary_metrics"]["business_sql_minimap_svgs_count"] == 174
        idx_txt = biz_doc.read_text(encoding="utf-8")
        assert _BANNED_CRS_STR not in idx_txt.upper() and not _UNRESOLVED_PH_RE.search(idx_txt) and not any(hx.upper() in idx_txt.upper() for hx in BANNED_VIOLET_HEX_CODES) and len(_SQL_FENCE_RE.findall(idx_txt)) == 0
        route_docs = res["datarade_business_sql_route_docs"]
        assert len(route_docs) == 13 and all(f"({BUSINESS_SQL_DIRNAME}/{rid}.md)" in idx_txt and rp.is_file() for rid, rp in route_docs.items())
        all_route_txts = {rid: rp.read_text(encoding="utf-8") for rid, rp in route_docs.items()}
        combined_md = "\n".join(all_route_txts.values())
        assert _BANNED_CRS_STR not in combined_md.upper() and not _UNRESOLVED_PH_RE.search(combined_md) and not any(hx.upper() in combined_md.upper() for hx in BANNED_VIOLET_HEX_CODES)
        assert all(tok in combined_md for tok in ("Business and Commercial Value", "Technical and QA Proof", "Sector Angles", "Territory Context", "| --- |", f"{BUSINESS_SQL_ASSETS_SUBDIR}/")) and "Decision Value" not in combined_md
        assert "data/public/benelux_fr_de_corridor/PRO_FULL/pro_full_05_transit_travel_times_res12_part*.parquet" in combined_md
        assert "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_06_neighborhood_res9.geoparquet" in combined_md
        for mf_p, rel_pfx in ((p_dir / "manifests/release_manifest.json", "docs/"), (rel_dir / "manifests/release_manifest.json", "datarade/docs/")):
            roles = {f["path"]: f["artifact_role"] for f in json.loads(mf_p.read_text(encoding="utf-8"))["files"]}
            assert roles[f"{rel_pfx}{BUSINESS_SQL_DOC_FILENAME}"] == "portal_kit_doc" and all(roles[f"{rel_pfx}{BUSINESS_SQL_DIRNAME}/{rid}.md"] == "portal_kit_doc" for rid in route_docs)
        # Strict FREE_SAMPLE bundle editorial dissociation (before preview tables from shared fixture)
        sample_bundles = [proc.build_route_business_sql_bundle(r, [], tpl, preview_limit=10) for r in res["portal_scopes"]["datarade"]["routes"] if r["sku_id"] == "FREE_SAMPLE"]
        assert len(sample_bundles) == 2
        for sb in sample_bundles:
            ed_txt = "\n".join([sb["sku_label"], sb["decision_focus"], *(f"{q['question']}\n{q['business_value']}\n{q['technical_qa_proof']}\n" + "\n".join(q["sector_angles"].values()) for q in [*sb["multi_table"], *(sq for qs in sb["tables"].values() for sq in qs)])])
            assert not _SAMPLE_LEAK_RE.search(ed_txt), f"FREE_SAMPLE leak in {sb['route_id']}"

        # 5) Real DuckDB execution of 174/174 SQL blocks: 1 <= rows <= 10, 0 raw H3 col 1, spatial col, BE+LU balance & QA filter proof
        route_sqls = [(rid, blk) for rid, r_txt in all_route_txts.items() for blk in _SQL_FENCE_RE.findall(r_txt)]
        assert len(route_sqls) == 174
        qa_audit_saw_orphan, arlon_be_lu_ok, prev_cwd = 0, False, Path.cwd()
        try:
            os.chdir(p_dir)
            for idx, (rid, sql_q) in enumerate(route_sqls, start=1):
                q_s = sql_q.strip()
                assert q_s.endswith("LIMIT 10;") and not any(bad in q_s.upper() for bad in ("LIMIT 2000", "LIMIT 500", "LIMIT 20;"))
                cur = self.db.execute(q_s)
                cols, rows = [d[0] for d in (cur.description or [])], cur.fetchall()
                assert 1 <= len(rows) <= 10 and cols[0] not in ("h3_res12", "h3_res9_hex"), f"Query #{idx} ({rid}) invalid cols={cols} rows={len(rows)}"
                r0 = dict(zip(cols, rows[0]))
                assert any((k in r0 and r0[k] is not None) for k in ("h3_res12", "h3_res9_hex", "rep_h3_res12")) or ("pole_lat" in r0 and "pole_lon" in r0 and r0["pole_lat"] is not None and r0["pole_lon"] is not None) or ("centroid_lat" in r0 and "centroid_lon" in r0 and r0["centroid_lat"] is not None and r0["centroid_lon"] is not None)
                if "qa_status_code" in cols and any("QA_ROUTING_ORPHAN_WALK" in r for r in rows):
                    qa_audit_saw_orphan += 1
                if "WHERE qa_status_code IN ('OK', 'ENCLAVE_BARRIER')" in q_s or "WHERE s.qa_status_code IN ('OK', 'ENCLAVE_BARRIER')" in q_s:
                    assert all("Rue Orphan" not in r for r in rows), f"QA orphan leaked into analytical query #{idx}"
                if rid == "dr_sample_arlon_lux_border" and "country_iso2" in cols and "QUALIFY ROW_NUMBER() OVER" in q_s:
                    c_vals = {r[cols.index("country_iso2")] for r in rows}
                    if {"BE", "LU"}.issubset(c_vals):
                        arlon_be_lu_ok = True
        finally:
            os.chdir(prev_cwd)
        assert qa_audit_saw_orphan >= 3 and arlon_be_lu_ok

        # 6) Negative Fail-Fast [REG-EXP-03] template guards & business_sql_preview_rows < 1 / bool
        muts: List[Any] = [
            lambda c: c["territory_context"].clear(),
            lambda c: c["territory_context"].__setitem__("sample_brussels_uccle", "Cross-border Arlon Luxembourg slice."),
            lambda c: c["territory_context"].__setitem__("sample_arlon_lux_border", "Brussels Uccle slice."),
            lambda c: c["skus"].pop("PRO_FULL"),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0].pop("business_value"),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0].__setitem__("business_value", "Demonstrates GeoParquet schema QA for evaluators."),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0].__setitem__("technical_qa_proof", ""),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0].__setitem__("sector_angles", {}),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0].__setitem__("sector_angles", {"UnknownSector": "bad"}),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0].__setitem__("sector_angles", {**c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0]["sector_angles"], "A": "1", "B": "2", "C": "3"}),
            lambda c: c["skus"]["PRO_FULL"]["multi_table"][0].__setitem__("sql", c["skus"]["PRO_FULL"]["multi_table"][0]["sql"].replace("LIMIT {preview_limit};", "LIMIT 2000;")),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0].__setitem__("sql", "SELECT country_iso2, h3_res12 FROM read_parquet('{table_path}');"),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0].__setitem__("sql", "SELECT h3_res12, country_iso2 FROM read_parquet('{table_path}') LIMIT {preview_limit};"),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["06_neighborhood_res9"][0].__setitem__("sql", "SELECT h3_res9_hex, n_buildings_sum FROM read_parquet('{table_path}') LIMIT {preview_limit};"),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["02_buildings_street_res12"][1].__setitem__("sql", c["skus"]["PRO_FULL"]["tables"]["02_buildings_street_res12"][1]["sql"].replace("AND COALESCE(b.n_buildings, 0) > 0", "")),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["03_commerce_poi_res12"][0].__setitem__("sql", c["skus"]["PRO_FULL"]["tables"]["03_commerce_poi_res12"][0]["sql"].replace("AND COALESCE(p.local_poi_cnt, 0) > 0", "")),
            lambda c: c["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0].__setitem__("sql", "SELECT ov_secret_id, h3_res12 FROM read_parquet('{table_path}') LIMIT {preview_limit};"),
            lambda c: c["skus"]["V4_INSURANCE_CLIMATE_ENV"]["multi_table"][0]["required_tables"].append("05_transit_mobility_res12"),
            lambda c: c["skus"]["FREE_SAMPLE"].__setitem__("sku_label", "Free Sample Uccle & Arlon"),
            lambda c: c["skus"]["FREE_SAMPLE"]["tables"]["01_address_grid_res12"][0]["sector_angles"].__setitem__("Cross-Border", "Arlon Luxembourg border."),
        ]
        for mut in muts:
            bad_tpl = copy.deepcopy(tpl)
            mut(bad_tpl)
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
                proc.validate_business_sql_templates(bad_tpl)
        for bad_lim in (0, -1, True):
            bad_proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=dict(cfg_s30, **{"exp_assemble_portal_kits_and_map.business_sql_preview_rows": bad_lim}))
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
                bad_proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=self.tmp_path / f"bad_{bad_lim}", root_dir=Path("."))
        assert set(DATARADE_SKU_FLAT_PACKS.keys()) == set(tpl["skus"].keys()) and len(DATARADE_PACK_THEME_MAP) == 7
        assert all(not any(pat.search(c) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS) for c in ("h3_res12", "h3_res9", "pole_target_res9"))
