# tools/generate_docs.py

import argparse
import logging
from pathlib import Path
import sys
from typing import List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool
from tools.mixins.generate_docs import (
    DocRendererMixin,
    MarkdownParserMixin,
    MarkdownTablesMixin,
    YamlLoadersMixin,
)

logger = logging.getLogger(__name__)


class GenerateDocsTool(
    DocRendererMixin,
    MarkdownParserMixin,
    YamlLoadersMixin,
    MarkdownTablesMixin,
    BaseCLITool,
):
    """[GLOBAL-ARC-4] & [GLOBAL-ARC-31] OOP Time Capsule HTML and Markdown Documentation Generator."""

    def execute(self, run_dir: Path, version: str, refresh_yaml: bool = False) -> None:
        self.generate_html_docs(
            run_dir=run_dir,
            version=version,
            root_dir=self.root_dir,
            refresh_yaml=refresh_yaml,
        )


_format_inline_md = GenerateDocsTool._format_inline_md
render_markdown_to_html = GenerateDocsTool.render_markdown_to_html


def generate_html_docs(
    run_dir: Path,
    version: str,
    root_dir: Path = Path("."),
    refresh_yaml: bool = False,
) -> None:
    GenerateDocsTool(root_dir=root_dir).execute(
        run_dir=run_dir, version=version, refresh_yaml=refresh_yaml
    )


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="GEO ETL - Docs Generator")
    parser.add_argument("version", type=str, nargs="?", default=None)
    parser.add_argument("--run-dir", type=str, required=True)
    parser.add_argument("--preserve-yaml", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    resolved_ver = (args.version or "").strip() or GenerateDocsTool().get_latest_version()
    generate_html_docs(Path(args.run_dir), resolved_ver, refresh_yaml=not bool(args.preserve_yaml))


__all__ = [
    "GenerateDocsTool",
    "_format_inline_md",
    "render_markdown_to_html",
    "generate_html_docs",
    "main",
]


if __name__ == "__main__":
    main()