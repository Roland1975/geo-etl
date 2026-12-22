# core/utils/dag/overture_preflight_guard.py

from contextlib import contextmanager
import csv
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.dag.dag_overture_derived import resolve_overture_derived_root
from core.utils.dag.overture_v3_guard import verify_overture_v3_preflight_artifacts
from core.utils.execution.exec_overture_locks import (
    overture_swap_lock,
    resolve_active_overture_release,
    resolve_overture_manifest_path,
)

logger = logging.getLogger(__name__)
_ACCEPTED_BRONZE_CODECS = ("SNAPPY", "NONE", "ZSTD")
_VALID_PREFLIGHT_SCHEMAS = ("overture_v2", "overture_v3")
_REQ_DIV_KEYS = ("L1_country", "L2_region", "L3_admin", "L4_locality", "L5_neighborhood", "division_h3_res9_bridge", "country_envelopes")
_REQ_PROF_KEYS = ("address_profile_by_cell", "address_unmatched_residuals", "building_3d_calibration", "poi_brand_chains", "places_quality_calibration")
_DERIVED_SPECS = (
    ("derived_divisions", "divisions", "divisions_manifest.json", _REQ_DIV_KEYS),
    ("derived_profiles", "profiles", "profiles_manifest.json", _REQ_PROF_KEYS),
)


@contextmanager
def overture_read_lock(config: Mapping[str, Any], timeout_sec: float = 0.0) -> Iterator[Path]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] [REG-DL-03] Acquires shared LOCK_SH preventing concurrent Overture release swaps."""
    with overture_swap_lock(config, exclusive=False, timeout_sec=timeout_sec) as lp:
        yield lp


def _verify_overture_derived_artifacts(
    dataset_dir: Path,
    ds_entry: Optional[Mapping[str, Any]],
    ds_doc: Mapping[str, Any],
    derived_root: Optional[Path] = None,
) -> Dict[str, int]:
    """[GLOBAL-ARC-14] [REG-DL-03] Verifies overture_v2/v3 derived/divisions (7) & derived/profiles (5) manifests & SHA-256."""
    has_capsule = isinstance(ds_entry, Mapping) and bool(str(ds_entry.get("derived_run_id") or "").strip())
    eff_root = derived_root if derived_root is not None else (dataset_dir / "derived")
    counts: Dict[str, int] = {}
    for sec_k, sub_d, m_fn, req_keys in _DERIVED_SPECS:
        ent_sec = ds_entry.get(sec_k) if ds_entry is not None else None
        ds_sec = ds_doc.get(sec_k)
        if has_capsule:
            if not isinstance(ent_sec, dict):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing '{sec_k}' section in capsule overture_manifest.json for '{dataset_dir.name}'."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            expected_m_sha = str(ent_sec.get("manifest_sha256") or "").strip()
        else:
            if not isinstance(ds_sec, dict) or (ds_entry is not None and not isinstance(ent_sec, dict)):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing '{sec_k}' section in overture_v2 manifest for '{dataset_dir.name}'."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            expected_m_sha = str((ent_sec.get("manifest_sha256") if isinstance(ent_sec, dict) else None) or ds_sec.get("manifest_sha256") or "").strip()
        m_path = eff_root / sub_d / m_fn
        if not m_path.is_file():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing derived manifest at {m_path.as_posix()}."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
        if expected_m_sha:
            with m_path.open("rb") as fh:
                actual_m_sha = hashlib.file_digest(fh, "sha256").hexdigest()
            if actual_m_sha != expected_m_sha:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] SHA-256 mismatch on {m_path.name}: disk={actual_m_sha} != manifest={expected_m_sha}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        try:
            m_doc = json.loads(m_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in derived manifest {m_path.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
        artifacts = m_doc.get("artifacts") if isinstance(m_doc, dict) else None
        if not isinstance(artifacts, dict):
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Malformed derived manifest (missing 'artifacts' dict) at {m_path.as_posix()}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        missing = [k for k in req_keys if not isinstance(artifacts.get(k), dict)]
        if missing:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Incomplete derived manifest {m_path.name}: missing keys {missing}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        for k in req_keys:
            art = artifacts[k]
            fname = str(art.get("filename") or "").strip()
            pq_path = eff_root / sub_d / fname if fname else eff_root / sub_d / f"{k}.parquet"
            if not fname or not pq_path.is_file():
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing derived Parquet artifact '{k}' at {pq_path.as_posix()}."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
            size_bytes = int(pq_path.stat().st_size)
            if size_bytes <= 0:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Empty (0-byte) derived Parquet at {pq_path.as_posix()}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            if "size_bytes" in art and int(art["size_bytes"]) != size_bytes:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Size mismatch on {pq_path.name}: disk={size_bytes} != manifest={art['size_bytes']}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            try:
                meta = pq.read_metadata(pq_path.as_posix())
            except (OSError, pa.ArrowException, ValueError) as exc:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Corrupted derived Parquet at {pq_path.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
            num_rg, num_cols = int(meta.num_row_groups), int(meta.num_columns)
            codec = "NONE" if num_rg == 0 or num_cols == 0 else str(meta.row_group(0).column(0).compression).upper()
            codec = "NONE" if codec == "UNCOMPRESSED" else codec
            if codec not in _ACCEPTED_BRONZE_CODECS:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Unsupported derived Parquet codec '{codec}' at {pq_path.as_posix()}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            if "row_count" in art and int(art["row_count"]) != int(meta.num_rows):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Row count mismatch on {pq_path.name}: disk={meta.num_rows} != manifest={art['row_count']}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            exp_sha = str(art.get("sha256") or "").strip()
            if exp_sha:
                with pq_path.open("rb") as fh:
                    act_sha = hashlib.file_digest(fh, "sha256").hexdigest()
                if act_sha != exp_sha:
                    tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] SHA-256 mismatch on {pq_path.name}: disk={act_sha} != manifest={exp_sha}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        counts[sec_k] = len(req_keys)
    return counts


def _verify_overture_manifest_and_dataset(
    config: Mapping[str, Any],
    resolved_release: str,
    dataset: str,
    active_schemas: Sequence[str],
    raw_release_setting: str,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-DL-03] Verifies strict overture_v2/v3 manifest, symlink, dataset manifest, derived & Bronze Parquets."""
    base_dir = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
    dataset_dir = base_dir / resolved_release / dataset
    manifest_path = resolve_overture_manifest_path(config)
    if not dataset_dir.is_dir():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing Overture dataset directory at {dataset_dir.as_posix()}; run 'make overture-activate stages=\"0-60\" release={resolved_release} dataset={dataset} && make overture'."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    if not manifest_path.is_file():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing overture_manifest.json at {manifest_path.as_posix()} (strictly requires overture_v2)."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)

    is_active_setting = raw_release_setting.strip().lower() == "active"
    files_meta: Dict[str, Any] = {}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in Overture manifest {manifest_path.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
    if not isinstance(manifest, dict) or not str(manifest.get("active_release", "")).strip():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Malformed overture_v2 manifest at {manifest_path.as_posix()}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    if manifest.get("schema_version") not in _VALID_PREFLIGHT_SCHEMAS:
        sv = manifest.get("schema_version")
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Legacy or unsupported Overture manifest schema_version={sv!r} at {manifest_path.as_posix()} (strictly requires 'overture_v2' or 'overture_v3')."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    active_rel = str(manifest["active_release"]).strip()
    ds_entry: Optional[Mapping[str, Any]] = None
    if is_active_setting or active_rel == resolved_release:
        active_link = base_dir / "active"
        if not active_link.is_symlink() or not active_link.is_dir() or Path(os.readlink(active_link)).name != resolved_release:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Active Overture symlink desynchronized at {active_link.as_posix()} (expected -> {resolved_release})."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        ds_map = manifest.get("datasets")
        if isinstance(ds_map, dict) and isinstance(ds_map.get(dataset), dict):
            ds_entry = ds_map[dataset]
            if ds_entry.get("contract_compatible") is not True or str(ds_entry.get("diff_severity", "INFO")).upper() == "BREAKING":
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Overture manifest blocks dataset '{dataset}' (contract_compatible={ds_entry.get('contract_compatible')}, diff_severity={ds_entry.get('diff_severity')})."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            if isinstance(ds_entry.get("files"), dict):
                files_meta.update(ds_entry["files"])

    ds_manifest_path = dataset_dir / "dataset_manifest.json"
    if not ds_manifest_path.is_file():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing dataset_manifest.json at {ds_manifest_path.as_posix()}."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    try:
        ds_doc = json.loads(ds_manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in dataset manifest {ds_manifest_path.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
    has_capsule = isinstance(ds_entry, Mapping) and bool(str(ds_entry.get("derived_run_id") or "").strip())
    if has_capsule and ds_entry is not None:
        eff_schema_version = str(ds_entry.get("schema_version") or manifest.get("schema_version") or "")
        if not isinstance(ds_doc, dict) or eff_schema_version not in _VALID_PREFLIGHT_SCHEMAS:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Unsupported capsule Overture schema_version={eff_schema_version!r} for '{resolved_release}/{dataset}' (strictly requires 'overture_v2' or 'overture_v3')."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    else:
        if not isinstance(ds_doc, dict) or ds_doc.get("schema_version") not in _VALID_PREFLIGHT_SCHEMAS:
            d_sv = ds_doc.get("schema_version") if isinstance(ds_doc, dict) else None
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Legacy or unsupported dataset manifest schema_version={d_sv!r} at {ds_manifest_path.as_posix()} (strictly requires 'overture_v2' or 'overture_v3')."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        eff_schema_version = str(ds_doc["schema_version"])
    if ds_doc.get("contract_compatible") is False or str(ds_doc.get("diff_severity", "INFO")).upper() == "BREAKING":
        tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Dataset manifest {ds_manifest_path.as_posix()} blocks '{resolved_release}/{dataset}' (contract_compatible={ds_doc.get('contract_compatible')}, diff_severity={ds_doc.get('diff_severity')})."; logger.error(tagged_msg); raise ValueError(tagged_msg)
    if isinstance(ds_doc.get("files"), dict):
        files_meta.update(ds_doc["files"])

    derived_root = resolve_overture_derived_root(config, release=resolved_release, dataset=dataset, ds_entry=ds_entry)
    derived_counts = _verify_overture_derived_artifacts(dataset_dir, ds_entry, ds_doc, derived_root=derived_root)
    v3_res = verify_overture_v3_preflight_artifacts(dataset_dir, resolved_release, dataset, ds_entry, ds_doc, config=config, derived_root=derived_root)

    for schema in active_schemas:
        pq_path = dataset_dir / f"raw_{schema}_{dataset}.parquet"
        if not pq_path.is_file():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing active Overture Parquet at {pq_path.as_posix()} for schema '{schema}' (release={resolved_release}, dataset={dataset})."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
        size_bytes = int(pq_path.stat().st_size)
        if size_bytes <= 0:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Empty (0-byte) Overture Parquet at {pq_path.as_posix()}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        try:
            meta = pq.read_metadata(pq_path.as_posix())
        except (OSError, pa.ArrowException, ValueError) as exc:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Corrupted Overture Parquet at {pq_path.as_posix()}: {exc}"; logger.error(tagged_msg); raise ValueError(tagged_msg) from exc
        num_rg, num_cols = int(meta.num_row_groups), int(meta.num_columns)
        codec = "NONE" if num_rg == 0 or num_cols == 0 else str(meta.row_group(0).column(0).compression).upper()
        codec = "NONE" if codec == "UNCOMPRESSED" else codec
        if codec not in _ACCEPTED_BRONZE_CODECS:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Unsupported Overture Bronze Parquet codec '{codec}' at {pq_path.as_posix()}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
        f_entry = files_meta.get(pq_path.name) or files_meta.get(schema)
        if isinstance(f_entry, dict):
            if "size_bytes" in f_entry and int(f_entry["size_bytes"]) != size_bytes:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Size mismatch on {pq_path.name}: disk={size_bytes} != manifest={f_entry['size_bytes']}."; logger.error(tagged_msg); raise ValueError(tagged_msg)
            if "rows" in f_entry and int(f_entry["rows"]) != int(meta.num_rows):
                tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Row count mismatch on {pq_path.name}: disk={meta.num_rows} != manifest={f_entry['rows']}."; logger.error(tagged_msg); raise ValueError(tagged_msg)

    return {
        "checked": True,
        "release": resolved_release,
        "dataset": dataset,
        "schema_version": eff_schema_version,
        "derived_run_id": str(ds_entry.get("derived_run_id")).strip() if has_capsule and ds_entry is not None else None,
        "derived_root": derived_root.as_posix(),
        "schemas_checked": list(active_schemas),
        "derived_divisions_checked": derived_counts["derived_divisions"],
        "derived_profiles_checked": derived_counts["derived_profiles"] + int(v3_res["derived_profiles_v3_checked"]),
        "derived_morphology_checked": v3_res["derived_morphology_checked"],
        "derived_routing_checked": v3_res["derived_routing_checked"],
        "overture_origins_hash": v3_res["overture_origins_hash"],
        "overture_targets_hash": v3_res["overture_targets_hash"],
        "manifest_verified": True,
    }


def verify_overture_preflight(config: Mapping[str, Any], active_stages: Sequence[str]) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] [REG-DL-03] Orchestrates the Fail-Fast OVERTURE (overture_v2/v3) -> ISO pre-flight controls."""
    active_set = set(active_stages)
    triggers = ("enrich_gtfs_layer_res12", "build_daas_index_res12", "build_pyramid_poles_nms", "prep_targets_0d_point", "backprop_tt_edges_res12", "compute_tt_matrix_res12", "build_wide_feature_table_res12", "infra_build_routing_pillars", "infra_build_transit_probes")
    enabled_triggers = [s for s in triggers if s in active_set and f"{s}.enabled" in config and bool(config[f"{s}.enabled"])]
    if not enabled_triggers:
        return {"checked": False, "release": None, "dataset": None, "schemas_checked": []}

    raw_rel, resolved_release, dataset = str(config["global.overture_release"]).strip().strip('"').strip("'"), resolve_active_overture_release(config), str(config["global.overture_source_dataset"]).strip().strip('"').strip("'")
    if set(enabled_triggers).issubset({"infra_build_routing_pillars", "infra_build_transit_probes"}):
        ov_base, active_toi = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'")), str(config["global.active_toi"]).strip().strip('"').strip("'")
        if not (ov_base / resolved_release / dataset).is_dir() and (ov_base / resolved_release / active_toi).is_dir(): dataset = active_toi

    active_schemas: List[str] = []
    if "build_daas_index_res12" in enabled_triggers and "global.ingest_overture_transit_cfg_csv" in config:
        cfg_csv_path = Path(str(config["global.ingest_overture_transit_cfg_csv"]).strip().strip('"').strip("'"))
        if not cfg_csv_path.is_file():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-DL-03] Missing Overture schemas CSV at {cfg_csv_path.as_posix()}."; logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
        with cfg_csv_path.open("r", encoding="utf-8") as fh:
            data_lines = [ln for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
        for row in csv.DictReader(data_lines):
            sk = str(row["schema_key"]).strip()
            if str(row["source_kind"]).strip().upper() != "OVERTURE_RAW" or str(row["enabled"]).strip().lower() != "true": continue
            global_k = f"global.{sk}"
            if global_k in config and bool(config[global_k]): active_schemas.append(sk)

    summary = _verify_overture_manifest_and_dataset(config, resolved_release, dataset, active_schemas, raw_rel)
    logger.info(
        f"[GLOBAL-ARC-14] [REG-DL-03] OVERTURE->ISO pre-flight verified ({summary['schema_version']}, "
        f"release={resolved_release}, dataset={dataset}, raw_schemas={len(active_schemas)}, "
        f"derived_div={summary['derived_divisions_checked']}, derived_prof={summary['derived_profiles_checked']}, "
        f"derived_morph={summary['derived_morphology_checked']}, derived_rout={summary['derived_routing_checked']}, "
        f"origins_hash={summary['overture_origins_hash']}, targets_hash={summary['overture_targets_hash']})."
    )
    return summary
