# tests/reg/exports/test_REG_EXP_03_datarade_sql_svg_maps.py

import ast
import json
from pathlib import Path
import re
from typing import Any, Dict, List
import xml.etree.ElementTree as ET
import h3
import pyarrow.parquet as pq
import pytest

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    BANNED_VIOLET_HEX_CODES,
    BUSINESS_SQL_ASSETS_SUBDIR,
    BUSINESS_SQL_DIRNAME,
    BUSINESS_SQL_DOC_FILENAME,
    MINIMAP_SVG_MAX_BYTES,
    DataradeSqlSvgMapsMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import validate_commercial_exports_catalog
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_4326 = "EPSG" + ":4326"
_BANNED_CRS_3812 = "EPSG" + ":3812"
_SVG_NS = "{http://www.w3.org/2000/svg}"
_SQL_FENCE_RE = re.compile(r"```sql\n(.*?)\n```", re.DOTALL)
_MD_ROUTE_LINK_RE = re.compile(r"\[`([^`]+)`\]\((business_sql/[^)]+\.md)\)")
_MD_SVG_IMG_RE = re.compile(r"!\[Visual Preview — ([^\]]+)\]\((assets/[^)]+\.svg)\)")


class TestRegExp03DataradeSqlSvgMaps(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-27] [GLOBAL-ARC-31] 174 Option A SQL minimap SVGs & lossless Markdown split."""

    def test_REG_EXP_03_datarade_sql_svg_maps(self) -> None:
        # 1) AST, fractal & MRO guardrails on mixin_datarade_sql_svg_maps.py (<= 270 L, def=4/4, 0 base, 0 nested/free def, 0 duckdb.connect)
        mx_p = Path("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_sql_svg_maps.py")
        src = mx_p.read_text(encoding="utf-8")
        assert len(src.splitlines()) <= 270 and "duckdb.connect(" not in src and "paint-order=" not in src.lower() and "paint-order:" not in src.lower()
        assert _BANNED_CRS_4326 not in src.upper() and _BANNED_CRS_3812 not in src.upper()
        assert not any(hx.upper() in src.upper() for hx in BANNED_VIOLET_HEX_CODES)
        tree = ast.parse(src)
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "DataradeSqlSvgMapsMixin" and not cls_nodes[0].bases
        meth_nodes = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
        assert len(meth_nodes) == 4 and not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        assert all(not any(isinstance(sub, ast.FunctionDef) for sub in ast.walk(m) if sub is not m) for m in meth_nodes)
        assert DataradeSqlSvgMapsMixin in ExpAssemblePortalKitsAndMapProcessor.__mro__
        assert BUSINESS_SQL_DIRNAME == "business_sql" and BUSINESS_SQL_ASSETS_SUBDIR == "assets" and MINIMAP_SVG_MAX_BYTES == 150_000

        # 2) Build full contractual fixture (>=3 same street/municipality + ENCLAVE_BARRIER + QA_ROUTING_ORPHAN_WALK + country_envelopes)
        v3 = ParquetContractValidator()
        catalog = validate_commercial_exports_catalog(root_dir=Path("."))
        pts = [
            (50.8150, 4.3550, "BE", "BE-BRU", "Uccle", "Rue Minimap", "OK"),
            (50.8155, 4.3555, "BE", "BE-BRU", "Uccle", "Rue Minimap", "OK"),
            (50.8160, 4.3560, "BE", "BE-BRU", "Uccle", "Rue Minimap", "OK"),
            (49.6830, 5.8170, "BE", "BE-WAL", "Arlon", "Rue Arlon", "ENCLAVE_BARRIER"),
            (49.6600, 5.9150, "LU", "LU", "Steinfort", "Rue Lux", "OK"),
            (50.8170, 4.3570, "BE", "BE-BRU", "Uccle", "Rue Orphan", "QA_ROUTING_ORPHAN_WALK"),
        ]
        h12s = [h3.str_to_int(h3.latlng_to_cell(lat, lon, 12)) for lat, lon, *_ in pts]
        h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
        h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
        spine_rows = [
            {"h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i], "lat": pts[i][0], "lon": pts[i][1], "country_iso2": f"'{pts[i][2]}'", "language_zone": "'FR'", "region_scope": f"'{pts[i][3]}'", "region_name": "'Wallonia'", "admin_province_name": "'Luxembourg'", "municipality_name": f"'{pts[i][4]}'", "postcode": "'1180'", "street_name": f"'{pts[i][5]}'", "is_xborder_local": True, "is_xborder_rail_hub": False, "data_confidence_score": 0.95, "conf_3d_morpho": 0.9, "conf_road_attrs": 0.9, "qa_status_code": f"'{pts[i][6]}'"}
            for i in range(len(pts))
        ]
        local_rows = [{"h3_res12": h12s[i], "road_class": "'residential'", "n_buildings": 4 + i, "n_addresses": 6 + i, "n_bosa_units": 8 + i, "built_coverage_2d": 0.35, "floor_area_ratio_3d": 1.2, "true_canopy_ratio": 0.22, "calm_street_ratio": 0.8, "dist_park_perim_m": 200, "local_industrial_cnt": 1 + i} for i in range(len(pts))]
        mag_rows = [{"h3_res12": h12s[i], "local_poi_cnt": 3 + i, "brand_affluence_score": 0.65, "cat_grocery_10m_ped_cnt": 4, "cat_park_10m_ped_cnt": 2, "cat_highway_access_10m_auto_cnt": 2} for i in range(len(pts))]
        pole_r12_rows = [{"h3_res12": h12s[i], "gravity_n1_retail_score": 12.5, "gravity_n2_commercial_score": 25.0, "gravity_n3_urban_core_score": 40.0, "tt1_n3_urban_core_transit_s": 900, "tt1_n3_urban_core_auto_s": 700, "has_cat_urban_core_30m_tc": True} for i in range(len(pts))]
        poles_ref_rows = [
            {"pole_id": f"'pole_{i}'", "pole_stratum_slug": "'N2_COMMERCE'", "pole_level_id": "'LEVEL_2_RES10_RING3'", "pole_elected_h3": h9s[i], "pole_elected_h3_res": 9, "pole_selection_regime": "'URBAN_ABS'", "pole_gravity_loco_score": 45.0 + i, "pole_entity_ring3_cnt": 15 + i, "pole_target_res11": h12s[i], "pole_target_res9": h9s[i], "pole_target_res8": h8s[i], "pole_lat": pts[i][0], "pole_lon": pts[i][1], "is_external_halo_pole": False}
            for i in range(len(pts))
        ]
        gtfs_rows = [{"h3_res12": h12s[i], "cat_public_transit_10m_ped_cnt": 5 + i, "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_rail_station_transit_s": 600, "tt1_motorway_onramp_auto_s": 240, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))]
        seen_r9: Dict[int, int] = {}
        for i, h9 in enumerate(h9s):
            seen_r9.setdefault(h9, i)
        r9_rows: List[Dict[str, Any]] = [{"h3_res9": h9, "h3_res9_hex": f"'{h9:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1, "n_buildings_sum": 5, "n_addresses_sum": 8, "n_bosa_units_sum": 10, "local_poi_cnt_sum": 4, "local_transit_stop_cnt_sum": 3, "brand_affluence_score_avg": 0.65, "true_canopy_ratio_avg": 0.22, "built_coverage_2d_avg": 0.35, "tt1_rail_station_transit_s_med": 600, "tt1_n3_urban_core_auto_s_med": 700, "xborder_local_share_pct": 50.0} for h9, i in seen_r9.items()]
        r9_geo_rows = [{**row, "geometry": f"ST_GeomFromText('POLYGON(({row['lon']} {row['lat']},{row['lon']+0.01} {row['lat']},{row['lon']+0.01} {row['lat']+0.01},{row['lon']} {row['lat']+0.01},{row['lon']} {row['lat']}))')"} for row in r9_rows]

        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        pack_rows = {"pack_spine_res12": spine_rows, "pack_local_res12": local_rows, "pack_magnets_res12_pro": mag_rows, "pack_poles_hierarchy_res12": pole_r12_rows, "poles_hierarchy_ref": poles_ref_rows, "pack_gtfs_tt_res12_mob": gtfs_rows, "pack_gtfs_tt_res12_full": gtfs_rows}
        tpl_bytes = {pk: self.given_parquet(f"mm_{pk}", v3.get_contract(pk), rows, filename=f"mm_{pk}.parquet").read_bytes() for pk, rows in pack_rows.items()}
        r9_pq_b = self.given_parquet("mm_r9", v3.get_contract("rollup_res9"), r9_rows, filename="mm_r9.parquet").read_bytes()
        geo_p = self.given_parquet("mm_r9_geo", v3.get_contract("rollup_geo_res9"), r9_geo_rows, filename="mm_r9_geo.parquet")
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
        ov_div_dir = self.tmp_path / "ov_div"
        ov_div_dir.mkdir(parents=True, exist_ok=True)
        env_rows = [
            {"country_iso2": "'BE'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((2.5 49.5,6.4 49.5,6.4 51.5,2.5 51.5,2.5 49.5)))')"},
            {"country_iso2": "'LU'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((5.7 49.4,6.5 49.4,6.5 50.2,5.7 50.2,5.7 49.4)))')"},
        ]
        (ov_div_dir / "country_envelopes.parquet").write_bytes(self.given_parquet("mm_env", v3.get_contract("country_envelopes"), env_rows, filename="country_envelopes.parquet").read_bytes())

        # 3) Run Stage 30 & verify summary metrics, split Markdown (1 index + 13 sheets), Top-N tables & 174 SVG links
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        lin_meta = {"parent_iso_run_id": "ISO_REF", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"}
        res = proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir, reports_out_dir=self.tmp_path / "s30_out", run_reports_dir=self.tmp_path / "run_rep", lineage_meta=lin_meta, overture_divisions_dir=ov_div_dir, root_dir=Path("."))
        sm = res["summary_metrics"]
        assert sm["business_sql_split_files_count"] == 13 and sm["business_sql_minimap_svgs_count"] == 174 and sm["asset_svgs_count"] == 12
        p_dir = rel_dir / "datarade"
        idx_p = p_dir / "docs" / BUSINESS_SQL_DOC_FILENAME
        idx_txt = idx_p.read_text(encoding="utf-8")
        assert len(_SQL_FENCE_RE.findall(idx_txt)) == 0
        route_links = _MD_ROUTE_LINK_RE.findall(idx_txt)
        assert len(route_links) == 13 and len(res["datarade_business_sql_route_docs"]) == 13 and len(res["datarade_business_sql_minimap_svgs"]) == 174

        total_sql, total_svg_links, total_preview_tables = 0, 0, 0
        for r_id, rel_md in route_links:
            r_p = (idx_p.parent / rel_md).resolve()
            assert r_p.is_file() and r_p == res["datarade_business_sql_route_docs"][r_id].resolve()
            r_txt = r_p.read_text(encoding="utf-8")
            assert f"../{BUSINESS_SQL_DOC_FILENAME}" in r_txt and "Business and Commercial Value" in r_txt and "Technical and QA Proof" in r_txt and "Sector Angles" in r_txt
            r_sqls = _SQL_FENCE_RE.findall(r_txt)
            r_svgs = _MD_SVG_IMG_RE.findall(r_txt)
            assert len(r_sqls) == len(r_svgs) and len(r_sqls) > 0
            total_sql += len(r_sqls)
            total_svg_links += len(r_svgs)
            total_preview_tables += len(re.findall(r"(?m)^\| --- \|", r_txt))
            for _, rel_svg in r_svgs:
                assert (r_p.parent / rel_svg).resolve().is_file()
            for tbl_blk in re.findall(r"(?m)^(\| --- \|.*(?:\n\| .* \|)+)", r_txt):
                assert 1 <= len(tbl_blk.splitlines()) - 1 <= 10
        assert total_sql == 174 and total_svg_links == 174 and total_preview_tables == 174

        # 4) Validate 174/174 SVG minimaps (XML, 800x450, <150KB, #F8FAFC, >=4 <text> font-family, double halo, 0 paint-order/violet/CRS, direct+centroid)
        halo_toks = ('fill="none" stroke="#FFFFFF"', 'stroke-linejoin="round"', 'fill="#0F172A" stroke="none"')
        svg_files = sorted((p_dir / "docs" / BUSINESS_SQL_DIRNAME / BUSINESS_SQL_ASSETS_SUBDIR).glob("*.svg"))
        assert len(svg_files) == 174
        direct_cnt, centroid_cnt = 0, 0
        for svg_p in svg_files:
            s_txt = svg_p.read_text(encoding="utf-8")
            assert svg_p.stat().st_size < MINIMAP_SVG_MAX_BYTES and 'fill="#F8FAFC"' in s_txt and "paint-order" not in s_txt.lower()
            assert _BANNED_CRS_4326 not in s_txt.upper() and _BANNED_CRS_3812 not in s_txt.upper() and all(hx.upper() not in s_txt.upper() for hx in BANNED_VIOLET_HEX_CODES)
            assert all(ht in s_txt for ht in halo_toks)
            root = ET.fromstring(s_txt)
            assert root.attrib["viewBox"] == "0 0 800 450" and root.attrib["width"] == "800" and root.attrib["height"] == "450"
            t_nodes = [el for el in root.iter(f"{_SVG_NS}text") if "".join(el.itertext()).strip()]
            assert len(t_nodes) >= 4 and all(bool(str(el.attrib.get("font-family", "")).strip()) for el in t_nodes)
            direct_cnt += s_txt.count('data-marker-kind="direct"')
            centroid_cnt += s_txt.count('data-marker-kind="centroid"')
        assert direct_cnt > 0 and centroid_cnt > 0

        # 5) Verify portal_kit_doc indexing in both release_manifest.json files
        for mf_p, pfx in ((p_dir / "manifests/release_manifest.json", f"docs/{BUSINESS_SQL_DIRNAME}/"), (rel_dir / "manifests/release_manifest.json", f"datarade/docs/{BUSINESS_SQL_DIRNAME}/")):
            mf_roles = {f["path"]: f["artifact_role"] for f in json.loads(mf_p.read_text(encoding="utf-8"))["files"]}
            split_mds = [k for k in mf_roles if k.startswith(pfx) and k.endswith(".md")]
            split_svgs = [k for k in mf_roles if k.startswith(f"{pfx}{BUSINESS_SQL_ASSETS_SUBDIR}/") and k.endswith(".svg")]
            assert len(split_mds) == 13 and len(split_svgs) == 174 and all(mf_roles[k] == "portal_kit_doc" for k in [*split_mds, *split_svgs])

        # 6) Negative Fail-Fast guards [REG-EXP-03] & clean partial-fixture fallback
        bad_sql_bdl = [{"route_id": "dr_bad", "sku_id": "FREE_SAMPLE", "territory_slug": "sample_brussels_uccle", "multi_table": [{"id": "bad_sql", "question": "Bad?", "sql": "SELECT nonexistent_col FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet') LIMIT 5;"}], "tables": {}}]
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc.execute_business_sql_previews(p_dir, bad_sql_bdl)
        esc_bdl = [{"route_id": "dr_esc", "sku_id": "FREE_SAMPLE", "territory_slug": "sample_brussels_uccle", "multi_table": [{"id": "esc_q", "question": "Escape?", "sql": "SELECT * FROM read_parquet('../outside.parquet') LIMIT 5;"}], "tables": {}}]
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc.execute_business_sql_previews(p_dir, esc_bdl)
        partial_dir = self.tmp_path / "partial_portal"
        partial_dir.mkdir(parents=True, exist_ok=True)
        part_bdl = [{"route_id": "dr_part", "sku_id": "FREE_SAMPLE", "territory_slug": "sample_brussels_uccle", "multi_table": [{"id": "miss_q", "question": "Missing pack?", "sql": "SELECT h3_res12 FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_02_buildings_street_res12.parquet') LIMIT 5;"}], "tables": {}}]
        part_prev = proc.execute_business_sql_previews(partial_dir, part_bdl)
        assert part_prev[("dr_part", "miss_q")]["skipped_missing_files"] is True and part_prev[("dr_part", "miss_q")]["spatial_mode"] == "footprint"
        map_geom = proc._extract_res6_tile_matrix_and_contours(c_root, catalog["territories"], ov_div_dir, 500.0)
        part_svg_res = proc.render_datarade_sql_minimap_svgs(partial_dir, part_bdl, part_prev, map_geom, "v1.0")
        part_svg_txt = part_svg_res["svg_paths"][("dr_part", "miss_q")].read_text(encoding="utf-8")
        assert part_svg_res["svgs_count"] == 1 and "Mapped Points: 0" in part_svg_txt and ET.fromstring(part_svg_txt).attrib["viewBox"] == "0 0 800 450"
