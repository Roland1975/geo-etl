# steps/step_99_semantic.py
# VERSION ID: 03

import re
import ast
import configparser
import duckdb
import pandas as pd
import h3
import logging
from pathlib import Path
from typing import Dict, Any, List

from steps.utils_semantic_queries import (
    get_top_level_struct_keys,
    get_field_stats,
    get_field_distribution,
    get_confidence_distribution,
    get_spatial_and_h3_stats
)
from steps.utils_semantic_render import (
    generate_txt_audit,
    generate_step_html,
    generate_compare_html
)

logger = logging.getLogger(__name__)

# Ensure wide text rendering for the TXT audit fallback
pd.set_option('display.max_columns', None)
pd.set_option('display.width', 2000)

FILTER_MAPPINGS: Dict[str, str] = {
    "places_place": "categories.primary",
    "buildings_building": "class",
    "transportation_segment": "class",
    "base_land_use": "class",
    "base_land": "class",
    "base_land_cover": "subtype",
    "base_water": "class",
    "base_infrastructure": "class",
    "divisions_division": "subtype",
    "divisions_division_area": "subtype",
    "divisions_division_boundary": "subtype"
}

def get_toi_h3_totals(run_dir: Path) -> Dict[int, int]:
    """
    Computes total H3 cells for the active TOI dynamically based on the Run's frozen settings.
    """
    totals: Dict[int, int] = {}
    try:
        config_path = run_dir / "settings.ini"
        if not config_path.exists(): 
            return totals
        
        parser = configparser.ConfigParser()
        parser.read(config_path, encoding='utf-8')
        toi_str = parser.get("global", "toi", fallback="")
        if not toi_str: 
            return totals
            
        bbox = ast.literal_eval(toi_str)
        min_lon, min_lat, max_lon, max_lat = bbox
        
        geo_json = {
            "type": "Polygon",
            "coordinates": [[[min_lon, min_lat], [min_lon, max_lat], [max_lon, max_lat], [max_lon, min_lat], [min_lon, min_lat]]]
        }
        
        for res in [8, 9, 10, 11, 12]:
            if hasattr(h3, 'polygon_to_cells'):
                cells = h3.polygon_to_cells(h3.geo_to_h3shape(geo_json), res)
            else:
                cells = h3.polyfill(geo_json, res, geo_json_conformant=True)
            totals[res] = len(cells)
    except Exception as e:
        logger.warning(f"Could not compute TOI H3 totals from Time Capsule: {e}")
    return totals

def get_ini_filters(run_dir: Path) -> Dict[str, List[str]]:
    """
    Extracts explicit category filters used during the Run from the frozen settings.
    """
    filters: Dict[str, List[str]] = {}
    config_path = run_dir / "settings.ini"
    if not config_path.exists(): 
        return filters
        
    parser = configparser.ConfigParser()
    parser.read(config_path, encoding='utf-8')
    if parser.has_section('step_2'):
        for key, value in parser.items('step_2'):
            if key.endswith('_categories'):
                schema_key = key.replace('_categories', '')
                try:
                    parsed_list = ast.literal_eval(value)
                    if isinstance(parsed_list, list):
                        filters[schema_key] = [str(x).strip().strip("'").strip('"') for x in parsed_list]
                except Exception: 
                    pass
    return filters

def audit_parquet_files(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, toi_h3_totals: Dict[int, int], step_dirs: Dict[str, Path]) -> Dict[str, Any]:
    """
    Core orchestrator method querying every generated GeoParquet to build the QA mapping matrix.
    Utilizes dynamically resolved fallback directories to support modular execution.
    """
    results: Dict[str, Any] = {}
    file_pattern = re.compile(r'([a-z]+)_([a-z_]+?)_[a-zA-Z0-9_]+.*')

    parquet_files = []
    for step in ['step_0', 'step_1', 'step_2']:
        step_dir = step_dirs[step]
        if step_dir.exists():
            for f in step_dir.iterdir():
                if f.is_file() and not f.name.startswith('.') and 'isochrones' not in f.name and 'clipped' not in f.name:
                     parquet_files.append((step, f))

    logger.info(f"\n📊 Starting Native DuckDB Semantic Audit for HTML Matrices...")

    for step, file_path in parquet_files:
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
            
        schema_key = f"{step}_{theme}_{feature_type}"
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
            "subtype": ('"subtype"', 'misc."subtype"'),
            "class": ('"class"', 'misc."class"'),
            "subclass": ('"subclass"', 'misc."subclass"'),
            "basic_category": ('"basic_category"', 'misc."basic_category"'),
            "confidence": ('"confidence"', 'misc."confidence"'),
            "sources_confidence": ('"sources"[1]."confidence"', 'misc.sources[1]."confidence"'),
            "cat_primary": ('"categories"."primary"', 'misc.categories."primary"'),
            "cat_alternate": ('"categories"."alternate"', 'misc.categories."alternate"')
        }
        
        semantic_stats = {}
        for k, (path_0, path_12) in sem_paths.items():
            path = path_0 if step == 'step_0' else path_12
            semantic_stats[k] = get_field_stats(conn, str_path, path, toi_h3_totals=toi_h3_totals)

        com_paths = {"id": '"id"', "geometry": '"geometry"', "theme": '"theme"', "type": '"type"', "version": '"version"'}
        for c in root_cols:
            if c.startswith("h3_res"): 
                com_paths[c] = f'"{c}"'
                
        common_stats = {}
        for k, path in com_paths.items():
            skip_top10 = k in ['id', 'geometry', 'geom_3812']
            is_arr = k.startswith('h3_res') and step in ['step_1', 'step_2']
            common_stats[k] = get_field_stats(conn, str_path, path, is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)

        contextual_stats = {}
        for key in dynamic_contextual_keys:
            stats = get_field_stats(conn, str_path, f'misc."{key}"', toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0: 
                contextual_stats[key] = stats

        misc_all_stats = {}
        for key in all_misc_keys:
            stats = get_field_stats(conn, str_path, f'misc."{key}"', toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0: 
                misc_all_stats[key] = stats

        distributions: Dict[str, Any] = {}
        for d_key, (path_0, path_12) in sem_paths.items():
            d_path = path_0 if step == 'step_0' else path_12
            presence = semantic_stats[d_key]['pct']
            if presence > 0:
                null_pct = 100.0 - presence
                values = get_confidence_distribution(conn, str_path, d_path) if 'confidence' in d_key else get_field_distribution(conn, str_path, d_path)
                distributions[d_key] = {"null_pct": null_pct, "values": values}
            else: 
                distributions[d_key] = None

        for t_key in ['theme', 'type']:
            presence = common_stats[t_key]['pct']
            if presence > 0:
                distributions[t_key] = {"null_pct": 100.0 - presence, "values": get_field_distribution(conn, str_path, f'"{t_key}"')}
            else: 
                distributions[t_key] = None

        spatial_stats = get_spatial_and_h3_stats(conn, str_path, root_cols, step, toi_h3_totals)

        results[schema_key] = {
            "step": step,
            "theme": theme,
            "type": feature_type,
            "total_rows": total_rows,
            "root_columns": root_stats,
            "common": common_stats,
            "semantic": semantic_stats,
            "contextual": contextual_stats,
            "misc_all": misc_all_stats,
            "distributions": distributions,
            "spatial": spatial_stats
        }
        
    return results

def run_semantic_matrix_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, step_dirs: Dict[str, Path]) -> None:
    """
    Primary execution endpoint for the Semantic Audit phase [TOOL-AUDIT-02].
    """
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = run_dir / "step_99"
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    # Extract contextual elements from the Run's frozen Time Capsule
    toi_h3_totals = get_toi_h3_totals(run_dir)
    ini_filters = get_ini_filters(run_dir)
    
    # 1. Output purely text-based fast fallback audit mapping to dynamically routed directories
    parquet_files = []
    for step in ['step_0', 'step_1', 'step_2']:
        if step_dirs[step].exists():
            parquet_files.extend(sorted(step_dirs[step].glob("*.parquet")))
            
    txt_path = generate_txt_audit(run_name, base_dir, conn, parquet_files)
    logger.info(f"✅ TXT Audit successfully generated at: {txt_path}")
    
    # 2. Extract Data 
    schemas_data = audit_parquet_files(run_name, base_dir, conn, toi_h3_totals, step_dirs)
    
    if not schemas_data: 
        logger.warning("⚠️ Warning: No valid Step 0/1/2 schemas extracted for the HTML Matrix.")
    else:
        # 3. Render HTML Dashboards
        for target_step in ['step_0', 'step_1', 'step_2']:
            generate_step_html(target_step, schemas_data, str(audit_dir / f"semantic_audit_{target_step}_{run_name}.html"), run_name, base_dir, FILTER_MAPPINGS)
            
        generate_compare_html(schemas_data, str(audit_dir / f"semantic_audit_compare_{run_name}.html"), run_name, ini_filters, base_dir, FILTER_MAPPINGS)