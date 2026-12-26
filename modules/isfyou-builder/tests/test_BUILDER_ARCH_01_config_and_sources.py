# tests/test_BUILDER_ARCH_01_config_and_sources.py

from pathlib import Path
from typing import Any, Dict, Tuple
import pytest

from config.settings import load_config
from core.logic_build_portal import PortalBuilderProcessor
from tests.fixture_payloads import mutated_json, mutated_text, mutated_yaml
from tests.mixin_builder_fixture import BuilderFixtureMixin


def test_BUILDER_ARCH_01_strict_config_and_canonical_paths(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] Verifies sealed [sources] keys, legacy key rejection, and canonical paths."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    cfg = load_config(ws)

    expected_cfg: Tuple[Tuple[str, Any], ...] = (
        ("sources.release_id", "v1.03.01"), ("sources.build_id", "b775-lot327.2"),
        ("sources.pins_root_dir", "data/pins"), ("sources.common_root_dir", "data/common"),
        ("sources.ssot_root_dir", "data/ssot"), ("sources.require_ssot_snapshot", True),
        ("paths.public_dist_dir", "data/isfyou-builder/dist/public"),
        ("paths.datarade_dist_dir", "data/isfyou-builder/dist/datarade"),
        ("paths.site_out_dir", "/site_out"),
    )
    for key, val in expected_cfg:
        assert cfg[key] == val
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
    proc = PortalBuilderProcessor(root_dir=ws, config=load_config(ws))

    ctx = proc.load_upstream_context()
    assert ctx["release_id"] == "v1.03.01" and ctx["build_id"] == "b775-lot327.2"
    assert ctx["ssot"]["available"] is True and ctx["ssot"]["common_files_verified"] == 14
    assert ctx["ssot"]["origin_dag"] == "exports" and ctx["ssot"]["promotion_mode"] == "PATCH_EXPORTS"
    assert ctx["ssot"]["change_reason"] == "Fix SVG basemap topo-parks and topo-roads resolution on OVERTURE Time Capsule"
    assert ctx["gtfs_operators_count"] == 13 and len(ctx["territory_metrics"]) == 5
    assert set(ctx["routing_index"].keys()) == {
        "dr_corridor_public", "dr_be_public", "dr_lu_cb_public", "dr_sample_brussels_free", "dr_sample_arlon_lux_border",
    }

    for key, bad_val in (
        ("sources.release_id", "latest"), ("sources.build_id", "latest"),
        ("sources.pins_root_dir", "data/pins/latest"), ("sources.common_root_dir", "data/common/latest"),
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
    with mutated_json(pin_path, lambda d: d.__setitem__("common_export_rel", "common/latest")):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*latest"):
            proc.resolve_exports_release_dir()
    with mutated_json(pin_path, lambda d: d.__setitem__("status", "DRAFT")):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*RELEASE"):
            proc.resolve_exports_release_dir()
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*RELEASE"):
            proc.validate_ssot_snapshot()

    for bad_bid in ("../escape", "a/b", "a\\b", "b1..b2", ".hidden"):
        bad_cfg = load_config(ws)
        bad_cfg["sources.build_id"] = bad_bid
        bad_proc = PortalBuilderProcessor(root_dir=ws, config=bad_cfg)
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\]"):
            bad_proc.resolve_exports_release_dir()
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\]"):
            bad_proc.validate_ssot_snapshot()

    for root_key, child_name, err_pat in (
        ("sources.common_root_dir", "v1.03.01_b775-lot327.2", r"\[BUILDER-ARCH-01\].*common_root"),
        ("sources.ssot_root_dir", "b775-lot327.2", r"\[BUILDER-ARCH-01\].*ssot_root"),
    ):
        ext_target = tmp_path / f"escape_{child_name}"
        sym_root = tmp_path / f"sym_root_{child_name}"
        ext_target.mkdir()
        sym_root.mkdir()
        (sym_root / child_name).symlink_to(ext_target)
        bad_cfg = load_config(ws)
        bad_cfg[root_key] = sym_root.as_posix()
        bad_proc = PortalBuilderProcessor(root_dir=ws, config=bad_cfg)
        with pytest.raises(ValueError, match=err_pat):
            bad_proc.resolve_exports_release_dir()
        with pytest.raises(ValueError, match=err_pat):
            bad_proc.validate_ssot_snapshot()

    latest_run = tmp_path / "latest" / "run_20261223_000000"
    (latest_run / "release_v1.03.01" / "datarade").mkdir(parents=True)
    via_latest = ws / "data/pins/v1.03.01/exports_via_latest"
    via_latest.symlink_to(latest_run)
    try:
        with mutated_json(pin_path, lambda d: d["exports"].__setitem__("symlink", "exports_via_latest")):
            with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*latest"):
                proc.resolve_exports_release_dir()
    finally:
        via_latest.unlink(missing_ok=True)


def test_BUILDER_ARCH_01_certification_sha256_and_ssot_parity(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] Verifies Stage 40 certification, 14-file SHA-256 integrity, and 3-way SSOT parity."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    cfg = load_config(ws)
    proc = PortalBuilderProcessor(root_dir=ws, config=cfg)
    common_mf_path = ws / "data/common/v1.03.01_b775-lot327.2/common_manifest.json"

    cert_mutations: Tuple[Tuple[str, Any], ...] = (
        ("status", "FAIL"), ("global_status", "FAIL"), ("exit_code", 1),
        ("exit_code", False), ("release_mode", "SANDBOX_DRAFT"),
    )
    for field, bad_val in cert_mutations:
        with mutated_json(common_mf_path, lambda d: d["certification"].__setitem__(field, bad_val)):
            with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*Stage 40 certification"):
                proc.validate_ssot_snapshot()

    # 1. Mismatched common_bundle_sha256 between release.json and common_manifest.json
    with mutated_json(common_mf_path, lambda d: d.__setitem__("bundle_sha256", "0" * 64)):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*Common bundle_sha256 parity mismatch"):
            proc.validate_ssot_snapshot()

    # 2. Tamper one of the 14 common files (same length to exercise SHA-256 check, then different size)
    target_file = ws / "data/common/v1.03.01_b775-lot327.2/exports_meta/MASTER_CATALOG_AND_PRICING_MATRIX.md"
    orig_target = target_file.read_text(encoding="utf-8")
    with mutated_text(target_file, "# Tamper Catalog\n"[: len(orig_target)]):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*SHA-256 mismatch"):
            proc.validate_ssot_snapshot()
    with mutated_text(target_file, orig_target + "EXTRA"):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*Size mismatch"):
            proc.validate_ssot_snapshot()

    # 3. SSOT bundle_sha256 and build_id parity checks
    ssot_mf_path = ws / "data/ssot/b775-lot327.2/ssot_manifest.json"
    with mutated_json(ssot_mf_path, lambda d: d.__setitem__("bundle_sha256", "f" * 64)):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*3-way SSOT bundle_sha256 parity mismatch"):
            proc.validate_ssot_snapshot()
    with mutated_json(ssot_mf_path, lambda d: d.__setitem__("build_id", "b999-wrong")):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*SSOT build_id mismatch"):
            proc.validate_ssot_snapshot()

    # 4. Missing ssot_manifest.json: required=True raises, required=False degrades cleanly
    ssot_mf_path.unlink()
    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-ARCH-01\].*Required geo-etl SSOT snapshot missing"):
        proc.validate_ssot_snapshot()

    cfg["sources.require_ssot_snapshot"] = False
    ssot_opt = proc.validate_ssot_snapshot()
    assert ssot_opt["available"] is False and ssot_opt["common_files_verified"] == 14
    assert ssot_opt["origin_dag"] == "exports" and ssot_opt["promotion_mode"] == "PATCH_EXPORTS"
    assert ssot_opt["change_reason"] == "Fix SVG basemap topo-parks and topo-roads resolution on OVERTURE Time Capsule"


def test_BUILDER_ARCH_01_routing_and_gtfs_cross_checks(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] [BUILDER-SITE-02] Verifies routing CSV contract and GTFS operator count cross-checks."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    proc = PortalBuilderProcessor(root_dir=ws, config=load_config(ws))
    cat_path = ws / "config/site_public_catalog.yaml"

    with mutated_yaml(cat_path, lambda d: d["public_datasets"][0].__setitem__("route_id", "dr_unknown_route")):
        with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*Unknown route_id"):
            proc.load_upstream_context()
    with mutated_yaml(cat_path, lambda d: d["public_datasets"][0].__setitem__("route_id", "sf_corridor_pro_full")):
        with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*Route contract violation"):
            proc.load_upstream_context()
    with mutated_yaml(cat_path, lambda d: d["public_datasets"][1].update({"route_id": "dr_be_v1_proptech", "sku_id": "V1_PROPTECH_RESIDENTIAL"})):
        with pytest.raises(ValueError, match=r"\[BUILDER-SITE-02\].*Route contract violation"):
            proc.load_upstream_context()

    gtfs_path = ws / "data/common/v1.03.01_b775-lot327.2/catalog/gtfs_sources_cfg.csv"
    gtfs_path.write_text(gtfs_path.read_text(encoding="utf-8") + "EXTRA_OP,LU,true\n", encoding="utf-8")
    BuilderFixtureMixin.seal_common_bundle(ws, gtfs_count=13)
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*GTFS active operators count mismatch"):
        proc.load_upstream_context()


def test_BUILDER_ARCH_01_release_id_format_and_additive_metadata_parity(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] Verifies vX.XX(.YY) release_id regex, additive metadata parity, and legacy compatibility."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=True)
    proc = PortalBuilderProcessor(root_dir=ws, config=load_config(ws))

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

    for field in ("origin_dag", "promotion_mode", "change_reason"):
        with mutated_json(common_mf_path, lambda d: d.__setitem__(field, "MISMATCHED_VALUE")):
            with pytest.raises(ValueError, match=rf"\[BUILDER-ARCH-01\].*{field}.*parity mismatch"):
                proc.validate_ssot_snapshot()

    with mutated_json(common_mf_path, lambda d: d.pop("origin_dag")):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*origin_dag"):
            proc.validate_ssot_snapshot()
    with mutated_json(pin_path, lambda d: d.pop("promotion_mode")):
        with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*promotion_mode"):
            proc.validate_ssot_snapshot()

    for bad_val in ("", "   ", 123):
        with mutated_json(pin_path, lambda d: d.__setitem__("change_reason", bad_val)), mutated_json(common_mf_path, lambda d: d.__setitem__("change_reason", bad_val)):
            with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*change_reason"):
                proc.validate_ssot_snapshot()

    def _to_v103(doc: Dict[str, Any]) -> None:
        doc.pop("origin_dag")
        doc.pop("change_reason")
        doc["promotion_mode"] = "QUASI_E2E_COLD"

    with mutated_json(pin_path, _to_v103):
        BuilderFixtureMixin.seal_common_bundle(ws)
        res_v103 = proc.validate_ssot_snapshot()
        assert res_v103["promotion_mode"] == "QUASI_E2E_COLD"
        assert res_v103["origin_dag"] is None and res_v103["change_reason"] is None

    with mutated_json(pin_path, lambda d: [d.pop(k, None) for k in ("origin_dag", "change_reason", "promotion_mode")]):
        BuilderFixtureMixin.seal_common_bundle(ws)
        res_legacy = proc.validate_ssot_snapshot()
        assert res_legacy["origin_dag"] is None and res_legacy["change_reason"] is None and res_legacy["promotion_mode"] is None
