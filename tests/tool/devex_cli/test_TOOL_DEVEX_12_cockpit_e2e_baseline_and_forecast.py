# tests/tool/devex_cli/test_TOOL_DEVEX_12_cockpit_e2e_baseline_and_forecast.py

import json
import re
from typing import Any, Dict, List
import pyarrow as pa
import pyarrow.parquet as pq

from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.datalake_cockpit import DatalakeCockpitTool
import tools.mixins.datalake_cockpit as cockpit_pkg
from tools.mixins.datalake_cockpit import (
    CORRIDOR_DATASET,
    CORRIDOR_FULL_TILES,
    CockpitE2eBaselineMixin,
    CockpitE2eIngestionMixin,
)
from tools.mixins.metrics_forecast.mixin_metrics_cold_warm import PRIOR_KEY_MAP


class TestToolDevex12CockpitE2eBaselineAndForecast(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-12] [TOOL-DEVEX-09] [GLOBAL-ARC-25] [GLOBAL-ARC-31] Hermetic test for 25/25 cold forecast backfill & True E2E Baseline vs Milestones."""

    def test_TOOL_DEVEX_12_cockpit_e2e_baseline_and_forecast(self) -> None:
        assert CockpitE2eBaselineMixin in DatalakeCockpitTool.__mro__
        assert "CockpitE2eBaselineMixin" in cockpit_pkg.__all__

        # 1. Prior resolution (custom config override vs SSOT CONFIG) & exact conservation of all 8 [metrics_forecast] priors
        ssot_priors = CockpitE2eBaselineMixin.resolve_cockpit_cold_priors({})
        assert set(ssot_priors.keys()) == set(PRIOR_KEY_MAP.keys())
        prod_cfg = self.get_prod_config()
        for sk, fk in PRIOR_KEY_MAP.items():
            assert ssot_priors[sk] == float(prod_cfg[fk])

        custom_cfg = {fk: float(idx + 1) for idx, fk in enumerate(PRIOR_KEY_MAP.values())}
        custom_priors = CockpitE2eBaselineMixin.resolve_cockpit_cold_priors(custom_cfg)
        assert custom_priors["prior_gtfs_compile_s"] == 1.0 and custom_priors["prior_iso_s_per_tile"] == 8.0

        stage_order = CockpitE2eIngestionMixin.resolve_canonical_stage_order({})
        canon_counts = {d: len(stage_order[d]) for d in ("overture", "infra", "iso")}
        ov_sum = sum(CockpitE2eBaselineMixin.estimate_stage_cold_forecast("overture", sid, CORRIDOR_FULL_TILES, ssot_priors, canon_counts) for _, sid in stage_order["overture"])
        inf_sum = sum(CockpitE2eBaselineMixin.estimate_stage_cold_forecast("infra", sid, CORRIDOR_FULL_TILES, ssot_priors, canon_counts) for _, sid in stage_order["infra"])
        iso_sum = sum(CockpitE2eBaselineMixin.estimate_stage_cold_forecast("iso", sid, CORRIDOR_FULL_TILES, ssot_priors, canon_counts) for _, sid in stage_order["iso"])
        expected_inf = ssot_priors["prior_gtfs_compile_s"] + ssot_priors["prior_valhalla_build_s"] + CORRIDOR_FULL_TILES * (
            ssot_priors["prior_iso_shared_s_per_tile"] + ssot_priors["prior_iso_transit_s_per_tile"]
            + ssot_priors["prior_pillars_s_per_tile"] + ssot_priors["prior_probes_s_per_tile"]
        )
        assert abs(ov_sum - ssot_priors["prior_overture_s"]) < 1e-6
        assert abs(inf_sum - expected_inf) < 1e-4
        assert abs(iso_sum - ssot_priors["prior_iso_s_per_tile"] * CORRIDOR_FULL_TILES) < 1e-4

        # 2. Multi-epoch 3-drop workspace: 2026-12-04 True E2E Baseline, 2026-12-09 Active True E2E + milestones, 2026-12-10 partial milestone drop
        ws = self.tmp_path / "e2e_bl_ws"
        ov_base, inf_base, runs_base, met_dir = ws / "data/in/overture", ws / "data/infra", ws / "data/runs", ws / "data/metrics"
        for d in (ov_base / "manifests", inf_base / "manifests", runs_base / "iso", runs_base / "infra", runs_base / "overture", met_dir):
            d.mkdir(parents=True, exist_ok=True)
        rel_act, prof = "2026-11-18.0", "benelux_fr_de__gtfs_peak"
        (ov_base / "manifests/overture_manifest.json").write_text(json.dumps({"schema_version": "overture_v3", "active_release": rel_act, "datasets": {CORRIDOR_DATASET: {"total_rows": 100}}}), encoding="utf-8")
        (inf_base / "manifests/infra_manifest.json").write_text(json.dumps({"schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "drop_date": "2026-12-09", "active_gtfs_profile": prof, "compiled_h3_res6_tiles": [f"t{i}" for i in range(10)]}), encoding="utf-8")

        ov_d1, inf_d1, iso_d1 = "OVERTURE_20261204T080000_d1", "INFRA_20261204T120000_d1", "ISO_20261204T180000_d1"
        ov_d2, ov_s50, inf_d2, inf_delta = "OVERTURE_20261209T080000_d2", "OVERTURE_20261209T200000_s50", "INFRA_20261209T120000_d2", "INFRA_20261210T003000_delta"
        iso_d2, iso_replay, iso_d3 = "ISO_20261209T180000_d2", "ISO_20261210T080000_replay", "ISO_20261210T100000_d3_part"
        for sub, rid, dd in (("overture", ov_d2, "2026-12-09"), ("infra", inf_d2, "2026-12-09"), ("iso", iso_replay, "2026-12-09")):
            rdir = runs_base / sub / rid
            rdir.mkdir(parents=True, exist_ok=True)
            (rdir / "lineage_manifest.json").write_text(json.dumps({"run_id": rid, "dag_name": sub, "overture_release": rel_act, "overture_dataset": CORRIDOR_DATASET, "drop_date": dd, "profile": prof, "active_toi": "benelux_fr_de", "created_at_utc": "2026-12-09T12:00:00+00:00"}), encoding="utf-8")

        rm_rows: List[Dict[str, Any]] = [
            {"run_id": ov_d1, "dag_name": "overture", "ts_utc": "2026-12-04T08:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-04", "profile_id": prof, "active_toi": CORRIDOR_DATASET, "res6_tiles_count": 2682, "res6_tiles_computed": 0, "wall_duration_s": 3600.0},
            {"run_id": inf_d1, "dag_name": "infra", "ts_utc": "2026-12-04T12:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-04", "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 2500, "wall_duration_s": 14000.0},
            {"run_id": iso_d1, "dag_name": "iso", "ts_utc": "2026-12-04T18:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-04", "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 0, "wall_duration_s": 3500.0},
            {"run_id": ov_d2, "dag_name": "overture", "ts_utc": "2026-12-09T08:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-09", "profile_id": prof, "active_toi": CORRIDOR_DATASET, "res6_tiles_count": 2682, "res6_tiles_computed": 0, "wall_duration_s": 2700.0},
            {"run_id": ov_s50, "dag_name": "overture", "ts_utc": "2026-12-09T20:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-09", "profile_id": prof, "active_toi": CORRIDOR_DATASET, "res6_tiles_count": 2682, "res6_tiles_computed": 0, "wall_duration_s": 600.0},
            {"run_id": inf_d2, "dag_name": "infra", "ts_utc": "2026-12-09T12:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-09", "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 2534, "wall_duration_s": 12800.0},
            {"run_id": inf_delta, "dag_name": "infra", "ts_utc": "2026-12-10T00:30:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-09", "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 28, "wall_duration_s": 90.0},
            {"run_id": iso_d2, "dag_name": "iso", "ts_utc": "2026-12-09T18:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-09", "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 0, "wall_duration_s": 2800.0},
            {"run_id": iso_replay, "dag_name": "iso", "ts_utc": "2026-12-10T08:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-09", "profile_id": prof, "active_toi": "benelux_fr_de", "res6_tiles_count": 2682, "res6_tiles_computed": 0, "wall_duration_s": 2450.0},
            {"run_id": iso_d3, "dag_name": "iso", "ts_utc": "2026-12-10T10:00:00+00:00", "status": "SUCCESS", "dataset": CORRIDOR_DATASET, "overture_release": rel_act, "drop_date": "2026-12-10", "profile_id": prof, "active_toi": "brussels", "res6_tiles_count": 28, "res6_tiles_computed": 0, "wall_duration_s": 120.0},
        ]
        pq.write_table(pa.Table.from_pylist(rm_rows), (met_dir / "run_metrics.parquet").as_posix())

        sm_rows: List[Dict[str, Any]] = []
        for _, sid in stage_order["overture"]:
            sm_rows.append({"run_id": ov_d1, "stage_id": sid, "cost_bucket": "ov", "wall_duration_s": 400.0})
            sm_rows.append({"run_id": ov_d2, "stage_id": sid, "cost_bucket": "ov", "wall_duration_s": 300.0})
        sm_rows.append({"run_id": ov_s50, "stage_id": "overture_build_morphology_store", "cost_bucket": "ov", "wall_duration_s": 150.0})
        for rid, dur_p, dur_pr in ((inf_d1, 13900.0, 100.0), (inf_d2, 12720.0, 80.0)):
            sm_rows.append({"run_id": rid, "stage_id": "infra_build_routing_pillars", "cost_bucket": "inf", "wall_duration_s": dur_p})
            sm_rows.append({"run_id": rid, "stage_id": "infra_build_transit_probes", "cost_bucket": "inf", "wall_duration_s": dur_pr})
        sm_rows.append({"run_id": inf_delta, "stage_id": "infra_build_isochrones_res9", "cost_bucket": "inf", "wall_duration_s": 50.0})
        sm_rows.append({"run_id": inf_delta, "stage_id": "infra_build_transit_isochrones", "cost_bucket": "inf", "wall_duration_s": 40.0})
        for _, sid in stage_order["iso"]:
            sm_rows.append({"run_id": iso_d1, "stage_id": sid, "cost_bucket": "iso", "wall_duration_s": 500.0})
            sm_rows.append({"run_id": iso_d2, "stage_id": sid, "cost_bucket": "iso", "wall_duration_s": 400.0})
            sm_rows.append({"run_id": iso_replay, "stage_id": sid, "cost_bucket": "iso", "wall_duration_s": 350.0})
        sm_rows.append({"run_id": iso_d3, "stage_id": "build_wide_feature_table_res12", "cost_bucket": "iso", "wall_duration_s": 120.0})
        pq.write_table(pa.Table.from_pylist(sm_rows), (met_dir / "stage_metrics.parquet").as_posix())

        cfg = {
            "global.output_base_dir": "data/runs", "global.metrics_dir": "data/metrics",
            "global.overture_base_dir": "data/in/overture", "global.overture_manifest_path": "data/in/overture/manifests/overture_manifest.json",
            "global.infra_manifest_path": "data/infra/manifests/infra_manifest.json", "global.valhalla_cache_dir": "data/infra/valhalla_cache",
        }
        out_dir = ws / "data/cockpit"
        idx = DatalakeCockpitTool(root_dir=ws, config=cfg).execute(out_dir=out_dir)
        e2e = idx["e2e_timeline"]
        drops_by_dd = {d["drop_date"]: d for d in e2e["drops"]}

        d_act, d_prev, d_part = drops_by_dd["2026-12-09"], drops_by_dd["2026-12-04"], drops_by_dd["2026-12-10"]
        assert d_act["e2e_baseline"]["classification"] == "TRUE_E2E_BASELINE" and d_prev["e2e_baseline"]["classification"] == "TRUE_E2E_BASELINE"
        assert d_part["e2e_baseline"]["classification"] == "INCREMENTAL_MILESTONE" and "INFRA" in d_part["e2e_baseline"]["missing_pillars"]
        assert d_act["e2e_ingestion"]["stages_count"] == 25 and d_act["e2e_ingestion"]["observed_stages_count"] == 20
        assert d_act["e2e_ingestion"]["purged_stages_count"] == 5 and d_act["e2e_ingestion"]["delta_backfilled_count"] == 2
        assert d_act["e2e_baseline"]["delta_vs_baseline_s"] == -500.0 and d_act["e2e_baseline"]["delta_vs_baseline_pct"] < 0.0
        assert d_act["e2e_baseline"]["prev_baseline_date"] == "2026-12-04" and d_act["e2e_baseline"]["inter_e2e_delta_s"] < 0.0 and d_act["e2e_baseline"]["inter_e2e_delta_pct"] < 0.0
        assert d_prev["e2e_baseline"]["prev_baseline_date"] == "" and d_prev["e2e_baseline"]["inter_e2e_delta_s"] is None

        runs_by_id = {r["run_id"]: r for r in d_act["runs"]}
        assert runs_by_id[ov_d2]["run_classification"] == "TRUE_E2E_BASELINE" and runs_by_id[inf_d2]["run_classification"] == "TRUE_E2E_BASELINE" and runs_by_id[iso_d2]["run_classification"] == "TRUE_E2E_BASELINE"
        assert runs_by_id[ov_s50]["milestone_label"] == "OVERTURE S50 opt" and runs_by_id[inf_delta]["milestone_label"] == "INFRA 28t delta" and runs_by_id[iso_replay]["milestone_label"] == "ISO replay"
        assert e2e["summary"]["true_e2e_baselines_count"] == 2 and e2e["summary"]["incremental_milestone_drops_count"] == 1

        # 3. Empty-drop no-op invariant
        empty_drop: Dict[str, Any] = {"e2e_ingestion": {"status": "EMPTY", "stages": [], "total_duration_s": 0.0, "stages_count": 0, "by_dag": {}}}
        res_empty = CockpitE2eBaselineMixin.backfill_drop_ingestion_forecast(empty_drop, stage_order, ssot_priors)
        assert res_empty["stages"] == [] and res_empty["canonical_stages_total"] == 25 and res_empty["forecast_stages_count"] == 0

        # 4. Offline HTML/SVG/CSS audit: zero http(s)://, zero file://, zero xmlns=, 100% valid relative hrefs & baseline/forecast markers
        href_re = re.compile(r'href="([^"]+)"')
        for gen_f in sorted(out_dir.rglob("*")):
            if gen_f.is_file() and gen_f.suffix in (".html", ".css", ".js"):
                txt = gen_f.read_text(encoding="utf-8")
                assert re.search(r"(?:https?|file)://", txt, re.IGNORECASE) is None
                if gen_f.suffix == ".html":
                    for target_href in href_re.findall(txt):
                        assert (gen_f.parent / target_href.split("?", 1)[0].split("#", 1)[0]).resolve().exists()
        e2e_html = (out_dir / "e2e.html").read_text(encoding="utf-8")
        assert "xmlns=" not in e2e_html and "TRUE E2E BASELINE" in e2e_html and "INCREMENTAL MILESTONE" in e2e_html
        assert 'stroke-dasharray="4 3"' in e2e_html and 'data-role="TRUE_E2E_BASELINE"' in e2e_html and "vs prev True E2E 2026-12-04" in e2e_html
