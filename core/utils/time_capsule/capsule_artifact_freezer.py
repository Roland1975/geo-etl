# core/utils/time_capsule/capsule_artifact_freezer.py

import configparser
import logging
from pathlib import Path
import re
import shutil
import sys
from typing import Any, Dict, List, Optional
import yaml

from config.settings import get_latest_override_file
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_registry import get_dag_spec
from core.utils.logging.cli_dag_audit_lines import format_dag_routing_lines
from core.utils.logging.cli_doc_consolidator import (
    build_consolidated_yaml,
    resolve_current_build_id,
    resolve_ssot_dir,
)
from core.utils.time_capsule.capsule_csv_consolidator import consolidate_run_csv_configs
from core.utils.time_capsule.capsule_lineage import write_capsule_lineage_manifest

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
    run_dir: Path,
    config: Dict[str, Any],
    version: Optional[str] = None,
    dag_name: Optional[str] = None,
    build_id: Optional[str] = None,
) -> None:
    """
    [GLOBAL-ARC-4], [GLOBAL-ARC-35] & [GLOBAL-ARC-52] Consolidates *_cfg.csv files into run_dir/csv/,
    freezes merged configuration, active override file, DAG routing audit, SSOT YAMLs, and Markdown docs (zero HTML generation).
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
    dag_spec = get_dag_spec(config, dag_name)
    active_dag, prefix = str(dag_spec["name"]), str(dag_spec["prefix"])

    ver_str = str(version or "").strip()
    ssot_dir = (
        Path("docs") / ver_str
        if (ver_str and re.match(r"^v\d+\.\d+$", ver_str) and (Path("docs") / ver_str).is_dir())
        else resolve_ssot_dir()
    )
    resolved_build_id = str(build_id or "").strip() or resolve_current_build_id()

    for fname, payload in [
        ("pipeline.yaml", consolidate_fn(ssot_dir / "yaml" / "pipeline", "steps")),
        ("specs.yaml", consolidate_fn(ssot_dir / "yaml" / "specs", "specifications")),
        ("parquet_contracts.yaml", validator_cls._load_yaml()),
    ]:
        if fname == "pipeline.yaml" and isinstance(payload, dict) and payload:
            doc_meta = payload.setdefault("document", {})
            if isinstance(doc_meta, dict):
                doc_meta["active_dag"] = active_dag
                doc_meta["dag_prefix"] = prefix
                doc_meta["build_id"] = resolved_build_id
        if payload:
            with open(yaml_run_dir / fname, "w", encoding="utf-8") as f:
                yaml.dump(payload, f, sort_keys=False, allow_unicode=True)
        if not (yaml_run_dir / fname).exists():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-4] Time Capsule Error: Le contrat SSOT obligatoire '{fname}' n'a pas été généré."
            )

    md_run_dir = run_dir / "md"
    md_run_dir.mkdir(parents=True, exist_ok=True)
    readme_src = Path("README.md")
    if not readme_src.is_file():
        raise FileNotFoundError(
            "[GLOBAL-ARC-4] Time Capsule Error: Mandatory Markdown source 'README.md' not found."
        )
    md_sources: List[Path] = [readme_src]
    guides_dir = Path("docs/guides")
    if guides_dir.is_dir():
        md_sources.extend(sorted(p for p in guides_dir.rglob("*.md") if p.is_file()))
    for md_src in md_sources:
        rel_md = Path("README.md") if md_src == readme_src else md_src.relative_to(guides_dir)
        dst_md = md_run_dir / rel_md
        dst_md.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(md_src, dst_md)
        if not dst_md.is_file():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-4] Time Capsule Error: Mandatory Markdown source '{rel_md.as_posix()}' was not frozen."
            )

    lineage_path = write_capsule_lineage_manifest(
        run_dir, config, dag_name=active_dag, build_id=resolved_build_id
    )
    if not lineage_path.is_file():
        raise FileNotFoundError(
            "[GLOBAL-ARC-4] Time Capsule Error: Mandatory 'lineage_manifest.json' was not generated."
        )
