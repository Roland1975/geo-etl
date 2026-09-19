#!/usr/bin/env python3
# FILE: tools/dictionary_matrix_parquet.py
# VERSION ID: X7M9B

"""
Tool: Distributed GeoParquet Auditor & Semantic Comparison Dashboard
Path: tools/dictionary_matrix_parquet.py
Description: Natively queries Overture GeoParquet files using DuckDB to generate:
             1. A full TXT audit report (SUMMARIZE & DATA PREVIEW)
             2. Distinct HTML documentation pages for each ETL step (0, 1, 2) containing Semantic Matrices.
             3. A Global Comparison Dashboard HTML highlighting data loss/enrichment across steps.
             
Algorithm steps:
    [STEP 1] Setup & Initialization: Initialize DuckDB, load the spatial extension, and compute TOI H3 constraints.
    [STEP 2] File Scanning: Scan the run directory to identify all GeoParquet files across step_0, step_1, and step_2.
    [STEP 3] TXT Audit Generation: Generate a lightweight text report featuring DuckDB SUMMARIZE stats and a 2-row preview.
    [STEP 4] Deep Semantic Parsing: Iterate through each Parquet file to:
        - [4.1] Extract Root Columns (excluding 'misc').
        - [4.2] Dynamically parse the nested `misc` STRUCT to discover 100% of contextual attributes [GLOBAL-ARC-15].
        - [4.3] Calculate exact presence (%), unique cardinality, and Top 10 values for all discovered fields (excluding ID/Geom).
        - [4.4] Evaluate H3 arrays (step 1 & 2) to accurately calculate unique cell coverage and distribution % relative to the TOI.
        - [4.5] Compute Spatial Area, Length, and H3 Coverage statistics categorized by Geometry Type (Polygons vs Lines/Points) [GLOBAL-ARC-13].
        - [4.6] Calculate global row counts for volumetric comparison.
    [STEP 5] Step-Specific HTML Generation: Assemble the structured HTML report strictly filtered by processing step.
    [STEP 6] Comparison Dashboard Generation: Map metrics across steps to highlight data survival, semantic enrichment, and exact INI filter matching.
    [STEP 7] Export: Save the final TXT and HTML assets to the dedicated data/audit/<run_name>/ folder.

Usage:
    docker exec -it geo-etl python tools/dictionary_matrix_parquet.py <run_name>
"""

import sys
import os
import re
import ast
import configparser
import duckdb
import pandas as pd
import h3
from pathlib import Path

# Pandas configuration tailored for readable, lightweight text output
pd.set_option('display.max_columns', None)
pd.set_option('display.width', 2000)

# Localization and UI static strings mapping (Strictly English)
UI = {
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

# Maps Overture Schemas to their respective INI filtering target logic (Step 2 configuration)
FILTER_MAPPINGS = {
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

def get_toi_h3_totals(base_dir: Path) -> dict:
    """Calculates the absolute maximum number of H3 cells in the configured Target Area of Interest (TOI)."""
    totals = {}
    try:
        config_path = base_dir / "config" / "settings.ini"
        if not config_path.exists():
            return totals
        
        parser = configparser.ConfigParser()
        parser.read(config_path, encoding='utf-8')
        toi_str = parser.get("global", "toi", fallback=None)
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
        print(f"Warning: Could not compute TOI H3 totals: {e}")
        
    return totals

def get_ini_filters(base_dir: Path, run_name: str) -> dict:
    """Extracts explicit categories arrays from settings.ini for Step 2, prioritizing the frozen run config."""
    filters = {}
    config_path = base_dir / "data" / "runs" / run_name / "settings.ini"
    if not config_path.exists():
        config_path = base_dir / "config" / "settings.ini"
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

def generate_txt_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> Path:
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = base_dir / "data" / "audit" / run_name
    output_file = audit_dir / f"{run_name}.txt"

    parquet_files = sorted(run_dir.rglob("*.parquet"))
    if not parquet_files:
        print(f"⚠️ No .parquet files found in {run_dir} for TXT audit.")
        return output_file

    print(f"📄 Starting Ultra-Light TXT Audit ({len(parquet_files)} files)...")
    HEAVY_COLS_TO_DROP = ['geometry', 'orig_wgs84', 'geom_3812', 'clipped_geom', 'isochrone_geom']
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL AUDIT REPORT ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n")
        for filepath in parquet_files:
            relative_path = filepath.relative_to(base_dir)
            print(f"     [TXT] Summarizing: {filepath.name}")
            f.write("=" * 100 + "\n" + f"📁 FILE: {relative_path}\n" + "=" * 100 + "\n\n")

            try:
                f.write("--- 📊 SCHEMA & NULL STATS ---\n")
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath}');").df()
                columns_to_keep = ['column_name', 'column_type', 'null_percentage']
                summary_df = summary_df[[c for c in columns_to_keep if c in summary_df.columns]]
                f.write(summary_df.to_string(index=False) + "\n\n")

                f.write("--- 🎲 DATA PREVIEW (2 Random Rows) ---\n")
                sample_df = conn.sql(f"SELECT * FROM read_parquet('{filepath}') USING SAMPLE 2 ROWS;").df()
                
                drop_targets = [c for c in HEAVY_COLS_TO_DROP if c in sample_df.columns]
                if drop_targets:
                    sample_df = sample_df.drop(columns=drop_targets)
                    
                sample_df = sample_df.dropna(axis=1, how='all')
                for col in sample_df.columns:
                    sample_df[col] = sample_df[col].astype(str).str.slice(0, 40)
                f.write(sample_df.to_string(index=False) + "\n\n\n")
                
            except Exception as e:
                f.write(f"❌ Error reading file {filepath.name}:\n{str(e)}\n\n\n")
    return output_file

def get_top_level_struct_keys(struct_str: str) -> list:
    """Parses a DuckDB STRUCT(...) definition string to extract all top-level keys."""
    match = re.match(r'^STRUCT\((.*)\)$', struct_str, flags=re.DOTALL)
    if not match: return []
    inner = match.group(1)
    keys, current_segment, depth = [], [], 0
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

def get_field_stats(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str, is_array: bool = False, skip_top10: bool = False, toi_h3_totals: dict = None) -> dict:
    """Returns exact presence percentage, unique cardinality, and Top 10 values safely. Supports array unnesting for H3 coverage."""
    stats = {'pct': 0.0, 'unique': 0, 'top10': []}
    try:
        total_rows = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path}')").fetchone()[0]
        if total_rows == 0: return stats
        
        count_val = conn.execute(f"SELECT COUNT({field_path}) FROM read_parquet('{file_path}')").fetchone()[0]
        stats['pct'] = (count_val * 100.0) / total_rows if total_rows > 0 else 0.0
        
        if is_array:
            uniq_query = f"SELECT COUNT(DISTINCT unnest_val) FROM (SELECT UNNEST({field_path}) as unnest_val FROM read_parquet('{file_path}') WHERE {field_path} IS NOT NULL)"
        else:
            uniq_query = f"SELECT COUNT(DISTINCT {field_path}) FROM read_parquet('{file_path}') WHERE {field_path} IS NOT NULL"
            
        stats['unique'] = conn.execute(uniq_query).fetchone()[0]
        
        if count_val > 0:
            is_h3 = "h3_res" in field_path
            
            if is_h3 and toi_h3_totals:
                res_match = re.search(r'h3_res(\d+)', field_path)
                if res_match:
                    res_val = int(res_match.group(1))
                    total_toi = toi_h3_totals.get(res_val, 1)
                    stats['toi_coverage'] = {
                        'cells': stats['unique'],
                        'total': total_toi,
                        'pct': min(100.0, (stats['unique'] / total_toi) * 100.0)
                    }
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
                
    except duckdb.BinderException: pass
    except Exception: pass
    return stats

def get_field_distribution(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> list:
    try:
        query = f"SELECT CAST({field_path} AS VARCHAR) as val, (COUNT(*) * 100.0) / (SELECT COUNT(*) FROM read_parquet('{file_path}')) as pct FROM read_parquet('{file_path}') WHERE {field_path} IS NOT NULL GROUP BY val ORDER BY pct DESC"
        rows = conn.execute(query).fetchall()
        return [(str(r[0]), float(r[1])) for r in rows]
    except duckdb.BinderException:
        return []

def get_confidence_distribution(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> list:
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
        return []

def get_spatial_and_h3_stats(conn: duckdb.DuckDBPyConnection, file_path: str, root_cols: list, step: str, toi_h3_totals: dict) -> dict:
    """Computes distinct spatial metrics (Area/Length) and H3 Array Coverage percentages without quantiles."""
    stats = {
        "polygons": {"area": None, "h3": {}, "unit": "km²"},
        "lines": {"length": None, "h3": {}, "unit": "km"},
        "points": {"h3": {}}
    }
    
    try:
        geom_col = 'geometry'
        if 'geom_3812' in root_cols: geom_col = 'geom_3812'
        geom_expr = geom_col
        try: conn.execute(f"SELECT ST_GeometryType({geom_col}) FROM read_parquet('{file_path}') LIMIT 1")
        except duckdb.Error: geom_expr = f"ST_GeomFromWKB({geom_col})"
            
        h3_cols = [c for c in root_cols if c.startswith("h3_res")]
            
        # 1. POLYGONS
        poly_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')").fetchone()[0]
        if poly_count > 0:
            area_q = f"SELECT MIN(ST_Area({geom_expr}::GEOGRAPHY))/1000000.0, MAX(ST_Area({geom_expr}::GEOGRAPHY))/1000000.0, STDDEV(ST_Area({geom_expr}::GEOGRAPHY))/1000000.0 FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')" if step == 'step_0' else f"SELECT MIN(ST_Area({geom_expr}))/1000000.0, MAX(ST_Area({geom_expr}))/1000000.0, STDDEV(ST_Area({geom_expr}))/1000000.0 FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')"
            if step == 'step_0': stats["polygons"]["unit"] = "km² (geography)"
            try:
                res = conn.execute(area_q).fetchone()
                if res and res[0] is not None:
                    stats["polygons"]["area"] = {"min": res[0], "max": res[1], "stddev": res[2] or 0.0}
            except duckdb.Error: pass
                
            for h3_col in h3_cols:
                try:
                    unique_cells = conn.execute(f"SELECT COUNT(DISTINCT h3_val) FROM (SELECT UNNEST({h3_col}) as h3_val FROM read_parquet('{file_path}') WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON'))").fetchone()[0]
                    res_match = re.search(r'h3_res(\d+)', h3_col)
                    if res_match and toi_h3_totals:
                        res_val = int(res_match.group(1))
                        total_toi = toi_h3_totals.get(res_val, 1)
                        stats["polygons"]["h3"][h3_col] = {"cells": unique_cells, "total": total_toi, "pct": min(100.0, (unique_cells / total_toi) * 100.0)}
                except duckdb.Error: pass

        # 2. LINES
        line_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')").fetchone()[0]
        if line_count > 0:
            len_q = f"SELECT MIN(ST_Length({geom_expr}::GEOGRAPHY))/1000.0, MAX(ST_Length({geom_expr}::GEOGRAPHY))/1000.0, STDDEV(ST_Length({geom_expr}::GEOGRAPHY))/1000.0 FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')" if step == 'step_0' else f"SELECT MIN(ST_Length({geom_expr}))/1000.0, MAX(ST_Length({geom_expr}))/1000.0, STDDEV(ST_Length({geom_expr}))/1000.0 FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING')"
            if step == 'step_0': stats["lines"]["unit"] = "km (geography)"
            try:
                res = conn.execute(len_q).fetchone()
                if res and res[0] is not None:
                    stats["lines"]["length"] = {"min": res[0], "max": res[1], "stddev": res[2] or 0.0}
            except duckdb.Error: pass
            
            for h3_col in h3_cols:
                try:
                    unique_cells = conn.execute(f"SELECT COUNT(DISTINCT h3_val) FROM (SELECT UNNEST({h3_col}) as h3_val FROM read_parquet('{file_path}') WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('LINESTRING', 'MULTILINESTRING'))").fetchone()[0]
                    res_match = re.search(r'h3_res(\d+)', h3_col)
                    if res_match and toi_h3_totals:
                        res_val = int(res_match.group(1))
                        total_toi = toi_h3_totals.get(res_val, 1)
                        stats["lines"]["h3"][h3_col] = {"cells": unique_cells, "total": total_toi, "pct": min(100.0, (unique_cells / total_toi) * 100.0)}
                except duckdb.Error: pass

        # 3. POINTS
        point_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POINT', 'MULTIPOINT')").fetchone()[0]
        if point_count > 0:
            for h3_col in h3_cols:
                try:
                    unique_cells = conn.execute(f"SELECT COUNT(DISTINCT h3_val) FROM (SELECT UNNEST({h3_col}) as h3_val FROM read_parquet('{file_path}') WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('POINT', 'MULTIPOINT'))").fetchone()[0]
                    res_match = re.search(r'h3_res(\d+)', h3_col)
                    if res_match and toi_h3_totals:
                        res_val = int(res_match.group(1))
                        total_toi = toi_h3_totals.get(res_val, 1)
                        stats["points"]["h3"][h3_col] = {"cells": unique_cells, "total": total_toi, "pct": min(100.0, (unique_cells / total_toi) * 100.0)}
                except duckdb.Error: pass

    except duckdb.BinderException: pass
    return stats

def audit_parquet_files(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, toi_h3_totals: dict) -> dict:
    run_dir = base_dir / "data" / "runs" / run_name
    results = {}
    file_pattern = re.compile(r'([a-z]+)_([a-z_]+?)_[a-zA-Z0-9_]+.*')

    parquet_files = []
    for step in ['step_0', 'step_1', 'step_2']:
        step_dir = run_dir / step
        if step_dir.exists():
            for f in step_dir.iterdir():
                if f.is_file() and not f.name.startswith('.') and 'isochrones' not in f.name and 'clipped' not in f.name:
                     parquet_files.append((step, f))

    print(f"\n📊 Starting Native DuckDB Semantic Audit for HTML Matrices...")

    for step, file_path in parquet_files:
        file_name = file_path.name
        match = file_pattern.search(file_name)
        if not match:
             try:
                 theme = conn.execute(f"SELECT theme FROM read_parquet('{file_path}') LIMIT 1").fetchone()[0]
                 feature_type = conn.execute(f"SELECT type FROM read_parquet('{file_path}') LIMIT 1").fetchone()[0]
             except Exception: continue
        else:
             theme, feature_type = match.group(1), match.group(2)
            
        schema_key = f"{step}_{theme}_{feature_type}"
        print(f"     [HTML] Profiling Matrix & Distributions: {step.upper()} | {theme}_{feature_type}...")
        str_path = str(file_path).replace('\\', '/')
        
        try: total_rows = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()[0]
        except duckdb.Error: total_rows = 0

        try:
             root_cols_res = conn.execute(f"SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}'))").fetchall()
             root_cols = [r[0] for r in root_cols_res if r[0] != 'misc']
        except duckdb.Error: continue
        
        root_stats = {}
        for col in root_cols:
            skip_top10 = col in ['id', 'geometry', 'geom_3812', 'clipped_geom', 'isochrone_geom', 'update_time', 'updatetime']
            is_arr = col.startswith('h3_res') and step in ['step_1', 'step_2']
            stats = get_field_stats(conn, str_path, f'"{col}"', is_array=is_arr, skip_top10=skip_top10, toi_h3_totals=toi_h3_totals)
            if stats['pct'] > 0: root_stats[col] = stats

        try:
            misc_type_res = conn.execute(f"SELECT column_type FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}')) WHERE column_name = 'misc'").fetchone()
            all_misc_keys = get_top_level_struct_keys(misc_type_res[0]) if misc_type_res else []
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

        distributions = {}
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

def get_filter_badge(field_name: str, target_filter: str) -> str:
    """Injects a visual badge if the field is the target of the INI filter."""
    if field_name == target_filter:
        return f' <span title="Targeted by INI step_2 logic" style="background: #f59e0b; color: white; padding: 2px 4px; border-radius: 4px; font-size: 0.8em; margin-left: 4px; white-space: nowrap;">{UI["INI_FILTER"]}</span>'
    return ''

def format_cell(stats: dict, cardinality: str) -> str:
    if stats is None or stats.get('pct', 0.0) == 0.0:
        return '<span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">-</span>'
    pct = stats['pct']
    pct_text = f"{int(pct)}% {UI['PRESENT'].lower()}" if pct.is_integer() else f"{pct:.1f}% {UI['PRESENT'].lower()}"
    return f'<div style="line-height: 1.3;"><span class="badge-tc">{cardinality}</span><br><span class="tc-desc" style="font-size: 0.8em; color: var(--pico-muted-color); display: inline-block; margin-top: 3px;">{pct_text}</span></div>'

def format_dist_cell(dist_data: dict) -> str:
    if not dist_data: return '<span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">-</span>'
    null_pct = dist_data["null_pct"]
    null_str = f"{int(null_pct)}%" if null_pct.is_integer() else f"{null_pct:.1f}%"
    
    html = f'<div style="font-size: 0.80rem; color: var(--pico-muted-color); border-bottom: 1px solid #334155; padding-bottom: 4px; margin-bottom: 6px;">{UI["NULL"]}: {null_str}</div>'
    html += '<div style="display: flex; flex-direction: column; gap: 4px; max-height: 300px; overflow-y: auto; padding-right: 4px;">'
    for val, pct in dist_data["values"]:
        display_val = val[:35] + '...' if len(val) > 35 else val
        if not display_val or display_val.lower() == 'none': display_val = f"<i>{UI['NULL_VAL']}</i>"
        pct_str = f"{int(pct)}%" if pct.is_integer() else f"{pct:.1f}%"
        html += f'<span class="badge-tc" style="background-color: rgba(16, 185, 129, 0.1); color: #34d399; border-color: rgba(16, 185, 129, 0.3); font-size: 0.75rem; text-align: left; padding: 2px 6px; display: flex; justify-content: space-between;"><span>{display_val}</span> <span style="opacity: 0.8; margin-left: 8px;">{pct_str}</span></span>'
    html += '</div>'
    return html

def format_spatial_block(title: str, stats: dict, format_type: str = "float") -> str:
    if not stats: return ""
    def fmt(v):
        if v is None: return "N/A"
        if format_type == "int": return f"{int(v)}"
        val_str = f"{v:.6f}"
        if '.' in val_str: val_str = val_str.rstrip('0').rstrip('.')
        return val_str

    html = f'<div style="margin-bottom: 12px; background-color: var(--pico-form-element-disabled-background-color); padding: 8px; border-radius: 6px; border: 1px solid var(--pico-muted-border-color);">'
    html += f'<div style="font-weight: bold; color: var(--pico-primary); font-size: 0.9em; margin-bottom: 6px;">{title}</div>'
    html += f'<div style="font-size: 0.8rem; color: var(--pico-color);">'
    html += f'<span style="color: #fbbf24;">{UI["MIN"]}:</span> {fmt(stats.get("min"))} | '
    html += f'<span style="color: #fbbf24;">{UI["MAX"]}:</span> {fmt(stats.get("max"))} | '
    html += f'<span style="color: #fbbf24;">{UI["STDDEV"]}:</span> {fmt(stats.get("stddev"))}'
    html += f'</div></div>'
    return html

def format_h3_coverage_block(title: str, stats: dict) -> str:
    if not stats: return ""
    cells = stats.get('cells', 0)
    total = stats.get('total', 1)
    pct = min(100.0, stats.get('pct', 0.0))
    
    html = f'<div style="margin-bottom: 12px; background-color: rgba(168, 85, 247, 0.05); padding: 8px; border-radius: 6px; border: 1px solid rgba(168, 85, 247, 0.3);">'
    html += f'<div style="font-weight: bold; color: #c084fc; font-size: 0.9em; margin-bottom: 4px;">{title}</div>'
    html += f'<div style="font-size: 0.8rem; color: var(--pico-color); line-height: 1.4;">'
    html += f'{UI["CELLS_TOI"]}: <strong>{total:,}</strong><br>'
    html += f'{UI["CELLS_UNIQUE"]}: <strong>{cells:,}</strong><br>'
    html += f'{UI["CELLS_PCT"]}: <strong>{pct:.2f}%</strong>'
    html += f'</div></div>'
    return html

def format_compare_cell(stats: dict, is_target_filter: bool = False, allowed_values: list = None) -> str:
    if not stats or stats.get('pct') is None or stats.get('pct') == 0:
        return f'<span class="badge-tc-na">N/A (0%)</span>'
        
    pct = stats['pct']
    null_pct = 100.0 - pct
    uniq = stats.get('unique', 0)
    
    pct_str = f"{pct:.1f}%" if not pct.is_integer() else f"{int(pct)}%"
    null_str = f"{null_pct:.1f}%" if not null_pct.is_integer() else f"{int(null_pct)}%"
    
    extra_html = ""
    if 'toi_coverage' in stats:
        cov = stats['toi_coverage']
        cov_pct = min(100.0, cov['pct'])
        extra_html = f'''
        <div style="margin-top: 6px; padding-top: 4px; border-top: 1px dashed var(--pico-muted-border-color); display: flex; flex-direction: column; gap: 2px;">
            <span style="color: #c084fc; font-weight: bold;">{UI["CELLS_UNIQUE"]}: {cov['cells']:,}</span>
            <span style="color: #c084fc; opacity: 0.9;">{UI["CELLS_TOI"]}: {cov['total']:,}</span>
            <span style="color: #c084fc; opacity: 0.9;">{UI["CELLS_PCT"]}: {cov_pct:.2f}%</span>
        </div>
        '''
    elif stats.get('top10'):
        top10 = stats['top10']
        extra_html = f'<div style="margin-top: 6px; padding-top: 4px; border-top: 1px dashed var(--pico-muted-border-color);">'
        extra_html += f'<span style="font-size: 0.85em; color: var(--pico-muted-color);">{UI["TOP_10"]} :</span><br>'
        for val, cnt, v_pct in top10:
            v_pct_str = f"{v_pct:.1f}%" if not v_pct.is_integer() else f"{int(v_pct)}%"
            display_val = val[:35] + '...' if len(val) > 35 else val
            if not display_val or display_val.lower() == 'none': display_val = f"<i>{UI['NULL_VAL']}</i>"
            
            match_badge = ""
            clean_val = val.strip().strip("'").strip('"')
            if is_target_filter and allowed_values and clean_val in allowed_values:
                match_badge = ' <span style="color: #34d399; font-weight: bold;" title="Allowed by INI">✓</span>'
            elif is_target_filter and allowed_values and clean_val not in allowed_values and clean_val != 'None':
                match_badge = ' <span style="color: #f87171; font-weight: bold;" title="Filtered by INI">✗</span>'
                
            extra_html += f'<div style="display: flex; justify-content: space-between; font-size: 0.8em;"><span>{display_val}{match_badge}</span><span style="opacity: 0.8;">{cnt:,} ({v_pct_str})</span></div>'
        extra_html += '</div>'
    
    return f'''
    <div style="font-size: 0.85em; display: flex; flex-direction: column; gap: 2px;">
        <span style="color: #34d399; font-weight: bold;">{UI["PRESENT"]} : {pct_str}</span>
        <span style="color: #f87171;">{UI["NULL"]} : {null_str}</span>
        <span style="color: #60a5fa;">{UI["UNIQUE"]} : {uniq:,}</span>
        {extra_html}
    </div>
    '''

def generate_step_html(target_step: str, schemas_data: dict, output_path: str, run_name: str) -> None:
    dict_rows, matrix_rows, contextual_rows, dist_rows = "", "", "", ""
    spatial_poly_rows, spatial_lines_pts_rows = "", ""

    filtered_schemas = {k: v for k, v in schemas_data.items() if v["step"] == target_step}
    sorted_schemas = sorted(filtered_schemas.items(), key=lambda item: (item[1]["theme"], item[1]["type"]))

    if not sorted_schemas: return
    is_step_0 = (target_step == 'step_0')

    for schema, data in sorted_schemas:
        step_badge = f'<span class="badge-step" style="background-color: #64748b; font-size: 0.8rem; margin-right: 8px;">{data["step"].upper()}</span>'
        sem, com, ctx_filtered, root_cols = data["semantic"], data["common"], data["contextual"], data.get("root_columns", {})
        misc_all, dists, spat = data.get("misc_all", {}), data.get("distributions", {}), data.get("spatial", {})
        target_filter = FILTER_MAPPINGS.get(f"{data['theme']}_{data['type']}")

        semantic_badges = []
        if sem["class"].get('pct', 0) > 0: semantic_badges.append(f'<span class="badge-tc">class{get_filter_badge("class", target_filter)}</span>')
        if sem["subclass"].get('pct', 0) > 0: semantic_badges.append(f'<span class="badge-tc">subclass{get_filter_badge("subclass", target_filter)}</span>')
        if sem["subtype"].get('pct', 0) > 0: semantic_badges.append(f'<span class="badge-tc">subtype{get_filter_badge("subtype", target_filter)}</span>')
        if sem["basic_category"].get('pct', 0) > 0: semantic_badges.append(f'<span class="badge-tc">basic_category{get_filter_badge("basic_category", target_filter)}</span>')
        if sem["cat_primary"].get('pct', 0) > 0: semantic_badges.append(f'<span class="badge-tc">categories.primary{get_filter_badge("categories.primary", target_filter)}</span>')
        if sem["cat_alternate"].get('pct', 0) > 0: semantic_badges.append('<span class="badge-tc">categories.alternate</span>')
        
        sem_html = f'<div class="io-block">{" ".join(semantic_badges)}</div>' if semantic_badges else f'<div class="io-block"><span class="badge-tc-na">{UI["NO_SEM_HIERARCHY"]}</span></div>'
        ctx_list = list(ctx_filtered.keys())
        ctx_html = f'<div class="schema-code">{UI["CTX_MISC"]}: {", ".join(ctx_list)}.</div>' if ctx_list else ''
        
        quality_html = '<span class="badge-tc-na">N/A</span>'
        if sem["confidence"].get('pct', 0) > 0 and sem["sources_confidence"].get('pct', 0) > 0: quality_html = '<code>confidence</code> (Root of <code>misc</code>)<br><code>sources[].confidence</code>'
        elif sem["confidence"].get('pct', 0) > 0: quality_html = '<code>confidence</code> (Root of <code>misc</code>)'
        elif sem["sources_confidence"].get('pct', 0) > 0: quality_html = '<code>sources[].confidence</code>'
        
        h3_rep_stat = {}
        h3_col_name = "h3_resX"
        for key, val in com.items():
            if key.startswith("h3_res") and val.get("pct", 0) > 0:
                h3_rep_stat = val
                h3_col_name = key
                break
                
        h3_badge = f'<span class="badge-tc">{h3_col_name}</span>' if not is_step_0 and h3_rep_stat.get('pct', 0) > 0 else f'<span class="badge-tc-na" style="text-decoration: line-through;">h3_resX</span>'
        common_fields_html = f'<div class="io-block"><span class="badge-tc">id</span> <span class="badge-tc">geometry</span> <span class="badge-tc">theme</span> <span class="badge-tc">type</span> <span class="badge-tc">version</span> {h3_badge}</div>'

        dict_rows += f"<tr><td style='vertical-align: middle;'>{step_badge}<span class='badge-step badge-step-schema'>{data['theme']}</span><br><code>{data['type']}</code></td><td style='vertical-align: middle;'>{common_fields_html}</td><td style='vertical-align: middle;'>{sem_html}{ctx_html}</td><td style='vertical-align: middle;'>{quality_html}</td></tr>"
        h3_matrix_cell = f'<td style="vertical-align: middle; border-right: 2px solid var(--pico-muted-border-color);"><span class="badge-tc-na">{UI["NA_STEP_0"]}</span></td>' if is_step_0 else f'<td style="vertical-align: middle; border-right: 2px solid var(--pico-muted-border-color);">{format_cell(h3_rep_stat, "0-n")}</td>'

        matrix_rows += f"""<tr>
            <td style="text-align: left; vertical-align: middle;">{step_badge}<span class="badge-step badge-step-schema">{data['theme']}</span></td>
            <td style="text-align: left; vertical-align: middle;"><code>{data['type']}</code></td>
            <td style="vertical-align: middle;">{format_cell(com.get("id", {}), '1-1')}</td>
            <td style="vertical-align: middle;">{format_cell(com.get("geometry", {}), '1-1')}</td>
            <td style="vertical-align: middle;">{format_cell(com.get("theme", {}), '1-1')}</td>
            <td style="vertical-align: middle;">{format_cell(com.get("type", {}), '1-1')}</td>
            <td style="vertical-align: middle;">{format_cell(com.get("version", {}), '1-1')}</td>
            {h3_matrix_cell}
            <td style="vertical-align: middle;">{format_cell(sem.get("subtype", {}), '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem.get("class", {}), '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem.get("subclass", {}), '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem.get("basic_category", {}), '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem.get("confidence", {}), '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem.get("sources_confidence", {}), '0-n')}</td>
            <td style="vertical-align: middle;">{format_cell(sem.get("cat_primary", {}), '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem.get("cat_alternate", {}), '0-n')}</td>
        </tr>"""

        root_badges = []
        for field, stats in sorted(root_cols.items()):
            pct = stats['pct']
            pct_str = f"{int(pct)}%" if pct.is_integer() else f"{pct:.1f}%"
            root_badges.append(f'<span class="badge-tc" style="background-color: rgba(245, 158, 11, 0.15); color: #fbbf24; border-color: rgba(245, 158, 11, 0.4);">{field} <span style="opacity:0.7; margin-left:4px;">({pct_str} | {stats["unique"]} uniq)</span>{get_filter_badge(field, target_filter)}</span>')

        misc_badges = []
        for field, stats in sorted(misc_all.items()):
            pct = stats['pct']
            pct_str = f"{int(pct)}%" if pct.is_integer() else f"{pct:.1f}%"
            misc_badges.append(f'<span class="badge-tc" style="background-color: rgba(59, 130, 246, 0.15); color: #60a5fa; border-color: rgba(59, 130, 246, 0.4);">misc.{field} <span style="opacity:0.7; margin-left:4px;">({pct_str} | {stats["unique"]} uniq)</span>{get_filter_badge(field, target_filter)}</span>')
        
        ctx_badges_html = '<div style="display: flex; flex-wrap: wrap; gap: 8px; align-items: center;">' + "".join(root_badges) + "".join(misc_badges) + '</div>' if (root_badges or misc_badges) else f'<span class="badge-tc-na">{UI["NO_ATTR_FOUND"]}</span>'
        contextual_rows += f"<tr><td style='vertical-align: middle;'>{step_badge}<span class='badge-step badge-step-schema'>{data['theme']}</span></td><td style='vertical-align: middle;'><code>{data['type']}</code></td><td style='vertical-align: middle;'>{ctx_badges_html}</td></tr>"

        dist_rows += f"""<tr>
            <td style="text-align: left; vertical-align: top;">{step_badge}<span class="badge-step badge-step-schema">{data['theme']}</span></td>
            <td style="text-align: left; vertical-align: top;"><code>{data['type']}</code></td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("theme"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("type"))}</td>
            <td style="vertical-align: top; border-left: 2px solid var(--pico-muted-border-color);">{format_dist_cell(dists.get("subtype"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("class"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("subclass"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("basic_category"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("confidence"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("sources_confidence"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("cat_primary"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("cat_alternate"))}</td>
        </tr>"""

        spat_poly = spat.get("polygons")
        if spat_poly and spat_poly.get("area"):
            area_html = format_spatial_block(f"{UI['GEOM_AREA']} ({spat_poly.get('unit', 'km²')})", spat_poly["area"], "float")
            h3_html = ""
            if is_step_0: h3_html = f'<div class="io-block"><span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">{UI["NA_H3_STEP_0"]}</span></div>'
            elif spat_poly.get("h3"):
                for h3_col, h3_stats in sorted(spat_poly.get("h3", {}).items()):
                    h3_html += format_h3_coverage_block(f"{h3_col}", h3_stats)
            else: h3_html = f'<span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">{UI["NO_H3_DATA"]}</span>'
            spatial_poly_rows += f"<tr><td style='vertical-align: top;'>{step_badge}<span class='badge-step badge-step-schema'>{data['theme']}</span></td><td style='vertical-align: top;'><code>{data['type']}</code></td><td style='vertical-align: top; border-right: 2px solid var(--pico-muted-border-color);'>{area_html}</td><td style='vertical-align: top;'>{h3_html}</td></tr>"

        spat_lines, spat_points = spat.get("lines"), spat.get("points")
        if spat_lines and spat_lines.get("length"):
            len_html = format_spatial_block(f"{UI['GEOM_LEN']} ({spat_lines.get('unit', 'km')})", spat_lines["length"], "float")
            h3_html = ""
            if is_step_0: h3_html = f'<div class="io-block"><span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">{UI["NA_H3_STEP_0"]}</span></div>'
            elif spat_lines.get("h3"):
                for h3_col, h3_stats in sorted(spat_lines.get("h3", {}).items()):
                    h3_html += format_h3_coverage_block(f"{h3_col}", h3_stats)
            else: h3_html = f'<span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">{UI["NO_H3_DATA"]}</span>'
            spatial_lines_pts_rows += f"<tr><td style='vertical-align: top;'>{step_badge}<span class='badge-step badge-step-schema'>{data['theme']}</span></td><td style='vertical-align: top;'><code>{data['type']} (Lines)</code></td><td style='vertical-align: top; border-right: 2px solid var(--pico-muted-border-color);'>{len_html}</td><td style='vertical-align: top;'>{h3_html}</td></tr>"
                
        if spat_points and (spat_points.get("h3") or is_step_0):
            pt_html = f'<div style="margin-bottom: 12px; padding: 8px; border-radius: 6px; border: 1px solid var(--pico-muted-border-color); color: var(--pico-muted-color); font-size: 0.9em;">{UI["NA_PT_AREA"]}</div>'
            h3_html = ""
            if is_step_0: h3_html = f'<div class="io-block"><span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">{UI["NA_H3_STEP_0"]}</span></div>'
            elif spat_points.get("h3"):
                for h3_col, h3_stats in sorted(spat_points.get("h3", {}).items()):
                    h3_html += format_h3_coverage_block(f"{h3_col} {UI['H3_PT_ALWAYS_1']}", h3_stats)
            else: h3_html = f'<span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">{UI["NO_H3_DATA"]}</span>'
            spatial_lines_pts_rows += f"<tr><td style='vertical-align: top;'>{step_badge}<span class='badge-step badge-step-schema'>{data['theme']}</span></td><td style='vertical-align: top;'><code>{data['type']} (Points)</code></td><td style='vertical-align: top; border-right: 2px solid var(--pico-muted-border-color);'>{pt_html}</td><td style='vertical-align: top;'>{h3_html}</td></tr>"

    h3_header = f"<th><code>h3_resX</code></th>" if not is_step_0 else f"<th><del><code>h3_resX</code></del></th>"
    poly_msg = spatial_poly_rows if spatial_poly_rows else f'<tr><td colspan="4"><span class="badge-tc-na">{UI["NO_POLY"]}</span></td></tr>'
    line_msg = spatial_lines_pts_rows if spatial_lines_pts_rows else f'<tr><td colspan="4"><span class="badge-tc-na">{UI["NO_LINE_PT"]}</span></td></tr>'

    html_content = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{UI["STEP_AUDIT_TITLE"]} - {target_step.upper()}</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
    <style>
        :root {{ --pico-font-size: 1.05rem; }}
        body {{ padding: 20px; font-size: var(--pico-font-size); }}
        .step-card {{ background-color: var(--pico-form-element-disabled-background-color); border: 1px solid var(--pico-form-element-border-color); border-radius: var(--pico-border-radius); padding: 1.5rem 2rem; margin-bottom: 2rem; box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1); }}
        .step-title {{ color: var(--pico-primary); border-bottom: 2px solid var(--pico-primary-background); padding-bottom: 0.5rem; margin-bottom: 1.5rem; font-size: 1.5rem; }}
        .badge-step-schema {{ background-color: #3b82f6; color: #ffffff; padding: 4px 10px; border-radius: 4px; font-size: 0.9rem; font-weight: bold; white-space: nowrap; display: inline-block; margin-bottom: 4px; }}
        .badge-step {{ display: inline-block; padding: 4px 8px; border-radius: 4px; font-weight: bold; font-family: monospace; color: white; vertical-align: top; }}
        .badge-tc {{ display: inline-block; margin: 2px; padding: 4px 8px; border-radius: 4px; font-size: 0.8rem; font-weight: bold; font-family: monospace; background-color: rgba(16, 185, 129, 0.15); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4); white-space: nowrap; }}
        .badge-tc-na {{ display: inline-block; margin: 2px; padding: 4px 8px; border-radius: 4px; font-size: 0.8rem; font-weight: bold; font-family: monospace; background-color: var(--pico-muted-border-color); color: var(--pico-muted-color); border: 1px solid var(--pico-muted-border-color); white-space: nowrap; }}
        .schema-code {{ font-size: 0.85em; color: #93c5fd; display: block; margin-top: 6px; padding-left: 10px; border-left: 2px solid #3b82f6; font-family: monospace; }}
        .io-block {{ margin-bottom: 8px; }}
        table {{ font-size: 0.90rem; }}
        th, td {{ vertical-align: top; padding: 12px; }}
        ::-webkit-scrollbar {{ width: 8px; }}
        ::-webkit-scrollbar-track {{ background: var(--pico-form-element-disabled-background-color); border-radius: 4px; }}
        ::-webkit-scrollbar-thumb {{ background: #475569; border-radius: 4px; }}
        ::-webkit-scrollbar-thumb:hover {{ background: #64748b; }}
    </style>
</head>
<body class="container-fluid">
    <hgroup style="margin-bottom: 2rem;">
        <h1>{UI["STEP_AUDIT_TITLE"]} - {target_step.upper()}</h1>
        <p>{UI["RUN"]}: <code>{run_name}</code></p>
    </hgroup>
    <section class="step-card" id="semantic-dictionary">
        <h2 class="step-title">{UI["DICT_SEC"]}</h2>
        <div class="overflow-auto"><table class="striped"><thead><tr><th style="width: 15%;">{UI["THEME_TYPE"]}</th><th style="width: 25%;">{UI["COMMON_FIELDS"]}</th><th style="width: 35%;">{UI["SEMANTIC_ATTR"]} (<code>misc</code>)</th><th style="width: 25%;">{UI["QUALITY_CONF"]}</th></tr></thead><tbody>{dict_rows}</tbody></table></div>
    </section>
    <section class="step-card" id="semantic-matrix">
        <h2 class="step-title">{UI["MATRIX_SEC"]}</h2>
        <div class="overflow-auto"><table class="striped" style="text-align: center;"><thead><tr>
            <th style="text-align: left;">Theme</th><th style="text-align: left;">Type</th>
            <th><code>id</code></th><th><code>geometry</code></th><th><code>theme</code></th><th><code>type</code></th><th><code>version</code></th>{h3_header}
            <th><code>subtype</code></th><th><code>class</code></th><th><code>subclass</code></th><th><code>basic_category</code></th><th><code>confidence</code></th><th><code>sources[].confidence</code></th><th><code>categories.primary</code></th><th><code>categories.alternate</code></th>
        </tr></thead><tbody>{matrix_rows}</tbody></table></div>
    </section>
    <section class="step-card" id="semantic-contextual">
        <h2 class="step-title">{UI["CTX_SEC"]}</h2>
        <div class="overflow-auto"><table class="striped" style="text-align: left;"><thead><tr><th style="width: 15%;">Theme</th><th style="width: 15%;">Type</th><th style="width: 70%;">{UI["ATTR_MAP_MATRIX"]}</th></tr></thead><tbody>{contextual_rows}</tbody></table></div>
    </section>
    <section class="step-card" id="semantic-distributions">
        <h2 class="step-title">{UI["DIST_SEC"]}</h2>
        <div class="overflow-auto"><table class="striped" style="text-align: center;"><thead><tr>
            <th style="text-align: left;">Theme</th><th style="text-align: left;">Type</th>
            <th><code>theme</code></th><th><code>type</code></th><th style="border-left: 2px solid var(--pico-muted-border-color);"><code>subtype</code></th>
            <th><code>class</code></th><th><code>subclass</code></th><th><code>basic_category</code></th><th><code>confidence</code></th><th><code>sources[].confidence</code></th><th><code>categories.primary</code></th><th><code>categories.alternate</code></th>
        </tr></thead><tbody>{dist_rows}</tbody></table></div>
    </section>
    <section class="step-card" id="spatial-profiling">
        <h2 class="step-title">{UI["SPAT_POLY_SEC"]}</h2>
        <div class="overflow-auto"><table class="striped" style="text-align: left;"><thead><tr><th style="width: 15%;">Theme</th><th style="width: 15%;">Type</th><th style="width: 35%; border-right: 2px solid var(--pico-muted-border-color);">{UI["GEOM_AREA"]}</th><th style="width: 35%;">{UI["H3_ARRAYS"]}</th></tr></thead><tbody>{poly_msg}</tbody></table></div>
    </section>
    <section class="step-card" id="spatial-lines-pts-profiling">
        <h2 class="step-title">{UI["SPAT_LINE_PT_SEC"]}</h2>
        <div class="overflow-auto"><table class="striped" style="text-align: left;"><thead><tr><th style="width: 15%;">Theme</th><th style="width: 15%;">Type</th><th style="width: 35%; border-right: 2px solid var(--pico-muted-border-color);">{UI["GEOM_LEN"]}</th><th style="width: 35%;">{UI["H3_ARRAYS"]}</th></tr></thead><tbody>{line_msg}</tbody></table></div>
    </section>
</body>
</html>
"""
    try:
        with open(output_path, 'w', encoding='utf-8') as f: f.write(html_content)
        print(f"✅ Generated Step-Specific HTML Audit ({target_step.upper()}) at: {output_path}")
    except IOError as e: print(f"❌ Error writing HTML output for {target_step}: {e}")


def generate_compare_html(schemas_data: dict, output_path: str, run_name: str, ini_filters: dict) -> None:
    compare_matrix = {}
    for key, data in schemas_data.items():
        theme, feature_type, step = data["theme"], data["type"], data["step"]
        group_key = f"{theme}_{feature_type}"
        if group_key not in compare_matrix: compare_matrix[group_key] = {"theme": theme, "type": feature_type, "step_0": None, "step_1": None, "step_2": None}
        compare_matrix[group_key][step] = data

    html_articles, toc_links = "", ""
    for group_key, multi_step_data in sorted(compare_matrix.items()):
        theme, ftype = multi_step_data["theme"], multi_step_data["type"]
        toc_links += f'<li><a href="#{group_key}" style="background-color: var(--pico-primary-background); color: var(--pico-primary-inverse); padding: 4px 12px; border-radius: 4px; text-decoration: none; font-size: 0.9em; display: inline-block; font-weight: bold;">{theme}.{ftype}</a></li>'

    for group_key, multi_step_data in sorted(compare_matrix.items()):
        theme, ftype = multi_step_data["theme"], multi_step_data["type"]
        schema_key = f"{theme}_{ftype}"
        target_filter = FILTER_MAPPINGS.get(schema_key)
        allowed_values = ini_filters.get(schema_key, [])
        
        s0, s1, s2 = multi_step_data.get("step_0"), multi_step_data.get("step_1"), multi_step_data.get("step_2")
        row_0 = s0["total_rows"] if s0 else 0
        row_1 = s1["total_rows"] if s1 else 0
        row_2 = s2["total_rows"] if s2 else 0
        loss_1_pct = f"{-((row_0 - row_1)/row_0 * 100):.1f}%" if row_0 > 0 else "0%"
        loss_2_pct = f"{-((row_1 - row_2)/row_1 * 100):.1f}%" if row_1 > 0 else "0%"
        
        unified_fields = set()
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
        
        def field_sort_weight(f):
            core = ["id", "geometry", "theme", "type", "version"]
            sem = ["subtype", "class", "subclass", "basic_category", "cat_primary", "cat_alternate", "confidence", "sources_confidence"]
            if f in core: return (0, core.index(f))
            if f.startswith("h3_res"): return (0, 99)
            if f in sem: return (1, sem.index(f))
            return (2, f)
            
        SEM_DISPLAY = {"cat_primary": "categories.primary", "cat_alternate": "categories.alternate", "sources_confidence": "sources[].confidence"}
        table_rows = ""
        for field in sorted(list(unified_fields), key=field_sort_weight):
            display_field = SEM_DISPLAY.get(field, field)
            is_root = field in ["id", "geometry", "theme", "type", "version"] or field.startswith("h3_")
            row_title = f'<span style="color: #6ee7b7; font-size: 0.85em; text-transform: uppercase; letter-spacing: 1px;">{UI["ROOT_FIELD"]}</span><br><code>{display_field}</code>' if is_root else f'<span style="color: #93c5fd; font-size: 0.85em; text-transform: uppercase; letter-spacing: 1px;">{UI["ATTRIBUTE"]}</span><br><code>{display_field}</code>'
            
            is_target = (display_field == target_filter)
            filter_badge = get_filter_badge(display_field, target_filter)
            
            stats_0 = s0.get("semantic", {}).get(field) or s0.get("common", {}).get(field) or s0.get("root_columns", {}).get(field) if s0 else None
            stats_1 = s1.get("semantic", {}).get(field) or s1.get("common", {}).get(field) or s1.get("misc_all", {}).get(field) if s1 else None
            stats_2 = s2.get("semantic", {}).get(field) or s2.get("common", {}).get(field) or s2.get("misc_all", {}).get(field) if s2 else None
                
            c0 = format_compare_cell(stats_0, is_target_filter=is_target, allowed_values=allowed_values)
            c1 = format_compare_cell(stats_1, is_target_filter=is_target, allowed_values=allowed_values)
            c2 = format_compare_cell(stats_2, is_target_filter=is_target, allowed_values=allowed_values)
            
            row_bg = "background-color: rgba(59, 130, 246, 0.05);" if field_sort_weight(field)[0] == 1 else ""
            table_rows += f'<tr style="{row_bg}"><td style="font-family: monospace; border-right: 1px solid var(--pico-muted-border-color); vertical-align: middle;">{row_title}{filter_badge}</td><td style="text-align: left; vertical-align: top;">{c0}</td><td style="text-align: left; vertical-align: top;">{c1}</td><td style="text-align: left; vertical-align: top;">{c2}</td></tr>'

        def render_volumetrics(step_data, step_title, rows, loss_text=None, max_rows=1):
            if not step_data: return f'<div><h4 style="color: var(--pico-muted-color);">{step_title}</h4><p class="secondary">{UI["NO_DATA"]}</p></div>'
            prog_val, prog_max = (rows if rows > 0 else 0), (max_rows if max_rows > 0 else 1)
            loss_span = f'<span style="color: #fbbf24; font-size: 0.8em; margin-left: 10px;">({loss_text})</span>' if loss_text else ''
            return f'<div style="background-color: var(--pico-form-element-disabled-background-color); padding: 1rem; border-radius: var(--pico-border-radius); border: 1px solid var(--pico-muted-border-color);"><h4 style="color: var(--pico-primary); margin-bottom: 0.5rem;">{step_title}</h4><strong>{UI["VOLUMETRY"]}: {rows:,}</strong> {loss_span}<progress value="{prog_val}" max="{prog_max}" style="margin-top: 5px; margin-bottom: 1rem;"></progress></div>'

        max_benchmark = max(row_0, row_1, row_2)
        col_0 = render_volumetrics(s0, UI["STEP_0"], row_0, max_rows=max_benchmark)
        col_1 = render_volumetrics(s1, UI["STEP_1"], row_1, loss_text=loss_1_pct, max_rows=max_benchmark)
        col_2 = render_volumetrics(s2, UI["STEP_2"], row_2, loss_text=loss_2_pct, max_rows=max_benchmark)

        html_articles += f'<article id="{group_key}" style="margin-bottom: 2rem; border-radius: var(--pico-border-radius);"><header style="padding: 1rem; background-color: var(--pico-primary-background); border-top-left-radius: var(--pico-border-radius); border-top-right-radius: var(--pico-border-radius);"><h3 style="margin: 0; color: white;">{UI["MATCHING_COMPARE"]} : <code>{theme}.{ftype}</code></h3></header><div class="grid" style="padding: 1rem; gap: 1rem; border-bottom: 1px solid var(--pico-muted-border-color);">{col_0}{col_1}{col_2}</div><div class="overflow-auto" style="padding: 1rem;"><table class="striped"><thead><tr><th style="width: 25%; border-right: 1px solid var(--pico-muted-border-color);">{UI["REQ_FIELDS"]}</th><th style="width: 25%;">{UI["S0_ROOT"]}</th><th style="width: 25%;">{UI["S1_MISC"]}</th><th style="width: 25%;">{UI["S2_FILT"]}</th></tr></thead><tbody>{table_rows}</tbody></table></div></article>'

    html_content = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{UI["DASHBOARD_TITLE"]}</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
    <style>
        body {{ padding: 20px; font-size: 1.05rem; }}
        progress {{ --pico-progress-color: #3b82f6; height: 8px; }}
        table {{ font-size: 0.90rem; }}
        th, td {{ vertical-align: top; padding: 12px; }}
        .badge-tc-na {{ display: inline-block; margin: 2px; padding: 4px 8px; border-radius: 4px; font-size: 0.8rem; font-weight: bold; font-family: monospace; background-color: var(--pico-muted-border-color); color: var(--pico-muted-color); border: 1px solid var(--pico-muted-border-color); white-space: nowrap; }}
    </style>
</head>
<body class="container-fluid">
    <hgroup style="margin-bottom: 2rem;">
        <h1>{UI["DASHBOARD_TITLE"]}</h1>
        <p>{UI["RUN"]}: <code>{run_name}</code> - {UI["DASHBOARD_SUB"]}</p>
    </hgroup>
    
    <nav style="margin-bottom: 2rem; background: var(--pico-form-element-disabled-background-color); padding: 1rem; border-radius: var(--pico-border-radius); border: 1px solid var(--pico-muted-border-color);">
        <strong style="color: var(--pico-primary);">{UI["NAV_TOC"]}</strong>
        <ul style="display: flex; flex-wrap: wrap; gap: 10px; list-style: none; padding: 0; margin-top: 10px;">
            {toc_links}
        </ul>
    </nav>
    
    {html_articles}
</body>
</html>
"""
    try:
        with open(output_path, 'w', encoding='utf-8') as f: f.write(html_content)
        print(f"✅ Generated Comparison Dashboard HTML at: {output_path}")
    except IOError as e: print(f"❌ Error writing Comparison Dashboard HTML output: {e}")

def run_semantic_matrix_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> None:
    """Entry point for automated execution via orchestrator"""
    audit_dir = base_dir / "data" / "audit" / run_name
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    toi_h3_totals = get_toi_h3_totals(base_dir)
    ini_filters = get_ini_filters(base_dir, run_name)
    
    txt_path = generate_txt_audit(run_name, base_dir, conn)
    print(f"✅ TXT Audit successfully generated at: {txt_path}")
    schemas_data = audit_parquet_files(run_name, base_dir, conn, toi_h3_totals)
    
    if not schemas_data: 
        print("⚠️ Warning: No valid Step 0/1/2 schemas extracted for the HTML Matrix.")
    else:
        for target_step in ['step_0', 'step_1', 'step_2']:
            generate_step_html(target_step, schemas_data, str(audit_dir / f"semantic_audit_{target_step}_{run_name}.html"), run_name)
        generate_compare_html(schemas_data, str(audit_dir / f"semantic_audit_compare_{run_name}.html"), run_name, ini_filters)

def main():
    if len(sys.argv) < 2:
        print("❌ Error: Missing run_name parameter.")
        sys.exit(1)
        
    run_name = sys.argv[1]
    project_root = Path(__file__).resolve().parent.parent
    
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    
    try:
        run_semantic_matrix_audit(run_name, project_root, conn)
    finally: 
        conn.close()

if __name__ == "__main__":
    main()