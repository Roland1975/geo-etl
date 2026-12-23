# tools/toggle_aliases.py

import argparse
import json
import logging
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config.settings import load_config
from core.utils.geometry.halo_envelope import parse_map_view_overrides
from core.utils.utils_dag_routing import get_dag_spec
from tools.base_tool import BaseCLITool
from tools.mixins.toggle_aliases import (
    AliasParserMixin,
    LineagePinningMixin,
    OverrideBuilderMixin,
    ParentPinResolverMixin,
    StageFallbackResolverMixin,
    ToggleCliActionsMixin,
)

logger = logging.getLogger(__name__)

_PARENT_CLI_INHERIT_SPECS: Tuple[Tuple[int, str, str, str], ...] = (
    (4, "toi_override", "active_toi", "active_toi"),
    (5, "dataset_override", "overture_source_dataset", "overture_dataset"),
    (6, "release_override", "overture_release", "overture_release"),
    (12, "gtfs_profile_override", "active_gtfs_profile", "profile"),
    (14, "drop_override", "active_infra_drop", "drop_date"),
)


class ToggleAliasesTool(
    ParentPinResolverMixin,
    ToggleCliActionsMixin,
    LineagePinningMixin,
    OverrideBuilderMixin,
    StageFallbackResolverMixin,
    AliasParserMixin,
    BaseCLITool,
):
    """[TOOL-DEVEX-01], [TOOL-DEVEX-05], [TOOL-DEVEX-14], [GLOBAL-CFG-2] & [GLOBAL-ARC-35] OOP Non-destructive INI Override Generator & DAG stage toggler."""

    @classmethod
    def generate_override_file(
        cls,
        *args: Any,
        parent_run_override: Optional[str] = None,
        map_view_override: Optional[str] = None,
        catalog_version_override: Optional[str] = None,
        **kwargs: Any,
    ) -> Path:
        args_list: List[Any] = list(args)
        execution_order = args_list[1] if len(args_list) > 1 else kwargs.get("execution_order")
        ini_dir_name = args_list[2] if len(args_list) > 2 else kwargs.get("ini_dir_name", "ini")
        runs_base_dir = args_list[7] if len(args_list) > 7 else kwargs.get("runs_base_dir")
        dag_name = args_list[9] if len(args_list) > 9 else kwargs.get("dag_name")
        baseline_run = args_list[15] if len(args_list) > 15 else kwargs.get("baseline_run_override")
        parent_path: Optional[Path] = None
        cli_overrides: Dict[str, Any] = {}
        has_base = baseline_run is not None and bool(str(baseline_run).strip())
        has_parent = parent_run_override is not None and bool(str(parent_run_override).strip())
        raw_mv = "" if map_view_override is None else str(map_view_override)
        has_map_view = bool(raw_mv.strip())
        clean_mv = ""
        if has_map_view:
            if any(ch in raw_mv for ch in ("\n", "\r", '"')):
                logger.error("[REG-EXP-03] [GLOBAL-ARC-25] Invalid control/quote character in --map-view override: %r", raw_mv)
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Invalid control/quote character in --map-view override: {raw_mv!r}.")
            clean_mv = ";".join(tok.strip() for tok in raw_mv.strip().strip('"').strip("'").split(";") if tok.strip())
            if not clean_mv:
                logger.error("[REG-EXP-03] [GLOBAL-ARC-25] Empty --map-view override after normalization: %r", raw_mv)
                raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-25] Empty --map-view override after normalization: {raw_mv!r}.")
        if has_base or has_parent or has_map_view:
            base_cfg = load_config(ini_dir_name=str(ini_dir_name), apply_override=False)
            if has_map_view:
                parse_map_view_overrides(clean_mv, str(base_cfg["global.metric_crs"]))
            target_runs_dir = Path(runs_base_dir) if runs_base_dir is not None else Path(str(base_cfg["global.output_base_dir"]))
            if has_base:
                resolved_base = cls.resolve_cli_run_pin(str(baseline_run), target_runs_dir, dag_name=dag_name)
                if len(args_list) > 15:
                    args_list[15] = resolved_base
                else:
                    kwargs["baseline_run_override"] = resolved_base
            if has_parent:
                parent_path = cls.resolve_parent_run_override(parent_run_override, base_cfg, target_runs_dir)
                if parent_path is not None and (parent_path / "lineage_manifest.json").is_file():
                    lin_path = parent_path / "lineage_manifest.json"
                    try:
                        parent_lineage = json.loads(lin_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as exc:
                        logger.error("[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid parent lineage JSON '%s': %s", lin_path.as_posix(), exc)
                        raise ValueError(f"[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid parent lineage JSON '{lin_path.as_posix()}': {exc}") from exc
                    if not isinstance(parent_lineage, dict):
                        logger.error("[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Parent lineage manifest '%s' must be a JSON object.", lin_path.as_posix())
                        raise ValueError(f"[TOOL-DEVEX-05] [TOOL-DEVEX-14] [GLOBAL-ARC-27] Parent lineage manifest '{lin_path.as_posix()}' must be a JSON object.")
                    for arg_idx, kw_name, ini_key, lin_key in _PARENT_CLI_INHERIT_SPECS:
                        has_pos = len(args_list) > arg_idx
                        raw_val = args_list[arg_idx] if has_pos else kwargs.get(kw_name)
                        if raw_val is not None and str(raw_val).strip():
                            cli_overrides[ini_key] = str(raw_val).strip()
                        else:
                            inherited_val = str(parent_lineage.get(lin_key) or "").strip().strip('"').strip("'")
                            if inherited_val:
                                if has_pos: args_list[arg_idx] = inherited_val
                                else: kwargs[kw_name] = inherited_val
        if catalog_version_override is not None:
            kwargs["catalog_version_override"] = catalog_version_override
        ov_path = super().generate_override_file(*args_list, **kwargs)
        if parent_path is not None:
            cls.inject_parent_run_into_override(ov_path, parent_path, execution_order=execution_order, cli_overrides=cli_overrides)
        if clean_mv:
            mv_line = f'sql_minimap_bbox_overrides = "{clean_mv}"'
            blocks = [b for b in ov_path.read_text(encoding="utf-8").strip().split("\n\n") if b.strip()]
            updated_s30, new_blocks = False, []
            for blk in blocks:
                lines = blk.splitlines()
                if lines and lines[0].strip() == "[exp_assemble_portal_kits_and_map]":
                    kept = [ln for ln in lines if not ("=" in ln and not ln.lstrip().startswith((";", "#", "[")) and ln.split("=", 1)[0].strip() == "sql_minimap_bbox_overrides")]
                    new_blocks.append("\n".join([*kept, mv_line]))
                    updated_s30 = True
                else:
                    new_blocks.append(blk)
            if not updated_s30:
                new_blocks.append(f"[exp_assemble_portal_kits_and_map]\n{mv_line}")
            ov_path.write_text("\n\n".join(new_blocks) + "\n", encoding="utf-8")
        return ov_path

    def execute(self, *args: Any, **kwargs: Any) -> Path:
        return self.generate_override_file(*args, **kwargs)


_normalize_execution_order = ToggleAliasesTool._normalize_execution_order
parse_aliases = ToggleAliasesTool.parse_aliases
parse_stages = ToggleAliasesTool.parse_aliases
_resolve_override_param = ToggleAliasesTool._resolve_override_param
_resolve_stage_fallback = ToggleAliasesTool._resolve_stage_fallback
resolve_lineage_pinning_overrides = ToggleAliasesTool.resolve_lineage_pinning_overrides
generate_override_file = ToggleAliasesTool.generate_override_file
update_ini_files = ToggleAliasesTool.generate_override_file
print_audit = ToggleAliasesTool.print_audit

__all__ = [
    "ToggleAliasesTool",
    "_normalize_execution_order",
    "parse_aliases",
    "parse_stages",
    "_resolve_override_param",
    "_resolve_stage_fallback",
    "resolve_lineage_pinning_overrides",
    "generate_override_file",
    "update_ini_files",
    "print_audit",
]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DevEx CLI: Toggle ETL DAG Stages")
    parser.add_argument("--stages", "--aliases", dest="stages", type=str, required=True)
    parser.add_argument("--dag", type=str, default=None)
    parser.add_argument("--release", type=str, default=None)
    parser.add_argument("--toi", type=str, default=None)
    parser.add_argument("--dataset", type=str, default=None)
    parser.add_argument("--drop", type=str, default=None)
    parser.add_argument("--osm-release", type=str, default=None)
    parser.add_argument("--gtfs-release", type=str, default=None)
    parser.add_argument("--gtfs-profile", type=str, default=None)
    parser.add_argument("--baseline-run", type=str, default=None)
    parser.add_argument("--parent-run", type=str, default=None)
    parser.add_argument("--graph-hash", type=str, default=None)
    parser.add_argument("--res6-scope", type=str, default=None)
    parser.add_argument("--map-view", type=str, default=None)
    parser.add_argument("--catalog-version", type=str, default=None)
    parser.add_argument("--lean", action="store_true")
    args = parser.parse_args()
    base_cfg = load_config(apply_override=False)
    dag_spec = get_dag_spec(base_cfg, args.dag)
    exec_order = dag_spec["execution_order"]
    created = generate_override_file(
        parse_stages(args.stages, exec_order),
        exec_order,
        toi_override=args.toi,
        dataset_override=args.dataset,
        release_override=args.release,
        dag_name=str(dag_spec["name"]),
        drop_override=args.drop,
        osm_release_override=args.osm_release,
        gtfs_release_override=args.gtfs_release,
        gtfs_profile_override=args.gtfs_profile,
        lean_mode=args.lean,
        baseline_run_override=args.baseline_run,
        parent_run_override=args.parent_run,
        graph_hash_override=args.graph_hash,
        res6_scope_override=args.res6_scope,
        map_view_override=args.map_view,
        catalog_version_override=args.catalog_version,
    )
    print(f"✅ Override file generated: {created.as_posix()}")
    print_audit(exec_order, dag_name=str(dag_spec["name"]))