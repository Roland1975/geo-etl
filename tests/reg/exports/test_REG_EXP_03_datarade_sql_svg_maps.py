# tests/reg/exports/test_REG_EXP_03_datarade_sql_svg_maps.py

import ast, json, math, re
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import xml.etree.ElementTree as ET
import h3, pyarrow as pa, pyarrow.parquet as pq, pyproj, pytest, yaml
from shapely.geometry import LineString, Polygon

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    BANNED_VIOLET_HEX_CODES, BUSINESS_SQL_DOC_FILENAME,
    MINIMAP_CITY_REPULSION_PX, MINIMAP_MIN_HALF_SPAN_M, MINIMAP_MIN_REPULSION_PX, MINIMAP_SVG_MAX_BYTES, MINIMAP_VIEWPORT,
    PORTAL_ASSETS_SUBDIR, DataradeSqlBasemapMixin, DataradeSqlSvgMapsMixin,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import validate_commercial_exports_catalog
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_4326, _BANNED_CRS_3812 = "EPSG" + ":4326", "EPSG" + ":3812"
_SVG_NS = "{http://www.w3.org/2000/svg}"
_SQL_FENCE_RE = re.compile(r"```sql\n(.*?)\n```", re.DOTALL)
_MD_ROUTE_LINK_RE = re.compile(r"\[`([^`]+)`\]\((portal/[^/\s]+/(?:public|private|free_sample)/[^/\s]+/index\.html)\)")
_MD_SVG_IMG_RE = re.compile(r"!\[Visual Preview — ([^\]]+)\]\((portal/assets/[^)]+\.svg)\)")
_RAW_H3_TEXT_RE = re.compile(r"\b\d{10,}\b|\b8[0-9a-f]{14}\b", re.IGNORECASE)


class TestRegExp03DataradeSqlSvgMaps(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-23] [GLOBAL-ARC-27] [GLOBAL-ARC-31] 42 clean 1200x560 topographic Option A SVG minimaps, 19 cities & union basemap."""

    def test_REG_EXP_03_datarade_sql_svg_maps(self) -> None:
        # 1) AST, fractal & MRO guardrails + 19 reference cities in playbooks_and_legal_templates.yaml
        for rel_p, cls_n in (
            ("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_sql_svg_maps.py", "DataradeSqlSvgMapsMixin"),
            ("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_sql_basemap.py", "DataradeSqlBasemapMixin"),
        ):
            src = Path(rel_p).read_text(encoding="utf-8")
            assert len(src.splitlines()) <= 295 and "duckdb.connect(" not in src and "paint-order=" not in src.lower() and "paint-order:" not in src.lower()
            assert _BANNED_CRS_4326 not in src.upper() and _BANNED_CRS_3812 not in src.upper() and not any(hx.upper() in src.upper() for hx in BANNED_VIOLET_HEX_CODES)
            tree = ast.parse(src)
            cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
            assert len(cls_nodes) == 1 and cls_nodes[0].name == cls_n and not cls_nodes[0].bases
            meth_nodes = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
            assert len(meth_nodes) == 4 and not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
            assert all(not any(isinstance(sub, ast.FunctionDef) for sub in ast.walk(m) if sub is not m) for m in meth_nodes)
        assert DataradeSqlSvgMapsMixin in ExpAssemblePortalKitsAndMapProcessor.__mro__ and DataradeSqlBasemapMixin in ExpAssemblePortalKitsAndMapProcessor.__mro__
        assert PORTAL_ASSETS_SUBDIR == "portal/assets" and MINIMAP_SVG_MAX_BYTES == 150_000
        assert MINIMAP_VIEWPORT == (16.0, 82.0, 780.0, 462.0) and MINIMAP_MIN_REPULSION_PX == 22.0 and MINIMAP_CITY_REPULSION_PX == 22.0 and MINIMAP_MIN_HALF_SPAN_M == 1500.0
        pb_cities = yaml.safe_load(Path("config/templates/exports/playbooks_and_legal_templates.yaml").read_text(encoding="utf-8"))["map_reference_cities"]
        assert len(pb_cities) == 19 and {"Steinfort", "Mamer", "Capellen", "Thionville", "Bastogne"}.issubset({c["name"] for c in pb_cities})

        # 2) Build enriched contractual fixture (Chaussée x3 -> buildings_sum=18, low-FAR Rue Villa x3, 16-col poles_ref, Overture v3 parks/communes/roads)
        v3, catalog = ParquetContractValidator(), validate_commercial_exports_catalog(root_dir=Path("."))
        pts_all = [
            (50.8150, 4.3550, "BE", "BE-BRU", "Uccle - Ukkel", "Chaussée de Waterloo Longue", "OK", 1.26),
            (50.8155, 4.3555, "BE", "BE-BRU", "Uccle - Ukkel", "Chaussée de Waterloo Longue", "OK", 1.26),
            (50.8160, 4.3560, "BE", "BE-BRU", "Uccle - Ukkel", "Chaussée de Waterloo Longue", "OK", 1.26),
            (50.8120, 4.3510, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Villa", "OK", 0.30),
            (50.8125, 4.3515, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Villa", "OK", 0.30),
            (50.8130, 4.3520, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Villa", "OK", 0.30),
            (50.8220, 4.3710, "BE", "BE-BRU", "Ixelles - Elsene", "Avenue Louise", "OK", 1.26),
            (49.6830, 5.8170, "BE", "BE-WAL", "Arlon", "Rue Arlon", "ENCLAVE_BARRIER", 1.26),
            (49.6600, 5.9150, "LU", "LU", "Steinfort", "Rue Lux", "OK", 1.26),
            (50.8170, 4.3570, "BE", "BE-BRU", "Uccle - Ukkel", "Rue Orphan", "QA_ROUTING_ORPHAN_WALK", 1.26),
        ]
        pts_be = [*pts_all[:3], pts_all[6], pts_all[7], (51.2200, 2.9200, "BE", "BE-VLG", "Oostende", "Rue Coast", "OK", 1.26), (50.8467, 4.3525, "BE", "BE-BRU", "Bruxelles - Brussel", "Grand-Place", "OK", 1.26), (50.8473, 4.3532, "BE", "BE-BRU", "Bruxelles - Brussel", "Rue au Beurre", "OK", 1.26)]
        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        geo_meta = json.dumps({"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Polygon"]}}}).encode("utf-8")
        tpl_by_mode: Dict[str, Dict[str, bytes]] = {}
        for mode_k, pts in (("full", pts_all), ("bru", [p for p in pts_all if p[2] == "BE" and p[3] == "BE-BRU"]), ("be", pts_be)):
            h12s = [h3.str_to_int(h3.latlng_to_cell(lat, lon, 12)) for lat, lon, *_ in pts]
            h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
            h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
            adm = lambda i: {"country_iso2": f"'{pts[i][2]}'", "municipality_name": f"'{pts[i][4]}'", "street_name": f"'{pts[i][5]}'"}
            poles_rows = [{"pole_id": f"'pole_{i}'", "country_iso2": f"'{pts[i][2]}'", "municipality_name": f"'{pts[i][4]}'", "pole_stratum_slug": "'N2_COMMERCE'", "pole_level_id": "'LEVEL_2_RES10_RING3'", "pole_elected_h3": h9s[i], "pole_elected_h3_res": 9, "pole_selection_regime": "'URBAN_ABS'", "pole_gravity_loco_score": 45.25 + i, "pole_entity_ring3_cnt": 15 + i, "pole_target_res11": h12s[i], "pole_target_res9": h9s[i], "pole_target_res8": h8s[i], "pole_lat": pts[i][0], "pole_lon": pts[i][1], "is_external_halo_pole": False} for i in range(len(pts))]
            pack_rows = {
                "pack_spine_res12": [{"h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i], "lat": pts[i][0], "lon": pts[i][1], **adm(i), "language_zone": "'FR'", "region_scope": f"'{pts[i][3]}'", "region_name": "'Brussels'", "admin_province_name": "'Brussels'", "postcode": "'1180'", "is_xborder_local": True, "is_xborder_rail_hub": False, "data_confidence_score": 0.95, "conf_3d_morpho": 0.9, "conf_road_attrs": 0.9, "qa_status_code": f"'{pts[i][6]}'"} for i in range(len(pts))],
                "pack_local_res12": [{"h3_res12": h12s[i], **adm(i), "road_class": "'residential'", "n_buildings": 5 + i, "n_addresses": 6 + i, "n_bosa_units": 8 + i, "local_house_cnt": 4, "built_coverage_2d": 0.11, "floor_area_ratio_3d": pts[i][7], "residential_purity_3d": 0.8, "true_canopy_ratio": 0.11, "calm_street_ratio": 0.8, "walk_circuity_ratio": 1.35, "barrier_park_walk_ratio": 1.25, "quiet_motorway_access_ratio": 1.45, "dist_park_perim_m": 200 + i * 10, "local_industrial_cnt": 1 + i} for i in range(len(pts))],
                "pack_magnets_res12_pro": [{"h3_res12": h12s[i], **adm(i), "local_poi_cnt": (45 if pts[i][4] == "Bruxelles - Brussel" else 0) if mode_k == "be" else (3 + i), "independent_poi_ratio": 0.65, "brand_affluence_score": 0.11, "medical_specialist_ratio": 0.1, "cat_grocery_10m_ped_cnt": 4, "cat_quarter_commercial_10m_bike_cnt": 5, "cat_restaurant_10m_bike_cnt": 15, "cat_park_10m_ped_cnt": 2, "cat_highway_access_10m_auto_cnt": 2} for i in range(len(pts))],
                "pack_poles_hierarchy_res12": [{"h3_res12": h12s[i], **adm(i), "gravity_n1_retail_score": 12.5, "gravity_n2_commercial_score": 25.5 + i, "gravity_n3_urban_core_score": 40.0, "tt1_n1_retail_daily_walk_s": 180, "tt1_n2_quarter_comm_walk_s": 240, "tt1_n2_quarter_comm_bike_s": 120, "tt1_n3_urban_core_transit_s": 900, "tt1_n3_urban_core_auto_s": 700, "has_cat_urban_core_30m_tc": True} for i in range(len(pts))],
                "poles_hierarchy_ref": poles_rows,
                "pack_gtfs_tt_res12_mob": [{"h3_res12": h12s[i], **adm(i), "has_local_bus_route": False, "has_local_tram_route": False, "cat_public_transit_10m_ped_cnt": 14 + i, "cat_public_transit_30m_tc_cnt": 24, "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_tram_stop_walk_s": 150, "tt1_metro_stop_walk_s": 300, "tt1_rail_station_walk_s": 420, "tt1_rail_station_bike_s": 240, "tt1_rail_station_transit_s": 600, "tt1_rail_station_auto_s": 360, "tt1_motorway_onramp_auto_s": 240, "tt1_primary_road_auto_s": 120, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))],
                "pack_gtfs_tt_res12_full": [{"h3_res12": h12s[i], **adm(i), "has_local_bus_route": False, "has_local_tram_route": False, "cat_public_transit_10m_ped_cnt": 14 + i, "cat_public_transit_30m_tc_cnt": 24, "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_tram_stop_walk_s": 150, "tt1_metro_stop_walk_s": 300, "tt1_rail_station_walk_s": 420, "tt1_rail_station_bike_s": 240, "tt1_rail_station_transit_s": 600, "tt1_rail_station_auto_s": 360, "tt1_motorway_onramp_auto_s": 240, "tt1_primary_road_auto_s": 120, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))],
            }
            seen_r9: Dict[int, int] = {}
            for i, h9 in enumerate(h9s): seen_r9.setdefault(h9, i)
            r9_rows: List[Dict[str, Any]] = [{"h3_res9": h9, "h3_res9_hex": f"'{h9:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1, "n_buildings_sum": 120 + i, "n_addresses_sum": 8, "n_bosa_units_sum": 250, "local_poi_cnt_sum": 14 + i, "local_transit_stop_cnt_sum": 3, "brand_affluence_score_avg": 0.11, "true_canopy_ratio_avg": 0.21, "built_coverage_2d_avg": 0.11, "tt1_rail_station_transit_s_med": 600, "tt1_n3_urban_core_auto_s_med": 700, "xborder_local_share_pct": 50.0} for h9, i in seen_r9.items()]
            r9_geo_rows = [{**row, "geometry": f"ST_GeomFromText('POLYGON(({row['lon']} {row['lat']},{row['lon']+0.01} {row['lat']},{row['lon']+0.01} {row['lat']+0.01},{row['lon']} {row['lat']+0.01},{row['lon']} {row['lat']}))')"} for row in r9_rows]
            bmap = {pk: self.given_parquet(f"mm_{mode_k}_{pk}", v3.get_contract(pk), rows, filename=f"mm_{mode_k}_{pk}.parquet").read_bytes() for pk, rows in pack_rows.items()}
            bmap["rollup_res9"] = self.given_parquet(f"mm_{mode_k}_r9", v3.get_contract("rollup_res9"), r9_rows, filename=f"mm_{mode_k}_r9.parquet").read_bytes()
            geo_p = self.given_parquet(f"mm_{mode_k}_r9g", v3.get_contract("rollup_geo_res9"), r9_geo_rows, filename=f"mm_{mode_k}_r9g.parquet")
            gt = pq.read_table(geo_p.as_posix())
            pq.write_table(gt.replace_schema_metadata({**(gt.schema.metadata or {}), b"geo": geo_meta}), geo_p.as_posix(), compression="ZSTD")
            bmap["rollup_geo_res9"] = geo_p.read_bytes()
            tpl_by_mode[mode_k] = bmap
        for slug in catalog["territories"]:
            bm = tpl_by_mode["bru" if slug == "sample_brussels_uccle" else ("be" if slug == "be_national" else "full")]
            for pk in ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full"):
                d = c_root / pk / f"territory={slug}"
                d.mkdir(parents=True, exist_ok=True)
                (d / "part-00000.parquet").write_bytes(bm[pk])
                if pk == "pack_gtfs_tt_res12_full":
                    (d / "part-00001.parquet").write_bytes(bm[pk])
            for sub_p, fn, raw_b in ((r_root / "parquet" / "rollup_res9" / f"territory={slug}", "rollup_res9.parquet", bm["rollup_res9"]), (r_root / "geoparquet" / "rollup_geo_res9" / f"territory={slug}", "rollup_geo_res9.geoparquet", bm["rollup_geo_res9"]), (r_root / "gpkg" / f"territory={slug}", "rollup_res9.gpkg", b"GPKG9"), (r_root / "csv_gz" / f"territory={slug}", "rollup_res9.csv.gz", b"CSV9")):
                sub_p.mkdir(parents=True, exist_ok=True)
                (sub_p / fn).write_bytes(raw_b)

        ov_lake = self.tmp_path / "ov_lake"
        ov_div_dir = ov_lake / "derived" / "divisions"
        ov_div_dir.mkdir(parents=True, exist_ok=True)
        (ov_div_dir / "country_envelopes.parquet").write_bytes(self.given_parquet("mm_env", v3.get_contract("country_envelopes"), [{"country_iso2": "'BE'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((2.5 49.5,6.4 49.5,6.4 51.5,2.5 51.5,2.5 49.5)))')"}, {"country_iso2": "'LU'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((5.7 49.4,6.5 49.4,6.5 50.2,5.7 50.2,5.7 49.4)))')"}], filename="country_envelopes.parquet").read_bytes())
        (ov_div_dir / "division_L4_locality.parquet").write_bytes(self.given_parquet("mm_l4", v3.get_contract("overture_division_level_contour"), [{"division_id": "'d_uccle'", "country": "'BE'", "name": "'Uccle'", "subtype": "'locality'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((4.30 50.78,4.42 50.78,4.42 50.85,4.30 50.85,4.30 50.78)))')"}, {"division_id": "'d_bxl'", "country": "'BE'", "name": "'Bruxelles'", "subtype": "'locality'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((4.33 50.83,4.38 50.83,4.38 50.86,4.33 50.86,4.33 50.83)))')"}, {"division_id": "'d_arlon'", "country": "'BE'", "name": "'Arlon'", "subtype": "'locality'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((5.75 49.62,5.96 49.62,5.96 49.74,5.75 49.74,5.75 49.62)))')"}], filename="division_L4_locality.parquet").read_bytes())
        park_polys = [Polygon([(4.32, 50.79), (4.42, 50.79), (4.42, 50.86), (4.32, 50.86)]), Polygon([(4.3540, 50.8455), (4.3560, 50.8455), (4.3560, 50.8468), (4.3540, 50.8468)]), Polygon([(5.78, 49.64), (5.94, 49.64), (5.94, 49.72), (5.78, 49.72)])]
        bb_t = pa.struct([("xmin", pa.float64()), ("xmax", pa.float64()), ("ymin", pa.float64()), ("ymax", pa.float64())])
        pq.write_table(pa.table({"subtype": ["park", "park", "forest"], "class": ["park", "park", "forest"], "geometry": pa.array([p.wkb for p in park_polys], type=pa.binary()), "bbox": pa.array([{"xmin": p.bounds[0], "xmax": p.bounds[2], "ymin": p.bounds[1], "ymax": p.bounds[3]} for p in park_polys], type=bb_t)}), (ov_lake / "raw_base_land_use_test.parquet").as_posix())
        road_lns = [LineString([(4.31, 50.81), (4.41, 50.82)]), LineString([(4.345, 50.846), (4.360, 50.848)]), LineString([(5.77, 49.68), (5.95, 49.66)])]
        pq.write_table(pa.table({"subtype": ["road", "road", "road"], "class": ["motorway", "tertiary", "primary"], "geometry": pa.array([ln.wkb for ln in road_lns], type=pa.binary()), "bbox": pa.array([{"xmin": ln.bounds[0], "xmax": ln.bounds[2], "ymin": ln.bounds[1], "ymax": ln.bounds[3]} for ln in road_lns], type=bb_t)}), (ov_lake / "raw_transportation_segment_test.parquet").as_posix())

        # 3) Run Stage 30 & verify 50 SQL / 50 preview tables / 42 SVGs (24 FREE_SAMPLE incl. 12 *_alt.svg + 18 PRO_FULL incl. 9 *_alt.svg, 0 PRIVATE_OFFER)
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        lin_meta = {"parent_iso_run_id": "ISO_REF", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"}
        with patch.object(proc, "extract_territory_sql_basemaps", wraps=proc.extract_territory_sql_basemaps) as spy_bm:
            res = proc.process_portal_kits_and_map(canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir, reports_out_dir=self.tmp_path / "s30_out", run_reports_dir=self.tmp_path / "run_rep", lineage_meta=lin_meta, overture_divisions_dir=ov_div_dir, root_dir=Path("."))
        bm_req = spy_bm.call_args[0][1]
        bru_bm, bru_b = bm_req["sample_brussels_uccle"]["basemap_bounds"], bm_req["sample_brussels_uccle"]["bounds"]
        assert bru_bm[0] <= bru_b[0] and bru_bm[1] >= bru_b[1] and bru_bm[2] <= bru_b[2] and bru_bm[3] >= bru_b[3] and (bru_bm[1] - bru_bm[0]) >= 3000.0 and (bru_bm[3] - bru_bm[2]) >= 3000.0
        sm = res["summary_metrics"]
        assert "business_sql_split_files_count" not in sm and sm["business_sql_minimap_svgs_count"] == 42 and sm["asset_svgs_count"] == 12
        p_dir, idx_p = rel_dir / "datarade", rel_dir / "datarade" / "docs" / BUSINESS_SQL_DOC_FILENAME
        idx_txt = idx_p.read_text(encoding="utf-8")
        route_links, md_svgs = _MD_ROUTE_LINK_RE.findall(idx_txt), _MD_SVG_IMG_RE.findall(idx_txt)
        assert len(route_links) == 13 and all((idx_p.parent / rel_h).resolve().is_file() for _, rel_h in route_links) and len(res["datarade_business_sql_minimap_svgs"]) == 42
        assert len(_SQL_FENCE_RE.findall(idx_txt)) == 42 and len(md_svgs) == 42 and len(re.findall(r"(?m)^\| --- \|", idx_txt)) == 42 and all((idx_p.parent / rs).resolve().is_file() for _, rs in md_svgs)

        # 4) Validate 42/42 clean 1200x560 SVGs: uncluttered header, wrapped question/locations (0 ellipsis), *_alt.svg, topography & zero float32 noise
        svg_dir = p_dir / "docs" / PORTAL_ASSETS_SUBDIR
        svg_files = sorted(svg_dir.glob("*.svg"))
        assert len(svg_files) == 42 and sum(f.name.startswith("dr_sample_") for f in svg_files) == 24 and sum(f.name.startswith(("dr_corridor_public_", "dr_be_public_", "dr_lu_cb_public_")) for f in svg_files) == 18 and sum(f.name.endswith("_alt.svg") for f in svg_files) == 21 and all(f.name.startswith(("dr_sample_", "dr_corridor_public_", "dr_be_public_", "dr_lu_cb_public_")) for f in svg_files)
        banned_legacy = ("SQL Spatial Preview", "Topographic Legend", "Mapped Points:", "Static Option A", "SKU:", "Territory:", "Query ID:", "Datarade |")
        for svg_p in svg_files:
            s_txt, root = svg_p.read_text(encoding="utf-8"), ET.fromstring(svg_p.read_text(encoding="utf-8"))
            t_nodes = [el for el in root.iter(f"{_SVG_NS}text") if "".join(el.itertext()).strip()]
            assert svg_p.stat().st_size < MINIMAP_SVG_MAX_BYTES and 'fill="#F8FAFC"' in s_txt and "paint-order" not in s_txt.lower() and not any(bl in s_txt for bl in banned_legacy) and '<rect x="16" y="82" width="780" height="462" rx="8"/>' in s_txt and 'x="812" y="82" width="372" height="462"' in s_txt and "Uccle - Ukkel" not in s_txt and "Ixelles - Elsene" not in s_txt and root.attrib["viewBox"] == "0 0 1200 560" and len(t_nodes) >= 4 and not any(_RAW_H3_TEXT_RE.search("".join(el.itertext())) for el in t_nodes)
        m1_svg = (svg_dir / "dr_sample_brussels_free_sample_m1.svg").read_text(encoding="utf-8")
        m1_alt_svg, m6_svg = (svg_dir / "dr_sample_brussels_free_sample_m1_alt.svg").read_text(encoding="utf-8"), (svg_dir / "dr_sample_brussels_free_sample_m6.svg").read_text(encoding="utf-8")
        be_m1_svg = (svg_dir / "dr_be_public_pro_full_m1.svg").read_text(encoding="utf-8")
        assert ">dr_sample_brussels_free<" in m1_svg and "| sample_m1" not in m1_svg and 'data-marker-kind="direct"' in m1_svg and "Chaussée de Waterloo Longue — Uccle (BE) · 18<" in m1_svg and "…" not in m1_svg
        assert ">dr_sample_brussels_free — Quick Alternative<" in m1_alt_svg and "| sample_m1_alt" not in m1_alt_svg and "· 24<" in m1_alt_svg and ">dr_be_public — Quick Alternative<" in (svg_dir / "dr_be_public_pro_full_m1_alt.svg").read_text(encoding="utf-8")
        assert 'y="48"' in m6_svg and 'y="65"' in m6_svg and "..." not in m6_svg and "· 0.95<" in m6_svg and 'data-marker-kind="centroid"' in be_m1_svg
        assert "· 0.80<" in (svg_dir / "dr_sample_brussels_free_sample_m4.svg").read_text(encoding="utf-8") and "· 240<" in (svg_dir / "dr_sample_brussels_free_sample_m5.svg").read_text(encoding="utf-8") and "· 1.45<" in (svg_dir / "dr_sample_brussels_free_sample_m5_alt.svg").read_text(encoding="utf-8") and "· 14<" in (svg_dir / "dr_be_public_pro_full_m3.svg").read_text(encoding="utf-8")
        be_m2_txt = (svg_dir / "dr_be_public_pro_full_m2.svg").read_text(encoding="utf-8")
        assert '<g class="topo-parks" fill="#DCFCE7" stroke="#86EFAC" stroke-width="0.6"><path ' in be_m2_txt and '<g class="topo-communes" fill="none" stroke="#CBD5E1" stroke-width="0.7" stroke-opacity="0.85"><path ' in be_m2_txt and '<g class="topo-roads-' in be_m2_txt
        assert "0.109999" not in idx_txt and "1.259999" not in idx_txt and "1.259999" not in (p_dir / "docs/portal/be_national/private/V1_PROPTECH_RESIDENTIAL/index.html").read_text(encoding="utf-8")

        # 5) Direct union viewport (0 clipping, symmetric center, >=3000m floor), territory_hull_xy consumption, marker repulsion & float32 cleanup
        vp_b = proc.compute_sql_minimap_viewport_bounds([{"mx": 3923600.0, "my": 3097200.0}, {"mx": 4100000.0, "my": 3097340.0}], (3780000.0, 4060000.0, 2980000.0, 3200000.0), (0.0, 1.0, 0.0, 1.0), MINIMAP_VIEWPORT)
        vp_fl = proc.compute_sql_minimap_viewport_bounds([{"mx": 5000.0, "my": 5000.0}], (4900.0, 5100.0, 4900.0, 5100.0), (0.0, 1.0, 0.0, 1.0), MINIMAP_VIEWPORT)
        assert vp_b[0] <= 3780000.0 and vp_b[1] >= 4100000.0 and vp_b[2] <= 2980000.0 and vp_b[3] >= 3200000.0 and abs((vp_b[0] + vp_b[1]) * 0.5 - 3940000.0) < 1e-6 and abs((vp_b[2] + vp_b[3]) * 0.5 - 3090000.0) < 1e-6 and (vp_fl[1] - vp_fl[0]) >= 3000.0 and (vp_fl[3] - vp_fl[2]) >= 3000.0
        pv_f32 = proc.execute_business_sql_previews(p_dir, [{"route_id": "dr_f32", "sku_id": "FREE_SAMPLE", "territory_slug": "sample_brussels_uccle", "multi_table": [], "tables": {"02_buildings_street_res12": [{"id": "q_f32", "question": "Float32?", "sql": "SELECT ROUND(true_canopy_ratio::DOUBLE, 2) AS c, ROUND(floor_area_ratio_3d::DOUBLE, 2) AS f, h3_res12 FROM read_parquet('data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_02_buildings_street_res12.parquet') LIMIT 1;"}]}}])
        assert pv_f32[("dr_f32", "q_f32")]["rows"][0][:2] == (0.11, 1.26)
        stacked = [{"rank": r, "px": 406.0, "py": 313.0, "kind": "direct", "label": f"Loc {r}"} for r in range(1, 11)]
        rep = proc.repel_sql_minimap_markers(stacked, MINIMAP_VIEWPORT, MINIMAP_MIN_REPULSION_PX)
        assert len(rep) == 10 and all(math.hypot(rep[j]["px"] - rep[i]["px"], rep[j]["py"] - rep[i]["py"]) >= MINIMAP_MIN_REPULSION_PX for i in range(10) for j in range(i + 1, 10))
        _, ov_svg = proc.render_clipped_topographic_basemap({}, {}, [{"name": "Uccle", "tier": "sample", "mx": 5000.0, "my": 5000.0}], MINIMAP_VIEWPORT, (0.0, 10000.0, 0.0, 10000.0), [(406.0, 313.0, 13.0)], "sample_brussels_uccle")
        m_txt = re.search(r'<text x="([0-9.]+)" y="([0-9.]+)" text-anchor="(start|end|middle)"[^>]*fill="#0F172A"[^>]*>Uccle</text>', ov_svg)
        assert m_txt is not None
        lx, ly, anc, ew = float(m_txt.group(1)), float(m_txt.group(2)), m_txt.group(3), max(24.0, len("Uccle") * 6.8)
        bx0, bx1 = (lx, lx + ew) if anc == "start" else ((lx - ew, lx) if anc == "end" else (lx - ew * 0.5, lx + ew * 0.5))
        assert math.hypot(max(bx0 - 406.0, 0.0, 406.0 - bx1), max((ly - 12.0) - 313.0, 0.0, 313.0 - ly)) - 13.0 >= 4.0
        assert math.hypot(max(bx0 - 406.0, 0.0, 406.0 - bx1), max((ly - 12.0) - 313.0, 0.0, 313.0 - ly)) <= MINIMAP_CITY_REPULSION_PX + 0.5
        _, ov_wm = proc.render_clipped_topographic_basemap({}, {"BE": [[(0.0, 0.0), (10000.0, 0.0), (10000.0, 10000.0), (0.0, 10000.0), (0.0, 0.0)]]}, [{"name": "Uccle", "tier": "sample", "mx": 5000.0, "my": 5000.0}], MINIMAP_VIEWPORT, (0.0, 10000.0, 0.0, 10000.0), [], "sample_brussels_uccle")
        m_wm = re.search(r'<text x="([0-9.]+)" y="([0-9.]+)" text-anchor="(start|end|middle)"[^>]*fill="#0F172A"[^>]*>Uccle</text>', ov_wm)
        assert m_wm is not None and ">BE<" in ov_wm
        wlx, wly, wanc = float(m_wm.group(1)), float(m_wm.group(2)), m_wm.group(3)
        wbx0, wbx1 = (wlx, wlx + ew) if wanc == "start" else ((wlx - ew, wlx) if wanc == "end" else (wlx - ew * 0.5, wlx + ew * 0.5))
        assert wbx1 < 393.0 or wbx0 > 419.0 or wly < 300.0 or (wly - 12.0) > 316.0
        _, ov_blocked = proc.render_clipped_topographic_basemap({}, {}, [{"name": "Uccle", "tier": "sample", "mx": 5000.0, "my": 5000.0}], MINIMAP_VIEWPORT, (0.0, 10000.0, 0.0, 10000.0), [(406.0 + dx, 313.0 + dy, 13.0) for dx in (-22.0, 0.0, 22.0) for dy in (-22.0, 0.0, 22.0)], "sample_brussels_uccle")
        assert "Uccle" not in ov_blocked
        mg_stub = {"raw_hex_xy": {}, "slug_r6": {}, "bounds": (0.0, 10000.0, 0.0, 10000.0), "country_rings_xy": {}, "cities": [], "territory_hull_xy": {"sample_brussels_uccle": {"rings": [[(1000.0, 1000.0), (9000.0, 1000.0), (9000.0, 9000.0), (1000.0, 9000.0), (1000.0, 1000.0)]], "bounds": (1000.0, 9000.0, 1000.0, 9000.0)}}}
        bdl_stub, q_stub = {"route_id": "dr_t", "sku_id": "FREE_SAMPLE", "territory_slug": "sample_brussels_uccle"}, {"id": "q_t", "question": "Leader check?"}
        s_zero, _ = proc._render_single_sql_minimap_svg(bdl_stub, q_stub, {"points": [], "spatial_mode": "footprint"}, mg_stub, "v1.0")
        assert "Footprint-only preview (0 pts)" in s_zero and '<path d="M' in s_zero.split('class="territory-footprint"', 1)[1].split("</g>", 1)[0] and len([el for el in ET.fromstring(s_zero).iter(f"{_SVG_NS}text") if "".join(el.itertext()).strip()]) >= 4
        with patch.object(proc, "repel_sql_minimap_markers", return_value=[{"rank": 1, "px": 200.0, "py": 200.0, "orig_px": 215.0, "orig_py": 200.0, "r": 13.0, "kind": "direct"}]):
            s_near, _ = proc._render_single_sql_minimap_svg(bdl_stub, q_stub, {"points": [{"rank": 1, "mx": 5000.0, "my": 5000.0, "kind": "direct", "label": "A"}], "spatial_mode": "direct"}, mg_stub, "v1.0")
        assert 'stroke-dasharray="2,2"' not in s_near and 'r="2.2"' not in s_near
        with patch.object(proc, "repel_sql_minimap_markers", return_value=[{"rank": 1, "px": 200.0, "py": 200.0, "orig_px": 240.0, "orig_py": 200.0, "r": 13.0, "kind": "direct"}, {"rank": 2, "px": 245.0, "py": 200.0, "orig_px": 245.0, "orig_py": 200.0, "r": 12.0, "kind": "direct"}]):
            s_dot_hide, _ = proc._render_single_sql_minimap_svg(bdl_stub, q_stub, {"points": [{"rank": 1, "mx": 5000.0, "my": 5000.0, "kind": "direct", "label": "A"}], "spatial_mode": "direct"}, mg_stub, "v1.0")
        assert 'stroke-dasharray="2,2"' in s_dot_hide and 'r="2.2"' not in s_dot_hide
        bm_src = Path("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_sql_basemap.py").read_text(encoding="utf-8")
        tf_m = pyproj.Transformer.from_crs("OGC:CRS84", str(cfg_s30["global.metric_crs"]).strip().strip('"'), always_xy=True)
        r_pts, _ = proc._extract_preview_spatial_points(["country_iso2", "municipality_name", "street_name", "avg_calm_ratio", "lat", "lon"], [["BE", "Ixelles", "Rue Conseil", 1.0, 50.822, 4.371]], tf_m, metric_col="avg_calm_ratio")
        i_pts, _ = proc._extract_preview_spatial_points(["country_iso2", "municipality_name", "street_name", "units_sum", "lat", "lon"], [["BE", "Uccle", "Rue Test", 27, 50.815, 4.355]], tf_m, metric_col="units_sum")
        ov_map = proc.parse_map_view_overrides("dr_t:q_t:4.33,50.80,4.39,50.83", str(cfg_s30["global.metric_crs"]))
        ov_b = ov_map[("dr_t", "q_t")]
        assert "sx * 0.22" in bm_src and "sy * 0.22" in bm_src and r_pts[0]["label"].endswith("· 1.00") and i_pts[0]["label"].endswith("· 27") and abs((ov_b[1] - ov_b[0]) / (ov_b[3] - ov_b[2]) - (780.0 / 462.0)) < 1e-4 and proc._render_single_sql_minimap_svg(bdl_stub, q_stub, {"points": [], "spatial_mode": "footprint"}, {**mg_stub, "_bbox_overrides": ov_map}, "v1.0")[1] > 0

        # 6) Manifest portal_kit_doc indexing (0 portal/routes/*.md + 42 SVGs) & negative Fail-Fast guards
        for mf_p, pfx in ((p_dir / "manifests/release_manifest.json", "docs/"), (rel_dir / "manifests/release_manifest.json", "datarade/docs/")):
            mf_roles = {f["path"]: f["artifact_role"] for f in json.loads(mf_p.read_text(encoding="utf-8"))["files"]}
            assert not any("portal/routes/" in k for k in mf_roles) and sum(1 for k in mf_roles if k.startswith(f"{pfx}{PORTAL_ASSETS_SUBDIR}/") and k.endswith(".svg")) == 42
        for bad_ov in ("dr_t:q_t:4.39,50.80,4.33,50.83", "bad_item", f"dr_t:q_t:{_BANNED_CRS_4326}"):
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"): proc.parse_map_view_overrides(bad_ov, str(cfg_s30["global.metric_crs"]))
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"): proc.execute_business_sql_previews(p_dir, [{"route_id": "dr_bad", "sku_id": "FREE_SAMPLE", "territory_slug": "sample_brussels_uccle", "multi_table": [{"id": "bad_q", "question": "Bad?", "sql": "SELECT * FROM read_parquet('../outside.parquet') LIMIT 5;"}], "tables": {}}])
