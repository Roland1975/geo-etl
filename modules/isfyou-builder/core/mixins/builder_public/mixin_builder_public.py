# core/mixins/builder_public/mixin_builder_public.py

from datetime import datetime, timezone
import html
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional
import jinja2

_BREADCRUMB_RE = re.compile(r'<nav class="breadcrumb"[^>]*>.*?</nav>', re.IGNORECASE | re.DOTALL)
_EULA_LINK_RE = re.compile(r"(?:\.\./){4,5}legal/DIRECT_B2B_EULA_TEMPLATE\.md")
_PARENT_INDEX_HREF_RE = re.compile(r'href="(\.\./(?:\.\./){0,2}index\.html)"')
_PORTAL_SKU_BY_KIND: Mapping[str, str] = {"free_sample": "FREE_SAMPLE", "public": "PRO_FULL"}
_PARENT_LINK_MAPS: Mapping[str, Mapping[str, str]] = {
    "free_sample": {
        "../../../index.html": "../../index.html",
        "../../index.html": "../index.html",
        "../index.html": "../index.html",
    },
    "public": {
        "../../../index.html": "../../../index.html",
        "../../index.html": "../../index.html",
        "../index.html": "../index.html",
    },
}


class BuilderPublicMixin:
    """[BUILDER-SITE-02] [BUILDER-BUILD-03] Generates the multi-page EN public site into data/isfyou-builder/dist/public/."""

    def _copy_static_and_legal_assets(
        self: Any, datarade_dir: Path, catalog: Mapping[str, Any], out_dir: Path,
    ) -> Dict[str, Any]:
        """1. Copies CSS/JS/logo, lightweight coverage maps, and exact Datarade legal files into dist/public/."""
        static_dir = self.resolve_path(str(self.config["paths.static_assets_dir"]))
        if not static_dir.is_dir():
            raise FileNotFoundError(f"[BUILDER-SITE-02] Missing static assets directory: '{static_dir.as_posix()}'.")
        max_bytes = int(self.config["public_scope.max_public_asset_bytes"])
        for sub in ("css", "js", "img"):
            src_sub = static_dir / sub
            if not src_sub.is_dir():
                continue
            for item in sorted(src_sub.rglob("*")):
                if not item.is_file():
                    continue
                if item.stat().st_size > max_bytes:
                    raise ValueError(f"[BUILDER-SITE-02] Static asset '{item.name}' exceeds max_public_asset_bytes ({max_bytes}).")
                self.copy_file_clean(item, out_dir / "assets" / sub / item.relative_to(src_sub))

        map_rel_by_slug: Dict[str, Optional[str]] = {}
        for ds in catalog["public_datasets"]:
            chosen_rel: Optional[str] = None
            for key in ("map_png_source", "map_svg_source"):
                cand = datarade_dir / str(ds[key])
                if cand.is_file() and cand.stat().st_size <= max_bytes:
                    self.copy_file_clean(cand, out_dir / "assets" / "img" / cand.name)
                    chosen_rel = f"assets/img/{cand.name}"
                    break
            map_rel_by_slug[str(ds["slug"])] = chosen_rel

        samples_map_rel: Optional[str] = None
        for fname in ("05_map_samples.png", "05_map_samples.svg"):
            cand = datarade_dir / "assets" / fname
            if cand.is_file() and cand.stat().st_size <= max_bytes:
                self.copy_file_clean(cand, out_dir / "assets" / "img" / cand.name)
                samples_map_rel = f"assets/img/{cand.name}"
                break

        legal_entries: List[Dict[str, Any]] = []
        for doc in catalog["legal_documents"]:
            src_legal = datarade_dir / "legal" / str(doc["source_legal_filename"])
            if not src_legal.is_file():
                raise FileNotFoundError(f"[BUILDER-SITE-02] Missing upstream legal file: '{src_legal.as_posix()}'.")
            raw_text = src_legal.read_text(encoding="utf-8")
            self.atomic_write_text(out_dir / str(doc["datarade_raw_rel_path"]), raw_text, check_hygiene=True)
            legal_entries.append({**doc, "raw_text": raw_text})

        return {"map_rel_by_slug": map_rel_by_slug, "samples_map_rel": samples_map_rel, "legal_entries": legal_entries}

    def _copy_and_rewrite_mini_portal(
        self: Any,
        datarade_dir: Path,
        entry_cfg: Mapping[str, Any],
        out_dir: Path,
        portal_kind: str,
        portal_link_map: Mapping[str, str],
    ) -> List[str]:
        """2. Copies a FREE_SAMPLE or PRO_FULL mini-portal (HTML/CSS/JS/SVG/.txt QA only, 0 Parquet) and rewrites links."""
        if portal_kind not in _PORTAL_SKU_BY_KIND:
            raise ValueError(f"[BUILDER-BUILD-03] Unsupported public mini-portal kind: '{portal_kind}'.")
        slug, t_slug, r_id, title, sku_id = (
            str(entry_cfg["slug"]).strip(), str(entry_cfg["territory_slug"]).strip(),
            str(entry_cfg["route_id"]).strip(), str(entry_cfg["title"]).strip(),
            str(entry_cfg["sku_id"]).strip(),
        )
        expected_sku = _PORTAL_SKU_BY_KIND[portal_kind]
        if "PRIVATE" in sku_id.upper() or sku_id != expected_sku:
            raise ValueError(
                f"[BUILDER-BUILD-03] Forbidden or mismatched sku_id '{sku_id}' for portal_kind '{portal_kind}' (expected '{expected_sku}')."
            )
        portal_entry_rel = str(entry_cfg["portal_entry_rel"]).strip()
        entry_rel_p = Path(portal_entry_rel)
        if not portal_entry_rel or entry_rel_p.is_absolute() or ".." in entry_rel_p.parts or entry_rel_p.name != "index.html":
            raise ValueError(f"[BUILDER-BUILD-03] Unsafe or invalid portal_entry_rel '{portal_entry_rel}' for '{slug}'.")
        src_subpath = str(entry_cfg["source_portal_subpath"]).strip()
        src_sub_p = Path(src_subpath)
        if not src_subpath or src_sub_p.is_absolute() or ".." in src_sub_p.parts:
            raise ValueError(f"[BUILDER-BUILD-03] Unsafe source_portal_subpath '{src_subpath}' for '{slug}'.")

        src_portal_root = datarade_dir / "docs" / "portal"
        src_portal_dir = datarade_dir / src_sub_p
        if not src_portal_dir.is_dir():
            raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream mini-portal directory: '{src_portal_dir.as_posix()}'.")
        dst_rel_dir = entry_rel_p.parent
        depth = len(dst_rel_dir.parts)
        if depth < 1:
            raise ValueError(f"[BUILDER-BUILD-03] Invalid mini-portal depth for '{portal_entry_rel}'.")
        root_prefix = "../" * depth
        dst_portal_dir = (out_dir / dst_rel_dir).resolve()
        if not dst_portal_dir.is_relative_to(out_dir.resolve()):
            raise ValueError(f"[BUILDER-BUILD-03] Mini-portal destination escapes public dist root: '{portal_entry_rel}'.")
        dst_portal_dir.mkdir(parents=True, exist_ok=True)

        for asset_name in ("style.css", "interactive_map.js"):
            if (src_portal_root / asset_name).is_file():
                self.copy_file_clean(src_portal_root / asset_name, dst_portal_dir / asset_name)
        if (src_portal_root / "assets").is_dir():
            for svg_f in sorted((src_portal_root / "assets").glob(f"{r_id}_*.svg")):
                self.copy_file_clean(svg_f, dst_portal_dir / "assets" / svg_f.name)
        src_qa_dir = datarade_dir / "data" / portal_kind / t_slug / sku_id
        if src_qa_dir.is_dir():
            for txt_f in sorted(src_qa_dir.glob("*.txt")):
                self.copy_file_clean(txt_f, dst_portal_dir / "qa" / txt_f.name)

        qa_re = re.compile(rf"(?:\.\./){{4,5}}data/{re.escape(portal_kind)}/{re.escape(t_slug)}/{re.escape(sku_id)}/")
        eula_target = f"{root_prefix}data/eula/DIRECT_B2B_EULA_TEMPLATE.md"
        parent_map = _PARENT_LINK_MAPS[portal_kind]
        esc_title = html.escape(title)
        written_rel_pages: List[str] = []
        for html_f in sorted(src_portal_dir.glob("*.html")):
            rewritten = (
                html_f.read_text(encoding="utf-8")
                .replace("../../../style.css", "style.css")
                .replace("../../../interactive_map.js", "interactive_map.js")
                .replace("../../../assets/", "assets/")
            )
            rewritten = qa_re.sub("qa/", rewritten)
            rewritten = _EULA_LINK_RE.sub(eula_target, rewritten)
            for src_sub, dst_sub in portal_link_map.items():
                rewritten = rewritten.replace(f"../../../{src_sub}/", f"{root_prefix}{dst_sub}/")
            rewritten = _PARENT_INDEX_HREF_RE.sub(lambda m: f'href="{parent_map[m.group(1)]}"', rewritten)
            if portal_kind == "free_sample":
                tail = (
                    f'<span class="crumb-current">{esc_title}</span>'
                    if html_f.name == "index.html"
                    else f'<a href="index.html">{esc_title}</a><span class="sep">/</span><span class="crumb-current">{html.escape(html_f.stem)}</span>'
                )
                crumb_html = (
                    '<nav class="breadcrumb" aria-label="Breadcrumb">'
                    '<a href="../../index.html">Home</a><span class="sep">/</span>'
                    f'<a href="../index.html">Free Samples</a><span class="sep">/</span>{tail}</nav>'
                )
            else:
                tail = (
                    '<span class="crumb-current">Interactive Mini-Portal</span>'
                    if html_f.name == "index.html"
                    else f'<a href="index.html">Interactive Mini-Portal</a><span class="sep">/</span><span class="crumb-current">{html.escape(html_f.stem)}</span>'
                )
                crumb_html = (
                    '<nav class="breadcrumb" aria-label="Breadcrumb">'
                    '<a href="../../../index.html">Home</a><span class="sep">/</span>'
                    '<a href="../../index.html">Datasets</a><span class="sep">/</span>'
                    f'<a href="../index.html">{esc_title}</a><span class="sep">/</span>{tail}</nav>'
                )
            rewritten = _BREADCRUMB_RE.sub(lambda _m: crumb_html, rewritten, count=1)
            self.atomic_write_text(dst_portal_dir / html_f.name, rewritten, check_hygiene=True)
            written_rel_pages.append(f"{dst_rel_dir.as_posix()}/{html_f.name}")
        if portal_entry_rel not in written_rel_pages:
            raise FileNotFoundError(
                f"[BUILDER-BUILD-03] Mini-portal '{slug}' ({portal_kind}) did not produce '{portal_entry_rel}'."
            )
        return written_rel_pages

    def _render_public_jinja_pages(
        self: Any, ctx: Mapping[str, Any], assets_info: Mapping[str, Any], out_dir: Path,
    ) -> List[str]:
        """3. Renders all Jinja2 EN HTML pages, CNAME, README.md, robots.txt, and sitemap.xml."""
        tpl_dir = self.resolve_path(str(self.config["paths.templates_dir"]))
        env = jinja2.Environment(
            loader=jinja2.FileSystemLoader(tpl_dir.as_posix()),
            autoescape=jinja2.select_autoescape(["html", "xml"]),
            undefined=jinja2.StrictUndefined,
        )
        site_cfg = {
            k: str(self.config[f"site.{k}"]).rstrip("/") if k == "base_url" else str(self.config[f"site.{k}"])
            for k in ("domain", "base_url", "brand_name", "brand_short", "contact_email", "linkedin_url", "location_label", "copyright_year")
        }
        release_ctx = {
            "catalog_version": str(self.config["sources.release_id"]),
            "drop_date": str(ctx["release_manifest"].get("drop_date", "UNKNOWN")),
        }
        catalog, metrics = ctx["catalog"], ctx["territory_metrics"]
        datasets_view: List[Dict[str, Any]] = [
            {
                **ds,
                "res12_display": self.format_compact_count(int(metrics[str(ds["territory_slug"])]["res12_cells"])),
                "res9_display": self.format_compact_count(int(metrics[str(ds["territory_slug"])]["res9_cells"])),
                "zstd_mb_display": f"{float(metrics[str(ds['territory_slug'])]['total_zstd_mb']):.1f} MB",
                "map_img_rel": assets_info["map_rel_by_slug"][str(ds["slug"])],
            }
            for ds in catalog["public_datasets"]
        ]
        samples_view: List[Dict[str, Any]] = [
            {
                **sm,
                "res12_display": self.format_compact_count(int(metrics[str(sm["territory_slug"])]["res12_cells"])),
                "res9_display": self.format_compact_count(int(metrics[str(sm["territory_slug"])]["res9_cells"])),
            }
            for sm in catalog["public_samples"]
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
        lastmod = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        sitemap_urls: List[Dict[str, str]] = []
        rendered_pages: List[str] = []

        page_jobs: List[Dict[str, Any]] = [
            {"tpl": "index.html", "out": "index.html", "pfx": "", "nav": "home", "title": str(catalog["site_meta"]["default_title"]), "desc": str(catalog["site_meta"]["default_description"]), "crumbs": [], "prio": "1.0", "extra": {}},
            {"tpl": "datasets_index.html", "out": "datasets/index.html", "pfx": "../", "nav": "datasets", "title": "Commercial Datasets — iSolutions For You!", "desc": "Explore 3 flagship Benelux & border H3 Res 12 and Res 9 geospatial datasets.", "crumbs": [{"label": "Home", "href": "index.html"}, {"label": "Datasets", "href": None}], "prio": "0.9", "extra": {}},
            *[{"tpl": "dataset_detail.html", "out": f"datasets/{d['slug']}/index.html", "pfx": "../../", "nav": "datasets", "title": f"{d['page_title']} — iSolutions For You!", "desc": str(d["meta_description"]), "crumbs": [{"label": "Home", "href": "index.html"}, {"label": "Datasets", "href": "datasets/index.html"}, {"label": str(d["title"]), "href": None}], "prio": "0.9", "extra": {"dataset": d}} for d in datasets_view],
            {"tpl": "samples_index.html", "out": "samples/index.html", "pfx": "../", "nav": "samples", "title": "Free Sample Mini-Portals — iSolutions For You!", "desc": "Inspect Brussels Uccle and Arlon-Luxembourg H3 Res 12 & Res 9 free samples.", "crumbs": [{"label": "Home", "href": "index.html"}, {"label": "Free Samples", "href": None}], "prio": "0.8", "extra": {}},
            {"tpl": "legal_index.html", "out": "legal/index.html", "pfx": "../", "nav": "legal", "title": "Legal, Attribution & Privacy — iSolutions For You!", "desc": "Open data attributions, direct B2B EULA, and 0 PII GDPR compliance statement.", "crumbs": [{"label": "Home", "href": "index.html"}, {"label": "Legal & Privacy", "href": None}], "prio": "0.5", "extra": {}},
            *[{"tpl": "legal_detail.html", "out": str(lg["html_page_rel_path"]), "pfx": "../../", "nav": "legal", "title": f"{lg['title']} — iSolutions For You!", "desc": str(lg["short_summary"]), "crumbs": [{"label": "Home", "href": "index.html"}, {"label": "Legal & Privacy", "href": "legal/index.html"}, {"label": str(lg["title"]), "href": None}], "prio": "0.4", "extra": {"legal_doc": lg}} for lg in assets_info["legal_entries"]],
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

        for ds_v in datasets_view:
            sitemap_urls.append({"loc": f"{site_cfg['base_url']}/datasets/{ds_v['slug']}/portal/", "lastmod": lastmod, "priority": "0.8"})
        for sm_v in samples_view:
            sitemap_urls.append({"loc": f"{site_cfg['base_url']}/samples/{sm_v['slug']}/", "lastmod": lastmod, "priority": "0.7"})

        self.atomic_write_text(out_dir / "CNAME", f"{site_cfg['domain']}\n", check_hygiene=False)
        self.atomic_write_text(out_dir / "README.md", f"# isfyou-site\n\nPublic static portal for `{site_cfg['domain']}` (generated by `isfyou-builder`, release `{release_ctx['catalog_version']}`).\n", check_hygiene=True)
        self.atomic_write_text(out_dir / "robots.txt", env.get_template("robots.txt").render(site=site_cfg), check_hygiene=True)
        self.atomic_write_text(out_dir / "sitemap.xml", env.get_template("sitemap.xml").render(sitemap_urls=sitemap_urls), check_hygiene=True)
        return rendered_pages

    def build_public_site(self: Any, upstream_ctx: Mapping[str, Any]) -> Dict[str, Any]:
        """4. Rebuilds data/isfyou-builder/dist/public/ atomically from scratch with zero private artifacts."""
        out_dir = self.resolve_path(str(self.config["paths.public_dist_dir"]))
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        datarade_dir: Path = upstream_ctx["paths"]["datarade_dir"]
        catalog = upstream_ctx["catalog"]
        assets_info = self._copy_static_and_legal_assets(datarade_dir, catalog, out_dir)
        rendered_pages = self._render_public_jinja_pages(upstream_ctx, assets_info, out_dir)
        portal_link_map: Dict[str, str] = {}
        for entry in (*catalog["public_samples"], *catalog["public_datasets"]):
            src_sub = str(entry["source_portal_subpath"]).strip()
            if not src_sub.startswith("docs/portal/"):
                raise ValueError(
                    f"[BUILDER-BUILD-03] Mini-portal source_portal_subpath must start with 'docs/portal/': '{src_sub}'."
                )
            portal_link_map[src_sub[len("docs/portal/"):]] = Path(str(entry["portal_entry_rel"]).strip()).parent.as_posix()
        sample_pages: List[str] = []
        for sm in catalog["public_samples"]:
            sample_pages.extend(
                self._copy_and_rewrite_mini_portal(datarade_dir, sm, out_dir, "free_sample", portal_link_map)
            )
        dataset_portal_pages: List[str] = []
        for ds in catalog["public_datasets"]:
            dataset_portal_pages.extend(
                self._copy_and_rewrite_mini_portal(datarade_dir, ds, out_dir, "public", portal_link_map)
            )
        total_files = sum(1 for p in out_dir.rglob("*") if p.is_file())
        return {
            "public_dist_dir": out_dir.as_posix(),
            "rendered_pages_count": len(rendered_pages),
            "sample_pages_count": len(sample_pages),
            "dataset_portal_pages_count": len(dataset_portal_pages),
            "total_files_count": total_files,
        }
