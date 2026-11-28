# core/utils/dag/overture_preflight_guard.py

from contextlib import contextmanager
import csv
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Sequence
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.execution.exec_overture_locks import (
    overture_swap_lock,
    resolve_active_overture_release,
    resolve_overture_manifest_path,
)

logger = logging.getLogger(__name__)
_ACCEPTED_BRONZE_CODECS = ("SNAPPY", "NONE", "ZSTD")


@contextmanager
def overture_read_lock(config: Mapping[str, Any], timeout_sec: float = 0.0) -> Iterator[Path]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] [REG-DL-03] Acquires shared LOCK_SH preventing concurrent Overture release swaps."""
    with overture_swap_lock(config, exclusive=False, timeout_sec=timeout_sec) as lp:
        yield lp


def _verify_overture_manifest_and_dataset(
    config: Mapping[str, Any],
    resolved_release: str,
    dataset: str,
    active_schemas: Sequence[str],
    raw_release_setting: str,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-DL-03] Verifies overture_v1 manifest, active symlink, dataset manifest & O(1) Bronze Parquets."""
    base_dir = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
    dataset_dir = base_dir / resolved_release / dataset
    manifest_path = resolve_overture_manifest_path(config)
    if not dataset_dir.is_dir():
        logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Missing Overture dataset directory at {dataset_dir.as_posix()}.")
        raise FileNotFoundError(
            f"[GLOBAL-ARC-14] [REG-DL-03] Missing Overture dataset directory at {dataset_dir.as_posix()}; "
            f'run \'make overture-activate stages="0-20" release={resolved_release} dataset={dataset} && make overture\'.'
        )

    is_active_setting = raw_release_setting.strip().lower() == "active"
    if is_active_setting and not manifest_path.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Missing overture_manifest.json at {manifest_path.as_posix()}.")
        raise FileNotFoundError(
            f"[GLOBAL-ARC-14] [REG-DL-03] Missing overture_manifest.json at {manifest_path.as_posix()} for overture_release='active'."
        )

    manifest_verified = False
    files_meta: Dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in Overture manifest {manifest_path.as_posix()}: {exc}")
            raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in Overture manifest {manifest_path.as_posix()}: {exc}") from exc
        if not isinstance(manifest, dict) or manifest.get("schema_version") not in ("overture_v1", "overture_v2") or not str(manifest.get("active_release", "")).strip():
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Malformed or unsupported overture_v1 manifest at {manifest_path.as_posix()}.")
            raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Malformed or unsupported overture_v1 manifest at {manifest_path.as_posix()}.")
        manifest_verified = True
        active_rel = str(manifest["active_release"]).strip()
        if is_active_setting or active_rel == resolved_release:
            active_link = base_dir / "active"
            if not active_link.is_symlink() or not active_link.is_dir() or Path(os.readlink(active_link)).name != resolved_release:
                logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Active Overture symlink desynchronized at {active_link.as_posix()} (expected -> {resolved_release}).")
                raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Active Overture symlink desynchronized at {active_link.as_posix()} (expected -> {resolved_release}).")
            ds_map = manifest.get("datasets")
            if isinstance(ds_map, dict) and isinstance(ds_map.get(dataset), dict):
                ds_entry = ds_map[dataset]
                if ds_entry.get("contract_compatible") is not True or str(ds_entry.get("diff_severity", "INFO")).upper() == "BREAKING":
                    logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Overture manifest blocks dataset '{dataset}'.")
                    raise ValueError(
                        f"[GLOBAL-ARC-14] [REG-DL-03] Overture manifest blocks dataset '{dataset}' "
                        f"(contract_compatible={ds_entry.get('contract_compatible')}, diff_severity={ds_entry.get('diff_severity')})."
                    )
                if isinstance(ds_entry.get("files"), dict):
                    files_meta.update(ds_entry["files"])

    ds_manifest_path = dataset_dir / "dataset_manifest.json"
    if ds_manifest_path.is_file():
        try:
            ds_doc = json.loads(ds_manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in dataset manifest {ds_manifest_path.as_posix()}: {exc}")
            raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in dataset manifest {ds_manifest_path.as_posix()}: {exc}") from exc
        if not isinstance(ds_doc, dict):
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Malformed dataset manifest at {ds_manifest_path.as_posix()}.")
            raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Malformed dataset manifest at {ds_manifest_path.as_posix()}.")
        if ds_doc.get("contract_compatible") is False or str(ds_doc.get("diff_severity", "INFO")).upper() == "BREAKING":
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Dataset manifest {ds_manifest_path.as_posix()} blocks '{resolved_release}/{dataset}'.")
            raise ValueError(
                f"[GLOBAL-ARC-14] [REG-DL-03] Dataset manifest {ds_manifest_path.as_posix()} blocks '{resolved_release}/{dataset}' "
                f"(contract_compatible={ds_doc.get('contract_compatible')}, diff_severity={ds_doc.get('diff_severity')})."
            )
        if isinstance(ds_doc.get("files"), dict):
            files_meta.update(ds_doc["files"])

    for schema in active_schemas:
        pq_path = dataset_dir / f"raw_{schema}_{dataset}.parquet"
        if not pq_path.is_file():
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Missing active Overture Parquet at {pq_path.as_posix()}.")
            raise FileNotFoundError(
                f"[GLOBAL-ARC-14] [REG-DL-03] Missing active Overture Parquet at {pq_path.as_posix()} "
                f"for schema '{schema}' (release={resolved_release}, dataset={dataset})."
            )
        size_bytes = int(pq_path.stat().st_size)
        if size_bytes <= 0:
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Empty (0-byte) Overture Parquet at {pq_path.as_posix()}.")
            raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Empty (0-byte) Overture Parquet at {pq_path.as_posix()}.")
        try:
            meta = pq.read_metadata(pq_path.as_posix())
        except (OSError, pa.ArrowException, ValueError) as exc:
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Corrupted Overture Parquet at {pq_path.as_posix()}: {exc}")
            raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Corrupted Overture Parquet at {pq_path.as_posix()}: {exc}") from exc
        num_rg, num_cols = int(meta.num_row_groups), int(meta.num_columns)
        codec = "NONE" if num_rg == 0 or num_cols == 0 else str(meta.row_group(0).column(0).compression).upper()
        codec = "NONE" if codec == "UNCOMPRESSED" else codec
        if codec not in _ACCEPTED_BRONZE_CODECS:
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Unsupported Overture Bronze Parquet codec '{codec}' at {pq_path.as_posix()}.")
            raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Unsupported Overture Bronze Parquet codec '{codec}' at {pq_path.as_posix()}.")
        f_entry = files_meta.get(pq_path.name) or files_meta.get(schema)
        if isinstance(f_entry, dict):
            if "size_bytes" in f_entry and int(f_entry["size_bytes"]) != size_bytes:
                logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Size mismatch on {pq_path.name}: disk={size_bytes} != manifest={f_entry['size_bytes']}.")
                raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Size mismatch on {pq_path.name}: disk={size_bytes} != manifest={f_entry['size_bytes']}.")
            if "rows" in f_entry and int(f_entry["rows"]) != int(meta.num_rows):
                logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Row count mismatch on {pq_path.name}: disk={meta.num_rows} != manifest={f_entry['rows']}.")
                raise ValueError(f"[GLOBAL-ARC-14] [REG-DL-03] Row count mismatch on {pq_path.name}: disk={meta.num_rows} != manifest={f_entry['rows']}.")

    return {
        "checked": True,
        "release": resolved_release,
        "dataset": dataset,
        "schemas_checked": list(active_schemas),
        "manifest_verified": manifest_verified,
    }


def verify_overture_preflight(config: Mapping[str, Any], active_stages: Sequence[str]) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] [REG-DL-03] Orchestrates the Fail-Fast OVERTURE -> ISO pre-flight contract controls."""
    if "ingest_overture_transit" not in set(active_stages) or not bool(config["ingest_overture_transit.enabled"]):
        return {"checked": False, "release": None, "dataset": None, "schemas_checked": []}

    raw_rel = str(config["ingest_overture_transit.overture_release"]).strip().strip('"').strip("'")
    resolved_release = resolve_active_overture_release(config)
    dataset = str(config["ingest_overture_transit.overture_source_dataset"]).strip().strip('"').strip("'")
    cfg_csv_path = Path(str(config["ingest_overture_transit.ingest_overture_transit_cfg_csv"]).strip().strip('"').strip("'"))
    if not cfg_csv_path.is_file():
        logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Missing Stage 00 schemas CSV at {cfg_csv_path.as_posix()}.")
        raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-DL-03] Missing Stage 00 schemas CSV at {cfg_csv_path.as_posix()}.")

    active_schemas: List[str] = []
    with cfg_csv_path.open("r", encoding="utf-8") as fh:
        data_lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
    for row in csv.DictReader(data_lines):
        sk = str(row["schema_key"]).strip()
        if str(row["source_kind"]).strip().upper() != "OVERTURE_RAW" or str(row["enabled"]).strip().lower() != "true":
            continue
        stage_k, global_k = f"ingest_overture_transit.{sk}", f"global.{sk}"
        if bool(config[stage_k]) if stage_k in config else (bool(config[global_k]) if global_k in config else False):
            active_schemas.append(sk)

    summary = _verify_overture_manifest_and_dataset(config, resolved_release, dataset, active_schemas, raw_rel)
    logger.info(
        f"[GLOBAL-ARC-14] [REG-DL-03] OVERTURE->ISO pre-flight verified "
        f"(release={resolved_release}, dataset={dataset}, schemas={len(active_schemas)}, manifest={summary['manifest_verified']})."
    )
    return summary
