# tools/mixins/toggle_aliases/mixin_override_builder.py
# VERSION ID: 03

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple


class OverrideBuilderMixin:
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-35] Orthogonal non-destructive INI override section builder mixin."""

    @classmethod
    def build_override_sections(
        cls: Any,
        normalized_order: List[Tuple[int, str]],
        active_aliases: Set[str],
        base_config: Dict[str, Any],
        header_block: str,
        resolved_toi: str,
        ingest_header: str,
        target_runs_dir: Path,
        triplet_glob: str,
        chosen_cache: Dict[Tuple[str, ...], Path],
        input_fn: Optional[Callable[[str], str]] = None,
    ) -> List[str]:
        valid_ids = [dag_id for _, dag_id in normalized_order]
        sections_blocks: List[str] = [header_block, f"[global]\nactive_toi = {resolved_toi}"]

        if valid_ids and set(valid_ids).issubset(active_aliases):
            sections_blocks.append(f"[ingest_overture_transit]\n{ingest_header}")
            return sections_blocks

        has_ingest_section = False
        for _, dag_id in normalized_order:
            is_active = dag_id in active_aliases
            block_lines = [f"[{dag_id}]"]
            if dag_id == "ingest_overture_transit":
                has_ingest_section = True
                block_lines.append(ingest_header)

            if not is_active:
                block_lines.append("enabled = false")
            else:
                block_lines.append("enabled = true")
                dep_key = f"{dag_id}.depends_on"
                depends_on = base_config[dep_key] if dep_key in base_config else []
                if isinstance(depends_on, list) and depends_on:
                    deps = [str(d) for d in depends_on]
                else:
                    deps = [
                        k.replace(f"{dag_id}.load_", "").replace("_current_run", "")
                        for k in base_config.keys()
                        if k.startswith(f"{dag_id}.load_") and k.endswith("_current_run")
                    ]
                for dep_id in deps:
                    dep_active = dep_id in active_aliases
                    block_lines.append(
                        f"load_{dep_id}_current_run = {'true' if dep_active else 'false'}"
                    )
                    if not dep_active:
                        resolved_fb = cls._resolve_stage_fallback(
                            dep_id, base_config, target_runs_dir, triplet_glob, chosen_cache, input_fn
                        )
                        block_lines.append(f"fallback_{dep_id}_dir = {resolved_fb.as_posix()}")

            sections_blocks.append("\n".join(block_lines))

        if not has_ingest_section:
            sections_blocks.insert(2, f"[ingest_overture_transit]\n{ingest_header}")
        return sections_blocks