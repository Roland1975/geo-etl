# tools/toggle_aliases.py
# VERSION ID: 22

import argparse
from datetime import datetime
from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

sys.path.append(str(Path(__file__).parent.parent))
from config.settings import CONFIG, get_latest_override_file, load_config
from core.utils.utils_logging_cli import format_dag_routing_lines
from tools.mixins.toggle_override_builder import build_override_sections
from tools.utils_toggle_aliases import (
    _normalize_execution_order,
    _resolve_override_param,
    _resolve_stage_fallback,
    parse_aliases,
)

__all__ = [
    "_normalize_execution_order",
    "parse_aliases",
    "_resolve_override_param",
    "_resolve_stage_fallback",
    "generate_override_file",
    "update_ini_files",
    "print_audit",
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
    input_fn: Optional[Callable[[str], str]] = None,
) -> Path:
    """[TOOL-DEVEX-01], [GLOBAL-ARC-27] & [GLOBAL-ARC-35] Non-destructive INI Override Generator."""
    target_override_dir = override_dir if override_dir is not None else Path("override")
    target_override_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    override_path = target_override_dir / f"ISO_{ts}_override.ini"
    header_block = f"; {override_path.as_posix()}\n; VERSION ID: 01"

    base_config = load_config(ini_dir_name=ini_dir_name, apply_override=False)
    if "dag.execution_order" not in base_config:
        base_config["dag.execution_order"] = execution_order

    resolved_toi = _resolve_override_param(
        toi_override, "global.active_toi", base_config, "uccle_churchill"
    )
    toi_k = f"global.toi_{resolved_toi}"
    if toi_override is not None and toi_k not in base_config and toi_k not in CONFIG:
        raise KeyError(f"[GLOBAL-ARC-25] Missing bounding box key '{toi_k}'.")

    resolved_dataset = _resolve_override_param(
        dataset_override,
        "ingest_overture_transit.overture_source_dataset",
        base_config,
        resolved_toi,
    )
    resolved_release = _resolve_override_param(
        release_override,
        "ingest_overture_transit.overture_release",
        base_config,
        "2026-10-21.0",
    )
    if runs_base_dir is not None:
        target_runs_dir = runs_base_dir
    elif "global.output_base_dir" in base_config:
        target_runs_dir = Path(str(base_config["global.output_base_dir"]))
    else:
        target_runs_dir = Path("data/runs")

    triplet_glob = f"ISO_*_{resolved_release}_{resolved_dataset}_{resolved_toi}"
    chosen_cache: Dict[Tuple[str, ...], Path] = {}
    ingest_header = (
        f"overture_release = {resolved_release}\n"
        f"overture_source_dataset = {resolved_dataset}"
    )

    sections_blocks = build_override_sections(
        normalized_order=_normalize_execution_order(execution_order),
        active_aliases=active_aliases,
        base_config=base_config,
        header_block=header_block,
        resolved_toi=resolved_toi,
        ingest_header=ingest_header,
        target_runs_dir=target_runs_dir,
        triplet_glob=triplet_glob,
        chosen_cache=chosen_cache,
        input_fn=input_fn,
    )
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
    input_fn: Optional[Callable[[str], str]] = None,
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
        input_fn=input_fn,
    )


def print_audit(
    execution_order: List[Any], ini_dir_name: str = "ini", override_dir: Optional[Path] = None
) -> None:
    latest_override = get_latest_override_file(override_dir)
    ov_str = latest_override.as_posix() if latest_override else "NONE"
    print(f"\n🔍 Active Override: {ov_str}")
    ov_dir_str = override_dir.as_posix() if override_dir else None
    config = load_config(
        ini_dir_name=ini_dir_name, override_dir_name=ov_dir_str, apply_override=True
    )
    if "dag.execution_order" not in config:
        config["dag.execution_order"] = execution_order
    for line in format_dag_routing_lines(config, colorize=True):
        print(line)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DevEx CLI: Toggle ETL DAG Stages")
    parser.add_argument("--aliases", type=str, required=True)
    parser.add_argument("--release", type=str, default=None)
    parser.add_argument("--toi", type=str, default=None)
    parser.add_argument("--dataset", type=str, default=None)
    args = parser.parse_args()
    base_cfg = load_config(apply_override=False)
    exec_order = base_cfg["dag.execution_order"]
    created = generate_override_file(
        parse_aliases(args.aliases, exec_order),
        exec_order,
        toi_override=args.toi,
        dataset_override=args.dataset,
        release_override=args.release,
    )
    print(f"✅ Override file generated: {created.as_posix()}")
    print_audit(exec_order)