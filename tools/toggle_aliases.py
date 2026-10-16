# tools/toggle_aliases.py
# VERSION ID: 12

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Set, List, Any, Tuple, Optional

# Enforce local package resolution to utilize the existing configuration engine
sys.path.append(str(Path(__file__).parent.parent))
from config.settings import load_config, get_latest_override_file
from core.utils_logging_cli import format_dag_routing_lines


def _normalize_execution_order(execution_order: List[Any]) -> List[Tuple[int, str]]:
    """
    [TOOL-DEVEX-01] Extracts (idx, id) pairs from dag.execution_order.
    Evaluates explicit 'idx' (base 10) and immutable primary key 'id' dictionaries.
    """
    normalized: List[Tuple[int, str]] = []
    for pos, entry in enumerate(execution_order):
        if isinstance(entry, dict):
            normalized.append((int(entry["idx"]), str(entry["id"])))
        else:
            normalized.append((pos, str(entry)))
    return normalized


def parse_aliases(aliases_str: str, execution_order: List[Any]) -> Set[str]:
    """
    [TOOL-DEVEX-01] Parses a selector string into a set of active DAG primary key 'id's.
    Supports 'idx' ranges (e.g., '10-33'), unit 'idx' values ('10,31'), or explicit 'id' names ('build_entity_store,qa').
    """
    normalized = _normalize_execution_order(execution_order)
    idx_to_id = {idx: dag_id for idx, dag_id in normalized}
    valid_ids = {dag_id for _, dag_id in normalized}
    active: Set[str] = set()

    for raw_part in aliases_str.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if "-" in part and all(tok.strip().isdigit() for tok in part.split("-", 1)):
            start_str, end_str = part.split("-", 1)
            start, end = int(start_str.strip()), int(end_str.strip())
            for idx, dag_id in normalized:
                if start <= idx <= end:
                    active.add(dag_id)
        elif part.isdigit():
            target_idx = int(part)
            if target_idx in idx_to_id:
                active.add(idx_to_id[target_idx])
        else:
            if part in valid_ids:
                active.add(part)
            else:
                print(f"⚠️ Warning: Stage '{part}' not found in DAG execution_order.")
    return active


def generate_override_file(
    active_aliases: Set[str],
    execution_order: List[Any],
    ini_dir_name: str = "ini",
    override_dir: Optional[Path] = None
) -> Path:
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-35] Non-destructive INI Override Generator.
    Never modifies config/ini/*.ini (immutable SSOT).
    Writes a timestamped override/ISO_YYYYMMDDTHHMMSS_override.ini file:
    - Case A (all DAG stages selected): Creates an empty file to neutralize prior overrides.
    - Case B (partial selection): Emits [stage_id] sections with enabled = true/false,
      plus load_<dep>_current_run and fallback_<dep>_* keys for active stages.
    """
    target_override_dir = override_dir if override_dir is not None else Path("override")
    target_override_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    override_path = target_override_dir / f"ISO_{timestamp}_override.ini"

    normalized = _normalize_execution_order(execution_order)
    valid_ids = [dag_id for _, dag_id in normalized]

    if valid_ids and set(valid_ids).issubset(active_aliases):
        override_path.write_text("", encoding="utf-8")
        return override_path

    base_config = load_config(ini_dir_name=ini_dir_name, apply_override=False)
    sections_blocks: List[str] = []

    for _, dag_id in normalized:
        is_active = dag_id in active_aliases
        block_lines = [f"[{dag_id}]"]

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

                for fb_suffix in ("run_id", "dir"):
                    fb_key = f"{dag_id}.fallback_{dep_id}_{fb_suffix}"
                    if fb_key in base_config:
                        block_lines.append(f"fallback_{dep_id}_{fb_suffix} = {base_config[fb_key]}")

            stage_fb_key = f"{dag_id}.fallback_dir"
            if stage_fb_key in base_config:
                block_lines.append(f"fallback_dir = {base_config[stage_fb_key]}")

        sections_blocks.append("\n".join(block_lines))

    override_path.write_text("\n\n".join(sections_blocks) + "\n", encoding="utf-8")
    return override_path


def update_ini_files(
    active_aliases: Set[str],
    execution_order: List[Any],
    ini_dir_name: str = "ini",
    override_dir: Optional[Path] = None
) -> Path:
    """
    Backward-compatible alias delegating strictly to generate_override_file.
    """
    return generate_override_file(
        active_aliases=active_aliases,
        execution_order=execution_order,
        ini_dir_name=ini_dir_name,
        override_dir=override_dir
    )


def print_audit(
    execution_order: List[Any],
    ini_dir_name: str = "ini",
    override_dir: Optional[Path] = None
) -> None:
    """
    [TOOL-DEVEX-01] Reloads the merged configuration (config/ini/*.ini + latest override/*_override.ini)
    and prints a structured Visual Audit based on the DAG.
    """
    print("\n==================================================")
    print("🔍 DEVEX CLI: DAG CONFIGURATION AUDIT")
    print("==================================================")

    latest_override = get_latest_override_file(override_dir)
    if latest_override is not None:
        is_empty = latest_override.stat().st_size == 0
        mode_label = "EMPTY (Full DAG Default)" if is_empty else "PARTIAL / CUSTOM OVERRIDE"
        print(f"Active Override: {latest_override.as_posix()} [{mode_label}]")
    else:
        print("Active Override: NONE (Default SSOT config/ini/*.ini)")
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
    parser.add_argument(
        "--aliases",
        type=str,
        required=True,
        help="DAG idx values/ranges or primary key ids to activate (e.g., '10', '10-33', 'build_entity_store,qa')"
    )
    args = parser.parse_args()

    base_cfg = load_config(apply_override=False)
    try:
        exec_order = base_cfg["dag.execution_order"]
    except KeyError as e:
        raise KeyError(
            "[GLOBAL-ARC-25] Strict Config Enforcement: Missing 'dag.execution_order' in global configuration."
        ) from e

    active_ids = parse_aliases(args.aliases, exec_order)
    created_override = generate_override_file(active_ids, exec_order)
    print(f"✅ Override file generated: {created_override.as_posix()}")
    print_audit(exec_order)