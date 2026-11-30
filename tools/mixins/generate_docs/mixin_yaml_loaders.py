# tools/mixins/generate_docs/mixin_yaml_loaders.py

import logging
from pathlib import Path
import shutil
from typing import Any, List, Tuple
import yaml

logger = logging.getLogger(__name__)


class YamlLoadersMixin:
    """[GLOBAL-ARC-4], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] Time Capsule YAML consolidation and Markdown synchronization mixin."""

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
    def _collect_md_sources(root_dir: Path) -> List[Path]:
        readme_src = root_dir / "README.md"
        if not readme_src.is_file():
            raise FileNotFoundError(
                f"[GLOBAL-ARC-4] [GLOBAL-ARC-27] Mandatory Markdown source '{readme_src.as_posix()}' not found."
            )
        guides_dir = root_dir / "docs" / "guides"
        guide_files = sorted(guides_dir.glob("*.md")) if guides_dir.is_dir() else []
        return [readme_src, *guide_files]

    @classmethod
    def generate_capsule_docs(
        cls: Any,
        run_dir: Path,
        version: str,
        root_dir: Path = Path("."),
        refresh_yaml: bool = False,
    ) -> None:
        if not str(version).strip().startswith("v"):
            raise ValueError(
                f"[GLOBAL-ARC-4] [GLOBAL-ARC-27] Invalid documentation version '{version}'."
            )
        if refresh_yaml:
            cls._populate_yaml_capsule(run_dir, version, root_dir)

        yaml_dir = run_dir / "yaml"
        for fname in ("parquet_contracts.yaml", "pipeline.yaml", "specs.yaml"):
            if not (yaml_dir / fname).is_file():
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-4] [GLOBAL-ARC-27] Missing YAML source '{fname}' in {yaml_dir.as_posix()}."
                )

        md_out_dir = run_dir / "md"
        md_out_dir.mkdir(parents=True, exist_ok=True)
        md_sources = cls._collect_md_sources(root_dir)
        for md_src in md_sources:
            dst_md = md_out_dir / md_src.name
            shutil.copy2(md_src, dst_md)
            if not dst_md.is_file():
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-4] [GLOBAL-ARC-27] Failed to synchronize Markdown source '{dst_md.as_posix()}'."
                )

        logger.info(
            "[GLOBAL-ARC-4] Synchronized Time Capsule YAML + Markdown docs (%d files) in %s (zero HTML).",
            len(md_sources),
            run_dir.as_posix(),
        )
