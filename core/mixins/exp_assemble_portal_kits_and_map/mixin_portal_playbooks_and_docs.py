# core/mixins/exp_assemble_portal_kits_and_map/mixin_portal_playbooks_and_docs.py

import csv
import hashlib
import io
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.config.exports_catalog_loader import DATABRICKS_FORBIDDEN_RAW_SKUS
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)

PORTAL_PLAYBOOK_FILENAMES: Dict[str, str] = {"snowflake": "PUBLISH_PLAYBOOK_SNOWFLAKE.md", "datarade": "PUBLISH_PLAYBOOK_DATARADE.md", "databricks": "PUBLISH_PLAYBOOK_DATABRICKS.md", "carto": "PUBLISH_PLAYBOOK_CARTO.md"}
PORTAL_LISTING_FILENAMES: Dict[str, str] = {"snowflake": "LISTING_SNOWFLAKE.md", "datarade": "LISTING_DATARADE.md", "databricks": "README_DATABRICKS.md", "carto": "LISTING_CARTO.md"}
COVERAGE_DISPLAY_LABELS: Dict[str, str] = {"BORDER_CORRIDOR": "Regional Cross-Border"}
_QA_MISSING_ADMIN_RE = re.compile(r";\s*[^;]*QA_MISSING_ADMIN[^;]*")
_DATABRICKS_SKU_PACK_MAP: Dict[str, Tuple[str, ...]] = {
    "B5_GTFS_PEAK_TT": ("pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full"),
    "B4_N1_N2_N3": ("pack_poles_hierarchy_res12", "poles_hierarchy_ref"),
    "V3_MOBILITY_GTFS": ("pack_gtfs_tt_res12_mob",),
    "V6_CROSSBORDER_BENELUX": ("pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_mob"),
    "PRO_FULL": ("pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_full"),
}


class PortalPlaybooksAndDocsMixin:
    """[REG-EXP-03] [TOOL-AUDIT-00] Renders 4 sealed portal playbooks, listings, scoped DATA_DICTIONARY.csv, legal docs and manifests."""

    config: Dict[str, Any]

    def build_data_dictionary_and_changelog(
        self: Any, release_dir: Path, portal_scopes: Mapping[str, Mapping[str, Any]], columns_cfg: Mapping[str, Mapping[str, Any]],
        lineage_meta: Mapping[str, Any], templates: Mapping[str, Any], catalog_version: str, release_mode: str,
        s3_bucket_uri: str, s3_region: str, gtfs_rows: Sequence[Mapping[str, Any]],
    ) -> Tuple[Dict[str, Path], Dict[str, Path]]:
        """1. Generates scoped {portal}/docs/DATA_DICTIONARY.csv (0 internal cols) and {portal}/docs/CHANGELOG.md atomically."""
        gtfs_cnt = sum(1 for r in gtfs_rows if str(r["enabled"]).strip().lower() == "true")
        dict_paths, changelog_paths = {}, {}
        hdr = ["col_name", "block_id", "pack_sku", "tier_min", "verticals_pipe", "public_dtype", "rollup_agg_rule", "license_tag", "qa_policy", "unit", "description"]
        lin = {k: (str(lineage_meta[k]) if k in lineage_meta else "UNKNOWN") for k in ("parent_iso_run_id", "overture_release", "overture_dataset", "drop_date")}
        for portal, scope in portal_scopes.items():
            docs_dir = Path(release_dir) / portal / "docs"
            docs_dir.mkdir(parents=True, exist_ok=True)
            dict_path, changelog_path = docs_dir / "DATA_DICTIONARY.csv", docs_dir / "CHANGELOG.md"
            buf = io.StringIO()
            writer = csv.writer(buf, lineterminator="\n")
            writer.writerow(hdr)
            writer.writerows(self.filter_columns_for_portal(columns_cfg, scope))
            tmp_dict = dict_path.with_suffix(f".tmp.{os.getpid()}.csv")
            tmp_dict.write_text(buf.getvalue(), encoding="utf-8")
            os.replace(tmp_dict, dict_path)
            dict_paths[portal] = dict_path
            pb_spec = templates["playbooks"][portal]
            cl_txt = str(templates["listings"]["changelog_header"]).format(
                portal_label=str(pb_spec["portal_label"]), portal_slug=portal,
                playbook_filename=PORTAL_PLAYBOOK_FILENAMES[portal], listing_filename=PORTAL_LISTING_FILENAMES[portal],
                eula_template=str(scope["eula_templates"][0]), routed_territories_csv=", ".join(scope["routed_territories"]),
                required_formats_csv=", ".join(scope["formats"]), catalog_version=catalog_version, release_mode=release_mode,
                gtfs_count=gtfs_cnt, s3_bucket_uri=s3_bucket_uri, s3_region=s3_region, **lin,
            )
            tmp_cl = changelog_path.with_suffix(f".tmp.{os.getpid()}.md")
            tmp_cl.write_text(cl_txt, encoding="utf-8")
            os.replace(tmp_cl, changelog_path)
            changelog_paths[portal] = changelog_path
        return dict_paths, changelog_paths

    def render_portal_playbooks_and_listings(
        self: Any, release_dir: Path, catalog: Mapping[str, Any], territory_metrics: Mapping[str, Mapping[str, Any]],
        templates: Mapping[str, Any], catalog_version: str, s3_bucket_uri: str, s3_region: str, gtfs_count: int,
    ) -> Dict[str, Any]:
        """2. Declaratively routes catalog['routes'] to generate {portal}/docs/PUBLISH_PLAYBOOK_*.md and {portal}/docs/{listing}."""
        territories = catalog["territories"]
        active_routes = [r for r in catalog["routes"].values() if bool(r["enabled"])]
        routes_by_portal: Dict[str, List[Mapping[str, Any]]] = {p: [] for p in PORTAL_PLAYBOOK_FILENAMES}
        for route in active_routes:
            routes_by_portal[str(route["target_portal"])].append(route)
        common, img_seq = templates["common_blocks"], templates["image_upload_sequence"]
        by_route_id, by_sku, intro_by_route_id = templates["route_subtitles_by_route_id"], templates["route_subtitles_by_sku"], templates["route_intro_descriptions_by_route_id"]
        corr: Mapping[str, Any] = territory_metrics["benelux_fr_de_corridor"] if "benelux_fr_de_corridor" in territory_metrics else {"res12_cells": 0, "res9_cells": 0, "country_counts": {}}
        r12_n, r9_n = int(corr["res12_cells"]), int(corr["res9_cells"])
        r12_s, r9_s = (f"{n / 1e6:.2f}M" if n >= 1_000_000 else (f"{n / 1e3:.1f}K" if n >= 1_000 else str(n)) for n in (r12_n, r9_n))
        cc_cnt = sum(1 for k, v in (corr["country_counts"] if "country_counts" in corr else {}).items() if k != "UNKNOWN" and int(v) > 0) or 5
        basins_cnt = sum(1 for t in territories.values() if bool(t["enabled"]) and str(t["category"]) == "CROSSBORDER_BASIN")
        dyn_ctx: Dict[str, Any] = {"res12_cells": f"{r12_n:,}", "res12_cells_short": r12_s, "res9_hexes": f"{r9_n:,}", "res9_hexes_short": r9_s, "gtfs_count": int(gtfs_count), "countries_count": cc_cnt, "territories_count": int(catalog["territories_count"]), "basins_count": basins_cnt, "catalog_version": catalog_version, "s3_bucket_uri": s3_bucket_uri, "s3_region": s3_region}
        playbook_paths, listing_paths = {}, {}
        for portal, pb_name in PORTAL_PLAYBOOK_FILENAMES.items():
            p_routes = routes_by_portal[portal]
            if not p_routes:
                continue
            docs_dir = Path(release_dir) / portal / "docs"
            docs_dir.mkdir(parents=True, exist_ok=True)
            pb_spec = templates["playbooks"][portal]
            routed_slugs = list(dict.fromkeys(str(r["territory_slug"]) for r in p_routes))
            portal_terr_cnt = len(list(dict.fromkeys([*routed_slugs, *(str(r["sample_territory_slug"]) for r in p_routes)])))
            p_ctx = {**dyn_ctx, "portal_label": str(pb_spec["portal_label"]), "portal_territories_count": portal_terr_cnt}
            subtitle = str(pb_spec["subtitle"]).format(**p_ctx).strip()
            if len(subtitle) > 160:
                raise ValueError(f"[REG-EXP-03] Portal '{portal}' subtitle exceeds 160 chars ({len(subtitle)}).")
            cov_lines = ["| Territory | Coverage | H3 Res 12 | H3 Res 9 | H3 Res 8 | H3 Res 6 | ZSTD MB | Countries | Boundary Caveat |", "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- | :--- |"]
            for slug in routed_slugs:
                t_info, m_info, raw_cov = territories[slug], territory_metrics[slug], str(territories[slug]["coverage_completeness"])
                c_str = ", ".join(f"{k}:{v}" for k, v in sorted(m_info["country_counts"].items()) if str(k).upper() != "UNKNOWN") or "NONE"
                cov_lines.append(f"| `{slug}` | {COVERAGE_DISPLAY_LABELS[raw_cov] if raw_cov in COVERAGE_DISPLAY_LABELS else '`' + raw_cov + '`'} | {m_info['res12_cells']:,} | {m_info['res9_cells']:,} | {m_info['res8_cells']:,} | {m_info['res6_tiles']:,} | {m_info['total_zstd_mb']:.2f} | {c_str} | {_QA_MISSING_ADMIN_RE.sub('', str(t_info['bounds_caveat_note'])).strip()} |")
            cov_table = "\n".join(cov_lines)
            roi_txt, ml_txt, border_txt, gdpr_txt = str(common["roi_pitch_build_vs_buy"]).format(**p_ctx), str(common["ml_ai_ready_summary"]).format(**p_ctx), str(common["border_honesty_notice"]).format(**p_ctx), str(common["gdpr_summary"]).format(**p_ctx)
            funnel_txt = str(pb_spec["publication_funnel_strategy"]).format(**p_ctx).strip()
            pb_lines: List[str] = [
                f"# Operator Publish Playbook — {pb_spec['portal_label']} ({catalog_version})", "",
                f"- **Target Portal**: `{portal}` | **Active Selective Routes**: `{len(p_routes)}` | **Scoped Territories**: `{portal_terr_cnt}` (non-Cartesian, `commercial_portal_routing_cfg.csv`)" + (" | **HTML Portal**: `docs/portal/index.html` | **Business Use Cases & SQL**: `docs/BUSINESS_USE_CASES_AND_SQL.md`" if portal == "datarade" else ""),
                f"- **Hosting**: {str(pb_spec['hosting_policy']).format(**p_ctx)}",
                f"- **Portal Governance**: {str(pb_spec['eu_mcd_rule']).format(**p_ctx)}", "", "## 1. Portal-Wide UI Governance Checklist",
                *[f"- [ ] {str(item).format(**p_ctx)}" for item in pb_spec["ui_checklist_extra"]],
                *(["", "## 1b. Publication Funnel & Private Offer Strategy (3 Public + 2 Free Samples vs 8 Private Offers)", funnel_txt] if funnel_txt else []),
                "", "## 2. Exact UI Facets Checklist & Copy-Paste Blocks Per Active Route",
            ]
            seen_subtitles: Set[str] = set()
            for idx, r in enumerate(p_routes, start=1):
                route_id, sku_id = str(r["route_id"]), str(r["sku_id"])
                t_slug, s_slug = str(r["territory_slug"]), str(r["sample_territory_slug"])
                raw_sub = str(by_route_id[route_id]) if route_id in by_route_id else (str(by_sku[sku_id]) if sku_id in by_sku else "")
                if not raw_sub:
                    raise KeyError(f"[REG-EXP-03] Missing subtitle template for route '{route_id}' (sku='{sku_id}') on portal '{portal}'.")
                r_sub = raw_sub.format(**{**p_ctx, "territory_name": territories[t_slug]["display_name"], "territory_slug": t_slug, "sku_id": sku_id}).strip()
                if not r_sub or len(r_sub) > 160:
                    raise ValueError(f"[REG-EXP-03] Route '{route_id}' subtitle length invalid ({len(r_sub)} chars, expected 1..160).")
                if r_sub in seen_subtitles:
                    raise ValueError(f"[REG-EXP-03] Duplicate route subtitle on portal '{portal}' for route '{route_id}': {r_sub!r}.")
                seen_subtitles.add(r_sub)
                pb_lines.extend([
                    "", f"### Route {idx}: `{route_id}` (`{r['exposure_mode']}` | `{sku_id}` | `territory={t_slug}`)",
                    f"- [ ] **Title (copy-paste)**: `{r['portal_title_template']}`",
                    f"- [ ] **Short Subtitle (<= 160 chars)**: `{r_sub}`",
                    *(["- [ ] **Introductory Description (copy-paste)**:", str(intro_by_route_id[route_id]).format(**p_ctx).strip()] if route_id in intro_by_route_id else []),
                    f"- [ ] **Primary Category**: `{r['portal_category']}` | **Subcategories**: `{' | '.join(r['portal_subcategories'])}`",
                    f"- [ ] **Use Cases**: `{' | '.join(r['portal_use_cases'])}` | **Attributes**: `{' | '.join(r['portal_attributes'])}`",
                    f"- [ ] **Cadence**: `Quarterly` | **Required Formats**: `{' | '.join(r['required_formats'])}`",
                    f"- [ ] **Pricing / Subscription**: `{r['portal_pricing_hint']}` | **allow_mcd_eu**: `{str(r['allow_mcd_eu']).lower()}`",
                    f"- [ ] **Badge / Free Sample Preview**: `Free sample preview` -> `territory={s_slug}` (`data/free_sample/{s_slug}/FREE_SAMPLE/` — 7-table bundle: `01..06` + `04_urban_poles_ref`)" if portal == "datarade" else f"- [ ] **Badge / Free Sample Preview**: `Free sample preview` -> `territory={s_slug}` (`data/canonical/*/territory={s_slug}/`)",
                    f"- [ ] **EULA Template**: `legal/{r['eula_template']}` | **Boundary Exclusions**: `{_QA_MISSING_ADMIN_RE.sub('', str(territories[t_slug]['bounds_caveat_note'])).strip()}`",
                ])
            routed_non_sample = [s for s in routed_slugs if str(territories[s]["category"]) != "FREE_SAMPLE"]
            upload_entries: List[Tuple[str, str]] = [
                (str(img["filename"]).format(**ctx), str(img["caption"]).format(**ctx)) for img in img_seq
                for ctx in ([{**p_ctx, "territory_slug": s, "territory_name": territories[s]["display_name"], "coverage_completeness": COVERAGE_DISPLAY_LABELS[str(territories[s]["coverage_completeness"])] if str(territories[s]["coverage_completeness"]) in COVERAGE_DISPLAY_LABELS else str(territories[s]["coverage_completeness"])} for s in routed_non_sample] if "{territory_slug}" in str(img["filename"]) else [p_ctx])
            ]
            pb_lines.extend([
                "", "## 3. Copy-Paste Pitch, Geographic Coverage Breakdown & GDPR Summary",
                f"### Build vs Buy ROI Pitch\n{roi_txt}", f"### ML & AI Ready\n{ml_txt}", f"### Geographic Coverage Breakdown\n{cov_table}",
                f"### Boundary Honesty Notice\n{border_txt}", f"### Privacy & GDPR Summary\n{gdpr_txt}",
                "", f"## 4. Exact Visual Upload Sequence (`Image #1..#{len(upload_entries)}`)",
                *[f"- [ ] **{'Image #1 (Hero Cover)' if i == 1 else f'Image #{i}'}**: `{fn}` — {cap}" for i, (fn, cap) in enumerate(upload_entries, start=1)],
            ])
            pb_path, ls_path = docs_dir / pb_name, docs_dir / PORTAL_LISTING_FILENAMES[portal]
            tmp_pb, tmp_ls = pb_path.with_suffix(f".tmp.{os.getpid()}.md"), ls_path.with_suffix(f".tmp.{os.getpid()}.md")
            tmp_pb.write_text("\n".join(pb_lines) + "\n", encoding="utf-8")
            os.replace(tmp_pb, pb_path)
            ls_lines = [
                f"# {pb_spec['portal_label']} Listing Overview — {catalog_version}", "", f"> {subtitle}", "",
                f"- **Scoped Territories**: `{portal_terr_cnt}` | **Active Selective Routes**: `{len(p_routes)}`" + (" | **HTML Portal**: [docs/portal/index.html](portal/index.html) | **Business Use Cases & SQL**: [docs/BUSINESS_USE_CASES_AND_SQL.md](BUSINESS_USE_CASES_AND_SQL.md)" if portal == "datarade" else ""), "",
                roi_txt, "", "## Routed Commercial Offers",
                "| Route ID | Territory | SKU | Exposure | Title | Formats | Pricing | EULA |", "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                *[f"| `{r['route_id']}` | `{r['territory_slug']}` | `{r['sku_id']}` | `{r['exposure_mode']}` | {r['portal_title_template']} | `{'|'.join(r['required_formats'])}` | {r['portal_pricing_hint']} | `{r['eula_template']}` |" for r in p_routes],
                "", "## Geographic Coverage Breakdown", cov_table, "", "## Privacy & Boundary Notice", gdpr_txt, "", border_txt,
            ]
            tmp_ls.write_text("\n".join(ls_lines) + "\n", encoding="utf-8")
            os.replace(tmp_ls, ls_path)
            playbook_paths[portal], listing_paths[portal] = pb_path, ls_path
        return {"playbooks": playbook_paths, "listings": listing_paths, "routes_by_portal": {p: len(v) for p, v in routes_by_portal.items() if v}, "total_active_routes": len(active_routes)}

    def render_legal_and_manifests(
        self: Any, release_dir: Path, portal_scopes: Mapping[str, Mapping[str, Any]], catalog: Mapping[str, Any],
        lineage_meta: Mapping[str, Any], templates: Mapping[str, Any], catalog_version: str,
        s3_bucket_uri: str, s3_region: str, gtfs_rows: Sequence[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        """3. Writes exactly 3 scoped legal/ docs per portal (12 total) and databricks/manifests/delta_sharing_config.json."""
        gtfs_active = [r for r in gtfs_rows if str(r["enabled"]).strip().lower() == "true"]
        gtfs_inv = "\n".join(f"   - {r['operator_name']} ({r['country_iso2']}) | prefix={r['id_prefix']} | release={r['operator_release_tag']} | validity={r['valid_from']}..{r['valid_to']}" for r in gtfs_active)
        fmt_ctx = {
            "catalog_version": catalog_version, "s3_bucket_uri": s3_bucket_uri, "s3_region": s3_region,
            "overture_release": str(lineage_meta["overture_release"]) if "overture_release" in lineage_meta else "UNKNOWN",
            "overture_dataset": str(lineage_meta["overture_dataset"]) if "overture_dataset" in lineage_meta else "UNKNOWN",
            "drop_date": str(lineage_meta["drop_date"]) if "drop_date" in lineage_meta else "UNKNOWN",
            "gtfs_count": len(gtfs_active), "gtfs_operators_inventory": gtfs_inv, "territories_count": int(catalog["territories_count"]),
            "countries_count": len({str(r["country_iso2"]) for r in gtfs_active if str(r["country_iso2"]).strip()}) or 5,
            "basins_count": sum(1 for t in catalog["territories"].values() if bool(t["enabled"]) and str(t["category"]) == "CROSSBORDER_BASIN"),
        }
        legal_paths, legal_tpls = [], templates["legal"]
        for portal, scope in portal_scopes.items():
            portal_legal_dir = Path(release_dir) / portal / "legal"
            portal_legal_dir.mkdir(parents=True, exist_ok=True)
            for fname in (str(scope["eula_templates"][0]), "ATTRIBUTION_AND_LICENSES.txt", "PRIVACY_GDPR_STATEMENT.md"):
                if fname not in legal_tpls:
                    raise KeyError(f"[REG-EXP-03] Missing legal template '{fname}' for portal '{portal}'.")
                out_p = portal_legal_dir / fname
                tmp_p = out_p.with_suffix(f".tmp.{os.getpid()}")
                tmp_p.write_text(str(legal_tpls[fname]).format(**fmt_ctx), encoding="utf-8")
                os.replace(tmp_p, out_p)
                legal_paths.append(out_p)

        ds_path: Optional[Path] = None
        if "databricks" in portal_scopes:
            dbx_tables: List[Dict[str, Any]] = []
            for route in catalog["routes"].values():
                if not bool(route["enabled"]) or str(route["target_portal"]) != "databricks":
                    continue
                sku_id = str(route["sku_id"])
                if sku_id in DATABRICKS_FORBIDDEN_RAW_SKUS:
                    raise ValueError(f"[REG-EXP-03] Forbidden standalone raw SKU '{sku_id}' in Databricks route '{route['route_id']}'.")
                for pack_id in (_DATABRICKS_SKU_PACK_MAP[sku_id] if sku_id in _DATABRICKS_SKU_PACK_MAP else ("pack_gtfs_tt_res12_mob",)):
                    dbx_tables.append({
                        "route_id": str(route["route_id"]), "sku_id": sku_id, "territory_slug": str(route["territory_slug"]),
                        "exposure_mode": str(route["exposure_mode"]), "name": f"{pack_id}__{route['territory_slug']}", "format": "delta",
                        "location": f"{s3_bucket_uri.rstrip('/')}/release_{catalog_version}/databricks/data/delta/{pack_id}/territory={route['territory_slug']}",
                    })
            ds_payload = {"version": 1, "storage_provider": "aws_s3", "s3_bucket_uri": s3_bucket_uri, "s3_region": s3_region, "catalog_version": catalog_version, "shares": [{"name": f"geo_commercial_benelux_{catalog_version.replace('.', '_')}", "schemas": [{"name": "derived_multimodal", "tables": dbx_tables}]}]}
            dbx_manifests_dir = Path(release_dir) / "databricks" / "manifests"
            dbx_manifests_dir.mkdir(parents=True, exist_ok=True)
            ds_path = dbx_manifests_dir / "delta_sharing_config.json"
            tmp_ds = ds_path.with_suffix(f".tmp.{os.getpid()}.json")
            tmp_ds.write_text(json.dumps(ds_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_ds, ds_path)
        return {"legal_files": legal_paths, "delta_sharing_config": ds_path, "gtfs_operators_count": len(gtfs_active)}

    def write_release_manifest_and_audit_report(
        self: Any, release_dir: Path, portal_scopes: Mapping[str, Mapping[str, Any]],
        features_by_slug: Mapping[str, Dict[str, Any]], reports_out_dir: Optional[Path], lineage_meta: Mapping[str, Any],
        catalog_version: str, release_mode: str, summary_metrics: Mapping[str, Any], export_ascii: bool,
    ) -> Dict[str, Any]:
        """4. Writes 4 portal scoped manifests/GeoJSON + root manifests/release_manifest.json (shared hash cache) and Stage 30 audits."""
        rel_root = Path(release_dir)
        file_hash_cache: Dict[Tuple[int, int], Dict[str, Any]] = {}
        portal_manifests, portal_geojsons, portals_summary = {}, {}, {}
        for portal, scope in portal_scopes.items():
            p_res = self.write_portal_scoped_manifests_and_geojson(rel_root, portal, scope, features_by_slug, lineage_meta, catalog_version, release_mode, file_hash_cache)
            portal_manifests[portal], portal_geojsons[portal] = p_res["release_manifest"], p_res["territory_boundaries"]
            portals_summary[portal] = {k: int(p_res[k]) for k in ("files_count", "kit_files_count", "data_files_count", "total_size_bytes")}
        manifest_path = rel_root / "manifests" / "release_manifest.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        files_inventory: List[Dict[str, Any]] = []
        total_bytes = 0
        for fpath in sorted(rel_root.rglob("*")):
            if not fpath.is_file() or fpath == manifest_path or ".tmp." in fpath.name or fpath.relative_to(rel_root).as_posix().startswith("data/"):
                continue
            st = fpath.stat()
            ik = (int(st.st_dev), int(st.st_ino))
            if ik not in file_hash_cache:
                h = hashlib.sha256()
                with fpath.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                cached: Dict[str, Any] = {"size_bytes": int(st.st_size), "sha256": h.hexdigest()}
                if fpath.suffix in (".parquet", ".geoparquet"):
                    cached["num_rows"] = int(pq.read_metadata(fpath.as_posix()).num_rows)
                file_hash_cache[ik] = cached
            meta = file_hash_cache[ik]
            total_bytes += int(meta["size_bytes"])
            rel_p = fpath.relative_to(rel_root).as_posix(); files_inventory.append({"path": rel_p, "artifact_role": "qa_companion_txt" if ("/data/" in rel_p and rel_p.endswith(".txt")) else ("deliverable" if "/data/" in rel_p else "portal_kit_doc"), **meta})

        lin = {k: (str(lineage_meta[k]) if k in lineage_meta else "UNKNOWN") for k in ("parent_iso_run_id", "overture_release", "overture_dataset", "drop_date")}
        manifest_doc = {
            "schema_version": "1.0.0", "catalog_version": catalog_version, "release_mode": release_mode, "crs": "OGC:CRS84", **lin,
            "files_count": len(files_inventory), "total_size_bytes": total_bytes, "portals": portals_summary, "summary": dict(summary_metrics), "files": files_inventory,
        }
        tmp_mf = manifest_path.with_suffix(f".tmp.{os.getpid()}.json")
        tmp_mf.write_text(json.dumps(manifest_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_mf, manifest_path)

        reports, audit_pq_path = [], None
        if export_ascii and reports_out_dir is not None:
            rep_dir = Path(reports_out_dir) / "reports"
            rep_dir.mkdir(parents=True, exist_ok=True)
            audit_pq, report_txt = rep_dir / "audit_exp_portal_kits_and_map.parquet", rep_dir / "01_report_exp_portal_kits_and_map.txt"
            pylist_rows = [{"section": "STAGE30_SUMMARY", "metric_key": str(k), "metric_value": float(v), "detail": "OK"} for k, v in summary_metrics.items() if isinstance(v, (int, float)) and not isinstance(v, bool)] + [{"section": "MANIFEST", "metric_key": "files_inventoried", "metric_value": float(len(files_inventory)), "detail": f"total_bytes={total_bytes}"}]
            audit_tbl = pa.Table.from_pylist(pylist_rows, schema=pa.schema([("section", pa.string()), ("metric_key", pa.string()), ("metric_value", pa.float64()), ("detail", pa.string())]))
            tmp_pq = audit_pq.with_suffix(f".tmp.{os.getpid()}.parquet")
            pq.write_table(audit_tbl, tmp_pq.as_posix(), compression="ZSTD")
            os.replace(tmp_pq, audit_pq)
            audit_pq_path = audit_pq
            sum_tbl = format_ascii_table(("Metric", "Value"), [(str(k), str(v)) for k, v in summary_metrics.items()])
            txt = f"=== EXPORTS STAGE 30: PORTAL KITS, PLAYBOOKS & INTERACTIVE SVG MAP AUDIT ===\n\n[1] SUMMARY METRICS\n{sum_tbl}\n\n[2] RELEASE MANIFEST\nfiles_inventoried={len(files_inventory)} | total_size_bytes={total_bytes}\n"
            tmp_txt = report_txt.with_suffix(f".tmp.{os.getpid()}.txt")
            tmp_txt.write_text(txt, encoding="ascii", errors="replace")
            os.replace(tmp_txt, report_txt)
            reports = [audit_pq, report_txt]
        return {"release_manifest": manifest_path, "portal_manifests": portal_manifests, "portal_geojsons": portal_geojsons, "files_count": len(files_inventory), "total_size_bytes": total_bytes, "reports": reports, "audit_parquet": audit_pq_path}
