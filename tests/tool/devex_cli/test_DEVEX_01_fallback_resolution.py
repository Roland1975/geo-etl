# tests/tool/devex_cli/test_DEVEX_01_fallback_resolution.py
# VERSION ID: 02

import pytest

from config.settings import load_config
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.toggle_aliases import generate_override_file


class TestDevex01FallbackResolution(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-01], [GLOBAL-ARC-27] & [REG-GEN-SRC-01] Validates auto, partial-run, interactive, and Fail-Fast fallback resolution."""

    def test_DEVEX_01_fallback_run_resolution_auto_interactive_and_fail_fast(self) -> None:
        ini_dir, runs_dir, _, _ = self.setup_mock_ini_environment()

        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\] Fail-Fast: No compatible run"):
            generate_override_file(
                {"filter_entity_store"},
                self.EXECUTION_ORDER,
                ini_dir_name=ini_dir.as_posix(),
                override_dir=self.tmp_path / "override_fail",
                runs_base_dir=runs_dir,
            )

        run1_root = runs_dir / "ISO_20261020T100000_2026-10-21.0_uccle_commune_uccle_commune"
        other_stage = run1_root / "10_build_entity_store"
        other_stage.mkdir(parents=True)
        (other_stage / "places_place.parquet").write_bytes(b"PAR1")

        override_partial_dir = self.tmp_path / "override_partial"
        override_partial = generate_override_file(
            {"filter_entity_store"},
            self.EXECUTION_ORDER,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=override_partial_dir,
            runs_base_dir=runs_dir,
        )
        assert (
            f"fallback_ingest_overture_transit_dir = {(run1_root / '00_ingest_overture_transit').as_posix()}"
            in override_partial.read_text(encoding="utf-8")
        )

        run1_stage = run1_root / "00_ingest_overture_transit"
        run1_stage.mkdir(parents=True, exist_ok=True)
        (run1_stage / "places_place.parquet").write_bytes(b"PAR1")

        override_auto_dir = self.tmp_path / "override_auto"
        override_auto = generate_override_file(
            {"filter_entity_store"},
            self.EXECUTION_ORDER,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=override_auto_dir,
            runs_base_dir=runs_dir,
        )
        assert f"fallback_ingest_overture_transit_dir = {run1_stage.as_posix()}" in override_auto.read_text(encoding="utf-8")

        run2_stage = (
            runs_dir / "ISO_20261021T120000_2026-10-21.0_uccle_commune_uccle_commune" / "00_ingest_overture_transit"
        )
        run2_stage.mkdir(parents=True)
        (run2_stage / "places_place.parquet").write_bytes(b"PAR1")

        override_inter_dir = self.tmp_path / "override_inter"
        override_inter = generate_override_file(
            {"filter_entity_store"},
            self.EXECUTION_ORDER,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=override_inter_dir,
            runs_base_dir=runs_dir,
            input_fn=lambda _: "2",
        )
        assert f"fallback_ingest_overture_transit_dir = {run1_stage.as_posix()}" in override_inter.read_text(encoding="utf-8")

        merged = load_config(
            ini_dir_name=ini_dir.as_posix(), override_dir_name=override_inter_dir.as_posix(), apply_override=True
        )
        assert merged["filter_entity_store.fallback_ingest_overture_transit_dir"] == run1_stage.as_posix()