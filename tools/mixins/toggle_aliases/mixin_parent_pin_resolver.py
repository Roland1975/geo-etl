# tools/mixins/toggle_aliases/mixin_parent_pin_resolver.py

import logging
from pathlib import Path
from typing import Any, List, Mapping, Optional

from core.utils.dag.pin_resolver import resolve_pin_path
from core.utils.utils_dag_routing import resolve_run_dir

logger = logging.getLogger(__name__)


class ParentPinResolverMixin:
    """[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Transparent pin:{alias} and --parent-run override resolver mixin."""

    @staticmethod
    def resolve_cli_run_pin(
        raw_ref: Optional[str], runs_base_dir: Path, dag_name: Optional[str] = None,
    ) -> Optional[str]:
        if raw_ref is None or not str(raw_ref).strip():
            return raw_ref
        clean = str(raw_ref).strip().strip('"').strip("'")
        try:
            resolved = resolve_pin_path(clean, data_dir=runs_base_dir.parent, dag_name=dag_name, allow_bare_alias=True)
        except FileNotFoundError as exc:
            logger.error("[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin lookup failed for %r: %s", raw_ref, exc)
            raise FileNotFoundError(f"[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] {exc}") from exc
        except ValueError as exc:
            logger.error("[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin reference %r: %s", raw_ref, exc)
            raise ValueError(f"[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] {exc}") from exc
        if resolved is None:
            return clean
        if not resolved.is_dir():
            logger.error("[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin %r does not resolve to a directory: '%s'.", raw_ref, resolved.as_posix())
            raise ValueError(f"[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin {raw_ref!r} does not resolve to a directory: '{resolved.as_posix()}'.")
        return resolved.name if resolved.is_relative_to(runs_base_dir.resolve()) else resolved.as_posix()

    @staticmethod
    def resolve_parent_run_override(
        raw_parent_run: Optional[str], base_config: Mapping[str, Any], runs_base_dir: Path,
    ) -> Optional[Path]:
        if raw_parent_run is None or not str(raw_parent_run).strip():
            return None
        clean = str(raw_parent_run).strip().strip('"').strip("'")
        return resolve_run_dir(
            base_config, run_override=clean, runs_base_dir=runs_base_dir, dag_name="iso",
            error_tag="[TOOL-DEVEX-05] [TOOL-DEVEX-14]",
        )

    @staticmethod
    def inject_parent_run_into_override(
        override_path: Path, parent_run_path: Path, execution_order: Optional[List[Any]] = None,
    ) -> Path:
        parent_line = f'parent_iso_run = "{parent_run_path.name}"'
        blocks = override_path.read_text(encoding="utf-8").strip().split("\n\n")
        stage_ids = {(str(item["id"]) if isinstance(item, dict) else str(item)) for item in (execution_order or [])}
        want_exp_sec = "exp_build_canonical_packs" in stage_ids
        updated_global, updated_exp = False, False
        new_blocks: List[str] = []
        for blk in blocks:
            lines = blk.splitlines()
            hdr = lines[0].strip() if lines else ""
            if hdr == "[global]":
                new_blocks.append("\n".join([*[ln for ln in lines if not ln.strip().startswith("parent_iso_run")], parent_line]))
                updated_global = True
            elif want_exp_sec and hdr == "[exp_build_canonical_packs]":
                new_blocks.append("\n".join([*[ln for ln in lines if not ln.strip().startswith("parent_iso_run")], parent_line]))
                updated_exp = True
            else:
                new_blocks.append(blk)
        if not updated_global:
            new_blocks.append(f"[global]\n{parent_line}")
        if want_exp_sec and not updated_exp:
            new_blocks.append(f"[exp_build_canonical_packs]\n{parent_line}")
        override_path.write_text("\n\n".join(new_blocks) + "\n", encoding="utf-8")
        return override_path
