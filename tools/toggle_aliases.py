# tools/toggle_aliases.py
# VERSION ID: 08

import re
import argparse
import sys
from pathlib import Path
from typing import Set, List

# Enforce local package resolution to utilize the existing configuration engine
sys.path.append(str(Path(__file__).parent.parent))
from config.settings import load_config

def parse_aliases(aliases_str: str, execution_order: List[str]) -> Set[str]:
    """
    [TOOL-DEVEX-01] Parses a string of aliases into a set of active alias names.
    Supports index ranges (e.g., '0-2'), specific indices ('1,4'), or direct alias names.
    """
    active: Set[str] = set()
    for part in aliases_str.split(','):
        part = part.strip()
        if '-' in part:
            start, end = map(int, part.split('-'))
            for i in range(start, end + 1):
                if i < len(execution_order):
                    active.add(execution_order[i])
        elif part.isdigit():
            idx = int(part)
            if idx < len(execution_order):
                active.add(execution_order[idx])
        else:
            if part in execution_order:
                active.add(part)
            else:
                print(f"⚠️ Warning: Alias '{part}' not found in DAG execution_order.")
    return active

def update_ini_files(active_aliases: Set[str], execution_order: List[str]) -> None:
    """
    [TOOL-DEVEX-01] Safely rewrites boolean flags in INI fragments line-by-line using regex
    to absolutely preserve inline comments and manual formatting.
    [GLOBAL-ARC-35] Strictly replaces manual INI editing to prevent routing errors.
    """
    ini_dir = Path('config/ini')
    if not ini_dir.exists():
        print(f"❌ Error: Directory {ini_dir.as_posix()} not found.")
        sys.exit(1)
        
    for ini_file in sorted(ini_dir.glob('*.ini')):
        lines = ini_file.read_text(encoding='utf-8').splitlines()
        new_lines = []
        current_section = None
        
        for line in lines:
            m_section = re.match(r'^\[([a-zA-Z0-9_]+)\]', line)
            if m_section:
                current_section = m_section.group(1)
                
            if current_section in execution_order:
                is_active = current_section in active_aliases
                
                # 1. Update the main 'enabled' flag
                if re.match(r'^enabled\s*=', line):
                    line = re.sub(r'^(enabled\s*=\s*)(True|False)', f'\\g<1>{is_active}', line)
                
                # 2. Update dynamic routing fallback logic (load_DEP_current_run)
                m_load = re.match(r'^load_([a-zA-Z0-9_]+)_current_run\s*=', line)
                if m_load:
                    dep_alias = m_load.group(1)
                    # Fallback Logic: Requires BOTH the current step AND the dependency step to be active
                    dep_active = is_active and (dep_alias in active_aliases)
                    line = re.sub(r'^(load_[a-zA-Z0-9_]+_current_run\s*=\s*)(True|False)', f'\\g<1>{dep_active}', line)
                    
            new_lines.append(line)
        
        ini_file.write_text('\n'.join(new_lines) + '\n', encoding='utf-8')

def print_audit(execution_order: List[str]) -> None:
    """
    [TOOL-DEVEX-01] Reloads the configuration via the pipeline's native engine to verify 
    the physical files and prints a structured Visual Audit based on the DAG.
    """
    print("\n==================================================")
    print("🔍 DEVEX CLI: DAG CONFIGURATION AUDIT")
    print("==================================================")
    
    config = load_config()
    
    for alias in execution_order:
        enabled_key = f"{alias}.enabled"
        
        if enabled_key in config:
            status = "\033[1;92mACTIVE\033[0m" if config[enabled_key] else "\033[1;91mINACTIVE\033[0m"
            print(f"[{alias.upper()}] {status}")
            
            for k, v in config.items():
                if k.startswith(f"{alias}.load_") and "current_run" in k:
                    route = "\033[1;92mCURRENT RUN\033[0m" if v else "\033[1;93mFALLBACK\033[0m"
                    
                    # Resolve fallback path display
                    dep_name = k.replace(f"{alias}.load_", "").replace("_current_run", "")
                    fallback_key = f"{dep_name}.fallback_dir"
                    
                    if fallback_key not in config:
                        # Rétrocompatibilité INI
                        fallback_key = f"{alias}.in_fallback_dir_{dep_name}"
                        if fallback_key not in config:
                            fallback_key = f"{alias}.in_fallback_dir"
                            
                    fallback_dir = config[fallback_key] if fallback_key in config else "UNKNOWN"
                    
                    if not v:
                        fallback_path = Path(fallback_dir)
                        if fallback_path.exists() and fallback_path.is_dir() and any(fallback_path.iterdir()):
                            dir_status = "\033[1;92m[✅ OK]\033[0m"
                        else:
                            dir_status = "\033[1;91m[❌ MISSING/EMPTY]\033[0m"
                            
                        route += f" ({fallback_dir}) {dir_status}"
                        
                    print(f"   -> {dep_name}: {route}")
                    
    print("==================================================\n")

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="DevEx CLI: Toggle ETL DAG Aliases Dynamically")
    parser.add_argument('--aliases', type=str, required=True, help="Aliases or indices to activate (e.g., '1', '0-2', 'alias_indexing')")
    args = parser.parse_args()
    
    config = load_config()
    # [GLOBAL-ARC-25] Strict lookup replacement for .get()
    try:
        exec_order = config["dag.execution_order"]
    except KeyError as e:
        raise KeyError("[GLOBAL-ARC-25] Strict Config Enforcement: Missing 'dag.execution_order' in global configuration.") from e
    
    active_aliases = parse_aliases(args.aliases, exec_order)
    update_ini_files(active_aliases, exec_order)
    print_audit(exec_order)