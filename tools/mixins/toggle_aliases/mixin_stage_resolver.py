# tools/mixins/toggle_aliases/mixin_stage_resolver.py
# VERSION ID: 01

from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from config.settings import CONFIG
from core.utils.utils_execution import get_stage_dir_name


class StageFallbackResolverMixin:
    """[REG-GEN-SRC-01], [GLOBAL-ARC-27] & [TOOL-DEVEX-01] Compatible run stage fallback resolver mixin."""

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
    def _resolve_stage_fallback(
        dep_id: str,
        base_config: Any,
        target_runs_dir: Path,
        triplet_glob: str,
        chosen_cache: Dict[Tuple[str, ...], Path],
        input_fn: Optional[Callable[[str], str]] = None,
    ) -> Path:
        stage_dir_name = get_stage_dir_name(base_config, dep_id)
        candidates: List[Path] = []
        if target_runs_dir.exists() and target_runs_dir.is_dir():
            for run_dir in sorted(target_runs_dir.glob(triplet_glob), reverse=True):
                stage_dir = run_dir / stage_dir_name
                if stage_dir.exists() and stage_dir.is_dir() and any(stage_dir.iterdir()):
                    candidates.append(run_dir)

        if not candidates:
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