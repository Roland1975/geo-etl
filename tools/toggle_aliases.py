# tools/toggle_aliases.py
# VERSION ID: 18

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Set, List, Any, Tuple, Optional, Callable, Dict

sys.path.append(str(Path(__file__).parent.parent))
from config.settings import CONFIG, load_config, get_latest_override_file
from core.utils_logging_cli import format_dag_routing_lines
from tools.utils_toggle_aliases import (
    _normalize_execution_order,
    parse_aliases,
    _resolve_override_param,
    _resolve_stage_fallback
)

__all__ = [
    "_normalize_execution_order",
    "parse_aliases",
    "_resolve_override_param",
    "_resolve_stage_fallback",
    "generate_override_file",
    "update_ini_files",
    "print_audit"
]


def generate_override_file(
    active_aliases: Set[str],
    execution_order: List[Any],
    ini_dir_name: str = "ini",
    override_dir: Optional[Path] = None,
    toi_override: Optional[str] = None,
    dataset_override: Optional[str] = None,
    release_override: Optional[str] = None,
    runs_base_dir: Optional[Path] = None,
    input_fn: Optional[Callable[[str], str]] = None
) -> Path:
    """
    [TOOL-DEVEX-01], [GLOBAL-ARC-27] & [GLOBAL-ARC-35] Non-destructive INI Override Generator
    with Fail-Fast Fallback Run Resolution.
    """
    target_override_dir = override_dir if override_dir is not None else Path("override")
    target_override_dir.mkdir(parents=True, exist_ok=True)
    override_path = target_override_dir / f"ISO_{datetime.now().strftime('%Y%m%d%H%M%S')}_override.ini"
    header_block = f"; {override_path.as_posix()}\n; VERSION ID: 01"

    base_config = load_config(ini_dir_name=ini_dir_name, apply_override=False)
    if "dag.execution_order" not in base_config:
        base_config["dag.execution_order"] = execution_order

    resolved_toi = _resolve_override_param(toi_override, "global.active_toi", base_config, "uccle_churchill")
    if toi_override is not None and f"global.toi_{resolved_toi}" not in base_config and f"global.toi_{resolved_toi}" not in CONFIG:
        raise KeyError(f"[GLOBAL-ARC-25] Missing bounding box key 'global.toi_{resolved_toi}'.")

    resolved_dataset = _resolve_override_param(
        dataset_override, "ingest_overture_transit.overture_source_dataset", base_config, resolved_toi
    )
    resolved_release = _resolve_override_param(
        release_override, "ingest_overture_transit.overture_release", base_config, "2026-10-21.0"
    )

    target_runs_dir = (
        runs_base_dir
        if runs_base_dir is not None
        else (Path(str(base_config["global.output_base_dir"])) if "global.output_base_dir" in base_config else Path("data/runs"))
    )
    triplet_glob = f"ISO_*_{resolved_release}_{resolved_dataset}_{resolved_toi}"
    chosen_cache: Dict[Tuple[str, ...], Path] = {}

    normalized = _normalize_execution_order(execution_order)
    valid_ids = [dag_id for _, dag_id in normalized]
    sections_blocks: List[str] = [header_block, f"[global]\nactive_toi = {resolved_toi}"]
    ingest_header = f"overture_release = {resolved_release}\noverture_source_dataset = {resolved_dataset}"

    if valid_ids and set(valid_ids).issubset(active_aliases):
        sections_blocks.append(f"[ingest_overture_transit]\n{ingest_header}")
        override_path.write_text("\n\n".join(sections_blocks) + "\n", encoding="utf-8")
        return override_path

    has_ingest_section = False
    for _, dag_id in normalized:
        is_active = dag_id in active_aliases
        block_lines = [f"[{dag_id}]"]
        if dag_id == "ingest_overture_transit":
            has_ingest_section = True
            block_lines.append(ingest_header)

        if not is_active:
            block_lines.append("enabled = false")
        else:
            block_lines.append("enabled = true")
            depends_key = f"{dag_id}.depends_on"
            depends_on = base_config[depends_key] if depends_key in base_config else []
            deps_to_iter: List[str] = (
                [str(d) for d in depends_on]
                if (isinstance(depends_on, list) and depends_on)
                else [
                    k.replace(f"{dag_id}.load_", "").replace("_current_run", "")
                    for k in base_config.keys()
                    if k.startswith(f"{dag_id}.load_") and k.endswith("_current_run")
                ]
            )
            for dep_id in deps_to_iter:
                dep_active = dep_id in active_aliases
                block_lines.append(f"load_{dep_id}_current_run = {'true' if dep_active else 'false'}")
                if not dep_active:
                    resolved_fb = _resolve_stage_fallback(
                        dep_id, base_config, target_runs_dir, triplet_glob, chosen_cache, input_fn
                    )
                    block_lines.append(f"fallback_{dep_id}_dir = {resolved_fb.as_posix()}")

        sections_blocks.append("\n".join(block_lines))

    if not has_ingest_section:
        sections_blocks.insert(2, f"[ingest_overture_transit]\n{ingest_header}")

    override_path.write_text("\n\n".join(sections_blocks) + "\n", encoding="utf-8")
    return override_path


def update_ini_files(
    active_aliases: Set[str],
    execution_order: List[Any],
    ini_dir_name: str = "ini",
    override_dir: Optional[Path] = None,
    toi_override: Optional[str] = None,
    dataset_override: Optional[str] = None,
    release_override: Optional[str] = None,
    runs_base_dir: Optional[Path] = None,
    input_fn: Optional[Callable[[str], str]] = None
) -> Path:
    return generate_override_file(
        active_aliases=active_aliases,
        execution_order=execution_order,
        ini_dir_name=ini_dir_name,
        override_dir=override_dir,
        toi_override=toi_override,
        dataset_override=dataset_override,
        release_override=release_override,
        runs_base_dir=runs_base_dir,
        input_fn=input_fn
    )


def print_audit(
    execution_order: List[Any],
    ini_dir_name: str = "ini",
    override_dir: Optional[Path] = None
) -> None:
    print("\n==================================================")
    print("🔍 DEVEX CLI: DAG CONFIGURATION AUDIT")
    print("==================================================")
    latest_override = get_latest_override_file(override_dir)
    print(f"Active Override: {latest_override.as_posix() if latest_override else 'NONE (Default SSOT config/ini/*.ini)'}")
    print("--------------------------------------------------")

    override_dir_str = override_dir.as_posix() if override_dir is not None else None
    config = load_config(ini_dir_name=ini_dir_name, override_dir_name=override_dir_str, apply_override=True)
    if "dag.execution_order" not in config:
        config["dag.execution_order"] = execution_order
    for line in format_dag_routing_lines(config, colorize=True):
        print(line)
    print("==================================================\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DevEx CLI: Toggle ETL DAG Stages via Non-Destructive Overrides")
    parser.add_argument("--aliases", type=str, required=True, help="DAG idx values/ranges or primary key ids")
    parser.add_argument("--release", type=str, default=None, help="Optional overture_release override")
    parser.add_argument("--toi", type=str, default=None, help="Optional global.active_toi override")
    parser.add_argument("--dataset", type=str, default=None, help="Optional overture_source_dataset override")
    args = parser.parse_args()

    base_cfg = load_config(apply_override=False)
    exec_order = base_cfg["dag.execution_order"]
    active_ids = parse_aliases(args.aliases, exec_order)
    created_override = generate_override_file(
        active_ids, exec_order, toi_override=args.toi, dataset_override=args.dataset, release_override=args.release
    )
    print(f"✅ Override file generated: {created_override.as_posix()}")
    print_audit(exec_order)