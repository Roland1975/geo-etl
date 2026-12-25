# tests/tool/devex_cli/test_TOOL_DEVEX_03_metrics_prune_and_strict_clean.py

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Dict, List
import pyarrow as pa
import pyarrow.parquet as pq

from core.parquet_contracts import ParquetContractValidator
import core.utils.logging as logging_pkg
from core.utils.logging.crescendo_matrix_store import build_default_crescendo_cells, upsert_crescendo_matrix_atomic
from core.utils.logging.metrics_registry_prune import prune_metrics_registry_to_disk_runs
from core.utils.logging.metrics_registry_sink import _RUN_METRICS_SCHEMA, _STAGE_METRICS_SCHEMA
import core.utils.utils_logging_cli as logging_facade
from tests.base_test import BaseGeoETLTest
from tools.clean_datalake import CleanDatalakeTool
from tools.make_help import MakeHelpTool
from tools.mixins.datalake_cockpit import CORRIDOR_DATASET, CockpitE2eIndexerMixin


class TestToolDevex03MetricsPruneAndStrictClean(BaseGeoETLTest):
    """[TOOL-DEVEX-03] [GLOBAL-ARC-46] [GLOBAL-ARC-50] [GLOBAL-ARC-27] [TOOL-DEVEX-12] Hermetic validation of --strict-active-only, metrics_registry_prune & E2E ghost drop collapse."""

    def test_TOOL_DEVEX_03_metrics_prune_and_strict_clean(self) -> None:
        # 1) Public exports in core.utils.logging & facade core.utils.utils_logging_cli
        assert "prune_metrics_registry_to_disk_runs" in logging_pkg.__all__
        assert "prune_metrics_registry_to_disk_runs" in logging_facade.__all__
        assert logging_facade.prune_metrics_registry_to_disk_runs is prune_metrics_registry_to_disk_runs

        sb = self.tmp_path / "strict_clean_sb"
        data_dir = sb / "data"
        ov_base = data_dir / "in/overture"
        keep_ov = "OVERTURE_20261209T120908_2026-11-18.0_benelux_border_corridor"
        keep_inf = "INFRA_20261209T181530_2026-12-09_benelux_fr_de__gtfs_peak_benelux_fr_de"
        act_inf_030 = "INFRA_20261209T140000_2026-12-09_benelux_fr_de__gtfs_peak_benelux_fr_de"
        prev_inf_030 = "INFRA_20261204T140000_2026-12-04_benelux_fr_de__gtfs_peak_benelux_fr_de"
        keep_iso = "ISO_20261209T215043_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
        old_iso = "ISO_20261201T100000_2026-11-18.0_benelux_border_corridor_brussels"
        arch_iso = "ISO_20261130T090000_2026-11-18.0_benelux_border_corridor_brussels"

        for d in (
            ov_base / "2026-11-18.0/benelux_border_corridor", ov_base / "manifests/releases", ov_base / "manifests/revisions",
            data_dir / "in/drops/2026-12-09", data_dir / "in/drops/2026-12-04",
            data_dir / "infra/prepared/2026-12-09", data_dir / "infra/prepared/2026-12-04",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__dae7aea9a73dd81f",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__prev111111111111",
            data_dir / "infra/valhalla_tiles/5eed53c869100b85", data_dir / "infra/valhalla_tiles/prev222222222222",
            data_dir / "infra/gtfs_patched/12459ae695e88f4d", data_dir / "infra/gtfs_patched/prev333333333333",
            data_dir / "infra/transit_baseline/12459ae695e88f4d", data_dir / "infra/transit_baseline/prev333333333333",
            data_dir / "infra/manifests/profiles", data_dir / "infra/manifests/revisions", data_dir / "infra/maps",
            data_dir / "runs/overture" / keep_ov, data_dir / "runs/infra" / keep_inf,
            data_dir / "runs/infra" / act_inf_030, data_dir / "runs/infra" / prev_inf_030,
            data_dir / "runs/iso" / keep_iso, data_dir / "runs/iso" / old_iso, data_dir / "runs/iso/_archive" / arch_iso,
            data_dir / "metrics",
        ):
            d.mkdir(parents=True, exist_ok=True)
            (d / "stub.bin").write_bytes(b"z" * 512)

        os.symlink("2026-11-18.0", ov_base / "active")
        os.symlink("5eed53c869100b85", data_dir / "infra/valhalla_tiles/active")
        os.symlink("2026-12-09", data_dir / "infra/prepared/active")
        (ov_base / "manifests/overture_manifest.json").write_text(json.dumps({
            "active_release": "2026-11-18.0", "revision_id": "OVERTURE_REV_ACT", "previous_revision_id": "OVERTURE_REV_PREV",
        }), encoding="utf-8")
        (ov_base / "manifests/releases/2026-11-18.0.json").write_text("{}", encoding="utf-8")
        for rname in ("OVERTURE_REV_ACT.json", "OVERTURE_REV_PREV.json"):
            (ov_base / "manifests/revisions" / rname).write_text("{}", encoding="utf-8")

        act_doc = {
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "v3_cache_layout": "h3_res6_v3",
            "osm_bundle_id": "benelux_fr_de__osm", "osm_graph_hash": "dae7aea9a73dd81f",
            "tiles_hash": "5eed53c869100b85", "gtfs_bundle_hash": "12459ae695e88f4d",
            "revision_id": "REV_ACT", "previous_revision_id": "REV_PREV", "producer_run_id": keep_inf, "infra_0_30_run_id": act_inf_030,
            "active_artifacts": {
                "valhalla_v3_cache": "data/infra/valhalla_cache/benelux_fr_de__osm__dae7aea9a73dd81f",
                "valhalla_tiles": "data/infra/valhalla_tiles/5eed53c869100b85",
                "gtfs_patched": "data/infra/gtfs_patched/12459ae695e88f4d",
                "transit_baseline": "data/infra/transit_baseline/12459ae695e88f4d",
            },
        }
        prev_doc = {
            "schema_version": "infra_v3", "cache_layout": "h3_res6_v3", "v3_cache_layout": "h3_res6_v3",
            "osm_bundle_id": "benelux_fr_de__osm", "osm_graph_hash": "prev111111111111",
            "tiles_hash": "prev222222222222", "gtfs_bundle_hash": "prev333333333333",
            "revision_id": "REV_PREV", "infra_0_30_run_id": prev_inf_030,
            "active_artifacts": {
                "valhalla_v3_cache": "data/infra/valhalla_cache/benelux_fr_de__osm__prev111111111111",
                "valhalla_tiles": "data/infra/valhalla_tiles/prev222222222222",
                "gtfs_patched": "data/infra/gtfs_patched/prev333333333333",
                "transit_baseline": "data/infra/transit_baseline/prev333333333333",
            },
        }
        (data_dir / "infra/manifests/infra_manifest.json").write_text(json.dumps(act_doc), encoding="utf-8")
        (data_dir / "infra/manifests/profiles/peak.json").write_text(json.dumps(act_doc), encoding="utf-8")
        (data_dir / "infra/manifests/revisions/REV_ACT.json").write_text(json.dumps(act_doc), encoding="utf-8")
        (data_dir / "infra/manifests/revisions/REV_PREV.json").write_text(json.dumps(prev_doc), encoding="utf-8")
        (data_dir / "runs/iso" / keep_iso / "lineage_manifest.json").write_text(json.dumps({
            "run_id": keep_iso, "dag_name": "iso", "active_toi": "benelux_fr_de",
            "overture_release": "2026-11-18.0", "overture_dataset": CORRIDOR_DATASET,
            "drop_date": "2026-12-09", "profile": "benelux_fr_de__gtfs_peak", "tiles_hash": "5eed53c869100b85",
        }), encoding="utf-8")

        # Seed data/metrics/ with 7 runs (3 canonical + active/prev INFRA 0-30 + 1 old disk + 1 archived/ghost) & stale P1_A1 DONE cell
        base_r = {f.name: (0 if pa.types.is_integer(f.type) else (0.0 if pa.types.is_floating(f.type) else "")) for f in _RUN_METRICS_SCHEMA}
        base_s = {f.name: (0 if pa.types.is_integer(f.type) else (0.0 if pa.types.is_floating(f.type) else "")) for f in _STAGE_METRICS_SCHEMA}
        rm_rows = [
            {**base_r, "run_id": arch_iso, "dag_name": "iso", "ts_utc": "2026-11-30T09:00:00+00:00", "status": "SUCCESS", "active_toi": "brussels", "dataset": CORRIDOR_DATASET, "overture_release": "2026-11-18.0", "drop_date": "2026-12-04", "res6_tiles_count": 28},
            {**base_r, "run_id": old_iso, "dag_name": "iso", "ts_utc": "2026-12-01T10:00:00+00:00", "status": "SUCCESS", "active_toi": "brussels", "dataset": CORRIDOR_DATASET, "overture_release": "2026-11-18.0", "drop_date": "2026-12-04", "res6_tiles_count": 28},
            {**base_r, "run_id": prev_inf_030, "dag_name": "infra", "ts_utc": "2026-12-04T14:00:00+00:00", "status": "SUCCESS", "active_toi": "benelux_fr_de", "dataset": CORRIDOR_DATASET, "overture_release": "2026-11-18.0", "drop_date": "2026-12-04", "profile_id": "benelux_fr_de__gtfs_peak", "res6_tiles_count": 2682},
            {**base_r, "run_id": keep_ov, "dag_name": "overture", "ts_utc": "2026-12-09T12:09:08+00:00", "status": "SUCCESS", "active_toi": "uccle_churchill", "dataset": CORRIDOR_DATASET, "overture_release": "2026-11-18.0", "drop_date": "2026-12-08", "profile_id": "benelux_fr_de__gtfs_peak", "res6_tiles_count": 3},
            {**base_r, "run_id": act_inf_030, "dag_name": "infra", "ts_utc": "2026-12-09T14:00:00+00:00", "status": "SUCCESS", "active_toi": "benelux_fr_de", "dataset": CORRIDOR_DATASET, "overture_release": "2026-11-18.0", "drop_date": "2026-12-09", "profile_id": "benelux_fr_de__gtfs_peak", "res6_tiles_count": 2682},
            {**base_r, "run_id": keep_inf, "dag_name": "infra", "ts_utc": "2026-12-09T18:15:30+00:00", "status": "SUCCESS", "active_toi": "benelux_fr_de", "dataset": CORRIDOR_DATASET, "overture_release": "2026-11-18.0", "drop_date": "2026-12-09", "profile_id": "benelux_fr_de__gtfs_peak", "res6_tiles_count": 2682},
            {**base_r, "run_id": keep_iso, "dag_name": "iso", "ts_utc": "2026-12-09T21:50:43+00:00", "status": "SUCCESS", "active_toi": "benelux_fr_de", "dataset": CORRIDOR_DATASET, "overture_release": "2026-11-18.0", "drop_date": "2026-12-09", "profile_id": "benelux_fr_de__gtfs_peak", "res6_tiles_count": 2682, "res12_cells_count": 900000},
        ]
        sm_rows = sorted([{**base_s, "run_id": r["run_id"], "stage_id": "infra_build_valhalla_graph" if r["run_id"] in (act_inf_030, prev_inf_030) else "stage_a", "cost_bucket": r["dag_name"]} for r in rm_rows], key=lambda x: (x["run_id"], x["stage_id"]))
        met_dir = data_dir / "metrics"
        pq.write_table(pa.Table.from_pylist(rm_rows, schema=_RUN_METRICS_SCHEMA), met_dir / "run_metrics.parquet", compression="zstd")
        pq.write_table(pa.Table.from_pylist(sm_rows, schema=_STAGE_METRICS_SCHEMA), met_dir / "stage_metrics.parquet", compression="zstd")
        seed_cells = build_default_crescendo_cells()
        for c in seed_cells:
            if c["cell_id"] == "P1_A1":
                c.update({"status": "DONE", "run_id": old_iso, "active_toi": "brussels", "res6_tiles_count": 28})
        upsert_crescendo_matrix_atomic(met_dir, seed_cells)
        (met_dir / ".metrics.lock").unlink(missing_ok=True)

        cfg: Dict[str, Any] = {
            **self.config, "global.output_base_dir": (data_dir / "runs").as_posix(), "global.overture_base_dir": ov_base.as_posix(),
            "global.overture_manifest_path": (ov_base / "manifests/overture_manifest.json").as_posix(),
            "global.infra_manifest_path": (data_dir / "infra/manifests/infra_manifest.json").as_posix(),
            "global.valhalla_cache_dir": (data_dir / "infra/valhalla_cache").as_posix(),
            "global.valhalla_tiles_base_dir": (data_dir / "infra/valhalla_tiles").as_posix(),
            "global.gtfs_patched_base_dir": (data_dir / "infra/gtfs_patched").as_posix(),
            "global.transit_baseline_dir": (data_dir / "infra/transit_baseline").as_posix(),
            "global.infra_raw_drops_dir": (data_dir / "in/drops").as_posix(),
            "global.infra_prepared_dir": (data_dir / "infra/prepared").as_posix(),
            "global.infra_maps_dir": (data_dir / "infra/maps").as_posix(),
            "global.metrics_dir": met_dir.as_posix(), "global.active_infra_drop": "2026-12-09",
        }
        tool = CleanDatalakeTool(root_dir=sb, config=cfg)

        # 2) strict_active_only=False protects previous_revision_id & prev INFRA 0-30; True excludes them while keeping active INFRA 0-30
        d_def = tool.execute(apply=False, keep_runs=[keep_ov, keep_inf, keep_iso], strict_active_only=False)
        assert "REV_PREV" in d_def["protected"]["infra_revisions"] and "OVERTURE_REV_PREV" in d_def["protected"]["overture_revisions"]
        assert "prev222222222222" in d_def["protected"]["infra_valhalla_tiles"]
        assert {act_inf_030, prev_inf_030}.issubset(set(d_def["protected"]["infra_0_30_runs"])) and {act_inf_030, prev_inf_030}.issubset(set(d_def["protected"]["runs"]))
        d_str = tool.execute(apply=False, keep_runs=[keep_ov, keep_inf, keep_iso], strict_active_only=True, prune_metrics=True)
        assert d_str["strict_active_only"] is True and "REV_PREV" not in d_str["protected"]["infra_revisions"] and "OVERTURE_REV_PREV" not in d_str["protected"]["overture_revisions"]
        assert "prev222222222222" not in d_str["protected"]["infra_valhalla_tiles"] and "prev333333333333" not in d_str["protected"]["infra_gtfs"]
        assert act_inf_030 in d_str["protected"]["infra_0_30_runs"] and act_inf_030 in d_str["protected"]["runs"]
        assert prev_inf_030 not in d_str["protected"]["infra_0_30_runs"] and prev_inf_030 not in d_str["protected"]["runs"]
        # 2b) Legacy fallback without infra_0_30_run_id via 3 physical manifests (active + pinned hash)
        act_no_pin = {k: v for k, v in act_doc.items() if k != "infra_0_30_run_id"}
        for mp in (data_dir / "infra/manifests/infra_manifest.json", data_dir / "infra/manifests/profiles/peak.json", data_dir / "infra/manifests/revisions/REV_ACT.json"):
            mp.write_text(json.dumps(act_no_pin), encoding="utf-8")
        leg_ms = (
            (data_dir / "infra/valhalla_tiles/5eed53c869100b85/valhalla_tiles_manifest.json", "INFRA_LEG_VT"),
            (data_dir / "infra/transit_baseline/12459ae695e88f4d/transit_baseline_manifest.json", "INFRA_LEG_TB"),
            (data_dir / "infra/gtfs_patched/12459ae695e88f4d/gtfs_patched_manifest.json", "INFRA_LEG_GP"),
            (data_dir / "infra/valhalla_tiles/pintiles00000001/valhalla_tiles_manifest.json", "INFRA_PIN_VT"),
        )
        for lp, rid in leg_ms:
            lp.parent.mkdir(parents=True, exist_ok=True); lp.write_text(json.dumps({"producer_run_id": rid}), encoding="utf-8")
        (data_dir / "runs/iso/ISO_PIN_LEG").mkdir(parents=True, exist_ok=True)
        (data_dir / "runs/iso/ISO_PIN_LEG/lineage_manifest.json").write_text(json.dumps({"run_id": "ISO_PIN_LEG", "tiles_hash": "pintiles00000001"}), encoding="utf-8")
        (data_dir / "pins/sentinels").mkdir(parents=True, exist_ok=True); os.symlink("../../runs/iso/ISO_PIN_LEG", data_dir / "pins/sentinels/sent_leg")
        d_leg = tool.execute(apply=False, keep_runs=[keep_ov, keep_inf, keep_iso], strict_active_only=True)
        assert {"INFRA_LEG_VT", "INFRA_LEG_TB", "INFRA_LEG_GP", "INFRA_PIN_VT"}.issubset(set(d_leg["protected"]["infra_0_30_runs"]))
        assert {"INFRA_LEG_VT", "INFRA_LEG_TB", "INFRA_LEG_GP", "INFRA_PIN_VT"}.issubset(set(d_leg["protected"]["runs"]))
        shutil.rmtree(data_dir / "pins"); shutil.rmtree(data_dir / "runs/iso/ISO_PIN_LEG"); shutil.rmtree(data_dir / "infra/valhalla_tiles/pintiles00000001")
        for lp, _rid in leg_ms[:3]: lp.unlink()
        for mp in (data_dir / "infra/manifests/infra_manifest.json", data_dir / "infra/manifests/profiles/peak.json", data_dir / "infra/manifests/revisions/REV_ACT.json"):
            mp.write_text(json.dumps(act_doc), encoding="utf-8")
        # 3) Dry-run metrics prune: pure read-only (0 lock/tmp, 0 parquet mutation, exact counts)
        mp_dry = d_str["metrics_pruned"]
        assert mp_dry is not None and mp_dry["mode"] == "dry_run" and mp_dry["before_runs"] == 7 and mp_dry["kept_runs"] == 6 and mp_dry["pruned_runs"] == 1 and mp_dry["pruned_stages"] == 1
        assert not (met_dir / ".metrics.lock").exists() and not list(met_dir.glob(".*.tmp.*"))
        assert pq.read_table(met_dir / "run_metrics.parquet").num_rows == 7

        # 4) Full apply purge + strict_active_only + prune_metrics + Z-Order contract validation + Crescendo reset + idempotence
        res = tool.execute(apply=True, include_archives=True, purge_old_drops=True, strict_active_only=True, prune_metrics=True, keep_runs=[keep_ov, keep_inf, keep_iso])
        for gone in (
            ov_base / "manifests/revisions/OVERTURE_REV_PREV.json", data_dir / "infra/manifests/revisions/REV_PREV.json",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__prev111111111111", data_dir / "infra/valhalla_tiles/prev222222222222",
            data_dir / "infra/gtfs_patched/prev333333333333", data_dir / "infra/transit_baseline/prev333333333333",
            data_dir / "runs/infra" / prev_inf_030, data_dir / "runs/iso" / old_iso, data_dir / "runs/iso/_archive" / arch_iso, data_dir / "in/drops/2026-12-04",
        ):
            assert not gone.exists(), f"Expected purged: {gone}"
        for kept in (
            ov_base / "manifests/revisions/OVERTURE_REV_ACT.json", data_dir / "infra/manifests/revisions/REV_ACT.json",
            data_dir / "infra/valhalla_cache/benelux_fr_de__osm__dae7aea9a73dd81f", data_dir / "infra/valhalla_tiles/5eed53c869100b85",
            data_dir / "runs/overture" / keep_ov, data_dir / "runs/infra" / keep_inf, data_dir / "runs/infra" / act_inf_030, data_dir / "runs/iso" / keep_iso,
        ):
            assert kept.exists(), f"Expected kept: {kept}"

        mp = res["metrics_pruned"]
        assert mp is not None and mp["mode"] == "apply" and mp["kept_runs"] == 4 and mp["pruned_runs"] == 3 and mp["kept_stages"] == 4 and mp["pruned_stages"] == 3 and mp["crescendo_reconciled"] is True and mp["crescendo_done"] == 1
        kept_rm_ids = {r["run_id"] for r in pq.read_table(met_dir / "run_metrics.parquet").to_pylist()}
        kept_sm_rows = pq.read_table(met_dir / "stage_metrics.parquet").to_pylist()
        assert kept_rm_ids == {keep_ov, keep_inf, act_inf_030, keep_iso}
        assert any(r["run_id"] == act_inf_030 and r["stage_id"] == "infra_build_valhalla_graph" and r["cost_bucket"] == "infra" for r in kept_sm_rows)
        assert not list(met_dir.glob(".*.tmp.*"))
        self.db.execute("PRAGMA preserve_insertion_order=false")
        for fname, contract in (
            ("run_metrics.parquet", ParquetContractValidator.get_run_metrics_contract()),
            ("stage_metrics.parquet", ParquetContractValidator.get_stage_metrics_contract()),
            ("crescendo_matrix.parquet", ParquetContractValidator.get_crescendo_matrix_contract()),
        ):
            p = met_dir / fname
            assert pq.ParquetFile(p).metadata.row_group(0).column(0).compression == "ZSTD"
            assert ParquetContractValidator.validate_file(self.db, p, contract, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        c_by_id = {r["cell_id"]: r for r in pq.read_table(met_dir / "crescendo_matrix.parquet").to_pylist()}
        assert len(c_by_id) == 12 and c_by_id["P1_A1"]["status"] == "TODO" and c_by_id["P1_A1"]["run_id"] == ""
        assert c_by_id["P3_A1"]["status"] == "DONE" and c_by_id["P3_A1"]["run_id"] == keep_iso

        idem = tool.execute(apply=True, include_archives=True, purge_old_drops=True, strict_active_only=True, prune_metrics=True, keep_runs=[keep_ov, keep_inf, keep_iso])
        assert idem["candidates_count"] == 0 and idem["metrics_pruned"]["pruned_runs"] == 0 and idem["metrics_pruned"]["pruned_stages"] == 0

        # 5) Cockpit E2E timeline collapses ghost OVERTURE-only drop (drop_date=2026-12-08) into active 2026-12-09 drop
        disk_runs: List[Dict[str, Any]] = [
            {"run_id": keep_ov, "dag_name": "overture", "overture_release": "2026-11-18.0", "overture_dataset": CORRIDOR_DATASET, "drop_date": "2026-12-08", "profile": "benelux_fr_de__gtfs_peak", "status": "SUCCESS"},
            {"run_id": act_inf_030, "dag_name": "infra", "overture_release": "2026-11-18.0", "overture_dataset": CORRIDOR_DATASET, "drop_date": "2026-12-09", "profile": "benelux_fr_de__gtfs_peak", "active_toi": "benelux_fr_de", "status": "SUCCESS"},
            {"run_id": keep_inf, "dag_name": "infra", "overture_release": "2026-11-18.0", "overture_dataset": CORRIDOR_DATASET, "drop_date": "2026-12-09", "profile": "benelux_fr_de__gtfs_peak", "active_toi": "benelux_fr_de", "status": "SUCCESS"},
            {"run_id": keep_iso, "dag_name": "iso", "overture_release": "2026-11-18.0", "overture_dataset": CORRIDOR_DATASET, "drop_date": "2026-12-09", "profile": "benelux_fr_de__gtfs_peak", "active_toi": "benelux_fr_de", "status": "SUCCESS"},
        ]
        e2e = CockpitE2eIndexerMixin.build_e2e_crescendo_timeline(
            sb, cfg, {"active_release": "2026-11-18.0"}, {"drop_date": "2026-12-09", "active_gtfs_profile": "benelux_fr_de__gtfs_peak", "compiled_tiles_count": 2682}, disk_runs,
        )
        assert e2e["summary"]["drops_count"] == 1 and e2e["summary"]["corridor_runs_total"] == 4 and e2e["summary"]["corridor_runs_on_disk"] == 4 and e2e["summary"]["corridor_runs_metrics_only"] == 0
        assert e2e["drops"][0]["overture_attached_by_release"] is True and len(e2e["drops"][0]["overture_runs"]) == 1

        # 6) CLI --help, Makefile dry-run & MakeHelpTool docs check
        repo_root = Path(__file__).resolve().parents[3]
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        hlp = subprocess.run([sys.executable, "tools/clean_datalake.py", "--help"], cwd=str(repo_root), env=clean_env, capture_output=True, text=True, check=True).stdout
        assert "--strict-active-only" in hlp and "--prune-metrics" in hlp
        mk = subprocess.run(["make", "-n", "datalake-clean", "apply=1", "strict_active=1", "prune_metrics=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--apply" in mk and "--strict-active-only" in mk and "--prune-metrics" in mk
        assert MakeHelpTool(root_dir=repo_root).validate_makefile_docs() == []
