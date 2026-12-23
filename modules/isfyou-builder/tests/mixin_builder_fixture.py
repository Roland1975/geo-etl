# tests/mixin_builder_fixture.py

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Tuple

_RELEASE_ID = "v1.03.01"
_BUILD_ID = "b775-lot327.2"
_CANONICAL_COMMON_FILES: Tuple[str, ...] = (
    "catalog/commercial_columns_cfg.csv",
    "catalog/commercial_portal_routing_cfg.csv",
    "catalog/commercial_territories_cfg.csv",
    "catalog/gtfs_sources_cfg.csv",
    "exports_meta/DATA_DICTIONARY.csv",
    "exports_meta/MASTER_CATALOG_AND_PRICING_MATRIX.md",
    "exports_meta/PORTAL_OFFERS_AND_PRICING_MATRIX.md",
    "exports_meta/PUBLISH_PLAYBOOK_DATARADE.md",
    "exports_meta/release_manifest.json",
    "exports_meta/s3_upload_manifest.json",
    "exports_meta/territory_boundaries.geojson",
    "legal/ATTRIBUTION_AND_LICENSES.txt",
    "legal/DIRECT_B2B_EULA_TEMPLATE.md",
    "legal/PRIVACY_GDPR_STATEMENT.md",
)


class BuilderFixtureMixin:
    """[BUILDER-ARCH-01] [BUILDER-BUILD-03] Hermetic fixture factory for isfyou-builder unit tests."""

    @staticmethod
    def seal_common_bundle(ws: Path, gtfs_count: int = 13, ssot_sha: str = "") -> str:
        """Computes canonical file digests and seals common_manifest.json and release.json."""
        common_dir = ws / f"data/common/{_RELEASE_ID}_{_BUILD_ID}"
        pin_path = ws / f"data/pins/{_RELEASE_ID}/release.json"
        pin_doc = json.loads(pin_path.read_text(encoding="utf-8"))
        active_ssot_sha = ssot_sha or str(pin_doc["ssot_bundle_sha256"])

        files_entries: List[Dict[str, Any]] = []
        total_bytes = 0
        for rel in sorted(_CANONICAL_COMMON_FILES):
            fpath = common_dir / rel
            raw = fpath.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            files_entries.append({"path": rel, "sha256": sha, "size_bytes": len(raw)})
            total_bytes += len(raw)

        agg_payload = "\n".join(f"{e['path']}:{e['sha256']}" for e in files_entries)
        bundle_sha = hashlib.sha256(agg_payload.encode("utf-8")).hexdigest()

        common_manifest: Dict[str, Any] = {
            "schema_version": "common_release_v1",
            "release_id": _RELEASE_ID,
            "build_id": _BUILD_ID,
            "bundle_sha256": bundle_sha,
            "crs": "OGC:CRS84",
            "file_count": len(files_entries),
            "total_bytes": total_bytes,
            "files": files_entries,
            "catalog_summary": {"gtfs_operators_count": gtfs_count},
            "certification": {
                "baseline_toi": "benelux_fr_de",
                "exit_code": 0,
                "global_status": "PASS",
                "release_mode": "CERTIFIED_COMMERCIAL",
                "spec_id": "REG-EXP-04",
                "status": "PASS",
            },
            "pins_ref": {
                "pin_dir_rel": f"pins/{_RELEASE_ID}",
                "release_id": _RELEASE_ID,
                "release_manifest_rel": f"pins/{_RELEASE_ID}/release.json",
            },
            "ssot_ref": {
                "build_id": _BUILD_ID,
                "bundle_sha256": active_ssot_sha,
                "file_count": 1,
                "snapshot_rel": f"ssot/{_BUILD_ID}",
                "status": "published",
            },
        }
        for add_key in ("origin_dag", "change_reason", "promotion_mode"):
            if add_key in pin_doc:
                common_manifest[add_key] = pin_doc[add_key]
        (common_dir / "common_manifest.json").write_text(
            json.dumps(common_manifest, indent=2, sort_keys=True), encoding="utf-8"
        )
        pin_doc["common_bundle_sha256"] = bundle_sha
        pin_doc["ssot_bundle_sha256"] = active_ssot_sha
        pin_path.write_text(json.dumps(pin_doc, indent=2, sort_keys=True), encoding="utf-8")
        return bundle_sha

    @staticmethod
    def create_hermetic_workspace(tmp_path: Path, with_ssot: bool = True) -> Path:
        """Builds an isolated workspace under tmp_path with the sealed (v1.03.01, b775-lot327.2) triangle."""
        repo_root = Path(__file__).resolve().parent.parent
        ws = tmp_path / "ws_builder"
        ws.mkdir(parents=True, exist_ok=True)

        for rel in ("config/ini/portal_build.ini", "config/site_public_catalog.yaml"):
            src = repo_root / rel
            dst = ws / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        for rel_dir in ("config/static", "config/templates"):
            shutil.copytree(repo_root / rel_dir, ws / rel_dir)

        logo_dst = ws / "config/static/img/logo.jpeg"
        if not logo_dst.is_file():
            logo_dst.parent.mkdir(parents=True, exist_ok=True)
            logo_dst.write_bytes(b"\xff\xd8\xff\xe0MOCKJPEG")

        pin_dir = ws / f"data/pins/{_RELEASE_ID}"
        datarade = pin_dir / f"exports/release_{_RELEASE_ID}/datarade"
        for sub in ("manifests", "legal", "assets", "docs/portal/assets"):
            (datarade / sub).mkdir(parents=True, exist_ok=True)

        features: List[Dict[str, Any]] = []
        territories: List[Tuple[str, str, int, int, float]] = [
            ("benelux_fr_de_corridor", "Benelux & Border Regions", 14968592, 476200, 3200.5),
            ("be_national", "Belgium National", 6650000, 210000, 1450.2),
            ("lu_crossborder_basin", "Luxembourg & Greater Region", 1550000, 52000, 410.8),
            ("sample_brussels_uccle", "Brussels Uccle & Ixelles", 25000, 820, 14.5),
            ("sample_arlon_lux_border", "Arlon & Luxembourg Border", 48000, 1420, 22.1),
        ]
        for slug, name, r12, r9, mb in territories:
            features.append({
                "type": "Feature",
                "properties": {
                    "territory_slug": slug, "display_name": name, "res12_cells": r12,
                    "res9_cells": r9, "res6_tiles": 42, "total_zstd_mb": mb,
                    "bounds_caveat_note": "OGC:CRS84 boundary notice.",
                },
                "geometry": None,
            })
        gj_text = json.dumps({"type": "FeatureCollection", "crs_name": "OGC:CRS84", "features": features})
        rm_text = json.dumps({"catalog_version": _RELEASE_ID, "drop_date": "2026-12-23", "crs": "OGC:CRS84"})
        (datarade / "manifests/territory_boundaries.geojson").write_text(gj_text, encoding="utf-8")
        (datarade / "manifests/release_manifest.json").write_text(rm_text, encoding="utf-8")

        legal_docs = {
            "ATTRIBUTION_AND_LICENSES.txt": "Overture CDLA-2.0 | OSM ODbL-1.0 | GTFS\n",
            "DIRECT_B2B_EULA_TEMPLATE.md": "# Direct B2B EULA\nPre-signed AWS S3 (s3://isfyou-geo-etl-commercial-eu-central-1, eu-central-1). Internal analytics allowed.\n",
            "PRIVACY_GDPR_STATEMENT.md": "# Privacy\n0 PII. GDPR-safe.\n",
        }
        for fname, txt in legal_docs.items():
            (datarade / "legal" / fname).write_text(txt, encoding="utf-8")

        svg_stub = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900"></svg>\n'
        for svg_name in (
            "01_layers_res12.svg", "06_build_vs_buy.svg", "05_map_benelux_fr_de_corridor.svg",
            "05_map_be_national.svg", "05_map_lu_crossborder_basin.svg",
            "05_map_samples.svg", "05_map_scheldt_brabant_crossborder.svg",
        ):
            (datarade / "assets" / svg_name).write_text(svg_stub, encoding="utf-8")
        (datarade / "assets/01_layers_res12.png").write_bytes(b"\x89PNG\r\n\x1a\nMOCKPNG")
        (datarade / "docs/portal/style.css").write_text("body{background:#0B1120;color:#F8FAFC;}\n", encoding="utf-8")
        (datarade / "docs/portal/interactive_map.js").write_text("(function(){'use strict';})();\n", encoding="utf-8")
        (datarade / "docs/portal/assets/dr_be_v1_proptech_m1.png").write_bytes(b"\x89PNG\r\n\x1a\nPRIVPNG")

        mini_portals: Tuple[Tuple[str, str, str, str, str, str], ...] = (
            ("sample_brussels_uccle", "free_sample", "FREE_SAMPLE", "dr_sample_brussels_free", "sample_01_address_grid_res12", ""),
            ("sample_arlon_lux_border", "free_sample", "FREE_SAMPLE", "dr_sample_arlon_lux_border", "sample_01_address_grid_res12", ""),
            ("benelux_fr_de_corridor", "public", "PRO_FULL", "dr_corridor_public", "pro_full_04_urban_poles_ref", "sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html#sql-sample_m6"),
            ("be_national", "public", "PRO_FULL", "dr_be_public", "pro_full_04_urban_poles_ref", "sample_brussels_uccle/free_sample/FREE_SAMPLE/index.html#sql-sample_m6"),
            ("lu_crossborder_basin", "public", "PRO_FULL", "dr_lu_cb_public", "pro_full_04_urban_poles_ref", "sample_arlon_lux_border/free_sample/FREE_SAMPLE/index.html#sql-sample_m6"),
        )
        for t_slug, kind, sku, route_id, tbl, cross_ref in mini_portals:
            p_dir = datarade / "docs/portal" / t_slug / kind / sku
            p_dir.mkdir(parents=True, exist_ok=True)
            d_dir = datarade / "data" / kind / t_slug / sku
            d_dir.mkdir(parents=True, exist_ok=True)
            (d_dir / f"{tbl}.txt").write_text("QA AUDIT PASS (OGC:CRS84)\n", encoding="utf-8")
            (d_dir / f"{tbl}.parquet").write_bytes(b"PAR1MOCK")
            for suffix in ("m1", "m1_alt"):
                (datarade / "docs/portal/assets" / f"{route_id}_{suffix}.svg").write_text(
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 560"></svg>\n', encoding="utf-8"
                )
            (datarade / "docs/portal/assets" / f"{route_id}_m1.png").write_bytes(b"\x89PNG\r\n\x1a\nMOCKPNG")
            crumb = '<nav class="breadcrumb" aria-label="Breadcrumb"><a href="../../../index.html">Catalog</a>/<a href="../../index.html">Territory</a>/<a href="../index.html">Section</a></nav>'
            qa_href = f"../../../../../data/{kind}/{t_slug}/{sku}/{tbl}.txt"
            cross_html = f'<a class="tbl-link" href="../../../{cross_ref}">M6</a>' if cross_ref else ""
            (p_dir / "index.html").write_text(
                f'<!DOCTYPE html><html lang="en"><head><link rel="stylesheet" href="../../../style.css"></head><body>'
                f'{crumb}<a href="../../../../../legal/DIRECT_B2B_EULA_TEMPLATE.md">EULA</a>'
                f'<a href="{tbl}.html">Table</a><a href="{qa_href}">QA</a>'
                f'<a href="../../../index.html">Root</a><a href="../../index.html">Catalog</a><a href="../index.html">Parent</a>'
                f'<img src="../../../assets/{route_id}_m1.svg" alt="M1"><img src="../../../assets/{route_id}_m1_alt.svg" alt="M1Alt">'
                f'<script src="../../../interactive_map.js" defer></script></body></html>\n',
                encoding="utf-8",
            )
            (p_dir / f"{tbl}.html").write_text(
                f'<!DOCTYPE html><html lang="en"><head><link rel="stylesheet" href="../../../style.css"></head><body>'
                f'{crumb}<a href="{qa_href}">QA</a>{cross_html}<a href="index.html">Back</a></body></html>\n',
                encoding="utf-8",
            )

        common_dir = ws / f"data/common/{_RELEASE_ID}_{_BUILD_ID}"
        for sub in ("catalog", "exports_meta", "legal"):
            (common_dir / sub).mkdir(parents=True, exist_ok=True)

        routing_csv = "\n".join([
            "# commercial_portal_routing_cfg.csv",
            "route_id,territory_slug,sku_id,target_portal,exposure_mode,portal_title_template,portal_pricing_hint,sample_territory_slug,enabled",
            "dr_corridor_public,benelux_fr_de_corridor,PRO_FULL,datarade,PUBLIC_LISTING,Benelux & Border Regions (H3),Starts at EUR 19500 / yr,sample_arlon_lux_border,true",
            "dr_be_public,be_national,PRO_FULL,datarade,PUBLIC_LISTING,Belgium National (H3),Starts at EUR 13900 / yr,sample_brussels_uccle,true",
            "dr_lu_cb_public,lu_crossborder_basin,PRO_FULL,datarade,PUBLIC_LISTING,Luxembourg & Greater Region (H3),Starts at EUR 9900 / yr,sample_arlon_lux_border,true",
            "dr_be_v1_proptech,be_national,V1_PROPTECH_RESIDENTIAL,datarade,PRIVATE_OFFER,Belgium PropTech,On request,sample_brussels_uccle,true",
            "dr_sample_brussels_free,sample_brussels_uccle,FREE_SAMPLE,datarade,FREE_SAMPLE,Free Sample Brussels,EUR 0 / yr,sample_brussels_uccle,true",
            "dr_sample_arlon_lux_border,sample_arlon_lux_border,FREE_SAMPLE,datarade,FREE_SAMPLE,Free Sample Arlon-Lux,EUR 0 / yr,sample_arlon_lux_border,true",
            "sf_corridor_pro_full,benelux_fr_de_corridor,PRO_FULL,snowflake,PUBLIC_LISTING,Snowflake Corridor,On request,sample_arlon_lux_border,false",
        ]) + "\n"
        gtfs_ops = [
            "STIB", "TEC", "De Lijn", "SNCB", "Mobiliteit_LU", "SNCF_OpenData",
            "Grand_Est", "Ilevia", "DKBUS", "STIBUS", "Transvilles", "OVapi_NL", "DELFI_DE",
        ]
        gtfs_csv = "\n".join(["# gtfs_sources_cfg.csv", "operator_name,country_iso2,enabled"] + [f"{op},BE,true" for op in gtfs_ops]) + "\n"
        common_gj = json.dumps({
            "type": "FeatureCollection", "crs_name": "OGC:CRS84",
            "features": [*features, {"type": "Feature", "properties": {"territory_slug": "scheldt_brabant_crossborder", "display_name": "Scheldt Brabant"}, "geometry": None}],
        })
        common_payloads: Dict[str, str] = {
            "catalog/commercial_columns_cfg.csv": "column_name,dtype\nh3_res12,INT64\n",
            "catalog/commercial_portal_routing_cfg.csv": routing_csv,
            "catalog/commercial_territories_cfg.csv": "territory_slug,enabled\nbenelux_fr_de_corridor,true\n",
            "catalog/gtfs_sources_cfg.csv": gtfs_csv,
            "exports_meta/DATA_DICTIONARY.csv": "col_name,block_id,pack_sku,tier_min,public_dtype,rollup_agg_rule,license_tag,qa_policy,unit,description,verticals_pipe\nh3_res12,B01,PRO_FULL,PRO_FULL,BIGINT,NONE,PUBLIC,STRICT,id,H3 cell,V1_PROPTECH_RESIDENTIAL\n",
            "exports_meta/MASTER_CATALOG_AND_PRICING_MATRIX.md": "# Master Catalog\n",
            "exports_meta/PORTAL_OFFERS_AND_PRICING_MATRIX.md": "# Portal Offers\n",
            "exports_meta/PUBLISH_PLAYBOOK_DATARADE.md": "# Datarade Playbook\n",
            "exports_meta/release_manifest.json": rm_text,
            "exports_meta/s3_upload_manifest.json": json.dumps({"release_id": _RELEASE_ID, "files": []}),
            "exports_meta/territory_boundaries.geojson": common_gj,
            "legal/ATTRIBUTION_AND_LICENSES.txt": legal_docs["ATTRIBUTION_AND_LICENSES.txt"],
            "legal/DIRECT_B2B_EULA_TEMPLATE.md": legal_docs["DIRECT_B2B_EULA_TEMPLATE.md"],
            "legal/PRIVACY_GDPR_STATEMENT.md": legal_docs["PRIVACY_GDPR_STATEMENT.md"],
        }
        for rel, content in common_payloads.items():
            (common_dir / rel).write_text(content, encoding="utf-8")

        ssot_sha = hashlib.sha256(f"AGENTS.md:{_BUILD_ID}".encode("utf-8")).hexdigest()
        pin_doc: Dict[str, Any] = {
            "schema_version": "release_pin_v1",
            "release_id": _RELEASE_ID,
            "status": "RELEASE",
            "ssot_build_id": _BUILD_ID,
            "origin_dag": "exports",
            "promotion_mode": "PATCH_EXPORTS",
            "change_reason": "Fix SVG basemap topo-parks and topo-roads resolution on OVERTURE Time Capsule",
            "common_export_rel": f"common/{_RELEASE_ID}_{_BUILD_ID}",
            "common_bundle_sha256": "",
            "ssot_snapshot_rel": f"ssot/{_BUILD_ID}",
            "ssot_bundle_sha256": ssot_sha,
            "exports": {"symlink": "exports", "target_rel": f"runs/exports/EXP_{_RELEASE_ID}"},
        }
        (pin_dir / "release.json").write_text(json.dumps(pin_doc, indent=2, sort_keys=True), encoding="utf-8")
        BuilderFixtureMixin.seal_common_bundle(ws, gtfs_count=len(gtfs_ops), ssot_sha=ssot_sha)

        if with_ssot:
            ssot_dir = ws / f"data/ssot/{_BUILD_ID}"
            ssot_dir.mkdir(parents=True, exist_ok=True)
            (ssot_dir / "ssot_manifest.json").write_text(
                json.dumps({"build_id": _BUILD_ID, "bundle_sha256": ssot_sha, "file_count": 1, "scope": "portable"}),
                encoding="utf-8",
            )

        site_out = tmp_path / "isfyou_site_out"
        (site_out / ".git").mkdir(parents=True, exist_ok=True)
        (site_out / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        return ws
