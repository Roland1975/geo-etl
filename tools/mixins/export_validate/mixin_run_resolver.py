# tools/mixins/export_validate/mixin_run_resolver.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, List, Optional, Set, Tuple

from tools.mixins.toggle_aliases import AliasParserMixin


class ValidationRunResolverMixin:
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Resolves target ISO_* run directory and incl filter tokens."""

    @staticmethod
    def resolve_validation_run_dir(
        run_override: Optional[str] = None,
        runs_base_dir: Path = Path("data/runs"),
    ) -> Path:
        if run_override and run_override.strip():
            raw = run_override.strip()
            cand_direct = Path(raw)
            if cand_direct.exists() and cand_direct.is_dir():
                return cand_direct
            cand_in_runs = runs_base_dir / raw
            if cand_in_runs.exists() and cand_in_runs.is_dir():
                return cand_in_runs
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] Specified run directory '{raw}' not found in '{runs_base_dir.as_posix()}'."
            )

        if not runs_base_dir.exists() or not runs_base_dir.is_dir():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] Runs directory does not exist: '{runs_base_dir.as_posix()}'."
            )

        candidates = sorted(
            [d for d in runs_base_dir.glob("ISO_*") if d.is_dir()],
            key=lambda p: (p.name, p.stat().st_mtime),
            reverse=True,
        )
        if not candidates:
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] No 'ISO_*' run directories found in '{runs_base_dir.as_posix()}'."
            )
        return candidates[0]

    @staticmethod
    def _parse_incl_tokens(
        incl_str: str,
        execution_order: List[Any],
    ) -> Tuple[Set[str], List[str]]:
        normalized = AliasParserMixin._normalize_execution_order(execution_order)
        valid_ids = {dag_id for _, dag_id in normalized}
        idx_set = {str(idx) for idx, _ in normalized}
        stage_ids: Set[str] = set()
        glob_patterns: List[str] = []

        for raw_tok in incl_str.split(","):
            tok = raw_tok.strip()
            if not tok:
                continue
            is_range = "-" in tok and all(p.strip().isdigit() for p in tok.split("-", 1))
            if tok in idx_set or tok in valid_ids or is_range:
                stage_ids.update(AliasParserMixin.parse_aliases(tok, execution_order))
            else:
                glob_patterns.append(tok)
        return stage_ids, glob_patterns