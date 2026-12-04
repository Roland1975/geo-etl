# tests/reg/ingest_and_divisions/test_REG_GEN_DAT_01_valhalla_patch.py

import os
import pytest

from tests.base_test import BaseGeoETLTest
from tools.build_transit_baseline import _prune_and_patch_gtfs, _unzip_and_set_permissions


class TestRegGenDat01ValhallaPatch(BaseGeoETLTest):
    """
    [REG-GEN-DAT-01] Single Date Enforcement, Spatial Pruning & Valhalla Anti-Crash.
    [GLOBAL-ARC-28] Strictly implemented using BaseGeoETLTest / ContractMockBuilder.
    """

    def test_REG_GEN_DAT_01_universal_calendar_patch_and_pruning(self) -> None:
        op_dir = self.tmp_path / "mock_operator"
        op_dir.mkdir()

        stop_contract = {"stop_id": "VARCHAR", "stop_name": "VARCHAR", "stop_lat": "VARCHAR", "stop_lon": "VARCHAR"}
        cal_contract = {
            "service_id": "VARCHAR", "monday": "VARCHAR", "tuesday": "VARCHAR", "wednesday": "VARCHAR",
            "thursday": "VARCHAR", "friday": "VARCHAR", "saturday": "VARCHAR", "sunday": "VARCHAR",
            "start_date": "VARCHAR", "end_date": "VARCHAR",
        }
        trip_contract = {"route_id": "VARCHAR", "service_id": "VARCHAR", "trip_id": "VARCHAR"}
        st_contract = {"trip_id": "VARCHAR", "stop_id": "VARCHAR", "stop_sequence": "INTEGER"}

        self.given_table(
            "mock_stops",
            stop_contract,
            [
                {"stop_id": "'stop_in'", "stop_name": "'Brussels Central'", "stop_lat": "'50.84'", "stop_lon": "'4.35'"},
                {"stop_id": "'stop_out'", "stop_name": "'Paris Nord'", "stop_lat": "'48.88'", "stop_lon": "'2.35'"},
                {"stop_id": "'stop_corrupt'", "stop_name": "'Unknown'", "stop_lat": "''", "stop_lon": "'invalid'"},
            ],
        )
        self.db.execute(f"COPY mock_stops TO '{op_dir}/stops.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

        self.given_table(
            "mock_cal",
            cal_contract,
            [
                {
                    "service_id": "'svc_1'", "monday": "'1'", "tuesday": "'1'", "wednesday": "'1'",
                    "thursday": "'1'", "friday": "'1'", "saturday": "'1'", "sunday": "'1'",
                    "start_date": "'20200101'", "end_date": "'20300101'",
                },
                {
                    "service_id": "'svc_2'", "monday": "'1'", "tuesday": "'1'", "wednesday": "'1'",
                    "thursday": "'1'", "friday": "'1'", "saturday": "'1'", "sunday": "'1'",
                    "start_date": "'20200101'", "end_date": "'20300101'",
                },
            ],
        )
        self.db.execute(f"COPY mock_cal TO '{op_dir}/calendar.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

        self.given_table(
            "mock_trips",
            trip_contract,
            [
                {"route_id": "'r1'", "service_id": "'svc_1'", "trip_id": "'trip_good'"},
                {"route_id": "'r1'", "service_id": "'svc_1'", "trip_id": "'trip_cross'"},
                {"route_id": "'r2'", "service_id": "'svc_2'", "trip_id": "'trip_bad'"},
            ],
        )
        self.db.execute(f"COPY mock_trips TO '{op_dir}/trips.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

        self.given_table(
            "mock_st",
            st_contract,
            [
                {"trip_id": "'trip_good'", "stop_id": "'stop_in'", "stop_sequence": "1"},
                {"trip_id": "'trip_good'", "stop_id": "'stop_in'", "stop_sequence": "2"},
                {"trip_id": "'trip_cross'", "stop_id": "'stop_in'", "stop_sequence": "1"},
                {"trip_id": "'trip_cross'", "stop_id": "'stop_in'", "stop_sequence": "2"},
                {"trip_id": "'trip_cross'", "stop_id": "'stop_out'", "stop_sequence": "3"},
                {"trip_id": "'trip_bad'", "stop_id": "'stop_in'", "stop_sequence": "1"},
                {"trip_id": "'trip_bad'", "stop_id": "'stop_out'", "stop_sequence": "2"},
            ],
        )
        self.db.execute(f"COPY mock_st TO '{op_dir}/stop_times.txt' (FORMAT CSV, HEADER TRUE, QUOTE '')")

        _prune_and_patch_gtfs(op_dir, self.db, "2026-10-14", self.config)

        res_cal = self.db.execute(f"SELECT * FROM read_csv_auto('{op_dir}/calendar.txt', ALL_VARCHAR=TRUE)").fetchall()
        assert len(res_cal) == 1
        svc, mon, tue, wed, thu, fri, sat, sun, start_d, end_d = res_cal[0]
        assert svc == "svc_1" and (mon, tue, wed, thu, fri, sat, sun) == ("1", "1", "1", "1", "1", "1", "1")
        assert start_d == "20250101" and end_d == "20301231"

        res_trips = self.db.execute(f"SELECT trip_id FROM read_csv_auto('{op_dir}/trips.txt', ALL_VARCHAR=TRUE) ORDER BY trip_id").fetchall()
        assert res_trips == [("trip_cross",), ("trip_good",)]

        res_st = self.db.execute(f"SELECT DISTINCT stop_id FROM read_csv_auto('{op_dir}/stop_times.txt', ALL_VARCHAR=TRUE)").fetchall()
        assert res_st == [("stop_in",)]

        res_stops = self.db.execute(f"SELECT stop_id FROM read_csv_auto('{op_dir}/stops.txt', ALL_VARCHAR=TRUE)").fetchall()
        assert res_stops == [("stop_in",)]
        assert '"' not in (op_dir / "calendar.txt").read_text(encoding="utf-8")

        prof_csv = self.tmp_path / "custom_gtfs_profiles_cfg.csv"
        prof_hdr = (
            "profile_id,country_iso2,transit_reference_date,transit_reference_time,prune_polygon_scope,"
            "gtfs_min_stops_per_trip,calendar_patch_start_date,calendar_patch_end_date,stop_times_window,"
            "osm_bundle_id,enabled,contract_ref,code_entrypoint\n"
        )
        prof_csv.write_text(
            prof_hdr + "benelux_fr_de__gtfs_peak,*,2026-12-03,08:00,BE_CROSSBORDER_HALO,2,20260101,20281231,ALL_DAY,benelux_fr_de__osm,true,NONE,NONE\n",
            encoding="utf-8",
        )
        self.config["global.gtfs_profiles_cfg_csv"] = prof_csv.as_posix()
        _prune_and_patch_gtfs(op_dir, self.db, "2026-10-14", self.config)
        res_cal2 = self.db.execute(f"SELECT start_date, end_date FROM read_csv_auto('{op_dir}/calendar.txt', ALL_VARCHAR=TRUE)").fetchall()
        assert res_cal2 == [("20260101", "20281231")]

        prof_csv.write_text(
            prof_hdr + "benelux_fr_de__gtfs_peak,*,2026-12-03,08:00,BE_CROSSBORDER_HALO,3,20260101,20281231,ALL_DAY,benelux_fr_de__osm,true,NONE,NONE\n",
            encoding="utf-8",
        )
        _prune_and_patch_gtfs(op_dir, self.db, "2026-10-14", self.config)
        assert self.db.execute("SELECT COUNT(*) FROM valid_trips").fetchone() == (0,)

        raw_root = self.tmp_path / "ro_gtfs_raw"
        raw_op = raw_root / "stib"
        raw_op.mkdir(parents=True, exist_ok=True)
        for fn in ("stops.txt", "calendar.txt", "trips.txt", "stop_times.txt"):
            (raw_op / fn).write_text((op_dir / fn).read_text(encoding="utf-8"), encoding="utf-8")
        orig_cal_bytes = (raw_op / "calendar.txt").read_bytes()
        patched_root = self.tmp_path / "gtfs_patched_out"
        patched_op = self.tmp_path / "gtfs_patched_direct"
        os.chmod(raw_op, 0o555)
        os.chmod(raw_root, 0o555)
        try:
            with pytest.raises(ValueError, match="REG-GEN-DAT-01"):
                _unzip_and_set_permissions(raw_root, {"STIB": "stib"}, target_dir=raw_root)
            out_stage = _unzip_and_set_permissions(raw_root, {"STIB": "stib"}, target_dir=patched_root)
            assert (out_stage / "stib" / "stops.txt").is_file()
            prof_csv.write_text(
                prof_hdr + "benelux_fr_de__gtfs_peak,*,2026-12-03,08:00,BE_CROSSBORDER_HALO,2,20260101,20281231,ALL_DAY,benelux_fr_de__osm,true,NONE,NONE\n",
                encoding="utf-8",
            )
            _prune_and_patch_gtfs(raw_op, self.db, "2026-10-14", self.config, out_dir=patched_op)
            assert (patched_op / "stops.txt").is_file()
            assert (raw_op / "calendar.txt").read_bytes() == orig_cal_bytes
        finally:
            os.chmod(raw_root, 0o755)
            os.chmod(raw_op, 0o755)