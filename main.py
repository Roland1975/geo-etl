# main.py
# VERSION ID: 28

import sys
import shutil
import logging
import time
import configparser
import yaml
import importlib
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional, Callable, List
from config.settings import CONFIG, get_latest_override_file

try:
    from tools.generate_docs import generate_html_docs  # type: ignore
    _generate_docs: Optional[Callable[[Path, str], None]] = generate_html_docs
except ImportError:
    _generate_docs = None

from core.engine import clean_temp_spill, ConnectionTracker
from core.parquet_contracts import ParquetContractValidator
from core.utils_logging_cli import (
    COLOR_GREEN,
    COLOR_RED,
    COLOR_RESET,
    ColorConsoleFormatter,
    StripANSIFormatter,
    setup_run_logger,
    get_latest_doc_version,
    build_consolidated_yaml,
    format_dag_routing_lines,
    display_global_execution_plan,
    log_step_context
)
from steps.utils_execution import resolve_dependencies, format_dual_docker_telemetry

__all__ = [
    "ColorConsoleFormatter",
    "StripANSIFormatter",
    "setup_run_logger",
    "get_latest_doc_version",
    "build_consolidated_yaml",
    "format_dag_routing_lines",
    "freeze_run_artifacts",
    "main"
]

logger = logging.getLogger()
logger.setLevel(logging.INFO)
for handler in logger.handlers[:]:
    logger.removeHandler(handler)

console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(ColorConsoleFormatter())
logger.addHandler(console_handler)

main_logger = logging.getLogger("main")


def freeze_run_artifacts(run_dir: Path, config: Dict[str, Any], version: str) -> None:
    """
    [GLOBAL-ARC-4] & [GLOBAL-ARC-35] Freezes merged configuration, active override file,
    DAG routing audit, SSOT YAMLs, and HTML documentation (4 YAML dashboards + README.html + guides/*.html).
    """
    parser = configparser.ConfigParser()
    for flat_key, val in config.items():
        if "." in flat_key:
            section, key = flat_key.split(".", 1)
            if not parser.has_section(section):
                parser.add_section(section)
            parser.set(section, key, val if isinstance(val, str) else str(val))
    with open(run_dir / "settings.ini", "w", encoding="utf-8") as f:
        parser.write(f)

    latest_override = get_latest_override_file()
    override_trace = "NONE (Default SSOT config/ini/*.ini)"
    if latest_override is not None and latest_override.exists():
        shutil.copy(str(latest_override), str(run_dir / latest_override.name))
        override_trace = latest_override.name

    dag_lines = format_dag_routing_lines(config, colorize=False)
    if dag_lines:
        with open(run_dir / "dag_routing_audit.txt", "w", encoding="utf-8") as f:
            f.write("==================================================\n")
            f.write("🔍 TIME CAPSULE: DAG CONFIGURATION & FALLBACK AUDIT\n")
            f.write("==================================================\n")
            f.write(f"Active Override: {override_trace}\n")
            f.write("--------------------------------------------------\n")
            f.write("\n".join(dag_lines) + "\n")
            f.write("==================================================\n")

    config_src = Path("config/settings.py")
    if config_src.exists():
        shutil.copy(str(config_src), str(run_dir / "settings.py"))

    filter_script = str(config["global.filter_script_path"]) if "global.filter_script_path" in config else "core/filters.py"
    filter_src = Path(filter_script)
    if filter_src.exists():
        shutil.copy(str(filter_src), str(run_dir / filter_src.name))

    yaml_run_dir = run_dir / "yaml"
    yaml_run_dir.mkdir(parents=True, exist_ok=True)

    pipeline_data = build_consolidated_yaml(Path(f"docs/{version}/yaml/pipeline"), "steps")
    specs_data = build_consolidated_yaml(Path(f"docs/{version}/yaml/specs"), "specifications")
    contracts_data = ParquetContractValidator._load_yaml()

    for fname, payload in [
        ("pipeline.yaml", pipeline_data),
        ("specs.yaml", specs_data),
        ("parquet_contracts.yaml", contracts_data)
    ]:
        if payload:
            with open(yaml_run_dir / fname, "w", encoding="utf-8") as f:
                yaml.dump(payload, f, sort_keys=False, allow_unicode=True)
        if not (yaml_run_dir / fname).exists():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-4] Time Capsule Error: Le contrat SSOT obligatoire '{fname}' n'a pas été généré."
            )

    if _generate_docs is not None:
        _generate_docs(run_dir, version)
        expected_htmls: List[str] = [
            "pipeline.html",
            "specs.html",
            "parquet_contracts.html",
            "configuration.html",
            "README.html",
        ]
        guides_dir = Path("docs/guides")
        if guides_dir.exists():
            expected_htmls.extend([f"{g.stem}.html" for g in sorted(guides_dir.glob("*.md"))])

        for expected in expected_htmls:
            if not (run_dir / "html" / expected).exists():
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-4] Time Capsule Error: La documentation HTML obligatoire '{expected}' n'a pas été générée."
                )
    else:
        main_logger.warning("tools.generate_docs.generate_html_docs utility not found. Skipping HTML Time Capsule generation.")


def main() -> None:
    start_time = time.time()
    run_id = f"ISO_{datetime.now().strftime('%Y%m%dT%H%M%S')}"
    base_dir = Path(str(CONFIG["global.output_base_dir"])) if "global.output_base_dir" in CONFIG else Path("data/runs")
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    setup_run_logger(run_dir)
    latest_version = get_latest_doc_version()
    freeze_run_artifacts(run_dir, CONFIG, version=latest_version)
    display_global_execution_plan(main_logger, run_id, run_dir, CONFIG)

    try:
        if "dag.execution_order" not in CONFIG:
            raise KeyError("[GLOBAL-ARC-25] Strict Config Enforcement: Missing 'dag.execution_order' in global configuration.")

        for entry in CONFIG["dag.execution_order"]:
            dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
            enabled_key = f"{dag_id}.enabled"
            if enabled_key in CONFIG and bool(CONFIG[enabled_key]):
                if f"{dag_id}.executor" in CONFIG:
                    raw_exec = str(CONFIG[f"{dag_id}.executor"])
                    executor_module = raw_exec if "." in raw_exec else f"executors.{raw_exec}"
                else:
                    executor_module = f"executors.exec_{dag_id}"

                inputs_dict = resolve_dependencies(CONFIG, run_dir, dag_id)
                log_step_context(main_logger, dag_id, CONFIG, run_dir, inputs_dict)

                try:
                    module = importlib.import_module(executor_module)
                except ImportError as e:
                    raise ImportError(f"[GLOBAL-ARC-27] Failed to load dynamically executor module '{executor_module}': {e}")

                if hasattr(module, "run"):
                    module.run(CONFIG, run_dir, dag_id, inputs_dict)
                elif hasattr(module, f"run_{dag_id}"):
                    getattr(module, f"run_{dag_id}")(CONFIG, run_dir)
                else:
                    raise AttributeError(
                        f"[GLOBAL-ARC-27] Executor {executor_module} lacks standard 'run' or 'run_{dag_id}' method."
                    )

                main_logger.info(f"   ✅ Stage '{dag_id}' completed. [\033[96m{format_dual_docker_telemetry()}\033[0m]")
            else:
                main_logger.info(f"⏭️  Skipping Inactive Stage: {dag_id.upper()}")

        clean_temp_spill(CONFIG)
        main_logger.info("")
        main_logger.info(
            f"🎉 {COLOR_GREEN}ETL DAG PIPELINE FINISHED{COLOR_RESET} "
            f"(Time: {time.time() - start_time:.2f}s) [\033[96m{format_dual_docker_telemetry()}\033[0m]"
        )
    except Exception as e:
        clean_temp_spill(CONFIG)
        main_logger.error("")
        main_logger.error(
            f"❌ {COLOR_RED}ETL PIPELINE ABORTED CRITICALLY{COLOR_RESET} "
            f"(Time: {time.time() - start_time:.2f}s) [\033[96m{format_dual_docker_telemetry()}\033[0m]"
        )
        main_logger.error(f"Reason: {str(e)}")
        raise e
    finally:
        ConnectionTracker().audit_connections()


if __name__ == "__main__":
    main()