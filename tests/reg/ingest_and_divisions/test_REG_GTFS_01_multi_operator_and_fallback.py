# tests/reg/ingest_and_divisions/test_REG_GTFS_01_multi_operator_and_fallback.py

import json
import logging
from pathlib import Path
from typing import Any, Dict
import zipfile
import pytest

from config.settings import load_config
from core.logic_infra_build_transit_baseline import InfraBuildTransitBaselineProcessor
from core.logic_infra_prep_gtfs import InfraPrepGtfsProcessor
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from core.utils.utils_execution import compute_gtfs_bundle_fingerprint, resolve_active_gtfs_profile
from tests.base_test import BaseGeoETLTest
from tools.build_transit_baseline import TransitBaselineTool, _prune_and_patch_gtfs, load_gtfs_sources_cfg
from tools.toggle_aliases import _resolve_stage_fallback


class TestRegGtfs01MultiOperatorAndFallback(BaseGeoETLTest):
    """[REG-GTFS-01] & [REG-GEN-DAT-01] Multi-operator catalog, 4-check quality gate, traced fallback & gtfs_bundle_hash symmetry."""

    def test_REG_GTFS_01_multi_operator_and_fallback(self, caplog: pytest.LogCaptureFixture) -> None:
        sb = self.tmp_path / "gtfs_s2"
        gtfs_root = sb / "in/gtfs"
        pbf_p = sb / "in/osm/belgium.osm.pbf"
        pbf_p.parent.mkdir(parents=True, exist_ok=True)
        pbf_p.write_bytes(b"MOCK_PBF_BYTES")

        # 1) Build mixed multi-operator Bronze feeds: OP_A folder (20261002) + OP_B zip (20261101)
        op_a_dir = gtfs_root / "20261002" / "op_a"
        op_a_dir.mkdir(parents=True)
        (op_a_dir / "stops.txt").write_text("stop_id,stop_name,stop_lat,stop_lon\nA1,Bruxelles Midi,50.835,4.336\nA2,Bruxelles Central,50.845,4.357\n", encoding="utf-8")
        (op_a_dir / "routes.txt").write_text("route_id,route_short_name,route_long_name,route_type\nR1,1,Ligne 1,1\n", encoding="utf-8")
        (op_a_dir / "trips.txt").write_text("route_id,service_id,trip_id\nR1,S1,T_AM\nR1,S1,T_PM\n", encoding="utf-8")
        (op_a_dir / "calendar.txt").write_text("service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS1,1,1,1,1,1,1,1,20260901,20261231\n", encoding="utf-8")
        (op_a_dir / "stop_times.txt").write_text(
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            "T_AM,07:30:00,07:30:00,A1,1\nT_AM,07:45:00,07:45:00,A2,2\n"
            "T_PM,14:10:00,14:10:00,A1,1\nT_PM,14:25:00,14:25:00,A2,2\n",
            encoding="utf-8",
        )

        # OP_B zip (20261101) with cross-border stop in BE_CROSSBORDER_HALO (50.63, 3.06 Lille) & far stop (48.85, 2.35 Paris)
        op_b_zip_dir = gtfs_root / "20261101"
        op_b_zip_dir.mkdir(parents=True)
        op_b_zip = op_b_zip_dir / "op_b.zip"
        with zipfile.ZipFile(op_b_zip, "w") as zf:
            zf.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nB1,Mons,50.454,3.952\nB2,Lille Halo,50.630,3.060\nB3,Paris Far,48.850,2.350\n")
            zf.writestr("routes.txt", "route_id,route_short_name,route_long_name,route_type\nRB,IC,Mons-Lille,2\n")
            zf.writestr("trips.txt", "route_id,service_id,trip_id\nRB,SB1,TB1\n")
            zf.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nSB1,1,1,1,1,1,1,1,20260901,20261231\n")
            zf.writestr("stop_times.txt", "trip_id,arrival_time,departure_time,stop_id,stop_sequence\nTB1,08:00:00,08:00:00,B1,1\nTB1,08:30:00,08:30:00,B2,2\nTB1,10:00:00,10:00:00,B3,3\n")

        src_csv = sb / "gtfs_sources_cfg.csv"
        hdr = "operator_name,country_iso2,folder_name,id_prefix,enabled,default_stop_label,default_route_label,rail_fallback_mode,rail_fallback_exclude_subclasses_pipe,operator_release_tag,fallback_release_tag,valid_from,valid_to,prune_polygon_scope,raw_source_key,source_agency_id_filter,exclude_agency_ids_pipe,contract_ref,code_entrypoint\n"
        src_csv.write_text(
            "# test\n" + hdr
            + "OP_A,BE,op_a,OPA_,true,stop_bus,route_bus,NONE,NONE,20261002,NONE,2026-09-01,2026-12-31,INHERIT,op_a,NONE,NONE,config/contracts/ingest_overture_transit/07_transit_stop.yaml,tools/build_transit_baseline.py\n"
            + "OP_B,BE,op_b,OPB_,true,stop_rail,route_rail,NONE,NONE,20261101,NONE,2026-09-01,2026-12-31,BE_CROSSBORDER_HALO,op_b,NONE,NONE,config/contracts/ingest_overture_transit/08_transit_route.yaml,tools/build_transit_baseline.py\n",
            encoding="utf-8",
        )

        cfg: Dict[str, Any] = dict(load_config(ini_dir_name="ini", apply_override=False))
        cfg["engine.temp_dir"] = (sb / "spill").as_posix()
        cfg["global.valhalla_osm_pbf_path"] = pbf_p.as_posix()
        cfg["global.gtfs_root_dir"] = gtfs_root.as_posix()
        cfg["global.gtfs_patched_base_dir"] = (sb / "infra/gtfs_patched").as_posix()
        cfg["global.transit_baseline_dir"] = (sb / "infra/transit_baseline").as_posix()
        cfg["global.gtfs_sources_cfg_csv"] = src_csv.as_posix()

        run_dir = sb / "runs/INFRA_20261124T100000_test"
        prep_res = InfraPrepGtfsProcessor(self.db, config=cfg).process_prep_gtfs(run_dir, run_dir / get_stage_dir_name(cfg, "infra_prep_gtfs", dag_name="infra"))
        base_res = InfraBuildTransitBaselineProcessor(self.db, config=cfg).process_build_transit_baseline(run_dir, run_dir / get_stage_dir_name(cfg, "infra_build_transit_baseline", dag_name="infra"))
        h_val = prep_res["gtfs_bundle_hash"]
        assert prep_res["status"] == "rebuilt" and base_res["status"] == "rebuilt"
        assert base_res["gtfs_bundle_hash"] == h_val
        assert Path(prep_res["patched_dir"]).name == h_val and Path(base_res["baseline_dir"]).name == h_val

        prep_m = json.loads(Path(prep_res["manifest_path"]).read_text(encoding="utf-8"))
        base_m = json.loads(Path(base_res["manifest_path"]).read_text(encoding="utf-8"))
        assert prep_m["schema_version"] == "infra_v3" and base_m["schema_version"] == "infra_v3"
        assert prep_m["gtfs_bundle_hash"] == h_val and base_m["gtfs_bundle_hash"] == h_val
        assert prep_m["profile_id"] == "benelux_fr_de__gtfs_peak" and base_m["profile_id"] == "benelux_fr_de__gtfs_peak"
        assert len(prep_m["operators_resolved"]) == 2 and base_m["operators_resolved"] == prep_m["operators_resolved"]

        # Verify cross-border referential integrity stop_times.stop_id subset of stops.txt (B3 Paris pruned, B2 Lille kept)
        op_b_patched = Path(prep_res["patched_dir"]) / "op_b"
        b_stops = {r[0] for r in self.db.execute(f"SELECT stop_id FROM read_csv_auto('{(op_b_patched / 'stops.txt').as_posix()}', ALL_VARCHAR=TRUE)").fetchall()}
        b_st_stops = {r[0] for r in self.db.execute(f"SELECT DISTINCT stop_id FROM read_csv_auto('{(op_b_patched / 'stop_times.txt').as_posix()}', ALL_VARCHAR=TRUE)").fetchall()}
        assert b_stops == {"B1", "B2"} and b_st_stops.issubset(b_stops) and "B3" not in b_st_stops
        assert base_res["stop_rows"] == 4 and base_res["route_rows"] == 2

        # 2) stop_times_window filtering ("07:00-09:00" vs "ALL_DAY")
        win_out_all, win_out_am = sb / "win_all", sb / "win_am"
        assert _prune_and_patch_gtfs(op_a_dir, self.db, "2026-10-13", cfg, out_dir=win_out_all, stop_times_window="ALL_DAY") == 2
        assert _prune_and_patch_gtfs(op_a_dir, self.db, "2026-10-13", cfg, out_dir=win_out_am, stop_times_window="07:00-09:00") == 1
        am_trips = [r[0] for r in self.db.execute(f"SELECT trip_id FROM read_csv_auto('{(win_out_am / 'trips.txt').as_posix()}', ALL_VARCHAR=TRUE)").fetchall()]
        assert am_trips == ["T_AM"]

        # 3) Traced explicit fallback (missing source, expired valid_to, zero valid_trips after pruning)
        active_prof = resolve_active_gtfs_profile(cfg)
        op_zero_dir = gtfs_root / "20261201" / "op_a"
        op_zero_dir.mkdir(parents=True)
        (op_zero_dir / "stops.txt").write_text("stop_id,stop_name,stop_lat,stop_lon\nZ1,Paris1,48.85,2.35\nZ2,Paris2,48.86,2.36\n", encoding="utf-8")
        (op_zero_dir / "routes.txt").write_text("route_id,route_short_name,route_long_name,route_type\nR1,1,L1,1\n", encoding="utf-8")
        (op_zero_dir / "trips.txt").write_text("route_id,service_id,trip_id\nR1,S1,TZ1\n", encoding="utf-8")
        (op_zero_dir / "calendar.txt").write_text("service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS1,1,1,1,1,1,1,1,20260901,20261231\n", encoding="utf-8")
        (op_zero_dir / "stop_times.txt").write_text("trip_id,arrival_time,departure_time,stop_id,stop_sequence\nTZ1,08:00:00,08:00:00,Z1,1\nTZ1,08:10:00,08:10:00,Z2,2\n", encoding="utf-8")

        base_row = load_gtfs_sources_cfg(cfg)[0]
        caplog.set_level(logging.WARNING)
        for prim_tag, v_to, exp_prefix in (
            ("20269999", "2026-12-31", "missing_source"),
            ("20261002", "2026-09-30", "outside_valid_window"),
            ("20261201", "2026-12-31", "zero_valid_trips_after_pruning"),
        ):
            caplog.clear()
            fb_row = dict(base_row, operator_release_tag=prim_tag, fallback_release_tag="20261002", valid_to=v_to)
            res_fb = TransitBaselineTool.resolve_operator_gtfs_source(fb_row, active_prof, cfg, conn=self.db)
            assert res_fb["used_fallback"] is True and res_fb["resolved_release_tag"] == "20261002"
            assert str(res_fb["fallback_reason"]).startswith(exp_prefix)
            assert any("[REG-GTFS-01]" in rec.message and "attempting explicit fallback" in rec.message for rec in caplog.records)

        # 4) Fail-Fast when fallback is NONE or when both primary & fallback fail
        with pytest.raises(RuntimeError, match=r"\[REG-GTFS-01\]"):
            TransitBaselineTool.resolve_operator_gtfs_source(dict(base_row, operator_release_tag="20269999", fallback_release_tag="NONE"), active_prof, cfg, conn=self.db)
        with pytest.raises(RuntimeError, match=r"\[REG-GTFS-01\]"):
            TransitBaselineTool.resolve_operator_gtfs_source(dict(base_row, operator_release_tag="20269999", fallback_release_tag="20268888"), active_prof, cfg, conn=self.db)

        # 5) Strict CSV validation on 5 new columns + {gtfs_bundle_hash} persistent fallback resolution
        for bad_line in (
            "OP_A,BE,op_a,OPA_,true,stop_bus,route_bus,NONE,NONE,20261002,NONE,2026-12-31,2026-09-01,INHERIT,op_a,NONE,NONE,c,e\n",
            "OP_A,BE,op_a,OPA_,true,stop_bus,route_bus,NONE,NONE,bad tag!,NONE,2026-09-01,2026-12-31,INHERIT,op_a,NONE,NONE,c,e\n",
            "OP_A,BE,op_a,OPA_,true,stop_bus,route_bus,NONE,NONE,20261002,NONE,2026-09-01,2026-12-31,INHERIT,op_a,NONE,NONE,c,e\n"
            "OP_A,BE,op_a,OPA_,true,stop_bus,route_bus,NONE,NONE,20261002,NONE,2026-09-01,2026-12-31,INHERIT,op_a,NONE,NONE,c,e\n",
        ):
            bad_csv = sb / "bad_sources.csv"
            bad_csv.write_text("# bad\n" + hdr + bad_line, encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[REG-GTFS-01\]"):
                load_gtfs_sources_cfg(dict(cfg, **{"global.gtfs_sources_cfg_csv": bad_csv.as_posix()}))

        fb_prep = _resolve_stage_fallback("infra_prep_gtfs", cfg, sb / "runs", "INFRA_*", {})
        fb_base = _resolve_stage_fallback("infra_build_transit_baseline", cfg, sb / "runs", "INFRA_*", {})
        assert fb_prep == Path(prep_res["patched_dir"]) and fb_base == Path(base_res["baseline_dir"])
        assert compute_gtfs_bundle_fingerprint(cfg, operators_resolved=prep_m["operators_resolved"])[0] == h_val
