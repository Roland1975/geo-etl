# tests/reg/exports/test_REG_EXP_03_flat_catalog_and_txt_audits.py

import errno
import json
import os
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import h3
import pyarrow.parquet as pq
import pytest

from core.logic_exp_assemble_portal_kits_and_map import ExpAssemblePortalKitsAndMapProcessor
from core.mixins.exp_assemble_portal_kits_and_map import (
    DATARADE_EXPOSURE_CATEGORY_MAP,
    DATARADE_PACK_THEME_MAP,
    DATARADE_SKU_FILE_PREFIX,
    DATARADE_SKU_FLAT_PACKS,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import validate_commercial_exports_catalog
from tests.base_test import BaseGeoETLTest


class TestRegExp03FlatCatalogAndTxtAudits(BaseGeoETLTest):
    """[REG-EXP-03] [GLOBAL-ARC-10] [GLOBAL-ARC-27] [TOOL-AUDIT-00] Flat 01..06 Datarade catalog, .txt QA companions & S3 manifest."""

    def test_REG_EXP_03_flat_catalog_01_06_txt_companions_and_s3_manifest(self) -> None:
        v3 = ParquetContractValidator()
        catalog = validate_commercial_exports_catalog(root_dir=Path("."))
        cfg_s30 = dict(self.config, **{"exp_build_canonical_packs.catalog_version": "v1.0", "exp_build_canonical_packs.release_mode": "COMMERCIAL"})
        proc = ExpAssemblePortalKitsAndMapProcessor(self.db, config=cfg_s30)
        scope = proc.resolve_portal_scope("datarade", catalog)
        assert len(scope["routes"]) == 13
        assert "pack_magnets_res12_bool" not in scope["canonical_packs"] and "pack_gtfs_tt_res12_bool" not in scope["canonical_packs"]

        pts = [(50.815, 4.355, "BE", "BE-BRU", "Uccle"), (49.683, 5.817, "BE", "BE-WAL", "Arlon"), (49.660, 5.915, "LU", "LU", "Steinfort")]
        h12s = sorted(h3.str_to_int(h3.latlng_to_cell(lat, lon, 12)) for lat, lon, _, _, _ in pts)
        h9s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 9)) for h in h12s]
        h8s = [h3.str_to_int(h3.cell_to_parent(h3.int_to_str(h), 8)) for h in h12s]
        spine_rows = [
            {"h3_res12": h12s[i], "h3_res12_hex": f"'{h12s[i]:x}'", "h3_res9": h9s[i], "h3_res8": h8s[i], "lat": pts[i][0], "lon": pts[i][1], "country_iso2": f"'{pts[i][2]}'", "region_scope": f"'{pts[i][3]}'", "municipality_name": f"'{pts[i][4]}'", "street_name": "'Rue Flat'", "is_xborder_local": True, "is_xborder_rail_hub": False, "data_confidence_score": 0.92, "qa_status_code": "'OK'"}
            for i in range(len(pts))
        ]
        id_rows = [{"h3_res12": h} for h in h12s]
        poles_rows = [{"pole_id": f"'pole_{i}'", "pole_stratum_slug": "'N2_COMMERCE'", "country_iso2": "'BE'", "lat": pts[i][0], "lon": pts[i][1]} for i in range(len(pts))]
        r9_geo_rows = [
            {"h3_res9": h9s[i], "h3_res9_hex": f"'{h9s[i]:x}'", "lat": pts[i][0], "lon": pts[i][1], "country_iso2_dominant": f"'{pts[i][2]}'", "active_cells_res12_cnt": 1, "geometry": f"ST_GeomFromText('POLYGON(({pts[i][1]} {pts[i][0]},{pts[i][1]+0.01} {pts[i][0]},{pts[i][1]+0.01} {pts[i][0]+0.01},{pts[i][1]} {pts[i][0]+0.01},{pts[i][1]} {pts[i][0]}))')"}
            for i in range(len(pts))
        ]

        rel_dir = self.tmp_path / "release_v1.0"
        c_root, r_root = rel_dir / "data" / "canonical", rel_dir / "data" / "rollups"
        mono_packs = ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_mob", "pack_magnets_res12_bool", "pack_gtfs_tt_res12_bool")
        tpl_bytes: Dict[str, bytes] = {}
        for pk in (*mono_packs, "pack_gtfs_tt_res12_full"):
            rows = spine_rows if pk == "pack_spine_res12" else (poles_rows if pk == "poles_hierarchy_ref" else id_rows)
            pq_p = self.given_parquet(f"t_{pk}", v3.get_contract(pk), rows, filename=f"t_{pk}.parquet")
            tbl = pq.read_table(pq_p.as_posix())
            tbl = tbl.replace_schema_metadata({**(tbl.schema.metadata or {}), b"schema_version": b"1.0.0", b"catalog_version": b"v1.0", b"license": b"CDLA-2.0"})
            pq.write_table(tbl, pq_p.as_posix(), compression="ZSTD")
            tpl_bytes[pk] = pq_p.read_bytes()

        geo_raw_p = self.given_parquet("t_r9_geo", v3.get_contract("rollup_geo_res9"), r9_geo_rows, filename="t_r9_geo.parquet")
        geo_tbl = pq.read_table(geo_raw_p.as_posix())
        geo_meta = json.dumps({"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Polygon"]}}}).encode("utf-8")
        geo_tbl = geo_tbl.replace_schema_metadata({**(geo_tbl.schema.metadata or {}), b"geo": geo_meta, b"schema_version": b"1.0.0", b"catalog_version": b"v1.0"})
        pq.write_table(geo_tbl, geo_raw_p.as_posix(), compression="ZSTD")
        geo_bytes = geo_raw_p.read_bytes()

        for slug in scope["all_territories"]:
            for pk in mono_packs:
                d = c_root / pk / f"territory={slug}"
                d.mkdir(parents=True, exist_ok=True)
                (d / "part-00000.parquet").write_bytes(tpl_bytes[pk])
            full_d = c_root / "pack_gtfs_tt_res12_full" / f"territory={slug}"
            full_d.mkdir(parents=True, exist_ok=True)
            (full_d / "part-00000.parquet").write_bytes(tpl_bytes["pack_gtfs_tt_res12_full"])
            (full_d / "part-00001.parquet").write_bytes(tpl_bytes["pack_gtfs_tt_res12_full"])
            for sub_p, fn, raw_b in (
                (r_root / "geoparquet" / "rollup_geo_res9" / f"territory={slug}", "rollup_geo_res9.geoparquet", geo_bytes),
                (r_root / "geoparquet" / "rollup_geo_res8" / f"territory={slug}", "rollup_geo_res8.geoparquet", geo_bytes),
                (r_root / "gpkg" / f"territory={slug}", "rollup_res9.gpkg", b"GPKG9"),
                (r_root / "gpkg" / f"territory={slug}", "rollup_res8.gpkg", b"GPKG8"),
                (r_root / "csv_gz" / f"territory={slug}", "rollup_res9.csv.gz", b"CSV9"),
                (r_root / "csv_gz" / f"territory={slug}", "rollup_res8.csv.gz", b"CSV8"),
            ):
                sub_p.mkdir(parents=True, exist_ok=True)
                (sub_p / fn).write_bytes(raw_b)

        # 1) Flat 01..06 materialization parity, multi-part _part01/_part02, hardlinks & exclusions
        portal_dir = rel_dir / "datarade"
        flat_res = proc.materialize_datarade_flat_catalog(c_root, r_root, portal_dir, scope)
        delivs: List[Dict[str, Any]] = flat_res["deliverables"]
        rel_paths = {str(d["rel_path"]) for d in delivs}
        assert not (portal_dir / "data" / "canonical").exists() and not (portal_dir / "data" / "rollups").exists()
        assert not any(tok in rp for rp in rel_paths for tok in ("rollup_res8", "rollup_geo_res8", "_bool", "data/canonical/", "data/rollups/"))
        for r in scope["routes"]:
            cat = DATARADE_EXPOSURE_CATEGORY_MAP[str(r["exposure_mode"])]
            pfx, sku, t_slug = DATARADE_SKU_FILE_PREFIX[str(r["sku_id"])], str(r["sku_id"]), str(r["territory_slug"])
            base = f"data/{cat}/{t_slug}/{sku}"
            for pk in DATARADE_SKU_FLAT_PACKS[sku]:
                th = DATARADE_PACK_THEME_MAP[pk]
                if pk == "pack_gtfs_tt_res12_full":
                    assert f"{base}/{pfx}_{th}_part01.parquet" in rel_paths and f"{base}/{pfx}_{th}_part02.parquet" in rel_paths
                else:
                    assert f"{base}/{pfx}_{th}.parquet" in rel_paths
            for ext in (".geoparquet", ".gpkg", ".csv.gz"):
                assert f"{base}/{pfx}_06_neighborhood_res9{ext}" in rel_paths
        be_sp = portal_dir / "data/public/be_national/PRO_FULL/pro_full_01_address_grid_res12.parquet"
        assert not be_sp.is_symlink() and os.stat(be_sp).st_ino == os.stat(c_root / "pack_spine_res12/territory=be_national/part-00000.parquet").st_ino

        # 2) Companion .txt QA audits (1:1 for .parquet/.geoparquet, 0 for .gpkg/.csv.gz, 4 sections, WKB masked, inode cache hits)
        txt_res = proc.generate_parquet_txt_companions(portal_dir, delivs, "v1.0", "COMMERCIAL")
        comps = txt_res["companions"]
        pq_delivs = [d for d in delivs if str(d["ext"]) in (".parquet", ".geoparquet")]
        assert len(comps) == len(pq_delivs) and txt_res["cache_hits"] > 0 and txt_res["cache_misses"] > 0
        comp_targets = {str(c["target_deliverable_path"]) for c in comps}
        for deliv in delivs:
            if str(deliv["ext"]) in (".parquet", ".geoparquet"):
                assert Path(deliv["path"]).with_suffix(".txt").is_file() and str(deliv["rel_path"]) in comp_targets
            else:
                assert str(deliv["rel_path"]) not in comp_targets
        sp_txt = be_sp.with_suffix(".txt").read_text(encoding="utf-8")
        assert all(tok in sp_txt for tok in ("[1] PHYSICAL METADATA & GOVERNANCE", "[2] COLUMN HEALTH SUMMARY", "[3] INTEGRITY & COMPLIANCE CHECKS", "[4] REAL DATA SAMPLE (5 ROWS)", "ZSTD", "OGC:CRS84", "0 PII", "Null%", "Distinct", "P50", "PASS (INT32/INT64 strict)", "PASS (h3_res12: monotonic ASC)"))
        geo_txt = (portal_dir / "data/public/be_national/PRO_FULL/pro_full_06_neighborhood_res9.txt").read_text(encoding="utf-8")
        assert "GeoParquet 1.1" in geo_txt and "<WKB:" in geo_txt and "PASS (0 internal columns)" in geo_txt

        # 3) Strict segregation in s3_upload_manifest.json + artifact_role in release_manifest.json
        s3_mf_path = proc.write_datarade_s3_upload_manifest(
            portal_dir, delivs, comps, "v1.0", "COMMERCIAL", "s3://isfyou-geo-etl-commercial-eu-central-1", "eu-central-1",
        )
        s3_mf = json.loads(s3_mf_path.read_text(encoding="utf-8"))
        assert s3_mf["s3_bucket_uri"] == "s3://isfyou-geo-etl-commercial-eu-central-1" and s3_mf["s3_region"] == "eu-central-1" and s3_mf["deliverables_count"] == len(delivs) and s3_mf["qa_companions_count"] == len(comps) and s3_mf["files_count"] == len(delivs) + len(comps)
        for entry in s3_mf["files"]:
            if entry["artifact_role"] == "deliverable":
                assert entry["upload_to_client_s3"] is True and str(entry["s3_uri"]).startswith("s3://isfyou-geo-etl-commercial-eu-central-1/release_v1.0/datarade/data/")
                if entry["path"].endswith((".parquet", ".geoparquet")):
                    assert entry["companion_txt_path"] == str(Path(entry["path"]).with_suffix(".txt").as_posix())
                else:
                    assert entry["companion_txt_path"] is None
            else:
                assert entry["artifact_role"] == "qa_companion_txt" and entry["upload_to_client_s3"] is False and entry["s3_uri"] is None and entry["target_deliverable_path"] in rel_paths

        p_res = proc.write_portal_scoped_manifests_and_geojson(rel_dir, "datarade", scope, {}, {"parent_iso_run_id": "ISO_T"}, "v1.0", "COMMERCIAL", {})
        p_mf = json.loads(p_res["release_manifest"].read_text(encoding="utf-8"))
        assert p_mf["deliverable_files_count"] == len(delivs) and p_mf["qa_companion_txt_count"] == len(comps)
        roles = {f["path"]: f["artifact_role"] for f in p_mf["files"]}
        assert roles["manifests/s3_upload_manifest.json"] == "portal_kit_doc" and roles["data/public/be_national/PRO_FULL/pro_full_01_address_grid_res12.parquet"] == "deliverable" and roles["data/public/be_national/PRO_FULL/pro_full_01_address_grid_res12.txt"] == "qa_companion_txt"

        # 4) EXDEV fallback & Fail-Fast guards on unknown exposure_mode / sku_id
        with patch("os.link", side_effect=OSError(errno.EXDEV, "xdev")):
            ex_res = proc.materialize_datarade_flat_catalog(c_root, r_root, self.tmp_path / "exdev_dr", scope)
        ex_sp = self.tmp_path / "exdev_dr/data/public/be_national/PRO_FULL/pro_full_01_address_grid_res12.parquet"
        assert len(ex_res["files"]) == len(delivs) and ex_sp.is_file() and not ex_sp.is_symlink() and ex_sp.read_bytes() == tpl_bytes["pack_spine_res12"]
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc.resolve_datarade_route_flat_specs({"route_id": "bad1", "territory_slug": "be_national", "sku_id": "PRO_FULL", "exposure_mode": "UNKNOWN_MODE"})
        with pytest.raises(ValueError, match=r"\[REG-EXP-03\]"):
            proc.resolve_datarade_route_flat_specs({"route_id": "bad2", "territory_slug": "be_national", "sku_id": "UNKNOWN_SKU", "exposure_mode": "PUBLIC_LISTING"})
