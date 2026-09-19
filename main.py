# main.py
# VERSION ID: P4Y2H
import os
import sys
import shutil
import logging
import time
import re
from datetime import datetime

# [GLOBAL-CFG-1] Direct Python import of the configuration (via the INI bridge)
from config.settings import CONFIG
from steps.step_0 import run_step_0
from steps.step_1 import run_step_1
from steps.step_2 import run_step_2
from steps.step_3 import run_step_3
from steps.step_4 import run_step_4
from steps.step_99 import run_step_99

# [GLOBAL-ARC-12] The 15 Overture Maps v1.18 schemas
from config.settings import CONFIG, OVERTURE_SCHEMAS
from core.engine import clean_temp_spill

# ANSI Color Codes for Console Highlights
COLOR_GREEN = "\033[92m"
COLOR_RED = "\033[91m"
COLOR_CYAN = "\033[96m"
COLOR_YELLOW = "\033[93m"
COLOR_MAGENTA = "\033[95m"
COLOR_BOLD_YELLOW = "\033[1;93m"
COLOR_RESET = "\033[0m"


class ColorConsoleFormatter(logging.Formatter):
    """
    [GLOBAL-ARC-4] Custom console formatter for beautiful, colorful logs.
    """
    def format(self, record):
        time_str = f"\033[90m{self.formatTime(record, self.datefmt)}\033[0m"
        
        if record.levelno >= logging.ERROR:
            level_str = f"\033[1;91m{record.levelname:<8}\033[0m"
        elif record.levelno >= logging.WARNING:
            level_str = f"\033[1;93m{record.levelname:<8}\033[0m"
        else:
            level_str = f"\033[1;96m{record.levelname:<8}\033[0m"
            
        name_str = f"\033[35m{record.name:<15}\033[0m"
        msg = record.getMessage()
        full_log = f"{time_str} | {level_str} | {name_str} | {msg}"
        
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = self.formatException(record.exc_info)
            full_log += f"\n\033[91m{record.exc_text}\033[0m"
            
        return full_log

class StripANSIFormatter(logging.Formatter):
    """
    [GLOBAL-ARC-4] Formatter that strips ANSI color codes to ensure clean text log files.
    """
    def format(self, record):
        time_str = self.formatTime(record, self.datefmt)
        level_str = f"{record.levelname:<8}"
        name_str = f"{record.name:<15}"
        
        msg = record.getMessage()
        raw_log = f"{time_str} | {level_str} | {name_str} | {msg}"
        
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = self.formatException(record.exc_info)
            raw_log += f"\n{record.exc_text}"
            
        return re.sub(r'\x1b\[[0-9;]*m', '', raw_log)

# --- Global Logger Initialization ---
logger = logging.getLogger()
logger.setLevel(logging.INFO)

for handler in logger.handlers[:]:
    logger.removeHandler(handler)

console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(ColorConsoleFormatter())
logger.addHandler(console_handler)

main_logger = logging.getLogger("main")

def setup_run_logger(run_dir: str) -> None:
    log_path = os.path.join(run_dir, "execution.log")
    file_handler = logging.FileHandler(log_path, mode='w', encoding='utf-8')
    file_handler.setFormatter(StripANSIFormatter())
    logging.getLogger().addHandler(file_handler)

def freeze_run_artifacts(run_dir: str) -> None:
    """
    [GLOBAL-ARC-4] Freezes configuration and scripts to guarantee exact reproducibility of the Run.
    """
    config_ini = "config/settings.ini"
    if os.path.exists(config_ini):
        shutil.copy(config_ini, os.path.join(run_dir, "settings.ini"))
        
    config_src = "config/settings.py"
    if os.path.exists(config_src):
        shutil.copy(config_src, os.path.join(run_dir, "settings.py"))
        
    filter_src = CONFIG.get("global.filter_script_path", "core/filters.py")
    if os.path.exists(filter_src):
        shutil.copy(filter_src, os.path.join(run_dir, os.path.basename(filter_src)))

def display_global_execution_plan(run_id: str, run_dir: str):
    """
    Displays strictly the global execution parameters upfront.
    """
    main_logger.info("==================================================")
    main_logger.info(f"🚀 {COLOR_BOLD_YELLOW}STARTING GEO ETL PIPELINE (v0.26 Data-Driven){COLOR_RESET}")
    main_logger.info("==================================================")
    main_logger.info(f"Run ID: {COLOR_CYAN}{run_id}{COLOR_RESET}")
    main_logger.info(f"Environment frozen in: {COLOR_CYAN}{run_dir}{COLOR_RESET}")
    main_logger.info(f"Engine Mode: {COLOR_MAGENTA}{CONFIG.get('engine.mode', 'memory').upper()}{COLOR_RESET}")
    main_logger.info("==================================================")

def log_step_context(step_id: str, title: str, config: dict, run_dir: str, reads_from: str = None, schema_source_step: str = None):
    """
    [GLOBAL-ARC-4] Dynamically formats the Step Context in the console.
    Resolves data routing strategy (Fallback vs Current Run) and explicit schema parameters just-in-time.
    """
    main_logger.info("")
    main_logger.info(f"{COLOR_BOLD_YELLOW}{title}{COLOR_RESET}")
    
    # 1. Fallback & Routing Strategy [REG-GEN-SRC-01]
    if reads_from:
        use_current = config.get(f"{step_id}.load_step_{reads_from}_current_run", True)
        if use_current:
            config[f"{step_id}.input_dir"] = os.path.join(run_dir, f"step_{reads_from}")
            main_logger.info(f"   🔗 Routing Strategy: {COLOR_GREEN}CURRENT RUN{COLOR_RESET} -> {COLOR_CYAN}{config[f'{step_id}.input_dir']}{COLOR_RESET}")
        else:
            config[f"{step_id}.input_dir"] = config.get(f"{step_id}.in_fallback_dir")
            main_logger.info(f"   🔗 Routing Strategy: {COLOR_YELLOW}FALLBACK DIR{COLOR_RESET} -> {COLOR_CYAN}{config[f'{step_id}.input_dir']}{COLOR_RESET}")
    
    # 2. Execution parameters (Schemas)
    main_logger.info("   ⚙️ Active Schemas & Parameters:")
    schemas_found = False
    
    # Step 3 specifically inherits Step 2's enabled schemas
    target_schema_step = schema_source_step if schema_source_step else step_id
    
    for schema in OVERTURE_SCHEMAS:
        if config.get(f"{target_schema_step}.{schema}", False):
            main_logger.info(f"       -> {schema.ljust(30)} {COLOR_GREEN}✔ True{COLOR_RESET}")
            schemas_found = True
    
    # Valhalla unique parameters logic
    if step_id == "step_4":
        models = config.get("step_4.isochrone_costing_models", [])
        contours = config.get("step_4.isochrone_contours_minutes", [])
        main_logger.info(f"       -> Routing Models: {COLOR_CYAN}{models}{COLOR_RESET}")
        main_logger.info(f"       -> Time Contours:  {COLOR_CYAN}{contours} min{COLOR_RESET}")
    elif step_id == "step_99":
        main_logger.info(f"       -> Semantic Matrix:  {COLOR_CYAN}{config.get('step_99.run_semantic_matrix', True)}{COLOR_RESET}")
        main_logger.info(f"       -> Spatial Analytics: {COLOR_CYAN}{config.get('step_99.run_spatial_analytics', True)}{COLOR_RESET}")
        schemas_found = True
    elif not schemas_found:
         main_logger.info(f"       -> {COLOR_RED}No schemas activated{COLOR_RESET}")

def main() -> None:
    """
    [GLOBAL-DOC-1] Orchestrates the ETL pipeline across 5 stages (including Valhalla) + QA Automation.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Establish run identifiers and prepare logging artifacts.
    2. Display global run constants (Mode, Engine).
    3. Evaluate configuration flags and trigger pipeline steps sequentially.
    4. Inject contextual logging prior to executing individual processing steps.
    5. Trigger Post-Run QA Audits (Step 99) if enabled.
    6. Ensure strict cleanup of temp spills upon success or critical aborts.
    """
    start_time = time.time()

    timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_id = f"ISO_{timestamp}"
    base_dir = CONFIG.get("global.output_base_dir", "data/runs")
    run_dir = os.path.join(base_dir, run_id)
    os.makedirs(run_dir, exist_ok=True)
    
    setup_run_logger(run_dir)
    freeze_run_artifacts(run_dir)
    
    display_global_execution_plan(run_id, run_dir)
    
    try:
        # STEP 0
        if CONFIG.get("step_0.enabled", False):
            log_step_context("step_0", "⚙️    --- [ STEP 0: RAW NETWORK DOWNLOAD (WGS84) ] --- ⚙️", CONFIG, run_dir)
            run_step_0(CONFIG, run_dir)
        
        # STEP 1
        if CONFIG.get("step_1.enabled", False):
            # Step 1 reads from Step 0
            log_step_context("step_1", "🧬 --- [ STEP 1: H3 INDEXATION & LAMBERT 2008 CONVERSION ] --- 🧬", CONFIG, run_dir, reads_from="0")
            run_step_1(CONFIG, run_dir)

        # STEP 2
        if CONFIG.get("step_2.enabled", False):
            # Step 2 reads from Step 1
            log_step_context("step_2", "🧠 --- [ STEP 2: SEMANTIC & SPATIAL FILTERING ] --- 🧠", CONFIG, run_dir, reads_from="1")
            run_step_2(CONFIG, run_dir)

        # STEP 3
        if CONFIG.get("step_3.enabled", False):
            # Step 3 reads from Step 2, and dynamically relies on Step 2's activated schemas
            log_step_context("step_3", "✂️    --- [ STEP 3: SPATIAL CLIPPING (1-N) ] --- ✂️", CONFIG, run_dir, reads_from="2", schema_source_step="step_2")
            run_step_3(CONFIG, run_dir)

        # STEP 4 (Valhalla)
        if CONFIG.get("step_4.enabled", False):
            # Step 4 reads from Step 2
            log_step_context("step_4", "🗺️    --- [ STEP 4: VALHALLA ROUTING & ISOCHRONES ] --- 🗺️", CONFIG, run_dir, reads_from="2")
            run_step_4(CONFIG, run_dir)
            
        # STEP 99 (Post-Run Quality Assurance)
        if CONFIG.get("step_99.enabled", False):
            log_step_context("step_99", "🔬    --- [ STEP 99: POST-RUN QUALITY ASSURANCE ] --- 🔬", CONFIG, run_dir)
            run_step_99(CONFIG, run_dir)
            
        # Clean Temp Spill-to-Disk folders to free up disk space
        clean_temp_spill(CONFIG)

        elapsed_time = time.time() - start_time
        main_logger.info("")
        main_logger.info(f"🎉 {COLOR_GREEN}ETL PIPELINE FINISHED{COLOR_RESET} (Time: {elapsed_time:.2f}s)")
        
    except Exception as e:
        elapsed_time = time.time() - start_time
        clean_temp_spill(CONFIG) # Ensure cleanup even in case of a critical failure
        main_logger.error("")
        main_logger.error(f"❌ {COLOR_RED}ETL PIPELINE ABORTED CRITICALLY{COLOR_RESET} (Time: {elapsed_time:.2f}s)")
        main_logger.error(f"Reason: {str(e)}")
        raise e

if __name__ == "__main__":
    main()
