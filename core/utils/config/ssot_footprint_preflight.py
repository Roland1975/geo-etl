# core/utils/config/ssot_footprint_preflight.py

import csv
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from core.utils.config.ssot_footprint_resolver import resolve_active_csv_footprint


def load_ssot_csv_rows(root_dir: Path = Path(".")) -> Dict[str, List[Dict[str, str]]]:
    """[GLOBAL-ARC-30] Loads all config/csv/*.csv files stripping comment (#) and blank lines."""
    csv_dir = root_dir / "config/csv" if (root_dir / "config/csv").is_dir() else root_dir
    if not csv_dir.is_dir():
        return {}
    out: Dict[str, List[Dict[str, str]]] = {}
    for cf in sorted(csv_dir.glob("*.csv")):
        lines = [ln for ln in cf.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        out[cf.name] = [dict(r) for r in csv.DictReader(lines)]
    return out


def verify_active_footprint_preflight(
    config: Mapping[str, Any],
    toi_slug: Optional[str] = None,
    root_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-30] [GLOBAL-DEF-TOI] Fail-Fast pre-flight verifying CSV footprint invariants I1..I9 before DAG execution."""
    if root_dir is not None:
        csv_dir = root_dir / "config/csv" if (root_dir / "config/csv").is_dir() else root_dir
    elif "global.perimeters_toi_cfg_csv" in config:
        csv_dir = Path(str(config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'")).parent
    else:
        csv_dir = Path("config/csv")
    csv_rows = load_ssot_csv_rows(csv_dir)
    if not csv_rows:
        return {
            "active_perimeters": set(),
            "active_countries": set(),
            "active_bundles": set(),
            "active_gtfs_profiles": set(),
            "active_operators": set(),
            "active_transit_tuples": set(),
            "issues": [],
        }
    target_toi = toi_slug
    if target_toi is None and "global.active_toi" in config:
        target_toi = str(config["global.active_toi"]).strip().strip('"').strip("'")
    fp = resolve_active_csv_footprint(csv_rows, toi_slug=target_toi)
    if fp["issues"]:
        summary = "\n  - ".join(fp["issues"])
        raise ValueError(
            f"[GLOBAL-ARC-30] [GLOBAL-DEF-TOI] Active CSV footprint pre-flight failed for TOI '{target_toi}':\n  - {summary}"
        )
    return fp
