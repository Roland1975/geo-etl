# main.py
# VERSION ID: 24

import sys
import shutil
import logging
import time
import re
import configparser
import yaml
import importlib
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional, Callable, List

try:
    from tools.generate_docs import generate_html_docs  # type: ignore
    _generate_docs: Optional[Callable[[Path, str], None]] = generate_html_docs
except ImportError:
    _generate_docs = None

from config.settings import CONFIG
from core.engine import clean_temp_spill, ConnectionTracker
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import resolve_dependencies, format_dual_docker_telemetry

COLOR_GREEN = "\033[92m"
COLOR_RED = "\033[91m"
COLOR_CYAN = "\033[96m"
COLOR_YELLOW = "\033[93m"
COLOR_MAGENTA = "\033[95m"
COLOR_BOLD_YELLOW = "\033[1;93m"
COLOR_RESET = "\033[0m"


class ColorConsoleFormatter(logging.Formatter):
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


def get_latest_doc_version(docs_dir: Path = Path("docs")) -> str:
    if not docs_dir.exists():
        return "v0.00"
    versions = [d.name for d in docs_dir.iterdir() if d.is_dir() and re.match(r'^v\d+\.\d+$', d.name)]
    if not versions:
        return "v0.00"
    versions.sort(key=lambda v: [int(x) for x in v.lstrip('v').split('.')])
    return versions[-1]


def build_consolidated_yaml(yaml_dir: Path, array_key: str) -> Dict[str, Any]:
    consolidated: Dict[str, Any] = {array_key: []}
    if not yaml_dir.exists():
        return consolidated
    for yf in sorted(yaml_dir.glob("*.yaml")):
        with open(yf, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)
        if not data:
            continue
        if "document" in data:
            if yf.name.startswith("00_") or "document" not in consolidated:
                doc_meta = data["document"].copy()
                if "title" in doc_meta and " - " in doc_meta["title"]:
                    doc_meta["title"] = doc_meta["title"].split(" - ")[0]
                consolidated["document"] = doc_meta
        if array_key in data and isinstance(data[array_key], list):
            consolidated[array_key].extend(data[array_key])
    return consolidated


def format_dag_routing_lines(config: Dict[str, Any], colorize: bool = False) -> List[str]:
    """
    [REG-GEN-SRC-01] Builds the complete DAG & Fallback routing audit representation
    for both console/log output and the Time Capsule TXT artifact.
    [GLOBAL-ARC-25] Strictly uses direct key lookup (no .get()).
    """
    lines: List[str] = []
    execution_order = config["dag.execution_order"] if "dag.execution_order" in config else []
    if not isinstance(execution_order, list):
        return lines

    for idx, alias in enumerate(execution_order):
        enabled_key = f"{alias}.enabled"
        if enabled_key not in config:
            continue

        is_active = bool(config[enabled_key])
        if colorize:
            status = f"{COLOR_GREEN}ACTIVE{COLOR_RESET}" if is_active else f"{COLOR_RED}INACTIVE{COLOR_RESET}"
        else:
            status = "ACTIVE" if is_active else "INACTIVE"

        lines.append(f"[{idx:02d}] [{alias.upper()}] {status}")

        depends_key = f"{alias}.depends_on"
        depends_on = config[depends_key] if depends_key in config else []
        if isinstance(depends_on, list) and depends_on:
            deps_to_iter = depends_on
        else:
            deps_to_iter = [
                k.replace(f"{alias}.load_", "").replace("_current_run", "")
                for k in config.keys()
                if k.startswith(f"{alias}.load_") and k.endswith("_current_run")
            ]

        for dep_name in deps_to_iter:
            load_key = f"{alias}.load_{dep_name}_current_run"
            if load_key not in config:
                continue

            use_current = bool(config[load_key])
            if use_current:
                route = f"{COLOR_GREEN}CURRENT RUN{COLOR_RESET}" if colorize else "CURRENT RUN"
            else:
                route = f"{COLOR_YELLOW}FALLBACK{COLOR_RESET}" if colorize else "FALLBACK"
                local_fallback_key = f"{alias}.fallback_{dep_name}_dir"
                upstream_fallback_key = f"{dep_name}.fallback_dir"

                if local_fallback_key in config:
                    fallback_dir = str(config[local_fallback_key])
                elif upstream_fallback_key in config:
                    fallback_dir = str(config[upstream_fallback_key])
                else:
                    fallback_dir = "UNKNOWN"

                fallback_path = Path(fallback_dir)
                is_ok = fallback_path.exists() and fallback_path.is_dir() and any(fallback_path.iterdir())
                if colorize:
                    dir_status = f"{COLOR_GREEN}[✅ OK]{COLOR_RESET}" if is_ok else f"{COLOR_RED}[❌ MISSING/EMPTY]{COLOR_RESET}"
                else:
                    dir_status = "[✅ OK]" if is_ok else "[❌ MISSING/EMPTY]"

                route += f" ({fallback_dir}) {dir_status}"

            lines.append(f"   -> {dep_name}: {route}")

    return lines


def freeze_run_artifacts(run_dir: Path, config: Dict[str, Any], version: str) -> None:
    parser = configparser.ConfigParser()
    for flat_key, val in config.items():
        if "." in flat_key:
            section, key = flat_key.split(".", 1)
            if not parser.has_section(section):
                parser.add_section(section)
            if isinstance(val, str):
                parser.set(section, key, val)
            else:
                parser.set(section, key, str(val))
    with open(run_dir / "settings.ini", "w", encoding="utf-8") as f:
        parser.write(f)

    dag_lines = format_dag_routing_lines(config, colorize=False)
    if dag_lines:
        with open(run_dir / "dag_routing_audit.txt", "w", encoding="utf-8") as f:
            f.write("==================================================\n")
            f.write("🔍 TIME CAPSULE: DAG CONFIGURATION & FALLBACK AUDIT\n")
            f.write("==================================================\n")
            f.write("\n".join(dag_lines) + "\n")
            f.write("==================================================\n")

    config_src = Path("config/settings.py")
    if config_src.exists():
        shutil.copy(str(config_src), str(run_dir / "settings.py"))

    try:
        filter_script = str(config["global.filter_script_path"])
    except KeyError:
        filter_script = "core/filters.py"

    filter_src = Path(filter_script)
    if filter_src.exists():
        shutil.copy(str(filter_src), str(run_dir / filter_src.name))

    yaml_run_dir = run_dir / "yaml"
    yaml_run_dir.mkdir(parents=True, exist_ok=True)

    pipeline_data = build_consolidated_yaml(Path(f"docs/{version}/yaml/pipeline"), "steps")
    specs_data = build_consolidated_yaml(Path(f"docs/{version}/yaml/specs"), "specifications")
    contracts_data = ParquetContractValidator._load_yaml()

    if pipeline_data:
        with open(yaml_run_dir / "pipeline.yaml", "w", encoding="utf-8") as f:
            yaml.dump(pipeline_data, f, sort_keys=False, allow_unicode=True)
    if specs_data:
        with open(yaml_run_dir / "specs.yaml", "w", encoding="utf-8") as f:
            yaml.dump(specs_data, f, sort_keys=False, allow_unicode=True)
    if contracts_data:
        with open(yaml_run_dir / "parquet_contracts.yaml", "w", encoding="utf-8") as f:
            yaml.dump(contracts_data, f, sort_keys=False, allow_unicode=True)

    expected_yamls = ["pipeline.yaml", "specs.yaml", "parquet_contracts.yaml"]
    for expected in expected_yamls:
        if not (yaml_run_dir / expected).exists():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-4] Time Capsule Error: Le contrat SSOT obligatoire '{expected}' n'a pas été généré."
            )

    if _generate_docs is not None:
        _generate_docs(run_dir, version)
        expected_htmls = ["pipeline.html", "specs.html", "parquet_contracts.html"]
        for expected in expected_htmls:
            if not (run_dir / "html" / expected).exists():
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-4] Time Capsule Error: La documentation HTML obligatoire '{expected}' n'a pas été générée."
                )
    else:
        main_logger.warning("tools.generate_docs.generate_html_docs utility not found. Skipping HTML Time Capsule generation.")


def display_global_execution_plan(run_id: str, run_dir: Path, config: Dict[str, Any]) -> None:
    main_logger.info("==================================================")
    main_logger.info(f"🚀 {COLOR_BOLD_YELLOW}STARTING GEO ETL DAG DISPATCHER{COLOR_RESET}")
    main_logger.info("==================================================")
    main_logger.info(f"Run ID: {COLOR_CYAN}{run_id}{COLOR_RESET}")
    main_logger.info(f"Environment frozen in: {COLOR_CYAN}{run_dir.as_posix()}{COLOR_RESET}")
    try:
        engine_mode = str(config["engine.mode"]).upper()
    except KeyError:
        engine_mode = "UNKNOWN"
    try:
        active_toi = str(config["global.active_toi"])
    except KeyError:
        active_toi = "UNKNOWN_TOI"
    try:
        if "alias_05__ingest_overture_transit.overture_source_dataset" in config:
            source_dataset = str(config["alias_05__ingest_overture_transit.overture_source_dataset"])
        else:
            source_dataset = str(config["alias_mapping.overture_source_dataset"])
    except KeyError:
        source_dataset = "UNKNOWN_DATASET"
    main_logger.info(f"Engine Mode: {COLOR_MAGENTA}{engine_mode}{COLOR_RESET}")
    main_logger.info(f"Data Lake (Source Dataset): {COLOR_GREEN}{source_dataset}{COLOR_RESET}")
    main_logger.info(f"Data Mart (Active TOI): {COLOR_GREEN}{active_toi}{COLOR_RESET}")
    main_logger.info("--------------------------------------------------")
    main_logger.info("🔍 DAG CONFIGURATION & FALLBACK ROUTING AUDIT:")
    for line in format_dag_routing_lines(config, colorize=True):
        main_logger.info(line)
    main_logger.info("==================================================")


def log_step_context(alias: str, config: Dict[str, Any], run_dir: Path, inputs_dict: Dict[str, Path]) -> None:
    try:
        title = str(config[f"{alias}.title"])
    except KeyError:
        title = f"Executing Alias: {alias.upper()}"
    main_logger.info("")
    main_logger.info(f"{COLOR_BOLD_YELLOW}{title}{COLOR_RESET}")
    for dep, path in inputs_dict.items():
        route_str = "CURRENT RUN" if run_dir in path.parents else "FALLBACK DIR"
        color = COLOR_GREEN if route_str == "CURRENT RUN" else COLOR_YELLOW
        main_logger.info(f"   🔗 Routing [{dep}]: {color}{route_str}{COLOR_RESET} -> {COLOR_CYAN}{path.as_posix()}{COLOR_RESET}")
    main_logger.info("   ⚙️ Parameters injected (See YAML Time Capsule for full details).")


def main() -> None:
    start_time = time.time()
    timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_id = f"ISO_{timestamp}"

    try:
        base_dir = Path(str(CONFIG["global.output_base_dir"]))
    except KeyError:
        base_dir = Path("data/runs")
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    setup_run_logger(run_dir)
    latest_version = get_latest_doc_version()
    freeze_run_artifacts(run_dir, CONFIG, version=latest_version)
    display_global_execution_plan(run_id, run_dir, CONFIG)

    try:
        if "dag.execution_order" not in CONFIG:
            raise KeyError("[GLOBAL-ARC-25] Strict Config Enforcement: Missing 'dag.execution_order' in global configuration.")
        execution_order = CONFIG["dag.execution_order"]

        for alias in execution_order:
            enabled_key = f"{alias}.enabled"
            if enabled_key in CONFIG and bool(CONFIG[enabled_key]):
                try:
                    if f"{alias}.executor" in CONFIG:
                        raw_executor = str(CONFIG[f"{alias}.executor"])
                        executor_module = raw_executor if "." in raw_executor else f"executors.{raw_executor}"
                    else:
                        executor_module = f"steps.{alias}"
                except KeyError:
                    raise KeyError(f"[GLOBAL-ARC-25] Missing executor definition for alias '{alias}'")

                inputs_dict = resolve_dependencies(CONFIG, run_dir, alias)
                log_step_context(alias, CONFIG, run_dir, inputs_dict)

                try:
                    module = importlib.import_module(executor_module)
                except ImportError as e:
                    raise ImportError(f"[GLOBAL-ARC-27] Failed to load dynamically executor module '{executor_module}': {e}")

                if hasattr(module, "run"):
                    module.run(CONFIG, run_dir, alias, inputs_dict)
                else:
                    legacy_func = f"run_{alias}"
                    if hasattr(module, legacy_func):
                        getattr(module, legacy_func)(CONFIG, run_dir)
                    else:
                        raise AttributeError(
                            f"[GLOBAL-ARC-27] Executor {executor_module} lacks standard 'run' or legacy '{legacy_func}' method."
                        )

                telemetry_str = format_dual_docker_telemetry()
                main_logger.info(f"   ✅ Alias '{alias}' completed. [\033[96m{telemetry_str}\033[0m]")
            else:
                main_logger.info(f"⏭️  Skipping Inactive Alias: {alias.upper()}")

        clean_temp_spill(CONFIG)
        elapsed_time = time.time() - start_time
        telemetry_str = format_dual_docker_telemetry()

        main_logger.info("")
        main_logger.info(
            f"🎉 {COLOR_GREEN}ETL DAG PIPELINE FINISHED{COLOR_RESET} (Time: {elapsed_time:.2f}s) [\033[96m{telemetry_str}\033[0m]"
        )

    except Exception as e:
        elapsed_time = time.time() - start_time
        clean_temp_spill(CONFIG)
        telemetry_str = format_dual_docker_telemetry()

        main_logger.error("")
        main_logger.error(
            f"❌ {COLOR_RED}ETL PIPELINE ABORTED CRITICALLY{COLOR_RESET} (Time: {elapsed_time:.2f}s) [\033[96m{telemetry_str}\033[0m]"
        )
        main_logger.error(f"Reason: {str(e)}")
        raise e
    finally:
        ConnectionTracker().audit_connections()


if __name__ == "__main__":
    main()