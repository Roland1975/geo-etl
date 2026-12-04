#!/usr/bin/env python3
# tools/export_infra_maps.py

import argparse
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Mapping, Optional
import duckdb

sys.path.append(str(Path(__file__).resolve().parent.parent))

from config.settings import load_config
from core.engine import get_duckdb_connection
from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.geometry.infra_maps_geojson import (
    build_osm_and_overture_footprints_geojson,
    build_profile_coverage_geojson,
    build_profiles_bboxes_geojson,
    build_toi_perimeters_crescendo_geojson,
)
from tools.base_tool import BaseCLITool

logger = logging.getLogger(__name__)


def _write_geojson_atomic(out_path: Path, payload: Mapping[str, Any]) -> Path:
    """[TOOL-DEVEX-02] [GLOBAL-ARC-27] Atomically writes a GeoJSON payload via temp file + os.replace()."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.parent / f".{out_path.name}.tmp.{os.getpid()}"
    try:
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, out_path)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"[TOOL-DEVEX-02] [GLOBAL-ARC-27] Atomic GeoJSON write failed for '{out_path.as_posix()}': {exc}"
        ) from exc
    return out_path


def export_infra_maps(
    config: Mapping[str, Any],
    profile_override: Optional[str] = None,
    conn: Optional[duckdb.DuckDBPyConnection] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-02] [REG-VAL-11] Exports the 4 geojson.io diagnostic maps atomically into global.infra_maps_dir."""
    maps_raw = str(config["global.infra_maps_dir"]).strip().strip('"').strip("'")
    if not maps_raw:
        raise ValueError("[TOOL-DEVEX-02] [GLOBAL-ARC-25] Empty global.infra_maps_dir configuration.")
    maps_dir = Path(maps_raw)

    norm_prof = (
        profile_override.strip().strip('"').strip("'")
        if (profile_override is not None and profile_override.strip())
        else None
    )
    try:
        prof = resolve_active_gtfs_profile(config, profile_id_override=norm_prof)
    except (KeyError, ValueError) as exc:
        raise ValueError(f"[TOOL-DEVEX-02] [GLOBAL-ARC-27] Invalid GTFS profile selection: {exc}") from exc

    eff_cfg = dict(config)
    eff_cfg["global.active_gtfs_profile"] = str(prof["profile_id"])
    eff_cfg["global.active_osm_bundle"] = str(prof["osm_bundle_id"])
    cache_info = resolve_valhalla_cache_paths(eff_cfg)
    pid = str(cache_info["profile_id"])
    th = str(cache_info["tiles_hash"])

    owned_conn: Optional[duckdb.DuckDBPyConnection] = None
    active_conn = conn
    if active_conn is None and "global.overture_base_dir" in eff_cfg:
        act_dir = Path(str(eff_cfg["global.overture_base_dir"]).strip().strip('"').strip("'")) / "active"
        if act_dir.is_dir() and any(act_dir.glob("*/raw_divisions_division_area_*.parquet")):
            owned_conn = get_duckdb_connection(
                {"engine.mode": "memory", "engine.temp_dir": str(eff_cfg["engine.temp_dir"])},
                context_id="infra_maps_geojson",
            )
            active_conn = owned_conn

    try:
        p1 = build_profiles_bboxes_geojson(eff_cfg)
        p2 = build_toi_perimeters_crescendo_geojson(eff_cfg, conn=active_conn)
        p3 = build_profile_coverage_geojson(eff_cfg, profile_id_override=pid)
        p4 = build_osm_and_overture_footprints_geojson(eff_cfg, conn=active_conn)
    finally:
        if owned_conn is not None:
            owned_conn.close()

    f1 = _write_geojson_atomic(maps_dir / "01_profiles_bboxes.geojson", p1)
    f2 = _write_geojson_atomic(maps_dir / "02_toi_perimeters_crescendo.geojson", p2)
    f3 = _write_geojson_atomic(maps_dir / f"03_{pid}__{th}_coverage.geojson", p3)
    f4 = _write_geojson_atomic(maps_dir / "04_osm_and_overture_footprints.geojson", p4)
    return {
        "maps_dir": maps_dir,
        "profile_id": pid,
        "tiles_hash": th,
        "files": {
            "profiles_bboxes": f1,
            "toi_perimeters_crescendo": f2,
            "profile_coverage": f3,
            "osm_and_overture_footprints": f4,
        },
        "feature_counts": {
            "profiles_bboxes": len(p1["features"]),
            "toi_perimeters_crescendo": len(p2["features"]),
            "profile_coverage": len(p3["features"]),
            "osm_and_overture_footprints": len(p4["features"]),
        },
    }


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
