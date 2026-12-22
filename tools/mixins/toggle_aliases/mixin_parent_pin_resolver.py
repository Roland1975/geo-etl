# tools/mixins/toggle_aliases/mixin_parent_pin_resolver.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core.utils.dag.pin_resolver import resolve_pin_path
from core.utils.utils_dag_routing import resolve_run_dir

logger = logging.getLogger(__name__)

_PARENT_LINEAGE_INHERIT_MAP: Tuple[Tuple[str, str], ...] = (
    ("overture_release", "overture_release"),
    ("overture_source_dataset", "overture_dataset"),
    ("overture_run_id", "overture_run_id"),
    ("active_toi", "active_toi"),
    ("active_gtfs_profile", "profile"),
    ("active_osm_bundle", "osm_bundle_id"),
    ("active_infra_drop", "drop_date"),
)


class ParentPinResolverMixin:
    """[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Transparent pin:{release|latest}/{dag} and --parent-run override resolver mixin."""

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
        override_path: Path,
        parent_run_path: Path,
        execution_order: Optional[List[Any]] = None,
        cli_overrides: Optional[Mapping[str, Any]] = None,
    ) -> Path:
        parent_line = f'parent_iso_run = "{parent_run_path.name}"'
        inherited_vals: Dict[str, str] = {}
        lin_path = parent_run_path / "lineage_manifest.json"
        if lin_path.is_file():
            try:
                raw_lin = json.loads(lin_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logger.error("[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid parent lineage JSON '%s': %s", lin_path.as_posix(), exc)
                raise ValueError(f"[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid parent lineage JSON '{lin_path.as_posix()}': {exc}") from exc
            if not isinstance(raw_lin, dict):
                logger.error("[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Parent lineage manifest '%s' must be a JSON object.", lin_path.as_posix())
                raise ValueError(f"[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Parent lineage manifest '{lin_path.as_posix()}' must be a JSON object.")
            for ini_key, lin_key in _PARENT_LINEAGE_INHERIT_MAP:
                has_cli = (
                    cli_overrides is not None
                    and ini_key in cli_overrides
                    and cli_overrides[ini_key] is not None
                    and bool(str(cli_overrides[ini_key]).strip())
                )
                if has_cli:
                    continue
                val = str(raw_lin.get(lin_key) or "").strip().strip('"').strip("'")
                if val:
                    inherited_vals[ini_key] = val

        blocks = override_path.read_text(encoding="utf-8").strip().split("\n\n")
        stage_ids = {(str(item["id"]) if isinstance(item, dict) else str(item)) for item in (execution_order or [])}
        want_exp_sec = "exp_build_canonical_packs" in stage_ids
        replace_global_keys = {"parent_iso_run"} | set(inherited_vals.keys())
        injected_global_lines = [f'{k} = "{v}"' for k, v in inherited_vals.items()] + [parent_line]
        updated_global, updated_exp = False, False
        new_blocks: List[str] = []
        for blk in blocks:
            lines = blk.splitlines()
            hdr = lines[0].strip() if lines else ""
            if hdr == "[global]":
                kept = [
                    ln for ln in lines
                    if not ("=" in ln and not ln.lstrip().startswith((";", "#", "[")) and ln.split("=", 1)[0].strip() in replace_global_keys)
                ]
                new_blocks.append("\n".join([*kept, *injected_global_lines]))
                updated_global = True
            elif want_exp_sec and hdr == "[exp_build_canonical_packs]":
                kept_exp = [
                    ln for ln in lines
                    if not ("=" in ln and not ln.lstrip().startswith((";", "#", "[")) and ln.split("=", 1)[0].strip() == "parent_iso_run")
                ]
                new_blocks.append("\n".join([*kept_exp, parent_line]))
                updated_exp = True
            else:
                new_blocks.append(blk)
        if not updated_global:
            new_blocks.append("\n".join(["[global]", *injected_global_lines]))
        if want_exp_sec and not updated_exp:
            new_blocks.append(f"[exp_build_canonical_packs]\n{parent_line}")
        override_path.write_text("\n\n".join(new_blocks) + "\n", encoding="utf-8")
        return override_path
