# tools/build_valhalla_isochrones.py

import argparse
import logging
from pathlib import Path
import sys
from typing import Any, Dict, Optional, Sequence

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config.settings import CONFIG
from core.logic_infra_build_isochrones_res9 import _polyfill_isochrone_chunk_worker, execute_valhalla_isochrones
from core.mixins.infra_build_isochrones_res9 import IsoExporterMixin, IsoFetcherMixin, IsoOriginsMixin, IsoPyramidMixin
from tools.base_tool import BaseCLITool

__all__ = ["ValhallaIsochronesTool", "_polyfill_isochrone_chunk_worker"]


class ValhallaIsochronesTool(IsoPyramidMixin, IsoOriginsMixin, IsoFetcherMixin, IsoExporterMixin, BaseCLITool):
    """[REG-VAL-10], [REG-VAL-12] & [GLOBAL-ARC-48] Incremental H3 Res 6 offline Valhalla isochrone generator (Res 9 & Pyramid v3)."""

    def execute(
        self, toi_override: Optional[str] = None, modes_override: Optional[str] = None,
        origins_parquet: Optional[Path] = None, skip_health_check: bool = False,
        config_override: Optional[Dict[str, Any]] = None, h3_res6_override: Optional[Sequence[str]] = None,
        force_rebuild: bool = False, cache_layout: str = "legacy_v2",
        habitable_origins_parquet: Optional[Path] = None, lineage_hashes: Optional[Dict[str, str]] = None,
        scope_filter: Optional[str] = None,
    ) -> Dict[str, Any]:
        return execute_valhalla_isochrones(
            self,
            config_override if config_override is not None else self.config,
            toi_override=toi_override,
            modes_override=modes_override,
            origins_parquet=origins_parquet,
            skip_health_check=skip_health_check,
            h3_res6_override=h3_res6_override,
            force_rebuild=force_rebuild,
            cache_layout=cache_layout,
            habitable_origins_parquet=habitable_origins_parquet,
            lineage_hashes=lineage_hashes,
            scope_filter=scope_filter,
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Build offline Valhalla H3 Res 9 isochrones partitioned by H3 Res 6.")
    for flag, hlp in (("--toi", "TOI key."), ("--modes", "Comma-separated modes subset."), ("--h3-res6", "Comma-separated H3 Res 6 hex tile IDs.")):
        parser.add_argument(flag, type=str, default=None, help=hlp)
    parser.add_argument("--origins-parquet", type=Path, default=None, help="Optional Parquet file supplying H3 origins.")
    parser.add_argument("--layout", type=str, default="legacy_v2", help="Cache layout ('legacy_v2' or 'h3_res6_v3').")
    parser.add_argument("--scope-filter", type=str, choices=("shared", "profile"), default=None, help="Optional v3 pyramid scope filter ('shared' or 'profile').")
    parser.add_argument("--habitable-origins-parquet", type=Path, default=None, help="Optional Overture v3 ov_origins_res11.parquet habitable mask.")
    parser.add_argument("--force-rebuild", action="store_true", help="Force full rebuild of target H3 Res 6 tiles.")
    parser.add_argument("--skip-health-check", action="store_true", help="Skip live Valhalla multimodal health guard.")
    cli_args = parser.parse_args()
    h3_ov = [t.strip() for t in cli_args.h3_res6.split(",") if t.strip()] if cli_args.h3_res6 else None
    ValhallaIsochronesTool(config=CONFIG).execute(
        toi_override=cli_args.toi, modes_override=cli_args.modes, origins_parquet=cli_args.origins_parquet,
        skip_health_check=bool(cli_args.skip_health_check), h3_res6_override=h3_ov, force_rebuild=bool(cli_args.force_rebuild),
        cache_layout=str(cli_args.layout), habitable_origins_parquet=cli_args.habitable_origins_parquet,
        scope_filter=cli_args.scope_filter,
    )
