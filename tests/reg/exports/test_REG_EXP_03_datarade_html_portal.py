# tests/reg/exports/test_REG_EXP_03_datarade_html_portal.py

import ast
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Set
import xml.etree.ElementTree as ET
import h3
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    BANNED_VIOLET_HEX_CODES,
    DATARADE_EXPOSURE_CATEGORY_MAP,
    ROLLUP_RES9_AGG_SPEC,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import (
    FORBIDDEN_INTERNAL_COL_PATTERNS,
    validate_commercial_exports_catalog,
)
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_STR = "EPSG" + ":4326"
_LINK_RE = re.compile(r'(?:href|src)="([^"]+)"')
_TH_RE = re.compile(r"<thead><tr>(.*?)</tr></thead>", re.DOTALL)
_TBL_LINK_RE = re.compile(r'<a class="tbl-link" href="([^"]+)">')
_PV_TBL_RE = re.compile(r'<table class="sql-preview-tbl"><thead><tr>(.*?)</tr></thead><tbody>(.*?)</tbody></table>', re.DOTALL)
_MAP_IMG_RE = re.compile(r'<figure class="sql-map"><img src="([^"]+)"', re.DOTALL)
_UNRESOLVED_PH_RE = re.compile(r"\{[A-Za-z0-9_]+\}")


class TestRegExp03DataradeHtmlPortal(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-31] 5-level dark-theme Datarade HTML portal, 1-N breadcrumbs & 4/5-col schema sheets."""

    def test_REG_EXP_03_datarade_html_portal(self) -> None:
        # 1) AST & fractal checks on mixin_datarade_html_portal.py (<= 290 L, 4 defs, 0 nested def, 0 banned violet hex)
        mixin_p = Path("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_html_portal.py")
        src = mixin_p.read_text(encoding="utf-8")
        assert len(src.splitlines()) <= 290 and not any(hx.upper() in src.upper() for hx in BANNED_VIOLET_HEX_CODES)
        tree = ast.parse(src)
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "DataradeHtmlPortalMixin" and not cls_nodes[0].bases
        meth_nodes = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
        assert len(meth_nodes) == 4 and not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        for m in meth_nodes:
            assert not any(isinstance(sub, ast.FunctionDef) for sub in ast.walk(m) if sub is not m)

        # 2) Build full contractual fixture (>=3 cells sharing Uccle/Rue Portal/BE + Arlon ENCLAVE_BARRIER + LU + QA_ROUTING_ORPHAN_WALK)
        v3 = ParquetContractValidator()
        catalog = validate_commercial_exports_catalog(root_dir=Path("."))
        pts = [
            (50.8150, 4.3550, "BE", "BE-BRU", "Uccle", "Rue Portal", "OK"),
            (50.8155, 4.3555, "BE", "BE-BRU", "Uccle", "Rue Portal", "OK"),
            (50.8160, 4.3560, "BE", "BE-BRU", "Uccle", "Rue Portal", "OK"),
            (49.6830, 5.8170, "BE", "BE-WAL", "Arlon", "Rue Arlon", "ENCLAVE_BARRIER"),
            (49.6600, 5.9150, "LU", "LU", "Steinfort", "Rue Lux", "OK"),
            (50.8170, 4.3570, "BE", "BE-BRU", "Uccle", "Rue Orphan", "QA_ROUTING_ORPHAN_WALK"),
        ]
        h12s = [h3.str_to_int(h3.latlng_to_cell(lat, lon, 12)) for lat, lon, *_ in pts]
        h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
        h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
        spine_rows = [{"h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i], "lat": pts[i][0], "lon": pts[i][1], "country_iso2": f"'{pts[i][2]}'", "language_zone": "'FR'", "region_scope": f"'{pts[i][3]}'", "region_name": "'Wallonia'", "admin_province_name": "'Luxembourg'", "municipality_name": f"'{pts[i][4]}'", "postcode": "'1180'", "street_name": f"'{pts[i][5]}'", "is_xborder_local": True, "is_xborder_rail_hub": False, "data_confidence_score": 0.95, "conf_3d_morpho": 0.9, "conf_road_attrs": 0.9, "qa_status_code": f"'{pts[i][6]}'"} for i in range(len(pts))]
        local_rows = [{"h3_res12": h12s[i], "road_class": "'residential'", "n_buildings": 4 + i, "n_addresses": 6 + i, "n_bosa_units": 8 + i, "built_coverage_2d": 0.35, "floor_area_ratio_3d": 1.2, "true_canopy_ratio": 0.22, "calm_street_ratio": 0.8, "dist_park_perim_m": 200, "local_industrial_cnt": 1 + i} for i in range(len(pts))]
        mag_rows = [{"h3_res12": h12s[i], "local_poi_cnt": 3 + i, "brand_affluence_score": 0.65, "cat_grocery_10m_ped_cnt": 4, "cat_park_10m_ped_cnt": 2, "cat_highway_access_10m_auto_cnt": 2} for i in range(len(pts))]
        pole_r12_rows = [{"h3_res12": h12s[i], "gravity_n1_retail_score": 12.5, "gravity_n2_commercial_score": 25.0, "gravity_n3_urban_core_score": 40.0, "tt1_n3_urban_core_transit_s": 900, "tt1_n3_urban_core_auto_s": 700, "has_cat_urban_core_30m_tc": True} for i in range(len(pts))]
        poles_rows = [{"pole_id": f"'p_{i}'", "pole_stratum_slug": "'N2_COMMERCE'", "pole_level_id": "'LEVEL_2_RES10_RING3'", "pole_elected_h3": h9s[i], "pole_elected_h3_res": 9, "pole_selection_regime": "'URBAN_ABS'", "pole_gravity_loco_score": 45.0 + i, "pole_entity_ring3_cnt": 15 + i, "pole_target_res11": h12s[i], "pole_target_res9": h9s[i], "pole_target_res8": h8s[i], "pole_lat": pts[i][0], "pole_lon": pts[i][1], "is_external_halo_pole": False} for i in range(len(pts))]
        gtfs_rows = [{"h3_res12": h12s[i], "cat_public_transit_10m_ped_cnt": 5 + i, "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_rail_station_transit_s": 600, "tt1_motorway_onramp_auto_s": 240, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))]
        seen_r9: Dict[int, int] = {}
        for i, h9 in enumerate(h9s):
            seen_r9.setdefault(h9, i)
        r9_rows: List[Dict[str, Any]] = [{"h3_res9": h9, "h3_res9_hex": f"'{h9:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1, "n_buildings_sum": 5, "n_addresses_sum": 8, "n_bosa_units_sum": 10, "local_poi_cnt_sum": 4, "local_transit_stop_cnt_sum": 3, "brand_affluence_score_avg": 0.65, "true_canopy_ratio_avg": 0.22, "built_coverage_2d_avg": 0.35, "tt1_rail_station_transit_s_med": 600, "tt1_n3_urban_core_auto_s_med": 700, "xborder_local_share_pct": 50.0} for h9, i in seen_r9.items()]
        r9_geo_rows = [{**row, "geometry": f"ST_GeomFromText('POLYGON(({row['lon']} {row['lat']},{row['lon']+0.01} {row['lat']},{row['lon']+0.01} {row['lat']+0.01},{row['lon']} {row['lat']+0.01},{row['lon']} {row['lat']}))')"} for row in r9_rows]

        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        pack_rows_map: Dict[str, List[Dict[str, Any]]] = {"pack_spine_res12": spine_rows, "pack_local_res12": local_rows, "pack_magnets_res12_pro": mag_rows, "pack_poles_hierarchy_res12": pole_r12_rows, "poles_hierarchy_ref": poles_rows, "pack_gtfs_tt_res12_mob": gtfs_rows, "pack_gtfs_tt_res12_full": gtfs_rows}
        tpl_bytes = {pk: self.given_parquet(f"hp_{pk}", v3.get_contract(pk), rows, filename=f"hp_{pk}.parquet").read_bytes() for pk, rows in pack_rows_map.items()}
        r9_pq_b = self.given_parquet("hp_r9", v3.get_contract("rollup_res9"), r9_rows, filename="hp_r9.parquet").read_bytes()
        geo_p = self.given_parquet("hp_r9_geo", v3.get_contract("rollup_geo_res9"), r9_geo_rows, filename="hp_r9_geo.parquet")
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
            for sub_p, fn, raw_b in (
                (r_root / "parquet" / "rollup_res9" / f"territory={slug}", "rollup_res9.parquet", r9_pq_b),
                (r_root / "geoparquet" / "rollup_geo_res9" / f"territory={slug}", "rollup_geo_res9.geoparquet", geo_b),
                (r_root / "gpkg" / f"territory={slug}", "rollup_res9.gpkg", b"GPKG9"),
                (r_root / "csv_gz" / f"territory={slug}", "rollup_res9.csv.gz", b"CSV9"),
            ):
                sub_p.mkdir(parents=True, exist_ok=True)
                (sub_p / fn).write_bytes(raw_b)

        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        res = proc.process_portal_kits_and_map(
            canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir,
            reports_out_dir=self.tmp_path / "s30_out", run_reports_dir=self.tmp_path / "run_rep",
            lineage_meta={"parent_iso_run_id": "ISO_REF", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"},
            root_dir=Path("."),
        )

        # 3) Dark-theme style.css checks (0 zebra striping, 0 banned violet hex, rich SQL/preview/map/button classes)
        p_dir = rel_dir / "datarade"
        portal_root = p_dir / "docs" / "portal"
        css_txt = (portal_root / "style.css").read_text(encoding="utf-8")
        assert all(hx in css_txt for hx in ("#0B1120", "#0F172A", "#22D3EE", "#F59E0B", "#EC4899"))
        assert all(cls in css_txt for cls in (".sql-card", "pre.sql-block", ".copy-sql-btn", ".angle-list", ".angle-pill", ".angle-desc", ".sql-preview-wrap", ".sql-preview-tbl", ".sql-map", ".tbl-link"))
        assert not any(bad in css_txt.lower() for bad in ("nth-child", "nth-of-type", "even", "odd"))
        assert not any(hx.upper() in css_txt.upper() for hx in BANNED_VIOLET_HEX_CODES)

        # 4) Verify all 5 HTML levels, 1-N breadcrumbs & 100% physical resolution of every relative href
        html_pages: List[Path] = res["html_portal_pages"]
        assert res["html_portal_index"] == portal_root / "index.html" and res["summary_metrics"]["html_portal_pages_count"] == len(html_pages)
        scope = res["portal_scopes"]["datarade"]
        routed_terrs = list(dict.fromkeys(str(r["territory_slug"]) for r in scope["routes"]))
        assert len(routed_terrs) == 8 and (portal_root / "index.html").is_file()
        for t_slug in routed_terrs:
            assert (portal_root / t_slug / "index.html").is_file()
        for r in scope["routes"]:
            cat = DATARADE_EXPOSURE_CATEGORY_MAP[str(r["exposure_mode"])]
            assert (portal_root / str(r["territory_slug"]) / cat / "index.html").is_file()
            assert (portal_root / str(r["territory_slug"]) / cat / str(r["sku_id"]) / "index.html").is_file()

        be_sku_dir = portal_root / "be_national" / "public" / "PRO_FULL"
        p1_html = be_sku_dir / "pro_full_05_transit_travel_times_res12_part01.html"
        p2_html = be_sku_dir / "pro_full_05_transit_travel_times_res12_part02.html"
        r9_html = be_sku_dir / "pro_full_06_neighborhood_res9.html"
        assert p1_html.is_file() and p2_html.is_file() and r9_html.is_file()

        idx_txt = (portal_root / "index.html").read_text(encoding="utf-8")
        assert 'href="../BUSINESS_USE_CASES_AND_SQL.md"' in idx_txt and "Business Use Cases and SQL" in idx_txt
        checked_svgs: Set[Path] = set()
        p_dir_res = p_dir.resolve()
        for page in html_pages:
            txt = page.read_text(encoding="utf-8")
            assert "function copySql(" in txt and _BANNED_CRS_STR not in txt.upper() and not any(hx.upper() in txt.upper() for hx in BANNED_VIOLET_HEX_CODES)
            assert not _UNRESOLVED_PH_RE.search(txt), f"Unresolved placeholder in {page}"
            rel_parts = page.relative_to(portal_root).parts
            expected_depth = 1 if len(rel_parts) == 1 else (len(rel_parts) if rel_parts[-1] == "index.html" else len(rel_parts) + 1)
            assert txt.count("crumb-sep") == expected_depth - 1, f"Breadcrumb mismatch on {page}"
            if expected_depth in (4, 5):
                assert txt.count('<div class="sql-card">') == 2 and txt.count('<pre class="sql-block">') == 2 and txt.count('class="copy-sql-btn"') == 2
                assert "Business &amp; Commercial Value" in txt and "Technical &amp; QA Proof" in txt and txt.count('<ul class="angle-list">') == 2 and txt.count('class="angle-pill"') >= 2 and txt.count('class="angle-desc"') >= 2 and "`" not in txt
                pv_tbls = _PV_TBL_RE.findall(txt)
                assert len(pv_tbls) == 2 and all(1 <= tb.count("<tr>") <= 10 for _, tb in pv_tbls), f"Preview tables mismatch on {page}"
                map_srcs = _MAP_IMG_RE.findall(txt)
                assert len(map_srcs) == 2, f"SQL minimaps mismatch on {page}"
                for ms in map_srcs:
                    svg_p = (page.parent / ms).resolve()
                    assert svg_p.is_file() and svg_p.is_relative_to(p_dir_res)
                    if svg_p not in checked_svgs:
                        svg_txt = svg_p.read_text(encoding="utf-8")
                        assert ET.fromstring(svg_txt).attrib["viewBox"] == "0 0 800 450" and "paint-order" not in svg_txt.lower() and not any(hx.upper() in svg_txt.upper() for hx in BANNED_VIOLET_HEX_CODES)
                        checked_svgs.add(svg_p)
                if expected_depth == 4:
                    tbl_links = _TBL_LINK_RE.findall(txt)
                    assert "JOIN" in txt.upper() and len(tbl_links) >= 2 and all(tl.endswith(".html") and (page.parent / tl).resolve().is_file() for tl in tbl_links)
                else:
                    assert "read_parquet(" in txt.lower()
            links = _LINK_RE.findall(txt)
            assert links, f"No href/src links on {page}"
            for lnk in links:
                assert not lnk.startswith(("/", "http://", "https://", "file://")), f"Non-relative link {lnk} in {page}"
                res_lnk = (page.parent / lnk).resolve()
                assert res_lnk.is_file() and res_lnk.is_relative_to(p_dir_res), f"Broken/escaped link '{lnk}' in {page}"
        assert len(checked_svgs) == 174

        # 5) Strict 4-col Res 12 vs 5-col Res 9 schema tables, SQL paths, .txt companion links, manifests & playbook link
        p1_txt, p2_txt, r9_txt = p1_html.read_text(encoding="utf-8"), p2_html.read_text(encoding="utf-8"), r9_html.read_text(encoding="utf-8")
        m_r12, m_r9 = _TH_RE.search(p1_txt), _TH_RE.search(r9_txt)
        assert m_r12 is not None and m_r12.group(1) == "<th>#</th><th>Feature</th><th>SQL Type</th><th>License</th>"
        assert m_r9 is not None and m_r9.group(1) == "<th>#</th><th>Feature</th><th>SQL Type</th><th>Neighborhood Aggregation (from Res 12)</th><th>License</th>"
        assert len(ROLLUP_RES9_AGG_SPEC) == 31 and all(tok in r9_txt for tok in ("MODE(country_iso2)", "COALESCE(SUM(n_buildings)", "ROUND(MEDIAN(tt1_rail_station_walk_s)", "100.0 * AVG(CASE WHEN COALESCE(is_xborder_local", ".geoparquet", ".gpkg", ".csv.gz", "pro_full_06_neighborhood_res9.txt", "data/public/be_national/PRO_FULL/pro_full_06_neighborhood_res9.geoparquet"))
        part_glob = "data/public/be_national/PRO_FULL/pro_full_05_transit_travel_times_res12_part*.parquet"
        assert part_glob in p1_txt and part_glob in p2_txt
        assert "pro_full_05_transit_travel_times_res12_part01.txt" in p1_txt and not any(pat.search(c) for c in re.findall(r"<td><code>([^<]+)</code></td>", p1_txt) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS)
        assert "docs/portal/index.html" in (p_dir / "docs" / "PUBLISH_PLAYBOOK_DATARADE.md").read_text(encoding="utf-8")
        for mf_p, prefix in ((p_dir / "manifests" / "release_manifest.json", "docs/portal/"), (rel_dir / "manifests" / "release_manifest.json", "datarade/docs/portal/")):
            mf_files = json.loads(mf_p.read_text(encoding="utf-8"))["files"]
            portal_entries = [f for f in mf_files if str(f["path"]).startswith(prefix)]
            assert len(portal_entries) == len(html_pages) + 1 and all(f["artifact_role"] == "portal_kit_doc" for f in portal_entries)

        # 6) Unit test Markdown backtick -> <code> conversion & negative Fail-Fast guards
        bt_tpl = {"territory_context": {"sample_brussels_uccle": "Uccle urban slice."}, "skus": {"FREE_SAMPLE": {"sku_label": "Sample", "decision_focus": "Focus", "tables": {t: [{"id": f"q_{t}_{i}", "question": "Check `street_name` rank?", "business_value": "Targets `built_coverage_2d` leaders.", "technical_qa_proof": "Checks `h3_res12`.", "sector_angles": {"PropTech": "Uses `floor_area_ratio_3d` metric."}, "sql": "SELECT street_name, h3_res12 FROM read_parquet('{table_path}') LIMIT {preview_limit};"} for i in (1, 2)] for t in ("01_address_grid_res12", "02_buildings_street_res12", "03_commerce_poi_res12", "04_urban_poles_res12", "04_urban_poles_ref", "05_transit_mobility_res12", "06_neighborhood_res9")}, "multi_table": [{"id": f"m_{i}", "question": "Join `n_buildings`?", "business_value": "Correlates `local_poi_cnt`.", "technical_qa_proof": "Verifies `h3_res12`.", "sector_angles": {"Retail": "Ranks `brand_affluence_score`."}, "required_tables": ["01_address_grid_res12", "02_buildings_street_res12"], "sql": "SELECT a.street_name, a.h3_res12 FROM read_parquet('{tbl_01_address_grid_res12}') a JOIN read_parquet('{tbl_02_buildings_street_res12}') b ON a.h3_res12 = b.h3_res12 LIMIT {preview_limit};"} for i in (1, 2)]}}}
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
