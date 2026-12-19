#!/usr/bin/env python3
# tools/export_infra_maps.py

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, List, Mapping, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))

from config.settings import load_config
from core.logic_infra_build_isochrones_res9 import export_infra_maps
from tools.base_tool import BaseCLITool


class ExportInfraMapsTool(BaseCLITool):
    """[TOOL-DEVEX-02] CLI tool exporting the 4 geojson.io diagnostic maps into global.infra_maps_dir."""

    def execute(
        self,
        profile_override: Optional[str] = None,
        config_override: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        cfg: Mapping[str, Any] = (
            config_override
            if config_override is not None
            else (self.config if self.config is not None else load_config(dag_name="infra"))
        )
        return export_infra_maps(cfg, profile_override=profile_override)


def main(argv: Optional[List[str]] = None) -> int:
    """[TOOL-DEVEX-02] Standalone CLI entrypoint for `make infra-map`."""
    parser = argparse.ArgumentParser(description="Export the 4 geojson.io diagnostic maps into data/infra/maps/.")
    parser.add_argument("--profile", type=str, default=None, help="Optional GTFS profile_id override.")
    args = parser.parse_args(argv)
    try:
        res = ExportInfraMapsTool().execute(profile_override=args.profile)
    except (KeyError, ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}")
        return 1
    print(f"Exported 4 infra GeoJSON maps to {res['maps_dir'].as_posix()} (profile={res['profile_id']}, tiles_hash={res['tiles_hash']}):")
    for key, fpath in res["files"].items():
        cnt = res["feature_counts"][key]
        print(f"  - {fpath.name}: {cnt} features ({fpath.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
