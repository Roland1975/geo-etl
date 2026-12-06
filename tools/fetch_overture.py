# tools/fetch_overture.py

import argparse
import logging
from pathlib import Path
import sys
from typing import Any, Dict, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config.settings import StrictConfig, load_config
from core.logic_overture_fetch_raw import OvertureFetchRawLogic
from core.utils.utils_execution import resolve_active_overture_release
from tools.base_tool import BaseCLITool

logger = logging.getLogger(__name__)


class FetchOvertureTool(BaseCLITool):
    """[TOOL-DEVEX-03] & [REG-DL-03] OOP CLI delegating Overture Maps atomic fetch to OvertureFetchRawLogic."""

    def execute(
        self,
        dataset_override: Optional[str] = None,
        fetch_all: bool = True,
        release_override: Optional[str] = None,
        force_refetch: Optional[bool] = None,
    ) -> Dict[str, Any]:
        eff_cfg = StrictConfig(self.config)
        if dataset_override is not None and str(dataset_override).strip():
            candidate_dataset = str(dataset_override).strip()
        elif "global.overture_source_dataset" in eff_cfg:
            candidate_dataset = str(eff_cfg["global.overture_source_dataset"]).strip()
        elif "ingest_overture_transit.overture_source_dataset" in eff_cfg:
            candidate_dataset = str(eff_cfg["ingest_overture_transit.overture_source_dataset"]).strip()
        else:
            candidate_dataset = str(eff_cfg["overture_fetch_raw.candidate_dataset"]).strip()

        if release_override is not None and str(release_override).strip():
            candidate_release = str(release_override).strip()
            if candidate_release.lower() == "active":
                candidate_release = resolve_active_overture_release(eff_cfg)
        elif "global.overture_release" in eff_cfg or "ingest_overture_transit.overture_release" in eff_cfg:
            candidate_release = resolve_active_overture_release(eff_cfg)
        else:
            candidate_release = str(eff_cfg["overture_fetch_raw.candidate_release"]).strip()
            if candidate_release.lower() == "active":
                candidate_release = resolve_active_overture_release(eff_cfg)

        eff_cfg["overture_fetch_raw.candidate_dataset"] = candidate_dataset
        eff_cfg["overture_fetch_raw.candidate_release"] = candidate_release
        eff_cfg["overture_fetch_raw.lean_mode"] = not bool(fetch_all)
        if force_refetch is not None:
            eff_cfg["overture_fetch_raw.force_refetch"] = bool(force_refetch)
        eff_cfg["overture_fetch_raw.export_ascii_reports"] = False

        return OvertureFetchRawLogic(conn=None, config=eff_cfg).process_fetch_raw(
            run_dir=None,
            out_dir=None,
        )


def fetch_overture(
    dataset_override: Optional[str] = None,
    fetch_all: bool = True,
    release_override: Optional[str] = None,
    force_refetch: Optional[bool] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-03] & [REG-DL-03] Compatibility facade delegating to FetchOvertureTool."""
    return FetchOvertureTool(config=load_config()).execute(
        dataset_override=dataset_override,
        fetch_all=fetch_all,
        release_override=release_override,
        force_refetch=force_refetch,
    )


__all__ = ["FetchOvertureTool", "fetch_overture"]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Fetch Overture Maps Data (Defaults to all 15 Overture schemas).")
    parser.add_argument("--dataset", type=str, default=None, help="Override dataset name (global.toi_<dataset>).")
    parser.add_argument("--release", type=str, default=None, help="Override Overture Maps release tag.")
    parser.add_argument("--all", action="store_true", default=True, help="Download all 15 Overture schemas (default).")
    parser.add_argument("--lean", action="store_true", help="Restrict download to active schemas in INI.")
    parser.add_argument("--force-refetch", action="store_true", help="Force re-download even if valid Parquets exist.")
    args = parser.parse_args()

    fetch_overture(
        dataset_override=args.dataset,
        fetch_all=(not bool(args.lean)),
        release_override=args.release,
        force_refetch=True if args.force_refetch else None,
    )
