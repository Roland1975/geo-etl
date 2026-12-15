# tests/reg/exports/test_REG_EXP_03_datarade_business_sql.py

import ast
import copy
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List
import h3
import pyarrow.parquet as pq
import pytest
import yaml

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    BANNED_VIOLET_HEX_CODES,
    BUSINESS_SQL_DOC_FILENAME,
    DATARADE_PACK_THEME_MAP,
    DATARADE_SKU_FLAT_PACKS,
    ROLLUP_RES9_THEME_SLUG,
    THEME_TO_CONTRACT_ID,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS, validate_commercial_exports_catalog
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_STR = "EPSG" + ":4326"
_SQL_FENCE_RE = re.compile(r"```sql\n(.*?)\n```", re.DOTALL)
_UNRESOLVED_PH_RE = re.compile(r"\{[A-Za-z0-9_]+\}")


class TestRegExp03DataradeBusinessSql(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Datarade B2B SQL YAML catalog, markdown doc & real DuckDB execution."""

    def test_REG_EXP_03_datarade_business_sql(self) -> None:
        # 1) AST & fractal checks on mixin_datarade_business_sql.py (<= 270 L, 1 class, 0 base, 4 defs, 0 nested/free def, 0 violet/CRS)
        mixin_p = Path("core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_business_sql.py")
        src = mixin_p.read_text(encoding="utf-8")
        assert len(src.splitlines()) <= 270 and _BANNED_CRS_STR not in src.upper()
        assert not any(hx.upper() in src.upper() for hx in BANNED_VIOLET_HEX_CODES)
        tree = ast.parse(src)
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        assert len(cls_nodes) == 1 and cls_nodes[0].name == "DataradeBusinessSqlMixin" and not cls_nodes[0].bases
        meth_nodes = [n for n in cls_nodes[0].body if isinstance(n, ast.FunctionDef)]
        assert len(meth_nodes) == 4 and not [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        for m in meth_nodes:
            assert not any(isinstance(sub, ast.FunctionDef) for sub in ast.walk(m) if sub is not m)
        assert len(THEME_TO_CONTRACT_ID) == 8 and ROLLUP_RES9_THEME_SLUG in THEME_TO_CONTRACT_ID

        # 2) Validate real SSOT YAML catalog (8 SKUs, 45 SKU x table pairs, 90 single-table, 16 multi-table, 106 total)
        yaml_p = Path("config/templates/exports/datarade_business_sql_templates.yaml")
        tpl = yaml.safe_load(yaml_p.read_text(encoding="utf-8"))
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        stats = proc.validate_business_sql_templates(tpl)
        assert stats == {"skus_count": 8, "table_pairs_count": 45, "table_queries_count": 90, "multi_table_queries_count": 16, "total_queries_count": 106}

        # 3) Build full contractual fixture (all 8 contracts; pack_gtfs_tt_res12_full in 2 parts; aligned pole_target_res9; GeoParquet 1.1)
        v3 = ParquetContractValidator()
        catalog = validate_commercial_exports_catalog(root_dir=Path("."))
        pts = [(50.815, 4.355, "BE", "BE-BRU", "Uccle"), (49.683, 5.817, "BE", "BE-WAL", "Arlon"), (49.660, 5.915, "LU", "LU", "Steinfort")]
        h12s = sorted(h3.str_to_int(h3.latlng_to_cell(lat, lon, 12)) for lat, lon, _, _, _ in pts)
        h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
        h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
        spine_rows = [
            {
                "h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i],
                "lat": pts[i][0], "lon": pts[i][1], "country_iso2": f"'{pts[i][2]}'", "language_zone": "'FR'",
                "region_scope": f"'{pts[i][3]}'", "region_name": "'Wallonia'", "admin_province_name": "'Luxembourg'",
                "municipality_name": f"'{pts[i][4]}'", "postcode": "'1180'", "street_name": "'Rue Business'",
                "is_xborder_local": True, "is_xborder_rail_hub": False, "data_confidence_score": 0.95,
                "conf_3d_morpho": 0.9, "conf_road_attrs": 0.9, "qa_status_code": "'OK'",
            }
            for i in range(len(pts))
        ]
        local_rows = [{"h3_res12": h12s[i], "road_class": "'residential'", "n_buildings": 4 + i, "n_addresses": 6 + i, "n_bosa_units": 8 + i, "built_coverage_2d": 0.35, "floor_area_ratio_3d": 1.2, "true_canopy_ratio": 0.22, "calm_street_ratio": 0.8, "dist_park_perim_m": 200, "local_industrial_cnt": 1 + i} for i in range(len(pts))]
        mag_rows = [{"h3_res12": h12s[i], "local_poi_cnt": 3 + i, "brand_affluence_score": 0.65, "cat_grocery_10m_ped_cnt": 4, "cat_park_10m_ped_cnt": 2, "cat_highway_access_10m_auto_cnt": 2} for i in range(len(pts))]
        pole_r12_rows = [{"h3_res12": h12s[i], "gravity_n1_retail_score": 12.5, "gravity_n2_commercial_score": 25.0, "gravity_n3_urban_core_score": 40.0, "tt1_n3_urban_core_transit_s": 900, "tt1_n3_urban_core_auto_s": 700, "has_cat_urban_core_30m_tc": True} for i in range(len(pts))]
        poles_ref_rows = [
            {
                "pole_id": f"'pole_{i}'", "pole_stratum_slug": "'N2_COMMERCE'", "pole_level_id": "'LEVEL_2_RES10_RING3'",
                "pole_elected_h3": h9s[i], "pole_elected_h3_res": 9, "pole_selection_regime": "'URBAN_ABS'",
                "pole_gravity_loco_score": 45.0 + i, "pole_entity_ring3_cnt": 15 + i,
                "pole_target_res11": h12s[i], "pole_target_res9": h9s[i], "pole_target_res8": h8s[i],
                "pole_lat": pts[i][0], "pole_lon": pts[i][1], "is_external_halo_pole": False,
            }
            for i in range(len(pts))
        ]
        gtfs_rows = [{"h3_res12": h12s[i], "cat_public_transit_10m_ped_cnt": 5 + i, "gtfs_distinct_operators_10m_walk_cnt": 2, "gtfs_distinct_countries_tc_cnt": 2, "tt1_bus_stop_walk_s": 180, "tt1_rail_station_transit_s": 600, "tt1_motorway_onramp_auto_s": 240, "tt1_ev_charging_auto_s": 300} for i in range(len(pts))]
        r9_rows = [{"h3_res9": h9s[i], "h3_res9_hex": f"'{h9s[i]:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1, "n_buildings_sum": 5, "n_addresses_sum": 8, "n_bosa_units_sum": 10, "local_poi_cnt_sum": 4, "local_transit_stop_cnt_sum": 3, "brand_affluence_score_avg": 0.65, "true_canopy_ratio_avg": 0.22, "built_coverage_2d_avg": 0.35, "tt1_rail_station_transit_s_med": 600, "tt1_n3_urban_core_auto_s_med": 700, "xborder_local_share_pct": 50.0} for i in range(len(pts))]
        r9_geo_rows = [{**r9_rows[i], "geometry": f"ST_GeomFromText('POLYGON(({pts[i][1]} {pts[i][0]},{pts[i][1]+0.01} {pts[i][0]},{pts[i][1]+0.01} {pts[i][0]+0.01},{pts[i][1]} {pts[i][0]+0.01},{pts[i][1]} {pts[i][0]}))')"} for i in range(len(pts))]

        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        pack_rows_map: Dict[str, List[Dict[str, Any]]] = {
            "pack_spine_res12": spine_rows, "pack_local_res12": local_rows, "pack_magnets_res12_pro": mag_rows,
            "pack_poles_hierarchy_res12": pole_r12_rows, "poles_hierarchy_ref": poles_ref_rows,
            "pack_gtfs_tt_res12_mob": gtfs_rows, "pack_gtfs_tt_res12_full": gtfs_rows,
        }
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
            for sub_p, fn, raw_b in (
                (r_root / "parquet" / "rollup_res9" / f"territory={slug}", "rollup_res9.parquet", r9_pq_b),
                (r_root / "geoparquet" / "rollup_geo_res9" / f"territory={slug}", "rollup_geo_res9.geoparquet", geo_b),
                (r_root / "gpkg" / f"territory={slug}", "rollup_res9.gpkg", b"GPKG9"),
                (r_root / "csv_gz" / f"territory={slug}", "rollup_res9.csv.gz", b"CSV9"),
            ):
                sub_p.mkdir(parents=True, exist_ok=True)
                (sub_p / fn).write_bytes(raw_b)

        # 4) Run Stage 30, verify BUSINESS_USE_CASES_AND_SQL.md (13 routes, 174 SQL blocks, _part*.parquet, .geoparquet & manifests)
        res = proc.process_portal_kits_and_map(
            canonical_root=c_root, rollups_root=r_root, release_dir=rel_dir,
            reports_out_dir=self.tmp_path / "s30_out", run_reports_dir=self.tmp_path / "run_rep",
            lineage_meta={"parent_iso_run_id": "ISO_REF", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"},
            root_dir=Path("."),
        )
        p_dir = rel_dir / "datarade"
        biz_doc = p_dir / "docs" / BUSINESS_SQL_DOC_FILENAME
        assert res["datarade_business_sql_doc"] == biz_doc and biz_doc.is_file() and res["summary_metrics"]["business_sql_queries_count"] == 174
        md_txt = biz_doc.read_text(encoding="utf-8")
        assert _BANNED_CRS_STR not in md_txt.upper() and not _UNRESOLVED_PH_RE.search(md_txt)
        assert not any(hx.upper() in md_txt.upper() for hx in BANNED_VIOLET_HEX_CODES)
        assert "data/public/benelux_fr_de_corridor/PRO_FULL/pro_full_05_transit_travel_times_res12_part*.parquet" in md_txt
        assert "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_06_neighborhood_res9.geoparquet" in md_txt
        for mf_p, rel_doc_p in ((p_dir / "manifests/release_manifest.json", f"docs/{BUSINESS_SQL_DOC_FILENAME}"), (rel_dir / "manifests/release_manifest.json", f"datarade/docs/{BUSINESS_SQL_DOC_FILENAME}")):
            mf_roles = {f["path"]: f["artifact_role"] for f in json.loads(mf_p.read_text(encoding="utf-8"))["files"]}
            assert mf_roles[rel_doc_p] == "portal_kit_doc"

        # 5) Real DuckDB execution of all 174 SQL blocks extracted from BUSINESS_USE_CASES_AND_SQL.md (0 errors, >= 1 row each)
        sql_blocks = _SQL_FENCE_RE.findall(md_txt)
        assert len(sql_blocks) == 174
        prev_cwd = Path.cwd()
        try:
            os.chdir(p_dir)
            for idx, sql_q in enumerate(sql_blocks, start=1):
                rows = self.db.execute(sql_q).fetchall()
                assert len(rows) >= 1, f"Business SQL query #{idx} returned 0 rows:\n{sql_q}"
        finally:
            os.chdir(prev_cwd)

        # 6) Negative Fail-Fast [REG-EXP-03] template guards (missing SKU, !=2 table/multi, banned CRS, forbidden col, invalid required_tables)
        bad_missing_sku = copy.deepcopy(tpl)
        del bad_missing_sku["skus"]["PRO_FULL"]
        bad_table_cnt = copy.deepcopy(tpl)
        bad_table_cnt["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"].pop()
        bad_multi_cnt = copy.deepcopy(tpl)
        bad_multi_cnt["skus"]["PRO_FULL"]["multi_table"].pop()
        bad_crs = copy.deepcopy(tpl)
        bad_crs["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0]["question"] += f" ({_BANNED_CRS_STR})"
        bad_col = copy.deepcopy(tpl)
        bad_col["skus"]["PRO_FULL"]["tables"]["01_address_grid_res12"][0]["sql"] = "SELECT ov_secret_id FROM read_parquet('{table_path}') LIMIT 1;"
        bad_req = copy.deepcopy(tpl)
        bad_req["skus"]["V4_INSURANCE_CLIMATE_ENV"]["multi_table"][0]["required_tables"].append("05_transit_mobility_res12")
        for bad_tpl in (bad_missing_sku, bad_table_cnt, bad_multi_cnt, bad_crs, bad_col, bad_req):
            with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
                proc.validate_business_sql_templates(bad_tpl)
        assert set(DATARADE_SKU_FLAT_PACKS.keys()) == set(tpl["skus"].keys()) and len(DATARADE_PACK_THEME_MAP) == 7
        assert all(not any(pat.search(c) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS) for c in ("h3_res12", "h3_res9", "pole_target_res9"))
