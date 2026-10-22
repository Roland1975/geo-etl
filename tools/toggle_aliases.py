# tools/toggle_aliases.py
# VERSION ID: 15

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Set, List, Any, Tuple, Optional

sys.path.append(str(Path(__file__).parent.parent))
from config.settings import CONFIG, load_config, get_latest_override_file
from core.utils_logging_cli import format_dag_routing_lines


def _normalize_execution_order(execution_order: List[Any]) -> List[Tuple[int, str]]:
    """
    [TOOL-DEVEX-01] Extracts (idx, id) pairs from dag.execution_order.
    Evaluates explicit 'idx' (base 10) and immutable primary key 'id' dictionaries.
    """
    return [
        (int(entry["idx"]), str(entry["id"])) if isinstance(entry, dict) else (pos, str(entry))
        for pos, entry in enumerate(execution_order)
    ]


def parse_aliases(aliases_str: str, execution_order: List[Any]) -> Set[str]:
    """
    [TOOL-DEVEX-01] Parses a selector string into a set of active DAG primary key 'id's.
    Supports 'idx' ranges (e.g., '10-33'), unit 'idx' values ('10,31'), or explicit 'id' names ('build_entity_store').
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
            active.update(dag_id for idx, dag_id in normalized if start <= idx <= end)
        elif part.isdigit():
            target_idx = int(part)
            if target_idx in idx_to_id:
                active.add(idx_to_id[target_idx])
        elif part in valid_ids:
            active.add(part)
        else:
            print(f"⚠️ Warning: Stage '{part}' not found in DAG execution_order.")
    return active


def _resolve_override_param(override_val: Optional[str], key: str, base_cfg: Any, fallback: str) -> str:
    if override_val:
        return override_val
    if key in base_cfg:
        return str(base_cfg[key])
    if key in CONFIG:
        return str(CONFIG[key])
    return fallback


def generate_override_file(
    active_aliases: Set[str],
    execution_order: List[Any],
    ini_dir_name: str = "ini",
    override_dir: Optional[Path] = None,
    toi_override: Optional[str] = None,
    dataset_override: Optional[str] = None
) -> Path:
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-35] Non-destructive INI Override Generator.
    Never modifies config/ini/*.ini (immutable SSOT).
    Systematically stamps the 2-line header, [global] active_toi, and
    [ingest_overture_transit] overture_source_dataset into every generated override file.
    """
    target_override_dir = override_dir if override_dir is not None else Path("override")
    target_override_dir.mkdir(parents=True, exist_ok=True)
    override_path = target_override_dir / f"ISO_{datetime.now().strftime('%Y%m%d%H%M%S')}_override.ini"
    header_block = f"; {override_path.as_posix()}\n; VERSION ID: 01"

    base_config = load_config(ini_dir_name=ini_dir_name, apply_override=False)
    resolved_toi = _resolve_override_param(toi_override, "global.active_toi", base_config, "uccle_churchill")
    resolved_dataset = _resolve_override_param(
        dataset_override, "ingest_overture_transit.overture_source_dataset", base_config, resolved_toi
    )

    normalized = _normalize_execution_order(execution_order)
    valid_ids = [dag_id for _, dag_id in normalized]
    sections_blocks: List[str] = [header_block, f"[global]\nactive_toi = {resolved_toi}"]

    if valid_ids and set(valid_ids).issubset(active_aliases):
        sections_blocks.append(f"[ingest_overture_transit]\noverture_source_dataset = {resolved_dataset}")
        override_path.write_text("\n\n".join(sections_blocks) + "\n", encoding="utf-8")
        return override_path

    has_ingest_section = False
    for _, dag_id in normalized:
        is_active = dag_id in active_aliases
        block_lines = [f"[{dag_id}]"]
        if dag_id == "ingest_overture_transit":
            has_ingest_section = True
            block_lines.append(f"overture_source_dataset = {resolved_dataset}")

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
                block_lines.append(f"load_{dep_id}_current_run = {'true' if dep_id in active_aliases else 'false'}")
                for fb_suffix in ("run_id", "dir"):
                    fb_key = f"{dag_id}.fallback_{dep_id}_{fb_suffix}"
                    if fb_key in base_config:
                        block_lines.append(f"fallback_{dep_id}_{fb_suffix} = {base_config[fb_key]}")

            stage_fb_key = f"{dag_id}.fallback_dir"
            if stage_fb_key in base_config:
                block_lines.append(f"fallback_dir = {base_config[stage_fb_key]}")

        sections_blocks.append("\n".join(block_lines))

    if not has_ingest_section:
        sections_blocks.insert(2, f"[ingest_overture_transit]\noverture_source_dataset = {resolved_dataset}")

    override_path.write_text("\n\n".join(sections_blocks) + "\n", encoding="utf-8")
    return override_path


def update_ini_files(
    active_aliases: Set[str],
    execution_order: List[Any],
    ini_dir_name: str = "ini",
    override_dir: Optional[Path] = None,
    toi_override: Optional[str] = None,
    dataset_override: Optional[str] = None
) -> Path:
    return generate_override_file(
        active_aliases=active_aliases,
        execution_order=execution_order,
        ini_dir_name=ini_dir_name,
        override_dir=override_dir,
        toi_override=toi_override,
        dataset_override=dataset_override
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
    parser.add_argument("--toi", type=str, default=None, help="Optional global.active_toi override")
    parser.add_argument("--dataset", type=str, default=None, help="Optional overture_source_dataset override")
    args = parser.parse_args()

    base_cfg = load_config(apply_override=False)
    exec_order = base_cfg["dag.execution_order"]
    active_ids = parse_aliases(args.aliases, exec_order)
    created_override = generate_override_file(active_ids, exec_order, toi_override=args.toi, dataset_override=args.dataset)
    print(f"✅ Override file generated: {created_override.as_posix()}")
    print_audit(exec_order)