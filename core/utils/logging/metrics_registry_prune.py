# core/utils/logging/metrics_registry_prune.py

import fcntl
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set
import pyarrow as pa
import pyarrow.parquet as pq

from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.utils.logging.crescendo_matrix_store import (
    reconcile_crescendo_matrix_from_runs,
    upsert_crescendo_matrix_atomic,
)
from core.utils.logging.metrics_registry_sink import (
    _RUN_METRICS_SCHEMA,
    _SPILL_RUN_COLS,
    _SPILL_STAGE_COLS,
    _STAGE_METRICS_SCHEMA,
    _TRACEABILITY_COLS,
)

logger = logging.getLogger(__name__)


def _collect_live_disk_run_ids(runs_dir: Path, config: Optional[Mapping[str, Any]] = None) -> Set[str]:
    """[GLOBAL-ARC-46] [GLOBAL-ARC-52] Collects surviving multi-DAG run IDs on disk (excluding _archive/)."""
    from config.settings import CONFIG
    from core.utils.dag.dag_run_paths import iter_dag_run_dirs

    dag_cfg: Mapping[str, Any] = config if (config is not None and "dags.registry" in config) else CONFIG
    return {p.name for p in iter_dag_run_dirs(dag_cfg, runs_base_dir=Path(runs_dir))}


def prune_metrics_registry_to_disk_runs(
    metrics_dir: Path,
    runs_dir: Path,
    config: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-46] [GLOBAL-ARC-50] [TOOL-DEVEX-03] Prunes data/metrics/ Parquets to surviving disk runs."""
    from config.settings import CONFIG

    out_dir, r_dir = Path(metrics_dir), Path(runs_dir)
    dag_cfg: Mapping[str, Any] = config if (config is not None and "dags.registry" in config) else CONFIG
    live_ids = _collect_live_disk_run_ids(r_dir, config=dag_cfg)
    run_path = out_dir / "run_metrics.parquet"
    stage_path = out_dir / "stage_metrics.parquet"
    cresc_path = out_dir / "crescendo_matrix.parquet"

    if dry_run:
        existing_runs: List[Dict[str, Any]] = pq.read_table(run_path).to_pylist() if run_path.is_file() else []
        existing_stages: List[Dict[str, Any]] = pq.read_table(stage_path).to_pylist() if stage_path.is_file() else []
        kept_runs_n = sum(1 for r in existing_runs if str(r["run_id"]) in live_ids)
        kept_stages_n = sum(1 for r in existing_stages if str(r["run_id"]) in live_ids)
        return {
            "mode": "dry_run",
            "metrics_dir": out_dir.as_posix(),
            "live_disk_runs": len(live_ids),
            "before_runs": len(existing_runs),
            "kept_runs": kept_runs_n,
            "pruned_runs": len(existing_runs) - kept_runs_n,
            "before_stages": len(existing_stages),
            "kept_stages": kept_stages_n,
            "pruned_stages": len(existing_stages) - kept_stages_n,
            "crescendo_reconciled": False,
            "crescendo_done": 0,
        }

    if not any(p.is_file() for p in (run_path, stage_path, cresc_path)):
        return {
            "mode": "apply",
            "metrics_dir": out_dir.as_posix(),
            "live_disk_runs": len(live_ids),
            "before_runs": 0,
            "kept_runs": 0,
            "pruned_runs": 0,
            "before_stages": 0,
            "kept_stages": 0,
            "pruned_stages": 0,
            "crescendo_reconciled": False,
            "crescendo_done": 0,
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_run = out_dir / f".run_metrics.parquet.tmp.{os.getpid()}"
    tmp_stage = out_dir / f".stage_metrics.parquet.tmp.{os.getpid()}"
    before_runs, kept_runs_n, before_stages, kept_stages_n = 0, 0, 0, 0

    with open(out_dir / ".metrics.lock", "a+", encoding="utf-8") as lock_f:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
        try:
            existing_runs = pq.read_table(run_path).to_pylist() if run_path.is_file() else []
            existing_stages = pq.read_table(stage_path).to_pylist() if stage_path.is_file() else []
            kept_runs = sorted(
                [dict(r) for r in existing_runs if str(r["run_id"]) in live_ids],
                key=lambda r: (str(r["ts_utc"]), str(r["run_id"])),
            )
            kept_stages = sorted(
                [dict(r) for r in existing_stages if str(r["run_id"]) in live_ids],
                key=lambda r: (str(r["run_id"]), str(r["stage_id"])),
            )
            for rows_grp, spill_cols in ((kept_runs, _SPILL_RUN_COLS), (kept_stages, _SPILL_STAGE_COLS)):
                for rec in rows_grp:
                    for col in _TRACEABILITY_COLS:
                        if col not in rec or rec[col] is None:
                            rec[col] = ""
                    for col in spill_cols:
                        if col not in rec or rec[col] is None:
                            rec[col] = 0.0
            pq.write_table(pa.Table.from_pylist(kept_runs, schema=_RUN_METRICS_SCHEMA), tmp_run, compression="zstd", row_group_size=100000)
            pq.write_table(pa.Table.from_pylist(kept_stages, schema=_STAGE_METRICS_SCHEMA), tmp_stage, compression="zstd", row_group_size=100000)
            val_conn = get_duckdb_connection({"engine.mode": "memory"}, context_id="metrics_registry_prune_validate")
            try:
                ParquetContractValidator.validate_file(val_conn, tmp_run, ParquetContractValidator.get_run_metrics_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")
                ParquetContractValidator.validate_file(val_conn, tmp_stage, ParquetContractValidator.get_stage_metrics_contract(), require_misc=False, rule_tag="[GLOBAL-ARC-46]")
            finally:
                val_conn.close()
            os.replace(tmp_run, run_path)
            os.replace(tmp_stage, stage_path)
            before_runs, kept_runs_n = len(existing_runs), len(kept_runs)
            before_stages, kept_stages_n = len(existing_stages), len(kept_stages)
        except Exception as exc:
            tmp_run.unlink(missing_ok=True)
            tmp_stage.unlink(missing_ok=True)
            logger.error("[GLOBAL-ARC-46] [GLOBAL-ARC-27] Failed pruning metrics registry %s: %s", out_dir.as_posix(), exc)
            raise RuntimeError(f"[GLOBAL-ARC-46] [GLOBAL-ARC-27] Failed pruning metrics registry {out_dir}: {exc}") from exc
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

    # Reconcile Crescendo matrix outside .metrics.lock to avoid intra-process flock deadlock
    cells = reconcile_crescendo_matrix_from_runs(out_dir, r_dir, existing_cells=[], config=dag_cfg)
    upsert_crescendo_matrix_atomic(out_dir, cells)
    cresc_done = sum(1 for c in cells if str(c["status"]).strip().upper() == "DONE")
    return {
        "mode": "apply",
        "metrics_dir": out_dir.as_posix(),
        "live_disk_runs": len(live_ids),
        "before_runs": before_runs,
        "kept_runs": kept_runs_n,
        "pruned_runs": before_runs - kept_runs_n,
        "before_stages": before_stages,
        "kept_stages": kept_stages_n,
        "pruned_stages": before_stages - kept_stages_n,
        "crescendo_reconciled": True,
        "crescendo_done": cresc_done,
    }
