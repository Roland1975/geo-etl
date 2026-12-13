# tools/toggle_aliases.py

import argparse
from pathlib import Path
import sys
from typing import Any, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config.settings import load_config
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
        **kwargs: Any,
    ) -> Path:
        execution_order = args[1] if len(args) > 1 else kwargs.get("execution_order")
        ini_dir_name = args[2] if len(args) > 2 else kwargs.get("ini_dir_name", "ini")
        runs_base_dir = args[7] if len(args) > 7 else kwargs.get("runs_base_dir")
        dag_name = args[9] if len(args) > 9 else kwargs.get("dag_name")
        baseline_run = kwargs.get("baseline_run_override")
        parent_path: Optional[Path] = None
        has_base = baseline_run is not None and bool(str(baseline_run).strip())
        has_parent = parent_run_override is not None and bool(str(parent_run_override).strip())
        if has_base or has_parent:
            base_cfg = load_config(ini_dir_name=str(ini_dir_name), apply_override=False)
            target_runs_dir = Path(runs_base_dir) if runs_base_dir is not None else Path(str(base_cfg["global.output_base_dir"]))
            if has_base:
                kwargs["baseline_run_override"] = cls.resolve_cli_run_pin(str(baseline_run), target_runs_dir, dag_name=dag_name)
            if has_parent:
                parent_path = cls.resolve_parent_run_override(parent_run_override, base_cfg, target_runs_dir)
        ov_path = super().generate_override_file(*args, **kwargs)
        if parent_path is not None:
            cls.inject_parent_run_into_override(ov_path, parent_path, execution_order=execution_order)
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
    )
    print(f"✅ Override file generated: {created.as_posix()}")
    print_audit(exec_order, dag_name=str(dag_spec["name"]))