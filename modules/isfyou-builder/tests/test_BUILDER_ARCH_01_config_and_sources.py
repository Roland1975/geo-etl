# tests/test_BUILDER_ARCH_01_config_and_sources.py

import json
from pathlib import Path
from typing import Any, Dict
import pytest
import yaml

from config.settings import load_config
from core.logic_build_portal import PortalBuilderProcessor
from tests.mixin_builder_fixture import BuilderFixtureMixin


def test_BUILDER_ARCH_01_strict_config_and_canonical_paths(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] Verifies sealed [sources] keys, legacy key rejection, and canonical paths."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    cfg = load_config(ws)

    assert cfg["sources.release_id"] == "v1.03.01"
    assert cfg["sources.build_id"] == "b775-lot327.2"
    assert cfg["sources.pins_root_dir"] == "data/pins"
    assert cfg["sources.common_root_dir"] == "data/common"
    assert cfg["sources.ssot_root_dir"] == "data/ssot"
    assert cfg["sources.require_ssot_snapshot"] is True
    assert cfg["paths.public_dist_dir"] == "data/isfyou-builder/dist/public"
    assert cfg["paths.datarade_dist_dir"] == "data/isfyou-builder/dist/datarade"
    assert cfg["paths.site_out_dir"] == "/site_out"
    assert not any("private" in k.lower() for k in cfg)

    for legacy_key in ("sources.exports_pin", "sources.catalog_version", "sources.ssot_build_id"):
        with pytest.raises(KeyError, match="Missing required configuration key"):
            _ = cfg[legacy_key]

    with pytest.raises(AttributeError, match="Permissive config.get"):
        cfg.get("sources.release_id")
    with pytest.raises(KeyError, match="Missing required configuration key"):
        _ = cfg["sources.nonexistent_key"]
    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-ARCH-01\]"):
        load_config(tmp_path / "missing_workspace")


def test_BUILDER_ARCH_01_triangle_happy_path_and_latest_guards(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] Verifies full 3-way triangle load, latest rejection, and RELEASE status gate."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    cfg = load_config(ws)
    proc = PortalBuilderProcessor(root_dir=ws, config=cfg)

    ctx = proc.load_upstream_context()
    assert ctx["release_id"] == "v1.03.01"
    assert ctx["build_id"] == "b775-lot327.2"
    assert ctx["ssot"]["available"] is True
    assert ctx["ssot"]["common_files_verified"] == 14
    assert ctx["ssot"]["origin_dag"] == "exports"
    assert ctx["ssot"]["promotion_mode"] == "PATCH_EXPORTS"
    assert ctx["ssot"]["change_reason"] == "Fix SVG basemap topo-parks and topo-roads resolution on OVERTURE Time Capsule"
    assert ctx["gtfs_operators_count"] == 13
    assert set(ctx["routing_index"].keys()) == {
        "dr_corridor_public",
        "dr_be_public",
        "dr_lu_cb_public",
        "dr_sample_brussels_free",
        "dr_sample_arlon_lux_border",
    }
    assert len(ctx["territory_metrics"]) == 5

    for key, bad_val in (
        ("sources.release_id", "latest"),
        ("sources.build_id", "latest"),
        ("sources.pins_root_dir", "data/pins/latest"),
        ("sources.common_root_dir", "data/common/latest"),
        ("sources.ssot_root_dir", "data/ssot/latest"),
    ):
        bad_cfg = load_config(ws)
        bad_cfg[key] = bad_val
        bad_proc = PortalBuilderProcessor(root_dir=ws, config=bad_cfg)
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*latest"):
            bad_proc.resolve_exports_release_dir()
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*latest"):
            bad_proc.validate_ssot_snapshot()

    pin_path = ws / "data/pins/v1.03.01/release.json"
    orig_pin = pin_path.read_text(encoding="utf-8")

    pin_latest_rel = json.loads(orig_pin)
    pin_latest_rel["common_export_rel"] = "common/latest"
    pin_path.write_text(json.dumps(pin_latest_rel), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*latest"):
        proc.resolve_exports_release_dir()

    pin_draft = json.loads(orig_pin)
    pin_draft["status"] = "DRAFT"
    pin_path.write_text(json.dumps(pin_draft), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*RELEASE"):
        proc.resolve_exports_release_dir()
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*RELEASE"):
        proc.validate_ssot_snapshot()
    pin_path.write_text(orig_pin, encoding="utf-8")


def test_BUILDER_ARCH_01_certification_sha256_and_ssot_parity(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] Verifies Stage 40 certification, 14-file SHA-256 integrity, and 3-way SSOT parity."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    cfg = load_config(ws)
    proc = PortalBuilderProcessor(root_dir=ws, config=cfg)

    common_mf_path = ws / "data/common/v1.03.01_b775-lot327.2/common_manifest.json"
    orig_common_mf = common_mf_path.read_text(encoding="utf-8")

    cert_mutations: tuple[tuple[str, Any], ...] = (
        ("status", "FAIL"),
        ("global_status", "FAIL"),
        ("exit_code", 1),
        ("exit_code", False),
        ("release_mode", "SANDBOX_DRAFT"),
    )
    for field, bad_val in cert_mutations:
        doc: Dict[str, Any] = json.loads(orig_common_mf)
        doc["certification"][field] = bad_val
        common_mf_path.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*Stage 40 certification"):
            proc.validate_ssot_snapshot()
    common_mf_path.write_text(orig_common_mf, encoding="utf-8")

    # 1. Mismatched common_bundle_sha256 between release.json and common_manifest.json
    bad_sha_doc = json.loads(orig_common_mf)
    bad_sha_doc["bundle_sha256"] = "0" * 64
    common_mf_path.write_text(json.dumps(bad_sha_doc), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*Common bundle_sha256 parity mismatch"):
        proc.validate_ssot_snapshot()
    common_mf_path.write_text(orig_common_mf, encoding="utf-8")

    # 2. Tamper one of the 14 common files (same length to exercise SHA-256 check, then different size)
    target_file = ws / "data/common/v1.03.01_b775-lot327.2/exports_meta/MASTER_CATALOG_AND_PRICING_MATRIX.md"
    orig_target = target_file.read_text(encoding="utf-8")
    target_file.write_text("# Tamper Catalog\n"[: len(orig_target)], encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*SHA-256 mismatch"):
        proc.validate_ssot_snapshot()
    target_file.write_text(orig_target + "EXTRA", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*Size mismatch"):
        proc.validate_ssot_snapshot()
    target_file.write_text(orig_target, encoding="utf-8")

    # 3. SSOT bundle_sha256 and build_id parity checks
    ssot_mf_path = ws / "data/ssot/b775-lot327.2/ssot_manifest.json"
    orig_ssot = ssot_mf_path.read_text(encoding="utf-8")
    bad_ssot_sha = json.loads(orig_ssot)
    bad_ssot_sha["bundle_sha256"] = "f" * 64
    ssot_mf_path.write_text(json.dumps(bad_ssot_sha), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*3-way SSOT bundle_sha256 parity mismatch"):
        proc.validate_ssot_snapshot()

    bad_ssot_bid = json.loads(orig_ssot)
    bad_ssot_bid["build_id"] = "b999-wrong"
    ssot_mf_path.write_text(json.dumps(bad_ssot_bid), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*SSOT build_id mismatch"):
        proc.validate_ssot_snapshot()

    # 4. Missing ssot_manifest.json: required=True raises, required=False degrades cleanly
    ssot_mf_path.unlink()
    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-ARCH-01\].*Required geo-etl SSOT snapshot missing"):
        proc.validate_ssot_snapshot()

    cfg["sources.require_ssot_snapshot"] = False
    ssot_opt = proc.validate_ssot_snapshot()
    assert ssot_opt["available"] is False
    assert ssot_opt["common_files_verified"] == 14
    assert ssot_opt["origin_dag"] == "exports"
    assert ssot_opt["promotion_mode"] == "PATCH_EXPORTS"
    assert ssot_opt["change_reason"] == "Fix SVG basemap topo-parks and topo-roads resolution on OVERTURE Time Capsule"


def test_BUILDER_ARCH_01_routing_and_gtfs_cross_checks(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] [BUILDER-SITE-02] Verifies routing CSV contract and GTFS operator count cross-checks."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    cfg = load_config(ws)
    proc = PortalBuilderProcessor(root_dir=ws, config=cfg)

    cat_path = ws / "config/site_public_catalog.yaml"
    orig_cat = cat_path.read_text(encoding="utf-8")

    # 1. Unknown route_id rejected
    cat_doc = yaml.safe_load(orig_cat)
    cat_doc["public_datasets"][0]["route_id"] = "dr_unknown_route"
    cat_path.write_text(yaml.safe_dump(cat_doc), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*Unknown route_id"):
        proc.load_upstream_context()

    # 2. Inactive route (enabled=false) rejected
    cat_doc = yaml.safe_load(orig_cat)
    cat_doc["public_datasets"][0]["route_id"] = "sf_corridor_pro_full"
    cat_path.write_text(yaml.safe_dump(cat_doc), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*Route contract violation"):
        proc.load_upstream_context()

    # 3. PRIVATE_OFFER route rejected for public dataset
    cat_doc = yaml.safe_load(orig_cat)
    cat_doc["public_datasets"][1]["route_id"] = "dr_be_v1_proptech"
    cat_doc["public_datasets"][1]["sku_id"] = "V1_PROPTECH_RESIDENTIAL"
    cat_path.write_text(yaml.safe_dump(cat_doc), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*Route contract violation"):
        proc.load_upstream_context()
    cat_path.write_text(orig_cat, encoding="utf-8")

    # 4. GTFS count mismatch between CSV (14 active) and common_manifest.json (13) rejected
    gtfs_path = ws / "data/common/v1.03.01_b775-lot327.2/catalog/gtfs_sources_cfg.csv"
    gtfs_path.write_text(gtfs_path.read_text(encoding="utf-8") + "EXTRA_OP,LU,true\n", encoding="utf-8")
    BuilderFixtureMixin.seal_common_bundle(ws, gtfs_count=13)
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*GTFS active operators count mismatch"):
        proc.load_upstream_context()


def test_BUILDER_ARCH_01_release_id_format_and_additive_metadata_parity(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] Verifies vX.XX(.YY) release_id regex, additive metadata parity, and legacy compatibility."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    proc = PortalBuilderProcessor(root_dir=ws, config=load_config(ws))

    # 1. Malformed release_id values rejected Fail-Fast in both resolver methods
    for bad_rel in ("1.03.01", "v1", "v1.03.1", "v1.03.001", "v1.03-rc1"):
        bad_cfg = load_config(ws)
        bad_cfg["sources.release_id"] = bad_rel
        bad_proc = PortalBuilderProcessor(root_dir=ws, config=bad_cfg)
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*Invalid release_id format"):
            bad_proc.resolve_exports_release_dir()
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*Invalid release_id format"):
            bad_proc.validate_ssot_snapshot()

    pin_path = ws / "data/pins/v1.03.01/release.json"
    common_mf_path = ws / "data/common/v1.03.01_b775-lot327.2/common_manifest.json"
    orig_pin = pin_path.read_text(encoding="utf-8")
    orig_common = common_mf_path.read_text(encoding="utf-8")

    # 2. Value mismatch on each additive field rejected
    for field in ("origin_dag", "promotion_mode", "change_reason"):
        doc = json.loads(orig_common)
        doc[field] = "MISMATCHED_VALUE"
        common_mf_path.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(ValueError, match=rf"\[BUILDER-ARCH-01\].*{field}.*parity mismatch"):
            proc.validate_ssot_snapshot()
    common_mf_path.write_text(orig_common, encoding="utf-8")

    # 3. Asymmetric presence (pin-only and common-only) rejected
    common_drop = json.loads(orig_common)
    common_drop.pop("origin_dag")
    common_mf_path.write_text(json.dumps(common_drop), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*origin_dag"):
        proc.validate_ssot_snapshot()
    common_mf_path.write_text(orig_common, encoding="utf-8")

    pin_drop = json.loads(orig_pin)
    pin_drop.pop("promotion_mode")
    pin_path.write_text(json.dumps(pin_drop), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*promotion_mode"):
        proc.validate_ssot_snapshot()
    pin_path.write_text(orig_pin, encoding="utf-8")

    # 4. Empty, whitespace, and non-string additive values rejected
    for bad_val in ("", "   ", 123):
        p_doc, c_doc = json.loads(orig_pin), json.loads(orig_common)
        p_doc["change_reason"] = bad_val
        c_doc["change_reason"] = bad_val
        pin_path.write_text(json.dumps(p_doc), encoding="utf-8")
        common_mf_path.write_text(json.dumps(c_doc), encoding="utf-8")
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*change_reason"):
            proc.validate_ssot_snapshot()

    # 5. Backward compatibility: v1.03 profile (promotion_mode only) and legacy absence of all 3 fields
    p_v103 = json.loads(orig_pin)
    p_v103.pop("origin_dag")
    p_v103.pop("change_reason")
    p_v103["promotion_mode"] = "QUASI_E2E_COLD"
    pin_path.write_text(json.dumps(p_v103), encoding="utf-8")
    BuilderFixtureMixin.seal_common_bundle(ws)
    res_v103 = proc.validate_ssot_snapshot()
    assert res_v103["promotion_mode"] == "QUASI_E2E_COLD"
    assert res_v103["origin_dag"] is None and res_v103["change_reason"] is None

    p_legacy = json.loads(orig_pin)
    for field in ("origin_dag", "change_reason", "promotion_mode"):
        p_legacy.pop(field, None)
    pin_path.write_text(json.dumps(p_legacy), encoding="utf-8")
    BuilderFixtureMixin.seal_common_bundle(ws)
    res_legacy = proc.validate_ssot_snapshot()
    assert res_legacy["origin_dag"] is None and res_legacy["change_reason"] is None and res_legacy["promotion_mode"] is None
