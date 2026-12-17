# tests/reg/exports/test_REG_EXP_03_portal_kits_playbooks_and_svg.py

import csv, errno, json, os, re, shutil
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import h3, pyarrow.parquet as pq, pytest, yaml
from shapely.geometry import MultiPolygon, Point, Polygon, shape

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import ASSET_SVG_FILENAMES, PORTAL_LISTING_FILENAMES, PORTAL_ORDER, PORTAL_PLAYBOOK_FILENAMES
from core.mixins.exp_assemble_portal_kits_and_map.mixin_portal_sql_and_notebooks import CONCAVE_HULL_BUFFER_M
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import COMMERCIAL_COLUMNS_CSV, FORBIDDEN_INTERNAL_COL_PATTERNS, load_commercial_columns_cfg, load_commercial_territories_cfg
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
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        stage_out, run_rep_dir = self.tmp_path / "stage30_out", self.tmp_path / "run_reports"
        lineage = {"parent_iso_run_id": "ISO_REF_BENELUX", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"}
        for stale_p in ("carto", "databricks", "snowflake"):
            (rel_dir / stale_p).mkdir(parents=True, exist_ok=True)
            (rel_dir / stale_p / "stale.txt").write_text("stale", encoding="utf-8")
        res = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30).process_portal_kits_and_map(canonical_root=canonical_root, rollups_root=rollups_root, release_dir=rel_dir, reports_out_dir=stage_out, run_reports_dir=run_rep_dir, lineage_meta=lineage, overture_divisions_dir=ov_div_dir, root_dir=Path("."))

        # 1) Mono-portal Datarade counts, stale portal purge, 0 root flat folders, hardlinks & master pricing matrix
        sm = res["summary_metrics"]
        assert sm["active_routes_count"] == 13 and sm["portal_kits_count"] == 1 and sm["portal_manifests_count"] == 1 and sm["portal_pricing_matrices_count"] == 1 and sm["portal_data_files_total"] > 0 and sm["txt_companions_count"] > 0
        assert (sm["playbooks_count"], sm["listings_count"], sm["legal_files_count"], sm["sql_scripts_count"], sm["client_notebooks_count"], sm["qa_notebooks_count"], sm["notebooks_count"], sm["asset_svgs_count"]) == (1, 1, 3, 0, 0, 1, 1, 12)
        assert res["delta_sharing_config"] is None and res["s3_upload_manifest"] is not None and res["s3_upload_manifest"].is_file() and all(not (rel_dir / p).exists() for p in ("carto", "databricks", "snowflake"))
        for flat_bad in ("docs", "legal", "sql", "notebooks", "assets", "manifests/delta_sharing_config.json", "manifests/territory_boundaries.geojson"):
            assert not (rel_dir / flat_bad).exists(), f"Unexpected flat root artifact: {flat_bad}"
        master_mx_txt = (self.tmp_path / "MASTER_CATALOG_AND_PRICING_MATRIX.md").read_text(encoding="utf-8")
        unres_re = re.compile(r"\{[a-z][a-z0-9_]*\}")
        assert all(tok in master_mx_txt for tok in ("datarade", *territories.keys(), "EUR 19500 / yr", "EUR 13900 / yr", "EUR 9900 / yr", "EUR 0 / yr")) and "release_v1.0/snowflake/" not in master_mx_txt and "../data/" not in master_mx_txt and "/ purchase" not in master_mx_txt.lower() and not unres_re.search(master_mx_txt)

        # 2) Datarade kit sealing: docs/ (5), DATA_DICTIONARY.csv, CHANGELOG.md, legal/ (3), assets/ (12) & manifests/
        gtfs_ops = [r["operator_name"] for r in load_ssot_csv_rows(Path("config/csv"))["gtfs_sources_cfg.csv"] if r["enabled"].strip().lower() == "true"]
        assert len(gtfs_ops) == 13
        glosses = ("~10 m", "~175 m", "official transit schedules", "building density", "no mobile tracking, GDPR-safe")
        portal = "datarade"
        p_dir = rel_dir / portal
        assert len([p for p in (p_dir / "docs").iterdir() if p.is_file()]) == 7 and (p_dir / "docs" / "BUSINESS_USE_CASES_AND_SQL.md").is_file() and (p_dir / "docs" / "portal" / "index.html").is_file() and not (p_dir / "sql").exists() and not (p_dir / "notebooks").exists()
        assert (p_dir / "docs" / "datarade_business_sql_templates.yaml").read_bytes() == Path("config/templates/exports/datarade_business_sql_templates.yaml").read_bytes()
        pmx_txt = (p_dir / "docs" / "PORTAL_OFFERS_AND_PRICING_MATRIX.md").read_text(encoding="utf-8")
        assert not unres_re.search(pmx_txt) and "../data/" not in pmx_txt and "data/canonical/" not in pmx_txt and "/ purchase" not in pmx_txt.lower() and all(b not in pmx_txt for b in ("QA_MISSING_ADMIN", "BORDER_CORRIDOR", "ENCLAVE_BARRIER", "3D FAR")) and not re.search(r"\bcorridors?\b", pmx_txt, re.IGNORECASE) and "Regional Cross-Border" in pmx_txt and "EUR 19500 / yr" in pmx_txt and "EUR 0 / yr" in pmx_txt and all(other not in pmx_txt.lower() for other in PORTAL_ORDER if other != portal)
        p_sample = p_dir / "data" / "free_sample" / "sample_arlon_lux_border" / "FREE_SAMPLE" / "sample_01_address_grid_res12.parquet"
        p_be = p_dir / "data" / "public" / "be_national" / "PRO_FULL" / "pro_full_01_address_grid_res12.parquet"
        assert p_sample.is_file() and not p_sample.is_symlink() and os.stat(p_sample).st_ino == os.stat(canonical_root / "pack_spine_res12/territory=sample_arlon_lux_border/part-00000.parquet").st_ino
        assert p_be.is_file() and p_sample.with_suffix(".txt").is_file() and p_be.with_suffix(".txt").is_file() and not (p_dir / "data" / "canonical").exists() and not (p_dir / "data" / "rollups").exists()
        pb_txt = (p_dir / "docs" / PORTAL_PLAYBOOK_FILENAMES[portal]).read_text(encoding="utf-8")
        ls_txt = (p_dir / "docs" / PORTAL_LISTING_FILENAMES[portal]).read_text(encoding="utf-8")
        assert not unres_re.search(pb_txt) and not unres_re.search(ls_txt) and all(g in pb_txt for g in glosses)
        assert "Image #1 (Hero Cover)" in pb_txt and "Image #12" in pb_txt and "assets/05_map_benelux_fr_de_corridor.png" in pb_txt and "assets/05_map_hainaut_namur_ardennes_crossborder.png" in pb_txt and "assets/05_map_samples.png" in pb_txt and "assets/01_layers_res12.png" in pb_txt and "assets/06_build_vs_buy.png" in pb_txt
        assert "s3://geo-etl-commercial-eu-west-1" in pb_txt and "cloudflare r2" not in pb_txt.lower() and _BANNED_CRS_STR not in pb_txt.upper()
        subs = re.findall(r"\*\*Short Subtitle \(<= 160 chars\)\*\*: `([^`]+)`", pb_txt)
        assert len(subs) == 13 and len(set(subs)) == 13 and all(0 < len(s) <= 160 for s in subs)
        assert pb_txt.count("(`PUBLIC_LISTING`") == 3 and pb_txt.count("(`PRIVATE_OFFER`") == 8 and pb_txt.count("(`FREE_SAMPLE`") == 2 and "Starts at EUR 19500 / yr" in pb_txt
        assert "**Scoped Territories**: `8`" in pb_txt and "**Scoped Territories**: `8`" in ls_txt and "docs/portal/index.html" in pb_txt and "docs/BUSINESS_USE_CASES_AND_SQL.md" in pb_txt and "### ML & AI Ready" in pb_txt and "sample_weight" in pb_txt
        assert all(bad not in txt for txt in (pb_txt, ls_txt) for bad in ("UNKNOWN", "QA_MISSING_ADMIN", "BORDER_CORRIDOR", "ENCLAVE_BARRIER", "3D FAR")) and all(not re.search(r"\bcorridors?\b", txt, re.IGNORECASE) and "Regional Cross-Border" in txt and "6.75E" in txt for txt in (pb_txt, ls_txt)) and all("Regional Cross-Border" in h and "BORDER_CORRIDOR" not in h for h in ((p_dir / "docs/portal/index.html").read_text(encoding="utf-8"), (p_dir / "docs/portal/benelux_fr_de_corridor/index.html").read_text(encoding="utf-8")))
        assert "## 1b. Publication Funnel & Private Offer Strategy (3 Public + 2 Free Samples vs 8 Private Offers)" in pb_txt and pb_txt.count("**Introductory Description (copy-paste)**:") == 5
        assert "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/" in pb_txt and "data/free_sample/sample_arlon_lux_border/FREE_SAMPLE/" in pb_txt and "sample_01_address_grid_res12.parquet" not in pb_txt
        pb_tpl = yaml.safe_load(Path("config/templates/exports/playbooks_and_legal_templates.yaml").read_text(encoding="utf-8"))
        pub3, smp2 = ("dr_corridor_public", "dr_be_public", "dr_lu_cb_public"), ("dr_sample_brussels_free", "dr_sample_arlon_lux_border")
        assert set(pb_tpl["route_subtitles_by_route_id"]) == set(pub3 + smp2) == set(pb_tpl["route_intro_descriptions_by_route_id"]) and "Unlike straight-line Euclidean distances" not in pb_txt
        for rid in pub3 + smp2:
            s_t, i_t = str(pb_tpl["route_subtitles_by_route_id"][rid]), str(pb_tpl["route_intro_descriptions_by_route_id"][rid])
            assert all(b not in s_t.lower() for b in (("corridor", "enclave_barrier", "3d", "floor_area_ratio_3d", "tt1_") if rid in pub3 else ("corridor", "enclave_barrier", "anti-leakage", "without modification", "3d", "floor_area_ratio_3d"))) and all(b not in i_t.lower() for b in (("corridor", "enclave_barrier", "3d", "floor_area_ratio_3d", "tt1_") if rid in pub3 else ("corridor", "enclave_barrier", "anti-leakage", "without modification", "3d", "floor_area_ratio_3d"))) and "Unlike straight-line Euclidean distances" not in i_t and "Straight-line (" not in i_t and all(bad not in i_t for bad in ("(`PUBLIC_LISTING`", "(`PRIVATE_OFFER`", "(`FREE_SAMPLE`"))
            exp_t = ("Real-network travel times, not straight-line distance. Precomputed for every ~10 m cell across 4 modes: walk, bike, public transit, and car", "6 ready-to-run SQL queries", "Zero routing engine", "building density", "MAIDs", "mobile device IDs", "Data Processing Agreement", "DPA", "Tailored Packs & Custom Areas", "7-table", "0 PII") if rid in pub3 else ("Real-network travel times, not straight-line distance", "4 modes", "walk", "bike", "GTFS", "car", "Zero routing engine", "only the file path changes when you scale up", "building density", "12 ready-to-run SQL queries", "0 PII", "GDPR DPA")
            assert all(tok in i_t for tok in exp_t) and i_t.strip() in pb_txt and "precomputed 4-mode real-network travel times (walk, bike, GTFS, car)" in s_t
        assert all(b not in (pb_tpl["route_subtitles_by_route_id"]["dr_sample_brussels_free"] + pb_tpl["route_intro_descriptions_by_route_id"]["dr_sample_brussels_free"]).lower() for b in ("luxembourg", "cross-border", "sample_arlon_lux_border", "industrial access")) and "anti-leakage" not in str(territories["sample_brussels_uccle"]["bounds_caveat_note"]).lower() and "3d" not in str(pb_tpl["route_subtitles_by_sku"]["FREE_SAMPLE"]).lower() and "3d" not in str(pb_tpl["route_subtitles_by_sku"]["PRO_FULL"]).lower() and "building density preview." in str(pb_tpl["route_subtitles_by_sku"]["FREE_SAMPLE"])
        cl_low = (p_dir / "docs" / "CHANGELOG.md").read_text(encoding="utf-8").lower()
        assert all(other not in cl_low for other in PORTAL_ORDER if other != portal)
        with (p_dir / "docs" / "DATA_DICTIONARY.csv").open("r", encoding="utf-8", newline="") as fh:
            d_reader = csv.DictReader(fh)
            d_hdr, d_rows = list(d_reader.fieldnames or []), list(d_reader)
        assert d_hdr == ["col_name", "block_id", "pack_sku", "tier_min", "verticals_pipe", "public_dtype", "rollup_agg_rule", "license_tag", "qa_policy", "unit", "description"]
        assert all(dr["unit"].strip() and dr["description"].strip() for dr in d_rows)
        d_cols, d_packs = {dr["col_name"] for dr in d_rows}, {dr["pack_sku"] for dr in d_rows}
        r9_dict_cols = [dr["col_name"] for dr in d_rows if dr["pack_sku"] == "06_neighborhood_res9"]
        assert r9_dict_cols == list(v3.get_contract("rollup_geo_res9").keys()) and len(r9_dict_cols) == 31 and {"h3_res9", "h3_res9_hex", "n_buildings_sum", "tt1_rail_station_transit_s_med", "geometry"}.issubset(set(r9_dict_cols))
        assert all(not any(pat.search(dr["col_name"]) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS) for dr in d_rows if dr["pack_sku"] != "06_neighborhood_res9")
        assert not any(dr["tier_min"] == "ENTERPRISE" for dr in d_rows) and "h3_res8_hex" not in d_cols and "has_cat_education_10m_ped" not in d_cols
        assert "01_address_grid_res12" in d_packs and "04_urban_poles_ref" in d_packs and "06_neighborhood_res9" in d_packs and not any(pk.startswith("pack_") for pk in d_packs)
        assert any(dr["col_name"] == "is_external_halo_pole" and dr["pack_sku"] == "04_urban_poles_ref" for dr in d_rows)
        by_col_r12, by_col_all = {dr["col_name"]: dr["description"] for dr in d_rows if dr["pack_sku"] == "01_address_grid_res12"}, {dr["col_name"]: dr["description"] for dr in d_rows}
        assert all("02..05" in by_col_r12[c] for c in ("country_iso2", "municipality_name", "street_name")) and all("04_urban_poles_ref" in by_col_r12[c] for c in ("country_iso2", "municipality_name")) and all(k in by_col_all["medical_specialist_ratio"] for k in ("nearby healthcare POIs", "~300 m", "medical specialists")) and all(k in by_col_all["n_bosa_units"] for k in ("Belgian BOSA registry", "0 outside BE", "n_buildings"))
        for bad_f in ("unit", "description"):
            sim_c = self.tmp_path / f"sim_empty_{bad_f}"
            (sim_c / "config/csv").mkdir(parents=True, exist_ok=True)
            dst_csv = sim_c / COMMERCIAL_COLUMNS_CSV
            shutil.copy2(Path(COMMERCIAL_COLUMNS_CSV), dst_csv)
            raw_lns = dst_csv.read_text(encoding="utf-8").splitlines()
            hdr_i = next(i for i, ln in enumerate(raw_lns) if ln.startswith("col_name,"))
            f_idx = raw_lns[hdr_i].split(",").index(bad_f)
            row0 = next(csv.reader([raw_lns[hdr_i + 1]])); row0[f_idx] = ""
            raw_lns[hdr_i + 1] = ",".join(f'"{v}"' if "," in v else v for v in row0)
            dst_csv.write_text("\n".join(raw_lns) + "\n", encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-EXP-01\]"):
                load_commercial_columns_cfg(sim_c)
        legal_names = {f.name for f in (p_dir / "legal").iterdir() if f.is_file()}
        assert legal_names == {"DIRECT_B2B_EULA_TEMPLATE.md", "ATTRIBUTION_AND_LICENSES.txt", "PRIVACY_GDPR_STATEMENT.md"}
        assert all(not unres_re.search((p_dir / "legal" / fn).read_text(encoding="utf-8")) for fn in legal_names)
        assert all(op in (p_dir / "legal" / "ATTRIBUTION_AND_LICENSES.txt").read_text(encoding="utf-8") for op in gtfs_ops) and "0 PII" in (p_dir / "legal" / "PRIVACY_GDPR_STATEMENT.md").read_text(encoding="utf-8")
        p_svgs = sorted((p_dir / "assets").glob("*.svg"))
        assert len(ASSET_SVG_FILENAMES) == 6 and len(p_svgs) == 12 and all((p_dir / "assets" / s).is_file() for s in ASSET_SVG_FILENAMES) and not any(p.name.startswith(("05a_", "05b_", "05c_")) for p in p_svgs)
        assert all(not unres_re.search(t) and "#005A9C" not in t.upper() and "paint-order" not in t.lower() and "<script" not in t for t in (p.read_text(encoding="utf-8") for p in p_svgs)) and "#1E40AF" in (p_dir / "assets" / "01_layers_res12.svg").read_text(encoding="utf-8") and "anti-leakage" not in (p_dir / "assets" / "05_map_samples.svg").read_text(encoding="utf-8").lower()
        cov_xml = (p_dir / "reports" / "coverage_map_datarade.svg").read_text(encoding="utf-8").split("<script", 1)[0]
        assert not unres_re.search(cov_xml) and "#1E40AF" in cov_xml and "#005A9C" not in cov_xml.upper() and ",event)" in cov_xml
        gj_raw = (p_dir / "manifests" / "territory_boundaries.geojson").read_text(encoding="utf-8")
        assert _BANNED_CRS_STR not in gj_raw.upper() and json.loads(gj_raw)["crs_name"] == "OGC:CRS84" and len(json.loads(gj_raw)["features"]) == 8
        p_mf = json.loads((p_dir / "manifests" / "release_manifest.json").read_text(encoding="utf-8"))
        dr_ps = [f["path"] for f in p_mf["files"]]
        assert p_mf["portal"] == portal and p_mf["kit_files_count"] >= 17 and p_mf["data_files_count"] >= 5 and p_mf["deliverable_files_count"] > 0 and p_mf["qa_companion_txt_count"] > 0 and "shared_data_files_count" not in p_mf and not any(x.startswith("../data/") for x in dr_ps) and any(f["path"].startswith("data/") and "num_rows" in f for f in p_mf["files"])
        assert all("artifact_role" in f for f in p_mf["files"]) and "manifests/s3_upload_manifest.json" in dr_ps and any(f["path"] == "docs/datarade_business_sql_templates.yaml" and f["artifact_role"] == "portal_kit_doc" for f in p_mf["files"])
        assert not any("rollup_res8" in x or "data/canonical/" in x or "data/rollups/" in x for x in dr_ps) and sum(x.endswith("_06_neighborhood_res9.gpkg") for x in dr_ps) == 13 and sum(x.endswith("_06_neighborhood_res9.csv.gz") for x in dr_ps) == 13
        qa_nb = json.loads((rel_dir / "reports/qa_notebooks/executive_demo.ipynb").read_text(encoding="utf-8"))
        assert qa_nb["nbformat"] == 4 and "../../datarade/data/free_sample" in "".join(qa_nb["cells"][1]["source"]) and "sample_01_address_grid_res12.parquet" in "".join(qa_nb["cells"][1]["source"]) and "sample_06_neighborhood_res9.geoparquet" in "".join(qa_nb["cells"][1]["source"])

        # 3) Root manifest, SSOT concave_hull 0-hole (multi-pt + <3 pts fallback), Interactive SVG map + E2E Executor zero-copy replay
        proc_h = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        f_ch, m_ch = proc_h.build_territory_boundaries_geojson(canonical_root, rollups_root, territories)
        corr_g = shape(f_ch["benelux_fr_de_corridor"]["geometry"])
        assert CONCAVE_HULL_BUFFER_M == 300.0 and all(corr_g.contains(Point(r["lon"], r["lat"])) for r in synth_rows)
        assert all(p.exterior.is_ccw and len(p.interiors) == 0 and all(round(x, 5) == x and round(y, 5) == y for x, y in p.exterior.coords) for s in ("benelux_fr_de_corridor", "sample_brussels_uccle") for g in (shape(f_ch[s]["geometry"]),) for p in ([g] if g.geom_type == "Polygon" else list(g.geoms)))
        h_r, ext1, ext2 = [(4.2, 50.2), (4.4, 50.2), (4.4, 50.4), (4.2, 50.4), (4.2, 50.2)], [(4.0, 50.0), (5.0, 50.0), (5.0, 51.0), (4.0, 51.0), (4.0, 50.0)], [(6.0, 50.0), (6.5, 50.0), (6.5, 50.5), (6.0, 50.5), (6.0, 50.0)]
        for raw_g in (Polygon(ext1, [h_r]), MultiPolygon([Polygon(ext1, [h_r]), Polygon(ext2, [[(6.1, 50.1), (6.2, 50.1), (6.2, 50.2), (6.1, 50.2), (6.1, 50.1)]])])):
            with patch("core.mixins.exp_assemble_portal_kits_and_map.mixin_portal_sql_and_notebooks.unary_union", return_value=raw_g):
                g_out = shape(proc_h.build_territory_boundaries_geojson(canonical_root, rollups_root, {"be_national": territories["be_national"]})[0]["be_national"]["geometry"])
            assert all(p.exterior.is_ccw and len(p.interiors) == 0 for p in ([g_out] if g_out.geom_type == "Polygon" else list(g_out.geoms)))
        for leak_tok in ("QA_MISSING_ADMIN", "BORDER_CORRIDOR"):
            with pytest.raises(ValueError, match=rf"\[REG-EXP-03\].*{leak_tok}"):
                proc_h.render_portal_pricing_matrices(self.tmp_path / f"fail_{leak_tok}", res["portal_scopes"], {"territories": territories, "territories_count": len(territories), "routes_count": 13}, m_ch, {**pb_tpl, "pricing_matrices": {**pb_tpl["pricing_matrices"], "portal": {**pb_tpl["pricing_matrices"]["portal"], "footer": f"Leak {leak_tok}"}}}, "v1.0", "COMMERCIAL", "s3://geo-etl-commercial-eu-west-1", "eu-west-1", 13)
        rel_mf = json.loads((rel_dir / "manifests/release_manifest.json").read_text(encoding="utf-8"))
        assert set(rel_mf["portals"].keys()) == {"datarade"} and rel_mf["files_count"] >= 25 and any("num_rows" in f for f in rel_mf["files"]) and not any(f["path"].startswith("data/") for f in rel_mf["files"]) and any(f["path"] == "datarade/docs/datarade_business_sql_templates.yaml" and f["artifact_role"] == "portal_kit_doc" for f in rel_mf["files"])
        svg_path = run_rep_dir / "commercial_lots_map.svg"; svg_txt = svg_path.read_text(encoding="utf-8")
        assert svg_path.stat().st_size < 1_500_000 and _BANNED_CRS_STR not in svg_txt.upper() and svg_txt.count('class="lot-chk"') == 10 and svg_txt.count('class="portal-btn"') == 1 and "ev.shiftKey" in svg_txt and "#1E40AF" in svg_txt and not unres_re.search(svg_txt.split("<script", 1)[0])
        assert all(c in Path("config/templates/exports/playbooks_and_legal_templates.yaml").read_text(encoding="utf-8") for c in ("Charleroi", "Namur", "Valenciennes", "Charleville-Mezieres"))
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            ExpAssemblePortalKitsAndMapProcessor(self.db, config=dict(cfg_s30, **{"exp_assemble_portal_kits_and_map.svg_max_bytes": 500})).process_portal_kits_and_map(canonical_root=canonical_root, rollups_root=rollups_root, release_dir=self.tmp_path / "rel_fail", run_reports_dir=self.tmp_path / "rep_fail", root_dir=Path("."))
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
        src_sp, dst_sp = canonical_root / "pack_spine_res12/territory=be_national/part-00000.parquet", exp_run / "release_v1.0/datarade/data/public/be_national/PRO_FULL/pro_full_01_address_grid_res12.parquet"
        assert not (exp_run / "release_v1.0/data").exists() and (exp_run / "MASTER_CATALOG_AND_PRICING_MATRIX.md").is_file() and all(not (exp_run / "release_v1.0" / p).exists() for p in ("carto", "databricks", "snowflake"))
        assert dst_sp.is_file() and not dst_sp.is_symlink() and os.stat(dst_sp).st_ino == os.stat(src_sp).st_ino and dst_sp.with_suffix(".txt").is_file()
        assert not any("rollup_res8" in f["path"] for f in json.loads((exp_run / "release_v1.0/datarade/manifests/release_manifest.json").read_text(encoding="utf-8"))["files"])
        assert (exp_run / "reports/commercial_lots_map.svg").is_file() and (exp_run / "release_v1.0/manifests/release_manifest.json").is_file() and audit_pq.is_file() and pq.read_metadata(audit_pq.as_posix()).num_rows >= 5
        exp_inc = self.tmp_path / "data" / "runs" / "exports" / "EXP_20261213T160000_2026-11-18.0_benelux_border_corridor_benelux_fr_de_v1.0"
        (exp_inc / "release_v1.0").mkdir(parents=True, exist_ok=True)
        (exp_inc / "lineage_manifest.json").write_text(json.dumps(lineage), encoding="utf-8")
        ExpAssemblePortalKitsAndMapExecutor(cfg_s30, exp_inc, "exp_assemble_portal_kits_and_map", {"exp_build_canonical_packs": exp_run / s10_dir.name, "exp_build_rollups_and_gis": exp_run / s20_dir.name}).execute()
        dst_inc = exp_inc / "release_v1.0/datarade/data/public/be_national/PRO_FULL/pro_full_01_address_grid_res12.parquet"
        inc_pb = (exp_inc / "release_v1.0/datarade/docs/PUBLISH_PLAYBOOK_DATARADE.md").read_text(encoding="utf-8")
        assert not (exp_inc / "release_v1.0/data").exists() and dst_inc.is_file() and os.stat(dst_inc).st_ino == os.stat(src_sp).st_ino and "| `be_national` | `FULL_NATIONAL` | 2 | 2 |" in inc_pb and "### ML & AI Ready" in inc_pb
        with patch("os.link", side_effect=OSError(errno.EXDEV, "xdev")):
            exdev_res = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30).materialize_datarade_flat_catalog(canonical_root, rollups_root, self.tmp_path / "exdev_portal", res["portal_scopes"]["datarade"])
        exdev_p = self.tmp_path / "exdev_portal/data/public/be_national/PRO_FULL/pro_full_01_address_grid_res12.parquet"
        assert len(exdev_res["files"]) > 0 and exdev_p.is_file() and not exdev_p.is_symlink() and exdev_p.read_bytes() == src_sp.read_bytes()
