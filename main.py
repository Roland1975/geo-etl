# main.py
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
    # Freeze the INI settings file
    config_ini = "config/settings.ini"
    if os.path.exists(config_ini):
        shutil.copy(config_ini, os.path.join(run_dir, "settings.ini"))
        
    # Freeze the Python bridge just in case
    config_src = "config/settings.py"
    if os.path.exists(config_src):
        shutil.copy(config_src, os.path.join(run_dir, "settings.py"))
        
    filter_src = CONFIG.get("global.filter_script_path", "core/filters.py")
    if os.path.exists(filter_src):
        shutil.copy(filter_src, os.path.join(run_dir, os.path.basename(filter_src)))

def format_bool(val: bool) -> str:
    return f"{COLOR_GREEN}✔ True{COLOR_RESET}" if val else f"{COLOR_RED}✖ False{COLOR_RESET}"

def display_execution_plan(run_id: str, run_dir: str):
    main_logger.info("==================================================")
    main_logger.info(f"🚀 {COLOR_BOLD_YELLOW}STARTING GEO ETL PIPELINE{COLOR_RESET}")
    main_logger.info("==================================================")
    main_logger.info(f"Run ID: {COLOR_CYAN}{run_id}{COLOR_RESET}")
    main_logger.info(f"Environment frozen in: {COLOR_CYAN}{run_dir}{COLOR_RESET}")
    main_logger.info(f"Engine Mode: {COLOR_MAGENTA}{CONFIG.get('engine.mode', 'memory').upper()}{COLOR_RESET}")
    main_logger.info("")
    main_logger.info("Pipeline Execution Plan:")
    
    s0_enabled = CONFIG.get("step_0.enabled", False)
    s0_status = f"{COLOR_GREEN}🟢 ENABLED{COLOR_RESET}" if s0_enabled else f"{COLOR_RED}🔴 DISABLED{COLOR_RESET}"
    main_logger.info(f"   - Step 0 (Extract WGS84):           {s0_status}")
    if s0_enabled:
        main_logger.info(f"       -> Buildings:      {format_bool(CONFIG.get('step_0.buildings', False))}")
        main_logger.info(f"       -> Places:         {format_bool(CONFIG.get('step_0.places', False))}")
        main_logger.info(f"       -> Transportation: {format_bool(CONFIG.get('step_0.transportation', False))}")

    s1_enabled = CONFIG.get("step_1.enabled", False)
    s1_status = f"{COLOR_GREEN}🟢 ENABLED{COLOR_RESET}" if s1_enabled else f"{COLOR_RED}🔴 DISABLED{COLOR_RESET}"
    main_logger.info(f"   - Step 1 (H3 & Lambert Reproject):  {s1_status}")
    if s1_enabled:
        main_logger.info(f"       -> Buildings:      {format_bool(CONFIG.get('step_1.buildings', False))}")
        main_logger.info(f"       -> Places:         {format_bool(CONFIG.get('step_1.places', False))}")
        main_logger.info(f"       -> Transportation: {format_bool(CONFIG.get('step_1.transportation', False))}")

    s2_enabled = CONFIG.get("step_2.enabled", False)
    s2_status = f"{COLOR_GREEN}🟢 ENABLED{COLOR_RESET}" if s2_enabled else f"{COLOR_RED}🔴 DISABLED{COLOR_RESET}"
    main_logger.info(f"   - Step 2 (Semantic Filtering):      {s2_status}")
    if s2_enabled:
        main_logger.info(f"       -> Buildings:      {format_bool(CONFIG.get('step_2.buildings', False))}")
        main_logger.info(f"       -> Places:         {format_bool(CONFIG.get('step_2.places', False))}")
        main_logger.info(f"       -> Transportation: {format_bool(CONFIG.get('step_2.transportation', False))}")

    s3_enabled = CONFIG.get("step_3.enabled", False)
    s3_status = f"{COLOR_GREEN}🟢 ENABLED{COLOR_RESET}" if s3_enabled else f"{COLOR_RED}🔴 DISABLED{COLOR_RESET}"
    main_logger.info(f"   - Step 3 (Spatial Clipping 1-N):    {s3_status}")
        
    main_logger.info("==================================================")

def main() -> None:
    """
    [GLOBAL-DOC-1] Orchestrates the ETL pipeline across 4 stages.
    """
    start_time = time.time()

    timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_id = f"ISO_{timestamp}"
    base_dir = CONFIG.get("global.output_base_dir", "data/runs")
    run_dir = os.path.join(base_dir, run_id)
    os.makedirs(run_dir, exist_ok=True)
    
    setup_run_logger(run_dir)
    freeze_run_artifacts(run_dir)
    
    display_execution_plan(run_id, run_dir)
    
    try:
        # STEP 0
        if CONFIG.get("step_0.enabled", False):
            main_logger.info("")
            main_logger.info(f"{COLOR_BOLD_YELLOW}⚙️  --- [ STEP 0: RAW NETWORK DOWNLOAD (WGS84) ] --- ⚙️{COLOR_RESET}")
            run_step_0(CONFIG, run_dir)
        
        # STEP 1
        if CONFIG.get("step_1.enabled", False):
            main_logger.info("")
            main_logger.info(f"{COLOR_BOLD_YELLOW}🧊 --- [ STEP 1: H3 INDEXATION & LAMBERT 2008 CONVERSION ] --- 🧊{COLOR_RESET}")
            
            if CONFIG.get("step_1.load_step_0_current_run", True):
                CONFIG["step_1.input_dir"] = os.path.join(run_dir, "step_0")
                main_logger.info(f"🔗 Routing: Reading Step 0 data from CURRENT RUN -> {COLOR_CYAN}{CONFIG['step_1.input_dir']}{COLOR_RESET}")
            else:
                CONFIG["step_1.input_dir"] = CONFIG.get("step_1.in_fallback_dir")
                main_logger.info(f"🔗 Routing: Reading Step 0 data from FALLBACK DIR -> {COLOR_CYAN}{CONFIG['step_1.input_dir']}{COLOR_RESET}")
            
            run_step_1(CONFIG, run_dir)

        # STEP 2
        if CONFIG.get("step_2.enabled", False):
            main_logger.info("")
            main_logger.info(f"{COLOR_BOLD_YELLOW}🧠 --- [ STEP 2: SEMANTIC & SPATIAL FILTERING ] --- 🧠{COLOR_RESET}")
            
            if CONFIG.get("step_2.load_step_1_current_run", True):
                CONFIG["step_2.input_dir"] = os.path.join(run_dir, "step_1")
                main_logger.info(f"🔗 Routing: Reading Step 1 data from CURRENT RUN -> {COLOR_CYAN}{CONFIG['step_2.input_dir']}{COLOR_RESET}")
            else:
                CONFIG["step_2.input_dir"] = CONFIG.get("step_2.in_fallback_dir")
                main_logger.info(f"🔗 Routing: Reading Step 1 data from FALLBACK DIR -> {COLOR_CYAN}{CONFIG['step_2.input_dir']}{COLOR_RESET}")
            
            run_step_2(CONFIG, run_dir)

        # STEP 3
        if CONFIG.get("step_3.enabled", False):
            main_logger.info("")
            main_logger.info(f"{COLOR_BOLD_YELLOW}✂️  --- [ STEP 3: SPATIAL CLIPPING (1-N) ] --- ✂️{COLOR_RESET}")
            
            if CONFIG.get("step_3.load_step_2_current_run", True):
                CONFIG["step_3.input_dir"] = os.path.join(run_dir, "step_2")
                main_logger.info(f"🔗 Routing: Reading Step 2 data from CURRENT RUN -> {COLOR_CYAN}{CONFIG['step_3.input_dir']}{COLOR_RESET}")
            else:
                CONFIG["step_3.input_dir"] = CONFIG.get("step_3.in_fallback_dir")
                main_logger.info(f"🔗 Routing: Reading Step 2 data from FALLBACK DIR -> {COLOR_CYAN}{CONFIG['step_3.input_dir']}{COLOR_RESET}")
            
            run_step_3(CONFIG, run_dir)
            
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