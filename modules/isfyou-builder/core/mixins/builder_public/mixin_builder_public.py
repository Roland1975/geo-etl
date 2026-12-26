# core/mixins/builder_public/mixin_builder_public.py

from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Mapping, Optional
import jinja2

from core.mini_portal_rewriter import copy_and_rewrite_mini_portal


class BuilderPublicMixin:
    """[BUILDER-SITE-02] [BUILDER-BUILD-03] Generates the multi-page EN public site into data/isfyou-builder/dist/public/."""

    def _copy_static_and_legal_assets(
        self: Any, datarade_dir: Path, catalog: Mapping[str, Any], out_dir: Path,
    ) -> Dict[str, Any]:
        """1. Copies CSS/JS/logo, lightweight coverage maps, and exact Datarade legal files into dist/public/."""
        static_dir = self.resolve_path(str(self.config["paths.static_assets_dir"]))
        if static_dir.is_symlink():
            raise ValueError(f"[BUILDER-BUILD-03] Forbidden symlink for static assets directory: '{static_dir.as_posix()}'.")
        if not static_dir.is_dir():
            raise FileNotFoundError(f"[BUILDER-SITE-02] Missing static assets directory: '{static_dir.as_posix()}'.")
        max_bytes = int(self.config["public_scope.max_public_asset_bytes"])
        for sub in ("css", "js", "img"):
            src_sub = static_dir / sub
            if src_sub.is_symlink():
                raise ValueError(f"[BUILDER-BUILD-03] Forbidden symlink for static subdir: '{src_sub.as_posix()}'.")
            if not src_sub.is_dir():
                continue
            for item in sorted(src_sub.rglob("*")):
                if item.is_symlink():
                    raise ValueError(f"[BUILDER-BUILD-03] Forbidden symlink in static assets: '{item.as_posix()}'.")
                if not item.is_file():
                    continue
                if item.stat().st_size > max_bytes:
                    raise ValueError(f"[BUILDER-SITE-02] Static asset '{item.name}' exceeds max_public_asset_bytes ({max_bytes}).")
                self.copy_file_clean(item, out_dir / "assets" / sub / item.relative_to(src_sub))

        map_rel_by_slug: Dict[str, Optional[str]] = {}
        for ds in catalog["public_datasets"]:
            ds_slug = self.validate_safe_slug(str(ds["slug"]), "public_datasets.slug")
            map_cands = [self.resolve_confined_subpath(datarade_dir, str(ds[key]), key) for key in ("map_png_source", "map_svg_source")]
            chosen_rel: Optional[str] = None
            for cand in map_cands:
                if cand.is_file() and cand.stat().st_size <= max_bytes:
                    self.copy_file_clean(cand, out_dir / "assets" / "img" / cand.name)
                    chosen_rel = f"assets/img/{cand.name}"
                    break
            map_rel_by_slug[ds_slug] = chosen_rel

        samples_map_rel: Optional[str] = None
        for fname in ("05_map_samples.png", "05_map_samples.svg"):
            cand = datarade_dir / "assets" / fname
            if cand.is_file() and cand.stat().st_size <= max_bytes:
                self.copy_file_clean(cand, out_dir / "assets" / "img" / cand.name)
                samples_map_rel = f"assets/img/{cand.name}"
                break

        legal_entries: List[Dict[str, Any]] = []
        for doc in catalog["legal_documents"]:
            src_legal = self.resolve_confined_subpath(
                datarade_dir / "legal", str(doc["source_legal_filename"]), "source_legal_filename", single_filename=True,
            )
            if not src_legal.is_file():
                raise FileNotFoundError(f"[BUILDER-SITE-02] Missing upstream legal file: '{src_legal.as_posix()}'.")
            dst_legal = self.resolve_confined_subpath(out_dir, str(doc["datarade_raw_rel_path"]), "datarade_raw_rel_path")
            raw_text = src_legal.read_text(encoding="utf-8")
            self.atomic_write_text(dst_legal, raw_text, check_hygiene=True)
            legal_entries.append({**doc, "raw_text": raw_text})

        return {"map_rel_by_slug": map_rel_by_slug, "samples_map_rel": samples_map_rel, "legal_entries": legal_entries}

    def _copy_and_rewrite_mini_portal(
        self: Any, datarade_dir: Path, entry_cfg: Mapping[str, Any], out_dir: Path,
        portal_kind: str, portal_link_map: Mapping[str, str],
    ) -> List[str]:
        """2. Copies a FREE_SAMPLE or PRO_FULL mini-portal (HTML/CSS/JS/SVG/.txt QA only, 0 Parquet) and rewrites links."""
        breadcrumb_mode = "public_free_sample" if portal_kind == "free_sample" else "public_pro_full"
        return copy_and_rewrite_mini_portal(
            datarade_dir=datarade_dir, entry_cfg=entry_cfg, out_dir=out_dir, portal_kind=portal_kind,
            copy_file=self.copy_file_clean, write_text=self.atomic_write_text,
            breadcrumb_mode=breadcrumb_mode, portal_link_map=portal_link_map,
            public_base_url=str(self.config["site.base_url"]).rstrip("/"), strip_private_css=True,
        )

    def _render_public_jinja_pages(
        self: Any, ctx: Mapping[str, Any], assets_info: Mapping[str, Any], out_dir: Path,
    ) -> List[str]:
        """3. Renders all Jinja2 EN HTML pages, CNAME, README.md, robots.txt, and sitemap.xml."""
        tpl_dir = self.resolve_path(str(self.config["paths.templates_dir"]))
        env = jinja2.Environment(
            loader=jinja2.FileSystemLoader(tpl_dir.as_posix()),
            autoescape=jinja2.select_autoescape(["html", "xml"]),
            undefined=jinja2.StrictUndefined,
            keep_trailing_newline=True,
        )
        site_keys = ("domain", "base_url", "brand_name", "brand_short", "contact_email", "linkedin_url", "location_label", "copyright_year")
        site_cfg = {k: str(self.config[f"site.{k}"]).rstrip("/") if k == "base_url" else str(self.config[f"site.{k}"]) for k in site_keys}
        release_ctx = {
            "catalog_version": str(self.config["sources.release_id"]),
            "drop_date": str(ctx["release_manifest"].get("drop_date", "UNKNOWN")),
        }
        catalog, metrics = ctx["catalog"], ctx["territory_metrics"]
        samples_view: List[Dict[str, Any]] = [
            {
                **sm,
                "slug": self.validate_safe_slug(str(sm["slug"]), "public_samples.slug"),
                "res12_display": self.format_compact_count(int(metrics[str(sm["territory_slug"])]["res12_cells"])),
                "res9_display": self.format_compact_count(int(metrics[str(sm["territory_slug"])]["res9_cells"])),
            }
            for sm in catalog["public_samples"]
        ]
        samples_by_territory = {str(sm["territory_slug"]): sm for sm in samples_view}
        default_sample: Optional[Dict[str, Any]] = samples_view[0] if samples_view else None
        routing_index = ctx.get("routing_index", {})
        datasets_view: List[Dict[str, Any]] = [
            {
                **ds, "slug": (ds_slug := self.validate_safe_slug(str(ds["slug"]), "public_datasets.slug")),
                "map_img_rel": assets_info["map_rel_by_slug"][ds_slug],
                "paired_sample": samples_by_territory.get(
                    str(routing_index.get(str(ds["route_id"]), {}).get("sample_territory_slug", "")).strip(),
                    default_sample,
                ),
                "res12_display": self.format_compact_count(int(metrics[str(ds["territory_slug"])]["res12_cells"])),
                "res9_display": self.format_compact_count(int(metrics[str(ds["territory_slug"])]["res9_cells"])),
                "zstd_mb_display": f"{float(metrics[str(ds['territory_slug'])]['total_zstd_mb']):.1f} MB",
            }
            for ds in catalog["public_datasets"]
        ]
        corr_m = metrics["benelux_fr_de_corridor"]
        base_ctx: Dict[str, Any] = {
            "site": site_cfg, "site_meta": catalog["site_meta"], "release": release_ctx,
            "kpis": {
                "res12_display": self.format_compact_count(int(corr_m["res12_cells"])),
                "res9_display": self.format_compact_count(int(corr_m["res9_cells"])),
                "gtfs_operators_display": f"{int(ctx['gtfs_operators_count'])} GTFS",
            },
            "public_datasets": datasets_view, "public_samples": samples_view,
            "legal_documents": assets_info["legal_entries"], "samples_map_img_rel": assets_info["samples_map_rel"],
        }
        raw_drop_date = str(ctx["release_manifest"].get("drop_date", "")).strip()
        lastmod = (
            raw_drop_date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_drop_date)
            else datetime.now(timezone.utc).strftime("%Y-%m-%d")
        )
        sitemap_urls: List[Dict[str, str]] = []
        rendered_pages: List[str] = []
        home_crumb = {"label": "Home", "href": "index.html"}

        for lg in assets_info["legal_entries"]:
            self.resolve_confined_subpath(out_dir, str(lg["html_page_rel_path"]), "html_page_rel_path")

        page_jobs: List[Dict[str, Any]] = [
            {
                "tpl": "index.html", "out": "index.html", "pfx": "", "nav": "home", "prio": "1.0", "extra": {}, "crumbs": [],
                "title": str(catalog["site_meta"]["default_title"]), "desc": str(catalog["site_meta"]["default_description"]),
            },
            {
                "tpl": "datasets_index.html", "out": "datasets/index.html", "pfx": "../", "nav": "datasets", "prio": "0.9", "extra": {},
                "title": "Commercial Datasets — iSolutions For You!",
                "desc": "Explore 3 flagship Benelux & border H3 Res 12 and Res 9 geospatial datasets.",
                "crumbs": [home_crumb, {"label": "Datasets", "href": None}],
            },
            *[
                {
                    "tpl": "dataset_detail.html", "out": f"datasets/{d['slug']}/index.html", "pfx": "../../", "nav": "datasets", "prio": "0.9",
                    "title": f"{d['page_title']} — iSolutions For You!", "desc": str(d["meta_description"]), "extra": {"dataset": d},
                    "crumbs": [home_crumb, {"label": "Datasets", "href": "datasets/index.html"}, {"label": str(d["title"]), "href": None}],
                }
                for d in datasets_view
            ],
            {
                "tpl": "samples_index.html", "out": "samples/index.html", "pfx": "../", "nav": "samples", "prio": "0.8", "extra": {},
                "title": "Free Sample Mini-Portals — iSolutions For You!",
                "desc": "Inspect Brussels Uccle and Arlon-Luxembourg H3 Res 12 & Res 9 free samples.",
                "crumbs": [home_crumb, {"label": "Free Samples", "href": None}],
            },
            {
                "tpl": "legal_index.html", "out": "legal/index.html", "pfx": "../", "nav": "legal", "prio": "0.5", "extra": {},
                "title": "Legal, Attribution & Privacy — iSolutions For You!",
                "desc": "Open data attributions, direct B2B EULA, and 0 PII GDPR compliance statement.",
                "crumbs": [home_crumb, {"label": "Legal & Privacy", "href": None}],
            },
            *[
                {
                    "tpl": "legal_detail.html", "out": str(lg["html_page_rel_path"]), "pfx": "../../", "nav": "legal", "prio": "0.4",
                    "title": f"{lg['title']} — iSolutions For You!", "desc": str(lg["short_summary"]), "extra": {"legal_doc": lg},
                    "crumbs": [home_crumb, {"label": "Legal & Privacy", "href": "legal/index.html"}, {"label": str(lg["title"]), "href": None}],
                }
                for lg in assets_info["legal_entries"]
            ],
        ]

        for job in page_jobs:
            rel_out = str(job["out"])
            url_suffix = "" if rel_out == "index.html" else rel_out.replace("index.html", "")
            canon = f"{site_cfg['base_url']}/{url_suffix}".rstrip("/") + "/"
            html_out = env.get_template(str(job["tpl"])).render(
                **base_ctx, **job["extra"], root_prefix=job["pfx"], active_nav=job["nav"],
                page_title=job["title"], meta_description=job["desc"], canonical_url=canon, breadcrumbs=job["crumbs"],
            )
            self.atomic_write_text(out_dir / rel_out, html_out, check_hygiene=True)
            rendered_pages.append(rel_out)
            sitemap_urls.append({"loc": canon, "lastmod": lastmod, "priority": str(job["prio"])})

        sitemap_urls.extend({"loc": f"{site_cfg['base_url']}/datasets/{d['slug']}/portal/", "lastmod": lastmod, "priority": "0.8"} for d in datasets_view)
        sitemap_urls.extend({"loc": f"{site_cfg['base_url']}/samples/{s['slug']}/", "lastmod": lastmod, "priority": "0.7"} for s in samples_view)
        readme_body = (
            f"# isfyou-site\n\nPublic static portal for `{site_cfg['domain']}` "
            f"(generated by `isfyou-builder`, release `{release_ctx['catalog_version']}`).\n"
        )
        self.atomic_write_text(out_dir / "CNAME", f"{site_cfg['domain']}\n", check_hygiene=False)
        self.atomic_write_text(out_dir / "README.md", readme_body, check_hygiene=True)
        self.atomic_write_text(out_dir / "robots.txt", env.get_template("robots.txt").render(site=site_cfg), check_hygiene=True)
        self.atomic_write_text(out_dir / "sitemap.xml", env.get_template("sitemap.xml").render(sitemap_urls=sitemap_urls), check_hygiene=True)
        return rendered_pages

    def build_public_site(self: Any, upstream_ctx: Mapping[str, Any]) -> Dict[str, Any]:
        """4. Rebuilds data/isfyou-builder/dist/public/ atomically from scratch with zero private artifacts."""
        out_dir = self.assert_confined_output_dir(
            self.resolve_path(str(self.config["paths.public_dist_dir"])),
            "paths.public_dist_dir",
        )
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        datarade_dir, catalog = upstream_ctx["paths"]["datarade_dir"], upstream_ctx["catalog"]
        assets_info = self._copy_static_and_legal_assets(datarade_dir, catalog, out_dir)
        rendered_pages = self._render_public_jinja_pages(upstream_ctx, assets_info, out_dir)
        portal_link_map: Dict[str, str] = {}
        for entry in (*catalog["public_samples"], *catalog["public_datasets"]):
            src_sub = str(entry["source_portal_subpath"]).strip()
            if not src_sub.startswith("docs/portal/"):
                raise ValueError(f"[BUILDER-BUILD-03] Mini-portal source_portal_subpath must start with 'docs/portal/': '{src_sub}'.")
            portal_link_map[src_sub[len("docs/portal/"):]] = Path(str(entry["portal_entry_rel"]).strip()).parent.as_posix()
        sample_pages = [
            p for sm in catalog["public_samples"]
            for p in self._copy_and_rewrite_mini_portal(datarade_dir, sm, out_dir, "free_sample", portal_link_map)
        ]
        dataset_portal_pages = [
            p for ds in catalog["public_datasets"]
            for p in self._copy_and_rewrite_mini_portal(datarade_dir, ds, out_dir, "public", portal_link_map)
        ]
        return {
            "public_dist_dir": out_dir.as_posix(), "rendered_pages_count": len(rendered_pages),
            "sample_pages_count": len(sample_pages), "dataset_portal_pages_count": len(dataset_portal_pages),
            "total_files_count": sum(1 for p in out_dir.rglob("*") if p.is_file()),
        }
