# tests/test_BUILDER_BUILD_03_portal_build_and_cli.py

import hashlib
import json
from pathlib import Path
import pytest

from config.settings import load_config
from core.base_builder import BaseBuilder
from core.logic_build_portal import PortalBuilderProcessor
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
    assert res_pub["target"] == "public"
    assert "private" not in res_pub
    assert res_pub["public"]["rendered_pages_count"] == 10
    assert res_pub["public"]["sample_pages_count"] == 4
    assert res_pub["public"]["dataset_portal_pages_count"] == 6

    pub_dir = Path(res_pub["public"]["public_dist_dir"])
    assert list(pub_dir.rglob("*.parquet")) == []
    assert len(list((pub_dir / "samples/arlon-lux-border/assets").glob("dr_sample_arlon_lux_border_*.svg"))) == 2
    assert len(list((pub_dir / "datasets/benelux-fr-de/portal/assets").glob("dr_corridor_public_*.svg"))) == 2
    assert (pub_dir / "datasets/benelux-fr-de/portal/qa/pro_full_04_urban_poles_ref.txt").is_file()
    assert PublishPublicTool(root_dir=builder_workspace, config=cfg).audit_public_dist(pub_dir)["status"] == "PASS"

    res_all = proc.run_build(target="all")
    assert res_all["target"] == "all"
    assert "private" not in res_all
    assert res_all["public"]["rendered_pages_count"] == 10
    assert res_all["public"]["sample_pages_count"] == 4
    assert res_all["public"]["dataset_portal_pages_count"] == 6

    with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Invalid build target"):
        proc.run_build(target="private")

    cli_tool = BuildPortalTool(root_dir=builder_workspace, config=cfg)
    cli_tool.execute(target="public", emit_json=True)
    json_payload = json.loads(capsys.readouterr().out)
    assert json_payload["target"] == "public"
    assert "private" not in json_payload
    assert json_payload["public"]["rendered_pages_count"] == 10
    assert json_payload["public"]["sample_pages_count"] == 4
    assert json_payload["public"]["dataset_portal_pages_count"] == 6

    cli_tool.execute(target="public", emit_json=False)
    ansi_out = capsys.readouterr().out
    assert "\033[" in ansi_out
    assert "[BUILD-PORTAL]" in ansi_out
    assert "[PUBLIC OK]" in ansi_out

    rc = build_portal_main(["--root-dir", builder_workspace.as_posix(), "--target", "public", "--json"])
    assert rc == 0
    main_payload = json.loads(capsys.readouterr().out)
    assert main_payload["target"] == "public"
    assert main_payload["public"]["sample_pages_count"] == 4
    assert main_payload["public"]["dataset_portal_pages_count"] == 6

    with pytest.raises(SystemExit) as exc_info:
        build_portal_main(["--root-dir", builder_workspace.as_posix(), "--target", "private"])
    assert exc_info.value.code == 2


def test_BUILDER_BUILD_03_base_builder_hygiene_and_io_utilities(builder_workspace: Path) -> None:
    """[BUILDER-BUILD-03] Verifies CRS/violet text hygiene, atomic file writes, sha256_file, and compact counts."""
    cfg = load_config(builder_workspace)
    builder = BaseBuilder(root_dir=builder_workspace, config=cfg)

    builder.assert_text_hygiene("CRS: OGC:CRS84 | bg: #0B1120", "clean_sample.html")

    for banned_crs in ("EPSG:4326", "EPSG:3812"):
        with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Banned legacy CRS"):
            builder.assert_text_hygiene(f"Legacy {banned_crs} notice", "crs_check.html")

    for banned_hex in ("#CC79A7", "#332288", "#882255"):
        with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Banned violet hex"):
            builder.assert_text_hygiene(f"color: {banned_hex};", "palette_check.css")

    target_dir = builder_workspace / "atomic_check"
    written = builder.atomic_write_text(target_dir / "note.txt", "OGC:CRS84 #0B1120\n")
    assert written.read_text(encoding="utf-8") == "OGC:CRS84 #0B1120\n"
    assert list(target_dir.glob("*.tmp.*")) == []

    expected_sha = hashlib.sha256(b"OGC:CRS84 #0B1120\n").hexdigest()
    assert builder.sha256_file(written) == expected_sha

    assert builder.format_compact_count(14_968_592) == "14.97M"
    assert builder.format_compact_count(48_000) == "48.0k"
    assert builder.format_compact_count(820) == "820"


def test_BUILDER_BUILD_03_mini_portal_fail_fast_guards(builder_workspace: Path) -> None:
    """[BUILDER-BUILD-03] Verifies Fail-Fast rejection for PRIVATE_OFFER, invalid portal_kind, and unsafe paths."""
    cfg = load_config(builder_workspace)
    proc = PortalBuilderProcessor(root_dir=builder_workspace, config=cfg)
    datarade_dir = proc.resolve_exports_release_dir()["datarade_dir"]
    out_dir = builder_workspace / "data/isfyou-builder/dist/public_guard_check"
    base_entry = {
        "slug": "be-guard",
        "territory_slug": "be_national",
        "route_id": "dr_be_public",
        "title": "Belgium National",
        "sku_id": "PRO_FULL",
        "portal_entry_rel": "datasets/belgium-national/portal/index.html",
        "source_portal_subpath": "docs/portal/be_national/public/PRO_FULL",
    }

    with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*Unsupported public mini-portal kind"):
        proc._copy_and_rewrite_mini_portal(datarade_dir, base_entry, out_dir, "private", {})

    with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*sku_id"):
        proc._copy_and_rewrite_mini_portal(datarade_dir, {**base_entry, "sku_id": "PRIVATE_OFFER"}, out_dir, "public", {})

    with pytest.raises(ValueError, match=r"\[BUILDER-BUILD-03\].*portal_entry_rel"):
        proc._copy_and_rewrite_mini_portal(datarade_dir, {**base_entry, "portal_entry_rel": "../escape/index.html"}, out_dir, "public", {})

    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-BUILD-03\].*Missing upstream mini-portal directory"):
        proc._copy_and_rewrite_mini_portal(
            datarade_dir, {**base_entry, "source_portal_subpath": "docs/portal/missing/public/PRO_FULL"}, out_dir, "public", {}
        )
