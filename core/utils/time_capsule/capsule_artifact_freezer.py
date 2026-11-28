# core/utils/time_capsule/capsule_artifact_freezer.py

import configparser
import logging
from pathlib import Path
import shutil
import sys
from typing import Any, Callable, Dict, List, Optional
import yaml

from config.settings import get_latest_override_file
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_registry import get_dag_spec
from core.utils.logging.cli_dag_audit_lines import format_dag_routing_lines
from core.utils.logging.cli_doc_consolidator import build_consolidated_yaml
from core.utils.time_capsule.capsule_csv_consolidator import consolidate_run_csv_configs
from core.utils.time_capsule.capsule_lineage import write_capsule_lineage_manifest

try:
    from tools.generate_docs import generate_html_docs  # type: ignore

    _generate_docs: Optional[Callable[[Path, str], None]] = generate_html_docs
except ImportError:
    _generate_docs = None

logger = logging.getLogger("main")


def _write_capsule_ini_and_audit(
    run_dir: Path,
    config: Dict[str, Any],
    csv_audit_lines: Optional[List[str]] = None,
    dag_name: Optional[str] = None,
) -> None:
    parser = configparser.ConfigParser(interpolation=None)
    for flat_key, val in config.items():
        if "." in flat_key:
            section, key = flat_key.split(".", 1)
            if not parser.has_section(section):
                parser.add_section(section)
            parser.set(section, key, val if isinstance(val, str) else str(val))
    with open(run_dir / "settings.ini", "w", encoding="utf-8") as f:
        parser.write(f)

    dag_spec = get_dag_spec(config, dag_name)
    active_dag, prefix = str(dag_spec["name"]), str(dag_spec["prefix"])
    latest_override = get_latest_override_file(dag_prefix=prefix)
    override_trace = "NONE (Default SSOT config/ini/*.ini)"
    if latest_override is not None and latest_override.exists():
        shutil.copy(str(latest_override), str(run_dir / latest_override.name))
        override_trace = latest_override.name

    dag_lines = format_dag_routing_lines(config, colorize=False, dag_name=active_dag)
    if dag_lines or csv_audit_lines:
        with open(run_dir / "dag_routing_audit.txt", "w", encoding="utf-8") as f:
            f.write("==================================================\n")
            f.write("🔍 TIME CAPSULE: DAG CONFIGURATION & FALLBACK AUDIT\n")
            f.write("==================================================\n")
            f.write(f"Active DAG: {active_dag} ({prefix})\n")
            f.write(f"Active Override: {override_trace}\n")
            if csv_audit_lines:
                f.write("--------------------------------------------------\n")
                f.write("📋 CONSOLIDATED TIME CAPSULE CSV CONFIGS:\n")
                f.write("\n".join(csv_audit_lines) + "\n")
            if dag_lines:
                f.write("--------------------------------------------------\n")
                f.write("\n".join(dag_lines) + "\n")
            f.write("==================================================\n")


def freeze_run_artifacts(
    run_dir: Path, config: Dict[str, Any], version: str, dag_name: Optional[str] = None
) -> None:
    """
    [GLOBAL-ARC-4], [GLOBAL-ARC-35] & [GLOBAL-ARC-52] Consolidates *_cfg.csv files into run_dir/csv/,
    freezes merged configuration, active override file, DAG routing audit, SSOT YAMLs, and HTML docs.
    """
    csv_audit_lines = consolidate_run_csv_configs(run_dir, config)
    _write_capsule_ini_and_audit(run_dir, config, csv_audit_lines=csv_audit_lines, dag_name=dag_name)
    src_p = Path("config/settings.py")
    if src_p.exists():
        shutil.copy(str(src_p), str(run_dir / "settings.py"))

    yaml_run_dir = run_dir / "yaml"
    yaml_run_dir.mkdir(parents=True, exist_ok=True)
    main_mod = sys.modules.get("main")
    consolidate_fn = (
        getattr(main_mod, "build_consolidated_yaml", build_consolidated_yaml)
        if main_mod
        else build_consolidated_yaml
    )
    validator_cls = (
        getattr(main_mod, "ParquetContractValidator", ParquetContractValidator)
        if main_mod
        else ParquetContractValidator
    )
    gen_docs_fn = getattr(main_mod, "_generate_docs", _generate_docs) if main_mod else _generate_docs
    dag_spec = get_dag_spec(config, dag_name)
    active_dag, prefix = str(dag_spec["name"]), str(dag_spec["prefix"])

    for fname, payload in [
        ("pipeline.yaml", consolidate_fn(Path(f"docs/{version}/yaml/pipeline"), "steps")),
        ("specs.yaml", consolidate_fn(Path(f"docs/{version}/yaml/specs"), "specifications")),
        ("parquet_contracts.yaml", validator_cls._load_yaml()),
    ]:
        if fname == "pipeline.yaml" and isinstance(payload, dict) and payload:
            doc_meta = payload.setdefault("document", {})
            if isinstance(doc_meta, dict):
                doc_meta["active_dag"] = active_dag
                doc_meta["dag_prefix"] = prefix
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
        expected_mds: List[str] = ["README.md"] if Path("README.md").exists() else []
        guides_dir = Path("docs/guides")
        if guides_dir.exists():
            guide_mds = sorted(guides_dir.glob("*.md"))
            expected_htmls.extend([f"{g.stem}.html" for g in guide_mds])
            expected_mds.extend([g.name for g in guide_mds])
        for expected in expected_htmls:
            if not (run_dir / "html" / expected).exists():
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-4] Time Capsule Error: La documentation HTML obligatoire '{expected}' n'a pas été générée."
                )
        for expected_md in expected_mds:
            if not (run_dir / "md" / expected_md).exists():
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-4] Time Capsule Error: La source Markdown obligatoire '{expected_md}' n'a pas été figée."
                )

    lineage_path = write_capsule_lineage_manifest(run_dir, config, dag_name=active_dag)
    if not lineage_path.is_file():
        raise FileNotFoundError(
            "[GLOBAL-ARC-4] Time Capsule Error: Mandatory 'lineage_manifest.json' was not generated."
        )
