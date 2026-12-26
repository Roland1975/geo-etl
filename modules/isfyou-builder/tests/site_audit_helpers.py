# tests/site_audit_helpers.py
"""[BUILDER-SITE-02] [BUILDER-PUB-04] Shared site audit assertions and stdlib synthetic JPEG builder."""

from pathlib import Path
import re
import shutil
import struct
from typing import Any, List, Mapping, Set, Tuple
import xml.etree.ElementTree as ET
import pytest
import yaml

from core.portal_guards import (
    LOGO_MAX_BYTES, LOGO_MAX_RATIO, LOGO_MIN_HEIGHT, LOGO_MIN_RATIO, LOGO_MIN_WIDTH,
    LOGO_REL_PATH, audit_public_logo, parse_jpeg_dimensions,
)

JINJA_PAGES: Tuple[str, ...] = (
    "index.html", "datasets/index.html", "datasets/benelux-fr-de/index.html",
    "datasets/belgium-national/index.html", "datasets/luxembourg-greater-region/index.html",
    "samples/index.html", "legal/index.html", "legal/attribution/index.html",
    "legal/eula/index.html", "legal/privacy/index.html",
)
MAP_IMG_PAGES: Set[str] = {
    "datasets/benelux-fr-de/index.html", "datasets/belgium-national/index.html",
    "datasets/luxembourg-greater-region/index.html", "samples/index.html",
}


def build_synthetic_jpeg(width: int, height: int, sof_marker: int = 0xC0, min_bytes: int = 0) -> bytes:
    """Build a minimal valid JPEG payload with optional COM padding segments (<= 65,500 B each)."""
    sof_seg = bytes((0xFF, sof_marker)) + struct.pack(">HBHHBBBB", 11, 8, height, width, 1, 1, 0x11, 0)
    com_chunks: List[bytes] = []
    remaining = max(0, min_bytes - (4 + len(sof_seg)))
    while remaining > 0:
        data_len = min(65_496, max(0, remaining - 4))
        com_chunks.append(b"\xff\xfe" + struct.pack(">H", data_len + 2) + (b"\x00" * data_len))
        remaining -= 4 + data_len
    return b"\xff\xd8" + b"".join(com_chunks) + sof_seg + b"\xff\xd9"


def assert_public_logo_contract(pub_dir: Path) -> None:
    """Verify staged dist/public/assets/img/logo.jpeg obeys byte, SOF dimension, and aspect ratio limits."""
    logo_path = pub_dir / LOGO_REL_PATH
    assert logo_path.is_file(), f"Missing public logo: {LOGO_REL_PATH}"
    payload = logo_path.read_bytes()
    assert len(payload) <= LOGO_MAX_BYTES, f"Logo exceeds {LOGO_MAX_BYTES} B: {len(payload)} B"
    width, height = parse_jpeg_dimensions(payload, LOGO_REL_PATH)
    assert width >= LOGO_MIN_WIDTH and height >= LOGO_MIN_HEIGHT, f"Logo too small: {width}x{height}"
    assert LOGO_MIN_RATIO <= (width / height) <= LOGO_MAX_RATIO, f"Logo ratio out of bounds: {width / height:.4f}"
    assert audit_public_logo(pub_dir) == []


def assert_sample_mini_portals(pub_dir: Path) -> None:
    """Verify rewritten FREE_SAMPLE mini-portals, relative links, breadcrumbs, and QA assets."""
    for slug, route_id in (("brussels-uccle", "dr_sample_brussels_free"), ("arlon-lux-border", "dr_sample_arlon_lux_border")):
        s_root = pub_dir / "samples" / slug
        sample_idx = (s_root / "index.html").read_text(encoding="utf-8")
        assert '<html lang="en">' in sample_idx and "../../../style.css" not in sample_idx
        assert "../../../../../data/" not in sample_idx and "../../../../../legal/" not in sample_idx
        assert 'href="style.css"' in sample_idx and 'href="qa/sample_01_address_grid_res12.txt"' in sample_idx
        assert f'src="assets/{route_id}_m1.svg"' in sample_idx and f'src="assets/{route_id}_m1_alt.svg"' in sample_idx
        assert 'href="../../data/eula/DIRECT_B2B_EULA_TEMPLATE.md"' in sample_idx
        assert 'href="../../index.html">Root</a>' in sample_idx and 'href="../index.html">Catalog</a>' in sample_idx
        assert 'href="../index.html">Parent</a>' in sample_idx and 'href="../../../index.html"' not in sample_idx
        assert '<a href="../../index.html">Home</a><span class="sep" aria-hidden="true">/</span><a href="../index.html">Free Samples</a>' in sample_idx
        assert '<span class="crumb-current" aria-current="page">' in sample_idx
        assert (s_root / "assets" / f"{route_id}_m1.svg").is_file() and (s_root / "assets" / f"{route_id}_m1_alt.svg").is_file()
        assert (s_root / "qa" / "sample_01_address_grid_res12.txt").is_file()
        table_html = (s_root / "sample_01_address_grid_res12.html").read_text(encoding="utf-8")
        assert "../../../style.css" not in table_html and 'href="style.css"' in table_html
        assert 'href="qa/sample_01_address_grid_res12.txt"' in table_html and '<a href="index.html">' in table_html


def assert_pro_full_mini_portals(pub_dir: Path, index_html: str, datasets_idx: str) -> None:
    """Verify PRO_FULL dataset detail cards, rewritten mini-portals, breadcrumbs, and sample links."""
    pro_checks = (
        ("benelux-fr-de", "dr_corridor_public", "arlon-lux-border"),
        ("belgium-national", "dr_be_public", "brussels-uccle"),
        ("luxembourg-greater-region", "dr_lu_cb_public", "arlon-lux-border"),
    )
    for slug, route_id, expected_sample_slug in pro_checks:
        assert f'href="datasets/{slug}/portal/index.html"' in index_html and f'href="../datasets/{slug}/portal/index.html"' in datasets_idx
        detail_html = (pub_dir / "datasets" / slug / "index.html").read_text(encoding="utf-8")
        assert "13 official" not in detail_html and f'href="../../datasets/{slug}/portal/index.html"' in detail_html
        assert f'href="../../samples/{expected_sample_slug}/index.html">Try Free Sample (' in detail_html
        detail_fig = detail_html.split('<figure class="map-frame">', 1)[1].split("</figure>", 1)[0]
        assert 'width="1600" height="900"' in detail_fig and 'decoding="async"' in detail_fig and '<figcaption class="map-caption">' in detail_fig
        p_root = pub_dir / "datasets" / slug / "portal"
        pro_idx = (p_root / "index.html").read_text(encoding="utf-8")
        assert '<html lang="en">' in pro_idx and "../../../style.css" not in pro_idx
        assert "../../../../../data/" not in pro_idx and "../../../../../legal/" not in pro_idx
        assert 'href="style.css"' in pro_idx and 'href="qa/pro_full_04_urban_poles_ref.txt"' in pro_idx
        assert f'src="assets/{route_id}_m1.svg"' in pro_idx and f'src="assets/{route_id}_m1_alt.svg"' in pro_idx
        assert 'href="../../../data/eula/DIRECT_B2B_EULA_TEMPLATE.md"' in pro_idx
        assert 'href="../../../index.html">Root</a>' in pro_idx and 'href="../../index.html">Catalog</a>' in pro_idx
        assert 'href="../index.html">Parent</a>' in pro_idx
        assert '<a href="../../../index.html">Home</a><span class="sep" aria-hidden="true">/</span><a href="../../index.html">Datasets</a>' in pro_idx
        assert '<span class="crumb-current" aria-current="page">Interactive Mini-Portal</span>' in pro_idx
        assert (p_root / "assets" / f"{route_id}_m1.svg").is_file() and (p_root / "assets" / f"{route_id}_m1_alt.svg").is_file()
        assert (p_root / "qa" / "pro_full_04_urban_poles_ref.txt").is_file()
        pro_tbl = (p_root / "pro_full_04_urban_poles_ref.html").read_text(encoding="utf-8")
        assert 'href="qa/pro_full_04_urban_poles_ref.txt"' in pro_tbl and "free_sample/FREE_SAMPLE/" not in pro_tbl
        assert f'href="../../../samples/{expected_sample_slug}/index.html#sql-sample_m6"' in pro_tbl and '<a href="index.html">Interactive Mini-Portal</a>' in pro_tbl


def assert_jinja_pages_a11y_and_seo(pub_dir: Path) -> None:
    """Verify HTML5 landmarks, ARIA, images, external link security, and SEO/OG tags across JINJA_PAGES."""
    for page_rel in JINJA_PAGES:
        txt = (pub_dir / page_rel).read_text(encoding="utf-8")
        assert '<html lang="en">' in txt and txt.endswith("\n"), page_rel
        for landmark in ("<header", "</header>", "<nav", "</nav>", '<main id="main-content"', "</main>", "<footer", "</footer>"):
            assert landmark in txt, f"{page_rel} missing {landmark}"
        assert txt.count("<h1") == 1 and txt.count("</h1>") == 1, page_rel
        assert 'aria-label="Primary navigation"' in txt and '<a class="skip-link" href="#main-content">' in txt, page_rel
        if page_rel == "index.html":
            assert txt.count('aria-current="page"') == 1
        else:
            assert 'aria-label="Breadcrumb"' in txt and '<span class="crumb-current" aria-current="page">' in txt and txt.count('aria-current="page"') == 2
        imgs = re.findall(r"<img\b[^>]*>", txt)
        assert len(imgs) >= (2 if page_rel in MAP_IMG_PAGES else 1), page_rel
        for tag in imgs:
            assert re.search(r'\balt="[^"]+"', tag), f"{page_rel} empty/missing alt: {tag}"
            assert re.search(r'\bwidth="\d+"', tag) and re.search(r'\bheight="\d+"', tag), f"{page_rel} missing dims: {tag}"
        ext_links = re.findall(r'<a\b[^>]*target="_blank"[^>]*>', txt)
        assert any("https://www.linkedin.com/in/roland-civet/" in tag for tag in ext_links), page_rel
        for tag in ext_links:
            rel_m = re.search(r'\brel="([^"]+)"', tag)
            assert rel_m is not None and {"noopener", "noreferrer"}.issubset(set(rel_m.group(1).split())), tag
        assert re.search(r'\bclass="\s*"', txt) is None and '<meta name="theme-color" content="#0B1120">' in txt, page_rel
        assert re.search(r'<meta name="description" content="[^"]+">', txt) is not None
        assert re.search(r'<link rel="canonical" href="https://isfyou\.com/[^"]*">', txt) is not None
        for meta_tok in ('property="og:type"', 'property="og:site_name"', 'property="og:title"', 'property="og:description"', 'property="og:url"', 'name="twitter:card"'):
            assert meta_tok in txt, f"{page_rel} missing {meta_tok}"


def assert_sitemap_css_catalog_and_mini_portals(ws: Path, cfg: Mapping[str, Any], pub_dir: Path) -> None:
    """Verify sitemap.xml, site.css palette, YAML/INI catalog parity, and mini-portal SEO/CSS stripping."""
    sitemap_txt = (pub_dir / "sitemap.xml").read_text(encoding="utf-8")
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    sm_root = ET.fromstring(sitemap_txt)
    url_nodes = sm_root.findall(f"{ns}url")
    locs = [u.findtext(f"{ns}loc") or "" for u in url_nodes]
    assert sitemap_txt.endswith("\n") and sm_root.tag == f"{ns}urlset" and len(url_nodes) == 15 and len(set(locs)) == 15
    assert all(loc.startswith("https://isfyou.com/") for loc in locs) and all(u.findtext(f"{ns}lastmod") == "2026-12-23" for u in url_nodes)
    expected_locs = {
        *(f"https://isfyou.com/{'' if p == 'index.html' else p.replace('index.html', '')}" for p in JINJA_PAGES),
        *(f"https://isfyou.com/datasets/{s}/portal/" for s in ("benelux-fr-de", "belgium-national", "luxembourg-greater-region")),
        *(f"https://isfyou.com/samples/{s}/" for s in ("brussels-uccle", "arlon-lux-border")),
    }
    assert set(locs) == expected_locs
    css_txt = (pub_dir / "assets/css/site.css").read_text(encoding="utf-8")
    assert all(tok in css_txt for tok in ("#0B1120", "#22D3EE", ":focus-visible", "@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"))
    assert all(hx not in css_txt.upper() for hx in ("#CC79A7", "#332288", "#882255"))

    catalog = yaml.safe_load((ws / "config/site_public_catalog.yaml").read_text(encoding="utf-8"))
    assert len(catalog["public_datasets"]) == 3 and all(d["sku_id"] == "PRO_FULL" for d in catalog["public_datasets"])
    assert len(catalog["public_samples"]) == 2 and all(s["sku_id"] == "FREE_SAMPLE" for s in catalog["public_samples"])
    assert len(catalog["legal_documents"]) == 3
    ini_pub = [t.strip() for t in str(cfg["public_scope.allowed_public_territories"]).split(",") if t.strip()]
    ini_smp = [t.strip() for t in str(cfg["public_scope.allowed_sample_territories"]).split(",") if t.strip()]
    assert [d["territory_slug"] for d in catalog["public_datasets"]] == ini_pub and [s["territory_slug"] for s in catalog["public_samples"]] == ini_smp

    mp_dirs = [*(pub_dir / "samples" / s for s in ("brussels-uccle", "arlon-lux-border")),
               *(pub_dir / "datasets" / s / "portal" for s in ("benelux-fr-de", "belgium-national", "luxembourg-greater-region"))]
    mp_htmls = sorted(p for d in mp_dirs for p in d.glob("*.html"))
    assert len(mp_htmls) == 10
    for hp in mp_htmls:
        rel_p, htxt = hp.relative_to(pub_dir).as_posix(), hp.read_text(encoding="utf-8")
        exp_canon = f"https://isfyou.com/{rel_p[:-10]}" if hp.name == "index.html" else f"https://isfyou.com/{rel_p}"
        assert len(re.findall(r'<meta name="description" content="[^"]+">', htxt)) == 1, rel_p
        assert htxt.count(f'<link rel="canonical" href="{exp_canon}">') == 1 and htxt.count('rel="canonical"') == 1, rel_p
        if hp.name == "index.html":
            assert exp_canon in expected_locs and exp_canon in locs
    for d in mp_dirs:
        mp_css = (d / "style.css").read_text(encoding="utf-8")
        assert ".badge-private" not in mp_css and ".badge-public" in mp_css and ".badge-free_sample" in mp_css
    assert ".badge-private" in (ws / "data/pins/v1.03.01/exports/release_v1.03.01/datarade/docs/portal/style.css").read_text(encoding="utf-8")


def assert_builder_confinement_and_traversal_guards(ws: Path, cfg: Mapping[str, Any], proc: Any) -> None:
    """Verify static symlink blocks and YAML traversal/slug guards in Public and Datarade mixins."""
    def _expect(pat: str, fn: Any, *args: Any) -> None:
        with pytest.raises(ValueError, match=pat):
            fn(*args)

    ctx, out_dir, proc_cls = proc.load_upstream_context(), ws / "data/isfyou-builder/dist/guard_probe_out", type(proc)
    datarade_dir, st_copy, st_sym = ctx["paths"]["datarade_dir"], ws / "tmp_static_copy", ws / "tmp_static_sym"
    shutil.copytree(ws / "config/static", st_copy)
    st_sym.symlink_to(st_copy)
    try:
        p_sym = proc_cls(root_dir=ws, config={**cfg, "paths.static_assets_dir": st_sym.as_posix()})
        p_st = proc_cls(root_dir=ws, config={**cfg, "paths.static_assets_dir": st_copy.as_posix()})
        _expect(r"\[BUILDER-BUILD-03\].*symlink", p_sym._copy_static_and_legal_assets, datarade_dir, ctx["catalog"], out_dir)
        shutil.rmtree(st_copy / "js")
        for sym_rel, sym_tgt in (("js", st_copy / "css"), ("css/f.css", st_copy / "css/site.css"), ("css/b.css", ws / "missing.css"), ("css/d", ws / "config")):
            sp = st_copy / sym_rel
            sp.symlink_to(sym_tgt)
            try:
                _expect(r"\[BUILDER-BUILD-03\].*symlink", p_st._copy_static_and_legal_assets, datarade_dir, ctx["catalog"], out_dir)
            finally:
                sp.unlink(missing_ok=True)
    finally:
        st_sym.unlink(missing_ok=True)
        shutil.rmtree(st_copy, ignore_errors=True)

    sym_legal, sym_map = datarade_dir / "legal/sym_l.txt", datarade_dir / "assets/sym_m.svg"
    sym_legal.symlink_to(ws / "config/site_public_catalog.yaml")
    sym_map.symlink_to(ws / "config/site_public_catalog.yaml")
    try:
        for bad_leg in ("../escape.txt", "sub/a.txt", "/etc/passwd", "a\\b.txt", "", "sym_l.txt"):
            cat_l = {**ctx["catalog"], "legal_documents": [{**ctx["catalog"]["legal_documents"][0], "source_legal_filename": bad_leg}]}
            _expect(r"\[BUILDER-BUILD-03\]", proc._copy_static_and_legal_assets, datarade_dir, cat_l, out_dir)
            _expect(r"\[BUILDER-BUILD-03\]", proc._copy_editorial_assets_samples_and_legal, {**ctx, "catalog": cat_l}, out_dir)
        for mkey, bad_map in ((k, v) for k in ("map_png_source", "map_svg_source") for v in ("../../escape.svg", "/tmp/abs.png", "assets\\x.png", "assets/sym_m.svg")):
            cat_m = {**ctx["catalog"], "public_datasets": [{**ctx["catalog"]["public_datasets"][0], mkey: bad_map}]}
            _expect(r"\[BUILDER-BUILD-03\]", proc._copy_static_and_legal_assets, datarade_dir, cat_m, out_dir)
            _expect(r"\[BUILDER-BUILD-03\]", proc._copy_editorial_assets_samples_and_legal, {**ctx, "catalog": cat_m}, out_dir)
        assets_info = proc._copy_static_and_legal_assets(datarade_dir, ctx["catalog"], out_dir)
        for bad_slug in ("../escape", "a/b", "a\\b", ".hidden", ""):
            cat_ds = {**ctx["catalog"], "public_datasets": [{**ctx["catalog"]["public_datasets"][0], "slug": bad_slug}]}
            cat_sm = {**ctx["catalog"], "public_samples": [{**ctx["catalog"]["public_samples"][0], "slug": bad_slug}]}
            _expect(r"\[BUILDER-BUILD-03\]", proc._copy_static_and_legal_assets, datarade_dir, cat_ds, out_dir)
            for c_mut in (cat_ds, cat_sm):
                _expect(r"\[BUILDER-BUILD-03\]", proc._render_public_jinja_pages, {**ctx, "catalog": c_mut}, assets_info, out_dir)
                _expect(r"\[BUILDER-BUILD-03\]", proc._write_listings_and_catalog, {**ctx, "catalog": c_mut}, out_dir)
                _expect(r"\[BUILDER-BUILD-03\]", proc._copy_editorial_assets_samples_and_legal, {**ctx, "catalog": c_mut}, out_dir)
    finally:
        sym_legal.unlink(missing_ok=True)
        sym_map.unlink(missing_ok=True)


def assert_publish_dst_confinement_guards(ws: Path, cfg: Mapping[str, Any], pub_tool_cls: Any, seen_cmds: List[List[str]]) -> None:
    """Verify publish-public rejects symlink destinations and overlaps with external sources.* roots."""
    calls_before, sym_ok, sym_brk = len(seen_cmds), ws.parent / "sym_site_out", ws.parent / "sym_site_broken"
    sym_ok.symlink_to(ws.parent / "isfyou_site_out")
    sym_brk.symlink_to(ws.parent / "missing_site_target")
    try:
        for sym_dst in (sym_ok, sym_brk):
            with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*symlink"):
                pub_tool_cls(root_dir=ws, config=dict(cfg)).execute(apply=False, dst_override=sym_dst.as_posix())
    finally:
        for sp in (sym_ok, sym_brk):
            sp.unlink(missing_ok=True)
    ext_parent = ws.parent / "ext_sources_guard"
    for key in ("sources.pins_root_dir", "sources.common_root_dir", "sources.ssot_root_dir"):
        ext_root = ext_parent / key.split(".")[1]
        (ext_root / "child").mkdir(parents=True, exist_ok=True)
        tool_ext = pub_tool_cls(root_dir=ws, config={**cfg, key: ext_root.as_posix()})
        for bad_dst in (ext_root, ext_root / "child", ext_parent):
            with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*overlap"):
                tool_ext.execute(apply=False, dst_override=bad_dst.as_posix())
    assert len(seen_cmds) == calls_before
