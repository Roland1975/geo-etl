# tools/toggle_aliases.py
# VERSION ID: 11

import re
import argparse
import sys
from pathlib import Path
from typing import Set, List, Any, Tuple

# Enforce local package resolution to utilize the existing configuration engine
sys.path.append(str(Path(__file__).parent.parent))
from config.settings import load_config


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


def update_ini_files(active_aliases: Set[str], execution_order: List[Any]) -> None:
    """
    [TOOL-DEVEX-01] Safely rewrites boolean flags in INI fragments line-by-line using regex
    to preserve comments and manual formatting.
    [GLOBAL-ARC-35] Strictly replaces manual INI editing to prevent routing errors.
    """
    ini_dir = Path("config/ini")
    if not ini_dir.exists():
        print(f"❌ Error: Directory {ini_dir.as_posix()} not found.")
        sys.exit(1)

    valid_ids = {dag_id for _, dag_id in _normalize_execution_order(execution_order)}

    for ini_file in sorted(ini_dir.glob("*.ini")):
        lines = ini_file.read_text(encoding="utf-8").splitlines()
        new_lines = []
        current_section = None

        for line in lines:
            m_section = re.match(r"^\[([a-zA-Z0-9_]+)\]", line)
            if m_section:
                current_section = m_section.group(1)

            if current_section in valid_ids:
                is_active = current_section in active_aliases

                # 1. Update the main 'enabled' flag
                if re.match(r"^enabled\s*=", line):
                    line = re.sub(r"^(enabled\s*=\s*)(True|False)", f"\\g<1>{is_active}", line)

                # 2. Update dynamic routing fallback logic (load_DEP_current_run)
                m_load = re.match(r"^load_([a-zA-Z0-9_]+)_current_run\s*=", line)
                if m_load:
                    dep_id = m_load.group(1)
                    dep_active = is_active and (dep_id in active_aliases)
                    line = re.sub(
                        r"^(load_[a-zA-Z0-9_]+_current_run\s*=\s*)(True|False)",
                        f"\\g<1>{dep_active}",
                        line
                    )

            new_lines.append(line)

        ini_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def print_audit(execution_order: List[Any]) -> None:
    """
    [TOOL-DEVEX-01] Reloads the configuration via the pipeline's native engine to verify
    the physical files and prints a structured Visual Audit based on the DAG.
    """
    print("\n==================================================")
    print("🔍 DEVEX CLI: DAG CONFIGURATION AUDIT")
    print("==================================================")

    config = load_config()
    normalized = _normalize_execution_order(execution_order)

    for idx, dag_id in normalized:
        enabled_key = f"{dag_id}.enabled"

        if enabled_key in config:
            status = "\033[1;92mACTIVE\033[0m" if config[enabled_key] else "\033[1;91mINACTIVE\033[0m"
            print(f"[{idx:02d}] [{dag_id.upper()}] {status}")

            for k, v in config.items():
                if k.startswith(f"{dag_id}.load_") and k.endswith("_current_run"):
                    route = "\033[1;92mCURRENT RUN\033[0m" if v else "\033[1;93mFALLBACK\033[0m"

                    dep_name = k.replace(f"{dag_id}.load_", "").replace("_current_run", "")
                    local_fallback_key = f"{dag_id}.fallback_{dep_name}_dir"
                    upstream_fallback_key = f"{dep_name}.fallback_dir"

                    if local_fallback_key in config:
                        fallback_dir = config[local_fallback_key]
                    elif upstream_fallback_key in config:
                        fallback_dir = config[upstream_fallback_key]
                    else:
                        fallback_dir = "UNKNOWN"

                    if not v:
                        fallback_path = Path(str(fallback_dir))
                        if fallback_path.exists() and fallback_path.is_dir() and any(fallback_path.iterdir()):
                            dir_status = "\033[1;92m[✅ OK]\033[0m"
                        else:
                            dir_status = "\033[1;91m[❌ MISSING/EMPTY]\033[0m"

                        route += f" ({fallback_dir}) {dir_status}"

                    print(f"   -> {dep_name}: {route}")

    print("==================================================\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DevEx CLI: Toggle ETL DAG Stages Dynamically")
    parser.add_argument(
        "--aliases",
        type=str,
        required=True,
        help="DAG idx values/ranges or primary key ids to activate (e.g., '10', '10-33', 'build_entity_store,qa')"
    )
    args = parser.parse_args()

    config = load_config()
    try:
        exec_order = config["dag.execution_order"]
    except KeyError as e:
        raise KeyError("[GLOBAL-ARC-25] Strict Config Enforcement: Missing 'dag.execution_order' in global configuration.") from e

    active_ids = parse_aliases(args.aliases, exec_order)
    update_ini_files(active_ids, exec_order)
    print_audit(exec_order)