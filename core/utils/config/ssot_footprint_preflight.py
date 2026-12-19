# core/utils/config/ssot_footprint_preflight.py

import csv
from datetime import datetime
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Set

from core.utils.config.ssot_footprint_resolver import resolve_active_csv_footprint

_VALID_GTFS_MODES = {"tram", "metro", "rail", "bus"}
_VALID_GTFS_CATEGORIES = {"heavy_surface", "heavy_grade_separated", "heavy_national_rail", "surface_bus"}
_VALID_FALLBACK_MODES = {"NONE", "OVERTURE_STANDARD_GAUGE"}
_RELEASE_TAG_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_PRUNE_SCOPE_RE = re.compile(r"^[A-Z0-9_]+$")
_RAW_SRC_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_SOURCES_COLS = (
    "operator_name", "country_iso2", "folder_name", "id_prefix", "enabled", "default_stop_label",
    "default_route_label", "rail_fallback_mode", "rail_fallback_exclude_subclasses_pipe",
    "operator_release_tag", "fallback_release_tag", "valid_from", "valid_to", "prune_polygon_scope",
    "raw_source_key", "source_agency_id_filter", "exclude_agency_ids_pipe",
    "contract_ref", "code_entrypoint",
)
_ROUTE_TYPES_COLS = (
    "gtfs_route_type_code", "mode", "category", "stop_label",
    "route_label", "enabled", "contract_ref", "code_entrypoint",
)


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
    else:
        csv_dir = Path(str(config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'")).parent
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


def load_gtfs_sources_cfg(config: Mapping[str, Any]) -> List[Dict[str, str]]:
    """[REG-GTFS-01] [GLOBAL-ARC-25] Loads and strictly validates gtfs_sources_cfg.csv."""
    csv_path = Path(str(config["global.gtfs_sources_cfg_csv"]))
    if not csv_path.is_file():
        raise FileNotFoundError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Missing GTFS sources CSV: {csv_path}")
    lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    reader = csv.DictReader(lines)
    if not reader.fieldnames or any(c not in reader.fieldnames for c in _SOURCES_COLS):
        raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid columns in {csv_path}: {reader.fieldnames}")
    seen_ops: Set[str] = set()
    rows: List[Dict[str, str]] = []
    for idx, raw_row in enumerate(reader, start=1):
        clean_row: Dict[str, str] = {}
        for col in _SOURCES_COLS:
            val = raw_row[col]
            if val is None or not val.strip() or val.strip().upper() == "NULL":
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Empty/NULL '{col}' at row {idx} of {csv_path}")
            clean_row[col] = val.strip()
        if clean_row["operator_name"] in seen_ops:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Duplicate operator_name='{clean_row['operator_name']}' at row {idx}")
        seen_ops.add(clean_row["operator_name"])
        if not re.fullmatch(r"\*|[A-Z]{2}", clean_row["country_iso2"]):
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid country_iso2='{clean_row['country_iso2']}' at row {idx}")
        if clean_row["enabled"] not in ("true", "false"):
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid enabled='{clean_row['enabled']}' at row {idx}")
        if clean_row["rail_fallback_mode"] not in _VALID_FALLBACK_MODES:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid rail_fallback_mode='{clean_row['rail_fallback_mode']}' at row {idx}")
        if not _RELEASE_TAG_RE.fullmatch(clean_row["operator_release_tag"]) or clean_row["operator_release_tag"] == "NONE":
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid operator_release_tag='{clean_row['operator_release_tag']}' at row {idx}")
        if clean_row["fallback_release_tag"] != "NONE" and not _RELEASE_TAG_RE.fullmatch(clean_row["fallback_release_tag"]):
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid fallback_release_tag='{clean_row['fallback_release_tag']}' at row {idx}")
        try:
            v_from = datetime.strptime(clean_row["valid_from"], "%Y-%m-%d")
            v_to = datetime.strptime(clean_row["valid_to"], "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid valid_from/valid_to dates at row {idx}") from exc
        if v_from > v_to:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Inverted validity window '{clean_row['valid_from']}' > '{clean_row['valid_to']}' at row {idx}")
        if clean_row["prune_polygon_scope"] != "INHERIT" and not _PRUNE_SCOPE_RE.fullmatch(clean_row["prune_polygon_scope"]):
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid prune_polygon_scope='{clean_row['prune_polygon_scope']}' at row {idx}")
        if not _RAW_SRC_KEY_RE.fullmatch(clean_row["raw_source_key"]) or not clean_row["source_agency_id_filter"] or not clean_row["exclude_agency_ids_pipe"]:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid raw_source_key/agency filter at row {idx}")
        rows.append(clean_row)
    if not rows:
        raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Empty GTFS sources CSV: {csv_path}")
    return rows


def load_gtfs_route_types_cfg(config: Mapping[str, Any]) -> List[Dict[str, str]]:
    """[REG-GTFS-01] [GLOBAL-ARC-25] Loads and strictly validates gtfs_route_types_cfg.csv."""
    csv_path = Path(str(config["global.gtfs_route_types_cfg_csv"]))
    if not csv_path.is_file():
        raise FileNotFoundError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Missing GTFS route types CSV: {csv_path}")
    lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    reader = csv.DictReader(lines)
    if not reader.fieldnames or any(c not in reader.fieldnames for c in _ROUTE_TYPES_COLS):
        raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid columns in {csv_path}: {reader.fieldnames}")
    rows: List[Dict[str, str]] = []
    for idx, raw_row in enumerate(reader, start=1):
        clean_row: Dict[str, str] = {}
        for col in _ROUTE_TYPES_COLS:
            val = raw_row[col]
            if val is None or not val.strip() or val.strip().upper() == "NULL":
                raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Empty/NULL '{col}' at row {idx} of {csv_path}")
            clean_row[col] = val.strip()
        if clean_row["enabled"] not in ("true", "false"):
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid enabled='{clean_row['enabled']}' at row {idx}")
        if clean_row["mode"] not in _VALID_GTFS_MODES:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid mode='{clean_row['mode']}' at row {idx}")
        if clean_row["category"] not in _VALID_GTFS_CATEGORIES:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Invalid category='{clean_row['category']}' at row {idx}")
        try:
            int(clean_row["gtfs_route_type_code"])
        except ValueError as exc:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Non-integer gtfs_route_type_code at row {idx}") from exc
        rows.append(clean_row)
    if not rows:
        raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-25] Empty GTFS route types CSV: {csv_path}")
    return rows
