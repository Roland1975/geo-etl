# main.py
# VERSION ID: MAN43
import os
import sys
import shutil
import logging
import time
import re
import configparser
import yaml
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional, Callable

# [GLOBAL-ARC-24] Mypy-compliant conditional import and type hinting
try:
    from tools.generate_docs import generate_html_docs
    _generate_docs: Optional[Callable[[Path, str], None]] = generate_html_docs
except ImportError:
    _generate_docs = None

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

def build_consolidated_yaml(source_dir: Path, array_key: str) -> Dict[str, Any]:
    """
    Dynamically reads fragmented YAML files and merges their arrays into a single dictionary.
    """
    consolidated: Dict[str, Any] = {"document": {}, array_key: []}
    if not source_dir.exists(): 
        return consolidated
        
    for yf in sorted(source_dir.glob("*.yaml")):
        with open(yf, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)
            if not data: 
                continue
                
            if "document" in data and isinstance(data["document"], dict):
                current_doc = consolidated.get("document")
                if isinstance(current_doc, dict):
                    current_doc.update(data["document"])
                    
            if array_key in data and isinstance(data[array_key], list):
                current_arr = consolidated.get(array_key)
                if isinstance(current_arr, list):
                    current_arr.extend(data[array_key])
                    
    return consolidated

def freeze_run_artifacts(run_dir: Path, config: Dict[str, Any], version: str = "v0.42") -> None:
    """
    [GLOBAL-ARC-4] Time Capsule: Freezes configuration, unifies fragmented YAMLs, 
    and triggers localized HTML documentation generation.
    """
    # 1. Unify and Freeze INI Configuration
    parser = configparser.ConfigParser()
    for flat_key, val in config.items():
        if "." in flat_key:
            section, key = flat_key.split(".", 1)
            if not parser.has_section(section):
                parser.add_section(section)
            # Maintain proper string representation for ast.literal_eval fallback
            if isinstance(val, str):
                parser.set(section, key, val)
            else:
                parser.set(section, key, str(val))
                
    with open(run_dir / "settings.ini", "w", encoding="utf-8") as f:
        parser.write(f)
        
    # Freeze Python settings logic & specific runtime scripts
    config_src = Path("config/settings.py")
    if config_src.exists():
        shutil.copy(str(config_src), str(run_dir / "settings.py"))
        
    # Strictly accessing without .get() [GLOBAL-ARC-25]
    filter_script = str(config["global.filter_script_path"])
    filter_src = Path(filter_script)
    if filter_src.exists():
        shutil.copy(str(filter_src), str(run_dir / filter_src.name))

    # 2. YAML Unification (Time Capsule)
    yaml_run_dir = run_dir / "yaml"
    yaml_run_dir.mkdir(parents=True, exist_ok=True)
    
    pipeline_data = build_consolidated_yaml(Path(f"docs/{version}/yaml/pipeline"), "steps")
    specs_data = build_consolidated_yaml(Path(f"docs/{version}/yaml/specs"), "specifications")
    
    if pipeline_data["document"] or pipeline_data["steps"]:
        with open(yaml_run_dir / "pipeline.yaml", "w", encoding="utf-8") as f:
            yaml.dump(pipeline_data, f, sort_keys=False, allow_unicode=True)
            
    if specs_data["document"] or specs_data["specifications"]:
        with open(yaml_run_dir / "specs.yaml", "w", encoding="utf-8") as f:
            yaml.dump(specs_data, f, sort_keys=False, allow_unicode=True)
            
    contracts_src = Path("config/parquet_contracts.yaml")
    if contracts_src.exists():
        shutil.copy(str(contracts_src), str(yaml_run_dir / "parquet_contracts.yaml"))

    # 3. HTML Documentation Generation within the Capsule
    if _generate_docs is not None:
        _generate_docs(run_dir, version)
    else:
        main_logger.warning("tools.generate_docs.generate_html_docs utility not found. Skipping HTML Time Capsule generation.")

def display_global_execution_plan(run_id: str, run_dir: Path) -> None:
    """
    Displays strictly the global execution parameters upfront.
    """
    main_logger.info("==================================================")
    main_logger.info(f"🚀 {COLOR_BOLD_YELLOW}STARTING GEO ETL PIPELINE{COLOR_RESET}")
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
    
    main_logger.info("   ⚙️ Active Schemas & Parameters:")
    schemas_found = False
    
    if step_id not in ["step_4", "step_99"]:
        target_schema_step = schema_source_step if schema_source_step else step_id
        for schema in OVERTURE_SCHEMAS:
            if bool(config[f"{target_schema_step}.{schema}"]):
                main_logger.info(f"       -> {schema.ljust(30)} {COLOR_GREEN}✔ True{COLOR_RESET}")
                schemas_found = True
    
    if step_id == "step_4":
        profiles = config["step_4.routing_profiles"]
        main_logger.info(f"       -> Routing Profiles: {COLOR_CYAN}{len(profiles)} active{COLOR_RESET}")
        for p in profiles:
            main_logger.info(f"          - Mode: {p.get('mode')}, Contour: {p.get('contour')}m, Res: {p.get('target_res')}")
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
    [GLOBAL-DOC-1] Orchestrates the ETL pipeline across 5 stages + QA Automation.
    """
    start_time = time.time()

    timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_id = f"ISO_{timestamp}"
    base_dir = Path(str(CONFIG["global.output_base_dir"]))
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    
    setup_run_logger(run_dir)
    freeze_run_artifacts(run_dir, CONFIG, version="v0.42")
    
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
            log_step_context("step_3", "🧩    --- [ STEP 3: SPATIAL FEATURE STORE (NODE SCHEMA) ] --- 🧩", CONFIG, run_dir, reads_from="2", schema_source_step="step_2")
            run_step_3(CONFIG, run_dir)

        # STEP 4
        if bool(CONFIG["step_4.enabled"]):
            log_step_context("step_4", "🌐    --- [ STEP 4: NETWORK-CENTRIC ROUTING & COVERAGE MATRIX ] --- 🌐", CONFIG, run_dir, reads_from="2")
            run_step_4(CONFIG, run_dir)
            
        # STEP 99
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
        # [GLOBAL-ARC-27] Strict Exception Bubbling
        raise e

if __name__ == "__main__":
    main()