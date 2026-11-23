# tools/mixins/generate_docs/mixin_yaml_loaders.py

from pathlib import Path
from typing import List, Tuple
import yaml


class YamlLoadersMixin:
    """[GLOBAL-ARC-4], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] Time Capsule YAML consolidation and Markdown source discovery mixin."""

    @staticmethod
    def _detect_capsule_dag(run_dir: Path) -> Tuple[str, str]:
        from config.settings import CONFIG
        from core.utils.dag.dag_registry import get_dag_spec, list_registered_dags

        run_name = run_dir.name
        for d_name in list_registered_dags(CONFIG):
            prefix = str(get_dag_spec(CONFIG, d_name)["prefix"]).strip().upper()
            if prefix and run_name.startswith(f"{prefix}_"):
                return d_name, prefix
        return "", ""

    @staticmethod
    def _populate_yaml_capsule(run_dir: Path, version: str, root_dir: Path) -> None:
        from core.parquet_contracts import ParquetContractValidator
        from core.utils.utils_logging_cli import build_consolidated_yaml

        yaml_dir = run_dir / "yaml"
        yaml_dir.mkdir(parents=True, exist_ok=True)
        active_dag, dag_prefix = YamlLoadersMixin._detect_capsule_dag(run_dir)
        payloads = [
            (
                "pipeline.yaml",
                build_consolidated_yaml(root_dir / "docs" / version / "yaml" / "pipeline", "steps"),
            ),
            (
                "specs.yaml",
                build_consolidated_yaml(
                    root_dir / "docs" / version / "yaml" / "specs", "specifications"
                ),
            ),
            ("parquet_contracts.yaml", ParquetContractValidator._load_yaml()),
        ]
        for fname, payload in payloads:
            if fname == "pipeline.yaml" and isinstance(payload, dict) and payload and active_dag:
                doc_meta = payload.setdefault("document", {})
                if isinstance(doc_meta, dict):
                    doc_meta["active_dag"] = active_dag
                    doc_meta["dag_prefix"] = dag_prefix
            if payload:
                with open(yaml_dir / fname, "w", encoding="utf-8") as f:
                    yaml.dump(payload, f, sort_keys=False, allow_unicode=True)

    @staticmethod
    def _collect_md_sources(root_dir: Path) -> List[Tuple[Path, str, str]]:
        md_sources: List[Tuple[Path, str, str]] = []
        if (root_dir / "README.md").exists():
            md_sources.append((root_dir / "README.md", "README.html", "README"))
        if (root_dir / "docs" / "guides").exists():
            for g_file in sorted((root_dir / "docs" / "guides").glob("*.md")):
                md_sources.append((g_file, f"{g_file.stem}.html", g_file.stem))
        return md_sources