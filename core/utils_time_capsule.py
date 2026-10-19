# core/utils_time_capsule.py
# VERSION ID: 01

import sys
import shutil
import logging
import configparser
from pathlib import Path
from typing import Dict, Any, Optional, Callable, List
import yaml

from config.settings import get_latest_override_file
from core.parquet_contracts import ParquetContractValidator
from core.utils_logging_cli import build_consolidated_yaml, format_dag_routing_lines

try:
    from tools.generate_docs import generate_html_docs  # type: ignore
    _generate_docs: Optional[Callable[[Path, str], None]] = generate_html_docs
except ImportError:
    _generate_docs = None

logger = logging.getLogger("main")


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

    main_mod = sys.modules.get("main")
    consolidate_fn = getattr(main_mod, "build_consolidated_yaml", build_consolidated_yaml) if main_mod else build_consolidated_yaml
    validator_cls = getattr(main_mod, "ParquetContractValidator", ParquetContractValidator) if main_mod else ParquetContractValidator
    gen_docs_fn = getattr(main_mod, "_generate_docs", _generate_docs) if main_mod else _generate_docs

    pipeline_data = consolidate_fn(Path(f"docs/{version}/yaml/pipeline"), "steps")
    specs_data = consolidate_fn(Path(f"docs/{version}/yaml/specs"), "specifications")
    contracts_data = validator_cls._load_yaml()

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

    if gen_docs_fn is not None:
        gen_docs_fn(run_dir, version)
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
        logger.warning("tools.generate_docs.generate_html_docs utility not found. Skipping HTML Time Capsule generation.")