# tests/test_BUILDER_SITE_02_public_render_and_samples.py

from pathlib import Path
import pytest

from config.settings import load_config
from core.logic_build_portal import PortalBuilderProcessor
from tools.publish_public import PublishPublicTool, REQUIRED_PUBLIC_FILES


def test_BUILDER_SITE_02_public_jinja_render_samples_and_legal(builder_workspace: Path) -> None:
    """[BUILDER-SITE-02] Verifies EN multi-page Jinja2 build, rewritten sample portals, SEO files, and IP confinement."""
    cfg = load_config(builder_workspace)
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)
    result = proc.run_build(target="public")

    expected_pub_dir = (builder_workspace / "data/isfyou-builder/dist/public").resolve()
    pub_dir = Path(result["public"]["public_dist_dir"]).resolve()
    assert pub_dir == expected_pub_dir
    assert pub_dir.is_dir()

    assert len(REQUIRED_PUBLIC_FILES) == 22
    for rel in REQUIRED_PUBLIC_FILES:
        assert (pub_dir / rel).is_file(), f"Missing generated public file: {rel}"

    assert (pub_dir / "CNAME").read_text(encoding="utf-8").strip() == "isfyou.com"
    assert "https://isfyou.com/sitemap.xml" in (pub_dir / "robots.txt").read_text(encoding="utf-8")
    sitemap = (pub_dir / "sitemap.xml").read_text(encoding="utf-8")
    for expected_url in (
        "https://isfyou.com/datasets/benelux-fr-de/",
        "https://isfyou.com/datasets/belgium-national/",
        "https://isfyou.com/datasets/luxembourg-greater-region/",
        "https://isfyou.com/samples/brussels-uccle/",
        "https://isfyou.com/samples/arlon-lux-border/",
    ):
        assert expected_url in sitemap

    for page_rel in ("index.html", "datasets/index.html", "legal/index.html"):
        assert '<html lang="en">' in (pub_dir / page_rel).read_text(encoding="utf-8")

    sample_checks = (
        ("brussels-uccle", "dr_sample_brussels_free"),
        ("arlon-lux-border", "dr_sample_arlon_lux_free"),
    )
    for slug, route_id in sample_checks:
        sample_idx = (pub_dir / "samples" / slug / "index.html").read_text(encoding="utf-8")
        assert '<html lang="en">' in sample_idx
        assert "../../../style.css" not in sample_idx
        assert 'href="style.css"' in sample_idx
        assert f'src="assets/{route_id}_sample_m1.svg"' in sample_idx
        assert 'href="qa/sample_01_address_grid_res12.txt"' in sample_idx
        assert 'href="../../data/eula/DIRECT_B2B_EULA_TEMPLATE.md"' in sample_idx
        assert '<nav class="breadcrumb"' in sample_idx

        table_html = (pub_dir / "samples" / slug / "sample_01_address_grid_res12.html").read_text(encoding="utf-8")
        assert "../../../style.css" not in table_html
        assert 'href="style.css"' in table_html
        assert 'href="qa/sample_01_address_grid_res12.txt"' in table_html
        assert '<nav class="breadcrumb"' in table_html

    assert list(pub_dir.rglob("*.parquet")) == []

    audit = PublishPublicTool(root_dir=builder_workspace, config=cfg).audit_public_dist(pub_dir)
    assert audit["status"] == "PASS"
    assert audit["html_files_checked"] >= 13


def test_BUILDER_SITE_02_rejects_disallowed_public_territory(builder_workspace: Path) -> None:
    """[BUILDER-SITE-02] Verifies Fail-Fast rejection when a catalog dataset territory is outside allowed_public_territories."""
    cfg = load_config(builder_workspace)
    cfg["public_scope.allowed_public_territories"] = "be_national"
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)

    with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*outside allowed_public_territories"):
        proc.load_upstream_context()
