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


def assert_public_mini_portals(pub_dir: Path, index_html: str, datasets_idx: str) -> None:
    """Verify rewritten FREE_SAMPLE and PRO_FULL mini-portals, detail cards, links, breadcrumbs, and QA assets."""
    def _check_mp(root: Path, route_id: str, qa_file: str, root_up: str, cat_up: str, cat_lbl: str, crumb_tok: str) -> str:
        idx = (root / "index.html").read_text(encoding="utf-8")
        assert '<html lang="en">' in idx and "../../../style.css" not in idx
        assert "../../../../../data/" not in idx and "../../../../../legal/" not in idx
        assert 'href="style.css"' in idx and f'href="qa/{qa_file}"' in idx
        assert f'src="assets/{route_id}_m1.svg"' in idx and f'src="assets/{route_id}_m1_alt.svg"' in idx
        assert f'href="{root_up}data/eula/DIRECT_B2B_EULA_TEMPLATE.md"' in idx
        assert f'href="{root_up}index.html">Root</a>' in idx and f'href="{cat_up}index.html">Catalog</a>' in idx
        assert 'href="../index.html">Parent</a>' in idx and crumb_tok in idx
        assert f'<a href="{root_up}index.html">Home</a><span class="sep" aria-hidden="true">/</span><a href="{cat_up}index.html">{cat_lbl}</a>' in idx
        assert (root / "assets" / f"{route_id}_m1.svg").is_file() and (root / "assets" / f"{route_id}_m1_alt.svg").is_file()
        assert (root / "qa" / qa_file).is_file()
        return idx

    for slug, route_id in (("brussels-uccle", "dr_sample_brussels_free"), ("arlon-lux-border", "dr_sample_arlon_lux_border")):
        s_root = pub_dir / "samples" / slug
        sample_idx = _check_mp(s_root, route_id, "sample_01_address_grid_res12.txt", "../../", "../", "Free Samples", '<span class="crumb-current" aria-current="page">')
        assert 'href="../../../index.html"' not in sample_idx
        table_html = (s_root / "sample_01_address_grid_res12.html").read_text(encoding="utf-8")
        assert "../../../style.css" not in table_html and 'href="style.css"' in table_html
        assert 'href="qa/sample_01_address_grid_res12.txt"' in table_html and '<a href="index.html">' in table_html

    for slug, route_id, exp_smp in (
        ("benelux-fr-de", "dr_corridor_public", "arlon-lux-border"),
        ("belgium-national", "dr_be_public", "brussels-uccle"),
        ("luxembourg-greater-region", "dr_lu_cb_public", "arlon-lux-border"),
    ):
        assert f'href="datasets/{slug}/portal/index.html"' in index_html and f'href="../datasets/{slug}/portal/index.html"' in datasets_idx
        detail_html = (pub_dir / "datasets" / slug / "index.html").read_text(encoding="utf-8")
        assert "13 official" not in detail_html and f'href="../../datasets/{slug}/portal/index.html"' in detail_html
        assert f'href="../../samples/{exp_smp}/index.html">Try Free Sample (' in detail_html
        detail_fig = detail_html.split('<figure class="map-frame">', 1)[1].split("</figure>", 1)[0]
        assert 'width="1600" height="900"' in detail_fig and 'decoding="async"' in detail_fig and '<figcaption class="map-caption">' in detail_fig
        p_root = pub_dir / "datasets" / slug / "portal"
        _check_mp(p_root, route_id, "pro_full_04_urban_poles_ref.txt", "../../../", "../../", "Datasets", '<span class="crumb-current" aria-current="page">Interactive Mini-Portal</span>')
        pro_tbl = (p_root / "pro_full_04_urban_poles_ref.html").read_text(encoding="utf-8")
        assert 'href="qa/pro_full_04_urban_poles_ref.txt"' in pro_tbl and "free_sample/FREE_SAMPLE/" not in pro_tbl
        assert f'href="../../../samples/{exp_smp}/index.html#sql-sample_m6"' in pro_tbl and '<a href="index.html">Interactive Mini-Portal</a>' in pro_tbl


def assert_public_a11y_seo_and_catalog(ws: Path, cfg: Mapping[str, Any], pub_dir: Path) -> None:
    """Verify JINJA_PAGES landmarks/ARIA/SEO, sitemap.xml, site.css palette, YAML/INI parity, and mini-portal SEO/CSS."""
    for page_rel in JINJA_PAGES:
        txt = (pub_dir / page_rel).read_text(encoding="utf-8")
        assert '<html lang="en">' in txt and txt.endswith("\n"), page_rel
        assert all(lm in txt for lm in ("<header", "</header>", "<nav", "</nav>", '<main id="main-content"', "</main>", "<footer", "</footer>")), page_rel
        assert txt.count("<h1") == 1 and txt.count("</h1>") == 1, page_rel
        assert 'aria-label="Primary navigation"' in txt and '<a class="skip-link" href="#main-content">' in txt, page_rel
        assert (txt.count('aria-current="page"') == 1) if page_rel == "index.html" else (
            'aria-label="Breadcrumb"' in txt and '<span class="crumb-current" aria-current="page">' in txt and txt.count('aria-current="page"') == 2
        )
        imgs, ext_links = re.findall(r"<img\b[^>]*>", txt), re.findall(r'<a\b[^>]*target="_blank"[^>]*>', txt)
        assert len(imgs) >= (2 if page_rel in MAP_IMG_PAGES else 1) and all(re.search(r'\balt="[^"]+"', t) and re.search(r'\bwidth="\d+"', t) and re.search(r'\bheight="\d+"', t) for t in imgs), page_rel
        assert any("https://www.linkedin.com/in/roland-civet/" in t for t in ext_links), page_rel
        assert all((m := re.search(r'\brel="([^"]+)"', t)) is not None and {"noopener", "noreferrer"}.issubset(set(m.group(1).split())) for t in ext_links), page_rel
        assert re.search(r'\bclass="\s*"', txt) is None and '<meta name="theme-color" content="#0B1120">' in txt, page_rel
        assert re.search(r'<meta name="description" content="[^"]+">', txt) is not None and re.search(r'<link rel="canonical" href="https://isfyou\.com/[^"]*">', txt) is not None
        assert all(tok in txt for tok in ('property="og:type"', 'property="og:site_name"', 'property="og:title"', 'property="og:description"', 'property="og:url"', 'name="twitter:card"')), page_rel
    sitemap_txt, ns = (pub_dir / "sitemap.xml").read_text(encoding="utf-8"), "{http://www.sitemaps.org/schemas/sitemap/0.9}"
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
    assert len(catalog["public_samples"]) == 2 and all(s["sku_id"] == "FREE_SAMPLE" for s in catalog["public_samples"]) and len(catalog["legal_documents"]) == 3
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
        assert hp.name != "index.html" or (exp_canon in expected_locs and exp_canon in locs)
    assert all(".badge-private" not in t and ".badge-public" in t and ".badge-free_sample" in t for t in ((d / "style.css").read_text(encoding="utf-8") for d in mp_dirs))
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
