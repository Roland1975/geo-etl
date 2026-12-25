# tests/test_BUILDER_SITE_02_public_render_and_samples.py

from pathlib import Path
import re
from typing import Any, Dict, Tuple
import xml.etree.ElementTree as ET
import pytest
import yaml

from config.settings import load_config
from core.logic_build_portal import PortalBuilderProcessor
from core.mini_portal_rewriter import inject_mini_portal_seo
from tests.mixin_builder_fixture import BuilderFixtureMixin
from tools.publish_public import PublishPublicTool, REQUIRED_PUBLIC_FILES

JINJA_PAGES: Tuple[str, ...] = (
    "index.html",
    "datasets/index.html",
    "datasets/benelux-fr-de/index.html",
    "datasets/belgium-national/index.html",
    "datasets/luxembourg-greater-region/index.html",
    "samples/index.html",
    "legal/index.html",
    "legal/attribution/index.html",
    "legal/eula/index.html",
    "legal/privacy/index.html",
)
MAP_IMG_PAGES = {
    "datasets/benelux-fr-de/index.html",
    "datasets/belgium-national/index.html",
    "datasets/luxembourg-greater-region/index.html",
    "samples/index.html",
}


def test_BUILDER_SITE_02_public_jinja_render_samples_and_legal(builder_workspace: Path) -> None:
    """[BUILDER-SITE-02] Verifies EN multi-page Jinja2 build, rewritten sample portals, SEO files, and IP confinement."""
    cfg = load_config(builder_workspace)
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)
    result = proc.run_build(target="public")

    assert result["release_id"] == "v1.03.01" and result["catalog_version"] == "v1.03.01"
    assert result["gtfs_operators_count"] == 13
    expected_pub_dir = (builder_workspace / "data/isfyou-builder/dist/public").resolve()
    pub_dir = Path(result["public"]["public_dist_dir"]).resolve()
    assert pub_dir == expected_pub_dir and pub_dir.is_dir()

    assert len(REQUIRED_PUBLIC_FILES) == 25
    for rel in REQUIRED_PUBLIC_FILES:
        assert (pub_dir / rel).is_file(), f"Missing generated public file: {rel}"

    assert (pub_dir / "CNAME").read_text(encoding="utf-8").strip() == "isfyou.com"
    robots_txt = (pub_dir / "robots.txt").read_text(encoding="utf-8")
    assert "https://isfyou.com/sitemap.xml" in robots_txt and robots_txt.endswith("\n")

    assert "13 official" not in (builder_workspace / "config/site_public_catalog.yaml").read_text(encoding="utf-8")
    index_html = (pub_dir / "index.html").read_text(encoding="utf-8")
    assert "v1.03.01" in index_html and "13 GTFS" in index_html and "13 official" not in index_html
    for badge in ("5-Country Corridor · PRO_FULL", "Full National · PRO_FULL", "Cross-Border Basin · PRO_FULL"):
        assert f'<div class="badge">{badge}</div>' in index_html
    assert "Res 12 · " in index_html and "Res 9 · " in index_html and ">Open Mini-Portal</a>" in index_html
    compliance_sec = index_html.split('<section id="compliance">', 1)[1].split("</section>", 1)[0]
    assert compliance_sec.count('<article class="card">') == 3
    assert "Private vertical cuts available on request" in compliance_sec

    datasets_idx = (pub_dir / "datasets/index.html").read_text(encoding="utf-8")
    samples_idx = (pub_dir / "samples/index.html").read_text(encoding="utf-8")
    legal_idx = (pub_dir / "legal/index.html").read_text(encoding="utf-8")
    assert "Res 12 · " in samples_idx and "Res 9</div>" in samples_idx
    samples_fig = samples_idx.split('<figure class="map-frame">', 1)[1].split("</figure>", 1)[0]
    assert 'width="1600" height="900"' in samples_fig and 'decoding="async"' in samples_fig
    assert '<figcaption class="map-caption">' in samples_fig and "OGC:CRS84" in samples_fig
    assert '<div class="badge">Compliance · ATTRIBUTION</div>' in legal_idx and "13 official" not in legal_idx
    assert "13 official" not in (pub_dir / "legal/attribution/index.html").read_text(encoding="utf-8")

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

    pro_checks = (
        ("benelux-fr-de", "dr_corridor_public", "arlon-lux-border"),
        ("belgium-national", "dr_be_public", "brussels-uccle"),
        ("luxembourg-greater-region", "dr_lu_cb_public", "arlon-lux-border"),
    )
    for slug, route_id, expected_sample_slug in pro_checks:
        assert f'href="datasets/{slug}/portal/index.html"' in index_html
        assert f'href="../datasets/{slug}/portal/index.html"' in datasets_idx
        detail_html = (pub_dir / "datasets" / slug / "index.html").read_text(encoding="utf-8")
        assert "13 official" not in detail_html and f'href="../../datasets/{slug}/portal/index.html"' in detail_html
        assert f'href="../../samples/{expected_sample_slug}/index.html">Try Free Sample (' in detail_html
        detail_fig = detail_html.split('<figure class="map-frame">', 1)[1].split("</figure>", 1)[0]
        assert 'width="1600" height="900"' in detail_fig and 'decoding="async"' in detail_fig
        assert '<figcaption class="map-caption">' in detail_fig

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
        assert f'href="../../../samples/{expected_sample_slug}/index.html#sql-sample_m6"' in pro_tbl
        assert '<a href="index.html">Interactive Mini-Portal</a>' in pro_tbl

    assert list(pub_dir.rglob("*.parquet")) == []
    assert all("PRIVATE_OFFER" not in p.read_text(encoding="utf-8") for p in pub_dir.rglob("*.html"))
    audit = PublishPublicTool(root_dir=builder_workspace, config=cfg).audit_public_dist(pub_dir)
    assert audit["status"] == "PASS" and audit["html_files_checked"] == 20
    dr_sm_htmls = sorted((Path(proc.run_build(target="datarade")["datarade"]["datarade_dist_dir"]) / "samples").rglob("*.html"))
    assert len(dr_sm_htmls) == 4 and all(
        'rel="canonical"' not in t and "https://isfyou.com/" not in t for t in (p.read_text(encoding="utf-8") for p in dr_sm_htmls)
    )


def test_BUILDER_SITE_02_a11y_seo_sitemap_css_and_catalog_parity(
    public_built_workspace: Tuple[Path, Dict[str, Any], Path],
) -> None:
    """[BUILDER-SITE-02] Verifies HTML5 landmarks, ARIA, img/link security, SEO/OG, XML sitemap, CSS, and catalog parity."""
    ws, cfg, pub_dir = public_built_workspace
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
            assert 'aria-label="Breadcrumb"' in txt and '<span class="crumb-current" aria-current="page">' in txt
            assert txt.count('aria-current="page"') == 2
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
        assert re.search(r'\bclass="\s*"', txt) is None, page_rel
        assert '<meta name="theme-color" content="#0B1120">' in txt
        assert re.search(r'<meta name="description" content="[^"]+">', txt) is not None
        assert re.search(r'<link rel="canonical" href="https://isfyou\.com/[^"]*">', txt) is not None
        for meta_tok in ('property="og:type"', 'property="og:site_name"', 'property="og:title"', 'property="og:description"', 'property="og:url"', 'name="twitter:card"'):
            assert meta_tok in txt, f"{page_rel} missing {meta_tok}"

    sitemap_txt = (pub_dir / "sitemap.xml").read_text(encoding="utf-8")
    assert sitemap_txt.endswith("\n")
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    sm_root = ET.fromstring(sitemap_txt)
    assert sm_root.tag == f"{ns}urlset"
    url_nodes = sm_root.findall(f"{ns}url")
    locs = [u.findtext(f"{ns}loc") or "" for u in url_nodes]
    assert len(url_nodes) == 15 and len(set(locs)) == 15
    assert all(loc.startswith("https://isfyou.com/") for loc in locs)
    assert all(u.findtext(f"{ns}lastmod") == "2026-12-23" for u in url_nodes)
    expected_locs = {
        *(f"https://isfyou.com/{'' if p == 'index.html' else p.replace('index.html', '')}" for p in JINJA_PAGES),
        *(f"https://isfyou.com/datasets/{s}/portal/" for s in ("benelux-fr-de", "belgium-national", "luxembourg-greater-region")),
        *(f"https://isfyou.com/samples/{s}/" for s in ("brussels-uccle", "arlon-lux-border")),
    }
    assert set(locs) == expected_locs

    css_txt = (pub_dir / "assets/css/site.css").read_text(encoding="utf-8")
    for tok in ("#0B1120", "#22D3EE", ":focus-visible", "@media (max-width: 640px)", "@media (prefers-reduced-motion: reduce)"):
        assert tok in css_txt
    for violet_hex in ("#CC79A7", "#332288", "#882255"):
        assert violet_hex not in css_txt.upper()

    catalog = yaml.safe_load((ws / "config/site_public_catalog.yaml").read_text(encoding="utf-8"))
    assert len(catalog["public_datasets"]) == 3 and all(d["sku_id"] == "PRO_FULL" for d in catalog["public_datasets"])
    assert len(catalog["public_samples"]) == 2 and all(s["sku_id"] == "FREE_SAMPLE" for s in catalog["public_samples"])
    assert len(catalog["legal_documents"]) == 3
    ini_pub = [t.strip() for t in str(cfg["public_scope.allowed_public_territories"]).split(",") if t.strip()]
    ini_smp = [t.strip() for t in str(cfg["public_scope.allowed_sample_territories"]).split(",") if t.strip()]
    assert [d["territory_slug"] for d in catalog["public_datasets"]] == ini_pub
    assert [s["territory_slug"] for s in catalog["public_samples"]] == ini_smp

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
    once = inject_mini_portal_seo("<html><head></head></html>", "index.html", "index", Path("samples/x"), {"title": "X"}, "FREE_SAMPLE", "https://isfyou.com")
    assert inject_mini_portal_seo(once, "index.html", "index", Path("samples/x"), {"title": "X"}, "FREE_SAMPLE", "https://isfyou.com") == once
    with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Missing </head>"):
        inject_mini_portal_seo("<html><body>no head</body></html>", "index.html", "index", Path("samples/x"), {"title": "X"}, "FREE_SAMPLE", "https://isfyou.com")


def test_BUILDER_SITE_02_dynamic_gtfs_operator_count_render(tmp_path: Path) -> None:
    """[BUILDER-SITE-02] Verifies index.html dynamically renders active GTFS operator count and v1.03.01 release."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    gtfs_csv = ws / "data/common/v1.03.01_b775-lot327.2/catalog/gtfs_sources_cfg.csv"
    gtfs_csv.write_text(gtfs_csv.read_text(encoding="utf-8") + "EXTRA_GTFS_OP,NL,true\n", encoding="utf-8")
    BuilderFixtureMixin.seal_common_bundle(ws, gtfs_count=14)

    cfg = load_config(ws)
    result = PortalBuilderProcessor(root_dir=ws, config=cfg).run_build(target="public")
    assert result["gtfs_operators_count"] == 14
    index_html = (Path(result["public"]["public_dist_dir"]) / "index.html").read_text(encoding="utf-8")
    assert "14 GTFS" in index_html and "13 GTFS" not in index_html and "v1.03.01" in index_html


def test_BUILDER_SITE_02_rejects_disallowed_public_and_sample_territories(builder_workspace: Path) -> None:
    """[BUILDER-SITE-02] Verifies Fail-Fast rejection when dataset or sample territories fall outside INI allowlists."""
    cfg_pub = load_config(builder_workspace)
    cfg_pub["public_scope.allowed_public_territories"] = "be_national"
    with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*outside allowed_public_territories"):
        PortalBuilderProcessor(root_dir=builder_workspace, config=cfg_pub).load_upstream_context()

    cfg_smp = load_config(builder_workspace)
    cfg_smp["public_scope.allowed_sample_territories"] = "sample_brussels_uccle"
    with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*outside allowed_sample_territories"):
        PortalBuilderProcessor(root_dir=builder_workspace, config=cfg_smp).load_upstream_context()
