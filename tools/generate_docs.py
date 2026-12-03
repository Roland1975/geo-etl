# tools/generate_docs.py

import argparse
import logging
from pathlib import Path
import sys
from typing import List, Optional, Union

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.utils.utils_dag_routing import resolve_run_dir
from tools.base_tool import BaseCLITool
from tools.mixins.generate_docs import YamlLoadersMixin


class GenerateDocsTool(YamlLoadersMixin, BaseCLITool):
    """[GLOBAL-ARC-4] & [GLOBAL-ARC-31] OOP Time Capsule YAML and Markdown Documentation Synchronizer."""

    def execute(
        self,
        run_dir: Union[Path, str],
        version: Optional[str] = None,
        refresh_yaml: bool = False,
    ) -> None:
        raw_str = str(run_dir).strip()
        raw_p = Path(raw_str)
        if raw_p.is_dir():
            target_dir = raw_p
        else:
            try:
                target_dir = resolve_run_dir(
                    self.config,
                    run_override=raw_str,
                    root_dir=self.root_dir,
                    error_tag="[GLOBAL-ARC-4]",
                )
            except FileNotFoundError as exc:
                if raw_p.parent != Path("."):
                    target_dir = raw_p
                else:
                    raise FileNotFoundError(
                        f"[GLOBAL-ARC-4] [GLOBAL-ARC-27] Capsule run_id not found: '{raw_str}'."
                    ) from exc
        self.generate_capsule_docs(
            run_dir=target_dir,
            version=version,
            root_dir=self.root_dir,
            refresh_yaml=refresh_yaml,
        )


def generate_capsule_docs(
    run_dir: Union[Path, str],
    version: Optional[str] = None,
    root_dir: Path = Path("."),
    refresh_yaml: bool = False,
) -> None:
    GenerateDocsTool(root_dir=root_dir).execute(
        run_dir=run_dir, version=version, refresh_yaml=refresh_yaml
    )


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description="GEO ETL - Time Capsule YAML & Markdown Docs Synchronizer"
    )
    parser.add_argument("version", type=str, nargs="?", default=None)
    parser.add_argument("--run-dir", type=str, required=True)
    parser.add_argument("--preserve-yaml", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    resolved_ver: Optional[str] = (args.version or "").strip() or None
    generate_capsule_docs(
        Path(args.run_dir), resolved_ver, refresh_yaml=not bool(args.preserve_yaml)
    )


__all__ = [
    "GenerateDocsTool",
    "generate_capsule_docs",
    "main",
]


if __name__ == "__main__":
    main()
