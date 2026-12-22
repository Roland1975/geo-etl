# tools/mixins/manage_pins/mixin_pin_provenance.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from core.utils.dag.pin_resolver import PIN_DAG_KEYS

logger = logging.getLogger(__name__)

OVERTURE_RELEASE_MANIFEST_FILENAME: str = "release_manifest.json"
INVALID_PROVENANCE_TOKENS: FrozenSet[str] = frozenset({"unknown", "external_raw", "n/a", "none", "null", "-"})


class PinProvenanceMixin:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Extracts and validates strict pin provenance across all 5 DAGs."""

    @staticmethod
    def is_valid_provenance_value(value: Any) -> bool:
        """[TOOL-DEVEX-14] Returns True iff value is a non-empty, non-boolean, non-placeholder provenance string."""
        if value is None or isinstance(value, bool):
            return False
        text = str(value).strip()
        return bool(text) and text.lower() not in INVALID_PROVENANCE_TOKENS

    @classmethod
    def validate_provenance_field(cls, field_name: str, value: Any, context: str = "") -> str:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Fail-Fast validation rejecting empty or placeholder provenance tokens."""
        if not cls.is_valid_provenance_value(value):
            ctx = f" ({context})" if context else ""
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid provenance field '%s'%s: %r.", field_name, ctx, value)
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid provenance field '{field_name}'{ctx}: {value!r} (unknown/empty/placeholder forbidden).")
        return str(value).strip()

    @classmethod
    def extract_target_manifest_provenance(
        cls, dag: str, resolved_target: Path, data_dir: Path,
    ) -> Tuple[str, Optional[str], Optional[str]]:
        """[TOOL-DEVEX-14] Reads on-disk provenance (source_run_id, build_id, git_commit) for all 5 DAGs."""
        clean_dag = str(dag).strip().lower()
        if clean_dag not in PIN_DAG_KEYS:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {dag!r} (expected one of {list(PIN_DAG_KEYS)}).")
        source_run_id = resolved_target.stem if (resolved_target.is_file() and resolved_target.suffix == ".json") else resolved_target.name
        manifest_path: Optional[Path] = None
        run_id_key: Optional[str] = None

        if clean_dag in ("overture_raw", "overture"):
            lin_m = resolved_target / "lineage_manifest.json"
            rel_m = resolved_target / OVERTURE_RELEASE_MANIFEST_FILENAME
            reg_p = resolved_target.parent / "manifests" / "releases" / f"{resolved_target.name}.json"
            reg_fb = data_dir / "in" / "overture" / "manifests" / "releases" / f"{resolved_target.name}.json"
            if clean_dag == "overture" and lin_m.is_file():
                manifest_path, run_id_key = lin_m, "run_id"
            elif rel_m.is_file():
                manifest_path = rel_m
            elif reg_p.is_file():
                manifest_path = reg_p
            elif reg_fb.is_file():
                manifest_path = reg_fb
            elif resolved_target.is_dir():
                b_vals: List[str] = []
                g_vals: List[str] = []
                for mp in sorted(resolved_target.glob("*/dataset_manifest.json")):
                    try:
                        doc = json.loads(mp.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as exc:
                        logger.warning("WARN [TOOL-DEVEX-14] Unreadable dataset_manifest '%s': %s", mp.as_posix(), exc)
                        b_vals.append(""); g_vals.append(""); continue
                    raw_b = doc["build_id"] if (isinstance(doc, dict) and "build_id" in doc) else None
                    raw_g = doc["git_commit"] if (isinstance(doc, dict) and "git_commit" in doc) else None
                    b_vals.append(str(raw_b).strip() if cls.is_valid_provenance_value(raw_b) else "")
                    g_vals.append(str(raw_g).strip() if cls.is_valid_provenance_value(raw_g) else "")
                return (
                    source_run_id,
                    b_vals[0] if (b_vals and all(b_vals) and len(set(b_vals)) == 1) else None,
                    g_vals[0] if (g_vals and all(g_vals) and len(set(g_vals)) == 1) else None,
                )
        elif clean_dag == "infra":
            if resolved_target.is_file() and resolved_target.suffix == ".json":
                manifest_path, run_id_key = resolved_target, "producer_run_id"
            elif resolved_target.is_dir() and (resolved_target / "lineage_manifest.json").is_file():
                manifest_path, run_id_key = resolved_target / "lineage_manifest.json", "run_id"
        elif resolved_target.is_dir() and (resolved_target / "lineage_manifest.json").is_file():
            manifest_path, run_id_key = resolved_target / "lineage_manifest.json", "run_id"

        if manifest_path is None:
            return source_run_id, None, None
        try:
            doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("WARN [TOOL-DEVEX-14] Unreadable provenance manifest '%s': %s", manifest_path.as_posix(), exc)
            return source_run_id, None, None
        if not isinstance(doc, dict):
            return source_run_id, None, None
        if run_id_key is not None and run_id_key in doc:
            raw_run = doc[run_id_key]
            if raw_run is not None and not isinstance(raw_run, bool) and str(raw_run).strip():
                source_run_id = str(raw_run).strip()
        raw_bid = doc["build_id"] if "build_id" in doc else None
        raw_git = doc["git_commit"] if "git_commit" in doc else None
        eff_bid = None if (raw_bid is None or isinstance(raw_bid, bool)) else str(raw_bid).strip()
        eff_git = None if (raw_git is None or isinstance(raw_git, bool)) else str(raw_git).strip()
        return source_run_id, eff_bid, eff_git

    @classmethod
    def resolve_pointer_entry(
        cls, dag: str, resolved_target: Path, data_dir: Path, context: str = "",
        build_id: Optional[str] = None, git_commit: Optional[str] = None,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Builds and Fail-Fast validates a release_pin_v1 pointer entry before disk writes."""
        clean_dag = str(dag).strip().lower()
        raw_src, manifest_bid, manifest_git = cls.extract_target_manifest_provenance(clean_dag, resolved_target, data_dir)
        ctx = context or f"{clean_dag} -> {resolved_target.name}"
        entry: Dict[str, Any] = {
            "symlink": clean_dag,
            "target_rel": resolved_target.resolve().relative_to(Path(data_dir).resolve()).as_posix(),
            "source_run_id": cls.validate_provenance_field("source_run_id", raw_src, context=ctx),
            "build_id": cls.validate_provenance_field("build_id", build_id if build_id is not None else manifest_bid, context=ctx),
            "git_commit": cls.validate_provenance_field("git_commit", git_commit if git_commit is not None else manifest_git, context=ctx),
        }
        if clean_dag == "infra" and resolved_target.is_file() and resolved_target.suffix == ".json":
            rev_id = resolved_target.stem
            try:
                idoc = json.loads(resolved_target.read_text(encoding="utf-8"))
                if isinstance(idoc, dict) and str(idoc.get("revision_id") or "").strip():
                    rev_id = str(idoc["revision_id"]).strip()
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable infra revision_id '%s': %s", resolved_target.as_posix(), exc)
            entry["revision_id"] = rev_id
        return entry
