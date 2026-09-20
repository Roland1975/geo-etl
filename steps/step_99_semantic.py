#!/usr/bin/env python3
# steps/step_99_semantic.py
# VERSION ID: SE931

import sys
import re
import ast
import configparser
import duckdb
import pandas as pd
import h3
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Set

logger = logging.getLogger(__name__)

pd.set_option('display.max_columns', None)
pd.set_option('display.width', 2000)

UI: Dict[str, str] = {
    "ROOT_FIELD": "ROOT FIELD",
    "ATTRIBUTE": "ATTRIBUTE",
    "INI_FILTER": "🎯 INI FILTER",
    "PRESENT": "Present",
    "NULL": "Null",
    "UNIQUE": "Unique",
    "TOP_10": "Top 10",
    "EMPTY": "empty",
    "NULL_VAL": "null",
    "CELLS_UNIQUE": "Unique Cells Used",
    "CELLS_TOI": "TOI Total Capacity",
    "CELLS_PCT": "Coverage",
    "VOLUMETRY": "Volumetry",
    "NO_DATA": "No data available.",
    "STEP_0": "Step 0 (Raw WGS84)",
    "STEP_1": "Step 1 (Lambert & H3)",
    "STEP_2": "Step 2 (Filtered)",
    "NAV_TOC": "Quick Navigation (Table of Contents):",
    "MATCHING_COMPARE": "Matching & Comparison",
    "REQ_FIELDS": "Required Fields & misc Attributes",
    "S0_ROOT": "Step 0 (Root Level)",
    "S1_MISC": "Step 1 (Nested misc Level)",
    "S2_FILT": "Step 2 (Filtered Entities)",
    "DASHBOARD_TITLE": "Semantic Pipeline Comparison Dashboard",
    "DASHBOARD_SUB": "Visualizing Volumetric Survival and Precise Attributes Outer-Join Mapping",
    "STEP_AUDIT_TITLE": "Native GeoParquet Audit",
    "RUN": "Run",
    "DICT_SEC": "Section 1: Semantic Schema Dictionary",
    "MATRIX_SEC": "Section 2: Semantic Schema Matrix",
    "CTX_SEC": "Section 3: Comprehensive Attributes Presence",
    "DIST_SEC": "Section 4: Value Distributions (Comprehensive)",
    "SPAT_POLY_SEC": "Section 5: Geometric & H3 Array Statistics (Polygons)",
    "SPAT_LINE_PT_SEC": "Section 5 bis: Geometric & H3 Array Statistics (Lines & Points)",
    "NO_POLY": "No Polygon geometries found in this run.",
    "NO_LINE_PT": "No Point or Line geometries found in this run.",
    "NA_STEP_0": "N/A (Step 0)",
    "NA_H3_STEP_0": "H3 Spatial Indexing applies in Step 1",
    "NO_H3_DATA": "No H3 Data",
    "NA_PT_AREA": "0-Dimensional (Points) - No Area/Length applicable",
    "H3_PT_ALWAYS_1": "(Always 1 for points)",
    "COMMON_FIELDS": "Common Fields",
    "SEMANTIC_ATTR": "Semantic Attributes",
    "QUALITY_CONF": "Quality (Confidence)",
    "THEME_TYPE": "Theme / Type",
    "ATTR_MAP_MATRIX": "Attributes Mapping & Presence Matrix",
    "MIN": "Min",
    "MAX": "Max",
    "STDDEV": "σ",
    "CTX_MISC": "Contextual (misc)",
    "NO_SEM_HIERARCHY": "No semantic hierarchy available.",
    "NO_ATTR_FOUND": "No attributes found",
    "GEOM_AREA": "Geometry Area",
    "GEOM_LEN": "Geometry Length / Info",
    "H3_ARRAYS": "H3 Index Arrays"
}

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

def get_toi_h3_totals(base_dir: Path) -> Dict[int, int]:
    totals: Dict[int, int] = {}
    try:
        config_path = base_dir / "config" / "settings.ini"
        if not config_path.exists(): return totals
        
        parser = configparser.ConfigParser()
        parser.read(config_path, encoding='utf-8')
        toi_str = parser.get("global", "toi", fallback="")
        if not toi_str: return totals
            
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
        logger.warning(f"Could not compute TOI H3 totals: {e}")
    return totals

def get_ini_filters(base_dir: Path, run_name: str) -> Dict[str, List[str]]:
    filters: Dict[str, List[str]] = {}
    config_path = base_dir / "data" / "runs" / run_name / "settings.ini"
    if not config_path.exists(): config_path = base_dir / "config" / "settings.ini"
    if not config_path.exists(): return filters
        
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
                except Exception: pass
    return filters

def generate_txt_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> Path:
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = run_dir / "step_99"
    output_file = audit_dir / f"{run_name}.txt"

    parquet_files = sorted(run_dir.rglob("*.parquet"))
    if not parquet_files:
        logger.warning(f"No .parquet files found in {run_dir} for TXT audit.")
        return output_file

    logger.info(f"📄 Starting Ultra-Light TXT Audit ({len(parquet_files)} files)...")
    HEAVY_COLS_TO_DROP = ['geometry', 'orig_wgs84', 'geom_3812', 'clipped_geom', 'isochrone_geom']
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL AUDIT REPORT ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n")
        for filepath in parquet_files:
            relative_path = filepath.relative_to(base_dir)
            f.write("=" * 100 + "\n" + f"📁 FILE: {relative_path}\n" + "=" * 100 + "\n\n")

            try:
                f.write("--- 📊 SCHEMA & NULL STATS ---\n")
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath.as_posix()}');").df()
                columns_to_keep = ['column_name', 'column_type', 'null_percentage']
                summary_df = summary_df[[c for c in columns_to_keep if c in summary_df.columns]]
                f.write(summary_df.to_string(index=False) + "\n\n")

                f.write("--- 🎲 DATA PREVIEW (2 Random Rows) ---\n")
                sample_df = conn.sql(f"SELECT * FROM read_parquet('{filepath.as_posix()}') USING SAMPLE 2 ROWS;").df()
                
                drop_targets = [c for c in HEAVY_COLS_TO_DROP if c in sample_df.columns]
                if drop_targets: sample_df = sample_df.drop(columns=drop_targets)
                    
                sample_df = sample_df.dropna(axis=1, how='all')
                for col in sample_df.columns: sample_df[col] = sample_df[col].astype(str).str.slice(0, 40)
                f.write(sample_df.to_string(index=False) + "\n\n\n")
            except Exception as e:
                # [GLOBAL-ARC-27] Strict error bubbling
                logger.error(f"Error reading file {filepath.name} for TXT Audit: {e}")
                raise e
    return output_file

def get_top_level_struct_keys(struct_str: str) -> List[str]:
    match = re.match(r'^STRUCT\((.*)\)$', struct_str, flags=re.DOTALL)
    if not match: return []
    inner = match.group(1)
    keys: List[str] = []
    current_segment: List[str] = []
    depth = 0
    for char in inner:
        if char in ('(', '{', '['): depth += 1
        elif char in (')', '}', ']'): depth -= 1
        if char == ',' and depth == 0:
            segment = "".join(current_segment).strip()
            if segment:
                k_match = re.match(r'^"?([a-zA-Z0-9_]+)"?\s+', segment)
                if k_match: keys.append(k_match.group(1))
            current_segment = []
        else:
            current_segment.append(char)
            
    segment = "".join(current_segment).strip()
    if segment:
        k_match = re.match(r'^"?([a-zA-Z0-9_]+)"?\s+', segment)
        if k_match: keys.append(k_match.group(1))
    return keys

def get_field_stats(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str, is_array: bool = False, skip_top10: bool = False, toi_h3_totals: Optional[Dict[int, int]] = None) -> Dict[str, Any]:
    stats: Dict[str, Any] = {'pct': 0.0, 'unique': 0, 'top10': []}
    try:
        res_tot = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path}')").fetchone()
        total_rows = res_tot[0] if res_tot else 0
        if total_rows == 0: return stats
        
        res_cnt = conn.execute(f"SELECT COUNT({field_path}) FROM read_parquet('{file_path}')").fetchone()
        count_val = res_cnt[0] if res_cnt else 0
        stats['pct'] = (count_val * 100.0) / total_rows if total_rows > 0 else 0.0
        
        if is_array:
            uniq_query = f"SELECT COUNT(DISTINCT unnest_val) FROM (SELECT UNNEST({field_path}) as unnest_val FROM read_parquet('{file_path}') WHERE {field_path} IS NOT NULL)"
        else:
            uniq_query = f"SELECT COUNT(DISTINCT {field_path}) FROM read_parquet('{file_path}') WHERE {field_path} IS NOT NULL"
            
        res_uniq = conn.execute(uniq_query).fetchone()
        stats['unique'] = res_uniq[0] if res_uniq else 0
        
        if count_val > 0:
            is_h3 = "h3_res" in field_path
            
            if is_h3 and toi_h3_totals:
                res_match = re.search(r'h3_res(\d+)', field_path)
                if res_match:
                    res_val = int(res_match.group(1))
                    total_toi = toi_h3_totals.get(res_val, 1)
                    stats['toi_coverage'] = {'cells': stats['unique'], 'total': total_toi, 'pct': min(100.0, (stats['unique'] / total_toi) * 100.0)}
            elif not skip_top10 and not is_array and not is_h3:
                top10_query = f"""
                    SELECT CAST({field_path} AS VARCHAR) as val_str, 
                           COUNT(*) as cnt,
                           (COUNT(*) * 100.0) / {total_rows} as pct
                    FROM read_parquet('{file_path}')
                    WHERE {field_path} IS NOT NULL
                    GROUP BY val_str
                    ORDER BY pct DESC
                    LIMIT 10
                """
                top10_res = conn.execute(top10_query).fetchall()
                stats['top10'] = [(str(r[0]), int(r[1]), float(r[2])) for r in top10_res]
                
    except duckdb.BinderException: 
        # [GLOBAL-ARC-15] Safe Semantic Introspection
        pass
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in get_field_stats: {e}")
        raise e
    return stats

def get_field_distribution(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> List[tuple]:
    try:
        query = f"SELECT CAST({field_path} AS VARCHAR) as val, (COUNT(*) * 100.0) / (SELECT COUNT(*) FROM read_parquet('{file_path}')) as pct FROM read_parquet('{file_path}') WHERE {field_path} IS NOT NULL GROUP BY val ORDER BY pct DESC"
        rows = conn.execute(query).fetchall()
        return [(str(r[0]), float(r[1])) for r in rows]
    except duckdb.BinderException: 
        # [GLOBAL-ARC-15] Safe Semantic Introspection
        return []

def get_confidence_distribution(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> List[tuple]:
    try:
        query = f"""
            SELECT 
                CASE 
                    WHEN try_cast({field_path} AS DOUBLE) > 0.80 THEN '81-100%'
                    WHEN try_cast({field_path} AS DOUBLE) > 0.60 THEN '61-80%'
                    WHEN try_cast({field_path} AS DOUBLE) > 0.40 THEN '41-60%'
                    WHEN try_cast({field_path} AS DOUBLE) > 0.20 THEN '21-40%'
                    ELSE '0-20%'
                END as bin_label,
                (COUNT(*) * 100.0) / (SELECT COUNT(*) FROM read_parquet('{file_path}')) as pct,
                MIN(try_cast({field_path} AS DOUBLE)) as sort_val
            FROM read_parquet('{file_path}')
            WHERE {field_path} IS NOT NULL
            GROUP BY bin_label
            ORDER BY sort_val DESC
        """
        rows = conn.execute(query).fetchall()
        return [(str(r[0]), float(r[1])) for r in rows]
    except duckdb.BinderException: 
        # [GLOBAL-ARC-15] Safe Semantic Introspection
        return []

def get_spatial_and_h3_stats(conn: duckdb.DuckDBPyConnection, file_path: str, root_cols: List[str], step: str, toi_h3_totals: Dict[int, int]) -> Dict[str, Any]:
    stats: Dict[str, Any] = {"polygons": {"area": None, "h3": {}, "unit": "km²"}, "lines": {"length": None, "h3": {}, "unit": "km"}, "points": {"h3": {}}}
    
    try:
        geom_col = 'geometry'
        if 'geom_3812' in root_cols: geom_col = 'geom_3812'
        geom_expr = geom_col
        try: conn.execute(f"SELECT ST_GeometryType({geom_col}) FROM read_parquet('{file_path}') LIMIT 1")
        except duckdb.Error: geom_expr = f"ST_GeomFromWKB({geom_col})"
            
        h3_cols = [c for c in root_cols if c.startswith("h3_res")]
            
        res_poly = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')").fetchone()
        poly_count = res_poly[0] if res_poly else 0
        if poly_count > 0:
            area_q = f"SELECT MIN(ST_Area({geom_expr}::GEOGRAPHY))/1000000.0, MAX(ST_Area({geom_expr}::GEOGRAPHY))/1000000.0, STDDEV(ST_Area({geom_expr}::GEOGRAPHY))/1000000.0 FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')" if step == 'step_0' else f"SELECT MIN(ST_Area({geom_expr}))/1000000.0, MAX(ST_Area({geom_expr}))/1000000.0, STDDEV(ST_Area({geom_expr}))/1000000.0 FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')"
            if step == 'step_0': stats["polygons"]["unit"] = "km² (geography)"
            try:
                res = conn.execute(area_q).fetchone()
                if res and res[0] is not None: stats["polygons"]["area"] = {"min": res[0], "max": res[1], "stddev": res[2] or 0.0}
            except duckdb.Error: pass
                
            for h3_col in h3_cols:
                try:
                    res_h3 = conn.execute(f"SELECT COUNT(DISTINCT h3_val) FROM (SELECT UNNEST({h3_col}) as h3_val FROM read_parquet('{file_path}') WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON'))").fetchone()
                    if not res_h3: continue
                    unique_cells = res_h3[0]
                    res_match = re.search(r'h3_res(\d+)', h3_col)
                    if res_match and toi_h3_totals:
                        res_val = int(res_match.group(1))
                        total_toi = toi_h3_totals.get(res_val, 1)
                        stats["polygons"]["h3"][h3_col] = {"cells": unique_cells, "total": total_toi, "pct": min(100.0, (unique_cells / total_toi) * 100.0)}
                except duckdb.Error: pass

        res_line = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')").fetchone()
        line_count = res_line[0] if res_line else 0
        if line_count > 0:
            len_q = f"SELECT MIN(ST_Length({geom_expr}::GEOGRAPHY))/1000.0, MAX(ST_Length({geom_expr}::GEOGRAPHY))/1000.0, STDDEV(ST_Length({geom_expr}::GEOGRAPHY))/1000.0 FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')" if step == 'step_0' else f"SELECT MIN(ST_Length({geom_expr}))/1000.0, MAX(ST_Length({geom_expr}))/1000.0, STDDEV(ST_Length({geom_expr}))/1000.0 FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')"
            if step == 'step_0': stats["lines"]["unit"] = "km (geography)"
            try:
                res = conn.execute(len_q).fetchone()
                if res and res[0] is not None: stats["lines"]["length"] = {"min": res[0], "max": res[1], "stddev": res[2] or 0.0}
            except duckdb.Error: pass
            
            for h3_col in h3_cols:
                try:
                    res_h3 = conn.execute(f"SELECT COUNT(DISTINCT h3_val) FROM (SELECT UNNEST({h3_col}) as h3_val FROM read_parquet('{file_path}') WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING'))").fetchone()
                    if not res_h3: continue
                    unique_cells = res_h3[0]
                    res_match = re.search(r'h3_res(\d+)', h3_col)
                    if res_match and toi_h3_totals:
                        res_val = int(res_match.group(1))
                        total_toi = toi_h3_totals.get(res_val, 1)
                        stats["lines"]["h3"][h3_col] = {"cells": unique_cells, "total": total_toi, "pct": min(100.0, (unique_cells / total_toi) * 100.0)}
                except duckdb.Error: pass

        res_pt = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POINT', 'MULTIPOINT')").fetchone()
        point_count = res_pt[0] if res_pt else 0
        if point_count > 0:
            for h3_col in h3_cols:
                try:
                    res_h3 = conn.execute(f"SELECT COUNT(DISTINCT h3_val) FROM (SELECT UNNEST({h3_col}) as h3_val FROM read_parquet('{file_path}') WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('POINT', 'MULTIPOINT'))").fetchone()
                    if not res_h3: continue
                    unique_cells = res_h3[0]
                    res_match = re.search(r'h3_res(\d+)', h3_col)
                    if res_match and toi_h3_totals:
                        res_val = int(res_match.group(1))
                        total_toi = toi_h3_totals.get(res_val, 1)
                        stats["points"]["h3"][h3_col] = {"cells": unique_cells, "total": total_toi, "pct": min(100.0, (unique_cells / total_toi) * 100.0)}
                except duckdb.Error: pass

    except duckdb.BinderException: 
        # [GLOBAL-ARC-15] Safe Semantic Introspection
        pass
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error in get_spatial_and_h3_stats: {e}")
        raise e
        
    return stats

def audit_parquet_files(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, toi_h3_totals: Dict[int, int]) -> Dict[str, Any]:
    run_dir = base_dir / "data" / "runs" / run_name
    results: Dict[str, Any] = {}
    file_pattern = re.compile(r'([a-z]+)_([a-z_]+?)_[a-zA-Z0-9_]+.*')

    parquet_files = []
    for step in ['step_0', 'step_1', 'step_2']:
        step_dir = run_dir / step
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
             except Exception: continue
        else:
             theme, feature_type = match.group(1), match.group(2)
            
        schema_key = f"{step}_{theme}_{feature_type}"
        str_path = file_path.as_posix()
        
        try: 
            res_tot = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
            total_rows = res_tot[0] if res_tot else 0
        except duckdb.Error: total_rows = 0

        try:
             root_cols_res = conn.execute(f"SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}'))").fetchall()
             root_cols = [str(r[0]) for r in root_cols_res if r[0] != 'misc']
        except duckdb.Error: continue
        
        root_stats = {}
        for col in root_cols:
            skip_top10 = col in ['id', 'geometry', 'geom_3812', 'clipped_geom', 'isochrone_geom', 'update_time', 'updatetime']
            is_arr = col.startswith('h3_res') and step in ['step_1', 'step_2']
            stats = get_field_stats(conn, str_path, f'"{col}"', is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0: root_stats[col] = stats

        try:
            misc_type_res = conn.execute(f"SELECT column_type FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}')) WHERE column_name = 'misc'").fetchone()
            all_misc_keys = get_top_level_struct_keys(str(misc_type_res[0])) if misc_type_res else []
        except duckdb.BinderException: all_misc_keys = []
            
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
            if c.startswith("h3_res"): com_paths[c] = f'"{c}"'
                
        common_stats = {}
        for k, path in com_paths.items():
            skip_top10 = k in ['id', 'geometry', 'geom_3812']
            is_arr = k.startswith('h3_res') and step in ['step_1', 'step_2']
            common_stats[k] = get_field_stats(conn, str_path, path, is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)

        contextual_stats = {}
        for key in dynamic_contextual_keys:
            stats = get_field_stats(conn, str_path, f'misc."{key}"', toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0: contextual_stats[key] = stats

        misc_all_stats = {}
        for key in all_misc_keys:
            stats = get_field_stats(conn, str_path, f'misc."{key}"', toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0: misc_all_stats[key] = stats

        distributions: Dict[str, Any] = {}
        for d_key, (path_0, path_12) in sem_paths.items():
            d_path = path_0 if step == 'step_0' else path_12
            presence = semantic_stats[d_key]['pct']
            if presence > 0:
                null_pct = 100.0 - presence
                values = get_confidence_distribution(conn, str_path, d_path) if 'confidence' in d_key else get_field_distribution(conn, str_path, d_path)
                distributions[d_key] = {"null_pct": null_pct, "values": values}
            else: distributions[d_key] = None

        for t_key in ['theme', 'type']:
            presence = common_stats[t_key]['pct']
            if presence > 0:
                distributions[t_key] = {"null_pct": 100.0 - presence, "values": get_field_distribution(conn, str_path, f'"{t_key}"')}
            else: distributions[t_key] = None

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

def generate_step_html(target_step: str, schemas_data: Dict[str, Any], output_path: str, run_name: str, base_dir: Path) -> None:
    from jinja2 import Environment, FileSystemLoader
    
    filtered_schemas = {k: v for k, v in schemas_data.items() if v["step"] == target_step}
    sorted_schemas = sorted(filtered_schemas.items(), key=lambda item: (item[1]["theme"], item[1]["type"]))

    if not sorted_schemas: return

    env = Environment(loader=FileSystemLoader(str(base_dir / "templates")))
    template = env.get_template("semantic_step_audit.html.j2")
    
    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(template.render(
                UI=UI,
                run_name=run_name,
                target_step=target_step,
                sorted_schemas=sorted_schemas,
                is_step_0=(target_step == 'step_0'),
                FILTER_MAPPINGS=FILTER_MAPPINGS
            ))
        logger.info(f"✅ Generated Step-Specific HTML Audit ({target_step.upper()}) at: {output_path}")
    except IOError as e:
        logger.error(f"❌ Error writing HTML output for {target_step}: {e}")
        raise e

def generate_compare_html(schemas_data: Dict[str, Any], output_path: str, run_name: str, ini_filters: Dict[str, List[str]], base_dir: Path) -> None:
    from jinja2 import Environment, FileSystemLoader
    
    compare_matrix: Dict[str, Any] = {}
    for key, data in schemas_data.items():
        theme, feature_type, step = data["theme"], data["type"], data["step"]
        group_key = f"{theme}_{feature_type}"
        if group_key not in compare_matrix: compare_matrix[group_key] = {"theme": theme, "type": feature_type, "step_0": None, "step_1": None, "step_2": None}
        compare_matrix[group_key][step] = data

    groups_context = []
    
    for group_key, multi_step_data in sorted(compare_matrix.items()):
        theme, ftype = multi_step_data["theme"], multi_step_data["type"]
        schema_key = f"{theme}_{ftype}"
        target_filter = FILTER_MAPPINGS.get(schema_key, "")
        allowed_values = ini_filters.get(schema_key, [])
        
        s0, s1, s2 = multi_step_data.get("step_0"), multi_step_data.get("step_1"), multi_step_data.get("step_2")
        row_0 = s0["total_rows"] if s0 else 0
        row_1 = s1["total_rows"] if s1 else 0
        row_2 = s2["total_rows"] if s2 else 0
        loss_1_pct = f"{-((row_0 - row_1)/row_0 * 100):.1f}%" if row_0 > 0 else "0%"
        loss_2_pct = f"{-((row_1 - row_2)/row_1 * 100):.1f}%" if row_1 > 0 else "0%"
        
        unified_fields: Set[str] = set()
        sem_keys = ["subtype", "class", "subclass", "basic_category", "confidence", "sources_confidence", "cat_primary", "cat_alternate"]
        for s in [s0, s1, s2]:
            if not s: continue
            for k in ["id", "geometry", "theme", "type", "version"]:
                if s["common"].get(k, {}).get("pct", 0) > 0: unified_fields.add(k)
            for k in s.get("common", {}).keys():
                if k.startswith("h3_res") and s["common"].get(k, {}).get("pct", 0) > 0: unified_fields.add(k)
            for k in sem_keys:
                if s["semantic"].get(k, {}).get("pct", 0) > 0: unified_fields.add(k)
            for k in s.get("misc_all", {}).keys(): unified_fields.add(k)
            for k in s.get("root_columns", {}).keys():
                if k not in ["bbox", "update_time", "updatetime"]: unified_fields.add(k)

        if "categories" in unified_fields and "cat_primary" in unified_fields: unified_fields.discard("categories")
        
        def field_sort_weight(f: str) -> tuple:
            core = ["id", "geometry", "theme", "type", "version"]
            sem = ["subtype", "class", "subclass", "basic_category", "cat_primary", "cat_alternate", "confidence", "sources_confidence"]
            if f in core: return (0, core.index(f))
            if f.startswith("h3_res"): return (0, 99)
            if f in sem: return (1, sem.index(f))
            return (2, f)
            
        SEM_DISPLAY = {"cat_primary": "categories.primary", "cat_alternate": "categories.alternate", "sources_confidence": "sources[].confidence"}
        
        field_objects = []
        for field in sorted(list(unified_fields), key=field_sort_weight):
            display_field = SEM_DISPLAY.get(field, field)
            is_root = field in ["id", "geometry", "theme", "type", "version"] or field.startswith("h3_")
            
            stats_0 = s0.get("semantic", {}).get(field) or s0.get("common", {}).get(field) or s0.get("root_columns", {}).get(field) if s0 else None
            stats_1 = s1.get("semantic", {}).get(field) or s1.get("common", {}).get(field) or s1.get("misc_all", {}).get(field) if s1 else None
            stats_2 = s2.get("semantic", {}).get(field) or s2.get("common", {}).get(field) or s2.get("misc_all", {}).get(field) if s2 else None
            
            field_objects.append({
                "name": field,
                "display": display_field,
                "is_root": is_root,
                "sort_weight": field_sort_weight(field)[0],
                "stats_0": stats_0,
                "stats_1": stats_1,
                "stats_2": stats_2
            })
            
        groups_context.append({
            "group_key": group_key,
            "theme": theme,
            "type": ftype,
            "target_filter": target_filter,
            "allowed_values": allowed_values,
            "fields": field_objects,
            "s0": {"rows": row_0, "data": s0},
            "s1": {"rows": row_1, "loss": loss_1_pct, "data": s1},
            "s2": {"rows": row_2, "loss": loss_2_pct, "data": s2},
            "max_benchmark": max(row_0, row_1, row_2)
        })

    env = Environment(loader=FileSystemLoader(str(base_dir / "templates")))
    template = env.get_template("semantic_compare.html.j2")
    
    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(template.render(
                UI=UI,
                run_name=run_name,
                groups=groups_context
            ))
        logger.info(f"✅ Generated Comparison Dashboard HTML at: {output_path}")
    except IOError as e:
        logger.error(f"❌ Error writing Comparison Dashboard HTML output: {e}")
        raise e

def run_semantic_matrix_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> None:
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = run_dir / "step_99"
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    toi_h3_totals = get_toi_h3_totals(base_dir)
    ini_filters = get_ini_filters(base_dir, run_name)
    
    txt_path = generate_txt_audit(run_name, base_dir, conn)
    logger.info(f"✅ TXT Audit successfully generated at: {txt_path}")
    schemas_data = audit_parquet_files(run_name, base_dir, conn, toi_h3_totals)
    
    if not schemas_data: 
        logger.warning("⚠️ Warning: No valid Step 0/1/2 schemas extracted for the HTML Matrix.")
    else:
        for target_step in ['step_0', 'step_1', 'step_2']:
            generate_step_html(target_step, schemas_data, str(audit_dir / f"semantic_audit_{target_step}_{run_name}.html"), run_name, base_dir)
        generate_compare_html(schemas_data, str(audit_dir / f"semantic_audit_compare_{run_name}.html"), run_name, ini_filters, base_dir)