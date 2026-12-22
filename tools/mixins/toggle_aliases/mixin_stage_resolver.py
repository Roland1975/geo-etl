# tools/mixins/toggle_aliases/mixin_stage_resolver.py

from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from config.settings import CONFIG
from core.utils.utils_dag_routing import (
    OVERTURE_STAGE_DERIVED_SUBDIRS,
    iter_dag_run_dirs,
    resolve_stage_dag,
)
from core.utils.utils_execution import (
    compute_gtfs_bundle_fingerprint,
    compute_valhalla_graph_fingerprint,
    get_stage_dir_name,
    resolve_active_gtfs_profile,
)


class StageFallbackResolverMixin:
    """[REG-GEN-SRC-01], [GLOBAL-ARC-27], [GLOBAL-ARC-52] & [TOOL-DEVEX-01] Compatible run stage fallback resolver mixin."""

    @staticmethod
    def _resolve_override_param(
        override_val: Optional[str], key: str, base_cfg: Any, fallback: str
    ) -> str:
        if override_val:
            return override_val
        if key in base_cfg:
            return str(base_cfg[key])
        if key in CONFIG:
            return str(CONFIG[key])
        return fallback

    @staticmethod
    def _resolve_persistent_fallback(dep_id: str, base_config: Any) -> Optional[Path]:
        template: Optional[str] = None
        stage_key = f"{dep_id}.persistent_fallback_dir"
        if stage_key in base_config and str(base_config[stage_key]).strip():
            template = str(base_config[stage_key]).strip().strip('"').strip("'")
        else:
            try:
                owner_dag = resolve_stage_dag(base_config, dep_id)
                dag_map_key = f"dags.{owner_dag}.persistent_fallback_dirs"
                if dag_map_key in base_config and isinstance(base_config[dag_map_key], dict) and dep_id in base_config[dag_map_key]:
                    template = str(base_config[dag_map_key][dep_id]).strip().strip('"').strip("'")
            except (KeyError, ValueError):
                return None
        if not template:
            return None
        resolved = template
        tiles_hash_cache: Optional[str] = None
        gtfs_hash_cache: Optional[str] = None
        active_profile_cache: Optional[Dict[str, Any]] = None
        for token in re.findall(r"\{([^{}]+)\}", template):
            if token in ("tiles_hash", "graph_hash"):
                if tiles_hash_cache is None:
                    tiles_hash_cache = compute_valhalla_graph_fingerprint(base_config)[0]
                val = tiles_hash_cache
            elif token == "gtfs_bundle_hash":
                if gtfs_hash_cache is None:
                    gtfs_hash_cache = compute_gtfs_bundle_fingerprint(base_config)[0]
                val = gtfs_hash_cache
            elif token in ("profile_id", "osm_bundle_id"):
                if active_profile_cache is None:
                    active_profile_cache = resolve_active_gtfs_profile(base_config)
                val = str(active_profile_cache[token])
            elif token in base_config:
                val = str(base_config[token]).strip().strip('"').strip("'")
            else:
                return None
            resolved = resolved.replace(f"{{{token}}}", val)
        cand = Path(resolved)
        return cand if cand.is_dir() else None

    @classmethod
    def _resolve_stage_fallback(
        cls: Any,
        dep_id: str,
        base_config: Any,
        target_runs_dir: Path,
        triplet_glob: str,
        chosen_cache: Dict[Tuple[str, ...], Path],
        input_fn: Optional[Callable[[str], str]] = None,
    ) -> Path:
        persistent_dir = cls._resolve_persistent_fallback(dep_id, base_config)
        if persistent_dir is not None:
            print(
                f"ℹ️ Persistent fallback resolved for '{dep_id}': '{persistent_dir.as_posix()}'."
            )
            return persistent_dir

        stage_dir_name = get_stage_dir_name(base_config, dep_id)
        owner_dag: Optional[str] = None
        try:
            owner_dag = resolve_stage_dag(base_config, dep_id)
        except (KeyError, ValueError):
            owner_dag = None
        ov_derived_spec = (
            OVERTURE_STAGE_DERIVED_SUBDIRS[dep_id]
            if owner_dag == "overture" and dep_id in OVERTURE_STAGE_DERIVED_SUBDIRS
            else None
        )
        rel_stage_path = Path("derived") / ov_derived_spec[0] if ov_derived_spec is not None else Path(stage_dir_name)
        stage_label = rel_stage_path.as_posix() if ov_derived_spec is not None else stage_dir_name
        compat_runs: List[Path] = []
        candidates: List[Path] = []
        if target_runs_dir.exists() and target_runs_dir.is_dir():
            for run_dir in iter_dag_run_dirs(
                base_config,
                runs_base_dir=target_runs_dir,
                dag_name=owner_dag,
                glob_pattern=triplet_glob,
            ):
                if any(p for p in run_dir.rglob("*.parquet") if p.parent.name != "logs"):
                    compat_runs.append(run_dir)
                if ov_derived_spec is not None:
                    sub_d, man_fn = ov_derived_spec
                    sub_dir = run_dir / "derived" / sub_d
                    has_exact = (sub_dir / man_fn).is_file()
                    has_any_man = (
                        dep_id not in ("overture_build_morphology_store", "overture_build_routing_targets")
                        and sub_dir.is_dir()
                        and any(sub_dir.glob("*_manifest.json"))
                    )
                    if has_exact or has_any_man:
                        candidates.append(run_dir)
                else:
                    stage_dir = run_dir / stage_dir_name
                    if stage_dir.exists() and stage_dir.is_dir() and any(stage_dir.glob("*.parquet")):
                        candidates.append(run_dir)

        if not candidates:
            if compat_runs:
                print(
                    f"⚠️ Warning: Stage '{stage_label}' has no Parquet files in compatible runs "
                    f"'{triplet_glob}'. Binding fallback to '{compat_runs[0].name}/{stage_label}'."
                )
                return compat_runs[0] / rel_stage_path
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] Fail-Fast: No compatible run '{triplet_glob}' with non-empty stage "
                f"'{stage_label}' found in '{target_runs_dir.as_posix()}'."
            )
        if len(candidates) == 1:
            return candidates[0] / rel_stage_path

        cache_key = tuple(c.name for c in candidates)
        if cache_key not in chosen_cache:
            if input_fn is not None or sys.stdin.isatty():
                print(f"🔎 Multiple compatible runs found for stage '{stage_label}':")
                for idx, cand in enumerate(candidates, start=1):
                    print(f"  [{idx}] {cand.name}")
                prompt_fn = input_fn if input_fn is not None else input
                raw_choice = prompt_fn(f"Select run [1-{len(candidates)}] (default=1): ").strip()
                chosen_idx = (
                    int(raw_choice)
                    if raw_choice.isdigit() and 1 <= int(raw_choice) <= len(candidates)
                    else 1
                )
                chosen_cache[cache_key] = candidates[chosen_idx - 1]
            else:
                chosen_cache[cache_key] = candidates[0]

        return chosen_cache[cache_key] / rel_stage_path