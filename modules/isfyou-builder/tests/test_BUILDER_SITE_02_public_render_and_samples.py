# tests/test_BUILDER_SITE_02_public_render_and_samples.py

from pathlib import Path
import pytest

from config.settings import load_config
from core.logic_build_portal import PortalBuilderProcessor
from tests.mixin_builder_fixture import BuilderFixtureMixin
from tools.publish_public import PublishPublicTool, REQUIRED_PUBLIC_FILES


def test_BUILDER_SITE_02_public_jinja_render_samples_and_legal(builder_workspace: Path) -> None:
    """[BUILDER-SITE-02] Verifies EN multi-page Jinja2 build, rewritten sample portals, SEO files, and IP confinement."""
    cfg = load_config(builder_workspace)
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)
    result = proc.run_build(target="public")

    assert result["release_id"] == "v1.03.01"
    assert result["catalog_version"] == "v1.03.01"
    assert result["gtfs_operators_count"] == 13

    expected_pub_dir = (builder_workspace / "data/isfyou-builder/dist/public").resolve()
    pub_dir = Path(result["public"]["public_dist_dir"]).resolve()
    assert pub_dir == expected_pub_dir
    assert pub_dir.is_dir()

    assert len(REQUIRED_PUBLIC_FILES) == 25
    for rel in REQUIRED_PUBLIC_FILES:
        assert (pub_dir / rel).is_file(), f"Missing generated public file: {rel}"

    assert (pub_dir / "CNAME").read_text(encoding="utf-8").strip() == "isfyou.com"
    robots_txt = (pub_dir / "robots.txt").read_text(encoding="utf-8")
    assert "https://isfyou.com/sitemap.xml" in robots_txt and robots_txt.endswith("\n")
    sitemap = (pub_dir / "sitemap.xml").read_text(encoding="utf-8")
    assert sitemap.endswith("\n") and "<lastmod>2026-12-23</lastmod>" in sitemap
    for expected_url in (
        "https://isfyou.com/datasets/benelux-fr-de/",
        "https://isfyou.com/datasets/benelux-fr-de/portal/",
        "https://isfyou.com/datasets/belgium-national/",
        "https://isfyou.com/datasets/belgium-national/portal/",
        "https://isfyou.com/datasets/luxembourg-greater-region/",
        "https://isfyou.com/datasets/luxembourg-greater-region/portal/",
        "https://isfyou.com/samples/brussels-uccle/",
        "https://isfyou.com/samples/arlon-lux-border/",
    ):
        assert expected_url in sitemap

    catalog_yaml = (builder_workspace / "config/site_public_catalog.yaml").read_text(encoding="utf-8")
    assert "13 official" not in catalog_yaml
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
    for page_rel in ("index.html", "datasets/index.html", "samples/index.html", "legal/index.html"):
        page_txt = (pub_dir / page_rel).read_text(encoding="utf-8")
        assert '<html lang="en">' in page_txt and page_txt.endswith("\n")

    sample_checks = (
        ("brussels-uccle", "dr_sample_brussels_free"),
        ("arlon-lux-border", "dr_sample_arlon_lux_border"),
    )
    for slug, route_id in sample_checks:
        s_root = pub_dir / "samples" / slug
        sample_idx = (s_root / "index.html").read_text(encoding="utf-8")
        assert '<html lang="en">' in sample_idx
        assert "../../../style.css" not in sample_idx
        assert "../../../../../data/" not in sample_idx
        assert "../../../../../legal/" not in sample_idx
        assert 'href="style.css"' in sample_idx
        assert f'src="assets/{route_id}_m1.svg"' in sample_idx
        assert f'src="assets/{route_id}_m1_alt.svg"' in sample_idx
        assert 'href="qa/sample_01_address_grid_res12.txt"' in sample_idx
        assert 'href="../../data/eula/DIRECT_B2B_EULA_TEMPLATE.md"' in sample_idx
        assert 'href="../../index.html">Root</a>' in sample_idx
        assert 'href="../index.html">Catalog</a>' in sample_idx
        assert 'href="../index.html">Parent</a>' in sample_idx
        assert 'href="../../../index.html"' not in sample_idx
        assert '<a href="../../index.html">Home</a><span class="sep" aria-hidden="true">/</span><a href="../index.html">Free Samples</a>' in sample_idx
        assert '<span class="crumb-current" aria-current="page">' in sample_idx
        assert (s_root / "assets" / f"{route_id}_m1.svg").is_file()
        assert (s_root / "assets" / f"{route_id}_m1_alt.svg").is_file()
        assert (s_root / "qa" / "sample_01_address_grid_res12.txt").is_file()

        table_html = (s_root / "sample_01_address_grid_res12.html").read_text(encoding="utf-8")
        assert "../../../style.css" not in table_html
        assert 'href="style.css"' in table_html
        assert 'href="qa/sample_01_address_grid_res12.txt"' in table_html
        assert '<a href="index.html">' in table_html

    pro_checks = (
        ("benelux-fr-de", "dr_corridor_public", "arlon-lux-border"),
        ("belgium-national", "dr_be_public", "brussels-uccle"),
        ("luxembourg-greater-region", "dr_lu_cb_public", "arlon-lux-border"),
    )
    for slug, route_id, expected_sample_slug in pro_checks:
        assert f'href="datasets/{slug}/portal/index.html"' in index_html
        assert f'href="../datasets/{slug}/portal/index.html"' in datasets_idx
        detail_html = (pub_dir / "datasets" / slug / "index.html").read_text(encoding="utf-8")
        assert detail_html.endswith("\n") and "13 official" not in detail_html
        assert f'href="../../datasets/{slug}/portal/index.html"' in detail_html
        assert f'href="../../samples/{expected_sample_slug}/index.html">Try Free Sample (' in detail_html
        detail_fig = detail_html.split('<figure class="map-frame">', 1)[1].split("</figure>", 1)[0]
        assert 'width="1600" height="900"' in detail_fig and 'decoding="async"' in detail_fig
        assert '<figcaption class="map-caption">' in detail_fig

        p_root = pub_dir / "datasets" / slug / "portal"
        pro_idx = (p_root / "index.html").read_text(encoding="utf-8")
        assert '<html lang="en">' in pro_idx
        assert "../../../style.css" not in pro_idx
        assert "../../../../../data/" not in pro_idx
        assert "../../../../../legal/" not in pro_idx
        assert 'href="style.css"' in pro_idx
        assert f'src="assets/{route_id}_m1.svg"' in pro_idx
        assert f'src="assets/{route_id}_m1_alt.svg"' in pro_idx
        assert 'href="qa/pro_full_04_urban_poles_ref.txt"' in pro_idx
        assert 'href="../../../data/eula/DIRECT_B2B_EULA_TEMPLATE.md"' in pro_idx
        assert 'href="../../../index.html">Root</a>' in pro_idx
        assert 'href="../../index.html">Catalog</a>' in pro_idx
        assert 'href="../index.html">Parent</a>' in pro_idx
        assert '<a href="../../../index.html">Home</a><span class="sep" aria-hidden="true">/</span><a href="../../index.html">Datasets</a>' in pro_idx
        assert '<span class="crumb-current" aria-current="page">Interactive Mini-Portal</span>' in pro_idx
        assert (p_root / "assets" / f"{route_id}_m1.svg").is_file()
        assert (p_root / "assets" / f"{route_id}_m1_alt.svg").is_file()
        assert (p_root / "qa" / "pro_full_04_urban_poles_ref.txt").is_file()

        pro_tbl = (p_root / "pro_full_04_urban_poles_ref.html").read_text(encoding="utf-8")
        assert 'href="qa/pro_full_04_urban_poles_ref.txt"' in pro_tbl
        assert f'href="../../../samples/{expected_sample_slug}/index.html#sql-sample_m6"' in pro_tbl
        assert "free_sample/FREE_SAMPLE/" not in pro_tbl
        assert '<a href="index.html">Interactive Mini-Portal</a>' in pro_tbl

    assert list(pub_dir.rglob("*.parquet")) == []
    assert all("PRIVATE_OFFER" not in p.read_text(encoding="utf-8") for p in pub_dir.rglob("*.html"))

    audit = PublishPublicTool(root_dir=builder_workspace, config=cfg).audit_public_dist(pub_dir)
    assert audit["status"] == "PASS"
    assert audit["html_files_checked"] == 20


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
    assert "14 GTFS" in index_html
    assert "13 GTFS" not in index_html
    assert "v1.03.01" in index_html


def test_BUILDER_SITE_02_rejects_disallowed_public_territory(builder_workspace: Path) -> None:
    """[BUILDER-SITE-02] Verifies Fail-Fast rejection when a catalog dataset territory is outside allowed_public_territories."""
    cfg = load_config(builder_workspace)
    cfg["public_scope.allowed_public_territories"] = "be_national"
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)

    with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*outside allowed_public_territories"):
        proc.load_upstream_context()


def test_BUILDER_SITE_02_rejects_wgs84_hygiene_and_audit(builder_workspace: Path) -> None:
    """[BUILDER-SITE-02] Verifies WGS84/WGS 84 rejection in assert_text_hygiene and audit_public_dist."""
    cfg = load_config(builder_workspace)
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)
    for token in ("WGS84", "WGS 84", "wgs84", "wgs 84"):
        with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\] Banned legacy CRS"):
            proc.assert_text_hygiene(f"Coordinates in {token} format", "crs_wgs84.html")
    proc.assert_text_hygiene("Coordinates in OGC:CRS84 format", "crs_ok.html")

    pub_dir = Path(proc.run_build(target="public")["public"]["public_dist_dir"])
    tool = PublishPublicTool(root_dir=builder_workspace, config=cfg)
    for token in ("WGS84", "WGS 84"):
        (pub_dir / "leak_wgs84.html").write_text(f"<p>Legacy {token}</p>\n", encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[BUILDER-PUB-04\].*banned_crs:leak_wgs84\.html"):
            tool.audit_public_dist(pub_dir)
