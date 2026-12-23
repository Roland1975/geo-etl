# tools/build_portal.py

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, Optional, Sequence

from core.logic_build_portal import PortalBuilderProcessor
from tools.base_tool import ANSI_BOLD_CYAN, ANSI_BOLD_GREEN, BaseCLITool, colorize


class BuildPortalTool(BaseCLITool):
    """[BUILDER-BUILD-03] CLI wrapper for public Jinja2 portal and Datarade editorial kit generation."""

    def execute(self, target: str = "public", emit_json: bool = False) -> Dict[str, Any]:
        processor = PortalBuilderProcessor(root_dir=self.root_dir, config=self.config)
        result = processor.run_build(target=target)
        if emit_json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(colorize(f"[BUILD-PORTAL] target={result['target']} | version={result['catalog_version']} | ssot={result['ssot_build_id']} (available={result['ssot_available']})", ANSI_BOLD_CYAN))
            if "public" in result:
                pub = result["public"]
                print(colorize(f"  [PUBLIC OK] {pub['public_dist_dir']} ({pub['rendered_pages_count']} Jinja pages, {pub['sample_pages_count']} sample pages, {pub['total_files_count']} total files)", ANSI_BOLD_GREEN))
            if "datarade" in result:
                dr = result["datarade"]
                print(colorize(f"  [DATARADE OK] {dr['datarade_dist_dir']} ({dr['listings_count']} listings, {dr['sample_pages_count']} sample pages, {dr['total_files_count']} total files, guards={dr['guards_status']})", ANSI_BOLD_GREEN))
        return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[BUILDER-BUILD-03] Build isfyou.com public portal and Datarade editorial kit artifacts.")
    parser.add_argument("--target", choices=("public", "datarade", "all"), default="public")
    parser.add_argument("--root-dir", default=".")
    parser.add_argument("--json", action="store_true", dest="emit_json")
    args = parser.parse_args(argv)
    BuildPortalTool(root_dir=Path(args.root_dir)).execute(target=args.target, emit_json=bool(args.emit_json))
    return 0


if __name__ == "__main__":
    sys.exit(main())
