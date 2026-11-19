# core/utils/logging/cli_dag_audit_lines.py
# VERSION ID: 03

import logging
from pathlib import Path
from typing import Any, Dict, List

from core.utils.logging.cli_log_formatters import (
    COLOR_GREEN,
    COLOR_RED,
    COLOR_RESET,
    COLOR_YELLOW,
    ExecutionCompactFilter,
    StripANSIFormatter,
)
from core.utils.logging.parquet_telemetry_sink import ParquetRunEventHandler


def setup_run_logger(run_dir: Path) -> None:
    from core.telemetry_docker import init_telemetry_db

    run_dir.mkdir(parents=True, exist_ok=True)
    root_logger = logging.getLogger()
    for h in list(root_logger.handlers):
        if isinstance(h, (logging.FileHandler, ParquetRunEventHandler)):
            root_logger.removeHandler(h)
            h.close()
    init_telemetry_db(run_dir)
    fh = logging.FileHandler(
        str(run_dir / f"execution_{run_dir.name}.log"), mode="w", encoding="utf-8"
    )
    fh.setFormatter(StripANSIFormatter())
    fh.addFilter(ExecutionCompactFilter())
    root_logger.addHandler(fh)
    ev_handler = ParquetRunEventHandler(level=logging.INFO)
    root_logger.addHandler(ev_handler)


def format_dag_routing_lines(config: Dict[str, Any], colorize: bool = False) -> List[str]:
    lines: List[str] = []
    exec_order = config["dag.execution_order"] if "dag.execution_order" in config else []
    if not isinstance(exec_order, list):
        return lines
    for pos, entry in enumerate(exec_order):
        idx, dag_id = (
            (int(entry["idx"]), str(entry["id"])) if isinstance(entry, dict) else (pos, str(entry))
        )
        if f"{dag_id}.enabled" not in config:
            continue
        act = bool(config[f"{dag_id}.enabled"])
        st = (
            (f"{COLOR_GREEN}ACTIVE{COLOR_RESET}" if act else f"{COLOR_RED}INACTIVE{COLOR_RESET}")
            if colorize
            else ("ACTIVE" if act else "INACTIVE")
        )
        lines.append(f"[{idx:02d}] [{dag_id.upper()}] {st}")
        if not act:
            continue
        deps_cfg = config[f"{dag_id}.depends_on"] if f"{dag_id}.depends_on" in config else []
        deps = (
            deps_cfg
            if (isinstance(deps_cfg, list) and deps_cfg)
            else [
                k.replace(f"{dag_id}.load_", "").replace("_current_run", "")
                for k in config.keys()
                if k.startswith(f"{dag_id}.load_") and k.endswith("_current_run")
            ]
        )
        for dep in deps:
            if f"{dag_id}.load_{dep}_current_run" not in config:
                continue
            if bool(config[f"{dag_id}.load_{dep}_current_run"]):
                cur_lbl = f"{COLOR_GREEN}CURRENT RUN{COLOR_RESET}" if colorize else "CURRENT RUN"
                lines.append(f"   -> {dep}: {cur_lbl}")
            else:
                r_id = f"{dag_id}.fallback_{dep}_run_id"
                l_fb = f"{dag_id}.fallback_{dep}_dir"
                u_fb = f"{dep}.fallback_dir"
                if r_id in config and str(config[r_id]).strip():
                    raw_id = str(config[r_id]).strip()
                    base_r = (
                        str(config["global.output_base_dir"])
                        if "global.output_base_dir" in config
                        else "data/runs"
                    )
                    fb_dir = raw_id if Path(raw_id).exists() else f"{base_r}/{raw_id}/{dep}"
                else:
                    fb_dir = (
                        str(config[l_fb])
                        if l_fb in config
                        else (str(config[u_fb]) if u_fb in config else "UNKNOWN")
                    )
                ok = Path(fb_dir).exists() and Path(fb_dir).is_dir() and any(Path(fb_dir).iterdir())
                d_st = (
                    (f"{COLOR_GREEN}[✅ OK]{COLOR_RESET}" if ok else f"{COLOR_RED}[❌ MISSING/EMPTY]{COLOR_RESET}")
                    if colorize
                    else ("[✅ OK]" if ok else "[❌ MISSING/EMPTY]")
                )
                fb_lbl = f"{COLOR_YELLOW}FALLBACK{COLOR_RESET}" if colorize else "FALLBACK"
                lines.append(f"   -> {dep}: {fb_lbl} ({fb_dir}) {d_st}")
    return lines
