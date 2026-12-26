# tests/test_BUILDER_BUILD_03_portal_build_and_cli.py

import hashlib
import json
from pathlib import Path
import pytest

from config.settings import load_config
from core.base_builder import BaseBuilder
from core.logic_build_portal import PortalBuilderProcessor
from tests.site_audit_helpers import assert_builder_confinement_and_traversal_guards
from tools.build_portal import BuildPortalTool, main as build_portal_main
from tools.publish_public import PublishPublicTool


def test_BUILDER_BUILD_03_processor_targets_and_cli(
    builder_workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """[BUILDER-BUILD-03] Verifies public/all build targets, Fail-Fast target rejection, and BuildPortalTool CLI."""
    cfg = load_config(builder_workspace)
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)
    assert not hasattr(proc, "build_private_dist")

    res_pub = proc.run_build(target="public")
    assert res_pub["target"] == "public" and "private" not in res_pub
    assert res_pub["public"]["rendered_pages_count"] == 10 and res_pub["public"]["sample_pages_count"] == 4
    assert res_pub["public"]["dataset_portal_pages_count"] == 6
    pub_dir = Path(res_pub["public"]["public_dist_dir"])
    assert list(pub_dir.rglob("*.parquet")) == []
    assert len(list((pub_dir / "samples/arlon-lux-border/assets").glob("dr_sample_arlon_lux_border_*.svg"))) == 2
    assert len(list((pub_dir / "datasets/benelux-fr-de/portal/assets").glob("dr_corridor_public_*.svg"))) == 2
    assert (pub_dir / "datasets/benelux-fr-de/portal/qa/pro_full_04_urban_poles_ref.txt").is_file()
    assert PublishPublicTool(root_dir=builder_workspace, config=cfg).audit_public_dist(pub_dir)["status"] == "PASS"

    res_all = proc.run_build(target="all")
    assert res_all["target"] == "all" and "private" not in res_all and res_all["gtfs_operators_count"] == 13
    assert res_all["release_id"] == "v1.03.01" and res_all["catalog_version"] == "v1.03.01"
    assert res_all["public"]["rendered_pages_count"] == 10 and res_all["public"]["dataset_portal_pages_count"] == 6
    assert res_all["public"]["sample_pages_count"] == res_all["datarade"]["sample_pages_count"] == 4
    assert res_all["datarade"]["listings_count"] == 3 and res_all["datarade"]["guards_status"] == "PASS"

    pub_all_dir = Path(res_all["public"]["public_dist_dir"])
    dr_all_dir = Path(res_all["datarade"]["datarade_dist_dir"])
    assert list(pub_all_dir.rglob("*.parquet")) == [] and list(dr_all_dir.rglob("*.parquet")) == []
    pro_slugs = {"benelux-fr-de", "belgium-national", "luxembourg-greater-region"}
    assert {p.name for p in (pub_all_dir / "datasets").iterdir() if p.is_dir()} == pro_slugs
    assert {p.stem for p in (dr_all_dir / "listings").glob("*.json")} == pro_slugs
    for slug in sorted(pro_slugs):
        assert (pub_all_dir / f"datasets/{slug}/index.html").is_file()
        assert (pub_all_dir / f"datasets/{slug}/portal/index.html").is_file()
        assert (dr_all_dir / f"listings/{slug}.md").is_file()
        js_doc = json.loads((dr_all_dir / f"listings/{slug}.json").read_text(encoding="utf-8"))
        assert js_doc["slug"] == slug and js_doc["sku_id"] == "PRO_FULL"
        assert js_doc["gtfs_operators_count"] == 13 and js_doc["crs"] == "OGC:CRS84"
    sample_slugs = {"brussels-uccle", "arlon-lux-border"}
    assert {p.name for p in (pub_all_dir / "samples").iterdir() if p.is_dir()} == sample_slugs
    assert {p.name for p in (dr_all_dir / "samples").iterdir() if p.is_dir()} == sample_slugs
    for sub, fname in (
        ("attribution", "ATTRIBUTION_AND_LICENSES.txt"),
        ("eula", "DIRECT_B2B_EULA_TEMPLATE.md"),
        ("privacy", "PRIVACY_GDPR_STATEMENT.md"),
    ):
        assert (pub_all_dir / f"data/{sub}/{fname}").read_text(encoding="utf-8") == (dr_all_dir / f"legal/{fname}").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Invalid build target"):
        proc.run_build(target="private")
    cli_tool = BuildPortalTool(root_dir=builder_workspace, config=cfg)
    cli_tool.execute(target="datarade", emit_json=True)
    dr_json = json.loads(capsys.readouterr().out)
    assert dr_json["target"] == "datarade" and "public" not in dr_json and "private" not in dr_json
    assert dr_json["datarade"]["listings_count"] == 3 and dr_json["datarade"]["guards_status"] == "PASS"
    cli_tool.execute(target="all", emit_json=False)
    ansi_out = capsys.readouterr().out
    assert "\033[" in ansi_out and "[BUILD-PORTAL]" in ansi_out and "[PUBLIC OK]" in ansi_out and "[DATARADE OK]" in ansi_out
    assert build_portal_main(["--root-dir", builder_workspace.as_posix(), "--target", "datarade", "--json"]) == 0
    main_payload = json.loads(capsys.readouterr().out)
    assert main_payload["target"] == "datarade" and main_payload["datarade"]["sample_pages_count"] == 4
    with pytest.raises(SystemExit) as exc_info:
        build_portal_main(["--root-dir", builder_workspace.as_posix(), "--target", "private"])
    assert exc_info.value.code == 2


def test_BUILDER_BUILD_03_base_builder_hygiene_and_io_utilities(builder_workspace: Path) -> None:
    """[BUILDER-BUILD-03] Verifies CRS/violet text hygiene, output confinement, atomic writes, sha256_file, and counts."""
    cfg = load_config(builder_workspace)
    builder = BaseBuilder(root_dir=builder_workspace, config=cfg)
    builder.assert_text_hygiene("CRS: OGC:CRS84 | bg: #0B1120", "clean_sample.html")
    for banned_crs in ("EPSG:4326", "EPSG:3812", "WGS84", "WGS 84", "wgs84", "wgs 84"):
        with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Banned legacy CRS"):
            builder.assert_text_hygiene(f"Legacy {banned_crs} notice", "crs_check.html")
    for banned_hex in ("#CC79A7", "#332288", "#882255"):
        with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Banned violet hex"):
            builder.assert_text_hygiene(f"color: {banned_hex};", "palette_check.css")
    target_dir = builder_workspace / "atomic_check"
    written = builder.atomic_write_text(target_dir / "note.txt", "OGC:CRS84 #0B1120\n")
    assert written.read_text(encoding="utf-8") == "OGC:CRS84 #0B1120\n" and list(target_dir.glob("*.tmp.*")) == []
    assert builder.sha256_file(written) == hashlib.sha256(b"OGC:CRS84 #0B1120\n").hexdigest()
    assert builder.format_compact_count(14_968_592) == "14.97M" and builder.format_compact_count(48_000) == "48.0k" and builder.format_compact_count(820) == "820"
    ok_out = builder_workspace / "data/isfyou-builder/dist/public"
    assert builder.assert_confined_output_dir(ok_out, "ok") == ok_out.resolve()
    rel_site = builder_workspace / "site_out_local"
    b_local = BaseBuilder(root_dir=builder_workspace, config={**cfg, "paths.site_out_dir": rel_site.as_posix()})
    for bad_dir in (
        builder_workspace, builder_workspace.parent / "escape", builder_workspace / "data",
        builder_workspace / "data/pins", builder_workspace / "data/common", builder_workspace / "data/ssot", Path("/site_out"),
        builder_workspace / "core", builder_workspace / "config", builder_workspace / "data/batches", ok_out.parent,
    ):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\]"):
            builder.assert_confined_output_dir(bad_dir, "bad")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\]"):
        b_local.assert_confined_output_dir(rel_site / "sub", "bad_site_out")
    ok_out.parent.mkdir(parents=True, exist_ok=True)
    sym_out, prot_parent, prot_leaf = ok_out.parent / "sym_public", ok_out.parent / "prot_zone", ok_out.parent / "prot_zone/inner"
    sym_out.symlink_to(ok_out)
    try:
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*symlink"):
            builder.assert_confined_output_dir(sym_out, "sym_out")
    finally:
        sym_out.unlink(missing_ok=True)
    for pkey in ("sources.pins_root_dir", "sources.common_root_dir", "sources.ssot_root_dir", "paths.site_out_dir"):
        b_prot = BaseBuilder(root_dir=builder_workspace, config={**cfg, pkey: prot_leaf.as_posix()})
        for cand in (prot_leaf, prot_leaf / "sub", prot_parent):
            with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*overlaps"):
                b_prot.assert_confined_output_dir(cand, "overlap")


def test_BUILDER_BUILD_03_mini_portal_fail_fast_guards(builder_workspace: Path) -> None:
    """[BUILDER-BUILD-03] Verifies Fail-Fast rejection for PRIVATE_OFFER, invalid portal_kind, and traversal paths."""
    cfg = load_config(builder_workspace)
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)
    datarade_dir = proc.resolve_exports_release_dir()["datarade_dir"]
    out_dir = builder_workspace / "data/isfyou-builder/dist/public_guard_check"
    base_entry = {
        "slug": "be-guard", "territory_slug": "be_national", "route_id": "dr_be_public", "title": "Belgium National",
        "sku_id": "PRO_FULL", "portal_entry_rel": "datasets/belgium-national/portal/index.html",
        "source_portal_subpath": "docs/portal/be_national/public/PRO_FULL",
    }
    with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Unsupported public mini-portal kind"):
        proc._copy_and_rewrite_mini_portal(datarade_dir, base_entry, out_dir, "private", {})
    with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*sku_id"):
        proc._copy_and_rewrite_mini_portal(datarade_dir, {**base_entry, "sku_id": "PRIVATE_OFFER"}, out_dir, "public", {})
    with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*portal_entry_rel"):
        proc._copy_and_rewrite_mini_portal(datarade_dir, {**base_entry, "portal_entry_rel": "../escape/index.html"}, out_dir, "public", {})
    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-BUILD-03\].*Missing upstream mini-portal directory"):
        proc._copy_and_rewrite_mini_portal(datarade_dir, {**base_entry, "source_portal_subpath": "docs/portal/missing/public/PRO_FULL"}, out_dir, "public", {})
    ctx = proc.load_upstream_context()
    for bad_raw in ("../escape.txt", "/tmp/abs.txt", ""):
        bad_cat = {**ctx["catalog"], "legal_documents": [{**ctx["catalog"]["legal_documents"][0], "datarade_raw_rel_path": bad_raw}]}
        with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*datarade_raw_rel_path"):
            proc._copy_static_and_legal_assets(datarade_dir, bad_cat, out_dir)
    assets_info = proc._copy_static_and_legal_assets(datarade_dir, ctx["catalog"], out_dir)
    for bad_html in ("../../escape.html", "/tmp/abs.html", ""):
        bad_info = {**assets_info, "legal_entries": [{**assets_info["legal_entries"][0], "html_page_rel_path": bad_html}]}
        with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*html_page_rel_path"):
            proc._render_public_jinja_pages(ctx, bad_info, out_dir)
    assert_builder_confinement_and_traversal_guards(builder_workspace, cfg, proc)


def test_BUILDER_BUILD_03_datarade_kit_artifacts_and_manifest(builder_workspace: Path) -> None:
    """[BUILDER-BUILD-03] Verifies build-datarade editorial kit layout, IP filtering, sample links, and SHA-256 seal."""
    cfg = load_config(builder_workspace)
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)
    res = proc.run_build(target="datarade")
    dr = res["datarade"]
    kit_dir = Path(dr["datarade_dist_dir"])

    assert kit_dir.name == "v1.03.01_b775-lot327.2"
    assert list(kit_dir.parent.glob("*.tmp.*")) == [] and list(kit_dir.parent.glob("*.bak.*")) == []
    assert dr["listings_count"] == 3 and dr["catalog_files_count"] == 3
    assert dr["sample_pages_count"] == 4 and dr["legal_files_count"] == 3 and dr["guards_status"] == "PASS"

    for slug in ("benelux-fr-de", "belgium-national", "luxembourg-greater-region"):
        md_txt = (kit_dir / f"listings/{slug}.md").read_text(encoding="utf-8")
        js_doc = json.loads((kit_dir / f"listings/{slug}.json").read_text(encoding="utf-8"))
        assert js_doc["exposure_mode"] == "PUBLIC_LISTING" and js_doc["sku_id"] == "PRO_FULL"
        assert js_doc["gtfs_operators_count"] == 13 and js_doc["crs"] == "OGC:CRS84"
        assert js_doc["pricing_hint"].startswith("Starts at EUR ")
        assert "0 PII" in md_txt and "PUBLIC_LISTING" in md_txt
    assert (kit_dir / "listings/README.md").is_file()

    dd_txt = (kit_dir / "catalog/DATA_DICTIONARY.csv").read_text(encoding="utf-8")
    assert "verticals_pipe" not in dd_txt and "V1_PROPTECH" not in dd_txt and "col_name" in dd_txt
    matrix_txt = (kit_dir / "catalog/PUBLIC_OFFERS_AND_COVERAGE_MATRIX.md").read_text(encoding="utf-8")
    assert "PUBLIC_LISTING" in matrix_txt and "FREE_SAMPLE" in matrix_txt and "PRIVATE_OFFER" not in matrix_txt
    gj_doc = json.loads((kit_dir / "catalog/territory_boundaries_public.geojson").read_text(encoding="utf-8"))
    gj_slugs = {f["properties"]["territory_slug"] for f in gj_doc["features"]}
    assert len(gj_doc["features"]) == 5 and "scheldt_brabant_crossborder" not in gj_slugs

    assert (kit_dir / "assets/01_layers_res12.png").is_file() and (kit_dir / "assets/06_build_vs_buy.svg").is_file()
    assert not (kit_dir / "assets/05_map_scheldt_brabant_crossborder.svg").exists()
    assert (kit_dir / "assets/portal_previews/dr_corridor_public_m1.png").is_file()
    assert not (kit_dir / "assets/portal_previews/dr_be_v1_proptech_m1.png").exists()

    assert list(kit_dir.rglob("*.parquet")) == []
    for sm_slug, rid in (("brussels-uccle", "dr_sample_brussels_free"), ("arlon-lux-border", "dr_sample_arlon_lux_border")):
        idx_html = (kit_dir / f"samples/{sm_slug}/index.html").read_text(encoding="utf-8")
        assert "../../../../" not in idx_html and "../../legal/DIRECT_B2B_EULA_TEMPLATE.md" in idx_html
        assert "../../listings/README.md" in idx_html and 'href="qa/sample_01_address_grid_res12.txt"' in idx_html
        assert (kit_dir / f"samples/{sm_slug}/assets/{rid}_m1.svg").is_file()
        assert (kit_dir / f"samples/{sm_slug}/qa/sample_01_address_grid_res12.txt").is_file()
        assert ".badge-private" not in (kit_dir / f"samples/{sm_slug}/style.css").read_text(encoding="utf-8")
    for l_name in ("ATTRIBUTION_AND_LICENSES.txt", "DIRECT_B2B_EULA_TEMPLATE.md", "PRIVACY_GDPR_STATEMENT.md"):
        assert (kit_dir / "legal" / l_name).is_file()

    mf = json.loads(Path(dr["manifest_path"]).read_text(encoding="utf-8"))
    assert mf["schema_version"] == "datarade_editorial_kit_v1" and mf["guards"]["status"] == "PASS"
    assert mf["file_count"] == len(mf["files"]) and dr["total_files_count"] == mf["file_count"] + 1
    for entry in mf["files"]:
        assert proc.sha256_file(kit_dir / entry["path"]) == entry["sha256"]
    expected_bundle = hashlib.sha256("\n".join(f"{e['path']}:{e['sha256']}" for e in mf["files"]).encode("utf-8")).hexdigest()
    assert mf["bundle_sha256"] == expected_bundle == dr["bundle_sha256"]


def test_BUILDER_BUILD_03_datarade_audit_fail_fast_guards(builder_workspace: Path) -> None:
    """[BUILDER-BUILD-03] Verifies _audit_and_seal_datarade_kit rejects Parquet, PRIVATE_OFFER, S3 CLI, and secrets."""
    cfg = load_config(builder_workspace)
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)
    ctx = proc.load_upstream_context()
    counts = {"listings_count": 1, "catalog_files_count": 1, "assets_count": 0, "sample_pages_count": 0, "legal_files_count": 0}
    cases = (
        ("leak.parquet", b"PAR1", r"Forbidden Parquet"),
        ("s3_upload_manifest.json", b"{}", r"s3_upload_manifest"),
        ("private/hidden.md", b"# Secret\n", r"Forbidden private path"),
        ("listings/bad1.md", b"Offer mode: PRIVATE_OFFER\n", r"PRIVATE_OFFER"),
        ("listings/bad2.md", b"SKU: V1_PROPTECH_RESIDENTIAL\n", r"vertical SKU"),
        ("listings/bad3.md", ("Run: " + "aws" + " s3 sync data/ s3://bucket\n").encode("utf-8"), r"S3 CLI"),
        ("listings/bad4.md", b"Legacy region: eu-west-1\n", r"eu-west-1"),
        ("listings/bad5.md", b"Key: AKIAIOSFODNN7EXAMPLE\n", r"AWS key prefix"),
        ("listings/bad6.md", b"Legacy CRS: WGS84\n", r"Banned legacy CRS"),
        ("listings/bad7.md", b"Legacy CRS: WGS 84\n", r"Banned legacy CRS"),
        ("samples/style.css", b".badge-private { color: #F59E0B; }\n", r"private badge CSS"),
        ("listings/bad8.md", b"Host path: /home/alice/repo\n", r"host filesystem path"),
        ("listings/bad9.md", b"Creds: .aws/credentials\n", r"AWS credentials"),
    )
    for rel, payload, err_pat in cases:
        stage = builder_workspace / "stage_guard_check" / Path(rel).stem
        stage.mkdir(parents=True, exist_ok=True)
        (stage / "ok.md").write_text("# Clean OGC:CRS84\n", encoding="utf-8")
        target = stage / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        with pytest.raises(ValueError, match=rf"\[BUILDER-BUILD-03\].*{err_pat}"):
            proc._audit_and_seal_datarade_kit(ctx, stage, counts)
    for sym_name, sym_target in (
        ("sym_file.md", builder_workspace / "config/site_public_catalog.yaml"),
        ("sym_broken.md", builder_workspace / "missing.md"),
        ("sym_dir", builder_workspace / "config"),
    ):
        stage = builder_workspace / "stage_guard_check" / sym_name
        stage.mkdir(parents=True, exist_ok=True)
        (stage / "ok.md").write_text("# Clean OGC:CRS84\n", encoding="utf-8")
        (stage / sym_name).symlink_to(sym_target)
        with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Forbidden symlink"):
            proc._audit_and_seal_datarade_kit(ctx, stage, counts)
