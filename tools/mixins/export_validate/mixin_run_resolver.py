# tools/mixins/export_validate/mixin_run_resolver.py

from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from config.settings import CONFIG
from core.utils.utils_dag_routing import resolve_run_dir
from tools.mixins.toggle_aliases import AliasParserMixin


class ValidationRunResolverMixin:
    """[TOOL-DEVEX-01], [GLOBAL-ARC-27] & [GLOBAL-ARC-52] Resolves target multi-DAG run directory and incl filter tokens."""

    @staticmethod
    def resolve_validation_run_dir(
        run_override: Optional[str] = None,
        runs_base_dir: Path = Path("data/runs"),
        dag_name: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> Path:
        cfg = config if config is not None else CONFIG
        return resolve_run_dir(
            cfg,
            run_override=run_override,
            runs_base_dir=runs_base_dir,
            dag_name=dag_name,
            error_tag="[TOOL-DEVEX-01]",
        )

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