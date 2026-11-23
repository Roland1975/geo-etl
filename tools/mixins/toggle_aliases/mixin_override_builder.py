# tools/mixins/toggle_aliases/mixin_override_builder.py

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
        extra_global_lines: Optional[List[str]] = None,
    ) -> List[str]:
        valid_ids = [dag_id for _, dag_id in normalized_order]
        global_lines = ["[global]", f"active_toi = {resolved_toi}"]
        if extra_global_lines:
            global_lines.extend(extra_global_lines)
        sections_blocks: List[str] = [header_block, "\n".join(global_lines)]

        if valid_ids and set(valid_ids).issubset(active_aliases):
            if ingest_header.strip():
                sections_blocks.append(f"[ingest_overture_transit]\n{ingest_header}")
            return sections_blocks

        has_ingest_section = False
        for _, dag_id in normalized_order:
            is_active = dag_id in active_aliases
            block_lines = [f"[{dag_id}]"]
            if dag_id == "ingest_overture_transit" and ingest_header.strip():
                has_ingest_section = True
                block_lines.append(ingest_header)

            if not is_active:
                block_lines.append("enabled = false")
            else:
                block_lines.append("enabled = true")
                for dep_id in [str(d) for d in base_config[f"{dag_id}.depends_on"]]:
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

        if not has_ingest_section and ingest_header.strip():
            sections_blocks.insert(2, f"[ingest_overture_transit]\n{ingest_header}")
        return sections_blocks