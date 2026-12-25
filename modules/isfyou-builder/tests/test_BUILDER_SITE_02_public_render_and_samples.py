# tests/test_BUILDER_SITE_02_public_render_and_samples.py

from pathlib import Path
from typing import Any, Dict, Tuple
import pytest

from config.settings import load_config
from core.logic_build_portal import PortalBuilderProcessor
from core.mini_portal_rewriter import inject_mini_portal_seo
from tests.mixin_builder_fixture import BuilderFixtureMixin
from tests.site_audit_helpers import (
    assert_jinja_pages_a11y_and_seo,
    assert_pro_full_mini_portals,
    assert_public_logo_contract,
    assert_sample_mini_portals,
    assert_sitemap_css_catalog_and_mini_portals,
)
from tools.publish_public import PublishPublicTool, REQUIRED_PUBLIC_FILES


def test_BUILDER_SITE_02_public_jinja_render_samples_and_legal(builder_workspace: Path) -> None:
    """[BUILDER-SITE-02] Verifies EN multi-page Jinja2 build, rewritten sample portals, SEO files, logo, and IP confinement."""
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

    assert_sample_mini_portals(pub_dir)
    assert_pro_full_mini_portals(pub_dir, index_html, datasets_idx)
    assert_public_logo_contract(pub_dir)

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
    """[BUILDER-SITE-02] Verifies HTML5 landmarks, ARIA, img/link security, SEO/OG, XML sitemap, CSS, logo, and catalog parity."""
    ws, cfg, pub_dir = public_built_workspace
    assert_jinja_pages_a11y_and_seo(pub_dir)
    assert_sitemap_css_catalog_and_mini_portals(ws, cfg, pub_dir)
    assert_public_logo_contract(pub_dir)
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
