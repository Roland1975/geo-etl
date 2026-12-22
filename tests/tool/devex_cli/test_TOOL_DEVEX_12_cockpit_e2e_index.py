# tests/tool/devex_cli/test_TOOL_DEVEX_12_cockpit_e2e_index.py

import json
import logging
import os
import re
import subprocess
import sys
from typing import Any, Dict, List
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.datalake_cockpit import DatalakeCockpitTool
from tools.mixins import datalake_cockpit as cockpit_pkg
from tools.mixins.datalake_cockpit import (
    CORRIDOR_DATASET,
    CORRIDOR_FULL_TILES,
    GAP_MIN_DELTA_PCT,
    CockpitE2eIndexerMixin,
    CockpitE2eIngestionMixin,
    CockpitRunsIndexerMixin,
)


class TestToolDevex12CockpitE2eIndex(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-12] Hermetic test for CockpitE2eIndexerMixin corridor filtering, OVERTURE scope fix & E2E stage ingestion."""

    def test_TOOL_DEVEX_12_cockpit_e2e_index(self, caplog: pytest.LogCaptureFixture) -> None:
        assert CockpitE2eIndexerMixin in DatalakeCockpitTool.__mro__ and CockpitE2eIngestionMixin in DatalakeCockpitTool.__mro__
        for sym in ("CockpitE2eIndexerMixin", "CockpitE2eIngestionMixin", "CORRIDOR_DATASET", "CORRIDOR_FULL_TILES", "GAP_MIN_DELTA_PCT"):
            assert sym in cockpit_pkg.__all__
        assert CORRIDOR_DATASET == "benelux_border_corridor" and CORRIDOR_FULL_TILES == 2682 and GAP_MIN_DELTA_PCT == 5.0

        ws = self.tmp_path / "e2e_ws"
        ov_base, inf_base, runs_base, met_dir = ws / "data/in/overture", ws / "data/infra", ws / "data/runs", ws / "data/metrics"
        for d in (ov_base / "manifests", inf_base / "manifests", runs_base / "iso", runs_base / "infra", runs_base / "overture", met_dir):
            d.mkdir(parents=True, exist_ok=True)

        rel_act, rel_old = "2026-11-18.0", "2026-10-21.0"
        dd_act, dd_old, prof = "2026-12-04", "2026-11-26", "benelux_fr_de__gtfs_peak"
        (ov_base / "manifests/overture_manifest.json").write_text(
            json.dumps({"schema_version": "overture_v3", "active_release": rel_act, "datasets": {CORRIDOR_DATASET: {"total_rows": 100}}}),
            encoding="utf-8",
        )
        (inf_base / "manifests/infra_manifest.json").write_text(
            json.dumps({"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "drop_date": dd_act, "active_gtfs_profile": prof, "compiled_h3_res6_tiles": [f"t{i}" for i in range(10)]}),
            encoding="utf-8",
        )

        # Disk capsules: 1 OVERTURE without drop_date/profile, 1 INFRA, 2 ISO (1 corridor + 1 brussels excluded)
        ov_disk = "OVERTURE_20261207T100000_2026-11-18.0_benelux_border_corridor"
        inf_disk = "INFRA_20261207T140000_2026-12-04_benelux_fr_de__gtfs_peak_benelux_fr_de"
        iso_disk_1 = "ISO_20261207T180000_2026-11-18.0_benelux_border_corridor_brussels"
        iso_non_corr = "ISO_20261207T190000_2026-11-18.0_brussels_brussels"
        for sub, rid, payload in (
            ("overture", ov_disk, {"dag_name": "overture", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "created_at_utc": "2026-12-07T10:00:00+00:00"}),
            ("infra", inf_disk, {"dag_name": "infra", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "drop_date": dd_act, "profile": prof, "active_toi": "benelux_fr_de", "created_at_utc": "2026-12-07T14:00:00+00:00"}),
            ("iso", iso_disk_1, {"dag_name": "iso", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "drop_date": dd_act, "profile": prof, "active_toi": "brussels", "created_at_utc": "2026-12-07T18:00:00+00:00"}),
            ("iso", iso_non_corr, {"dag_name": "iso", "overture_release": rel_act, "overture_dataset": "brussels", "drop_date": dd_act, "profile": prof, "active_toi": "brussels", "created_at_utc": "2026-12-07T19:00:00+00:00"}),
        ):
            rdir = runs_base / sub / rid
            rdir.mkdir(parents=True, exist_ok=True)
            (rdir / "lineage_manifest.json").write_text(json.dumps({"run_id": rid, **payload}), encoding="utf-8")

        # Metrics rows covering: active drop (OVERTURE tiles=3->100%, INFRA monotonicity + warm-cache, ISO xN + tie-break + gaps),
        # historical drop 2 (shared OVERTURE by release, direct 2682t -> 0 gap), historical drop 3, and excluded brussels/uccle
        rm_records: List[Dict[str, Any]] = [
            {"run_id": ov_disk, "dag_name": "overture", "ts_utc": "2026-12-07T10:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "", "profile_id": "", "active_toi": "uccle_churchill", "res6_tiles_count": 3, "res6_tiles_computed": 0},
            {"run_id": "INFRA_20261207T110000_118", "dag_name": "infra", "ts_utc": "2026-12-07T11:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "ring3", "res6_tiles_count": 118, "res6_tiles_computed": 118},
            {"run_id": "INFRA_20261207T120000_448", "dag_name": "infra", "ts_utc": "2026-12-07T12:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "hainaut", "res6_tiles_count": 448, "res6_tiles_computed": 330},
            {"run_id": "INFRA_20261207T130000_2682F", "dag_name": "infra", "ts_utc": "2026-12-07T13:00:00+00:00", "status": "FAILED", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 0},
            {"run_id": inf_disk, "dag_name": "infra", "ts_utc": "2026-12-07T14:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 2234},
            {"run_id": "INFRA_20261207T150000_118W", "dag_name": "infra", "ts_utc": "2026-12-07T15:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "ring3", "res6_tiles_count": 118, "res6_tiles_computed": 0},
            {"run_id": "INFRA_20261207T160000_28W", "dag_name": "infra", "ts_utc": "2026-12-07T16:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 28},
            {"run_id": "ISO_20261207T170000_bxl_old", "dag_name": "iso", "ts_utc": "2026-12-07T17:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0},
            {"run_id": "ISO_20261207T180000_bxl_tie", "dag_name": "iso", "ts_utc": "2026-12-07T18:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0},
            {"run_id": iso_disk_1, "dag_name": "iso", "ts_utc": "2026-12-07T18:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0},
            {"run_id": "ISO_20261207T181000_ring3", "dag_name": "iso", "ts_utc": "2026-12-07T18:10:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "ring3", "res6_tiles_count": 118, "res6_tiles_computed": 0},
            {"run_id": "ISO_20261207T182000_hainaut", "dag_name": "iso", "ts_utc": "2026-12-07T18:20:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "hainaut", "res6_tiles_count": 448, "res6_tiles_computed": 0},
            {"run_id": "ISO_20261207T183000_tri", "dag_name": "iso", "ts_utc": "2026-12-07T18:30:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "triborder", "res6_tiles_count": 588, "res6_tiles_computed": 0},
            {"run_id": "ISO_20261207T184000_full", "dag_name": "iso", "ts_utc": "2026-12-07T18:40:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 0},
            {"run_id": "OVERTURE_20261126T080000_old", "dag_name": "overture", "ts_utc": "2026-11-26T08:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_old, "drop_date": dd_old, "profile_id": prof, "active_toi": "uccle_churchill", "res6_tiles_count": 3, "res6_tiles_computed": 0},
            {"run_id": "ISO_20261204T100000_old_full", "dag_name": "iso", "ts_utc": "2026-12-04T10:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_old, "drop_date": dd_act, "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 0},
            {"run_id": "ISO_20261127T100000_old_part", "dag_name": "iso", "ts_utc": "2026-11-27T10:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_old, "drop_date": dd_old, "profile_id": prof, "active_toi": "hainaut", "res6_tiles_count": 448, "res6_tiles_computed": 0},
            {"run_id": iso_non_corr, "dag_name": "iso", "ts_utc": "2026-12-07T19:00:00+00:00", "status": "SUCCESS", "dataset": "brussels", "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0},
            {"run_id": "INFRA_20261101T090000_uccle", "dag_name": "infra", "ts_utc": "2026-11-01T09:00:00+00:00", "status": "SUCCESS", "dataset": "uccle_churchill", "overture_release": rel_old, "drop_date": dd_old, "profile_id": prof, "active_toi": "uccle_churchill", "res6_tiles_count": 3, "res6_tiles_computed": 3},
        ]
        pq.write_table(pa.Table.from_pylist(rm_records), (met_dir / "run_metrics.parquet").as_posix())
        cm_records: List[Dict[str, Any]] = [
            {"cell_id": "P1_A1", "palier": "P1", "axe": "A1", "title": "Brussels", "status": "DONE", "run_id": "ISO_20261207T170000_bxl_old", "active_toi": "brussels", "overture_release": rel_act, "drop_date": dd_act, "res6_tiles_count": 28},
            {"cell_id": "P1_A2", "palier": "P1", "axe": "A2", "title": "Standalone", "status": "DONE", "run_id": iso_non_corr, "active_toi": "brussels", "overture_release": rel_act, "drop_date": dd_act, "res6_tiles_count": 28},
            {"cell_id": "P3_A4", "palier": "P3", "axe": "A4", "title": "Full", "status": "DONE", "run_id": "ISO_20261207T184000_full", "active_toi": "benelux_fr_de", "overture_release": rel_act, "drop_date": dd_act, "res6_tiles_count": 2682},
            {"cell_id": "P1_A4", "palier": "P1", "axe": "A4", "title": "Todo", "status": "TODO", "run_id": "", "active_toi": "brussels", "overture_release": "", "drop_date": "", "res6_tiles_count": 0},
        ]
        pq.write_table(pa.Table.from_pylist(cm_records), (met_dir / "crescendo_matrix.parquet").as_posix())
        sm_records: List[Dict[str, Any]] = [
            {"run_id": ov_disk, "stage_id": "overture_build_morphology_store", "cost_bucket": "overture_morpho", "wall_duration_s": 600.0, "cpu_time_s": 1200.0, "max_rss_mb": 40960.0, "valhalla_max_rss_mb": 0.0, "temp_spill_mb": 10240.0, "output_rows": 500000, "output_size_mb": 120.0},
            {"run_id": inf_disk, "stage_id": "infra_build_routing_pillars", "cost_bucket": "infra_routing", "wall_duration_s": 3000.0, "cpu_time_s": 6000.0, "max_rss_mb": 32768.0, "valhalla_max_rss_mb": 9000.0, "temp_spill_mb": 4096.0, "output_rows": 900000, "output_size_mb": 300.0},
            {"run_id": "INFRA_20261207T150000_118W", "stage_id": "infra_build_routing_pillars", "cost_bucket": "infra_routing", "wall_duration_s": 12.0, "cpu_time_s": 20.0, "max_rss_mb": 2048.0, "valhalla_max_rss_mb": 500.0, "temp_spill_mb": 0.0, "output_rows": 1000, "output_size_mb": 2.0},
            {"run_id": "INFRA_20261207T150000_118W", "stage_id": "infra_build_transit_probes", "cost_bucket": "infra_probes", "wall_duration_s": 40.0, "cpu_time_s": 60.0, "max_rss_mb": 4096.0, "valhalla_max_rss_mb": 1200.0, "temp_spill_mb": 0.0, "output_rows": 5000, "output_size_mb": 5.0},
            {"run_id": "ISO_20261207T184000_full", "stage_id": "build_wide_feature_table_res12", "cost_bucket": "iso_wide", "wall_duration_s": 1000.0, "cpu_time_s": 2000.0, "max_rss_mb": 28672.0, "valhalla_max_rss_mb": 0.0, "temp_spill_mb": 2048.0, "output_rows": 800000, "output_size_mb": 450.0},
            {"run_id": iso_disk_1, "stage_id": "build_wide_feature_table_res12", "cost_bucket": "iso_wide", "wall_duration_s": 30.0, "cpu_time_s": 50.0, "max_rss_mb": 4096.0, "valhalla_max_rss_mb": 0.0, "temp_spill_mb": 0.0, "output_rows": 10000, "output_size_mb": 10.0},
        ]
        pq.write_table(pa.Table.from_pylist(sm_records), (met_dir / "stage_metrics.parquet").as_posix())

        cfg_ws = {
            "global.output_base_dir": "data/runs", "global.metrics_dir": "data/metrics",
            "global.overture_base_dir": "data/in/overture", "global.overture_manifest_path": "data/in/overture/manifests/overture_manifest.json",
            "global.infra_manifest_path": "data/infra/manifests/infra_manifest.json", "global.valhalla_cache_dir": "data/infra/valhalla_cache",
        }
        tool = DatalakeCockpitTool(root_dir=ws, config=cfg_ws)
        with patch("pyarrow.parquet.read_metadata", side_effect=AssertionError("pq.read_metadata must NOT be called")):
            idx = tool.build_index(include_archive=True)

        e2e = idx["e2e_timeline"]
        s = e2e["summary"]
        assert idx["summary"]["e2e_drops_count"] == 3 and idx["summary"]["e2e_corridor_runs"] == 17
        assert s["drops_count"] == 3 and s["corridor_runs_total"] == 17 and s["corridor_runs_on_disk"] == 3 and s["corridor_runs_metrics_only"] == 14
        assert s["corridor_runs_by_dag"]["exports"] == 0
        assert s["excluded_non_corridor_runs"] == 2
        assert s["crescendo_done_corridor"] == 2 and s["crescendo_todo"] == 1 and s["crescendo_excluded_non_corridor"] == 1

        # Active drop first + orphan OVERTURE resolved to CORRIDOR_DATASET / 2682t (100.0%) in both e2e & runs index
        d0, d1, d2 = e2e["drops"]
        assert d0["is_active"] is True and d0["overture_release"] == rel_act and d0["drop_date"] == dd_act
        assert d0["exports_runs"] == [] and d0["counts"]["exports"] == 0
        assert len(d0["overture_runs"]) == 1 and d0["overture_runs"][0]["coverage_pct"] == 100.0
        assert d0["overture_runs"][0]["active_toi"] == CORRIDOR_DATASET and d0["overture_runs"][0]["res6_tiles_count"] == 2682
        ov_run_idx = next(r for r in idx["runs"] if r["run_id"] == ov_disk)
        assert ov_run_idx["active_toi"] == CORRIDOR_DATASET and ov_run_idx["res6_tiles_count"] == 2682
        assert d1["is_active"] is False and d1["overture_release"] == rel_old and d1["drop_date"] == dd_act
        assert d1["overture_attached_by_release"] is True and len(d1["overture_runs"]) == 1 and d1["gaps"] == []
        assert d2["overture_release"] == rel_old and d2["drop_date"] == dd_old and len(d2["gaps"]) == 1 and d2["gaps"][0]["kind"] == "trailing"

        # E2E stage_metrics ingestion + 25/25 cold forecast backfill: OVERTURE->INFRA->ISO order, exact 100.0% normalization, tiles/min & cache_status
        assert e2e["sources"]["stage_metrics_status"] == "OK"
        ing0 = d0["e2e_ingestion"]
        assert ing0["status"] == "OK" and ing0["stages_count"] == 25 and ing0["observed_stages_count"] == 4 and ing0["observed_duration_s"] == 4640.0
        assert ing0["forecast_stages_count"] == 22 and ing0["purged_stages_count"] == 21 and ing0["delta_backfilled_count"] == 1
        st_by_id = {st["stage_id"]: st for st in ing0["stages"]}
        assert (st_by_id["overture_build_morphology_store"]["source_run_id"], st_by_id["overture_build_morphology_store"]["cache_status"], st_by_id["overture_build_morphology_store"]["is_forecast"]) == (ov_disk, "COMPUTE", False)
        assert (st_by_id["infra_build_routing_pillars"]["source_run_id"], st_by_id["infra_build_routing_pillars"]["cache_status"], st_by_id["infra_build_routing_pillars"]["is_forecast"]) == (inf_disk, "COLD", False)
        assert (st_by_id["infra_build_transit_probes"]["source_run_id"], st_by_id["infra_build_transit_probes"]["observed_cache_status"], st_by_id["infra_build_transit_probes"]["cache_status"], st_by_id["infra_build_transit_probes"]["is_forecast"]) == ("INFRA_20261207T150000_118W", "WARM", "FORECAST", True)
        assert (st_by_id["build_wide_feature_table_res12"]["source_run_id"], st_by_id["build_wide_feature_table_res12"]["cache_status"], st_by_id["build_wide_feature_table_res12"]["is_forecast"]) == ("ISO_20261207T184000_full", "COMPUTE", False)
        assert round(sum(ing0["by_dag"][d]["duration_pct"] for d in ("overture", "infra", "iso")), 1) == 100.0
        assert round(sum(st["duration_pct"] for st in ing0["stages"]), 2) == 100.0
        assert st_by_id["overture_build_morphology_store"]["tiles_per_min"] == 268.2 and st_by_id["infra_build_routing_pillars"]["tiles_per_min"] == 53.64
        # Verify DELTA cache_status -> FORECAST backfill & non-corridor OVERTURE runs scope fallback
        delta_tl: Dict[str, Any] = {"sources": {}, "drops": [{"runs": [{"run_id": "INFRA_20261207T150000_118W", "dag_name": "infra", "status": "SUCCESS", "ts_utc": "2026-12-07T15:00:00+00:00", "res6_tiles_count": 2682, "res6_tiles_computed": 28, "on_disk": False}]}]}
        CockpitE2eIngestionMixin.attach_e2e_ingestion_to_timeline(ws, cfg_ws, delta_tl)
        d_pil = next(st for st in delta_tl["drops"][0]["e2e_ingestion"]["stages"] if st["stage_id"] == "infra_build_routing_pillars")
        assert (d_pil["observed_cache_status"], d_pil["forecast_reason"], d_pil["cache_status"], d_pil["is_forecast"]) == ("DELTA", "DELTA", "FORECAST", True)
        nc_ws = self.tmp_path / "ov_nc_ws"
        (nc_ws / "data/runs/overture/OVERTURE_20261207T100000_2026-11-18.0_brussels").mkdir(parents=True)
        (nc_ws / "data/runs/overture/OVERTURE_20261207T110000_2026-11-18.0_brussels").mkdir(parents=True)
        (nc_ws / "data/metrics").mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist([
            {"run_id": "OVERTURE_20261207T100000_2026-11-18.0_brussels", "dataset": "brussels", "active_toi": "uccle_churchill", "res6_tiles_count": 3, "status": "SUCCESS"},
            {"run_id": "OVERTURE_20261207T110000_2026-11-18.0_brussels", "dataset": "brussels", "active_toi": "brussels", "res6_tiles_count": 28, "status": "SUCCESS"},
        ]), (nc_ws / "data/metrics/run_metrics.parquet").as_posix())
        nc_by_id = {r["run_id"]: r for r in CockpitRunsIndexerMixin.scan_runs_index(nc_ws, cfg_ws)["runs"]}
        assert (nc_by_id["OVERTURE_20261207T100000_2026-11-18.0_brussels"]["active_toi"], nc_by_id["OVERTURE_20261207T100000_2026-11-18.0_brussels"]["res6_tiles_count"]) == ("brussels", 0)
        assert (nc_by_id["OVERTURE_20261207T110000_2026-11-18.0_brussels"]["active_toi"], nc_by_id["OVERTURE_20261207T110000_2026-11-18.0_brussels"]["res6_tiles_count"]) == ("brussels", 28)

        # INFRA monotonicity & warm-cache markers
        traj = d0["infra_trajectory"]
        assert [(p["res6_tiles_count"], p["status"], p["cumulative_tiles"], p["is_warm_cache"]) for p in traj] == [
            (118, "SUCCESS", 118, False), (448, "SUCCESS", 448, False), (2682, "FAILED", 448, False),
            (2682, "SUCCESS", 2682, False), (118, "SUCCESS", 2682, True), (28, "SUCCESS", 2682, True),
        ]

        # ISO deduplication xN (tie-break on_disk=True + union crescendo_cells) & gaps >= 5.0%
        bxl_m = next(m for m in d0["iso_milestones"] if m["active_toi"] == "brussels")
        assert bxl_m["repeat_count"] == 3 and bxl_m["on_disk_count"] == 1 and bxl_m["metrics_only_count"] == 2
        assert bxl_m["run_id"] == iso_disk_1 and bxl_m["latest_on_disk_run_id"] == iso_disk_1 and bxl_m["crescendo_cells"] == ["P1_A1"]
        assert [(g["from_tiles"], g["to_tiles"], g["kind"]) for g in d0["gaps"]] == [(118, 448, "internal"), (448, 588, "internal"), (588, 2682, "internal")]

        # CLI --json-summary output
        no_py_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        proc = subprocess.run([sys.executable, "tools/datalake_cockpit.py", "--root-dir", str(ws), "--json-summary"], env=no_py_env, capture_output=True, text=True)
        assert proc.returncode == 0, f"CLI failed: {proc.stdout}{proc.stderr}"
        payload = json.loads(proc.stdout)
        assert payload["summary"]["e2e_drops_count"] == 3 and payload["summary"]["e2e_corridor_runs"] == 17
        assert len(payload["e2e_timeline"]["drops"]) == 3 and payload["e2e_timeline"]["drops"][0]["gaps_count"] == 3

        # Exports DAG (EXP_*) scenario: explicit dag_name='exports', empty dag_name prefix fallback, non-corridor exclusion & safe e2e.html rendering
        exp_full = "EXP_20261207T200000_2026-11-18.0_benelux_fr_de_v1.01"
        exp_part = "EXP_20261207T193000_2026-11-18.0_brussels_v1.01"
        exp_non_corr = "EXP_20261207T210000_brussels_v1.01"
        rm_with_exp = [
            *rm_records,
            {"run_id": exp_full, "dag_name": "exports", "ts_utc": "2026-12-07T20:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 0},
            {"run_id": exp_part, "dag_name": "", "ts_utc": "2026-12-07T19:30:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0},
            {"run_id": exp_non_corr, "dag_name": "exports", "ts_utc": "2026-12-07T21:00:00+00:00", "status": "SUCCESS", "dataset": "brussels", "overture_release": rel_act, "drop_date": dd_act, "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0},
        ]
        pq.write_table(pa.Table.from_pylist(rm_with_exp), (met_dir / "run_metrics.parquet").as_posix())
        exp_out = ws / "data/cockpit_exp"
        exp_idx = tool.execute(out_dir=exp_out)
        exp_e2e = exp_idx["e2e_timeline"]
        assert exp_e2e["summary"]["corridor_runs_by_dag"]["exports"] == 2 and exp_e2e["summary"]["excluded_non_corridor_runs"] == 3
        exp_d0 = exp_e2e["drops"][0]
        assert [r["run_id"] for r in exp_d0["exports_runs"]] == [exp_part, exp_full] and exp_d0["counts"]["exports"] == 2
        assert exp_d0["e2e_ingestion"]["stages_count"] == 25 and round(sum(exp_d0["e2e_ingestion"]["by_dag"][d]["duration_pct"] for d in ("overture", "infra", "iso")), 1) == 100.0
        exp_runs_by_id = {r["run_id"]: r for r in exp_d0["runs"]}
        assert exp_runs_by_id[exp_full]["milestone_label"] == "EXPORTS commercial" and exp_runs_by_id[exp_part]["milestone_label"] == "EXPORTS brussels partial"
        exp_e2e_txt = (exp_out / "e2e.html").read_text(encoding="utf-8")
        assert '<option value="exports">EXPORTS</option>' in exp_e2e_txt and 'data-dag="exports"' in exp_e2e_txt and "EXPORTS=2" in exp_e2e_txt
        assert f"<code>{exp_full}</code>" in exp_e2e_txt and f"<code>{exp_part}</code>" in exp_e2e_txt and exp_non_corr not in exp_e2e_txt
        assert f"<code>{exp_full}</code></a>" not in exp_e2e_txt and "details/iso_EXP_" not in exp_e2e_txt
        href_re = re.compile(r'href="([^"]+)"')
        for gen_f in sorted(exp_out.rglob("*")):
            if gen_f.is_file() and gen_f.suffix in (".html", ".css", ".js"):
                txt = gen_f.read_text(encoding="utf-8")
                assert re.search(r"(?:https?|file)://", txt, re.IGNORECASE) is None
                if gen_f.suffix == ".html":
                    for target_href in href_re.findall(txt):
                        assert (gen_f.parent / target_href.split("?", 1)[0].split("#", 1)[0]).resolve().exists(), f"Broken href '{target_href}'"
        syn_runs = [{**r, "on_disk": True} if r["run_id"] == exp_full else r for r in exp_d0["runs"]]
        syn_exp_idx = {**exp_idx, "runs": [*exp_idx["runs"], {"run_id": exp_full, "dag_name": "exports"}], "e2e_timeline": {**exp_e2e, "drops": [{**exp_d0, "runs": syn_runs}, *exp_e2e["drops"][1:]]}}
        syn_e2e_txt = tool.render_e2e_page(syn_exp_idx, exp_out, ws).read_text(encoding="utf-8")
        exp_href = tool.detail_page_relpath("exp_run", exp_full)
        assert f'href="{exp_href}"><code>{exp_full}</code></a>' in syn_e2e_txt and "details/iso_EXP_" not in syn_e2e_txt

        # Resilience on corrupt & missing parquet files (WARNING [TOOL-DEVEX-12], no crash), stage order & [GLOBAL-ARC-25]
        (met_dir / "run_metrics.parquet").write_bytes(b"NOT_A_PARQUET")
        (met_dir / "crescendo_matrix.parquet").unlink()
        (met_dir / "stage_metrics.parquet").write_bytes(b"NOT_A_PARQUET")
        with caplog.at_level(logging.WARNING):
            e2e_deg = CockpitE2eIndexerMixin.build_e2e_crescendo_timeline(ws, cfg_ws, idx["overture"], idx["infra"], idx["runs"])
            CockpitE2eIngestionMixin.attach_e2e_ingestion_to_timeline(ws, cfg_ws, e2e_deg)
        assert e2e_deg["sources"]["run_metrics_status"] == "CORRUPT" and e2e_deg["sources"]["crescendo_status"] == "MISSING" and e2e_deg["sources"]["stage_metrics_status"] == "CORRUPT"
        assert "[TOOL-DEVEX-12]" in caplog.text
        (met_dir / "stage_metrics.parquet").unlink()
        assert CockpitE2eIngestionMixin.load_stage_metrics_by_run(ws, cfg_ws)["status"] == "MISSING"
        fb_ord = CockpitE2eIngestionMixin.resolve_canonical_stage_order({})
        assert sum(len(v) for v in fb_ord.values()) == 25
        ini_ord = CockpitE2eIngestionMixin.resolve_canonical_stage_order({"dag.execution_order": '[{"idx": 52, "id": "b"}, {"idx": 15, "id": "a"}]'})
        assert ini_ord["iso"] == [(15, "a"), (52, "b")]
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-25\]"):
            CockpitE2eIndexerMixin.load_e2e_metrics_sources(ws, {"global.metrics_dir": ""})
        with pytest.raises(KeyError):
            CockpitE2eIngestionMixin.load_stage_metrics_by_run(ws, {})
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-25\]"):
            CockpitE2eIngestionMixin.load_stage_metrics_by_run(ws, {"global.metrics_dir": ""})
