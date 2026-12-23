# tests/test_BUILDER_ARCH_01_config_and_sources.py

import json
from pathlib import Path
import pytest

from config.settings import load_config
from core.logic_build_portal import PortalBuilderProcessor
from tests.mixin_builder_fixture import BuilderFixtureMixin


def test_BUILDER_ARCH_01_strict_config_and_canonical_paths(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] Verifies StrictConfig Fail-Fast lookups, canonical paths, and missing INI rejection."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=False)
    cfg = load_config(ws)

    assert cfg["sources.exports_pin"] == "data/pins/exports/commercial_v1_01"
    assert cfg["sources.catalog_version"] == "v1.01"
    assert cfg["sources.ssot_build_id"] == "b671-lot295.1"
    assert cfg["sources.require_ssot_snapshot"] is False
    assert cfg["paths.public_dist_dir"] == "data/isfyou-builder/dist/public"
    assert cfg["paths.datarade_dist_dir"] == "data/isfyou-builder/dist/datarade"
    assert cfg["paths.site_out_dir"] == "/site_out"
    assert not any("private" in k.lower() for k in cfg)

    with pytest.raises(AttributeError, match="Permissive config.get"):
        cfg.get("sources.catalog_version")
    with pytest.raises(KeyError, match="Missing required configuration key"):
        _ = cfg["sources.nonexistent_key"]
    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-ARCH-01\]"):
        load_config(tmp_path / "missing_workspace")


def test_BUILDER_ARCH_01_upstream_sources_and_ssot_validation(tmp_path: Path) -> None:
    """[BUILDER-ARCH-01] Verifies read-only upstream context loading, SSOT optional vs required modes, and missing pin."""
    ws = BuilderFixtureMixin.create_hermetic_workspace(tmp_path, with_ssot=False)
    cfg = load_config(ws)
    proc = PortalBuilderProcessor(root_dir=ws, config=cfg)

    ctx = proc.load_upstream_context()
    assert ctx["ssot"]["available"] is False
    assert len(ctx["territory_metrics"]) == 5
    for slug in (
        "benelux_fr_de_corridor",
        "be_national",
        "lu_crossborder_basin",
        "sample_brussels_uccle",
        "sample_arlon_lux_border",
    ):
        assert slug in ctx["territory_metrics"]

    cfg["sources.require_ssot_snapshot"] = True
    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-ARCH-01\].*Required geo-etl SSOT snapshot missing"):
        proc.validate_ssot_snapshot()

    ssot_dir = ws / "data/ssot/b671-lot295.1"
    ssot_dir.mkdir(parents=True, exist_ok=True)
    (ssot_dir / "ssot_manifest.json").write_text(
        json.dumps({"build_id": "b999-wrong"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match=r"\[BUILDER-ARCH-01\].*SSOT build_id mismatch"):
        proc.validate_ssot_snapshot()

    (ssot_dir / "ssot_manifest.json").write_text(
        json.dumps({"build_id": "b671-lot295.1", "scope": "portable"}), encoding="utf-8"
    )
    ssot_ok = proc.validate_ssot_snapshot()
    assert ssot_ok["available"] is True
    assert ssot_ok["build_id"] == "b671-lot295.1"

    cfg["sources.exports_pin"] = "data/pins/exports/missing_pin"
    with pytest.raises(FileNotFoundError, match=r"\[BUILDER-ARCH-01\].*Locked exports pin does not exist"):
        proc.resolve_exports_release_dir()
