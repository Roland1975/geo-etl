# core/utils/utils_logging_cli.py
# VERSION ID: 02

import logging
from pathlib import Path
import re
from typing import Any, Dict, List
import yaml

COLOR_GREEN = "\033[92m"
COLOR_RED = "\033[91m"
COLOR_CYAN = "\033[96m"
COLOR_YELLOW = "\033[93m"
COLOR_MAGENTA = "\033[95m"
COLOR_BOLD_YELLOW = "\033[1;93m"
COLOR_RESET = "\033[0m"


class ColorConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        t_str = f"\033[90m{self.formatTime(record, self.datefmt)}\033[0m"
        lvl = (
            f"\033[1;91m{record.levelname:<8}\033[0m" if record.levelno >= logging.ERROR
            else (f"\033[1;93m{record.levelname:<8}\033[0m" if record.levelno >= logging.WARNING else f"\033[1;96m{record.levelname:<8}\033[0m")
        )
        out = f"{t_str} | {lvl} | \033[35m{record.name:<15}\033[0m | {record.getMessage()}"
        if record.exc_info:
            out += f"\n\033[91m{record.exc_text or self.formatException(record.exc_info)}\033[0m"
        return out


class StripANSIFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        raw = f"{self.formatTime(record, self.datefmt)} | {record.levelname:<8} | {record.name:<15} | {record.getMessage()}"
        if record.exc_info:
            raw += f"\n{record.exc_text or self.formatException(record.exc_info)}"
        return re.sub(r"\x1b\[[0-9;]*m", "", raw)


def setup_run_logger(run_dir: Path) -> None:
    fh = logging.FileHandler(str(run_dir / f"execution_{run_dir.name}.log"), mode="w", encoding="utf-8")
    fh.setFormatter(StripANSIFormatter())
    logging.getLogger().addHandler(fh)


def get_latest_doc_version(docs_dir: Path = Path("docs")) -> str:
    if not docs_dir.exists():
        return "v0.00"
    versions = sorted([d.name for d in docs_dir.iterdir() if d.is_dir() and re.match(r"^v\d+\.\d+$", d.name)], key=lambda v: [int(x) for x in v.lstrip("v").split(".")])
    return versions[-1] if versions else "v0.00"


def build_consolidated_yaml(yaml_dir: Path, array_key: str) -> Dict[str, Any]:
    consolidated: Dict[str, Any] = {array_key: []}
    if not yaml_dir.exists():
        return consolidated
    for yf in sorted(yaml_dir.rglob("*.yaml")):
        data = yaml.safe_load(yf.read_text(encoding="utf-8"))
        if not data:
            continue
        if "document" in data and (yf.name.startswith("00_") or yf.stem in ("pre_flight", "document") or "document" not in consolidated):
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
                order_map[dag_id] = pos
                order_map[dag_id.split("__", 1)[-1]] = pos
            consolidated[array_key].sort(key=lambda s: order_map.get(str(s.get("id", "")), order_map.get(str(s.get("id", "")).split("__", 1)[-1], 999)))
        except Exception:
            pass
    return consolidated


def format_dag_routing_lines(config: Dict[str, Any], colorize: bool = False) -> List[str]:
    lines: List[str] = []
    exec_order = config["dag.execution_order"] if "dag.execution_order" in config else []
    if not isinstance(exec_order, list):
        return lines
    for pos, entry in enumerate(exec_order):
        idx, dag_id = (int(entry["idx"]), str(entry["id"])) if isinstance(entry, dict) else (pos, str(entry))
        if f"{dag_id}.enabled" not in config:
            continue
        act = bool(config[f"{dag_id}.enabled"])
        st = (f"{COLOR_GREEN}ACTIVE{COLOR_RESET}" if act else f"{COLOR_RED}INACTIVE{COLOR_RESET}") if colorize else ("ACTIVE" if act else "INACTIVE")
        lines.append(f"[{idx:02d}] [{dag_id.upper()}] {st}")
        if not act:
            continue
        deps_cfg = config[f"{dag_id}.depends_on"] if f"{dag_id}.depends_on" in config else []
        deps = deps_cfg if (isinstance(deps_cfg, list) and deps_cfg) else [k.replace(f"{dag_id}.load_", "").replace("_current_run", "") for k in config.keys() if k.startswith(f"{dag_id}.load_") and k.endswith("_current_run")]
        for dep in deps:
            if f"{dag_id}.load_{dep}_current_run" not in config:
                continue
            if bool(config[f"{dag_id}.load_{dep}_current_run"]):
                lines.append(f"   -> {dep}: {f'{COLOR_GREEN}CURRENT RUN{COLOR_RESET}' if colorize else 'CURRENT RUN'}")
            else:
                r_id, l_fb, u_fb = f"{dag_id}.fallback_{dep}_run_id", f"{dag_id}.fallback_{dep}_dir", f"{dep}.fallback_dir"
                if r_id in config and str(config[r_id]).strip():
                    raw_id = str(config[r_id]).strip()
                    base_r = str(config["global.output_base_dir"]) if "global.output_base_dir" in config else "data/runs"
                    fb_dir = raw_id if Path(raw_id).exists() else f"{base_r}/{raw_id}/{dep}"
                else:
                    fb_dir = str(config[l_fb]) if l_fb in config else (str(config[u_fb]) if u_fb in config else "UNKNOWN")
                ok = Path(fb_dir).exists() and Path(fb_dir).is_dir() and any(Path(fb_dir).iterdir())
                d_st = (f"{COLOR_GREEN}[✅ OK]{COLOR_RESET}" if ok else f"{COLOR_RED}[❌ MISSING/EMPTY]{COLOR_RESET}") if colorize else ("[✅ OK]" if ok else "[❌ MISSING/EMPTY]")
                lines.append(f"   -> {dep}: {f'{COLOR_YELLOW}FALLBACK{COLOR_RESET}' if colorize else 'FALLBACK'} ({fb_dir}) {d_st}")
    return lines


def display_global_execution_plan(main_logger: logging.Logger, run_id: str, run_dir: Path, config: Dict[str, Any]) -> None:
    main_logger.info(f"🚀 {COLOR_BOLD_YELLOW}STARTING GEO ETL DAG DISPATCHER{COLOR_RESET} | Run: {COLOR_CYAN}{run_id}{COLOR_RESET}")
    for line in format_dag_routing_lines(config, colorize=True):
        main_logger.info(line)


def log_step_context(main_logger: logging.Logger, dag_id: str, config: Dict[str, Any], run_dir: Path, inputs_dict: Dict[str, Path]) -> None:
    title = str(config[f"{dag_id}.title"]) if f"{dag_id}.title" in config else f"Executing Stage: {dag_id.upper()}"
    main_logger.info(f"\n{COLOR_BOLD_YELLOW}{title}{COLOR_RESET}")
    for dep, path in inputs_dict.items():
        is_cur = run_dir in path.parents
        main_logger.info(f"   🔗 Routing [{dep}]: {(COLOR_GREEN if is_cur else COLOR_YELLOW)}{('CURRENT RUN' if is_cur else 'FALLBACK DIR')}{COLOR_RESET} -> {COLOR_CYAN}{path.as_posix()}{COLOR_RESET}")