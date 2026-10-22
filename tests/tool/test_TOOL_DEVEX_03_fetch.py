# tests/tool/test_TOOL_DEVEX_03_fetch.py
# VERSION ID: 10

from pathlib import Path
from unittest.mock import patch, MagicMock
import duckdb
import pytest

from config.settings import StrictConfig, OVERTURE_SCHEMAS
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder
from tools.audit_overture import audit_overture
from tools.fetch_overture import fetch_overture


@patch("subprocess.run")
@patch("tools.fetch_overture.load_config")
def test_TOOL_DEVEX_03_fetch_overture_override(mock_load_config: MagicMock, mock_subprocess: MagicMock) -> None:
    """
    [TOOL-DEVEX-03] Validates that fetch_overture defaults to Data Lake mode (fetch_all=True,
    downloading all 15 non-transit Overture schemas), supports Lean mode (fetch_all=False),
    and processes dataset overrides dynamically.
    """
    config = StrictConfig()
    config["global.overture_base_dir"] = "data/in/overture"
    config["global.active_toi"] = "uccle_churchill"
    config["global.toi_uccle_churchill"] = [4.34, 50.80, 4.37, 50.81]
    config["global.toi_colfontaine_commune"] = [3.81, 50.38, 3.88, 50.42]

    config["ingest_overture_transit.overture_release"] = "2026-10-21.0"
    config["ingest_overture_transit.places_place"] = True
    config["ingest_overture_transit.overture_source_dataset"] = "uccle_churchill"

    mock_load_config.return_value = config

    expected_all_count = len([s for s in OVERTURE_SCHEMAS if not s.startswith("transit_")])
    fetch_overture(dataset_override=None)
    assert mock_subprocess.call_count == expected_all_count, (
        "Default fetch_overture() must download all non-transit Overture schemas (fetch_all=True)."
    )
    mock_subprocess.reset_mock()

    fetch_overture(dataset_override=None, fetch_all=False)
    assert mock_subprocess.call_count == 1, "Lean mode (fetch_all=False) should only call active INI schemas."
    args1 = mock_subprocess.call_args[0][0]
    assert "4.34,50.8,4.37,50.81" in args1, "Default bounding box coordinates were not injected."
    assert "uccle_churchill" in args1[9], "Target path lacks default dataset injection."
    assert "data/in/overture" in args1[9], "Target path lacks base directory injection."

    mock_subprocess.reset_mock()

    fetch_overture(dataset_override="colfontaine_commune", fetch_all=False)
    assert mock_subprocess.call_count == 1, "Subprocess failed during override execution."
    args2 = mock_subprocess.call_args[0][0]
    assert "3.81,50.38,3.88,50.42" in args2, "Overridden bounding box coordinates were not injected."
    assert "colfontaine_commune" in args2[9], "Target path lacks overridden dataset injection."

    mock_subprocess.reset_mock()

    with pytest.raises(SystemExit):
        fetch_overture(dataset_override="unknown_toi", fetch_all=False)


def test_TOOL_DEVEX_03_audit_overture_raw_datalake(
    memory_db: duckdb.DuckDBPyConnection,
    tmp_path: Path
) -> None:
    """
    [TOOL-DEVEX-03], [TOOL-AUDIT-00] & [GLOBAL-ARC-28] Validates that audit_overture
    inspects raw Overture Parquet files in <overture_base_dir>/<release>/<dataset>/
    and physically streams audit_schema_overture_<dataset>.txt and
    audit_samples_overture_<dataset>.txt honoring global.audit_samples_limit.
    """
    overture_base = tmp_path / "data" / "in" / "overture"
    release_ver = "2026-10-21.0"
    dataset_name = "uccle_churchill"
    ds_dir = overture_base / release_ver / dataset_name
    ds_dir.mkdir(parents=True, exist_ok=True)

    contract = ParquetContractValidator._get_contract(
        "exec_ingest_overture_transit", theme="places", feature_type="place"
    )
    rows = [
        {
            "id": "'ov_place_1'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.81)'))",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "misc": (
                "{'name': 'Cafe Churchill', 'category': 'cafe', 'basic_category': 'cafe', "
                "'operating_status': 'open', 'street': 'Avenue Winston Churchill', "
                "'locality': 'Uccle', 'postcode': '1180', 'region': 'BRU', "
                "'websites': ['https://example.be']::VARCHAR[], "
                "'emails': []::VARCHAR[], 'socials': []::VARCHAR[], 'phones': ['+3220000000']::VARCHAR[], "
                "'confidence': 0.95}"
            )
        },
        {
            "id": "'ov_place_2'",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(4.36 50.815)'))",
            "theme": "'places'",
            "type": "'place'",
            "version": "2",
            "misc": (
                "{'name': 'Bistro Uccle', 'category': 'restaurant', 'basic_category': 'restaurant', "
                "'operating_status': 'open', 'street': 'Rue Vanderkindere', "
                "'locality': 'Uccle', 'postcode': '1180', 'region': 'BRU', "
                "'websites': []::VARCHAR[], "
                "'emails': []::VARCHAR[], 'socials': []::VARCHAR[], 'phones': []::VARCHAR[], "
                "'confidence': 0.88}"
            )
        }
    ]
    ContractMockBuilder.create_table(memory_db, "mock_raw_places", contract, rows)
    raw_pq = ds_dir / f"raw_places_place_{dataset_name}.parquet"
    memory_db.execute(f"COPY mock_raw_places TO '{raw_pq.as_posix()}' (FORMAT PARQUET)")

    config = StrictConfig({
        "engine.mode": "memory",
        "global.overture_base_dir": overture_base.as_posix(),
        "ingest_overture_transit.overture_release": release_ver,
        "global.audit_samples_limit": 2,
    })

    results = audit_overture(config_override=config)
    assert len(results) == 1
    schema_path, samples_path = results[0]

    assert schema_path == ds_dir / f"audit_schema_overture_{dataset_name}.txt"
    assert samples_path == ds_dir / f"audit_samples_overture_{dataset_name}.txt"
    assert schema_path.exists() and samples_path.exists()

    schema_txt = schema_path.read_text(encoding="utf-8")
    assert f"=== GEO ETL OVERTURE DATA LAKE SCHEMA AUDIT ({dataset_name}) ===" in schema_txt
    assert f"RELEASE: {release_ver}" in schema_txt
    assert "TOTAL ROWS: 2" in schema_txt
    assert "| Column Name" in schema_txt and "misc" in schema_txt

    samples_txt = samples_path.read_text(encoding="utf-8")
    assert f"=== GEO ETL OVERTURE DATA LAKE SAMPLES REPORT ({dataset_name}) ===" in samples_txt
    assert "Up to 2 Records" in samples_txt
    assert "ov_place_1" in samples_txt and "ov_place_2" in samples_txt
    assert "misc.name" in samples_txt and "Cafe Churchill" in samples_txt
    assert "<geom>" in samples_txt

    with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-27\]"):
        audit_overture(dataset_override="missing_dataset", config_override=config)