# steps/utils_audit_semantic.py
# VERSION ID: 01

import re
import h3
import duckdb
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from config.settings import OVERTURE_SCHEMAS
from steps.utils_semantic_queries import (
    get_top_level_struct_keys,
    get_field_stats,
    get_field_distribution,
    get_confidence_distribution,
    get_spatial_and_h3_stats
)

logger = logging.getLogger(__name__)

_SORTED_SCHEMAS = sorted(OVERTURE_SCHEMAS, key=len, reverse=True)


def _resolve_theme_and_type(conn: duckdb.DuckDBPyConnection, file_path: Path) -> Optional[Tuple[str, str]]:
    """
    Deterministically resolves (theme, feature_type) against OVERTURE_SCHEMAS
    so multi-underscore types (e.g., base_land_use, buildings_building_part) never truncate.
    """
    stem = file_path.stem
    if stem.startswith("raw_"):
        stem = stem[4:]

    for schema in _SORTED_SCHEMAS:
        if stem == schema or stem.startswith(f"{schema}_"):
            theme, ftype = schema.split("_", 1)
            return theme, ftype

    try:
        row = conn.execute(f"SELECT theme, type FROM read_parquet('{file_path.as_posix()}') LIMIT 1").fetchone()
        if row and row[0] and row[1]:
            return str(row[0]), str(row[1])
    except Exception:
        pass

    file_pattern = re.compile(r"^([a-z]+)_([a-z_]+?)_[a-zA-Z0-9_]+$")
    match = file_pattern.search(stem)
    if match:
        return match.group(1), match.group(2)

    return None


def get_toi_h3_totals(config: Dict[str, Any]) -> Dict[int, int]:
    totals: Dict[int, int] = {}
    try:
        if "global.toi" not in config:
            return totals

        bbox = config["global.toi"]
        if not bbox or len(bbox) != 4:
            return totals

        min_lon, min_lat, max_lon, max_lat = bbox
        geo_json = {
            "type": "Polygon",
            "coordinates": [[[min_lon, min_lat], [min_lon, max_lat], [max_lon, max_lat], [max_lon, min_lat], [min_lon, min_lat]]]
        }

        for res in [8, 9, 10, 11, 12]:
            if hasattr(h3, "polygon_to_cells"):
                cells = h3.polygon_to_cells(h3.geo_to_h3shape(geo_json), res)
            else:
                cells = h3.polyfill(geo_json, res, geo_json_conformant=True)  # type: ignore
            totals[res] = len(cells)
    except Exception as e:
        logger.warning(f"Could not compute TOI H3 totals for audit: {e}")
    return totals


def generate_semantic_audit_data(
    conn: duckdb.DuckDBPyConnection,
    parquet_files: List[Path],
    qa_role: str,
    toi_h3_totals: Dict[int, int]
) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-02] Generates the semantic matrix dictionary mapped dynamically via qa_role.
    """
    results: Dict[str, Any] = {}

    for file_path in parquet_files:
        resolved = _resolve_theme_and_type(conn, file_path)
        if not resolved:
            continue
        theme, feature_type = resolved

        schema_key = f"{theme}_{feature_type}"
        str_path = file_path.as_posix()

        try:
            res_tot = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
            total_rows = res_tot[0] if res_tot else 0
        except duckdb.Error:
            total_rows = 0

        try:
            root_cols_res = conn.execute(
                f"SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}'))"
            ).fetchall()
            root_cols = [str(r[0]) for r in root_cols_res if r[0] != "misc"]
        except duckdb.Error:
            continue

        root_stats = {}
        for col in root_cols:
            skip_top10 = col in [
                "id", "geometry", "geom_3812", "clipped_geom",
                "isochrone_geom", "geom_valhalla", "geom_h3_hull", "update_time", "updatetime"
            ]
            is_arr = col.startswith("h3_res") and qa_role in ["spatial_indexing", "semantic_filtering"]
            stats = get_field_stats(conn, str_path, f'"{col}"', is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)
            if stats["pct"] > 0:
                root_stats[col] = stats

        try:
            misc_type_res = conn.execute(
                f"SELECT column_type FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}')) WHERE column_name = 'misc'"
            ).fetchone()
            all_misc_keys = get_top_level_struct_keys(str(misc_type_res[0])) if misc_type_res else []
        except duckdb.BinderException:
            all_misc_keys = []

        semantic_reserved = {"class", "subclass", "subtype", "basic_category", "category", "confidence", "sources", "categories"}
        dynamic_contextual_keys = [k for k in all_misc_keys if k not in semantic_reserved]

        sem_paths = {
            "subtype": 'misc."subtype"',
            "class": 'misc."class"',
            "subclass": 'misc."subclass"',
            "basic_category": 'misc."basic_category"',
            "confidence": 'misc."confidence"',
            "sources_confidence": 'misc.sources[1]."confidence"',
            "cat_primary": 'misc."category"',
            "cat_alternate": 'misc.categories."alternate"'
        }

        semantic_stats = {}
        distributions: Dict[str, Any] = {}

        for k, path in sem_paths.items():
            stats = get_field_stats(conn, str_path, path, toi_h3_totals=toi_h3_totals)

            if k == "cat_primary" and stats["pct"] == 0:
                stats = get_field_stats(conn, str_path, 'misc.categories."primary"', toi_h3_totals=toi_h3_totals)
                if stats["pct"] > 0:
                    path = 'misc.categories."primary"'

            if stats["pct"] > 0:
                semantic_stats[k] = stats
                null_pct = 100.0 - stats["pct"]
                values = (
                    get_confidence_distribution(conn, str_path, path)
                    if "confidence" in k
                    else get_field_distribution(conn, str_path, path)
                )
                distributions[k] = {"null_pct": null_pct, "values": values}

        com_paths = {"id": '"id"', "geometry": '"geometry"', "theme": '"theme"', "type": '"type"', "version": '"version"'}
        for c in root_cols:
            if c.startswith("h3_res"):
                com_paths[c] = f'"{c}"'

        common_stats = {}
        for k, path in com_paths.items():
            skip_top10 = k in ["id", "geometry", "geom_3812"]
            is_arr = k.startswith("h3_res") and qa_role in ["spatial_indexing", "semantic_filtering"]
            stats = get_field_stats(conn, str_path, path, is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)
            if stats["pct"] > 0:
                common_stats[k] = stats

        for t_key in ["theme", "type"]:
            if t_key in common_stats:
                presence = common_stats[t_key]["pct"]
                distributions[t_key] = {
                    "null_pct": 100.0 - presence,
                    "values": get_field_distribution(conn, str_path, f'"{t_key}"')
                }

        misc_all_stats: Dict[str, Any] = {}
        contextual_keys_only: Dict[str, Any] = {}

        for key in all_misc_keys:
            stats = get_field_stats(conn, str_path, f'misc."{key}"', toi_h3_totals=toi_h3_totals)
            if stats["pct"] > 0:
                misc_all_stats[key] = stats
                if key in dynamic_contextual_keys:
                    contextual_keys_only[key] = None

        spatial_stats = get_spatial_and_h3_stats(conn, str_path, root_cols, qa_role, toi_h3_totals)

        results[schema_key] = {
            "step": qa_role,
            "theme": theme,
            "type": feature_type,
            "total_rows": total_rows,
            "root_columns": root_stats,
            "common": common_stats,
            "semantic": semantic_stats,
            "contextual": contextual_keys_only,
            "misc_all": misc_all_stats,
            "distributions": distributions,
            "spatial": spatial_stats
        }

    return results