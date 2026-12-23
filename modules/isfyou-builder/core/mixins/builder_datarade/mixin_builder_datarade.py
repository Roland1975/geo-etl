# core/mixins/builder_datarade/mixin_builder_datarade.py

import csv, hashlib, html, io, json, os, re, shutil
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

_BREADCRUMB_RE = re.compile(r'<nav class="breadcrumb"[^>]*>.*?</nav>', re.IGNORECASE | re.DOTALL)
_EULA_LINK_RE = re.compile(r"(?:\.\./){4,5}legal/DIRECT_B2B_EULA_TEMPLATE\.md")
_PARENT_INDEX_HREF_RE = re.compile(r'href="(\.\./(?:\.\./){0,2}index\.html)"')
_PARENT_LINK_MAP: Mapping[str, str] = {"../../../index.html": "../../listings/README.md", "../../index.html": "../../listings/README.md", "../index.html": "index.html"}
_GENERAL_ASSET_PREFIXES: Tuple[str, ...] = ("01_", "02_", "03_", "04_", "06_")
_TEXT_SCAN_SUFFIXES: Tuple[str, ...] = (".md", ".json", ".csv", ".geojson", ".html", ".txt", ".svg", ".css", ".js")
_CONTENT_GUARD_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("PRIVATE_OFFER content", re.compile(r"\bPRIVATE_OFFER\b")),
    ("private vertical SKU", re.compile(r"\bV[1-6]_(?:PROPTECH|RETAIL|MOBILITY|INSURANCE|INDUSTRY_LOGISTICS|LOGISTICS|CROSSBORDER)[A-Z0-9_]*\b")),
    ("S3 CLI command", re.compile(r"\baws\s+(?:s3|s3api|sts|iam|configure)\b")),
    ("S3 CLI command", re.compile(r"\baws\s+(?:s3\s+(?:sync|cp|mv|rm|ls|mb|rb|presign|website)|s3api|sts|iam|configure)\b", re.IGNORECASE)),
    ("legacy eu-west-1 S3 reference", re.compile(r"s3://geo-etl-commercial-eu-west-1|\beu-west-1\b", re.IGNORECASE)),
    ("AWS key prefix", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z_]{4,}\b")),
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
        for sm in catalog["public_samples"]:
            rid, sku, route = str(sm["route_id"]).strip(), str(sm["sku_id"]).strip(), routing_index.get(str(sm["route_id"]).strip())
            if route is None or route.get("exposure_mode") != "FREE_SAMPLE" or sku != "FREE_SAMPLE" or route.get("sku_id") != "FREE_SAMPLE":
                raise ValueError(f"[BUILDER-BUILD-03] Invalid FREE_SAMPLE contract for sample route '{rid}'.")
            sample_slug_by_territory[str(sm["territory_slug"]).strip()] = str(sm["slug"]).strip()

        default_sample_slug = str(catalog["public_samples"][0]["slug"]).strip()
        readme_rows, matrix_rows, caveat_lines = [], [], []

        for ds in catalog["public_datasets"]:
            slug, t_slug, rid, sku = str(ds["slug"]).strip(), str(ds["territory_slug"]).strip(), str(ds["route_id"]).strip(), str(ds["sku_id"]).strip()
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

            listing_doc: Dict[str, Any] = {
                "schema_version": "datarade_public_listing_v1", "release_id": release_id, "build_id": build_id,
                "drop_date": drop_date, "crs": "OGC:CRS84", "pii_policy": "0 PII (GDPR-safe)",
                "slug": slug, "route_id": rid, "territory_slug": t_slug, "sku_id": sku, "exposure_mode": "PUBLIC_LISTING",
                "title": str(ds["title"]), "page_title": str(ds["page_title"]), "portal_title": portal_title,
                "badge": str(ds["badge"]), "short_summary": str(ds["short_summary"]),
                "coverage_label": str(ds["coverage_label"]), "cadence": str(ds["cadence"]),
                "boundary_note": str(ds["boundary_note"]), "gtfs_operators_count": gtfs_count,
                "kpis": {
                    "res12_cells": res12, "res12_display": self.format_compact_count(res12),
                    "res9_cells": res9, "res9_display": self.format_compact_count(res9),
                    "res6_tiles": res6, "total_zstd_mb": round(zstd_mb, 2),
                },
                "formats": formats, "highlights": highlights, "sample_portal_rel": sample_rel, "eula_rel": eula_rel,
                **({"pricing_hint": pricing_hint} if pricing_hint else {}),
            }
            self.atomic_write_json(out_dir / "listings" / f"{slug}.json", listing_doc)

            meta_bullets = "\n".join([
                f"- **Route ID**: `{rid}` | **Territory**: `{t_slug}` | **SKU**: `{sku}` | **Exposure**: `PUBLIC_LISTING`",
                f"- **Release**: `{release_id}` (`{build_id}`, drop `{drop_date}`) | **CRS**: `OGC:CRS84` | **Privacy**: `0 PII (GDPR-safe)`",
                f"- **Coverage**: {ds['coverage_label']} | **Cadence**: {ds['cadence']} | **GTFS Operators**: `{gtfs_count}`",
                *([f"- **Pricing Hint**: {pricing_hint}"] if pricing_hint else []),
                f"- **KPIs**: `{self.format_compact_count(res12)}` Res 12 (`{res12:,}`), `{self.format_compact_count(res9)}` Res 9 (`{res9:,}`), `{res6}` Res 6 tiles, `{zstd_mb:.1f} MB` ZSTD",
            ])
            md_txt = "\n\n".join([
                f"# {ds['title']} — Datarade Public Listing", f"> {portal_title}", meta_bullets,
                f"## Summary\n{ds['short_summary']}", "## Formats\n" + "\n".join(f"- {f}" for f in formats),
                "## Highlights\n" + "\n".join(f"- {h}" for h in highlights), f"## Boundary & Scope Notice\n{ds['boundary_note']}",
                f"## Evaluation & Legal\n- [Free Sample Mini-Portal]({sample_rel})\n- [Direct B2B EULA]({eula_rel})\n- [Attribution & Licenses](../legal/ATTRIBUTION_AND_LICENSES.txt)\n- [Privacy & GDPR Statement](../legal/PRIVACY_GDPR_STATEMENT.md)",
            ]) + "\n"
            self.atomic_write_text(out_dir / "listings" / f"{slug}.md", md_txt, check_hygiene=True)

            price_col = pricing_hint or "On request"
            readme_rows.append(f"| [{ds['title']}]({slug}.md) | `{rid}` | `{sku}` | `PUBLIC_LISTING` | {price_col} | {self.format_compact_count(res12)} | {self.format_compact_count(res9)} | [{slug}.json]({slug}.json) |")
            matrix_rows.append(f"| {ds['title']} | `{rid}` | `{t_slug}` | `{sku}` | `PUBLIC_LISTING` | {price_col} | {res12:,} | {res9:,} | {zstd_mb:.1f} |")
            caveat_lines.append(f"- **{ds['title']} (`{t_slug}`)**: {ds['boundary_note']}")

        sample_readme_lines: List[str] = []
        for sm in catalog["public_samples"]:
            slug, t_slug, rid = str(sm["slug"]).strip(), str(sm["territory_slug"]).strip(), str(sm["route_id"]).strip()
            if t_slug not in metrics:
                raise ValueError(f"[BUILDER-BUILD-03] Missing territory_metrics entry for sample '{t_slug}'.")
            m = metrics[t_slug]
            res12, res9, zstd_mb = int(m["res12_cells"]), int(m["res9_cells"]), float(m["total_zstd_mb"])
            price_col = str(routing_index[rid].get("portal_pricing_hint", "")).strip() or "EUR 0 / yr"
            sample_readme_lines.append(f"- [{sm['title']}](../samples/{slug}/index.html) (`{rid}`, `FREE_SAMPLE`)")
            matrix_rows.append(f"| {sm['title']} | `{rid}` | `{t_slug}` | `FREE_SAMPLE` | `FREE_SAMPLE` | {price_col} | {res12:,} | {res9:,} | {zstd_mb:.1f} |")
            caveat_lines.append(f"- **{sm['title']} (`{t_slug}`)**: {str(m.get('bounds_caveat_note', '')).strip() or 'OGC:CRS84 free evaluation sample slice.'}")

        readme_txt = "\n\n".join([
            f"# Datarade Editorial Kit — Release `{release_id}` (`{build_id}`)",
            f"- **Drop Date**: `{drop_date}` | **CRS**: `OGC:CRS84` | **GTFS Operators**: `{gtfs_count}` | **Privacy**: `0 PII (GDPR-safe)`\n- **Scope**: Public editorial listings (`3` `PUBLIC_LISTING` + `2` `FREE_SAMPLE`), zero Parquet payloads, zero private offers.",
            "\n".join(["## Public Listings (`PRO_FULL`)", "| Offer | Route ID | SKU | Exposure | Pricing Hint | Res 12 | Res 9 | JSON |", "| :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- |", *readme_rows]),
            "## Free Sample Mini-Portals\n" + "\n".join(sample_readme_lines),
            "## Catalog & Legal\n- [Data Dictionary](../catalog/DATA_DICTIONARY.csv)\n- [Public Offers & Coverage Matrix](../catalog/PUBLIC_OFFERS_AND_COVERAGE_MATRIX.md)\n- [Public Territory Boundaries (GeoJSON)](../catalog/territory_boundaries_public.geojson)\n- [Direct B2B EULA](../legal/DIRECT_B2B_EULA_TEMPLATE.md)\n- [Attribution & Licenses](../legal/ATTRIBUTION_AND_LICENSES.txt)\n- [Privacy & GDPR Statement](../legal/PRIVACY_GDPR_STATEMENT.md)",
        ]) + "\n"
        self.atomic_write_text(out_dir / "listings" / "README.md", readme_txt, check_hygiene=True)

        dd_src = common_dir / "exports_meta" / "DATA_DICTIONARY.csv"
        if not dd_src.is_file():
            raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream DATA_DICTIONARY.csv: '{dd_src.as_posix()}'.")
        with dd_src.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            fieldnames, rows = list(reader.fieldnames or []), list(reader)
        clean_cols = [c for c in fieldnames if c != "verticals_pipe"]
        if not clean_cols or not rows:
            raise ValueError(f"[BUILDER-BUILD-03] Empty or invalid DATA_DICTIONARY.csv: '{dd_src.as_posix()}'.")
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=clean_cols, lineterminator="\n")
        writer.writeheader()
        writer.writerows({c: row.get(c, "") for c in clean_cols} for row in rows)
        self.atomic_write_text(out_dir / "catalog" / "DATA_DICTIONARY.csv", buf.getvalue(), check_hygiene=True)

        matrix_txt = "\n\n".join([
            f"# Public Offers & Coverage Matrix — `{release_id}` (`{build_id}`)",
            f"- **CRS**: `OGC:CRS84` | **GTFS Operators**: `{gtfs_count}` | **Privacy**: `0 PII (GDPR-safe)`",
            "\n".join(["| Offer | Route ID | Territory | SKU | Exposure Mode | Pricing Hint | Res 12 Cells | Res 9 Cells | ZSTD MB |", "| :--- | :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: |", *matrix_rows]),
            "## Boundary & Coverage Notes\n" + "\n".join(caveat_lines),
        ]) + "\n"
        self.atomic_write_text(out_dir / "catalog" / "PUBLIC_OFFERS_AND_COVERAGE_MATRIX.md", matrix_txt, check_hygiene=True)

        gj_src = common_dir / "exports_meta" / "territory_boundaries.geojson"
        if not gj_src.is_file():
            raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream territory_boundaries.geojson: '{gj_src.as_posix()}'.")
        gj_doc = json.loads(gj_src.read_text(encoding="utf-8"))
        if not isinstance(gj_doc, dict) or not isinstance(gj_doc.get("features"), list):
            raise ValueError(f"[BUILDER-BUILD-03] Invalid GeoJSON payload in '{gj_src.as_posix()}'.")
        allowed_set = {t.strip() for k in ("public_scope.allowed_public_territories", "public_scope.allowed_sample_territories") for t in str(self.config[k]).split(",") if t.strip()}
        filtered_feats = [f for f in gj_doc["features"] if isinstance(f, dict) and isinstance(f.get("properties"), dict) and str(f["properties"].get("territory_slug", "")).strip() in allowed_set]
        found_slugs = {str(f["properties"]["territory_slug"]).strip() for f in filtered_feats}
        if allowed_set - found_slugs:
            raise ValueError(f"[BUILDER-BUILD-03] Missing allowed territories in GeoJSON: {sorted(allowed_set - found_slugs)}.")
        self.atomic_write_json(out_dir / "catalog" / "territory_boundaries_public.geojson", {**gj_doc, "features": filtered_feats})
        return {"listings_count": len(catalog["public_datasets"]), "catalog_files_count": 3}

    def _copy_editorial_assets_samples_and_legal(self: Any, upstream_ctx: Mapping[str, Any], out_dir: Path) -> Dict[str, int]:
        """2. Copies allowlisted public visuals, legal files, and rewritten FREE_SAMPLE mini-portals (0 Parquet)."""
        datarade_dir: Path = upstream_ctx["paths"]["datarade_dir"]
        catalog, assets_src = upstream_ctx["catalog"], datarade_dir / "assets"
        if not assets_src.is_dir():
            raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream assets directory: '{assets_src.as_posix()}'.")

        assets_count = 0
        for item in sorted(assets_src.iterdir()):
            if item.is_file() and item.suffix.lower() in (".png", ".svg") and item.name.startswith(_GENERAL_ASSET_PREFIXES):
                self.copy_file_clean(item, out_dir / "assets" / item.name)
                assets_count += 1
        for ds in catalog["public_datasets"]:
            copied_map = False
            for key in ("map_png_source", "map_svg_source"):
                cand = datarade_dir / str(ds[key])
                if cand.is_file():
                    self.copy_file_clean(cand, out_dir / "assets" / cand.name)
                    assets_count += 1
                    copied_map = True
            if not copied_map:
                raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing public dataset map visual for '{ds['slug']}'.")
        for fname in ("05_map_samples.png", "05_map_samples.svg"):
            if (assets_src / fname).is_file():
                self.copy_file_clean(assets_src / fname, out_dir / "assets" / fname)
                assets_count += 1

        allowed_routes = tuple(str(e["route_id"]).strip() for e in (*catalog["public_datasets"], *catalog["public_samples"]))
        portal_assets_src = datarade_dir / "docs" / "portal" / "assets"
        if portal_assets_src.is_dir():
            for item in sorted(portal_assets_src.iterdir()):
                if item.is_file() and item.suffix.lower() in (".png", ".svg") and any(item.name.startswith(f"{r}_") for r in allowed_routes):
                    self.copy_file_clean(item, out_dir / "assets" / "portal_previews" / item.name)
                    assets_count += 1

        legal_files_count = 0
        for doc in catalog["legal_documents"]:
            fname = str(doc["source_legal_filename"]).strip()
            src_legal = datarade_dir / "legal" / fname
            if not src_legal.is_file():
                raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream legal file: '{src_legal.as_posix()}'.")
            self.atomic_write_text(out_dir / "legal" / fname, src_legal.read_text(encoding="utf-8"), check_hygiene=True)
            legal_files_count += 1

        src_portal_root, sample_pages_count = datarade_dir / "docs" / "portal", 0
        for sm in catalog["public_samples"]:
            slug, t_slug, r_id, title, sku_id = str(sm["slug"]).strip(), str(sm["territory_slug"]).strip(), str(sm["route_id"]).strip(), str(sm["title"]).strip(), str(sm["sku_id"]).strip()
            src_subpath, src_sub_p = str(sm["source_portal_subpath"]).strip(), Path(str(sm["source_portal_subpath"]).strip())
            if sku_id != "FREE_SAMPLE" or not src_subpath or src_sub_p.is_absolute() or ".." in src_sub_p.parts:
                raise ValueError(f"[BUILDER-BUILD-03] Invalid sample sku_id or source_portal_subpath for '{slug}'.")
            src_portal_dir = datarade_dir / src_sub_p
            if not src_portal_dir.is_dir():
                raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream sample mini-portal: '{src_portal_dir.as_posix()}'.")
            dst_sample_dir = out_dir / "samples" / slug
            dst_sample_dir.mkdir(parents=True, exist_ok=True)
            for asset_name in ("style.css", "interactive_map.js"):
                if (src_portal_root / asset_name).is_file():
                    self.copy_file_clean(src_portal_root / asset_name, dst_sample_dir / asset_name)
            if portal_assets_src.is_dir():
                for svg_f in sorted(portal_assets_src.glob(f"{r_id}_*.svg")):
                    self.copy_file_clean(svg_f, dst_sample_dir / "assets" / svg_f.name)
            src_qa_dir = datarade_dir / "data" / "free_sample" / t_slug / sku_id
            if src_qa_dir.is_dir():
                for txt_f in sorted(src_qa_dir.glob("*.txt")):
                    self.copy_file_clean(txt_f, dst_sample_dir / "qa" / txt_f.name)

            qa_re, esc_title, written_names = re.compile(rf"(?:\.\./){{4,5}}data/free_sample/{re.escape(t_slug)}/{re.escape(sku_id)}/"), html.escape(title), []
            for html_f in sorted(src_portal_dir.glob("*.html")):
                rewritten = html_f.read_text(encoding="utf-8").replace("../../../style.css", "style.css").replace("../../../interactive_map.js", "interactive_map.js").replace("../../../assets/", "assets/")
                rewritten = _EULA_LINK_RE.sub("../../legal/DIRECT_B2B_EULA_TEMPLATE.md", qa_re.sub("qa/", rewritten))
                rewritten = _PARENT_INDEX_HREF_RE.sub(lambda m: f'href="{_PARENT_LINK_MAP[m.group(1)]}"', rewritten)
                tail = f'<span class="crumb-current">{esc_title}</span>' if html_f.name == "index.html" else f'<a href="index.html">{esc_title}</a><span class="sep">/</span><span class="crumb-current">{html.escape(html_f.stem)}</span>'
                crumb_html = f'<nav class="breadcrumb" aria-label="Breadcrumb"><a href="../../listings/README.md">Datarade Kit</a><span class="sep">/</span>{tail}</nav>'
                rewritten = _BREADCRUMB_RE.sub(lambda _m: crumb_html, rewritten, count=1)
                self.atomic_write_text(dst_sample_dir / html_f.name, rewritten, check_hygiene=True)
                written_names.append(html_f.name)
                sample_pages_count += 1
            if "index.html" not in written_names:
                raise FileNotFoundError(f"[BUILDER-BUILD-03] Sample mini-portal '{slug}' missing index.html.")
        return {"assets_count": assets_count, "sample_pages_count": sample_pages_count, "legal_files_count": legal_files_count}

    def _audit_and_seal_datarade_kit(self: Any, upstream_ctx: Mapping[str, Any], out_dir: Path, counts: Mapping[str, int]) -> Dict[str, Any]:
        """3. Runs Fail-Fast IP/Parquet/S3-CLI guards across the staged kit and seals datarade_editorial_manifest.json."""
        files_entries: List[Dict[str, Any]] = []
        total_bytes = 0
        for fpath in sorted(p for p in out_dir.rglob("*") if p.is_file()):
            rel_path = fpath.relative_to(out_dir)
            rel = rel_path.as_posix()
            if rel == "datarade_editorial_manifest.json":
                continue
            if fpath.suffix.lower() in (".parquet", ".geoparquet"):
                raise ValueError(f"[BUILDER-BUILD-03] Forbidden Parquet file in Datarade kit: '{rel}'.")
            if fpath.name == "s3_upload_manifest.json":
                raise ValueError(f"[BUILDER-BUILD-03] Forbidden s3_upload_manifest.json in Datarade kit: '{rel}'.")
            if "private_offer" in rel.lower() or any(part.lower() == "private" for part in rel_path.parts):
                raise ValueError(f"[BUILDER-BUILD-03] Forbidden private path in Datarade kit: '{rel}'.")
            if fpath.suffix.lower() in _TEXT_SCAN_SUFFIXES:
                txt = fpath.read_text(encoding="utf-8")
                self.assert_text_hygiene(txt, rel)
                for label, pattern in _CONTENT_GUARD_PATTERNS:
                    if pattern.search(txt):
                        raise ValueError(f"[BUILDER-BUILD-03] Forbidden {label} detected in '{rel}'.")
            size_b = fpath.stat().st_size
            files_entries.append({"path": rel, "sha256": self.sha256_file(fpath), "size_bytes": size_b})
            total_bytes += size_b
        if not files_entries:
            raise ValueError("[BUILDER-BUILD-03] Staged Datarade editorial kit contains zero files.")

        bundle_sha = hashlib.sha256("\n".join(f"{e['path']}:{e['sha256']}" for e in files_entries).encode("utf-8")).hexdigest()
        release_id, build_id = str(upstream_ctx["release_id"]).strip(), str(upstream_ctx["build_id"]).strip()
        manifest: Dict[str, Any] = {
            "schema_version": "datarade_editorial_kit_v1", "release_id": release_id, "build_id": build_id,
            "drop_date": str(upstream_ctx["release_manifest"].get("drop_date", "UNKNOWN")).strip(),
            "crs": "OGC:CRS84", "gtfs_operators_count": int(upstream_ctx["gtfs_operators_count"]),
            "upstream_triangle": {
                "release_id": release_id, "build_id": build_id,
                "common_bundle_sha256": str(upstream_ctx["ssot"]["common_bundle_sha256"]),
                "ssot_bundle_sha256": str(upstream_ctx["ssot"]["ssot_bundle_sha256"]),
                "ssot_available": bool(upstream_ctx["ssot"]["available"]),
            },
            "guards": {"parquet_files_count": 0, "private_offer_hits": 0, "s3_command_hits": 0, "status": "PASS"},
            "counts": dict(counts), "file_count": len(files_entries), "total_bytes": total_bytes,
            "bundle_sha256": bundle_sha, "files": files_entries,
        }
        self.atomic_write_json(out_dir / "datarade_editorial_manifest.json", manifest)
        return {"bundle_sha256": bundle_sha, "guards_status": "PASS", "file_count": len(files_entries)}

    def build_datarade_kit(self: Any, upstream_ctx: Mapping[str, Any]) -> Dict[str, Any]:
        """4. Orchestrates atomic staging, Fail-Fast audit, and promotion to dist/datarade/<release_id>_<build_id>/."""
        datarade_root = self.resolve_path(str(self.config["paths.datarade_dist_dir"]))
        release_id, build_id = str(upstream_ctx["release_id"]).strip(), str(upstream_ctx["build_id"]).strip()
        folder_name = f"{release_id}_{build_id}"
        target_dir = datarade_root / folder_name
        staging_dir = datarade_root / f".{folder_name}.tmp.{os.getpid()}"
        backup_dir = datarade_root / f".{folder_name}.bak.{os.getpid()}"
        datarade_root.mkdir(parents=True, exist_ok=True)
        if staging_dir.exists():
            shutil.rmtree(staging_dir)
        staging_dir.mkdir(parents=True, exist_ok=True)

        promoted = False
        try:
            lc_info = self._write_listings_and_catalog(upstream_ctx, staging_dir)
            ae_info = self._copy_editorial_assets_samples_and_legal(upstream_ctx, staging_dir)
            counts: Dict[str, int] = {**lc_info, **ae_info}
            seal_info = self._audit_and_seal_datarade_kit(upstream_ctx, staging_dir, counts)
            if backup_dir.exists():
                shutil.rmtree(backup_dir)
            if target_dir.exists():
                os.replace(target_dir, backup_dir)
            try:
                os.replace(staging_dir, target_dir)
                promoted = True
            except Exception as exc:
                if backup_dir.exists() and not target_dir.exists():
                    os.replace(backup_dir, target_dir)
                raise RuntimeError(f"[BUILDER-BUILD-03] Failed to promote Datarade kit to '{target_dir.as_posix()}': {exc}") from exc
            if backup_dir.exists():
                shutil.rmtree(backup_dir)
        finally:
            if not promoted and staging_dir.exists():
                shutil.rmtree(staging_dir)

        total_files = sum(1 for p in target_dir.rglob("*") if p.is_file())
        return {
            "datarade_dist_dir": target_dir.as_posix(),
            "manifest_path": (target_dir / "datarade_editorial_manifest.json").as_posix(),
            "release_id": release_id, "build_id": build_id, **counts,
            "total_files_count": total_files, "bundle_sha256": seal_info["bundle_sha256"],
            "guards_status": seal_info["guards_status"],
        }
