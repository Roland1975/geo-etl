# core/mini_portal_rewriter.py
"""[BUILDER-BUILD-03] [BUILDER-SITE-02] Mini-portal HTML/CSS rewriting, breadcrumb, and SEO injection helpers."""

import html
from pathlib import Path
import re
from typing import Any, Callable, List, Mapping, Optional

BREADCRUMB_RE = re.compile(r'<nav class="breadcrumb"[^>]*>.*?</nav>', re.IGNORECASE | re.DOTALL)
EULA_LINK_RE = re.compile(r"(?:\.\./){4,5}legal/DIRECT_B2B_EULA_TEMPLATE\.md")
PARENT_INDEX_HREF_RE = re.compile(r'href="(\.\./(?:\.\./){0,2}index\.html)"')
HEAD_CLOSE_RE = re.compile(r"</head>", re.IGNORECASE)
META_DESCRIPTION_RE = re.compile(r'<meta\s+name=["\']description["\']', re.IGNORECASE)
CANONICAL_LINK_RE = re.compile(r'<link\s+rel=["\']canonical["\']', re.IGNORECASE)
PRIVATE_BADGE_CSS_RE = re.compile(r"\.badge-private\s*\{[^}]*\}", re.IGNORECASE)

PORTAL_SKU_BY_KIND: Mapping[str, str] = {"free_sample": "FREE_SAMPLE", "public": "PRO_FULL"}
PUBLIC_PARENT_LINK_MAPS: Mapping[str, Mapping[str, str]] = {
    "free_sample": {"../../../index.html": "../../index.html", "../../index.html": "../index.html", "../index.html": "../index.html"},
    "public": {"../../../index.html": "../../../index.html", "../../index.html": "../../index.html", "../index.html": "../index.html"},
}
DATARADE_PARENT_LINK_MAP: Mapping[str, str] = {
    "../../../index.html": "../../listings/README.md", "../../index.html": "../../listings/README.md", "../index.html": "index.html",
}


def strip_private_badge_css(css_text: str) -> str:
    """Strip the unused .badge-private CSS rule while preserving public and free-sample badge rules."""
    return PRIVATE_BADGE_CSS_RE.sub("", css_text)


def build_mini_portal_breadcrumb(mode: str, html_name: str, html_stem: str, title: str) -> str:
    """Build exact mini-portal navigation breadcrumb HTML for public or Datarade modes."""
    esc_title, esc_stem, is_idx = html.escape(title), html.escape(html_stem), html_name == "index.html"
    sep = '<span class="sep" aria-hidden="true">/</span>'
    lbl = "Interactive Mini-Portal" if mode == "public_pro_full" else esc_title
    tail = f'<span class="crumb-current" aria-current="page">{lbl}</span>' if is_idx else (
        f'<a href="index.html">{lbl}</a>{sep}<span class="crumb-current" aria-current="page">{esc_stem}</span>'
    )
    if mode == "public_pro_full":
        return (
            f'<nav class="breadcrumb" aria-label="Breadcrumb"><a href="../../../index.html">Home</a>{sep}'
            f'<a href="../../index.html">Datasets</a>{sep}<a href="../index.html">{esc_title}</a>{sep}{tail}</nav>'
        )
    if mode == "public_free_sample":
        return (
            f'<nav class="breadcrumb" aria-label="Breadcrumb"><a href="../../index.html">Home</a>'
            f'{sep}<a href="../index.html">Free Samples</a>{sep}{tail}</nav>'
        )
    if mode == "datarade_free_sample":
        return f'<nav class="breadcrumb" aria-label="Breadcrumb"><a href="../../listings/README.md">Datarade Kit</a>{sep}{tail}</nav>'
    raise ValueError(f"[BUILDER-BUILD-03] Unsupported mini-portal breadcrumb mode: '{mode}'.")


def inject_mini_portal_seo(
    html_text: str,
    html_name: str,
    html_stem: str,
    dst_rel_dir: Path,
    entry_cfg: Mapping[str, Any],
    expected_sku: str,
    public_base_url: str,
) -> str:
    """Idempotently inject meta description and canonical link tags before </head> in mini-portal HTML."""
    if HEAD_CLOSE_RE.search(html_text) is None:
        raise ValueError(
            f"[BUILDER-BUILD-03] Missing </head> tag in mini-portal HTML '{dst_rel_dir.as_posix()}/{html_name}'."
        )
    base = public_base_url.rstrip("/")
    rel_dir = dst_rel_dir.as_posix().strip("/")
    canonical_url = f"{base}/{rel_dir}/" if html_name == "index.html" else f"{base}/{rel_dir}/{html_name}"
    title = str(entry_cfg["title"]).strip()
    summary = str(entry_cfg.get("meta_description") or entry_cfg.get("short_summary") or "").strip()
    if html_name == "index.html":
        description = (
            f"Interactive {expected_sku} mini-portal for {title} — {summary}"
            if summary
            else f"Interactive {expected_sku} mini-portal for {title} (H3 Res 12 & Res 9, OGC:CRS84, 0 PII)."
        )
    else:
        description = (
            f"{html_stem} table documentation and QA profile for {title} "
            f"({expected_sku} H3 mini-portal, OGC:CRS84, 0 PII)."
        )
    tags: List[str] = []
    if META_DESCRIPTION_RE.search(html_text) is None:
        tags.append(f'<meta name="description" content="{html.escape(description, quote=True)}">')
    if CANONICAL_LINK_RE.search(html_text) is None:
        tags.append(f'<link rel="canonical" href="{html.escape(canonical_url, quote=True)}">')
    if not tags:
        return html_text
    injected = "".join(tags)
    return HEAD_CLOSE_RE.sub(lambda m: f"{injected}{m.group(0)}", html_text, count=1)


def copy_and_rewrite_mini_portal(
    datarade_dir: Path, entry_cfg: Mapping[str, Any], out_dir: Path, portal_kind: str,
    copy_file: Callable[[Path, Path], Path], write_text: Callable[[Path, str, bool], Path],
    breadcrumb_mode: str, portal_link_map: Optional[Mapping[str, str]] = None,
    parent_link_map: Optional[Mapping[str, str]] = None, eula_target: Optional[str] = None,
    dst_rel_override: Optional[str] = None, public_base_url: Optional[str] = None,
    strip_private_css: bool = False,
) -> List[str]:
    """Copy a FREE_SAMPLE or PRO_FULL mini-portal (HTML/CSS/JS/SVG/.txt QA only) and rewrite links."""
    if portal_kind not in PORTAL_SKU_BY_KIND:
        raise ValueError(f"[BUILDER-BUILD-03] Unsupported public mini-portal kind: '{portal_kind}'.")
    slug, t_slug = str(entry_cfg["slug"]).strip(), str(entry_cfg["territory_slug"]).strip()
    r_id, title, sku_id = str(entry_cfg["route_id"]).strip(), str(entry_cfg["title"]).strip(), str(entry_cfg["sku_id"]).strip()
    expected_sku = PORTAL_SKU_BY_KIND[portal_kind]
    if "PRIVATE" in sku_id.upper() or sku_id != expected_sku:
        raise ValueError(
            f"[BUILDER-BUILD-03] Forbidden or mismatched sku_id '{sku_id}' for portal_kind '{portal_kind}' (expected '{expected_sku}')."
        )
    if dst_rel_override is None:
        portal_entry_rel, entry_rel_p = str(entry_cfg["portal_entry_rel"]).strip(), Path(str(entry_cfg["portal_entry_rel"]).strip())
        if not portal_entry_rel or entry_rel_p.is_absolute() or ".." in entry_rel_p.parts or entry_rel_p.name != "index.html":
            raise ValueError(f"[BUILDER-BUILD-03] Unsafe or invalid portal_entry_rel '{portal_entry_rel}' for '{slug}'.")
        dst_rel_dir = entry_rel_p.parent
    else:
        dst_rel_dir, portal_entry_rel = Path(dst_rel_override), f"{Path(dst_rel_override).as_posix()}/index.html"
    src_subpath, src_sub_p = str(entry_cfg["source_portal_subpath"]).strip(), Path(str(entry_cfg["source_portal_subpath"]).strip())
    if not src_subpath or src_sub_p.is_absolute() or ".." in src_sub_p.parts:
        raise ValueError(f"[BUILDER-BUILD-03] Unsafe source_portal_subpath '{src_subpath}' for '{slug}'.")
    src_portal_root, src_portal_dir = datarade_dir / "docs" / "portal", datarade_dir / src_sub_p
    if not src_portal_dir.is_dir():
        raise FileNotFoundError(f"[BUILDER-BUILD-03] Missing upstream mini-portal directory: '{src_portal_dir.as_posix()}'.")
    if (depth := len(dst_rel_dir.parts)) < 1:
        raise ValueError(f"[BUILDER-BUILD-03] Invalid mini-portal depth for '{portal_entry_rel}'.")
    root_prefix, dst_portal_dir = "../" * depth, (out_dir / dst_rel_dir).resolve()
    if not dst_portal_dir.is_relative_to(out_dir.resolve()):
        raise ValueError(f"[BUILDER-BUILD-03] Mini-portal destination escapes public dist root: '{portal_entry_rel}'.")
    dst_portal_dir.mkdir(parents=True, exist_ok=True)
    style_src = src_portal_root / "style.css"
    if style_src.is_file():
        if strip_private_css:
            write_text(dst_portal_dir / "style.css", strip_private_badge_css(style_src.read_text(encoding="utf-8")), True)
        else:
            copy_file(style_src, dst_portal_dir / "style.css")
    js_src = src_portal_root / "interactive_map.js"
    if js_src.is_file():
        copy_file(js_src, dst_portal_dir / "interactive_map.js")
    for src_dir_cand, glob_pat, sub_dst in (
        (src_portal_root / "assets", f"{r_id}_*.svg", "assets"),
        (datarade_dir / "data" / portal_kind / t_slug / sku_id, "*.txt", "qa"),
    ):
        if src_dir_cand.is_dir():
            for src_f in sorted(src_dir_cand.glob(glob_pat)):
                copy_file(src_f, dst_portal_dir / sub_dst / src_f.name)

    qa_re = re.compile(rf"(?:\.\./){{4,5}}data/{re.escape(portal_kind)}/{re.escape(t_slug)}/{re.escape(sku_id)}/")
    resolved_eula = eula_target if eula_target is not None else f"{root_prefix}data/eula/DIRECT_B2B_EULA_TEMPLATE.md"
    resolved_parent = parent_link_map if parent_link_map is not None else PUBLIC_PARENT_LINK_MAPS[portal_kind]
    clean_base_url = (public_base_url or "").strip()
    written_rel_pages: List[str] = []
    for html_f in sorted(src_portal_dir.glob("*.html")):
        rewritten = (
            html_f.read_text(encoding="utf-8").replace("../../../style.css", "style.css")
            .replace("../../../interactive_map.js", "interactive_map.js").replace("../../../assets/", "assets/")
        )
        rewritten = EULA_LINK_RE.sub(resolved_eula, qa_re.sub("qa/", rewritten))
        for src_sub, dst_sub in (portal_link_map or {}).items():
            rewritten = rewritten.replace(f"../../../{src_sub}/", f"{root_prefix}{dst_sub}/")
        rewritten = PARENT_INDEX_HREF_RE.sub(lambda m: f'href="{resolved_parent[m.group(1)]}"', rewritten)
        crumb_html = build_mini_portal_breadcrumb(breadcrumb_mode, html_f.name, html_f.stem, title)
        rewritten = BREADCRUMB_RE.sub(lambda _m: crumb_html, rewritten, count=1)
        if clean_base_url:
            rewritten = inject_mini_portal_seo(
                rewritten, html_f.name, html_f.stem, dst_rel_dir, entry_cfg, expected_sku, clean_base_url,
            )
        write_text(dst_portal_dir / html_f.name, rewritten, True)
        written_rel_pages.append(f"{dst_rel_dir.as_posix()}/{html_f.name}")
    if portal_entry_rel not in written_rel_pages:
        raise FileNotFoundError(f"[BUILDER-BUILD-03] Mini-portal '{slug}' ({portal_kind}) did not produce '{portal_entry_rel}'.")
    return written_rel_pages
