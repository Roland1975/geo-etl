# steps/utils_audit.py
# VERSION ID: 05

import duckdb
import yaml
import re
import ast
import h3
import pandas as pd
import logging
from pathlib import Path
from typing import Dict, Any, List

from core.engine import get_duckdb_connection
from steps.utils_semantic_queries import (
    get_top_level_struct_keys,
    get_field_stats,
    get_field_distribution,
    get_confidence_distribution,
    get_spatial_and_h3_stats
)

logger = logging.getLogger(__name__)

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
                cells = h3.polyfill(geo_json, res, geo_json_conformant=True) # type: ignore
            totals[res] = len(cells)
    except Exception as e:
        logger.warning(f"Could not compute TOI H3 totals for audit: {e}")
    return totals

def generate_semantic_audit_data(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path], step: str, toi_h3_totals: Dict[int, int]) -> Dict[str, Any]:
    """Generates the semantic matrix dictionary for Steps 0, 1, and 2."""
    results: Dict[str, Any] = {}
    file_pattern = re.compile(r'([a-z]+)_([a-z_]+?)_[a-zA-Z0-9_]+.*')

    for file_path in parquet_files:
        file_name = file_path.name
        match = file_pattern.search(file_name)
        if not match:
             try:
                 res_theme = conn.execute(f"SELECT theme FROM read_parquet('{file_path.as_posix()}') LIMIT 1").fetchone()
                 theme = str(res_theme[0]) if res_theme else "unknown"
                 res_type = conn.execute(f"SELECT type FROM read_parquet('{file_path.as_posix()}') LIMIT 1").fetchone()
                 feature_type = str(res_type[0]) if res_type else "unknown"
             except Exception: 
                 continue
        else:
             theme, feature_type = match.group(1), match.group(2)
            
        schema_key = f"{theme}_{feature_type}"
        str_path = file_path.as_posix()
        
        try: 
            res_tot = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
            total_rows = res_tot[0] if res_tot else 0
        except duckdb.Error: 
            total_rows = 0

        try:
             root_cols_res = conn.execute(f"SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}'))").fetchall()
             root_cols = [str(r[0]) for r in root_cols_res if r[0] != 'misc']
        except duckdb.Error: 
            continue
        
        root_stats = {}
        for col in root_cols:
            skip_top10 = col in ['id', 'geometry', 'geom_3812', 'clipped_geom', 'isochrone_geom', 'geom_valhalla', 'geom_h3_hull', 'update_time', 'updatetime']
            is_arr = col.startswith('h3_res') and step in ['step_1', 'step_2']
            stats = get_field_stats(conn, str_path, f'"{col}"', is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)
            
            if stats['pct'] > 0: 
                root_stats[col] = stats

        try:
            misc_type_res = conn.execute(f"SELECT column_type FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}')) WHERE column_name = 'misc'").fetchone()
            all_misc_keys = get_top_level_struct_keys(str(misc_type_res[0])) if misc_type_res else []
        except duckdb.BinderException: 
            all_misc_keys = []
            
        semantic_reserved = {"class", "subclass", "subtype", "basic_category", "confidence", "sources", "categories"}
        dynamic_contextual_keys = [k for k in all_misc_keys if k not in semantic_reserved]
        
        sem_paths = {
            "subtype": 'misc."subtype"',
            "class": 'misc."class"',
            "subclass": 'misc."subclass"',
            "basic_category": 'misc."basic_category"',
            "confidence": 'misc."confidence"',
            "sources_confidence": 'misc.sources[1]."confidence"',
            "cat_primary": 'misc.categories."primary"',
            "cat_alternate": 'misc.categories."alternate"'
        }
        
        semantic_stats = {}
        distributions: Dict[str, Any] = {}
        
        for k, path in sem_paths.items():
            stats = get_field_stats(conn, str_path, path, toi_h3_totals=toi_h3_totals)
            
            if stats['pct'] > 0:
                semantic_stats[k] = stats
                null_pct = 100.0 - stats['pct']
                values = get_confidence_distribution(conn, str_path, path) if 'confidence' in k else get_field_distribution(conn, str_path, path)
                distributions[k] = {"null_pct": null_pct, "values": values}

        com_paths = {"id": '"id"', "geometry": '"geometry"', "theme": '"theme"', "type": '"type"', "version": '"version"'}
        for c in root_cols:
            if c.startswith("h3_res"): 
                com_paths[c] = f'"{c}"'
                
        common_stats = {}
        for k, path in com_paths.items():
            skip_top10 = k in ['id', 'geometry', 'geom_3812']
            is_arr = k.startswith('h3_res') and step in ['step_1', 'step_2']
            stats = get_field_stats(conn, str_path, path, is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0:
                common_stats[k] = stats

        for t_key in ['theme', 'type']:
            if t_key in common_stats:
                presence = common_stats[t_key]['pct']
                distributions[t_key] = {"null_pct": 100.0 - presence, "values": get_field_distribution(conn, str_path, f'"{t_key}"')}

        misc_all_stats: Dict[str, Any] = {}
        contextual_keys_only: Dict[str, Any] = {}
        
        for key in all_misc_keys:
            stats = get_field_stats(conn, str_path, f'misc."{key}"', toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0: 
                misc_all_stats[key] = stats
                if key in dynamic_contextual_keys:
                    contextual_keys_only[key] = None

        spatial_stats = get_spatial_and_h3_stats(conn, str_path, root_cols, step, toi_h3_totals)

        results[schema_key] = {
            "step": step,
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
    """Generates the spatial metrics for Step 3 Feature Store."""
    results: Dict[str, Any] = {}
    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            counts = conn.execute(f"SELECT COUNT(h3_index) FROM read_parquet('{str_path}')").fetchone()
            total_cells = counts[0] if counts else 0
            
            metrics = conn.execute(f"""
                SELECT 
                    (SELECT SUM(len(places_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(places_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(buildings_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(buildings_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(transportation_segment_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transportation_segment_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(transportation_connector_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transportation_connector_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(addresses_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(addresses_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(infrastructure_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(infrastructure_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(water_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(water_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(transit_stops_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transit_stops_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(transit_routes_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transit_routes_ids) AS e FROM read_parquet('{str_path}')))
            """).fetchone()
            
            if not metrics: continue
            
            vals = [m or 0 for m in metrics]
            t_p, u_p, t_b, u_b, t_s, u_s, t_c, u_c, t_a, u_a, t_i, u_i, t_w, u_w, t_ts, u_ts, t_tr, u_tr = vals
            
            factors = [
                (t_p / u_p) if u_p > 0 else 0.0, (t_b / u_b) if u_b > 0 else 0.0,
                (t_s / u_s) if u_s > 0 else 0.0, (t_c / u_c) if u_c > 0 else 0.0,
                (t_a / u_a) if u_a > 0 else 0.0, (t_i / u_i) if u_i > 0 else 0.0,
                (t_w / u_w) if u_w > 0 else 0.0, (t_ts / u_ts) if u_ts > 0 else 0.0,
                (t_tr / u_tr) if u_tr > 0 else 0.0
            ]
            global_explosion = max(factors) if factors else 0.0
            total_uniques = sum([u_p, u_b, u_s, u_c, u_a, u_i, u_w, u_ts, u_tr])

            breakdown = [
                {"label": "Addresses", "count": u_a, "color": "#fbbf24"},
                {"label": "Places", "count": u_p, "color": "#60a5fa"},
                {"label": "Buildings", "count": u_b, "color": "#f472b6"},
                {"label": "Roads", "count": u_s, "color": "#9ca3af"},
                {"label": "Connectors", "count": u_c, "color": "#34d399"},
                {"label": "Infra", "count": u_i, "color": "#a855f7"},
                {"label": "Water", "count": u_w, "color": "#38bdf8"},
                {"label": "Transit Stops", "count": u_ts, "color": "#facc15"},
                {"label": "Transit Routes", "count": u_tr, "color": "#818cf8"}
            ]

            hotspots_raw = conn.execute(f"""
                SELECT printf('%x', h3_index) AS h3_index_hex, 
                       (len(places_ids) + len(buildings_ids) + len(transportation_segment_ids) + 
                        len(transportation_connector_ids) + len(addresses_ids) + len(infrastructure_ids) + len(water_ids) +
                        len(transit_stops_ids) + len(transit_routes_ids)) as cnt 
                FROM read_parquet('{str_path}')
                WHERE h3_index IS NOT NULL
                ORDER BY cnt DESC 
                LIMIT 5
            """).fetchall()

            # Delegated to _sanitize_for_yaml, but list comprehension kept for clean extraction
            hotspots = [[str(r[0]), int(r[1])] for r in hotspots_raw]

            results[filepath.name] = {
                "total_fragments": total_cells, 
                "unique_ids": total_uniques,
                "breakdown": breakdown,
                "explosion_factor": global_explosion,
                "geom_types": ["NODE_SCHEMA_ARRAYS"], 
                "multi_compliant": True, 
                "debris_count": 0, 
                "hotspots": hotspots
            }
        except duckdb.Error as e:
            logger.error(f"Error generating YAML audit for Step 3 Feature Store {filepath.name}: {e}")
    return results

def generate_spatial_audit_s4(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """Generates the spatial metrics for Step 4 Coverage Matrix."""
    results: Dict[str, Any] = {"global_yield": {"baseline_pois": 0, "routed_pois": 0, "success_rate": 0.0}, "matrix": []}
    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            desc_info = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
            columns = [str(row[0]) for row in desc_info]
            is_island_expr = "is_island" if "is_island" in columns else "FALSE AS is_island"

            rows = conn.execute(f"""
                WITH unique_origins AS (
                    SELECT DISTINCT origin_h3, costing, contour, geom_h3_hull, {is_island_expr}
                    FROM read_parquet('{str_path}')
                )
                SELECT 
                    costing, contour,
                    COUNT(*) as iso_count,
                    COUNT(DISTINCT origin_h3) as unique_origins,
                    MIN(ST_Area(geom_h3_hull))/1000000.0 as min_reach,
                    MAX(ST_Area(geom_h3_hull))/1000000.0 as max_reach,
                    AVG(ST_Area(geom_h3_hull))/1000000.0 as avg_reach,
                    APPROX_QUANTILE(ST_Area(geom_h3_hull), 0.5)/1000000.0 as med_reach,
                    STDDEV(ST_Area(geom_h3_hull))/1000000.0 as std_reach,
                    SUM(CASE WHEN ST_IsValid(geom_h3_hull) = false THEN 1 ELSE 0 END) as invalid_count,
                    SUM(CASE WHEN is_island = TRUE THEN 1 ELSE 0 END) as island_count
                FROM unique_origins
                GROUP BY costing, contour
                ORDER BY costing, contour
            """).fetchall()
            
            for r in rows:
                results["matrix"].append({
                    "costing": str(r[0]), "contour": int(r[1]), "iso_count": int(r[2]), "unique_origins": int(r[3]),
                    "min": float(r[4] or 0), "max": float(r[5] or 0), "avg": float(r[6] or 0), 
                    "med": float(r[7] or 0.0), "std": float(r[8] or 0.0), "invalid_count": int(r[9] or 0),
                    "island_count": int(r[10] or 0)
                })
        except duckdb.Error as e: 
            logger.error(f"Error generating YAML audit for Step 4 Matrix {filepath.name}: {e}")
    return results

def generate_spatial_audit_s5(conn: duckdb.DuckDBPyConnection, parquet_files: List[Path]) -> Dict[str, Any]:
    """Generates the metrics for Step 5 Accessibility Consolidation."""
    results: Dict[str, Any] = {"metrics": []}
    for filepath in parquet_files:
        str_path = filepath.as_posix()
        try:
            rows = conn.execute(f"""
                SELECT 
                    costing, contour,
                    COUNT(origin_h3) as total_origins,
                    AVG(accessible_places_count) as avg_places,
                    MAX(accessible_places_count) as max_places,
                    AVG(accessible_transit_stops_count) as avg_transit,
                    MAX(accessible_transit_stops_count) as max_transit,
                    SUM(CASE WHEN accessible_places_count = 0 AND accessible_transit_stops_count = 0 THEN 1 ELSE 0 END) as zero_access
                FROM read_parquet('{str_path}')
                GROUP BY costing, contour
            """).fetchall()
            
            for r in rows:
                results["metrics"].append({
                    "file": filepath.name,
                    "costing": str(r[0]), "contour": int(r[1]),
                    "total_origins": int(r[2]),
                    "avg_places": float(r[3] or 0), "max_places": int(r[4] or 0),
                    "avg_transit": float(r[5] or 0), "max_transit": int(r[6] or 0),
                    "zero_access": int(r[7] or 0)
                })
        except duckdb.Error as e: 
            logger.error(f"Error generating YAML audit for Step 5 Metrics {filepath.name}: {e}")
            
    results["metrics"] = sorted(results["metrics"], key=lambda x: (x["costing"], x["contour"]))
    return results

def generate_txt_audit_step(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, parquet_files: List[Path], step_id: str) -> Path:
    """
    [TOOL-AUDIT-00] Generates an ultra-light TXT representation of the Semantic Audit for a specific step.
    Dynamically excludes GEOMETRY and BLOB columns to prevent terminal I/O saturation.
    """
    run_dir = base_dir / "data" / "runs" / run_name
    output_file = run_dir / f"audit_step_{step_id}.txt"

    if not parquet_files:
        logger.warning(f"No .parquet files found for Step {step_id} TXT audit.")
        return output_file

    logger.info(f"📄 Starting Ultra-Light TXT Audit ({len(parquet_files)} files) for Step {step_id}...")
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL AUDIT REPORT (STEP {step_id}) ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n")
        for filepath in parquet_files:
            try:
                relative_path_str = filepath.relative_to(base_dir).as_posix()
            except ValueError:
                relative_path_str = filepath.name
                
            f.write("=" * 100 + "\n" + f"📁 FILE: {relative_path_str}\n" + "=" * 100 + "\n\n")

            try:
                f.write("--- 📊 SCHEMA & NULL STATS ---\n")
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath.as_posix()}');").df()
                columns_to_keep = ['column_name', 'column_type', 'null_percentage']
                summary_df = summary_df[[c for c in columns_to_keep if c in summary_df.columns]]
                f.write(summary_df.to_string(index=False) + "\n\n")

                # [TOOL-AUDIT-00] Dynamic heavy column exclusion
                desc_df = conn.sql(f"DESCRIBE SELECT * FROM read_parquet('{filepath.as_posix()}');").fetchall()
                heavy_cols_to_drop = [r[0] for r in desc_df if "GEOMETRY" in str(r[1]).upper() or "BLOB" in str(r[1]).upper()]

                f.write("--- 🎲 DATA PREVIEW (2 Random Rows) ---\n")
                sample_df = conn.sql(f"SELECT * FROM read_parquet('{filepath.as_posix()}') USING SAMPLE 2 ROWS;").df()
                
                drop_targets = [c for c in heavy_cols_to_drop if c in sample_df.columns]
                if drop_targets: 
                    sample_df = sample_df.drop(columns=drop_targets)
                    
                sample_df = sample_df.dropna(axis=1, how='all')
                for col in sample_df.columns: 
                    sample_df[col] = sample_df[col].astype(str).str.slice(0, 40)
                    
                f.write(sample_df.to_string(index=False) + "\n\n\n")
            except Exception as e:
                # [GLOBAL-ARC-27] Strict error bubbling
                logger.error(f"[GLOBAL-ARC-27] Error reading file {filepath.name} for TXT Audit: {e}")
                raise e
                
    return output_file

def export_step_audit_yaml(config: Dict[str, Any], run_dir: Path, step_id: str, exported_files: List[Path]) -> Path:
    """
    [TOOL-AUDIT-02/05] Exports a full YAML audit natively generated by the step itself.
    Decouples heavy DuckDB metrics from Step 99. Employs a strict sanitization layer 
    to prevent serialization vulnerabilities via yaml.dump.
    """
    audit_dir = run_dir / "audits"
    audit_dir.mkdir(parents=True, exist_ok=True)
    yaml_path = audit_dir / f"audit_step_{step_id}.yaml"
    
    conn = get_duckdb_connection(config, context_id=f"yaml_audit_step_{step_id}")
    try:
        if step_id in ["0", "1", "2"]:
            toi_h3_totals = get_toi_h3_totals(config)
            data = generate_semantic_audit_data(conn, exported_files, f"step_{step_id}", toi_h3_totals)
        elif step_id == "3":
            data = generate_spatial_audit_s3(conn, exported_files)
        elif step_id == "4":
            data = generate_spatial_audit_s4(conn, exported_files)
        elif step_id == "5":
            data = generate_spatial_audit_s5(conn, exported_files)
        else:
            data = {}

        # [GLOBAL-ARC-30] Rigid sanitization boundary against un-serializable DuckDB native arrays/types
        safe_data = _sanitize_for_yaml(data)

        with open(yaml_path, 'w', encoding='utf-8') as f:
            yaml.dump(safe_data, f, sort_keys=False, allow_unicode=True)

        return yaml_path
    finally:
        conn.close()