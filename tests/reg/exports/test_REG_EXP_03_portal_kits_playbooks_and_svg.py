# tests/reg/exports/test_REG_EXP_03_portal_kits_playbooks_and_svg.py

import csv
import json
from pathlib import Path
import re
from typing import Any, Dict, List
import h3
import pyarrow.parquet as pq
import pytest

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import ASSET_SVG_FILENAMES, PORTAL_LISTING_FILENAMES, PORTAL_PLAYBOOK_FILENAMES
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import CARTO_TITLE_RE, FORBIDDEN_INTERNAL_COL_PATTERNS, load_commercial_territories_cfg
from core.utils.config.ssot_footprint_preflight import load_ssot_csv_rows
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from executors.exec_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapExecutor
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_STR = "EPSG" + ":4326"


class TestRegExp03PortalKitsPlaybooksAndSvg(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-11] [TOOL-AUDIT-00] Stage 30 portal kits, PUBLISH_PLAYBOOK_*.md, SQL/notebooks, legal & interactive SVG map."""

    def test_REG_EXP_03_portal_kits_playbooks_and_svg(self) -> None:
        v3 = ParquetContractValidator()
        spine_c, r9_c, r8_c = v3.get_contract("pack_spine_res12"), v3.get_contract("rollup_res9"), v3.get_contract("rollup_res8")
        pts = [
            (50.815, 4.355, "BE", "BE-BRU", "Uccle"), (49.683, 5.817, "BE", "BE-WAL", "Arlon"),
            (49.660, 5.915, "LU", "LU", "Steinfort"), (50.629, 3.057, "FR", "FR-HDF", "Lille"),
            (50.851, 5.691, "NL", "NL-LI", "Maastricht"), (50.775, 6.084, "DE", "DE-NW", "Aachen"),
        ]
        synth_rows: List[Dict[str, Any]] = []
        for lat, lon, c_iso, reg, muni in pts:
            h12 = h3.str_to_int(h3.latlng_to_cell(lat, lon, 12))
            h9 = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h12), 9))
            h8 = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h12), 8))
            synth_rows.append({
                "h3_res12": h12, "h3_res12_hex": f"'{h12:x}'", "h3_res9": h9, "h3_res8": h8,
                "lat": lat, "lon": lon, "country_iso2": f"'{c_iso}'", "region_scope": f"'{reg}'",
                "municipality_name": f"'{muni}'", "street_name": "'Rue Test'",
                "is_xborder_local": c_iso in ("BE", "LU"), "is_xborder_rail_hub": False,
                "data_confidence_score": 0.9, "qa_status_code": "'OK'",
            })

        territories = load_commercial_territories_cfg(Path("."))
        rel_dir = self.tmp_path / "release_v1.0"
        canonical_root, rollups_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        for slug in territories:
            if slug == "benelux_fr_de_corridor":
                sub = synth_rows
            elif slug == "be_national":
                sub = [r for r in synth_rows if r["country_iso2"] == "'BE'"]
            elif slug == "lu_national":
                sub = [r for r in synth_rows if r["country_iso2"] == "'LU'"]
            elif slug in ("lu_crossborder_basin", "sample_arlon_lux_border"):
                sub = [r for r in synth_rows if r["country_iso2"] in ("'BE'", "'LU'")]
            elif slug == "sample_brussels_uccle":
                sub = [synth_rows[0]]
            else:
                sub = [synth_rows[3]] if "lille" in slug else ([synth_rows[4], synth_rows[5]] if "euregio" in slug else [synth_rows[0]])

            s_dir = canonical_root / "pack_spine_res12" / f"territory={slug}"
            r9_dir = rollups_root / "parquet" / "rollup_res9" / f"territory={slug}"
            r8_dir = rollups_root / "parquet" / "rollup_res8" / f"territory={slug}"
            s_dir.mkdir(parents=True, exist_ok=True)
            r9_dir.mkdir(parents=True, exist_ok=True)
            r8_dir.mkdir(parents=True, exist_ok=True)
            (s_dir / "part-00000.parquet").write_bytes(self.given_parquet(f"sp_{slug}", spine_c, sub, filename=f"sp_{slug}.parquet").read_bytes())
            r9_rows = [{"h3_res9": r["h3_res9"], "h3_res9_hex": f"'{r['h3_res9']:x}'", "lat": r["lat"], "lon": r["lon"], "country_iso2_dominant": r["country_iso2"], "active_cells_res12_cnt": 1} for r in sub]
            r8_rows = [{"h3_res8": r["h3_res8"], "h3_res8_hex": f"'{r['h3_res8']:x}'", "lat": r["lat"], "lon": r["lon"], "country_iso2_dominant": r["country_iso2"], "active_cells_res12_cnt": 1} for r in sub]
            (r9_dir / "rollup_res9.parquet").write_bytes(self.given_parquet(f"r9_{slug}", r9_c, r9_rows, filename=f"r9_{slug}.parquet").read_bytes())
            (r8_dir / "rollup_res8.parquet").write_bytes(self.given_parquet(f"r8_{slug}", r8_c, r8_rows, filename=f"r8_{slug}.parquet").read_bytes())

        ov_div_dir = self.tmp_path / "ov_div"
        ov_div_dir.mkdir(parents=True, exist_ok=True)
        env_pq = self.given_parquet(
            "env_be", v3.get_contract("country_envelopes"),
            [{"country_iso2": "'BE'", "geometry": "ST_GeomFromText('MULTIPOLYGON(((4.2 50.7,4.6 50.7,4.6 50.9,4.2 50.9,4.2 50.7)))')"}],
            filename="country_envelopes.parquet",
        )
        (ov_div_dir / "country_envelopes.parquet").write_bytes(env_pq.read_bytes())

        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL", "exp_assemble_portal_kits_and_map.export_ascii_reports": True})
        stage_out, run_rep_dir = self.tmp_path / "stage30_out", self.tmp_path / "run_reports"
        lineage = {"parent_iso_run_id": "ISO_REF_BENELUX", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "drop_date": "2026-12-09"}
        res = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30).process_portal_kits_and_map(
            canonical_root=canonical_root, rollups_root=rollups_root, release_dir=rel_dir,
            reports_out_dir=stage_out, run_reports_dir=run_rep_dir, lineage_meta=lineage, overture_divisions_dir=ov_div_dir, root_dir=Path("."),
        )

        # 1) Non-Cartesian selective routing & counts
        sm = res["summary_metrics"]
        assert sm["active_routes_count"] == 25 and sm["active_routes_count"] != (9 * 15 * 4)
        assert (sm["playbooks_count"], sm["listings_count"], sm["legal_files_count"], sm["sql_scripts_count"], sm["notebooks_count"], sm["asset_svgs_count"]) == (4, 4, 6, 4, 2, 6)

        # 2) All 4 PUBLISH_PLAYBOOK_*.md & 4 portal listings
        for portal, pb_fname in PORTAL_PLAYBOOK_FILENAMES.items():
            pb_txt = (rel_dir / "docs" / pb_fname).read_text(encoding="utf-8")
            assert "Image #1 (Hero Cover)" in pb_txt and "assets/05_territory_coverage_map.png" in pb_txt and "Image #6" in pb_txt
            assert "s3://geo-etl-commercial-eu-west-1" in pb_txt and "cloudflare r2" not in pb_txt.lower() and _BANNED_CRS_STR not in pb_txt.upper()
            assert (rel_dir / "docs" / PORTAL_LISTING_FILENAMES[portal]).is_file()
        sf_pb = (rel_dir / "docs" / "PUBLISH_PLAYBOOK_SNOWFLAKE.md").read_text(encoding="utf-8")
        assert "allow_mcd_eu=false" in sf_pb and "0 External Tables" in sf_pb
        dr_pb = (rel_dir / "docs" / "PUBLISH_PLAYBOOK_DATARADE.md").read_text(encoding="utf-8")
        assert dr_pb.count("(`PUBLIC_LISTING`") == 3 and dr_pb.count("(`PRIVATE_OFFER`") == 6 and "Starts at EUR " in dr_pb
        dbx_pb = (rel_dir / "docs" / "PUBLISH_PLAYBOOK_DATABRICKS.md").read_text(encoding="utf-8")
        assert "(`B1_SPINE`" not in dbx_pb and "(`B2_LOCAL`" not in dbx_pb and "delta_res12" in dbx_pb
        carto_pb = (rel_dir / "docs" / "PUBLISH_PLAYBOOK_CARTO.md").read_text(encoding="utf-8")
        carto_titles = re.findall(r"\*\*Title \(copy-paste\)\*\*: `([^`]+)`", carto_pb)
        assert "[Theme] - [Zone] (H3 Resolution X)" in carto_pb and len(carto_titles) == 4 and all(CARTO_TITLE_RE.match(t) for t in carto_titles)

        # 3) DATA_DICTIONARY, CHANGELOG, 6 legal/ (13 GTFS ops), SQL, Notebooks, Manifests & 6 SVGs
        with (rel_dir / "docs" / "DATA_DICTIONARY.csv").open("r", encoding="utf-8", newline="") as fh:
            dict_rows = list(csv.DictReader(fh))
        assert len(dict_rows) >= 199 and all(not any(p.search(dr["col_name"]) for p in FORBIDDEN_INTERNAL_COL_PATTERNS) for dr in dict_rows)
        assert (rel_dir / "docs" / "CHANGELOG.md").is_file()
        attr_txt = (rel_dir / "legal" / "ATTRIBUTION_AND_LICENSES.txt").read_text(encoding="utf-8")
        gtfs_ops = [r["operator_name"] for r in load_ssot_csv_rows(Path("config/csv"))["gtfs_sources_cfg.csv"] if r["enabled"].strip().lower() == "true"]
        assert len(gtfs_ops) == 13 and all(op in attr_txt for op in gtfs_ops)
        assert "0 PII" in (rel_dir / "legal" / "PRIVACY_GDPR_STATEMENT.md").read_text(encoding="utf-8")

        sf_use = (rel_dir / "sql" / "snowflake_usage_examples.sql").read_text(encoding="utf-8")
        assert "H3_LATLNG_TO_CELL(" in sf_use and "H3_LATLNG_TO_CELL_STRING(" in sf_use and "qa_status_code" in sf_use
        carto_sql = (rel_dir / "sql" / "carto_workflows_join.sql").read_text(encoding="utf-8")
        assert "CARTODB.H3_FROMGEOGPOINT(ST_GEOGPOINT(lon, lat), 12)" in carto_sql and "qa_status_code" in carto_sql
        for nb_name in ("quickstart_databricks.ipynb", "executive_demo.ipynb"):
            nb_doc = json.loads((rel_dir / "notebooks" / nb_name).read_text(encoding="utf-8"))
            assert nb_doc["nbformat"] == 4 and len(nb_doc["cells"]) >= 2

        ds_cfg = json.loads((rel_dir / "manifests" / "delta_sharing_config.json").read_text(encoding="utf-8"))
        assert ds_cfg["storage_provider"] == "aws_s3" and "r2" not in json.dumps(ds_cfg).lower()
        assert all(t["sku_id"] not in ("B1_SPINE", "B2_LOCAL") for t in ds_cfg["shares"][0]["schemas"][0]["tables"])
        gj_raw = (rel_dir / "manifests" / "territory_boundaries.geojson").read_text(encoding="utf-8")
        assert _BANNED_CRS_STR not in gj_raw.upper() and json.loads(gj_raw)["crs_name"] == "OGC:CRS84" and len(json.loads(gj_raw)["features"]) == 9
        rel_mf = json.loads((rel_dir / "manifests" / "release_manifest.json").read_text(encoding="utf-8"))
        assert rel_mf["files_count"] >= 25 and any("num_rows" in f for f in rel_mf["files"])
        assert all((rel_dir / "assets" / s).is_file() for s in ASSET_SVG_FILENAMES)
        static_map = (rel_dir / "assets" / "05_territory_coverage_map.svg").read_text(encoding="utf-8")
        assert "<script" not in static_map and 'viewBox="0 0 1600 900"' in static_map

        # 4) Interactive SVG map + Fail-Fast svg_max_bytes guard
        svg_path = run_rep_dir / "commercial_lots_map.svg"
        svg_txt = svg_path.read_text(encoding="utf-8")
        assert svg_path.stat().st_size < 1_500_000 and _BANNED_CRS_STR not in svg_txt.upper()
        assert svg_txt.count('class="lot-chk"') == 9 and svg_txt.count('class="portal-btn"') == 4
        assert all(f'data-portal="{p}"' in svg_txt for p in ("datarade", "snowflake", "databricks", "carto"))
        assert "toggleLot" in svg_txt and "applyPortalPreset" in svg_txt and "overlap-hatch" in svg_txt and 'id="lots-data"' in svg_txt
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            ExpAssemblePortalKitsAndMapProcessor(self.db, config=dict(cfg_s30, **{"exp_assemble_portal_kits_and_map.svg_max_bytes": 500})).process_portal_kits_and_map(
                canonical_root=canonical_root, rollups_root=rollups_root, release_dir=self.tmp_path / "rel_fail", run_reports_dir=self.tmp_path / "rep_fail", root_dir=Path("."),
            )

        # 5) E2E ExpAssemblePortalKitsAndMapExecutor + Parquet-First audit
        exp_run = self.tmp_path / "data" / "runs" / "exports" / "EXP_20261213T140000_2026-11-18.0_brussels_v1.0"
        s10_dir = exp_run / get_stage_dir_name(self.config, "exp_build_canonical_packs", dag_name="exports")
        s20_dir = exp_run / get_stage_dir_name(self.config, "exp_build_rollups_and_gis", dag_name="exports")
        s10_dir.mkdir(parents=True, exist_ok=True)
        s20_dir.mkdir(parents=True, exist_ok=True)
        (exp_run / "release_v1.0" / "data").mkdir(parents=True, exist_ok=True)
        (exp_run / "release_v1.0" / "data" / "canonical").symlink_to(canonical_root)
        (exp_run / "release_v1.0" / "data" / "rollups").symlink_to(rollups_root)
        (exp_run / "lineage_manifest.json").write_text(json.dumps(lineage), encoding="utf-8")

        ExpAssemblePortalKitsAndMapExecutor(cfg_s30, exp_run, "exp_assemble_portal_kits_and_map", {"exp_build_canonical_packs": s10_dir, "exp_build_rollups_and_gis": s20_dir}).execute()
        s30_dir = exp_run / get_stage_dir_name(self.config, "exp_assemble_portal_kits_and_map", dag_name="exports")
        audit_pq = s30_dir / "reports" / "audit_exp_portal_kits_and_map.parquet"
        assert (exp_run / "reports" / "commercial_lots_map.svg").is_file() and (exp_run / "release_v1.0" / "manifests" / "release_manifest.json").is_file()
        assert audit_pq.is_file() and pq.read_metadata(audit_pq.as_posix()).num_rows >= 5 and (s30_dir / "reports" / "01_report_exp_portal_kits_and_map.txt").is_file()
