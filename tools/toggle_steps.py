# tools/toggle_steps.py
# VERSION ID: 05

import re
import argparse
import sys
from pathlib import Path
from typing import Set

# Enforce local package resolution to utilize the existing configuration engine
sys.path.append(str(Path(__file__).parent.parent))
from config.settings import load_config

def parse_steps(steps_str: str) -> Set[int]:
    """
    [TOOL-DEVEX-01] Parses a string of steps (e.g., '1', '0-2', '1,4-5') into a set of active integers.
    """
    active: Set[int] = set()
    for part in steps_str.split(','):
        part = part.strip()
        if '-' in part:
            start, end = map(int, part.split('-'))
            active.update(range(start, end + 1))
        elif part.isdigit():
            active.add(int(part))
    return active

def update_ini_files(active_steps: Set[int]) -> None:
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
        match = re.search(r'step_(\d+)', ini_file.name)
        if not match: 
            # Catch step_99 specifically if needed, or other non-standard names
            if 'step_99' in ini_file.name:
                step_id = 99
            else:
                continue
        else:
            step_id = int(match.group(1))
            
        is_active = step_id in active_steps

        lines = ini_file.read_text(encoding='utf-8').splitlines()
        new_lines = []
        
        for line in lines:
            # 1. Update the main 'enabled' flag
            if re.match(r'^enabled\s*=', line):
                line = re.sub(r'^(enabled\s*=\s*)(True|False)', f'\\g<1>{is_active}', line)
            
            # 2. Update dynamic routing fallback logic
            m_load = re.match(r'^load_step_(\d+)_current_run\s*=', line)
            if m_load:
                dep_step = int(m_load.group(1))
                # Fallback Logic: Requires BOTH the current step AND the dependency step to be active
                dep_active = is_active and (dep_step in active_steps)
                line = re.sub(r'^(load_step_\d+_current_run\s*=\s*)(True|False)', f'\\g<1>{dep_active}', line)
                
            new_lines.append(line)
        
        ini_file.write_text('\n'.join(new_lines) + '\n', encoding='utf-8')

def print_audit() -> None:
    """
    [TOOL-DEVEX-01] Reloads the configuration via the pipeline's native engine to verify 
    the physical files and prints a structured Visual Audit.
    """
    print("\n==================================================")
    print("🔍 DEVEX CLI: PIPELINE CONFIGURATION AUDIT")
    print("==================================================")
    
    config = load_config()
    
    for step_id in [0, 1, 2, 3, 4, 5, 6, 99]:
        prefix = f"step_{step_id}"
        enabled_key = f"{prefix}.enabled"
        
        if enabled_key in config:
            status = "\033[1;92mACTIVE\033[0m" if config[enabled_key] else "\033[1;91mINACTIVE\033[0m"
            print(f"[{prefix.upper()}] {status}")
            
            for k, v in config.items():
                if k.startswith(prefix) and k.startswith(f"{prefix}.load_step_") and "current_run" in k:
                    route = "\033[1;92mCURRENT RUN\033[0m" if v else "\033[1;93mFALLBACK\033[0m"
                    
                    # Resolve fallback path display
                    fallback_key = k.replace("load_step_", "in_fallback_dir_step_").replace("_current_run", "")
                    if fallback_key not in config:
                        fallback_key = f"{prefix}.in_fallback_dir"
                        
                    # FIX: Explicit bypass of the StrictConfig .get() restriction
                    fallback_dir = config[fallback_key] if fallback_key in config else "UNKNOWN"
                    
                    if not v:
                        fallback_path = Path(fallback_dir)
                        # Physical verification of the fallback directory and its contents
                        if fallback_path.exists() and fallback_path.is_dir() and any(fallback_path.iterdir()):
                            dir_status = "\033[1;92m[✅ OK]\033[0m"
                        else:
                            dir_status = "\033[1;91m[❌ MISSING/EMPTY]\033[0m"
                            
                        route += f" ({fallback_dir}) {dir_status}"
                        
                    print(f"   -> {k.split('.')[1]}: {route}")
                    
    print("==================================================\n")

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="DevEx CLI: Toggle ETL Steps Dynamically")
    parser.add_argument('--steps', type=str, required=True, help="Steps to activate (e.g., '1', '0-2', '1,4-5')")
    args = parser.parse_args()
    
    active_steps = parse_steps(args.steps)
    update_ini_files(active_steps)
    print_audit()