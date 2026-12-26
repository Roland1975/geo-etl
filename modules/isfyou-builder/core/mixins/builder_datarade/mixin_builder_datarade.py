# core/mixins/builder_datarade/mixin_builder_datarade.py

import hashlib
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Mapping

from core.portal_guards import (
    DATARADE_PARENT_LINK_MAP, copy_allowlisted_datarade_assets, copy_and_rewrite_mini_portal,
    filter_public_data_dictionary, filter_public_territory_geojson, validate_datarade_staged_file,
)


class BuilderDataradeMixin:
    """[BUILDER-BUILD-03] Generates the canonical Datarade editorial kit into data/isfyou-builder/dist/datarade/."""

    def _write_listings_and_catalog(self: Any, upstream_ctx: Mapping[str, Any], out_dir: Path) -> Dict[str, int]:
        """1. Synthesizes filtered public listings, DATA_DICTIONARY.csv, coverage matrix, and public GeoJSON."""
        catalog, routing_index, metrics = upstream_ctx["catalog"], upstream_ctx["routing_index"], upstream_ctx["territory_metrics"]
        common_dir: Path = upstream_ctx["paths"]["common_dir"]
        release_id, build_id = str(upstream_ctx["release_id"]).strip(), str(upstream_ctx["build_id"]).strip()
        drop_date, gtfs_count = str(upstream_ctx["release_manifest"].get("drop_date", "UNKNOWN")).strip(), int(upstream_ctx["gtfs_operators_count"])

        sample_slug_by_territory: Dict[str, str] = {}
        sample_readme_lines: List[str] = []
        sample_matrix_rows: List[str] = []
        sample_caveat_lines: List[str] = []
        for sm in catalog["public_samples"]:
            slug = self.validate_safe_slug(str(sm["slug"]), "public_samples.slug")
            t_slug, rid, sku = str(sm["territory_slug"]).strip(), str(sm["route_id"]).strip(), str(sm["sku_id"]).strip()
            route = routing_index.get(rid)
            if route is None or route.get("exposure_mode") != "FREE_SAMPLE" or sku != "FREE_SAMPLE" or route.get("sku_id") != "FREE_SAMPLE":
                raise ValueError(f"[BUILDER-BUILD-03] Invalid FREE_SAMPLE contract for sample route '{rid}'.")
            if t_slug not in metrics:
                raise ValueError(f"[BUILDER-BUILD-03] Missing territory_metrics entry for sample '{t_slug}'.")
            sample_slug_by_territory[t_slug] = slug
            m = metrics[t_slug]
            res12, res9, zstd_mb = int(m["res12_cells"]), int(m["res9_cells"]), float(m["total_zstd_mb"])
            price_col = str(route.get("portal_pricing_hint", "")).strip() or "EUR 0 / yr"
            sample_readme_lines.append(f"- [{sm['title']}](../samples/{slug}/index.html) (`{rid}`, `FREE_SAMPLE`)")
            sample_matrix_rows.append(
                f"| {sm['title']} | `{rid}` | `{t_slug}` | `FREE_SAMPLE` | `FREE_SAMPLE` | {price_col} | {res12:,} | {res9:,} | {zstd_mb:.1f} |"
            )
            caveat_note = str(m.get("bounds_caveat_note", "")).strip() or "OGC:CRS84 free evaluation sample slice."
            sample_caveat_lines.append(f"- **{sm['title']} (`{t_slug}`)**: {caveat_note}")

        default_sample_slug = self.validate_safe_slug(str(catalog["public_samples"][0]["slug"]), "public_samples.slug")
        readme_rows: List[str] = []
        matrix_rows: List[str] = []
        caveat_lines: List[str] = []
        for ds in catalog["public_datasets"]:
            slug = self.validate_safe_slug(str(ds["slug"]), "public_datasets.slug")
            t_slug, rid, sku = str(ds["territory_slug"]).strip(), str(ds["route_id"]).strip(), str(ds["sku_id"]).strip()
            route = routing_index.get(rid)
            if route is None or route.get("exposure_mode") != "PUBLIC_LISTING" or sku != "PRO_FULL" or route.get("sku_id") != "PRO_FULL":
                raise ValueError(f"[BUILDER-BUILD-03] Invalid PUBLIC_LISTING contract for dataset route '{rid}'.")
            if t_slug not in metrics:
                raise ValueError(f"[BUILDER-BUILD-03] Missing territory_metrics entry for '{t_slug}'.")
            m = metrics[t_slug]
            res12, res9, res6, zstd_mb = int(m["res12_cells"]), int(m["res9_cells"]), int(m["res6_tiles"]), float(m["total_zstd_mb"])
            pricing_hint = str(route.get("portal_pricing_hint", "")).strip()
            portal_title = str(route.get("portal_title_template", "")).strip() or str(ds["page_title"]).strip()
            linked_sample = sample_slug_by_territory.get(str(route.get("sample_territory_slug", "")).strip(), default_sample_slug)
            sample_rel, eula_rel = f"../samples/{linked_sample}/index.html", "../legal/DIRECT_B2B_EULA_TEMPLATE.md"
            formats, highlights = [str(f) for f in ds["formats"]], [str(h) for h in ds["highlights"]]
            r12_disp, r9_disp = self.format_compact_count(res12), self.format_compact_count(res9)
            listing_doc: Dict[str, Any] = {
                "schema_version": "datarade_public_listing_v1", "release_id": release_id, "build_id": build_id, "drop_date": drop_date,
                "crs": "OGC:CRS84", "pii_policy": "0 PII (GDPR-safe)", "slug": slug, "route_id": rid, "territory_slug": t_slug,
                "sku_id": sku, "exposure_mode": "PUBLIC_LISTING", "title": str(ds["title"]), "page_title": str(ds["page_title"]),
                "portal_title": portal_title, "badge": str(ds["badge"]), "short_summary": str(ds["short_summary"]),
                "coverage_label": str(ds["coverage_label"]), "cadence": str(ds["cadence"]), "boundary_note": str(ds["boundary_note"]),
                "gtfs_operators_count": gtfs_count, "formats": formats, "highlights": highlights,
                "sample_portal_rel": sample_rel, "eula_rel": eula_rel, **({"pricing_hint": pricing_hint} if pricing_hint else {}),
                "kpis": {
                    "res12_cells": res12, "res12_display": r12_disp, "res9_cells": res9,
                    "res9_display": r9_disp, "res6_tiles": res6, "total_zstd_mb": round(zstd_mb, 2),
                },
            }
            self.atomic_write_json(out_dir / "listings" / f"{slug}.json", listing_doc)
            meta_bullets = "\n".join([
                f"- **Route ID**: `{rid}` | **Territory**: `{t_slug}` | **SKU**: `{sku}` | **Exposure**: `PUBLIC_LISTING`",
                f"- **Release**: `{release_id}` (`{build_id}`, drop `{drop_date}`) | **CRS**: `OGC:CRS84` | **Privacy**: `0 PII (GDPR-safe)`",
                f"- **Coverage**: {ds['coverage_label']} | **Cadence**: {ds['cadence']} | **GTFS Operators**: `{gtfs_count}`",
                *([f"- **Pricing Hint**: {pricing_hint}"] if pricing_hint else []),
                f"- **KPIs**: `{r12_disp}` Res 12 (`{res12:,}`), `{r9_disp}` Res 9 (`{res9:,}`), `{res6}` Res 6 tiles, `{zstd_mb:.1f} MB` ZSTD",
            ])
            md_txt = "\n\n".join([
                f"# {ds['title']} — Datarade Public Listing", f"> {portal_title}", meta_bullets,
                f"## Summary\n{ds['short_summary']}", "## Formats\n" + "\n".join(f"- {f}" for f in formats),
                "## Highlights\n" + "\n".join(f"- {h}" for h in highlights), f"## Boundary & Scope Notice\n{ds['boundary_note']}",
                f"## Evaluation & Legal\n- [Free Sample Mini-Portal]({sample_rel})\n- [Direct B2B EULA]({eula_rel})\n"
                "- [Attribution & Licenses](../legal/ATTRIBUTION_AND_LICENSES.txt)\n- [Privacy & GDPR Statement](../legal/PRIVACY_GDPR_STATEMENT.md)",
            ]) + "\n"
            self.atomic_write_text(out_dir / "listings" / f"{slug}.md", md_txt, check_hygiene=True)
            price_col = pricing_hint or "On request"
            readme_rows.append(
                f"| [{ds['title']}]({slug}.md) | `{rid}` | `{sku}` | `PUBLIC_LISTING` | {price_col} | {r12_disp} | {r9_disp} | [{slug}.json]({slug}.json) |"
            )
            matrix_rows.append(
                f"| {ds['title']} | `{rid}` | `{t_slug}` | `{sku}` | `PUBLIC_LISTING` | {price_col} | {res12:,} | {res9:,} | {zstd_mb:.1f} |"
            )
            caveat_lines.append(f"- **{ds['title']} (`{t_slug}`)**: {ds['boundary_note']}")

        matrix_rows.extend(sample_matrix_rows)
        caveat_lines.extend(sample_caveat_lines)
        readme_txt = "\n\n".join([
            f"# Datarade Editorial Kit — Release `{release_id}` (`{build_id}`)",
            f"- **Drop Date**: `{drop_date}` | **CRS**: `OGC:CRS84` | **GTFS Operators**: `{gtfs_count}` | **Privacy**: `0 PII (GDPR-safe)`\n"
            "- **Scope**: Public editorial listings (`3` `PUBLIC_LISTING` + `2` `FREE_SAMPLE`), zero Parquet payloads, zero private offers.",
            "\n".join([
                "## Public Listings (`PRO_FULL`)", "| Offer | Route ID | SKU | Exposure | Pricing Hint | Res 12 | Res 9 | JSON |",
                "| :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- |", *readme_rows,
            ]),
            "## Free Sample Mini-Portals\n" + "\n".join(sample_readme_lines),
            "## Catalog & Legal\n- [Data Dictionary](../catalog/DATA_DICTIONARY.csv)\n"
            "- [Public Offers & Coverage Matrix](../catalog/PUBLIC_OFFERS_AND_COVERAGE_MATRIX.md)\n"
            "- [Public Territory Boundaries (GeoJSON)](../catalog/territory_boundaries_public.geojson)\n"
            "- [Direct B2B EULA](../legal/DIRECT_B2B_EULA_TEMPLATE.md)\n- [Attribution & Licenses](../legal/ATTRIBUTION_AND_LICENSES.txt)\n"
            "- [Privacy & GDPR Statement](../legal/PRIVACY_GDPR_STATEMENT.md)",
        ]) + "\n"
        self.atomic_write_text(out_dir / "listings" / "README.md", readme_txt, check_hygiene=True)
        dd_src = common_dir / "exports_meta" / "DATA_DICTIONARY.csv"
        self.atomic_write_text(out_dir / "catalog" / "DATA_DICTIONARY.csv", filter_public_data_dictionary(dd_src), check_hygiene=True)
        matrix_txt = "\n\n".join([
            f"# Public Offers & Coverage Matrix — `{release_id}` (`{build_id}`)",
            f"- **CRS**: `OGC:CRS84` | **GTFS Operators**: `{gtfs_count}` | **Privacy**: `0 PII (GDPR-safe)`",
            "\n".join([
                "| Offer | Route ID | Territory | SKU | Exposure Mode | Pricing Hint | Res 12 Cells | Res 9 Cells | ZSTD MB |",
                "| :--- | :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: |", *matrix_rows,
            ]),
            "## Boundary & Coverage Notes\n" + "\n".join(caveat_lines),
        ]) + "\n"
        self.atomic_write_text(out_dir / "catalog" / "PUBLIC_OFFERS_AND_COVERAGE_MATRIX.md", matrix_txt, check_hygiene=True)
        allowed_set = {
            t.strip() for k in ("public_scope.allowed_public_territories", "public_scope.allowed_sample_territories")
            for t in str(self.config[k]).split(",") if t.strip()
        }
        gj_src = common_dir / "exports_meta" / "territory_boundaries.geojson"
        self.atomic_write_json(out_dir / "catalog" / "territory_boundaries_public.geojson", filter_public_territory_geojson(gj_src, allowed_set))
        return {"listings_count": len(catalog["public_datasets"]), "catalog_files_count": 3}

    def _copy_editorial_assets_samples_and_legal(self: Any, upstream_ctx: Mapping[str, Any], out_dir: Path) -> Dict[str, int]:
        """2. Copies allowlisted public visuals, legal files, and rewritten FREE_SAMPLE mini-portals (0 Parquet)."""
        datarade_dir, catalog = upstream_ctx["paths"]["datarade_dir"], upstream_ctx["catalog"]
        for ds in catalog["public_datasets"]:
            self.validate_safe_slug(str(ds["slug"]), "public_datasets.slug")
            for key in ("map_png_source", "map_svg_source"):
                self.resolve_confined_subpath(datarade_dir, str(ds[key]), key)
        assets_count = copy_allowlisted_datarade_assets(datarade_dir, catalog, out_dir, self.copy_file_clean)
        for doc in catalog["legal_documents"]:
            fname = str(doc["source_legal_filename"]).strip()
            src_legal = self.resolve_confined_subpath(datarade_dir / "legal", fname, "source_legal_filename", single_filename=True)
            dst_legal = self.resolve_confined_subpath(out_dir / "legal", fname, "source_legal_filename", single_filename=True)
            if not src_legal.is_file():
                raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream legal file: '{src_legal.as_posix()}'.")
            self.atomic_write_text(dst_legal, src_legal.read_text(encoding="utf-8"), check_hygiene=True)
        sample_pages_count = 0
        for sm in catalog["public_samples"]:
            sm_slug = self.validate_safe_slug(str(sm["slug"]), "public_samples.slug")
            sample_pages_count += len(copy_and_rewrite_mini_portal(
                datarade_dir, sm, out_dir, "free_sample", self.copy_file_clean, self.atomic_write_text,
                "datarade_free_sample", parent_link_map=DATARADE_PARENT_LINK_MAP,
                eula_target="../../legal/DIRECT_B2B_EULA_TEMPLATE.md", dst_rel_override=f"samples/{sm_slug}",
                strip_private_css=True,
            ))
        return {"assets_count": assets_count, "sample_pages_count": sample_pages_count, "legal_files_count": len(catalog["legal_documents"])}

    def _audit_and_seal_datarade_kit(self: Any, upstream_ctx: Mapping[str, Any], out_dir: Path, counts: Mapping[str, int]) -> Dict[str, Any]:
        """3. Runs Fail-Fast IP/Parquet/S3-CLI guards across the staged kit and seals datarade_editorial_manifest.json."""
        files_entries: List[Dict[str, Any]] = []
        for fpath in sorted(out_dir.rglob("*")):
            if fpath.is_dir() and not fpath.is_symlink():
                continue
            rel = fpath.relative_to(out_dir).as_posix()
            if rel == "datarade_editorial_manifest.json":
                continue
            validate_datarade_staged_file(fpath, out_dir, self.assert_text_hygiene)
            files_entries.append({"path": rel, "sha256": self.sha256_file(fpath), "size_bytes": fpath.stat().st_size})
        if not files_entries:
            raise ValueError("[BUILDER-BUILD-03] Staged Datarade editorial kit contains zero files.")
        bundle_sha = hashlib.sha256("\n".join(f"{e['path']}:{e['sha256']}" for e in files_entries).encode("utf-8")).hexdigest()
        release_id, build_id, ssot = str(upstream_ctx["release_id"]).strip(), str(upstream_ctx["build_id"]).strip(), upstream_ctx["ssot"]
        drop_date = str(upstream_ctx["release_manifest"].get("drop_date", "UNKNOWN")).strip()
        manifest: Dict[str, Any] = {
            "schema_version": "datarade_editorial_kit_v1", "release_id": release_id, "build_id": build_id,
            "drop_date": drop_date, "crs": "OGC:CRS84", "gtfs_operators_count": int(upstream_ctx["gtfs_operators_count"]),
            "upstream_triangle": {
                "release_id": release_id, "build_id": build_id, "common_bundle_sha256": str(ssot["common_bundle_sha256"]),
                "ssot_bundle_sha256": str(ssot["ssot_bundle_sha256"]), "ssot_available": bool(ssot["available"]),
            },
            "guards": {"parquet_files_count": 0, "private_offer_hits": 0, "s3_command_hits": 0, "status": "PASS"},
            "counts": dict(counts), "file_count": len(files_entries), "total_bytes": sum(int(e["size_bytes"]) for e in files_entries),
            "bundle_sha256": bundle_sha, "files": files_entries,
        }
        self.atomic_write_json(out_dir / "datarade_editorial_manifest.json", manifest)
        return {"bundle_sha256": bundle_sha, "guards_status": "PASS", "file_count": len(files_entries)}

    def build_datarade_kit(self: Any, upstream_ctx: Mapping[str, Any]) -> Dict[str, Any]:
        """4. Orchestrates atomic staging, Fail-Fast audit, and promotion to dist/datarade/<release_id>_<build_id>/."""
        datarade_root = self.assert_confined_output_dir(
            self.resolve_path(str(self.config["paths.datarade_dist_dir"])),
            "paths.datarade_dist_dir",
        )
        release_id, build_id = str(upstream_ctx["release_id"]).strip(), str(upstream_ctx["build_id"]).strip()
        folder_name, pid = f"{release_id}_{build_id}", os.getpid()
        target_dir = self.assert_confined_output_dir(datarade_root / folder_name, "datarade_target_dir")
        staging_dir, backup_dir = datarade_root / f".{folder_name}.tmp.{pid}", datarade_root / f".{folder_name}.bak.{pid}"
        datarade_root.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(staging_dir, ignore_errors=True)
        staging_dir.mkdir(parents=True, exist_ok=True)
        promoted = False
        try:
            lc_info = self._write_listings_and_catalog(upstream_ctx, staging_dir)
            counts: Dict[str, int] = {**lc_info, **self._copy_editorial_assets_samples_and_legal(upstream_ctx, staging_dir)}
            seal_info = self._audit_and_seal_datarade_kit(upstream_ctx, staging_dir, counts)
            shutil.rmtree(backup_dir, ignore_errors=True)
            if target_dir.exists():
                os.replace(target_dir, backup_dir)
            try:
                os.replace(staging_dir, target_dir)
                promoted = True
            except Exception as exc:
                if backup_dir.exists() and not target_dir.exists():
                    os.replace(backup_dir, target_dir)
                raise RuntimeError(f"[BUILDER-BUILD-03] Failed to promote Datarade kit to '{target_dir.as_posix()}': {exc}") from exc
            shutil.rmtree(backup_dir, ignore_errors=True)
        finally:
            if not promoted:
                shutil.rmtree(staging_dir, ignore_errors=True)
        return {
            "datarade_dist_dir": target_dir.as_posix(), "manifest_path": (target_dir / "datarade_editorial_manifest.json").as_posix(),
            "release_id": release_id, "build_id": build_id, **counts,
            "total_files_count": sum(1 for p in target_dir.rglob("*") if p.is_file()),
            "bundle_sha256": seal_info["bundle_sha256"], "guards_status": seal_info["guards_status"],
        }
