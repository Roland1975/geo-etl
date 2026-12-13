# tests/tool/devex_cli/test_DEVEX_01_override_generation.py

import pytest

from config.settings import load_config
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.toggle_aliases import generate_override_file, update_ini_files


class TestDevex01OverrideGeneration(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-35] Validates non-destructive INI override generation and resolution."""

    def test_DEVEX_01_non_destructive_override_generation_and_resolution(self) -> None:
        ini_dir, runs_dir, ingest_raw, filter_raw = self.setup_mock_ini_environment()
        override_dir = self.tmp_path / "override"
        override_dir.mkdir()

        compat_stage = (
            runs_dir / "ISO_20261020T100000_2026-10-21.0_uccle_commune_uccle_commune" / "00_ingest_overture_transit"
        )
        compat_stage.mkdir(parents=True)
        (compat_stage / "places_place.parquet").write_bytes(b"PAR1")

        override_b = update_ini_files(
            {"filter_entity_store"},
            self.EXECUTION_ORDER,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=override_dir,
            runs_base_dir=runs_dir,
        )

        assert (ini_dir / "ingest_overture_transit.ini").read_text(encoding="utf-8") == ingest_raw
        assert (ini_dir / "filter_entity_store.ini").read_text(encoding="utf-8") == filter_raw
        assert override_b.exists()

        override_b_content = override_b.read_text(encoding="utf-8")
        assert override_b_content.startswith(f"; {override_b.as_posix()}\n")
        assert "VERSION ID:" not in override_b_content
        assert (
            "[global]\n"
            "active_toi = uccle_commune\n"
            "overture_release = 2026-10-21.0\n"
            "overture_source_dataset = uccle_commune"
        ) in override_b_content
        assert "[ingest_overture_transit]\nenabled = false" in override_b_content
        assert f"fallback_ingest_overture_transit_dir = {compat_stage.as_posix()}" in override_b_content
        assert "\nfallback_dir =" not in override_b_content

        merged_b = load_config(
            ini_dir_name=ini_dir.as_posix(), override_dir_name=override_dir.as_posix(), apply_override=True
        )
        assert merged_b["ingest_overture_transit.enabled"] is False
        assert merged_b["filter_entity_store.enabled"] is True
        assert merged_b["filter_entity_store.load_ingest_overture_transit_current_run"] is False

        override_b = override_b.rename(override_dir / "ISO_20261020000000_override.ini")
        override_a = generate_override_file(
            {"ingest_overture_transit", "filter_entity_store"},
            self.EXECUTION_ORDER,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=override_dir,
        )
        assert override_a.exists() and "[ingest_overture_transit]" not in override_a.read_text(encoding="utf-8")

        merged_a = load_config(
            ini_dir_name=ini_dir.as_posix(), override_dir_name=override_dir.as_posix(), apply_override=True
        )
        assert merged_a["ingest_overture_transit.enabled"] is True
        assert merged_a["filter_entity_store.load_ingest_overture_transit_current_run"] is True

        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            generate_override_file(
                {"ingest_overture_transit"},
                self.EXECUTION_ORDER,
                ini_dir_name=ini_dir.as_posix(),
                override_dir=override_dir,
                toi_override="nonexistent_toi_xyz",
            )

        infra_order = [{"idx": 0, "id": "infra_prep_gtfs"}]
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            generate_override_file(
                {"infra_prep_gtfs"},
                infra_order,
                ini_dir_name="ini",
                override_dir=override_dir,
                dag_name="infra",
                toi_override="nonexistent_toi_xyz",
            )
        infra_ok = generate_override_file(
            {"infra_prep_gtfs"},
            infra_order,
            ini_dir_name="ini",
            override_dir=override_dir,
            dag_name="infra",
            toi_override=None,
            gtfs_release_override="20261115",
        )
        infra_txt = infra_ok.read_text(encoding="utf-8")
        assert infra_ok.exists() and infra_ok.name.startswith("INFRA_")
        assert 'gtfs_release = "20261115"' in infra_txt and "gtfs_base_dir" not in infra_txt