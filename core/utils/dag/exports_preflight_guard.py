# core/utils/dag/exports_preflight_guard.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.config.exports_catalog_loader import validate_commercial_exports_catalog
from core.utils.dag.dag_overture_derived import resolve_overture_derived_root
from core.utils.dag.dag_run_paths import resolve_run_dir
from core.utils.dag.dag_stage_paths import get_stage_run_dir

logger = logging.getLogger(__name__)

COMMERCIAL_BASELINE_TOI = "benelux_fr_de"
VALID_RELEASE_MODES = frozenset({"COMMERCIAL", "TEST_ONLY"})
_TEST_ONLY_DATASETS = frozenset({"uccle_churchill", "brussels", "test_toi"})

_ISO_REQUIRED_TABLES: Tuple[Tuple[str, str, str], ...] = (
    ("super_magnet_index", "build_daas_index_res12", "super_magnet_index.parquet"),
    ("magnet_pyramid_scores_res12", "build_pyramid_poles_nms", "magnet_pyramid_scores_res12.parquet"),
    ("elected_nms_poles_res11", "build_pyramid_poles_nms", "elected_nms_poles_res11.parquet"),
    ("targets_0d_point_res11", "prep_targets_0d_point", "targets_0d_point_res11.parquet"),
    ("res12_tt_matrix", "compute_tt_matrix_res12", "res12_tt_matrix.parquet"),
    ("wide_feature_bool_res12", "build_wide_feature_table_res12", "wide_feature_bool_res12.parquet"),
    ("wide_feature_count_res12", "build_wide_feature_table_res12", "wide_feature_count_res12.parquet"),
)
_OVERTURE_REQUIRED_TABLES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("ov_division_lookup", ("morphology", "ov_division_lookup.parquet")),
    ("division_h3_res9_bridge", ("divisions", "division_h3_res9_bridge.parquet")),
    ("ov_origin_res12_to_res11_map", ("routing", "ov_origin_res12_to_res11_map.parquet")),
    ("ov_targets_1d_line_res11", ("routing", "ov_targets_1d_line_res11.parquet")),
    ("ov_targets_2d_single_street", ("routing", "ov_targets_2d_single_street.parquet")),
    ("ov_targets_2d_multi_street", ("routing", "ov_targets_2d_multi_street.parquet")),
)
_NON_EMPTY_CORE_TABLES = frozenset(
    {"super_magnet_index", "wide_feature_count_res12", "wide_feature_bool_res12", "res12_tt_matrix", "ov_division_lookup", "division_h3_res9_bridge"}
)


def resolve_parent_iso_run_dir(
    config: Mapping[str, Any],
    parent_ref_override: Optional[str] = None,
    root_dir: Optional[Path] = None,
) -> Path:
    """[GLOBAL-ARC-14] [REG-EXP-01] Resolves the parent ISO Time Capsule directory (run_id, path, or pin:{alias})."""
    raw_ref = ""
    if parent_ref_override is not None and str(parent_ref_override).strip():
        raw_ref = str(parent_ref_override).strip().strip('"').strip("'")
    elif "exp_build_canonical_packs.parent_iso_run" in config and str(config["exp_build_canonical_packs.parent_iso_run"]).strip():
        raw_ref = str(config["exp_build_canonical_packs.parent_iso_run"]).strip().strip('"').strip("'")
    elif "global.parent_iso_run" in config and str(config["global.parent_iso_run"]).strip():
        raw_ref = str(config["global.parent_iso_run"]).strip().strip('"').strip("'")
    if not raw_ref:
        tagged_msg = "[GLOBAL-ARC-14] [REG-EXP-01] Missing parent ISO run reference (expected 'exp_build_canonical_packs.parent_iso_run' or 'global.parent_iso_run')."
        logger.error(tagged_msg)
        raise ValueError(tagged_msg)

    resolved = resolve_run_dir(config, run_override=raw_ref, dag_name="iso", root_dir=root_dir, error_tag="[GLOBAL-ARC-14] [REG-EXP-01]")
    lineage_dag: Optional[str] = None
    lineage_path = resolved / "lineage_manifest.json"
    if lineage_path.is_file():
        try:
            doc = json.loads(lineage_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and doc.get("dag_name") is not None:
                lineage_dag = str(doc["dag_name"]).strip()
        except (OSError, ValueError):
            lineage_dag = None
    if (lineage_dag is not None and lineage_dag != "iso") or (not resolved.name.startswith("ISO_") and lineage_dag != "iso"):
        tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Resolved parent capsule '{resolved.name}' (dag_name={lineage_dag!r}) is not an ISO Time Capsule."
        logger.error(tagged_msg)
        raise ValueError(tagged_msg)
    return resolved


def load_parent_iso_lineage_and_overture(
    parent_iso_run_dir: Path,
    config: Mapping[str, Any],
    root_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-EXP-01] Loads parent ISO lineage_manifest.json and validates the linked Overture dataset dir."""
    run_path = Path(parent_iso_run_dir)
    manifest_path = run_path / "lineage_manifest.json"
    if not manifest_path.is_file():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Missing lineage_manifest.json in parent ISO capsule '{run_path.as_posix()}'."
        logger.error(tagged_msg)
        raise FileNotFoundError(tagged_msg)
    try:
        lineage = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Invalid JSON in parent lineage manifest '{manifest_path.as_posix()}': {exc}"
        logger.error(tagged_msg)
        raise ValueError(tagged_msg) from exc
    if not isinstance(lineage, dict) or lineage.get("schema_version") != "lineage_v1" or str(lineage.get("dag_name", "")).strip() != "iso":
        tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Parent lineage manifest '{manifest_path.as_posix()}' must declare schema_version='lineage_v1' and dag_name='iso'."
        logger.error(tagged_msg)
        raise ValueError(tagged_msg)

    active_toi = str(lineage.get("active_toi") or "").strip()
    overture_release = str(lineage.get("overture_release") or "").strip()
    overture_dataset = str(lineage.get("overture_dataset") or "").strip()
    if not active_toi or not overture_release or not overture_dataset:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Incomplete parent ISO lineage at '{manifest_path.as_posix()}' (active_toi={active_toi!r}, overture_release={overture_release!r}, overture_dataset={overture_dataset!r})."
        logger.error(tagged_msg)
        raise ValueError(tagged_msg)

    ov_base_raw = str(config["global.overture_base_dir"]).strip().strip('"').strip("'")
    if not ov_base_raw:
        tagged_msg = "[GLOBAL-ARC-14] [REG-EXP-01] Empty 'global.overture_base_dir' in configuration."
        logger.error(tagged_msg)
        raise ValueError(tagged_msg)
    ov_base = Path(ov_base_raw)
    if not ov_base.is_absolute() and root_dir is not None:
        ov_base = Path(root_dir) / ov_base
    ov_dataset_dir = ov_base / overture_release / overture_dataset
    if not ov_dataset_dir.is_dir():
        tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Missing linked Overture dataset directory '{ov_dataset_dir.as_posix()}' referenced by parent ISO capsule '{run_path.name}'."
        logger.error(tagged_msg)
        raise FileNotFoundError(tagged_msg)

    overture_run_id = str(lineage.get("overture_run_id") or "").strip()
    if overture_run_id:
        ov_derived_root = resolve_overture_derived_root(
            config,
            release=overture_release,
            dataset=overture_dataset,
            ds_entry={"derived_run_id": overture_run_id},
            root_dir=root_dir,
        )
    else:
        try:
            ov_derived_root = resolve_overture_derived_root(
                config,
                release=overture_release,
                dataset=overture_dataset,
                ds_entry=None if "global.overture_manifest_path" in config else {},
                root_dir=root_dir,
            )
        except FileNotFoundError:
            ov_derived_root = ov_dataset_dir / "derived"

    res6_scope = lineage.get("res6_scope")
    return {
        "parent_iso_run_id": run_path.name,
        "parent_iso_run_dir": run_path,
        "lineage": lineage,
        "active_toi": active_toi,
        "overture_release": overture_release,
        "overture_dataset": overture_dataset,
        "overture_dataset_dir": ov_dataset_dir,
        "overture_run_id": overture_run_id,
        "overture_derived_root": ov_derived_root,
        "res6_scope_count": len(res6_scope) if isinstance(res6_scope, list) else 0,
    }


def resolve_exports_source_tables(
    parent_iso_run_dir: Path,
    overture_dataset_dir: Path,
    config: Mapping[str, Any],
    overture_derived_root: Optional[Path] = None,
) -> Dict[str, Path]:
    """[GLOBAL-ARC-14] [REG-EXP-01] Resolves and O(1)-verifies all 13 upstream ISO (7) & Overture v3 (6) Parquet tables."""
    if overture_derived_root is not None:
        derived_root = Path(overture_derived_root)
    elif Path(overture_dataset_dir).name == "derived":
        derived_root = Path(overture_dataset_dir)
    else:
        ov_ds_p = Path(overture_dataset_dir)
        ds_entry: Optional[Mapping[str, Any]] = None if "global.overture_manifest_path" in config else {}
        try:
            derived_root = resolve_overture_derived_root(
                config, release=ov_ds_p.parent.name, dataset=ov_ds_p.name, ds_entry=ds_entry
            )
        except FileNotFoundError:
            derived_root = ov_ds_p / "derived"

    tables: Dict[str, Path] = {}
    for logical_key, stage_id, filename in _ISO_REQUIRED_TABLES:
        tables[logical_key] = get_stage_run_dir(config, Path(parent_iso_run_dir), stage_id, dag_name="iso") / filename
    for logical_key, rel_parts in _OVERTURE_REQUIRED_TABLES:
        tables[logical_key] = derived_root.joinpath(*rel_parts)

    for logical_key, pq_path in tables.items():
        if not pq_path.is_file():
            tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Missing required exports source table '{logical_key}' at '{pq_path.as_posix()}'."
            logger.error(tagged_msg)
            raise FileNotFoundError(tagged_msg)
        if int(pq_path.stat().st_size) <= 0:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Empty (0-byte) source Parquet '{logical_key}' at '{pq_path.as_posix()}'."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        try:
            meta = pq.read_metadata(pq_path.as_posix())
        except (OSError, pa.ArrowException, ValueError) as exc:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Corrupted source Parquet '{logical_key}' at '{pq_path.as_posix()}': {exc}"
            logger.error(tagged_msg)
            raise ValueError(tagged_msg) from exc
        if int(meta.num_columns) <= 0:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Schema-less (0-column) source Parquet '{logical_key}' at '{pq_path.as_posix()}'."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        if logical_key in _NON_EMPTY_CORE_TABLES and int(meta.num_rows) <= 0:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Core source Parquet '{logical_key}' has 0 rows at '{pq_path.as_posix()}'."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
    return tables


def verify_exports_preflight(
    config: Mapping[str, Any],
    active_stages: Sequence[str],
    root_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [GLOBAL-ARC-52] [REG-EXP-01] Orchestrates Fail-Fast ISO -> EXPORTS pre-flight and baseline commercial guard."""
    raw_mode = "COMMERCIAL"
    if "exp_build_canonical_packs.release_mode" in config and str(config["exp_build_canonical_packs.release_mode"]).strip():
        raw_mode = str(config["exp_build_canonical_packs.release_mode"]).strip().strip('"').strip("'")
    elif "global.exports_release_mode" in config and str(config["global.exports_release_mode"]).strip():
        raw_mode = str(config["global.exports_release_mode"]).strip().strip('"').strip("'")
    release_mode = raw_mode.upper()
    if release_mode not in VALID_RELEASE_MODES:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-EXP-01] Invalid exports release_mode '{release_mode}' (expected one of {sorted(VALID_RELEASE_MODES)})."
        logger.error(tagged_msg)
        raise ValueError(tagged_msg)

    if not active_stages:
        return {"checked": False, "parent_iso_run_id": None, "active_toi": None, "release_mode": release_mode, "commercial_promotion_allowed": False, "tables_checked": 0, "source_tables": {}}

    validate_commercial_exports_catalog(root_dir=Path(root_dir) if root_dir is not None else Path("."))
    parent_iso_run_dir = resolve_parent_iso_run_dir(config, root_dir=root_dir)
    ctx = load_parent_iso_lineage_and_overture(parent_iso_run_dir, config, root_dir=root_dir)
    source_tables = resolve_exports_source_tables(
        parent_iso_run_dir, ctx["overture_dataset_dir"], config, overture_derived_root=ctx["overture_derived_root"]
    )

    active_toi, overture_dataset = str(ctx["active_toi"]), str(ctx["overture_dataset"])
    if release_mode == "COMMERCIAL" and (active_toi != COMMERCIAL_BASELINE_TOI or overture_dataset in _TEST_ONLY_DATASETS):
        tagged_msg = (
            f"[GLOBAL-ARC-14] [REG-EXP-01] Commercial release strictly requires baseline TOI='{COMMERCIAL_BASELINE_TOI}' "
            f"(got active_toi='{active_toi}', overture_dataset='{overture_dataset}'). "
            "Reduced-footprint runs are strictly TEST_ONLY and forbidden from commercial portal promotion."
        )
        logger.error(tagged_msg)
        raise ValueError(tagged_msg)

    commercial_promotion_allowed = release_mode == "COMMERCIAL"
    if not commercial_promotion_allowed:
        logger.warning("[GLOBAL-ARC-14] [REG-EXP-01] EXPORTS pre-flight running in TEST_ONLY mode (parent_iso_run_id=%s, active_toi=%s, overture_dataset=%s, tables=%d) — commercial portal promotion DISABLED.", ctx["parent_iso_run_id"], active_toi, overture_dataset, len(source_tables))
    else:
        logger.info("[GLOBAL-ARC-14] [REG-EXP-01] ISO->EXPORTS pre-flight verified in COMMERCIAL mode (parent_iso_run_id=%s, active_toi=%s, overture=%s/%s, res6_scope=%d, tables=%d).", ctx["parent_iso_run_id"], active_toi, ctx["overture_release"], overture_dataset, ctx["res6_scope_count"], len(source_tables))

    return {
        "checked": True, "parent_iso_run_id": ctx["parent_iso_run_id"], "parent_iso_run_dir": parent_iso_run_dir,
        "active_toi": active_toi, "overture_release": ctx["overture_release"], "overture_dataset": overture_dataset,
        "overture_dataset_dir": ctx["overture_dataset_dir"], "overture_run_id": ctx["overture_run_id"],
        "overture_derived_root": ctx["overture_derived_root"], "res6_scope_count": ctx["res6_scope_count"],
        "release_mode": release_mode, "commercial_promotion_allowed": commercial_promotion_allowed,
        "tables_checked": len(source_tables), "source_tables": source_tables,
    }
