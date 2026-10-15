# tests/reg/test_REG_GEN_DAT_01_valhalla_patch.py
# VERSION ID: 06
import duckdb
import pytest
from pathlib import Path
from datetime import datetime

from tools.build_transit_baseline import _prune_and_patch_gtfs
from tests.utils_mock import ContractMockBuilder

def test_REG_GEN_DAT_01_universal_calendar_patch_and_pruning(tmp_path: Path, memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEN-DAT-01] Single Date Enforcement, Spatial Pruning & Valhalla Anti-Crash.
    [GLOBAL-ARC-28] Strictly implemented using ContractMockBuilder to build initial CSV mocks natively.
    Validates that:
    1. Spatial Pruning correctly drops stops outside of Belgium AND gracefully handles corrupted coords via TRY_CAST.
    2. Referential Integrity is maintained by dropping trips with < 2 valid stops (memory optimized via CTE).
    3. The Universal Time Travel Patch is forcefully applied to 'calendar.txt'.
    4. CSV Quoting is disabled (QUOTE '') to prevent Valhalla C++ parser crashes.
    """
    op_dir = tmp_path / "mock_operator"
    op_dir.mkdir()
    
    # Define strict contracts for GTFS CSV files (Using VARCHAR everywhere to inject corrupted coordinates)
    stop_contract = {'stop_id': 'VARCHAR', 'stop_name': 'VARCHAR', 'stop_lat': 'VARCHAR', 'stop_lon': 'VARCHAR'}
    cal_contract = {'service_id': 'VARCHAR', 'monday': 'VARCHAR', 'tuesday': 'VARCHAR', 'wednesday': 'VARCHAR', 'thursday': 'VARCHAR', 'friday': 'VARCHAR', 'saturday': 'VARCHAR', 'sunday': 'VARCHAR', 'start_date': 'VARCHAR', 'end_date': 'VARCHAR'}
    trip_contract = {'route_id': 'VARCHAR', 'service_id': 'VARCHAR', 'trip_id': 'VARCHAR'}
    st_contract = {'trip_id': 'VARCHAR', 'stop_id': 'VARCHAR', 'stop_sequence': 'INTEGER'}

    # 1. Create mock GTFS tables & export to CSV natively via DuckDB
    rows_stops = [
        {"stop_id": "'stop_in'", "stop_name": "'Brussels Central'", "stop_lat": "'50.84'", "stop_lon": "'4.35'"},
        {"stop_id": "'stop_out'", "stop_name": "'Paris Nord'", "stop_lat": "'48.88'", "stop_lon": "'2.35'"},
        {"stop_id": "'stop_corrupt'", "stop_name": "'Unknown'", "stop_lat": "''", "stop_lon": "'invalid'"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_stops", stop_contract, rows_stops)
    memory_db.execute(f"COPY mock_stops TO '{op_dir}/stops.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

    rows_cal = [
        {"service_id": "'svc_1'", "monday": "'1'", "tuesday": "'1'", "wednesday": "'1'", "thursday": "'1'", "friday": "'1'", "saturday": "'1'", "sunday": "'1'", "start_date": "'20200101'", "end_date": "'20300101'"},
        {"service_id": "'svc_2'", "monday": "'1'", "tuesday": "'1'", "wednesday": "'1'", "thursday": "'1'", "friday": "'1'", "saturday": "'1'", "sunday": "'1'", "start_date": "'20200101'", "end_date": "'20300101'"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_cal", cal_contract, rows_cal)
    memory_db.execute(f"COPY mock_cal TO '{op_dir}/calendar.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

    rows_trips = [
        {"route_id": "'r1'", "service_id": "'svc_1'", "trip_id": "'trip_good'"},
        {"route_id": "'r2'", "service_id": "'svc_2'", "trip_id": "'trip_bad'"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_trips", trip_contract, rows_trips)
    memory_db.execute(f"COPY mock_trips TO '{op_dir}/trips.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

    rows_st = [
        {"trip_id": "'trip_good'", "stop_id": "'stop_in'", "stop_sequence": "1"},
        {"trip_id": "'trip_good'", "stop_id": "'stop_in'", "stop_sequence": "2"},
        {"trip_id": "'trip_bad'", "stop_id": "'stop_in'", "stop_sequence": "1"},
        {"trip_id": "'trip_bad'", "stop_id": "'stop_out'", "stop_sequence": "2"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_st", st_contract, rows_st)
    memory_db.execute(f"COPY mock_st TO '{op_dir}/stop_times.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

    # Execute Time Travel Patch
    memory_db.execute("INSTALL spatial; LOAD spatial;")
    ref_date_str = "2026-10-14"
    _prune_and_patch_gtfs(op_dir, memory_db, ref_date_str)
    
    # Assertions
    res_cal = memory_db.execute(f"SELECT * FROM read_csv_auto('{op_dir}/calendar.txt', ALL_VARCHAR=TRUE)").fetchall()
    assert len(res_cal) == 1, "[REG-GEN-DAT-01] Calendar Patch Violation: Expected only 1 active surviving service."
    
    svc, mon, tue, wed, thu, fri, sat, sun, start_d, end_d = res_cal[0]
    assert svc == "svc_1", "The wrong service survived the pruning."
    assert (mon, tue, wed, thu, fri, sat, sun) == ('1', '1', '1', '1', '1', '1', '1'), "[REG-GEN-DAT-01] Calendar Patch Violation: Not all days are set to '1'."
    assert start_d == "20250101" and end_d == "20301231", "[REG-GEN-DAT-01] Calendar Patch Violation: Dates were not extended to 2025-2030."

    res_trips = memory_db.execute(f"SELECT trip_id FROM read_csv_auto('{op_dir}/trips.txt', ALL_VARCHAR=TRUE)").fetchall()
    assert len(res_trips) == 1, "[REG-GEN-DAT-01] Referential Integrity Violation: Trip was not dropped."
    assert res_trips[0][0] == "trip_good", "The wrong trip survived."

    res_stops = memory_db.execute(f"SELECT stop_id FROM read_csv_auto('{op_dir}/stops.txt', ALL_VARCHAR=TRUE)").fetchall()
    assert len(res_stops) == 1, "[REG-GEN-DAT-01] Spatial Pruning Violation: Out-of-bounds or corrupted stop was not dropped."
    assert res_stops[0][0] == "stop_in", "The wrong stop survived spatial filtering."

    # Quoting validation
    cal_content = (op_dir / "calendar.txt").read_text(encoding="utf-8")
    assert '"' not in cal_content, "[REG-GEN-DAT-01] CSV Quoting Violation: Exported GTFS files must not contain double quotes."