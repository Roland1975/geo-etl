# tests/reg/exports/test_REG_EXP_03_portal_kits_playbooks_and_svg.py

import csv
import errno
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List
from unittest.mock import patch
import h3
import pyarrow.parquet as pq
import pytest
from shapely.geometry import MultiPolygon, Polygon, shape

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import ASSET_SVG_FILENAMES, PORTAL_LISTING_FILENAMES, PORTAL_ORDER, PORTAL_PLAYBOOK_FILENAMES
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import CARTO_TITLE_RE, FORBIDDEN_INTERNAL_COL_PATTERNS, load_commercial_territories_cfg
from core.utils.config.ssot_footprint_preflight import load_ssot_csv_rows
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from executors.exec_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapExecutor
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_STR = "EPSG" + ":4326"


class TestRegExp03PortalKitsPlaybooksAndSvg(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-11] [TOOL-AUDIT-00] Stage 30 sealed 4-portal kits, dual notebooks, Enterprise DDL & SVG map."""

    def test_REG_EXP_03_portal_kits_playbooks_and_svg(self) -> None:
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
        slug_subs = {"benelux_fr_de_corridor": synth_rows, "be_national": [r for r in synth_rows if r["country_iso2"] == "'BE'"], "lu_national": [r for r in synth_rows if r["country_iso2"] == "'LU'"], "sample_brussels_uccle": [synth_rows[0]], "lu_crossborder_basin": [r for r in synth_rows if r["country_iso2"] in ("'BE'", "'LU'")], "sample_arlon_lux_border": [r for r in synth_rows if r["country_iso2"] in ("'BE'", "'LU'")]}
        for slug in territories:
            sub = slug_subs[slug] if slug in slug_subs else ([synth_rows[3]] if "lille" in slug else ([synth_rows[4], synth_rows[5]] if "euregio" in slug else [synth_rows[0]]))
            s_dir, r9_dir, r8_dir = canonical_root / "pack_spine_res12" / f"territory={slug}", rollups_root / "parquet" / "rollup_res9" / f"territory={slug}", rollups_root / "parquet" / "rollup_res8" / f"territory={slug}"
            gpkg_d, csv_d = rollups_root / "gpkg" / f"territory={slug}", rollups_root / "csv_gz" / f"territory={slug}"
            for d in (s_dir, r9_dir, r8_dir, gpkg_d, csv_d):
                d.mkdir(parents=True, exist_ok=True)
            (s_dir / "part-00000.parquet").write_bytes(self.given_parquet(f"sp_{slug}", spine_c, sub, filename=f"sp_{slug}.parquet").read_bytes())
            r9_rows = [{"h3_res9": r["h3_res9"], "h3_res9_hex": f"'{r['h3_res9']:x}'", "lat": r["lat"], "lon": r["lon"], "country_iso2_dominant": r["country_iso2"], "active_cells_res12_cnt": 1} for r in sub]
            r8_rows = [{"h3_res8": r["h3_res8"], "h3_res8_hex": f"'{r['h3_res8']:x}'", "lat": r["lat"], "lon": r["lon"], "country_iso2_dominant": r["country_iso2"], "active_cells_res12_cnt": 1} for r in sub]
            (r9_dir / "rollup_res9.parquet").write_bytes(self.given_parquet(f"r9_{slug}", r9_c, r9_rows, filename=f"r9_{slug}.parquet").read_bytes())
            (r8_dir / "rollup_res8.parquet").write_bytes(self.given_parquet(f"r8_{slug}", r8_c, r8_rows, filename=f"r8_{slug}.parquet").read_bytes())
            for rk in ("res9", "res8"):
                (gpkg_d / f"rollup_{rk}.gpkg").write_bytes(b"GPKG")
                (csv_d / f"rollup_{rk}.csv.gz").write_bytes(b"CSVGZ")

        ov_div_dir = self.tmp_path / "ov_div"
        ov_div_dir.mkdir(parents=True, exist_ok=True)
        (ov_div_dir / "country_envelopes.parquet").write_bytes(self.given_parquet("env_be", v3.get_contract("country_envelopes"), [{"country_iso2": "'BE'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((4.2 50.7,4.6 50.7,4.6 50.9,4.2 50.9,4.2 50.7)))')"}], filename="country_envelopes.parquet").read_bytes())
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        stage_out, run_rep_dir = self.tmp_path / "stage30_out", self.tmp_path / "run_reports"
        lineage = {"parent_iso_run_id": "ISO_REF_BENELUX", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"}
        res = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30).process_portal_kits_and_map(
            canonical_root=canonical_root, rollups_root=rollups_root, release_dir=rel_dir,
            reports_out_dir=stage_out, run_reports_dir=run_rep_dir, lineage_meta=lineage, overture_divisions_dir=ov_div_dir, root_dir=Path("."),
        )

        # 1) Non-Cartesian counts, 0 root flat folders, autonomous {portal}/data/ hardlinks & master pricing matrix
        sm = res["summary_metrics"]
        assert sm["active_routes_count"] == 27 and sm["portal_kits_count"] == 4 and sm["portal_manifests_count"] == 4 and sm["portal_pricing_matrices_count"] == 4 and sm["portal_data_files_total"] > 0
        assert (sm["playbooks_count"], sm["listings_count"], sm["legal_files_count"], sm["sql_scripts_count"], sm["client_notebooks_count"], sm["qa_notebooks_count"], sm["notebooks_count"], sm["asset_svgs_count"]) == (4, 4, 12, 4, 2, 1, 3, 39)
        for flat_bad in ("docs", "legal", "sql", "notebooks", "assets", "manifests/delta_sharing_config.json", "manifests/territory_boundaries.geojson"):
            assert not (rel_dir / flat_bad).exists(), f"Unexpected flat root artifact: {flat_bad}"
        master_mx_txt = (self.tmp_path / "MASTER_CATALOG_AND_PRICING_MATRIX.md").read_text(encoding="utf-8")
        unres_re = re.compile(r"\{[a-z][a-z0-9_]*\}")
        assert all(tok in master_mx_txt for tok in (*PORTAL_ORDER, *territories.keys(), "EUR 4900 / yr", "EUR 6900 / yr", "EUR 9900 / yr")) and "../data/" not in master_mx_txt and "/ purchase" not in master_mx_txt.lower() and not unres_re.search(master_mx_txt)

        # 2) Per-portal sealing: docs/, DATA_DICTIONARY.csv, CHANGELOG.md, legal/ (3 files/portal), assets/ & manifests/
        expected_eula = {"snowflake": "CUSTOM_EULA_SNOWFLAKE.md", "datarade": "DIRECT_B2B_EULA_TEMPLATE.md", "databricks": "CUSTOM_EULA_DATABRICKS.md", "carto": "EULA_CARTO_SPATIAL.md"}
        expected_gj_cnt, expected_rt_cnt, exp_img_cnt = {"snowflake": 5, "datarade": 8, "databricks": 5, "carto": 5}, {"snowflake": 7, "datarade": 11, "databricks": 5, "carto": 4}, {"snowflake": 9, "datarade": 12, "databricks": 9, "carto": 9}
        gtfs_ops = [r["operator_name"] for r in load_ssot_csv_rows(Path("config/csv"))["gtfs_sources_cfg.csv"] if r["enabled"].strip().lower() == "true"]
        assert len(gtfs_ops) == 13
        glosses = ("~10 m", "~175 m", "official transit schedules", "building volume density", "no mobile tracking, GDPR-safe")
        for portal in PORTAL_ORDER:
            p_dir = rel_dir / portal
            assert len(list((p_dir / "docs").iterdir())) == 5
            pmx_txt = (p_dir / "docs" / "PORTAL_OFFERS_AND_PRICING_MATRIX.md").read_text(encoding="utf-8")
            assert not unres_re.search(pmx_txt) and "../data/" not in pmx_txt and "/ purchase" not in pmx_txt.lower() and "EUR " in pmx_txt and "/ yr" in pmx_txt and all(other not in pmx_txt.lower() for other in PORTAL_ORDER if other != portal)
            p_sample = p_dir / "data" / "canonical" / "pack_spine_res12" / "territory=sample_arlon_lux_border" / "part-00000.parquet"
            assert p_sample.is_file() and not p_sample.is_symlink() and os.stat(p_sample).st_ino == os.stat(canonical_root / "pack_spine_res12/territory=sample_arlon_lux_border/part-00000.parquet").st_ino
            pb_txt = (p_dir / "docs" / PORTAL_PLAYBOOK_FILENAMES[portal]).read_text(encoding="utf-8")
            ls_txt = (p_dir / "docs" / PORTAL_LISTING_FILENAMES[portal]).read_text(encoding="utf-8")
            assert not unres_re.search(pb_txt) and not unres_re.search(ls_txt) and all(g in pb_txt for g in glosses)
            assert "Image #1 (Hero Cover)" in pb_txt and f"Image #{exp_img_cnt[portal]}" in pb_txt and "assets/05_map_benelux_fr_de_corridor.png" in pb_txt and "assets/05_map_samples.png" in pb_txt and "assets/01_layers_res12.png" in pb_txt and "assets/06_build_vs_buy.png" in pb_txt and not any(k in pb_txt for k in ("05a_", "05b_", "05c_", "05_territory_coverage_map"))
            assert "s3://geo-etl-commercial-eu-west-1" in pb_txt and "cloudflare r2" not in pb_txt.lower() and _BANNED_CRS_STR not in pb_txt.upper()
            subs = re.findall(r"\*\*Short Subtitle \(<= 160 chars\)\*\*: `([^`]+)`", pb_txt)
            assert len(subs) == expected_rt_cnt[portal] and len(set(subs)) == len(subs) and all(0 < len(s) <= 160 for s in subs)
            assert f"**Scoped Territories**: `{expected_gj_cnt[portal]}`" in pb_txt and f"**Scoped Territories**: `{expected_gj_cnt[portal]}`" in ls_txt and "9 Canonical Commercial Territories" not in pb_txt and "9 Canonical Commercial Territories" not in ls_txt
            cl_low = (p_dir / "docs" / "CHANGELOG.md").read_text(encoding="utf-8").lower()
            assert all(other not in cl_low for other in PORTAL_ORDER if other != portal)
            with (p_dir / "docs" / "DATA_DICTIONARY.csv").open("r", encoding="utf-8", newline="") as fh:
                d_rows = list(csv.DictReader(fh))
            d_cols = {dr["col_name"] for dr in d_rows}
            assert all(not any(pat.search(c) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS) for c in d_cols)
            assert (any(dr["tier_min"] == "ENTERPRISE" for dr in d_rows)) is (portal == "snowflake")
            assert ("h3_res9_hex" in d_cols) is (portal in ("datarade", "carto")) and ("h3_res8_hex" in d_cols) is (portal == "carto")
            legal_names = {f.name for f in (p_dir / "legal").iterdir() if f.is_file()}
            assert legal_names == {expected_eula[portal], "ATTRIBUTION_AND_LICENSES.txt", "PRIVACY_GDPR_STATEMENT.md"}
            assert all(not unres_re.search((p_dir / "legal" / fn).read_text(encoding="utf-8")) for fn in legal_names)
            attr_txt = (p_dir / "legal" / "ATTRIBUTION_AND_LICENSES.txt").read_text(encoding="utf-8")
            assert all(op in attr_txt for op in gtfs_ops) and "0 PII" in (p_dir / "legal" / "PRIVACY_GDPR_STATEMENT.md").read_text(encoding="utf-8")
            p_svgs = sorted((p_dir / "assets").glob("*.svg"))
            assert len(ASSET_SVG_FILENAMES) == 6 and len(p_svgs) == exp_img_cnt[portal] and all((p_dir / "assets" / s).is_file() for s in ASSET_SVG_FILENAMES) and not any(p.name.startswith(("05a_", "05b_", "05c_")) for p in p_svgs)
            a_txts = [p.read_text(encoding="utf-8") for p in p_svgs]
            assert all(not unres_re.search(t) and "#005A9C" not in t.upper() and "paint-order" not in t.lower() and "<script" not in t for t in a_txts) and "#1E40AF" in (p_dir / "assets" / "01_layers_res12.svg").read_text(encoding="utf-8")
            cov_xml = (p_dir / "reports" / f"coverage_map_{portal}.svg").read_text(encoding="utf-8").split("<script", 1)[0]
            assert not unres_re.search(cov_xml) and "#1E40AF" in cov_xml and "#005A9C" not in cov_xml.upper() and ",event)" in cov_xml
            gj_raw = (p_dir / "manifests" / "territory_boundaries.geojson").read_text(encoding="utf-8")
            assert _BANNED_CRS_STR not in gj_raw.upper() and json.loads(gj_raw)["crs_name"] == "OGC:CRS84" and len(json.loads(gj_raw)["features"]) == expected_gj_cnt[portal]
            p_mf = json.loads((p_dir / "manifests" / "release_manifest.json").read_text(encoding="utf-8"))
            assert p_mf["portal"] == portal and p_mf["kit_files_count"] >= 17 and p_mf["data_files_count"] >= 5 and "shared_data_files_count" not in p_mf and not any(f["path"].startswith("../data/") for f in p_mf["files"]) and any(f["path"].startswith("data/") and "num_rows" in f for f in p_mf["files"])
            if portal == "datarade":
                dr_ps = [f["path"] for f in p_mf["files"]]
                assert not any("rollup_res8" in x for x in dr_ps) and sum(x.endswith("rollup_res9.gpkg") for x in dr_ps) == 8 and sum(x.endswith("rollup_res9.csv.gz") for x in dr_ps) == 8
            assert (p_dir / "manifests" / "delta_sharing_config.json").is_file() is (portal == "databricks")

        assert "allow_mcd_eu=false" in (rel_dir / "snowflake/docs/PUBLISH_PLAYBOOK_SNOWFLAKE.md").read_text(encoding="utf-8") and "quickstart_snowflake.ipynb" in (rel_dir / "snowflake/docs/PUBLISH_PLAYBOOK_SNOWFLAKE.md").read_text(encoding="utf-8")
        dr_pb = (rel_dir / "datarade/docs/PUBLISH_PLAYBOOK_DATARADE.md").read_text(encoding="utf-8")
        assert dr_pb.count("(`PUBLIC_LISTING`") == 3 and dr_pb.count("(`PRIVATE_OFFER`") == 8 and "Starts at EUR " in dr_pb and "assets/05_map_hainaut_namur_ardennes_crossborder.png" in dr_pb
        dbx_pb = (rel_dir / "databricks/docs/PUBLISH_PLAYBOOK_DATABRICKS.md").read_text(encoding="utf-8")
        assert "(`B1_SPINE`" not in dbx_pb and "(`B2_LOCAL`" not in dbx_pb and "delta_res12" in dbx_pb
        carto_titles = re.findall(r"\*\*Title \(copy-paste\)\*\*: `([^`]+)`", (rel_dir / "carto/docs/PUBLISH_PLAYBOOK_CARTO.md").read_text(encoding="utf-8"))
        assert len(carto_titles) == 4 and all(CARTO_TITLE_RE.match(t) for t in carto_titles)

        # 3) Portal-scoped SQL, Snowflake Enterprise DDL contract parity & dual notebook governance (+ live offline execution)
        assert {f.name for f in (rel_dir / "snowflake/sql").iterdir()} == {"snowflake_ddl_and_views.sql", "snowflake_usage_examples.sql"}
        assert {f.name for f in (rel_dir / "databricks/sql").iterdir()} == {"databricks_views_v1_v6.sql"}
        assert {f.name for f in (rel_dir / "carto/sql").iterdir()} == {"carto_workflows_join.sql"}
        assert not (rel_dir / "datarade/sql").exists() and not (rel_dir / "carto/notebooks").exists() and not (rel_dir / "datarade/notebooks").exists()
        sf_ddl = (rel_dir / "snowflake/sql/snowflake_ddl_and_views.sql").read_text(encoding="utf-8")
        assert "CREATE EXTERNAL TABLE" not in sf_ddl.upper() and "SECURE VIEW ENTERPRISE_FULL_SPATIAL_MART" in sf_ddl.upper()
        for tbl_name, cid, expected_n in (("PACK_MAGNETS_RES12_ENT", "pack_magnets_res12_ent", 28), ("PACK_GTFS_TT_RES12_FULL", "pack_gtfs_tt_res12_full", 58), ("POLES_HIERARCHY_REF", "poles_hierarchy_ref", 14)):
            m = re.search(rf"TABLE\s+{tbl_name}\s*\((.*?)\)\s*CLUSTER BY", sf_ddl, re.DOTALL | re.IGNORECASE)
            assert m is not None, f"Missing DDL table {tbl_name}"
            ddl_cols = [ln.strip().rstrip(",").split()[0] for ln in m.group(1).splitlines() if ln.strip()]
            contract_cols = list(v3.get_contract(cid).keys())
            assert len(ddl_cols) == expected_n and ddl_cols == contract_cols
        assert "H3_LATLNG_TO_CELL(" in (rel_dir / "snowflake/sql/snowflake_usage_examples.sql").read_text(encoding="utf-8")
        assert "CARTODB.H3_FROMGEOGPOINT(ST_GEOGPOINT(lon, lat), 12)" in (rel_dir / "carto/sql/carto_workflows_join.sql").read_text(encoding="utf-8")
        ds_cfg = json.loads((rel_dir / "databricks/manifests/delta_sharing_config.json").read_text(encoding="utf-8"))
        assert ds_cfg["storage_provider"] == "aws_s3" and all(t["sku_id"] not in ("B1_SPINE", "B2_LOCAL") for t in ds_cfg["shares"][0]["schemas"][0]["tables"])

        qa_nb = json.loads((rel_dir / "reports/qa_notebooks/executive_demo.ipynb").read_text(encoding="utf-8"))
        dbx_nb = json.loads((rel_dir / "databricks/notebooks/quickstart_databricks.ipynb").read_text(encoding="utf-8"))
        sf_nb = json.loads((rel_dir / "snowflake/notebooks/quickstart_snowflake.ipynb").read_text(encoding="utf-8"))
        assert qa_nb["nbformat"] == 4 and "../../datarade/data/canonical" in "".join(qa_nb["cells"][1]["source"]) and "../../datarade/data/rollups/parquet" in "".join(qa_nb["cells"][1]["source"])
        assert dbx_nb["nbformat"] == 4 and "../data/delta" in "".join(dbx_nb["cells"][1]["source"]) and "../data/canonical" in "".join(dbx_nb["cells"][1]["source"])
        assert sf_nb["nbformat"] == 4 and sf_nb["nbformat_minor"] == 5 and "../data/canonical" in "".join(sf_nb["cells"][1]["source"])
        prev_cwd = os.getcwd()
        try:
            os.chdir(rel_dir / "snowflake" / "notebooks")
            sf_ns: Dict[str, Any] = {}
            exec(compile("".join(sf_nb["cells"][1]["source"]), "quickstart_snowflake.ipynb", "exec"), sf_ns)
            assert len(sf_ns["df"]) > 0
        finally:
            os.chdir(prev_cwd)

        # 4) Root manifest, GeoJSON sliver cleanup, Interactive SVG map + E2E Executor zero-copy replay (hardlink + EXDEV fallback)
        real_h, sliver_h = [(4.2, 50.2), (4.22, 50.2), (4.22, 50.22), (4.2, 50.22), (4.2, 50.2)], [(4.5, 50.5), (4.501, 50.5), (4.501, 50.501), (4.5, 50.501), (4.5, 50.5)]
        ext1, ext2 = [(4.0, 50.0), (5.0, 50.0), (5.0, 51.0), (4.0, 51.0), (4.0, 50.0)], [(6.0, 50.0), (6.5, 50.0), (6.5, 50.5), (6.0, 50.5), (6.0, 50.0)]
        for raw_g in (Polygon(ext1, [real_h, sliver_h]), MultiPolygon([Polygon(ext1, [real_h, sliver_h]), Polygon(ext2, [[(6.1, 50.1), (6.101, 50.1), (6.101, 50.101), (6.1, 50.101), (6.1, 50.1)]])])):
            with patch("core.mixins.exp_assemble_portal_kits_and_map.mixin_portal_sql_and_notebooks.unary_union", return_value=raw_g):
                f_sl, _ = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30).build_territory_boundaries_geojson(canonical_root, rollups_root, {"be_national": territories["be_national"]})
            g_out = shape(f_sl["be_national"]["geometry"])
            parts = [g_out] if g_out.geom_type == "Polygon" else list(g_out.geoms)
            assert all(p.exterior.is_ccw and all(Polygon(r).area >= 1e-4 for r in p.interiors) for p in parts) and len(parts[0].interiors) == 1
        rel_mf = json.loads((rel_dir / "manifests/release_manifest.json").read_text(encoding="utf-8"))
        assert set(rel_mf["portals"].keys()) == set(PORTAL_ORDER) and rel_mf["files_count"] >= 60 and any("num_rows" in f for f in rel_mf["files"]) and not any(f["path"].startswith("data/") for f in rel_mf["files"])
        svg_path = run_rep_dir / "commercial_lots_map.svg"
        svg_txt = svg_path.read_text(encoding="utf-8")
        assert svg_path.stat().st_size < 1_500_000 and _BANNED_CRS_STR not in svg_txt.upper() and svg_txt.count('class="lot-chk"') == 10 and svg_txt.count('class="portal-btn"') == 4 and "ev.shiftKey" in svg_txt and "#1E40AF" in svg_txt and not unres_re.search(svg_txt.split("<script", 1)[0])
        assert all(c in Path("config/templates/exports/playbooks_and_legal_templates.yaml").read_text(encoding="utf-8") for c in ("Charleroi", "Namur", "Valenciennes", "Charleville-Mezieres"))
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            ExpAssemblePortalKitsAndMapProcessor(self.db, config=dict(cfg_s30, **{"exp_assemble_portal_kits_and_map.svg_max_bytes": 500})).process_portal_kits_and_map(
                canonical_root=canonical_root, rollups_root=rollups_root, release_dir=self.tmp_path / "rel_fail", run_reports_dir=self.tmp_path / "rep_fail", root_dir=Path("."),
            )
        exp_prev = self.tmp_path / "data" / "runs" / "exports" / "EXP_20261213T140000_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.0"
        exp_run = self.tmp_path / "data" / "runs" / "exports" / "EXP_20261213T150000_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.0"
        s10_dir, s20_dir = exp_prev / get_stage_dir_name(self.config, "exp_build_canonical_packs", dag_name="exports"), exp_prev / get_stage_dir_name(self.config, "exp_build_rollups_and_gis", dag_name="exports")
        for d in (s10_dir, s20_dir, exp_prev / "release_v1.0" / "data", exp_run / "release_v1.0" / "data"):
            d.mkdir(parents=True, exist_ok=True)
        (exp_run / "release_v1.0" / "data" / "sentinel.txt").write_text("stale", encoding="utf-8")
        (exp_prev / "release_v1.0" / "data" / "canonical").symlink_to(canonical_root)
        (exp_prev / "release_v1.0" / "data" / "rollups").symlink_to(rollups_root)
        (exp_run / "lineage_manifest.json").write_text(json.dumps(lineage), encoding="utf-8")
        exec_s30 = ExpAssemblePortalKitsAndMapExecutor(cfg_s30, exp_run, "exp_assemble_portal_kits_and_map", {"exp_build_canonical_packs": s10_dir, "exp_build_rollups_and_gis": s20_dir})
        exec_s30.execute()
        s30_dir = exp_run / get_stage_dir_name(self.config, "exp_assemble_portal_kits_and_map", dag_name="exports")
        audit_pq = s30_dir / "reports" / "audit_exp_portal_kits_and_map.parquet"
        src_sp, dst_sp = canonical_root / "pack_spine_res12/territory=be_national/part-00000.parquet", exp_run / "release_v1.0/snowflake/data/canonical/pack_spine_res12/territory=be_national/part-00000.parquet"
        assert not (exp_run / "release_v1.0/data").exists() and (exp_run / "MASTER_CATALOG_AND_PRICING_MATRIX.md").is_file()
        assert dst_sp.is_file() and not dst_sp.is_symlink() and os.stat(dst_sp).st_ino == os.stat(src_sp).st_ino
        assert not any("rollup_res8" in f["path"] for f in json.loads((exp_run / "release_v1.0/datarade/manifests/release_manifest.json").read_text(encoding="utf-8"))["files"])
        assert (exp_run / "reports/commercial_lots_map.svg").is_file() and (exp_run / "release_v1.0/manifests/release_manifest.json").is_file()
        assert (exp_run / "release_v1.0/snowflake/notebooks/quickstart_snowflake.ipynb").is_file() and audit_pq.is_file() and pq.read_metadata(audit_pq.as_posix()).num_rows >= 5
        with patch("os.link", side_effect=OSError(errno.EXDEV, "xdev")):
            exdev_files = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30).materialize_portal_data_tree(canonical_root, rollups_root, self.tmp_path / "exdev_portal", res["portal_scopes"]["snowflake"])
        exdev_p = self.tmp_path / "exdev_portal/data/canonical/pack_spine_res12/territory=be_national/part-00000.parquet"
        assert len(exdev_files) > 0 and exdev_p.is_file() and not exdev_p.is_symlink() and exdev_p.read_bytes() == src_sp.read_bytes()
