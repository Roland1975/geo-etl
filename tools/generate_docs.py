#!/usr/bin/env python
# tools/generate_docs.py
# VERSION ID: DOC39
import sys
import argparse
import logging
from pathlib import Path
from typing import List, Tuple

try:
    import yaml
    from jinja2 import Environment, FileSystemLoader
except ImportError as e:
    print(f"❌ Python Import Error: {e}")
    print("💡 Please ensure 'PyYAML' and 'Jinja2' are installed (e.g., pip install PyYAML Jinja2).")
    sys.exit(1)

# Configure basic logging with colors for the orchestrator
logging.basicConfig(level=logging.INFO, format='\033[96m%(levelname)s:\033[0m %(message)s')
logger = logging.getLogger(__name__)

def main() -> None:
    """
    [UI-PORTAL-X] Data-Driven Documentation Generator
    Fuses YAML data contracts with Jinja2 templates to generate static HTML docs.
    """
    parser = argparse.ArgumentParser(description="GEO ETL - Data-Driven Documentation Generator")
    parser.add_argument("version", type=str, help="Target version (e.g., v0.36)")
    args = parser.parse_args()

    version: str = args.version
    docs_dir: Path = Path("docs") / version
    yaml_dir: Path = docs_dir / "yaml"
    tpl_dir: Path = docs_dir / "templates"
    html_dir: Path = docs_dir / "html"

    # [GLOBAL-ARC-27] Strict I/O validation (Fail-Fast)
    if not yaml_dir.exists() or not tpl_dir.exists():
        logger.error(f"[GLOBAL-ARC-27] Required directories (yaml/ or templates/) do not exist for version {version}.")
        sys.exit(1)

    html_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"🚀 Starting Data-Driven Documentation Generation for {version}...")
    logger.info(f"📂 Source YAML: {yaml_dir.as_posix()}")
    logger.info(f"📂 Source Templates: {tpl_dir.as_posix()}")
    logger.info(f"📂 Target HTML: {html_dir.as_posix()}")

    env = Environment(loader=FileSystemLoader(str(tpl_dir)))

    # Target mappings: (YAML Input, Jinja2 Template, HTML Output)
    targets: List[Tuple[str, str, str]] = [
        ("parquet_contracts.yaml", "parquet_contracts.html.j2", f"parquet_contracts_{version}.html"),
        ("pipeline.yaml", "pipeline.html.j2", f"pipeline_{version}.html"),
        ("specs.yaml", "specs.html.j2", f"specs_{version}.html")
    ]

    success_count = 0

    for yaml_file, tpl_file, out_file in targets:
        yaml_path = yaml_dir / yaml_file
        out_path = html_dir / out_file
        
        if not yaml_path.exists():
            logger.warning(f"⚠️ YAML source {yaml_file} not found in {yaml_dir.as_posix()}. Skipping.")
            continue
            
        try:
            # Load YAML Data
            with open(yaml_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
                
            # Render Jinja2 Template
            template = env.get_template(tpl_file)
            html_content = template.render(data)
            
            # Write Output HTML
            with open(out_path, 'w', encoding='utf-8') as f:
                f.write(html_content)
                
            logger.info(f"✅ Generated: {out_path.as_posix()}")
            success_count += 1
            
        except Exception as e:
            # [GLOBAL-ARC-27] Strict Exception Bubbling
            logger.error(f"[GLOBAL-ARC-27] Failed to process {yaml_file}: {e}")
            sys.exit(1)

    logger.info(f"🎉 Documentation generation completed successfully! ({success_count}/{len(targets)} files)")

if __name__ == "__main__":
    main()