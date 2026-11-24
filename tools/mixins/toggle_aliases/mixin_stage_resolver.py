# tools/mixins/toggle_aliases/mixin_stage_resolver.py

from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from config.settings import CONFIG
from core.utils.utils_dag_routing import resolve_stage_dag
from core.utils.utils_execution import (
    compute_gtfs_bundle_fingerprint,
    compute_valhalla_graph_fingerprint,
    get_stage_dir_name,
    resolve_active_gtfs_profile,
)
from tools.build_transit_baseline import TransitBaselineTool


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
        graph_hash_cache: Optional[str] = None
        gtfs_hash_cache: Optional[str] = None
        for token in re.findall(r"\{([^{}]+)\}", template):
            if token == "graph_hash":
                if graph_hash_cache is None:
                    graph_hash_cache = compute_valhalla_graph_fingerprint(base_config)[0]
                val = graph_hash_cache
            elif token == "gtfs_bundle_hash":
                if gtfs_hash_cache is None:
                    gtfs_root = Path(str(base_config["global.gtfs_root_dir"]).strip().strip('"').strip("'")) if "global.gtfs_root_dir" in base_config else None
                    if gtfs_root is not None and gtfs_root.is_dir():
                        try:
                            prof = resolve_active_gtfs_profile(base_config)
                            ops = TransitBaselineTool.resolve_all_operator_sources(base_config, prof, conn=None)
                            fp_ops = [{"operator_name": o["operator_name"], "resolved_release_tag": o["resolved_release_tag"], "feed_sha256": o["feed_sha256"], "prune_polygon_scope": o["prune_polygon_scope"], "used_fallback": bool(o["used_fallback"])} for o in ops]
                            gtfs_hash_cache = compute_gtfs_bundle_fingerprint(base_config, operators_resolved=fp_ops)[0]
                        except (FileNotFoundError, RuntimeError, ValueError):
                            gtfs_hash_cache = compute_gtfs_bundle_fingerprint(base_config)[0]
                    else:
                        gtfs_hash_cache = compute_gtfs_bundle_fingerprint(base_config)[0]
                val = gtfs_hash_cache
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
        compat_runs: List[Path] = []
        candidates: List[Path] = []
        if target_runs_dir.exists() and target_runs_dir.is_dir():
            for run_dir in sorted(target_runs_dir.glob(triplet_glob), reverse=True):
                if not run_dir.is_dir():
                    continue
                if any(p for p in run_dir.rglob("*.parquet") if p.parent.name != "logs"):
                    compat_runs.append(run_dir)
                stage_dir = run_dir / stage_dir_name
                if stage_dir.exists() and stage_dir.is_dir() and any(stage_dir.glob("*.parquet")):
                    candidates.append(run_dir)

        if not candidates:
            if compat_runs:
                print(
                    f"⚠️ Warning: Stage '{stage_dir_name}' has no Parquet files in compatible runs "
                    f"'{triplet_glob}'. Binding fallback to '{compat_runs[0].name}/{stage_dir_name}'."
                )
                return compat_runs[0] / stage_dir_name
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] Fail-Fast: No compatible run '{triplet_glob}' with non-empty stage "
                f"'{stage_dir_name}' found in '{target_runs_dir.as_posix()}'."
            )
        if len(candidates) == 1:
            return candidates[0] / stage_dir_name

        cache_key = tuple(c.name for c in candidates)
        if cache_key not in chosen_cache:
            if input_fn is not None or sys.stdin.isatty():
                print(f"🔎 Multiple compatible runs found for stage '{stage_dir_name}':")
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

        return chosen_cache[cache_key] / stage_dir_name