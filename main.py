# main.py
import os
import sys
import shutil
import logging
import time
import re
from datetime import datetime

# [GLOBAL-CFG-1] Direct Python import of the configuration
from config.settings import CONFIG
from steps.step_0 import run_step_0
from steps.step_1 import run_step_1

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
    Colors the time, log level, and module name distinctively.
    """
    def format(self, record):
        # Time in dim gray
        time_str = f"\033[90m{self.formatTime(record, self.datefmt)}\033[0m"
        
        # Dynamic color for level (Cyan for INFO, Yellow for WARN, Red for ERROR)
        if record.levelno >= logging.ERROR:
            level_str = f"\033[1;91m{record.levelname:<8}\033[0m"
        elif record.levelno >= logging.WARNING:
            level_str = f"\033[1;93m{record.levelname:<8}\033[0m"
        else:
            level_str = f"\033[1;96m{record.levelname:<8}\033[0m"
            
        # Module name in magenta
        name_str = f"\033[35m{record.name:<15}\033[0m"
        
        # Assemble message (allowing inner ANSI codes to pass through)
        msg = record.getMessage()
        full_log = f"{time_str} | {level_str} | {name_str} | {msg}"
        
        # Handle exceptions nicely in red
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
            
        # Strip ANSI escape sequences using regex for the file output
        return re.sub(r'\x1b\[[0-9;]*m', '', raw_log)

# --- Global Logger Initialization ---
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Clear default handlers to avoid duplicates
for handler in logger.handlers[:]:
    logger.removeHandler(handler)

# Setup colorful console handler
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(ColorConsoleFormatter())
logger.addHandler(console_handler)

main_logger = logging.getLogger("main")

def setup_run_logger(run_dir: str) -> None:
    """Redirects a clean (colorless) copy of the logs into the current run folder."""
    log_path = os.path.join(run_dir, "execution.log")
    file_handler = logging.FileHandler(log_path, mode='w', encoding='utf-8')
    file_handler.setFormatter(StripANSIFormatter())
    logging.getLogger().addHandler(file_handler)

def freeze_run_artifacts(run_dir: str) -> None:
    """Copies execution scripts and configuration into the run folder for traceability."""
    config_src = "config/settings.py"
    if os.path.exists(config_src):
        shutil.copy(config_src, os.path.join(run_dir, "settings.py"))
        
    filter_src = CONFIG.get("global.filter_script_path", "core/filters.py")
    if os.path.exists(filter_src):
        shutil.copy(filter_src, os.path.join(run_dir, os.path.basename(filter_src)))

def format_bool(val: bool) -> str:
    """Helper to format boolean variables with distinct symbols AND colors."""
    return f"{COLOR_GREEN}✔ True{COLOR_RESET}" if val else f"{COLOR_RED}✖ False{COLOR_RESET}"

def display_execution_plan(run_id: str, run_dir: str):
    """Prints the structured Execution Plan header."""
    main_logger.info("==================================================")
    main_logger.info(f"🚀 {COLOR_BOLD_YELLOW}STARTING GEO ETL PIPELINE{COLOR_RESET}")
    main_logger.info("==================================================")
    main_logger.info(f"Run ID: {COLOR_CYAN}{run_id}{COLOR_RESET}")
    main_logger.info(f"Environment frozen in: {COLOR_CYAN}{run_dir}{COLOR_RESET}")
    main_logger.info("")
    main_logger.info("Pipeline Execution Plan:")
    
    s0_enabled = CONFIG.get("step_0.enabled", False)
    s0_status = f"{COLOR_GREEN}🟢 ENABLED{COLOR_RESET}" if s0_enabled else f"{COLOR_RED}🔴 DISABLED{COLOR_RESET}"
    main_logger.info(f"   - Step 0 (Extract Overture Maps): {s0_status}")
    if s0_enabled:
        bld = format_bool(CONFIG.get('step_0.buildings', False))
        plc = format_bool(CONFIG.get('step_0.places', False))
        trp = format_bool(CONFIG.get('step_0.transportation', False))
        main_logger.info(f"       -> Buildings: {bld} | Places: {plc} | Transportation: {trp}")

    s1_enabled = CONFIG.get("step_1.enabled", False)
    s1_status = f"{COLOR_GREEN}🟢 ENABLED{COLOR_RESET}" if s1_enabled else f"{COLOR_RED}🔴 DISABLED{COLOR_RESET}"
    main_logger.info(f"   - Step 1 (Process & Filter):      {s1_status}")
    if s1_enabled:
        bld = format_bool(CONFIG.get('step_1.buildings', False))
        plc = format_bool(CONFIG.get('step_1.places', False))
        trp = format_bool(CONFIG.get('step_1.transportation', False))
        main_logger.info(f"       -> Buildings: {bld} | Places: {plc} | Transportation: {trp}")
        
    main_logger.info("==================================================")

def main() -> None:
    """
    [GLOBAL-DOC-1] Orchestrates the ETL pipeline, handles logging, and times the execution.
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
        if CONFIG.get("step_0.enabled", False):
            main_logger.info("")
            main_logger.info(f"{COLOR_BOLD_YELLOW}⚙️  --- [ STEP 0: RAW NETWORK DOWNLOAD ] --- ⚙️{COLOR_RESET}")
            run_step_0(CONFIG, run_dir)
        
        if CONFIG.get("step_1.enabled", False):
            main_logger.info("")
            main_logger.info(f"{COLOR_BOLD_YELLOW}🧠 --- [ STEP 1: SPATIAL & SEMANTIC PROCESSING ] --- 🧠{COLOR_RESET}")
            
            # --- DATA ROUTING LOGIC ---
            if CONFIG.get("step_1.load_step_0_current_run", True):
                CONFIG["step_1.input_dir"] = os.path.join(run_dir, "step_0")
                main_logger.info(f"🔗 Data Routing: Reading Step 0 data from CURRENT RUN -> {COLOR_CYAN}{CONFIG['step_1.input_dir']}{COLOR_RESET}")
            else:
                CONFIG["step_1.input_dir"] = CONFIG.get("step_1.in_fallback_dir")
                main_logger.info(f"🔗 Data Routing: Reading Step 0 data from FALLBACK DIR -> {COLOR_CYAN}{CONFIG['step_1.input_dir']}{COLOR_RESET}")
            
            run_step_1(CONFIG, run_dir)
            
        elapsed_time = time.time() - start_time
        main_logger.info("")
        main_logger.info(f"🎉 {COLOR_GREEN}ETL PIPELINE FINISHED{COLOR_RESET} (Time: {elapsed_time:.2f}s)")
        
    except Exception as e:
        elapsed_time = time.time() - start_time
        main_logger.error("")
        main_logger.error(f"❌ {COLOR_RED}ETL PIPELINE ABORTED CRITICALLY{COLOR_RESET} (Time: {elapsed_time:.2f}s)")
        main_logger.error(f"Reason: {str(e)}")
        raise e

if __name__ == "__main__":
    main()