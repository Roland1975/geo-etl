# tests/reg/exports/test_REG_EXP_03_datarade_html_portal.py

import ast, json, re
from pathlib import Path
from typing import Any, Dict, List, Set
import xml.etree.ElementTree as ET
import h3, pyarrow as pa, pyarrow.parquet as pq, pytest

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import BANNED_VIOLET_HEX_CODES, ROLLUP_RES9_AGG_SPEC
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import validate_commercial_exports_catalog
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_STR = "EPSG" + ":4326"
_LINK_RE = re.compile(r'(?:href|src)="([^"]+)"')
_TH_RE = re.compile(r"<thead><tr>(.*?)</tr></thead>", re.DOTALL)
_TBL_LINK_RE = re.compile(r'<a class="tbl-link" href="([^"]+)">')
_PV_TBL_RE = re.compile(r'<table class="sql-preview-tbl"><thead><tr>(.*?)</tr></thead><tbody>(.*?)</tbody></table>', re.DOTALL)
_MAP_IMG_RE = re.compile(r'<figure class="sql-map"><img src="([^"]+)"', re.DOTALL)
_UNRESOLVED_PH_RE = re.compile(r"\{[A-Za-z0-9_]+\}")


class TestRegExp03DataradeHtmlPortal(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-31] 5-level dark-theme Datarade HTML portal (38 SQL cards, 30 SVGs, private sample links & 4/5-col schemas)."""

    def test_REG_EXP_03_datarade_html_portal(self) -> None:
        # 1) AST & fractal checks on mixin_datarade_html_portal.py (<= 295 L, 4 defs, 0 nested def, 0 banned violet hex)
        mixin_p = Path("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_html_portal.py")
        src = mixin_p.read_text(encoding="utf-8")
        assert len(src.splitlines()) <= 295 and not any(hx.upper() in src.upper() for hx in BANNED_VIOLET_HEX_CODES)
        tree = ast.parse(src)
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "DataradeHtmlPortalMixin" and not cls_nodes[0].bases
        meth_nodes = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
        assert len(meth_nodes) == 4 and not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        assert all(not any(isinstance(sub, ast.FunctionDef) for sub in ast.walk(m) if sub is not m) for m in meth_nodes)

        # 2) Build full contractual fixture with denormalized admin cols on 02..05 & BE isolation for sample_brussels_uccle
        v3, catalog = ParquetContractValidator(), validate_commercial_exports_catalog(root_dir=Path("."))
        pts_all = [
            (50.8150, 4.3550, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Portal", "OK"),
            (50.8155, 4.3555, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Portal", "OK"),
            (50.8160, 4.3560, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Portal", "OK"),
            (50.8220, 4.3710, "BE", "BE-BRU", "Ixelles - Elsene", "Avenue Louise", "OK"),
            (49.6830, 5.8170, "BE", "BE-WAL", "Arlon", "Rue Arlon", "ENCLAVE_BARRIER"),
            (49.6600, 5.9150, "LU", "LU", "Steinfort", "Rue Lux", "OK"),
            (51.1000, 3.1000, "UNKNOWN", "BE-VLG", "Coast", "Rue UnknownMax", "OK"),
            (50.8170, 4.3570, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Orphan", "QA_ROUTING_ORPHAN_WALK"),
        ]
        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        geo_meta = json.dumps({"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Polygon"]}}}).encode("utf-8")
        tpl_by_mode: Dict[str, Dict[str, bytes]] = {}
        for mode_k, pts in (("full", pts_all), ("bru", [p for p in pts_all if p[2] == "BE" and p[3] == "BE-BRU"])):
            h12s = [h3.str_to_int(h3.latlng_to_cell(lat, lon, 12)) for lat, lon, *_ in pts]
            h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
            h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
            adm = lambda i: {"country_iso2": f"'{pts[i][2]}'", "municipality_name": f"'{pts[i][4]}'", "street_name": f"'{pts[i][5]}'"}
            u_b = lambda i: 900 if pts[i][2] == "UNKNOWN" else 0
            pack_rows: Dict[str, List[Dict[str, Any]]] = {
                "pack_spine_res12": [{"h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i], "lat": pts[i][0], "lon": pts[i][1], **adm(i), "language_zone": "'FR'", "region_scope": f"'{pts[i][3]}'", "region_name": "'Brussels'", "admin_province_name": "'Brussels'", "postcode": "'1180'", "is_xborder_local": True, "is_xborder_rail_hub": False, "data_confidence_score": 0.95, "conf_3d_morpho": 0.9, "conf_road_attrs": 0.9, "qa_status_code": f"'{pts[i][6]}'"} for i in range(len(pts))],
                "pack_local_res12": [{"h3_res12": h12s[i], **adm(i), "road_class": "'residential'", "n_buildings": 4 + i + u_b(i), "n_addresses": 6 + i, "n_bosa_units": 8 + i + u_b(i), "built_coverage_2d": 0.11, "floor_area_ratio_3d": 1.26, "true_canopy_ratio": 0.11, "calm_street_ratio": 0.8, "dist_park_perim_m": 1 if pts[i][2] == "UNKNOWN" else (200 + i * 10), "local_industrial_cnt": 1 + i + u_b(i)} for i in range(len(pts))],
                "pack_magnets_res12_pro": [{"h3_res12": h12s[i], **adm(i), "local_poi_cnt": 3 + i + u_b(i), "brand_affluence_score": 0.11, "cat_grocery_10m_ped_cnt": 4, "cat_park_10m_ped_cnt": 2, "cat_highway_access_10m_auto_cnt": 2} for i in range(len(pts))],
                "pack_poles_hierarchy_res12": [{"h3_res12": h12s[i], **adm(i), "gravity_n1_retail_score": 12.5, "gravity_n2_commercial_score": 25.11 + i + u_b(i), "gravity_n3_urban_core_score": 40.26, "tt1_n3_urban_core_transit_s": 900, "tt1_n3_urban_core_auto_s": 700, "has_cat_urban_core_30m_tc": True} for i in range(len(pts))],
                "poles_hierarchy_ref": [{"pole_id": f"'p_{i}'", "pole_stratum_slug": "'N2_COMMERCE'", "pole_level_id": "'LEVEL_2_RES10_RING3'", "pole_elected_h3": h9s[i], "pole_elected_h3_res": 9, "pole_selection_regime": "'URBAN_ABS'", "pole_gravity_loco_score": 45.0 + i, "pole_entity_ring3_cnt": 15 + i, "pole_target_res11": h12s[i], "pole_target_res9": h9s[i], "pole_target_res8": h8s[i], "pole_lat": pts[i][0], "pole_lon": pts[i][1], "is_external_halo_pole": False} for i in range(len(pts))],
                "pack_gtfs_tt_res12_mob": [{"h3_res12": h12s[i], **adm(i), "cat_public_transit_10m_ped_cnt": 5 + i + u_b(i), "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_rail_station_transit_s": 600, "tt1_motorway_onramp_auto_s": 240, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))],
                "pack_gtfs_tt_res12_full": [{"h3_res12": h12s[i], **adm(i), "cat_public_transit_10m_ped_cnt": 5 + i + u_b(i), "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_rail_station_transit_s": 600, "tt1_motorway_onramp_auto_s": 240, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))],
            }
            seen_r9: Dict[int, int] = {}
            for i, h9 in enumerate(h9s):
                seen_r9.setdefault(h9, i)
            r9_rows: List[Dict[str, Any]] = [{"h3_res9": h9, "h3_res9_hex": f"'{h9:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1, "n_buildings_sum": 5 + i + u_b(i), "n_addresses_sum": 8, "n_bosa_units_sum": 10, "local_poi_cnt_sum": 4, "local_transit_stop_cnt_sum": 3, "brand_affluence_score_avg": 0.11, "true_canopy_ratio_avg": 0.11, "built_coverage_2d_avg": 0.11, "tt1_rail_station_transit_s_med": 600, "tt1_n3_urban_core_auto_s_med": 700, "xborder_local_share_pct": 50.0} for h9, i in seen_r9.items()]
            r9_geo_rows = [{**row, "geometry": f"ST_GeomFromText('POLYGON(({row['lon']} {row['lat']},{row['lon']+0.01} {row['lat']},{row['lon']+0.01} {row['lat']+0.01},{row['lon']} {row['lat']+0.01},{row['lon']} {row['lat']}))')"} for row in r9_rows]
            bmap = {pk: self.given_parquet(f"hp_{mode_k}_{pk}", v3.get_contract(pk), rows, filename=f"hp_{mode_k}_{pk}.parquet").read_bytes() for pk, rows in pack_rows.items()}
            bmap["rollup_res9"] = self.given_parquet(f"hp_{mode_k}_r9", v3.get_contract("rollup_res9"), r9_rows, filename=f"hp_{mode_k}_r9.parquet").read_bytes()
            geo_p = self.given_parquet(f"hp_{mode_k}_r9g", v3.get_contract("rollup_geo_res9"), r9_geo_rows, filename=f"hp_{mode_k}_r9g.parquet")
            gt = pq.read_table(geo_p.as_posix())
            pq.write_table(gt.replace_schema_metadata({**(gt.schema.metadata or {}), b"geo": geo_meta}), geo_p.as_posix(), compression="ZSTD")
            bmap["rollup_geo_res9"] = geo_p.read_bytes()
            tpl_by_mode[mode_k] = bmap
        for slug in catalog["territories"]:
            bm = tpl_by_mode["bru" if slug == "sample_brussels_uccle" else "full"]
            for pk in ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full"):
                d = c_root / pk / f"territory={slug}"
                d.mkdir(parents=True, exist_ok=True)
                (d / "part-00000.parquet").write_bytes(bm[pk])
                if pk == "pack_gtfs_tt_res12_full":
                    (d / "part-00001.parquet").write_bytes(bm[pk])
            for sub_p, fn, raw_b in ((r_root / "parquet" / "rollup_res9" / f"territory={slug}", "rollup_res9.parquet", bm["rollup_res9"]), (r_root / "geoparquet" / "rollup_geo_res9" / f"territory={slug}", "rollup_geo_res9.geoparquet", bm["rollup_geo_res9"]), (r_root / "gpkg" / f"territory={slug}", "rollup_res9.gpkg", b"GPKG9"), (r_root / "csv_gz" / f"territory={slug}", "rollup_res9.csv.gz", b"CSV9")):
                sub_p.mkdir(parents=True, exist_ok=True)
                (sub_p / fn).write_bytes(raw_b)

        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        res = proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir, reports_out_dir=self.tmp_path / "s30_out", run_reports_dir=self.tmp_path / "run_rep", lineage_meta={"parent_iso_run_id": "ISO_REF", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"}, root_dir=Path("."))

        # 3) Dark-theme style.css checks & 5-level HTML structure (38 SQL cards, 30 unique SVGs, 0 SVGs on private, sample cross-links on 8 private L4 pages)
        p_dir, portal_root = rel_dir / "datarade", rel_dir / "datarade" / "docs" / "portal"
        css_txt = (portal_root / "style.css").read_text(encoding="utf-8")
        assert all(hx in css_txt for hx in ("#0B1120", "#0F172A", "#22D3EE", "#F59E0B", "#EC4899")) and not any(bad in css_txt.lower() for bad in ("nth-child", "nth-of-type", "even", "odd"))
        assert all(cls in css_txt for cls in (".sql-card", "pre.sql-block", ".copy-sql-btn", ".angle-list", ".angle-pill", ".angle-desc", ".sql-preview-wrap", ".sql-preview-tbl", ".sql-map", ".tbl-link"))
        html_pages: List[Path] = res["html_portal_pages"]
        scope = res["portal_scopes"]["datarade"]
        assert res["html_portal_index"] == portal_root / "index.html" and 'href="../BUSINESS_USE_CASES_AND_SQL.md"' in (portal_root / "index.html").read_text(encoding="utf-8")
        checked_svgs: Set[Path] = set()
        total_sql_cards, priv_l4_sample_links, p_dir_res = 0, 0, p_dir.resolve()
        bru_depths: Set[int] = set()
        seen_abbr: Set[str] = set()
        for page in html_pages:
            txt = page.read_text(encoding="utf-8")
            assert "function copySql(" in txt and _BANNED_CRS_STR not in txt.upper() and not any(hx.upper() in txt.upper() for hx in BANNED_VIOLET_HEX_CODES) and not _UNRESOLVED_PH_RE.search(txt) and "`" not in txt
            rel_parts = page.relative_to(portal_root).parts
            expected_depth = 1 if len(rel_parts) == 1 else (len(rel_parts) if rel_parts[-1] == "index.html" else len(rel_parts) + 1)
            assert txt.count("crumb-sep") == expected_depth - 1
            if rel_parts[0] == "sample_brussels_uccle":
                bru_depths.add(expected_depth)
                assert all(bad not in txt.lower() for bad in ("sample_arlon_lux_border", "luxembourg", "cross-border")), f"Brussels isolation leak in {page}"
            n_cards = txt.count('<div class="sql-card">')
            is_priv = len(rel_parts) >= 2 and rel_parts[1] == "private"
            if n_cards > 0:
                total_sql_cards += n_cards
                assert txt.count('<pre class="sql-block">') == n_cards and txt.count('class="copy-sql-btn"') == n_cards and txt.count('<ul class="angle-list">') == n_cards
                assert "Business &amp; Commercial Value" in txt and "Technical &amp; QA Proof" in txt
                pv_tbls = _PV_TBL_RE.findall(txt)
                assert len(pv_tbls) == n_cards and all(1 <= tb.count("<tr>") <= 10 for _, tb in pv_tbls)
                for _, tb in pv_tbls:
                    assert all(bad not in tb for bad in ("Uccle - Ukkel", "Ixelles - Elsene", "<td>UNKNOWN</td>", "Rue UnknownMax", "0.109999", "1.259999"))
                    seen_abbr.update(m for m in ("Uccle", "Ixelles") if f"<td>{m}</td>" in tb)
                if expected_depth == 4:
                    assert "JOIN" in txt.upper() and len(_TBL_LINK_RE.findall(txt)) >= 2
            map_srcs = _MAP_IMG_RE.findall(txt)
            if is_priv:
                assert len(map_srcs) == 0, f"Unexpected SVG on private page {page}"
                if expected_depth == 4:
                    assert "sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html" in txt and "sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html" in txt
                    priv_l4_sample_links += 1
            else:
                assert len(map_srcs) == n_cards
                for ms in map_srcs:
                    svg_p = (page.parent / ms).resolve()
                    assert svg_p.is_file() and svg_p.is_relative_to(p_dir_res)
                    if svg_p not in checked_svgs:
                        assert ET.fromstring(svg_p.read_text(encoding="utf-8")).attrib["viewBox"] == "0 0 800 450"
                        checked_svgs.add(svg_p)
            links = _LINK_RE.findall(txt)
            assert links and all(not lnk.startswith(("/", "http://", "https://", "file://")) and (page.parent / lnk).resolve().is_file() and (page.parent / lnk).resolve().is_relative_to(p_dir_res) for lnk in links)
        assert total_sql_cards == 38 and len(checked_svgs) == 30 and priv_l4_sample_links == 8 and bru_depths == {2, 3, 4, 5} and seen_abbr == {"Uccle", "Ixelles"}

        # 4) Strict 4-col Res 12 vs 5-col Res 9 schema tables, .txt companions, manifests & playbook link
        be_sku_dir = portal_root / "be_national" / "public" / "PRO_FULL"
        p1_txt = (be_sku_dir / "pro_full_05_transit_travel_times_res12_part01.html").read_text(encoding="utf-8")
        r9_txt = (be_sku_dir / "pro_full_06_neighborhood_res9.html").read_text(encoding="utf-8")
        m_r12, m_r9 = _TH_RE.search(p1_txt), _TH_RE.search(r9_txt)
        assert m_r12 is not None and m_r12.group(1) == "<th>#</th><th>Feature</th><th>SQL Type</th><th>License</th>"
        assert m_r9 is not None and m_r9.group(1) == "<th>#</th><th>Feature</th><th>SQL Type</th><th>Neighborhood Aggregation (from Res 12)</th><th>License</th>"
        assert len(ROLLUP_RES9_AGG_SPEC) == 31 and "pro_full_05_transit_travel_times_res12_part01.txt" in p1_txt and "data/public/be_national/PRO_FULL/pro_full_06_neighborhood_res9.geoparquet" in r9_txt
        assert "docs/portal/index.html" in (p_dir / "docs" / "PUBLISH_PLAYBOOK_DATARADE.md").read_text(encoding="utf-8")
        for mf_p, prefix in ((p_dir / "manifests" / "release_manifest.json", "docs/portal/"), (rel_dir / "manifests" / "release_manifest.json", "datarade/docs/portal/")):
            portal_entries = [f for f in json.loads(mf_p.read_text(encoding="utf-8"))["files"] if str(f["path"]).startswith(prefix)]
            assert len(portal_entries) == len(html_pages) + 1 and all(f["artifact_role"] == "portal_kit_doc" for f in portal_entries)

        # 5) Unit test Markdown backtick -> <code> conversion & negative Fail-Fast guards
        bt_tpl = {"territory_context": {"sample_brussels_uccle": "Uccle urban slice."}, "skus": {"FREE_SAMPLE": {"sku_label": "Sample", "decision_focus": "Focus", "tables": {"01_address_grid_res12": [{"id": "q_bt", "question": "Check `street_name` rank?", "business_value": "Targets `built_coverage_2d` leaders.", "technical_qa_proof": "Checks `h3_res12`.", "metric_col": "res12_cells_cnt", "sector_angles": {"PropTech": "Uses `floor_area_ratio_3d` metric."}, "sql": "SELECT street_name, COUNT(*) AS res12_cells_cnt, MAX(h3_res12) AS rep_h3_res12 FROM read_parquet('{table_path}') GROUP BY 1 LIMIT {preview_limit};"}]}, "multi_table": [{"id": "m_bt", "question": "Join `n_buildings`?", "business_value": "Correlates `local_poi_cnt`.", "technical_qa_proof": "Verifies `h3_res12`.", "metric_col": "n_buildings", "sector_angles": {"Retail": "Ranks `brand_affluence_score`."}, "required_tables": ["01_address_grid_res12", "02_buildings_street_res12"], "sql": "SELECT a.street_name, b.n_buildings, a.h3_res12 FROM read_parquet('{tbl_01_address_grid_res12}') a JOIN read_parquet('{tbl_02_buildings_street_res12}') b ON a.h3_res12 = b.h3_res12 LIMIT {preview_limit};"}]}}}
        bt_bdl = proc.build_route_business_sql_bundle(next(r for r in scope["routes"] if r["sku_id"] == "FREE_SAMPLE"), [], bt_tpl, preview_limit=5)
        bt_all = bt_bdl["multi_table_html"] + "".join(bt_bdl["tables_html"].values())
        assert all(tok in bt_all for tok in ("<code>built_coverage_2d</code>", "<code>floor_area_ratio_3d</code>", "<code>local_poi_cnt</code>", "<code>brand_affluence_score</code>")) and "`" not in bt_all
        bad_pq = self.tmp_path / "bad_internal.parquet"
        pq.write_table(pa.table({"h3_res12": pa.array([1], type=pa.int64()), "ov_secret_id": pa.array(["x"])}), bad_pq.as_posix())
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc._build_deliverable_schema_rows(bad_pq, False, catalog["columns"], {})
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc.render_datarade_html_portal(p_dir, scope, catalog, {}, [], [], "v1.0", "COMMERCIAL")
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc.render_datarade_html_portal(p_dir, scope, catalog, {}, [{"path": "x"}], [], "v1.0", "COMMERCIAL", None)
