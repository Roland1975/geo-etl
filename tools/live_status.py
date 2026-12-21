#!/usr/bin/env python3
# tools/live_status.py
"""[TOOL-DEVEX-09], [TOOL-DEVEX-16] & [GLOBAL-ARC-46] Read-only live status CLI for Batch, 4-DAG ETL & deviations."""

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.base_tool import BaseCLITool, now_brussels
from tools.mixins.live_status import (
    AsciiRendererMixin,
    CommandResolverMixin,
    DEFAULT_HEAL_PRIORS_S,
    DEFAULT_SHM_STATS_PATH,
    EtaAndRendererMixin,
    EtlTelemetryProbeMixin,
    MAX_ASCII_BYTES,
    MAX_ASCII_LINES,
    MAX_COMPACT_BYTES,
    MAX_COMPACT_LINES,
    ProcAndBatchProbeMixin,
    SHORT_LOT_PHASE_WEIGHTS,
)


class LiveStatusTool(
    ProcAndBatchProbeMixin,
    EtlTelemetryProbeMixin,
    CommandResolverMixin,
    EtaAndRendererMixin,
    AsciiRendererMixin,
    BaseCLITool,
):
    """[TOOL-DEVEX-09] [GLOBAL-ARC-31] Read-only CLI probe unifying Batch, 4-DAG ETL telemetry, E2E plans & heal/AR."""

    SHM_STATS_PATH = DEFAULT_SHM_STATS_PATH
    HEAL_PRIORS_S = DEFAULT_HEAL_PRIORS_S
    SHORT_WEIGHTS = SHORT_LOT_PHASE_WEIGHTS
    ASCII_MAX_LINES = MAX_ASCII_LINES
    ASCII_MAX_BYTES = MAX_ASCII_BYTES
    COMPACT_MAX_LINES = MAX_COMPACT_LINES
    COMPACT_MAX_BYTES = MAX_COMPACT_BYTES

    def collect_status(
        self,
        lot: Optional[str] = None,
        run: Optional[str] = None,
        proc_dir: Path = Path("/proc"),
        shm_path: Path = DEFAULT_SHM_STATS_PATH,
    ) -> Dict[str, Any]:
        """Collects a 100% read-only snapshot of active batch, deviations, E2E plan, ETL telemetry & weighted ETA."""
        proc_map = self.scan_proc_tree(proc_dir)
        run_only = bool(run and str(run).strip()) and not bool(lot and str(lot).strip())
        if run_only:
            batch_info: Dict[str, Any] = {
                "found": False,
                "worker_pid": None,
                "worker_alive": False,
                "queued_count": 0,
                "hist_medians_by_om": {},
                "launch_command": "",
            }
            e2e_plan: Optional[Dict[str, Any]] = None
        else:
            batch_info = self.probe_batch_artifacts(self.root_dir, lot_filter=lot, proc_map=proc_map)
            step_dir = batch_info.get("step_dir") if batch_info.get("found") else None
            e2e_plan = self.parse_reproduce_e2e_plan(step_dir if isinstance(step_dir, Path) else None, proc_map)
        dev_info = self.detect_live_deviations(batch_info, proc_map, self.config)
        hist_medians = self.load_historical_stage_medians(self.root_dir, self.config)

        etl_capsule = self.discover_active_etl_capsule(
            self.root_dir, self.config, proc_map, run_override=run
        )
        etl_info: Optional[Dict[str, Any]] = None
        if etl_capsule is not None:
            tele = self.read_capsule_telemetry(etl_capsule["run_dir"], shm_path=shm_path)
            plan_info = self.read_capsule_settings_and_plan(
                etl_capsule["run_dir"], etl_capsule["dag_name"], self.config, tele["ev_rows"]
            )
            cmd_info = self.resolve_capsule_make_command(
                etl_capsule["run_dir"], etl_capsule["dag_name"], plan_info["active_stages"], self.config
            )
            etl_pid = None if (run_only and tele["terminal_status"]) else etl_capsule["etl_pid"]
            etl_pid_alive = False if (run_only and tele["terminal_status"]) else etl_capsule["etl_pid_alive"]
            etl_info = {
                "run_id": etl_capsule["run_id"],
                "run_dir": etl_capsule["run_dir"].as_posix(),
                "dag_name": etl_capsule["dag_name"],
                "etl_pid": etl_pid,
                "etl_pid_alive": etl_pid_alive,
                "is_standalone": True if run_only else etl_capsule["is_standalone"],
                "active_toi": plan_info["active_toi"],
                "profile": plan_info["profile"],
                "dataset": plan_info["dataset"],
                "overture_release": plan_info["overture_release"],
                "drop_date": cmd_info["drop_date"],
                "parent_iso_run": cmd_info["parent_iso_run"],
                "active_stages": plan_info["active_stages"],
                "stages_spec": cmd_info["stages_spec"],
                "stage_indices": cmd_info["stage_indices"],
                "make_command": cmd_info["make_command"],
                "force_rebuild": plan_info["force_rebuild"],
                "stage_status": tele["stage_status"],
                "stage_max_elapsed": tele["stage_max_elapsed"],
                "active_stage": tele["active_stage"],
                "sub_step": tele["sub_step"],
                "run_elapsed_s": tele["run_elapsed_s"],
                "stage_elapsed_s": tele["stage_elapsed_s"],
                "stage_progress_frac": tele["stage_progress_frac"],
                "wave_total": tele["wave_total"],
                "wave_r6_size": tele["wave_r6_size"],
                "iso_tiles_live": tele["iso_tiles_live"],
                "progress_done": tele["progress_done"],
                "progress_total": tele["progress_total"],
                "rate_req_s": tele["rate_req_s"],
                "hb_age_s": tele["hb_age_s"],
                "ram_etl_mb": tele["ram_etl_mb"],
                "ram_v1_mb": tele["ram_v1_mb"],
                "ram_v2_mb": tele["ram_v2_mb"],
                "ram_3c_mb": tele["ram_3c_mb"],
                "spill_mb": tele["spill_mb"],
                "duckdb_spill_mb": tele["duckdb_spill_mb"],
                "app_chunks_mb": tele["app_chunks_mb"],
                "shm_fresh": tele["shm_fresh"],
                "terminal_status": tele["terminal_status"],
            }

        progress = self.compute_progress_and_eta(
            batch_info, dev_info, e2e_plan, etl_info, self.config, hist_medians
        )
        if etl_info is not None:
            etl_info["infra_cache_mode"] = progress["infra_cache_mode"]
        batch_out = dict(batch_info)
        if isinstance(batch_out.get("batch_dir"), Path):
            batch_out["batch_dir"] = batch_out["batch_dir"].as_posix()
        if isinstance(batch_out.get("step_dir"), Path):
            batch_out["step_dir"] = batch_out["step_dir"].as_posix()

        active_dag, make_command = self.resolve_active_dag_and_command(etl_info, batch_out)
        return {
            "ts_brussels": now_brussels().strftime("%Y-%m-%d %H:%M:%S"),
            "active_dag": active_dag,
            "make_command": make_command,
            "batch": batch_out,
            "deviations": dev_info,
            "e2e_plan": e2e_plan,
            "etl": etl_info,
            "progress": progress,
        }

    def execute(
        self,
        lot: Optional[str] = None,
        run: Optional[str] = None,
        json_output: bool = False,
        compact: bool = False,
        proc_dir: Path = Path("/proc"),
        shm_path: Path = DEFAULT_SHM_STATS_PATH,
    ) -> int:
        """Collects live status and prints multi-table ASCII (default), compact text, or JSON to stdout (0 disk writes)."""
        payload = self.collect_status(lot=lot, run=run, proc_dir=proc_dir, shm_path=shm_path)
        if json_output:
            print(json.dumps(payload, indent=2, sort_keys=True, default=str))
        elif compact:
            print(self.render_compact_status(payload), end="")
        else:
            print(self.render_ascii_status(payload), end="")
        return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """[TOOL-DEVEX-09] CLI entrypoint for read-only live status reporting."""
    parser = argparse.ArgumentParser(
        description="Read-only live status probe for GEO-ETL batches, 4-DAG capsules & self-heal/auto-resume."
    )
    parser.add_argument("--lot", default=None, help="Filter by batch_id, lotN.M, N.M, or N.")
    parser.add_argument("--run", default=None, help="Inspect a specific ETL run_id or run directory.")
    parser.add_argument("--compact", action="store_true", dest="compact", help="Emit legacy 4-block compact text (<=16L, <=2KB).")
    parser.add_argument("--json", action="store_true", dest="json_output", help="Emit structured JSON payload.")
    parser.add_argument("--root-dir", default=".", help="Workspace root directory (default: current directory).")
    parser.add_argument("--proc-dir", default="/proc", help="Procfs root directory (default: /proc).")
    parser.add_argument(
        "--shm-path",
        default=DEFAULT_SHM_STATS_PATH.as_posix(),
        help="Optional Docker stats SHM JSON cache path.",
    )
    args = parser.parse_args(argv)
    tool = LiveStatusTool(root_dir=Path(args.root_dir))
    return tool.execute(
        lot=args.lot,
        run=args.run,
        json_output=bool(args.json_output),
        compact=bool(args.compact),
        proc_dir=Path(args.proc_dir),
        shm_path=Path(args.shm_path),
    )


if __name__ == "__main__":
    sys.exit(main())
