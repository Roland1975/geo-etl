# steps/utils_audit.py
# VERSION ID: 21

import duckdb
import yaml
import re
import h3
import logging
import pandas as pd
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from config.settings import OVERTURE_SCHEMAS
from core.engine import get_duckdb_connection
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

    file_pattern = re.compile(r'^([a-z]+)_([a-z_]+?)_[a-zA-Z0-9_]+$')
    match = file_pattern.search(stem)
    if match:
        return match.group(1), match.group(2)

    return None


def _sanitize_for_yaml(obj: Any) -> Any:
    """
    [GLOBAL-ARC-30] Recursive sanitizer.
    Casts DuckDB/NumPy native types, tuples, and custom scalars into safe primitive
    Python types for yaml.dump. Prevents serialization vulnerabilities and fatal crashes.
    """
    if isinstance(obj, dict):
        return {str(k): _sanitize_for_yaml(v) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple, set)):
        return [_sanitize_for_yaml(x) for x in obj]
    elif hasattr(obj, 'item') and callable(getattr(obj, 'item')):
        return obj.item()
    elif obj is None or isinstance(obj, (int, float, str, bool)):
        return obj
    else:
        return str(obj)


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
            if hasattr(h3, 'polygon_to_cells'):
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
    """Generates the semantic matrix dictionary mapped dynamically via qa_role."""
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
            root_cols = [str(r[0]) for r in root_cols_res if r[0] != 'misc']
        except duckdb.Error:
            continue

        root_stats = {}
        for col in root_cols:
            skip_top10 = col in [
                'id', 'geometry', 'geom_3812', 'clipped_geom',
                'isochrone_geom', 'geom_valhalla', 'geom_h3_hull', 'update_time', 'updatetime'
            ]
            is_arr = col.startswith('h3_res') and qa_role in ['spatial_indexing', 'semantic_filtering']
            stats = get_field_stats(conn, str_path, f'"{col}"', is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)

            if stats['pct'] > 0:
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

            if k == "cat_primary" and stats['pct'] == 0:
                stats = get_field_stats(conn, str_path, 'misc.categories."primary"', toi_h3_totals=toi_h3_totals)
                if stats['pct'] > 0:
                    path = 'misc.categories."primary"'

            if stats['pct'] > 0:
                semantic_stats[k] = stats
                null_pct = 100.0 - stats['pct']
                values = (
                    get_confidence_distribution(conn, str_path, path)
                    if 'confidence' in k
                    else get_field_distribution(conn, str_path, path)
                )
                distributions[k] = {"null_pct": null_pct, "values": values}

        com_paths = {"id": '"id"', "geometry": '"geometry"', "theme": '"theme"', "type": '"type"', "version": '"version"'}
        for c in root_cols:
            if c.startswith("h3_res"):
                com_paths[c] = f'"{c}"'

        common_stats = {}
        for k, path in com_paths.items():
            skip_top10 = k in ['id', 'geometry', 'geom_3812']
            is_arr = k.startswith('h3_res') and qa_role in ['spatial_indexing', 'semantic_filtering']
            stats = get_field_stats(conn, str_path, path, is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0:
                common_stats[k] = stats

        for t_key in ['theme', 'type']:
            if t_key in common_stats:
                presence = common_stats[t_key]['pct']
                distributions[t_key] = {
                    "null_pct": 100.0 - presence,
                    "values": get_field_distribution(conn, str_path, f'"{t_key}"')
                }

        misc_all_stats: Dict[str, Any] = {}
        contextual_keys_only: Dict[str, Any] = {}

        for key in all_misc_keys:
            stats = get_field_stats(conn, str_path, f'misc."{key}"', toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0:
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


def generate_spatial_audit_s3(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """
    [GLOBAL-ARC-45] Generates the spatial metrics for the Node Schema (Feature Store).
    """
    results: Dict[str, Any] = {}
    metrics_sql_tpl = Path("steps/sql/audit_fs_metrics.sql").read_text(encoding="utf-8")
    hotspots_sql_tpl = Path("steps/sql/audit_fs_hotspots.sql").read_text(encoding="utf-8")

    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            counts = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
            total_fragments = counts[0] if counts else 0

            metrics_query = metrics_sql_tpl.format(str_path=str_path)
            metrics = conn.execute(metrics_query).fetchone()

            if not metrics:
                continue

            vals = [m or 0 for m in metrics]
            t_p, u_p, t_b, u_b, t_s, u_s, t_c, u_c, t_i, u_i, t_w, u_w, t_ts, u_ts, t_tr, u_tr = vals

            factors = [
                (t_p / u_p) if u_p > 0 else 0.0,
                (t_b / u_b) if u_b > 0 else 0.0,
                (t_s / u_s) if u_s > 0 else 0.0,
                (t_c / u_c) if u_c > 0 else 0.0,
                (t_i / u_i) if u_i > 0 else 0.0,
                (t_w / u_w) if u_w > 0 else 0.0,
                (t_ts / u_ts) if u_ts > 0 else 0.0,
                (t_tr / u_tr) if u_tr > 0 else 0.0
            ]
            global_explosion = max(factors) if factors else 0.0
            total_uniques = sum([u_p, u_b, u_s, u_c, u_i, u_w, u_ts, u_tr])

            breakdown = [
                {"label": "Places", "count": u_p, "color": "#60a5fa"},
                {"label": "Buildings", "count": u_b, "color": "#f472b6"},
                {"label": "Roads", "count": u_s, "color": "#9ca3af"},
                {"label": "Connectors", "count": u_c, "color": "#34d399"},
                {"label": "Infra", "count": u_i, "color": "#a855f7"},
                {"label": "Water", "count": u_w, "color": "#38bdf8"},
                {"label": "Transit Stops", "count": u_ts, "color": "#facc15"},
                {"label": "Transit Routes", "count": u_tr, "color": "#818cf8"}
            ]

            hotspots_query = hotspots_sql_tpl.format(str_path=str_path)
            hotspots_raw = conn.execute(hotspots_query).fetchall()

            hotspots = [[str(r[0]), int(r[1])] for r in hotspots_raw]

            results[filepath.name] = {
                "total_fragments": total_fragments,
                "unique_ids": total_uniques,
                "breakdown": breakdown,
                "explosion_factor": global_explosion,
                "geom_types": ["NODE_SCHEMA_FLAT"],
                "multi_compliant": True,
                "debris_count": 0,
                "hotspots": hotspots
            }
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Error generating YAML audit for Feature Store {filepath.name}: {e}")
            raise e
    return results


def generate_spatial_audit_s4(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """
    [GLOBAL-ARC-47] Generates the spatial metrics for Isochrone Raw WKB (Alias 25),
    Flat H3 Coverage Matrix (Alias 26), or Smooth Hulls (Alias 27).
    """
    results: Dict[str, Any] = {"global_yield": {"baseline_pois": 0, "routed_pois": 0, "success_rate": 0.0}, "matrix": []}
    matrix_sql_tpl = Path("steps/sql/audit_iso_matrix.sql").read_text(encoding="utf-8")

    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            desc_info = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
            columns = [str(row[0]) for row in desc_info]

            if "geom_h3_hull" in columns:
                area_km2_expr = "ST_Area(FIRST(geom_h3_hull)) / 1000000.0"
                is_valid_expr = "ST_IsValid(FIRST(geom_h3_hull))"
            elif "geom_valhalla" in columns:
                area_km2_expr = "ST_Area(FIRST(geom_valhalla)) / 1000000.0"
                is_valid_expr = "ST_IsValid(FIRST(geom_valhalla))"
            elif "isochrone_h3_cell" in columns:
                area_km2_expr = "COUNT(isochrone_h3_cell) * 0.0150475"
                is_valid_expr = "TRUE"
            else:
                area_km2_expr = "0.0"
                is_valid_expr = "TRUE"

            is_island_expr = "BOOL_OR(is_island)" if "is_island" in columns else "FALSE"

            matrix_query = matrix_sql_tpl.format(
                str_path=str_path,
                area_km2_expr=area_km2_expr,
                is_valid_expr=is_valid_expr,
                is_island_expr=is_island_expr
            )
            rows = conn.execute(matrix_query).fetchall()

            for r in rows:
                results["matrix"].append({
                    "costing": str(r[0]),
                    "contour": int(r[1]),
                    "iso_count": int(r[2]),
                    "unique_origins": int(r[3]),
                    "min": float(r[4] or 0),
                    "max": float(r[5] or 0),
                    "avg": float(r[6] or 0),
                    "med": float(r[7] or 0.0),
                    "std": float(r[8] or 0.0),
                    "invalid_count": int(r[9] or 0),
                    "island_count": int(r[10] or 0)
                })
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Error generating YAML audit for Coverage Matrix {filepath.name}: {e}")
            raise e
    return results


def generate_spatial_audit_s5(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """Generates the metrics for Accessibility Consolidation."""
    results: Dict[str, Any] = {"metrics": []}
    metrics_sql_tpl = Path("steps/sql/audit_metrics.sql").read_text(encoding="utf-8")

    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            metrics_query = metrics_sql_tpl.format(str_path=str_path)
            rows = conn.execute(metrics_query).fetchall()

            for r in rows:
                results["metrics"].append({
                    "file": filepath.name,
                    "costing": str(r[0]),
                    "contour": int(r[1]),
                    "total_origins": int(r[2]),
                    "avg_places": float(r[3] or 0),
                    "max_places": int(r[4] or 0),
                    "avg_transit": float(r[5] or 0),
                    "max_transit": int(r[6] or 0),
                    "zero_access": int(r[7] or 0)
                })
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Error generating YAML audit for Metrics {filepath.name}: {e}")
            raise e

    results["metrics"] = sorted(results["metrics"], key=lambda x: (x["costing"], x["contour"]))
    return results


def generate_spatial_audit_s6(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """Generates the spatial metrics for Face-to-Face Topology."""
    results: Dict[str, Any] = {"rays_table": {}, "store_table": {}}
    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            if "rays" in filepath.name:
                res = conn.execute(f"SELECT COUNT(*), COUNT(DISTINCT segment_id) FROM read_parquet('{str_path}')").fetchone()
                if res:
                    results["rays_table"] = {"total_rays_generated": res[0], "unique_road_segments": res[1]}
            elif "store" in filepath.name:
                res = conn.execute(f"SELECT COUNT(*), AVG(len(facing_segments)) FROM read_parquet('{str_path}')").fetchone()
                if res:
                    results["store_table"] = {"total_buildings_matched": res[0], "avg_segments_per_building": float(res[1] or 0)}
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Error generating YAML audit for Topology {filepath.name}: {e}")
            raise e
    return results


def _build_fast_schema_summary_df(conn: duckdb.DuckDBPyConnection, str_path: str) -> pd.DataFrame:
    """
    [TOOL-AUDIT-00] Ultra-fast schema & null percentage extractor.
    Uses Parquet footer metadata on large files (>250k rows) to bypass full-table quantile scans.
    """
    res_cnt = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
    total_rows = int(res_cnt[0]) if res_cnt and res_cnt[0] is not None else 0

    if total_rows <= 250000:
        summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{str_path}');").df()
        columns_to_keep = ['column_name', 'column_type', 'null_percentage']
        return summary_df[[c for c in columns_to_keep if c in summary_df.columns]]

    desc_rows = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
    meta_rows = conn.execute(f"""
        SELECT
            split_part(path_in_schema, '.', 1) AS root_col,
            SUM(COALESCE(stats_null_count, 0)) AS null_cnt,
            SUM(COALESCE(num_values, 0)) AS val_cnt
        FROM parquet_metadata('{str_path}')
        GROUP BY root_col
    """).fetchall()
    null_map = {
        str(r[0]): (round((float(r[1]) * 100.0) / float(r[2]), 2) if r[2] and float(r[2]) > 0 else 0.0)
        for r in meta_rows
    }

    records = []
    for col_name, col_type, *_ in desc_rows:
        c_str = str(col_name)
        records.append({
            "column_name": c_str,
            "column_type": str(col_type),
            "null_percentage": null_map.get(c_str, 0.0)
        })
    return pd.DataFrame(records)


def generate_txt_audit_step(
    run_name: str,
    base_dir: Path,
    conn: duckdb.DuckDBPyConnection,
    parquet_files: List[Path],
    step_id: str,
    config: Optional[Dict[str, Any]] = None
) -> Path:
    """
    [TOOL-AUDIT-00] Generates an ultra-light TXT representation of the Semantic Audit for a specific executor.
    [REG-GEN-SRC-01] Includes explicit Upstream DAG & Fallback routing representation.
    [GLOBAL-ARC-25] Uses strict dictionary membership checks (Zero permissive .get()).
    Dynamically excludes GEOMETRY and BLOB columns to prevent terminal I/O saturation.
    """
    alias_name = step_id
    run_dir = base_dir / "data" / "runs" / run_name
    step_dir = run_dir / alias_name
    step_dir.mkdir(parents=True, exist_ok=True)

    output_file = step_dir / f"audit_{alias_name}.txt"

    if not parquet_files:
        logger.warning(f"No .parquet files found for alias {alias_name} TXT audit.")
        return output_file

    logger.info(f"📄 Starting Ultra-Light TXT Audit ({len(parquet_files)} files) for alias '{alias_name}'...")

    active_cfg = config
    if active_cfg is None:
        try:
            from config.settings import CONFIG
            active_cfg = CONFIG
        except Exception:
            active_cfg = None

    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL AUDIT REPORT ({alias_name}) ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n")

        if active_cfg is not None:
            depends_key = f"{alias_name}.depends_on"
            depends_on = active_cfg[depends_key] if depends_key in active_cfg else []
            if isinstance(depends_on, list) and depends_on:
                f.write("--- 🔗 UPSTREAM DAG ROUTING ---\n")
                for dep in depends_on:
                    load_key = f"{alias_name}.load_{dep}_current_run"
                    use_curr = bool(active_cfg[load_key]) if load_key in active_cfg else True
                    if use_curr:
                        f.write(f"   -> {dep}: CURRENT RUN (data/runs/{run_name}/{dep})\n")
                    else:
                        local_fb_key = f"{alias_name}.fallback_{dep}_dir"
                        upstream_fb_key = f"{dep}.fallback_dir"
                        if local_fb_key in active_cfg:
                            fb_dir = str(active_cfg[local_fb_key])
                        elif upstream_fb_key in active_cfg:
                            fb_dir = str(active_cfg[upstream_fb_key])
                        else:
                            fb_dir = "UNKNOWN"
                        f.write(f"   -> {dep}: FALLBACK ({fb_dir})\n")
                f.write("\n")

        for filepath in parquet_files:
            try:
                relative_path_str = filepath.relative_to(base_dir).as_posix()
            except ValueError:
                relative_path_str = filepath.name

            f.write("=" * 100 + "\n" + f"📁 FILE: {relative_path_str}\n" + "=" * 100 + "\n\n")

            try:
                str_path = filepath.as_posix()
                f.write("--- 📊 SCHEMA & NULL STATS ---\n")
                summary_df = _build_fast_schema_summary_df(conn, str_path)
                f.write(summary_df.to_string(index=False) + "\n\n")

                desc_df = conn.sql(f"DESCRIBE SELECT * FROM read_parquet('{str_path}');").fetchall()
                safe_cols = [
                    f'"{r[0]}"'
                    for r in desc_df
                    if "GEOMETRY" not in str(r[1]).upper() and "BLOB" not in str(r[1]).upper()
                ]

                f.write("--- 🎲 DATA PREVIEW (2 Random Rows) ---\n")
                if safe_cols:
                    sample_df = conn.sql(
                        f"SELECT {', '.join(safe_cols)} FROM read_parquet('{str_path}') LIMIT 2;"
                    ).df()
                    sample_df = sample_df.dropna(axis=1, how='all')
                    for col in sample_df.columns:
                        sample_df[col] = sample_df[col].astype(str).str.slice(0, 40)
                    f.write(sample_df.to_string(index=False) + "\n\n\n")
                else:
                    f.write("Empty DataFrame\nColumns: []\nIndex: []\n\n\n")
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-27] Error reading file {filepath.name} for TXT Audit: {e}")
                raise e

    return output_file


def export_step_audit_yaml(config: Dict[str, Any], run_dir: Path, step_id: str, exported_files: List[Path]) -> Path:
    """
    [TOOL-AUDIT-02/05] Exports a full YAML audit natively generated by the executor.
    Resolves behavior dynamically via the 'qa_role' mapping in the config.
    """
    alias_name = step_id
    step_dir = run_dir / alias_name
    step_dir.mkdir(parents=True, exist_ok=True)
    yaml_path = step_dir / f"audit_{alias_name}.yaml"

    try:
        qa_role = str(config[f"{alias_name}.qa_role"])
    except KeyError:
        qa_role = ""

    conn = get_duckdb_connection(config, context_id=f"yaml_audit_{alias_name}")
    try:
        if qa_role in ["semantic_mapping", "spatial_indexing", "semantic_filtering"]:
            toi_h3_totals = get_toi_h3_totals(config)
            data = generate_semantic_audit_data(conn, exported_files, qa_role, toi_h3_totals)
        elif qa_role == "spatial_feature_store":
            data = generate_spatial_audit_s3(conn, exported_files)
        elif qa_role in ["coverage_matrix", "isochrone_raw", "isochrone_smoothing"]:
            data = generate_spatial_audit_s4(conn, exported_files)
        elif qa_role == "accessibility_metrics":
            data = generate_spatial_audit_s5(conn, exported_files)
        elif qa_role == "topology":
            data = generate_spatial_audit_s6(conn, exported_files)
        else:
            data = {}

        safe_data = _sanitize_for_yaml(data)

        with open(yaml_path, 'w', encoding='utf-8') as f:
            yaml.dump(safe_data, f, sort_keys=False, allow_unicode=True)

        return yaml_path
    finally:
        conn.close()