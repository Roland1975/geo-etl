# core/utils_logging_cli.py
# VERSION ID: 07

import logging
import re
import yaml
from pathlib import Path
from typing import Dict, Any, List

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
        full_log = f"{time_str} | {level_str} | {name_str} | {record.getMessage()}"
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = self.formatException(record.exc_info)
            full_log += f"\n\033[91m{record.exc_text}\033[0m"
        return full_log


class StripANSIFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        raw_log = f"{self.formatTime(record, self.datefmt)} | {record.levelname:<8} | {record.name:<15} | {record.getMessage()}"
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = self.formatException(record.exc_info)
            raw_log += f"\n{record.exc_text}"
        return re.sub(r'\x1b\[[0-9;]*m', '', raw_log)


def setup_run_logger(run_dir: Path) -> None:
    log_filename = f"execution_{run_dir.name}.log"
    file_handler = logging.FileHandler(str(run_dir / log_filename), mode="w", encoding="utf-8")
    file_handler.setFormatter(StripANSIFormatter())
    logging.getLogger().addHandler(file_handler)


def get_latest_doc_version(docs_dir: Path = Path("docs")) -> str:
    if not docs_dir.exists():
        return "v0.00"
    versions = [d.name for d in docs_dir.iterdir() if d.is_dir() and re.match(r'^v\d+\.\d+$', d.name)]
    if not versions:
        return "v0.00"
    versions.sort(key=lambda v: [int(x) for x in v.lstrip("v").split(".")])
    return versions[-1]


def build_consolidated_yaml(yaml_dir: Path, array_key: str) -> Dict[str, Any]:
    consolidated: Dict[str, Any] = {array_key: []}
    if not yaml_dir.exists():
        return consolidated
    for yf in sorted(yaml_dir.glob("*.yaml")):
        with open(yf, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not data:
            continue
        if "document" in data and (
            yf.name.startswith("00_")
            or yf.stem in ("pre_flight", "document")
            or "document" not in consolidated
        ):
            doc_meta = data["document"].copy()
            if "title" in doc_meta and " - " in doc_meta["title"]:
                doc_meta["title"] = doc_meta["title"].split(" - ")[0]
            consolidated["document"] = doc_meta
        if array_key in data and isinstance(data[array_key], list):
            consolidated[array_key].extend(data[array_key])

    if array_key == "steps" and consolidated[array_key]:
        try:
            from config.settings import CONFIG
            exec_order = CONFIG["dag.execution_order"] if "dag.execution_order" in CONFIG else []
            order_map: Dict[str, int] = {"pre_flight": -1}
            for pos, entry in enumerate(exec_order):
                dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
                clean_id = dag_id.split("__", 1)[-1] if "__" in dag_id else dag_id
                order_map[dag_id] = pos
                order_map[clean_id] = pos

            def _step_sort_key(step_obj: Dict[str, Any]) -> int:
                raw_id = str(step_obj.get("id", ""))
                clean_step_id = raw_id.split("__", 1)[-1] if "__" in raw_id else raw_id
                if raw_id in order_map:
                    return order_map[raw_id]
                if clean_step_id in order_map:
                    return order_map[clean_step_id]
                return 999

            consolidated[array_key].sort(key=_step_sort_key)
        except Exception:
            pass

    return consolidated


def format_dag_routing_lines(config: Dict[str, Any], colorize: bool = False) -> List[str]:
    """
    [REG-GEN-SRC-01] & [GLOBAL-ARC-25] Builds the DAG & Fallback routing audit representation
    evaluating explicit (idx, id) pairs from dag.execution_order.
    """
    lines: List[str] = []
    execution_order = config["dag.execution_order"] if "dag.execution_order" in config else []
    if not isinstance(execution_order, list):
        return lines

    for pos, entry in enumerate(execution_order):
        if isinstance(entry, dict):
            idx = int(entry["idx"])
            dag_id = str(entry["id"])
        else:
            idx = pos
            dag_id = str(entry)

        enabled_key = f"{dag_id}.enabled"
        if enabled_key not in config:
            continue

        is_active = bool(config[enabled_key])
        status = (
            (f"{COLOR_GREEN}ACTIVE{COLOR_RESET}" if is_active else f"{COLOR_RED}INACTIVE{COLOR_RESET}")
            if colorize
            else ("ACTIVE" if is_active else "INACTIVE")
        )
        lines.append(f"[{idx:02d}] [{dag_id.upper()}] {status}")

        depends_key = f"{dag_id}.depends_on"
        depends_on = config[depends_key] if depends_key in config else []
        deps_to_iter = depends_on if (isinstance(depends_on, list) and depends_on) else [
            k.replace(f"{dag_id}.load_", "").replace("_current_run", "")
            for k in config.keys() if k.startswith(f"{dag_id}.load_") and k.endswith("_current_run")
        ]

        for dep_name in deps_to_iter:
            load_key = f"{dag_id}.load_{dep_name}_current_run"
            if load_key not in config:
                continue
            if bool(config[load_key]):
                route = f"{COLOR_GREEN}CURRENT RUN{COLOR_RESET}" if colorize else "CURRENT RUN"
            else:
                route = f"{COLOR_YELLOW}FALLBACK{COLOR_RESET}" if colorize else "FALLBACK"
                local_run_id = f"{dag_id}.fallback_{dep_name}_run_id"
                local_fb = f"{dag_id}.fallback_{dep_name}_dir"
                up_fb = f"{dep_name}.fallback_dir"

                if local_run_id in config and str(config[local_run_id]).strip():
                    raw_id = str(config[local_run_id]).strip()
                    base_runs = str(config["global.output_base_dir"]) if "global.output_base_dir" in config else "data/runs"
                    fb_dir = raw_id if Path(raw_id).exists() else f"{base_runs}/{raw_id}/{dep_name}"
                elif local_fb in config:
                    fb_dir = str(config[local_fb])
                elif up_fb in config:
                    fb_dir = str(config[up_fb])
                else:
                    fb_dir = "UNKNOWN"

                fb_path = Path(fb_dir)
                is_ok = fb_path.exists() and fb_path.is_dir() and any(fb_path.iterdir())
                dir_status = (
                    (f"{COLOR_GREEN}[✅ OK]{COLOR_RESET}" if is_ok else f"{COLOR_RED}[❌ MISSING/EMPTY]{COLOR_RESET}")
                    if colorize
                    else ("[✅ OK]" if is_ok else "[❌ MISSING/EMPTY]")
                )
                route += f" ({fb_dir}) {dir_status}"
            lines.append(f"   -> {dep_name}: {route}")

    return lines


def display_global_execution_plan(main_logger: logging.Logger, run_id: str, run_dir: Path, config: Dict[str, Any]) -> None:
    main_logger.info("==================================================")
    main_logger.info(f"🚀 {COLOR_BOLD_YELLOW}STARTING GEO ETL DAG DISPATCHER{COLOR_RESET}")
    main_logger.info("==================================================")
    main_logger.info(f"Run ID: {COLOR_CYAN}{run_id}{COLOR_RESET}")
    main_logger.info(f"Environment frozen in: {COLOR_CYAN}{run_dir.as_posix()}{COLOR_RESET}")
    engine_mode = str(config["engine.mode"]).upper() if "engine.mode" in config else "UNKNOWN"
    active_toi = str(config["global.active_toi"]) if "global.active_toi" in config else "UNKNOWN_TOI"
    if "ingest_overture_transit.overture_source_dataset" in config:
        source_dataset = str(config["ingest_overture_transit.overture_source_dataset"])
    else:
        source_dataset = "UNKNOWN_DATASET"
    main_logger.info(f"Engine Mode: {COLOR_MAGENTA}{engine_mode}{COLOR_RESET}")
    main_logger.info(f"Data Lake (Source Dataset): {COLOR_GREEN}{source_dataset}{COLOR_RESET}")
    main_logger.info(f"Data Mart (Active TOI): {COLOR_GREEN}{active_toi}{COLOR_RESET}")
    main_logger.info("--------------------------------------------------")
    main_logger.info("🔍 DAG CONFIGURATION & FALLBACK ROUTING AUDIT:")
    for line in format_dag_routing_lines(config, colorize=True):
        main_logger.info(line)
    main_logger.info("==================================================")

def log_step_context(main_logger: logging.Logger, dag_id: str, config: Dict[str, Any], run_dir: Path, inputs_dict: Dict[str, Path]) -> None:
    title = str(config[f"{dag_id}.title"]) if f"{dag_id}.title" in config else f"Executing Stage: {dag_id.upper()}"
    main_logger.info("")
    main_logger.info(f"{COLOR_BOLD_YELLOW}{title}{COLOR_RESET}")
    for dep, path in inputs_dict.items():
        is_current = run_dir in path.parents
        route_str = "CURRENT RUN" if is_current else "FALLBACK DIR"
        color = COLOR_GREEN if is_current else COLOR_YELLOW
        main_logger.info(f"   🔗 Routing [{dep}]: {color}{route_str}{COLOR_RESET} -> {COLOR_CYAN}{path.as_posix()}{COLOR_RESET}")
    main_logger.info("   ⚙️ Parameters injected (See YAML Time Capsule for full details).")   
     