# tests/reg/exports/test_REG_EXP_03_datarade_html_portal.py

import ast
import json
from pathlib import Path
import re
from typing import Dict, List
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
_HREF_RE = re.compile(r'href="([^"]+)"')
_TH_RE = re.compile(r"<thead><tr>(.*?)</tr></thead>", re.DOTALL)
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

        # 2) Build full contractual fixture (Res 12 mono + multi-part _part01/_part02 + Res 9 GeoParquet/GPKG/CSV.gz)
        v3 = ParquetContractValidator()
        catalog = validate_commercial_exports_catalog(root_dir=Path("."))
        pts = [
            (50.815, 4.355, "BE", "BE-BRU", "Uccle"),
            (49.683, 5.817, "BE", "BE-WAL", "Arlon"),
            (49.660, 5.915, "LU", "LU", "Steinfort"),
        ]
        h12s = sorted(h3.str_to_int(h3.latlng_to_cell(lat, lon, 12)) for lat, lon, _, _, _ in pts)
        h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
        h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
        spine_rows = [
            {
                "h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i],
                "lat": pts[i][0], "lon": pts[i][1], "country_iso2": f"'{pts[i][2]}'", "region_scope": f"'{pts[i][3]}'",
                "municipality_name": f"'{pts[i][4]}'", "street_name": "'Rue Portal'", "is_xborder_local": True,
                "is_xborder_rail_hub": False, "data_confidence_score": 0.95, "qa_status_code": "'OK'",
            }
            for i in range(len(pts))
        ]
        id_rows = [{"h3_res12": h} for h in h12s]
        poles_rows = [{"pole_id": f"'p_{i}'", "pole_stratum_slug": "'N2_COMMERCE'", "country_iso2": "'BE'", "lat": pts[i][0], "lon": pts[i][1]} for i in range(len(pts))]
        r9_rows = [{"h3_res9": h9s[i], "h3_res9_hex": f"'{h9s[i]:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1} for i in range(len(pts))]
        r9_geo_rows = [
            {**r9_rows[i], "geometry": f"ST_GeomFromText('POLYGON(({pts[i][1]} {pts[i][0]},{pts[i][1]+0.01} {pts[i][0]},{pts[i][1]+0.01} {pts[i][0]+0.01},{pts[i][1]} {pts[i][0]+0.01},{pts[i][1]} {pts[i][0]}))')"}
            for i in range(len(pts))
        ]

        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        mono_packs = ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_mob")
        tpl_bytes: Dict[str, bytes] = {}
        for pk in (*mono_packs, "pack_gtfs_tt_res12_full"):
            rows = spine_rows if pk == "pack_spine_res12" else (poles_rows if pk == "poles_hierarchy_ref" else id_rows)
            tpl_bytes[pk] = self.given_parquet(f"hp_{pk}", v3.get_contract(pk), rows, filename=f"hp_{pk}.parquet").read_bytes()
        r9_pq_b = self.given_parquet("hp_r9", v3.get_contract("rollup_res9"), r9_rows, filename="hp_r9.parquet").read_bytes()
        geo_p = self.given_parquet("hp_r9_geo", v3.get_contract("rollup_geo_res9"), r9_geo_rows, filename="hp_r9_geo.parquet")
        geo_tbl = pq.read_table(geo_p.as_posix())
        geo_meta = json.dumps({"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Polygon"]}}}).encode("utf-8")
        pq.write_table(geo_tbl.replace_schema_metadata({**(geo_tbl.schema.metadata or {}), b"geo": geo_meta}), geo_p.as_posix(), compression="ZSTD")
        geo_b = geo_p.read_bytes()

        for slug in catalog["territories"]:
            for pk in mono_packs:
                d = c_root / pk / f"territory={slug}"
                d.mkdir(parents=True, exist_ok=True)
                (d / "part-00000.parquet").write_bytes(tpl_bytes[pk])
            full_d = c_root / "pack_gtfs_tt_res12_full" / f"territory={slug}"
            full_d.mkdir(parents=True, exist_ok=True)
            (full_d / "part-00000.parquet").write_bytes(tpl_bytes["pack_gtfs_tt_res12_full"])
            (full_d / "part-00001.parquet").write_bytes(tpl_bytes["pack_gtfs_tt_res12_full"])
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

        # 3) Dark-theme style.css checks (0 zebra striping, 0 banned violet hex)
        p_dir = rel_dir / "datarade"
        portal_root = p_dir / "docs" / "portal"
        css_txt = (portal_root / "style.css").read_text(encoding="utf-8")
        assert all(hx in css_txt for hx in ("#0B1120", "#0F172A", "#22D3EE", "#F59E0B", "#EC4899"))
        assert ".sql-card" in css_txt and "pre.sql-block" in css_txt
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
        for page in html_pages:
            txt = page.read_text(encoding="utf-8")
            assert _BANNED_CRS_STR not in txt.upper() and not any(hx.upper() in txt.upper() for hx in BANNED_VIOLET_HEX_CODES)
            assert not _UNRESOLVED_PH_RE.search(txt), f"Unresolved placeholder in {page}"
            rel_parts = page.relative_to(portal_root).parts
            expected_depth = 1 if len(rel_parts) == 1 else (len(rel_parts) if rel_parts[-1] == "index.html" else len(rel_parts) + 1)
            assert txt.count("crumb-sep") == expected_depth - 1, f"Breadcrumb mismatch on {page}"
            if expected_depth == 4:
                assert txt.count('<div class="sql-card">') == 2 and txt.count('<pre class="sql-block">') == 2 and "JOIN" in txt.upper()
            elif expected_depth == 5:
                assert txt.count('<div class="sql-card">') == 2 and txt.count('<pre class="sql-block">') == 2 and "read_parquet(" in txt.lower()
            hrefs = _HREF_RE.findall(txt)
            assert hrefs, f"No hrefs on {page}"
            for href in hrefs:
                assert not href.startswith(("/", "http://", "https://", "file://")), f"Non-relative href {href} in {page}"
                assert (page.parent / href).resolve().is_file(), f"Broken href '{href}' in {page}"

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

        # 6) Negative Fail-Fast guards: forbidden internal column in Res 12 Parquet, empty deliverables & missing business_sql_templates
        bad_pq = self.tmp_path / "bad_internal.parquet"
        pq.write_table(pa.table({"h3_res12": pa.array([1], type=pa.int64()), "ov_secret_id": pa.array(["x"])}), bad_pq.as_posix())
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc._build_deliverable_schema_rows(bad_pq, False, catalog["columns"], {})
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc.render_datarade_html_portal(p_dir, scope, catalog, {}, [], [], "v1.0", "COMMERCIAL")
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc.render_datarade_html_portal(p_dir, scope, catalog, {}, [{"path": "x"}], [], "v1.0", "COMMERCIAL", None)
