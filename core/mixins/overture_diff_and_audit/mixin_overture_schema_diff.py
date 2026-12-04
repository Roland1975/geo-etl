# core/mixins/overture_diff_and_audit/mixin_overture_schema_diff.py

import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.utils_execution import resolve_overture_manifest_path

logger = logging.getLogger(__name__)


class OvertureSchemaDiffMixin:
    """[REG-DL-03] & [GLOBAL-ARC-31] Recursive O(1) Arrow schema diff, baseline resolution and manifest loader mixin."""

    @staticmethod
    def flatten_arrow_schema_paths(arrow_schema: pa.Schema) -> Dict[str, str]:
        """[REG-DL-03] Iteratively flattens root, STRUCT, MAP and LIST Arrow schema paths into {dot_path: type_str}."""
        flat: Dict[str, str] = {}
        stack: List[Tuple[str, pa.DataType]] = [
            (arrow_schema.field(i).name, arrow_schema.field(i).type)
            for i in range(len(arrow_schema) - 1, -1, -1)
        ]
        while stack:
            path, dtype = stack.pop()
            flat[path] = str(dtype)
            if pa.types.is_struct(dtype):
                for idx in range(dtype.num_fields - 1, -1, -1):
                    child = dtype.field(idx)
                    stack.append((f"{path}.{child.name}", child.type))
            elif pa.types.is_map(dtype):
                stack.append((f"{path}.<value>", dtype.item_type))
                stack.append((f"{path}.<key>", dtype.key_type))
            elif (
                pa.types.is_list(dtype)
                or pa.types.is_large_list(dtype)
                or pa.types.is_fixed_size_list(dtype)
            ):
                stack.append((f"{path}[]", dtype.value_type))
        return dict(sorted(flat.items()))

    @staticmethod
    def compare_parquet_schemas(
        baseline_path: Optional[Path],
        candidate_path: Optional[Path],
        tier: str,
    ) -> Dict[str, Any]:
        """[REG-DL-03] O(1) Arrow schema diff across root and nested STRUCT/MAP/LIST fields without loading RAM."""
        base_exists = baseline_path is not None and baseline_path.is_file()
        cand_exists = candidate_path is not None and candidate_path.is_file()
        base_hash: Optional[str] = None
        cand_hash: Optional[str] = None
        base_flat: Dict[str, str] = {}
        cand_flat: Dict[str, str] = {}
        error_msg: Optional[str] = None

        if base_exists and baseline_path is not None:
            try:
                base_schema = pq.read_schema(baseline_path)
                base_fields = [[f.name, str(f.type), bool(f.nullable)] for f in base_schema]
                base_hash = hashlib.sha256(
                    json.dumps(base_fields, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                base_flat = OvertureSchemaDiffMixin.flatten_arrow_schema_paths(base_schema)
            except (OSError, ValueError, pa.ArrowException) as exc:
                error_msg = f"Corrupted baseline Parquet {baseline_path.name}: {exc}"

        if cand_exists and candidate_path is not None:
            try:
                cand_schema = pq.read_schema(candidate_path)
                cand_fields = [[f.name, str(f.type), bool(f.nullable)] for f in cand_schema]
                cand_hash = hashlib.sha256(
                    json.dumps(cand_fields, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                cand_flat = OvertureSchemaDiffMixin.flatten_arrow_schema_paths(cand_schema)
            except (OSError, ValueError, pa.ArrowException) as exc:
                cand_err = f"Corrupted candidate Parquet {candidate_path.name}: {exc}"
                error_msg = cand_err if error_msg is None else f"{error_msg}; {cand_err}"

        added_cols: List[str] = []
        removed_cols: List[str] = []
        type_changed: List[Dict[str, str]] = []
        schema_changed = False
        if base_exists and cand_exists and error_msg is None:
            added_cols = sorted(k for k in cand_flat if k not in base_flat)
            removed_cols = sorted(k for k in base_flat if k not in cand_flat)
            type_changed = [
                {
                    "column": k,
                    "baseline_type": base_flat[k],
                    "candidate_type": cand_flat[k],
                }
                for k in sorted(base_flat.keys() & cand_flat.keys())
                if base_flat[k] != cand_flat[k]
            ]
            schema_changed = bool(added_cols or removed_cols or type_changed or base_hash != cand_hash)

        return {
            "tier": tier,
            "baseline_exists": base_exists,
            "candidate_exists": cand_exists,
            "baseline_schema_hash": base_hash,
            "candidate_schema_hash": cand_hash,
            "added_columns": added_cols,
            "removed_columns": removed_cols,
            "type_changed_columns": type_changed,
            "schema_changed": schema_changed,
            "baseline_flattened_cols": base_flat,
            "candidate_flattened_cols": cand_flat,
            "error": error_msg,
        }

    @staticmethod
    def resolve_baseline_release(
        config: Dict[str, Any],
        candidate_release: str,
        candidate_dataset: str,
    ) -> Tuple[Optional[str], str]:
        """[REG-DL-03] [GLOBAL-ARC-27] Resolves baseline release or switches automatically to BOOTSTRAP mode."""
        base_dir = Path(str(config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        override = str(config["overture_diff_and_audit.baseline_release_override"]).strip().strip('"').strip("'")
        baseline_release: Optional[str] = None
        if override:
            baseline_release = override
        else:
            manifest_path = resolve_overture_manifest_path(config)
            if not manifest_path.is_file():
                return None, "BOOTSTRAP"
            try:
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Invalid JSON in Overture manifest {manifest_path}: {exc}")
                raise ValueError(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Invalid JSON in Overture manifest {manifest_path}: {exc}"
                ) from exc
            if not isinstance(payload, dict) or "active_release" not in payload or not str(payload["active_release"]).strip():
                logger.error(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Missing or empty 'active_release' in Overture manifest {manifest_path}."
                )
                raise ValueError(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Missing or empty 'active_release' in Overture manifest {manifest_path}."
                )
            baseline_release = str(payload["active_release"]).strip()

        base_ds_dir = base_dir / baseline_release / candidate_dataset
        if not base_ds_dir.is_dir() or not any(base_ds_dir.glob("raw_*.parquet")):
            logger.info(
                f"[REG-DL-03] Baseline directory missing or empty for {baseline_release}/{candidate_dataset} "
                f"(candidate={candidate_release}); switching to BOOTSTRAP mode."
            )
            return None, "BOOTSTRAP"
        return baseline_release, "COMPARE"

    @staticmethod
    def load_dataset_manifest_safe(dataset_dir: Path) -> Dict[str, Any]:
        """[REG-DL-03] [GLOBAL-ARC-27] Reads dataset_manifest.json safely, raising tagged RuntimeError on corruption."""
        manifest_path = dataset_dir / "dataset_manifest.json"
        if not manifest_path.is_file():
            return {}
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Expected JSON object in {manifest_path}")
                raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-27] Expected JSON object in {manifest_path}")
            return payload
        except (OSError, ValueError) as exc:
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed reading {manifest_path}: {exc}")
            raise RuntimeError(
                f"[REG-DL-03] [GLOBAL-ARC-27] Failed reading {manifest_path}: {exc}"
            ) from exc
