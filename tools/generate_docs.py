# tools/generate_docs.py
# VERSION ID: 04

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

logger = logging.getLogger(__name__)

def generate_html_docs(run_dir: Path, version: str) -> None:
    """
    [UI-PORTAL-01] Data-Driven Documentation Generator (Time Capsule Mode)
    Fuses the Run's unified YAML data contracts with Jinja2 templates.
    """
    yaml_dir = run_dir / "yaml"
    html_dir = run_dir / "html"
    tpl_dir = Path("tools") / "templates"

    if not tpl_dir.exists():
        logger.error(f"[GLOBAL-ARC-27] Required directory {tpl_dir.as_posix()} does not exist.")
        return

    html_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"🚀 Generating HTML Documentation Time Capsule for Run...")

    env = Environment(loader=FileSystemLoader(str(tpl_dir)))

    # Target mappings: (YAML Input Path, Jinja2 Template, HTML Output)
    targets: List[Tuple[Path, str, str]] = [
        (yaml_dir / "parquet_contracts.yaml", "parquet_contracts.html.j2", "parquet_contracts.html"),
        (yaml_dir / "pipeline.yaml", "pipeline.html.j2", "pipeline.html"),
        (yaml_dir / "specs.yaml", "specs.html.j2", "specs.html"),
        (yaml_dir / "pipeline.yaml", "configuration.html.j2", "configuration.html")
    ]

    success_count = 0

    for yaml_path, tpl_file, out_file in targets:
        out_path = html_dir / out_file
        
        # [GLOBAL-ARC-4] Strict Fail-Fast instead of a silent warning
        if not yaml_path.exists():
            raise FileNotFoundError(f"[GLOBAL-ARC-4] Time Capsule integrity failed: Missing YAML source {yaml_path.name}.")
            
        try:
            with open(yaml_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
                
            # --- CORRECTION ANOMALIE 1 : Injection dynamique absolue de la version ---
            if "document" not in data:
                data["document"] = {}
            data["document"]["version"] = version
            # --------------------------------------------------------------------------
                
            template = env.get_template(tpl_file)
            html_content = template.render(data)
            
            with open(out_path, 'w', encoding='utf-8') as f:
                f.write(html_content)
                
            logger.info(f"   ✅ Generated: {out_path.name}")
            success_count += 1
            
        except Exception as e:
            # [GLOBAL-ARC-27] Strict Exception Bubbling
            logger.error(f"[GLOBAL-ARC-27] Failed to process {yaml_path.name}: {e}")
            raise e

    logger.info(f"🎉 Documentation capsule generated successfully! ({success_count}/{len(targets)} files)")


def main() -> None:
    """Standalone CLI execution"""
    parser = argparse.ArgumentParser(description="GEO ETL - Docs Generator")
    parser.add_argument("version", type=str, help="Target macro-version directory (e.g., vX.XX)")
    parser.add_argument("--run-dir", type=str, required=True, help="Target Run Directory")
    args = parser.parse_args()
    
    logging.basicConfig(level=logging.INFO, format='\033[96m%(levelname)s:\033[0m %(message)s')
    generate_html_docs(Path(args.run_dir), args.version)


if __name__ == "__main__":
    main()