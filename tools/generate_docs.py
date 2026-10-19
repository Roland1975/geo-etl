# tools/generate_docs.py
# VERSION ID: 08

import argparse
import logging
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

sys.path.append(str(Path(__file__).parent.parent))

try:
    import yaml
    from jinja2 import Environment, FileSystemLoader
except ImportError as e:
    print(f"❌ Python Import Error: {e}")
    sys.exit(1)

from tools.utils_markdown import _format_inline_md, render_markdown_to_html

logger = logging.getLogger(__name__)

__all__ = ["_format_inline_md", "render_markdown_to_html", "generate_html_docs", "main"]


def _populate_yaml_capsule(run_dir: Path, version: str, root_dir: Path) -> None:
    from core.parquet_contracts import ParquetContractValidator
    from core.utils_logging_cli import build_consolidated_yaml

    yaml_dir = run_dir / "yaml"
    yaml_dir.mkdir(parents=True, exist_ok=True)
    payloads = [
        ("pipeline.yaml", build_consolidated_yaml(root_dir / "docs" / version / "yaml" / "pipeline", "steps")),
        ("specs.yaml", build_consolidated_yaml(root_dir / "docs" / version / "yaml" / "specs", "specifications")),
        ("parquet_contracts.yaml", ParquetContractValidator._load_yaml()),
    ]
    for fname, payload in payloads:
        if payload:
            with open(yaml_dir / fname, "w", encoding="utf-8") as f:
                yaml.dump(payload, f, sort_keys=False, allow_unicode=True)


def generate_html_docs(
    run_dir: Path,
    version: str,
    root_dir: Path = Path("."),
    refresh_yaml: bool = False
) -> None:
    """
    [GLOBAL-ARC-4] Data-Driven & Markdown Documentation Generator (Time Capsule Mode).
    """
    yaml_dir = run_dir / "yaml"
    html_dir = run_dir / "html"
    md_out_dir = run_dir / "md"
    tpl_dir = (root_dir / "tools" / "templates") if (root_dir / "tools" / "templates").exists() else (Path("tools") / "templates")
    if not tpl_dir.exists():
        logger.error(f"[GLOBAL-ARC-27] Required directory {tpl_dir.as_posix()} does not exist.")
        return

    if refresh_yaml:
        _populate_yaml_capsule(run_dir, version, root_dir)

    html_dir.mkdir(parents=True, exist_ok=True)
    md_out_dir.mkdir(parents=True, exist_ok=True)
    logger.info("🚀 Generating HTML Documentation Time Capsule (YAML Contracts + Markdown Guides)...")

    env = Environment(loader=FileSystemLoader(str(tpl_dir)))
    yaml_targets: List[Tuple[Path, str, str]] = [
        (yaml_dir / "parquet_contracts.yaml", "parquet_contracts.html.j2", "parquet_contracts.html"),
        (yaml_dir / "pipeline.yaml", "pipeline.html.j2", "pipeline.html"),
        (yaml_dir / "specs.yaml", "specs.html.j2", "specs.html"),
        (yaml_dir / "pipeline.yaml", "configuration.html.j2", "configuration.html"),
    ]

    md_sources: List[Tuple[Path, str, str]] = []
    if (root_dir / "README.md").exists():
        md_sources.append((root_dir / "README.md", "README.html", "README"))
    if (root_dir / "docs" / "guides").exists():
        for g_file in sorted((root_dir / "docs" / "guides").glob("*.md")):
            md_sources.append((g_file, f"{g_file.stem}.html", g_file.stem))

    nav_links: List[Dict[str, str]] = [
        {"href": "README.html", "label": "README"},
        {"href": "pipeline.html", "label": "Pipeline"},
        {"href": "specs.html", "label": "Specs"},
        {"href": "parquet_contracts.html", "label": "Contracts"},
        {"href": "configuration.html", "label": "Config (INI)"},
        *[{"href": out_n, "label": lbl} for _, out_n, lbl in md_sources if out_n != "README.html"],
    ]

    for yaml_path, tpl_file, out_file in yaml_targets:
        if not yaml_path.exists():
            raise FileNotFoundError(f"[GLOBAL-ARC-4] Time Capsule integrity failed: Missing YAML source {yaml_path.name}.")
        with open(yaml_path, "r", encoding="utf-8") as f:
            data: Dict[str, Any] = yaml.safe_load(f) or {}
        data.setdefault("document", {})["version"] = version
        (html_dir / out_file).write_text(env.get_template(tpl_file).render(data), encoding="utf-8")
        logger.info(f"   ✅ Generated YAML HTML: {out_file}")

    md_template = env.get_template("markdown_doc.html.j2")
    for md_path, out_html_name, label in md_sources:
        shutil.copy2(md_path, md_out_dir / md_path.name)
        html_str = md_template.render(
            title=label, version=version, source_path=md_path.as_posix(),
            current_file=out_html_name, nav_links=nav_links,
            content_html=render_markdown_to_html(md_path.read_text(encoding="utf-8"))
        )
        (html_dir / out_html_name).write_text(html_str, encoding="utf-8")
        logger.info(f"   ✅ Generated Markdown HTML: {out_html_name}")


def main() -> None:
    parser = argparse.ArgumentParser(description="GEO ETL - Docs Generator")
    parser.add_argument("version", type=str, help="Target macro-version directory (e.g., v1.10)")
    parser.add_argument("--run-dir", type=str, required=True, help="Target Run Directory")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    generate_html_docs(Path(args.run_dir), args.version, refresh_yaml=True)


if __name__ == "__main__":
    main()