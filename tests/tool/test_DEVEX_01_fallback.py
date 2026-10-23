# tests/tool/test_DEVEX_01_fallback.py
# VERSION ID: 02

from pathlib import Path
import pytest
from config.settings import load_config
from tools.toggle_aliases import generate_override_file


def test_DEVEX_01_fallback_run_resolution_auto_interactive_and_fail_fast(tmp_path: Path) -> None:
    """
    [TOOL-DEVEX-01], [GLOBAL-ARC-27] & [REG-GEN-SRC-01] Validates Option B stage fallback resolution:
    1. Fails fast with FileNotFoundError when zero compatible runs exist for an inactive dependency.
    2. Auto-selects when exactly 1 compatible run contains a non-empty stage directory.
    3. Prompts interactively via input_fn when >= 2 compatible runs exist and binds the chosen path.
    """
    ini_dir = tmp_path / "ini"
    ini_dir.mkdir()
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    execution_order = [
        {"idx": 0, "id": "ingest_overture_transit"},
        {"idx": 12, "id": "filter_entity_store"}
    ]

    (ini_dir / "00_global.ini").write_text(
        "[global]\nactive_toi = uccle_commune\ntoi_uccle_commune = [4.3100, 50.7600, 4.4000, 50.8300]\n",
        encoding="utf-8"
    )
    (ini_dir / "ingest_overture_transit.ini").write_text(
        "[ingest_overture_transit]\nenabled = True\ndepends_on = []\n"
        "overture_release = 2026-10-21.0\noverture_source_dataset = uccle_commune\n",
        encoding="utf-8"
    )
    (ini_dir / "filter_entity_store.ini").write_text(
        "[filter_entity_store]\nenabled = True\ndepends_on = [\"ingest_overture_transit\"]\n"
        "load_ingest_overture_transit_current_run = True\n"
        "fallback_ingest_overture_transit_dir = data/in/ingest_overture_transit_stable\n",
        encoding="utf-8"
    )

    with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\] Fail-Fast: No compatible run"):
        generate_override_file(
            {"filter_entity_store"},
            execution_order,
            ini_dir_name=ini_dir.as_posix(),
            override_dir=tmp_path / "override_fail",
            runs_base_dir=runs_dir
        )

    run1_stage = runs_dir / "ISO_20261020T100000_2026-10-21.0_uccle_commune_uccle_commune" / "00_ingest_overture_transit"
    run1_stage.mkdir(parents=True)
    (run1_stage / "places_place.parquet").write_bytes(b"PAR1")

    override_auto_dir = tmp_path / "override_auto"
    override_auto = generate_override_file(
        {"filter_entity_store"},
        execution_order,
        ini_dir_name=ini_dir.as_posix(),
        override_dir=override_auto_dir,
        runs_base_dir=runs_dir
    )
    assert f"fallback_ingest_overture_transit_dir = {run1_stage.as_posix()}" in override_auto.read_text(encoding="utf-8")

    run2_stage = runs_dir / "ISO_20261021T120000_2026-10-21.0_uccle_commune_uccle_commune" / "00_ingest_overture_transit"
    run2_stage.mkdir(parents=True)
    (run2_stage / "places_place.parquet").write_bytes(b"PAR1")

    override_inter_dir = tmp_path / "override_inter"
    override_inter = generate_override_file(
        {"filter_entity_store"},
        execution_order,
        ini_dir_name=ini_dir.as_posix(),
        override_dir=override_inter_dir,
        runs_base_dir=runs_dir,
        input_fn=lambda _: "2"
    )
    assert f"fallback_ingest_overture_transit_dir = {run1_stage.as_posix()}" in override_inter.read_text(encoding="utf-8")

    merged = load_config(
        ini_dir_name=ini_dir.as_posix(),
        override_dir_name=override_inter_dir.as_posix(),
        apply_override=True
    )
    assert merged["filter_entity_store.fallback_ingest_overture_transit_dir"] == run1_stage.as_posix()