# VERSION ID: MAN30
import os
import sys
import shutil
import logging
import time
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional

# [GLOBAL-CFG-1] Direct Python import of the configuration (via the INI bridge)
from config.settings import CONFIG, OVERTURE_SCHEMAS
from core.engine import clean_temp_spill
from steps.step_0 import run_step_0
from steps.step_1 import run_step_1
from steps.step_2 import run_step_2
from steps.step_3 import run_step_3
from steps.step_4 import run_step_4
from steps.step_99 import run_step_99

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
    def format(self, record: logging.LogRecord) -> str:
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
    def format(self, record: logging.LogRecord) -> str:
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

def setup_run_logger(run_dir: Path) -> None:
    log_path = run_dir / "execution.log"
    file_handler = logging.FileHandler(str(log_path), mode='w', encoding='utf-8')
    file_handler.setFormatter(StripANSIFormatter())
    logging.getLogger().addHandler(file_handler)

def freeze_run_artifacts(run_dir: Path) -> None:
    """
    [GLOBAL-ARC-4] Freezes configuration and scripts to guarantee exact reproducibility of the Run.
    """
    config_ini = Path("config/settings.ini")
    if config_ini.exists():
        shutil.copy(str(config_ini), str(run_dir / "settings.ini"))
        
    config_src = Path("config/settings.py")
    if config_src.exists():
        shutil.copy(str(config_src), str(run_dir / "settings.py"))
        
    filter_script = str(CONFIG["global.filter_script_path"])
    filter_src = Path(filter_script)
    if filter_src.exists():
        shutil.copy(str(filter_src), str(run_dir / filter_src.name))

def display_global_execution_plan(run_id: str, run_dir: Path) -> None:
    """
    Displays strictly the global execution parameters upfront.
    """
    main_logger.info("==================================================")
    main_logger.info(f"🚀 {COLOR_BOLD_YELLOW}STARTING GEO ETL PIPELINE (v0.30 Strict-Config){COLOR_RESET}")
    main_logger.info("==================================================")
    main_logger.info(f"Run ID: {COLOR_CYAN}{run_id}{COLOR_RESET}")
    main_logger.info(f"Environment frozen in: {COLOR_CYAN}{run_dir.as_posix()}{COLOR_RESET}")
    main_logger.info(f"Engine Mode: {COLOR_MAGENTA}{str(CONFIG['engine.mode']).upper()}{COLOR_RESET}")
    main_logger.info("==================================================")

def log_step_context(step_id: str, title: str, config: Dict[str, Any], run_dir: Path, reads_from: Optional[str] = None, schema_source_step: Optional[str] = None) -> None:
    """
    [GLOBAL-ARC-4] Dynamically formats the Step Context in the console.
    """
    main_logger.info("")
    main_logger.info(f"{COLOR_BOLD_YELLOW}{title}{COLOR_RESET}")
    
    # 1. Fallback & Routing Strategy [REG-GEN-SRC-01]
    if reads_from:
        use_current = bool(config[f"{step_id}.load_step_{reads_from}_current_run"])
        if use_current:
            target_path = run_dir / f"step_{reads_from}"
            config[f"{step_id}.input_dir"] = target_path.as_posix()
            main_logger.info(f"   🔗 Routing Strategy: {COLOR_GREEN}CURRENT RUN{COLOR_RESET} -> {COLOR_CYAN}{target_path.as_posix()}{COLOR_RESET}")
        else:
            fallback = str(config[f"{step_id}.in_fallback_dir"])
            config[f"{step_id}.input_dir"] = fallback
            main_logger.info(f"   🔗 Routing Strategy: {COLOR_YELLOW}FALLBACK DIR{COLOR_RESET} -> {COLOR_CYAN}{fallback}{COLOR_RESET}")
    
    # 2. Execution parameters (Schemas)
    main_logger.info("   ⚙️ Active Schemas & Parameters:")
    schemas_found = False
    
    if step_id not in ["step_4", "step_99"]:
        target_schema_step = schema_source_step if schema_source_step else step_id
        for schema in OVERTURE_SCHEMAS:
            if bool(config[f"{target_schema_step}.{schema}"]):
                main_logger.info(f"       -> {schema.ljust(30)} {COLOR_GREEN}✔ True{COLOR_RESET}")
                schemas_found = True
    
    if step_id == "step_4":
        models = config["step_4.isochrone_costing_models"]
        contours = config["step_4.isochrone_contours_minutes"]
        main_logger.info(f"       -> Routing Models: {COLOR_CYAN}{models}{COLOR_RESET}")
        main_logger.info(f"       -> Time Contours:  {COLOR_CYAN}{contours} min{COLOR_RESET}")
        schemas_found = True
    elif step_id == "step_99":
        main_logger.info(f"       -> Semantic Matrix:  {COLOR_CYAN}{config['step_99.run_semantic_matrix']}{COLOR_RESET}")
        main_logger.info(f"       -> Spatial Analytics: {COLOR_CYAN}{config['step_99.run_spatial_analytics']}{COLOR_RESET}")
        main_logger.info(f"       -> Exploration Queries: {COLOR_CYAN}{config['step_99.run_exploration_queries']}{COLOR_RESET}")
        schemas_found = True
    elif not schemas_found:
         main_logger.info(f"       -> {COLOR_RED}No schemas activated{COLOR_RESET}")

def main() -> None:
    """
    [GLOBAL-DOC-1] Orchestrates the ETL pipeline across 5 stages (including Valhalla) + QA Automation.
    """
    start_time = time.time()

    timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_id = f"ISO_{timestamp}"
    base_dir = Path(str(CONFIG["global.output_base_dir"]))
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    
    setup_run_logger(run_dir)
    freeze_run_artifacts(run_dir)
    
    display_global_execution_plan(run_id, run_dir)
    
    try:
        # STEP 0
        if bool(CONFIG["step_0.enabled"]):
            log_step_context("step_0", "⚙️    --- [ STEP 0: RAW NETWORK DOWNLOAD (WGS84) ] --- ⚙️", CONFIG, run_dir)
            run_step_0(CONFIG, run_dir)
        
        # STEP 1
        if bool(CONFIG["step_1.enabled"]):
            log_step_context("step_1", "🧬 --- [ STEP 1: H3 INDEXATION & LAMBERT 2008 CONVERSION ] --- 🧬", CONFIG, run_dir, reads_from="0")
            run_step_1(CONFIG, run_dir)

        # STEP 2
        if bool(CONFIG["step_2.enabled"]):
            log_step_context("step_2", "🧠 --- [ STEP 2: SEMANTIC & SPATIAL FILTERING ] --- 🧠", CONFIG, run_dir, reads_from="1")
            run_step_2(CONFIG, run_dir)

        # STEP 3
        if bool(CONFIG["step_3.enabled"]):
            log_step_context("step_3", "✂️    --- [ STEP 3: SPATIAL CLIPPING (1-N) ] --- ✂️", CONFIG, run_dir, reads_from="2", schema_source_step="step_2")
            run_step_3(CONFIG, run_dir)

        # STEP 4 (Valhalla)
        if bool(CONFIG["step_4.enabled"]):
            log_step_context("step_4", "🗺️    --- [ STEP 4: VALHALLA ROUTING & ISOCHRONES ] --- 🗺️", CONFIG, run_dir, reads_from="2")
            run_step_4(CONFIG, run_dir)
            
        # STEP 99 (Post-Run Quality Assurance)
        if bool(CONFIG["step_99.enabled"]):
            log_step_context("step_99", "🔬    --- [ STEP 99: POST-RUN QUALITY ASSURANCE ] --- 🔬", CONFIG, run_dir)
            run_step_99(CONFIG, run_dir)
            
        clean_temp_spill(CONFIG)

        elapsed_time = time.time() - start_time
        main_logger.info("")
        main_logger.info(f"🎉 {COLOR_GREEN}ETL PIPELINE FINISHED{COLOR_RESET} (Time: {elapsed_time:.2f}s)")
        
    except Exception as e:
        elapsed_time = time.time() - start_time
        clean_temp_spill(CONFIG)
        main_logger.error("")
        main_logger.error(f"❌ {COLOR_RED}ETL PIPELINE ABORTED CRITICALLY{COLOR_RESET} (Time: {elapsed_time:.2f}s)")
        main_logger.error(f"Reason: {str(e)}")
        raise e

if __name__ == "__main__":
    main()