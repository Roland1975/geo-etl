#!/usr/bin/env python3
# FILE: tools/dictionary_matrix_parquet.py
# VERSION ID: KYXWV

"""
Tool: Full GeoParquet Auditor & Semantic Matrix Generator
Path: tools/dictionary_matrix_parquet.py
Description: Natively queries Overture GeoParquet files using DuckDB to generate:
             1. A full TXT audit report (SUMMARIZE & DATA PREVIEW)
             2. An HTML documentation page containing Semantic Matrices.
             
Algorithm steps:
    [STEP 1] Setup & Initialization: Initialize DuckDB, load the spatial extension, and prepare output directories.
    [STEP 2] File Scanning: Scan the run directory to identify all GeoParquet files across step_0, step_1, and step_2.
    [STEP 3] TXT Audit Generation: Generate a lightweight text report featuring DuckDB SUMMARIZE stats and a 2-row data preview.
    [STEP 4] Deep Semantic Parsing: Iterate through each Parquet file to:
        - [4.1] Extract Root Columns (excluding 'misc').
        - [4.2] Dynamically parse the nested `misc` STRUCT to discover 100% of contextual attributes.
        - [4.3] Calculate exact presence (%) and unique cardinality for all discovered fields.
        - [4.4] Extract comprehensive frequency distributions and confidence quintiles.
        - [4.5] Compute Spatial Area (km² or deg²) and H3 Array Length statistics specifically for Polygons.
    [STEP 5] HTML Generation: Assemble the structured HTML report grouping the stats into 5 distinct visual addendums.
    [STEP 6] Export: Save the final TXT and HTML assets to the dedicated data/audit/<run_name>/ folder.

Usage:
    docker exec -it geo-etl python tools/dictionary_matrix_parquet.py <run_name>
"""

import sys
import os
import re
import duckdb
import pandas as pd
from pathlib import Path

# Pandas configuration tailored for readable, lightweight text output
pd.set_option('display.max_columns', None)
pd.set_option('display.width', 2000)

def generate_txt_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> Path:
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = base_dir / "data" / "audit" / run_name
    output_file = audit_dir / f"{run_name}.txt"

    # [STEP 2] File Scanning (For TXT)
    parquet_files = sorted(run_dir.rglob("*.parquet"))
    
    if not parquet_files:
        print(f"⚠️ No .parquet files found in {run_dir} for TXT audit.")
        return output_file

    print(f"📄 Starting Ultra-Light TXT Audit ({len(parquet_files)} files)...")
    
    HEAVY_COLS_TO_DROP = ['geometry', 'orig_wgs84', 'geom_3812', 'clipped_geom', 'isochrone_geom']
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL AUDIT REPORT ===\n")
        f.write(f"RUN: {run_name}\n")
        f.write(f"FILES: {len(parquet_files)}\n\n")

        for filepath in parquet_files:
            relative_path = filepath.relative_to(base_dir)
            print(f"     [TXT] Summarizing: {filepath.name}")
            
            f.write("=" * 100 + "\n")
            f.write(f"📁 FILE: {relative_path}\n")
            f.write("=" * 100 + "\n\n")

            try:
                # [STEP 3] TXT Audit Generation: SUMMARIZE
                f.write("--- 📊 SCHEMA & NULL STATS ---\n")
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath}');").df()
                
                columns_to_keep = ['column_name', 'column_type', 'null_percentage']
                summary_df = summary_df[[c for c in columns_to_keep if c in summary_df.columns]]
                f.write(summary_df.to_string(index=False) + "\n\n")

                # [STEP 3] TXT Audit Generation: DATA PREVIEW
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

def get_field_presence(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> float:
    """Returns the percentage of non-null presence (0.0 to 100.0) safely."""
    try:
        query = f"SELECT (COUNT({field_path}) * 100.0) / COUNT(*) FROM read_parquet('{file_path}')"
        pct = conn.execute(query).fetchone()[0]
        return float(pct) if pct is not None else 0.0
    except duckdb.BinderException:
        return None

def get_field_stats(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> tuple:
    """Returns (presence_percentage, unique_value_count) safely."""
    try:
        query = f"""
            SELECT 
                (COUNT({field_path}) * 100.0) / COUNT(*), 
                COUNT(DISTINCT CAST({field_path} AS VARCHAR)) 
            FROM read_parquet('{file_path}')
        """
        res = conn.execute(query).fetchone()
        pct = float(res[0]) if res[0] is not None else 0.0
        uniq = int(res[1]) if res[1] is not None else 0
        return pct, uniq
    except duckdb.BinderException:
        return None, None

def get_field_distribution(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> list:
    """Extracts ALL unique values for a column and their relative occurrence %."""
    try:
        query = f"""
            SELECT CAST({field_path} AS VARCHAR) as val, 
                   (COUNT(*) * 100.0) / (SELECT COUNT(*) FROM read_parquet('{file_path}')) as pct
            FROM read_parquet('{file_path}')
            WHERE {field_path} IS NOT NULL
            GROUP BY val
            ORDER BY pct DESC
        """
        rows = conn.execute(query).fetchall()
        return [(str(r[0]), float(r[1])) for r in rows]
    except duckdb.BinderException:
        return []

def get_confidence_distribution(conn: duckdb.DuckDBPyConnection, file_path: str, field_path: str) -> list:
    """Extracts confidence distributions using strict quintile bins."""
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

def get_spatial_and_h3_stats(conn: duckdb.DuckDBPyConnection, file_path: str, root_cols: list, step: str) -> dict:
    """
    Computes spatial Area (km2) and H3 array length statistics specifically for POLYGON entities.
    Returns min, max, stddev, and the 4 quantiles bounding the 5 quintiles (20%, 40%, 60%, 80%).
    """
    stats = {"area": None, "h3": {}, "area_unit": "km²"}
    
    try:
        geom_col = 'geometry'
        if 'geom_3812' in root_cols:
            geom_col = 'geom_3812'

        geom_expr = geom_col
        try:
            conn.execute(f"SELECT ST_GeometryType({geom_col}) FROM read_parquet('{file_path}') LIMIT 1")
        except duckdb.Error:
            geom_expr = f"ST_GeomFromWKB({geom_col})"
            
        poly_check_q = f"SELECT COUNT(*) FROM read_parquet('{file_path}') WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')"
        poly_count = conn.execute(poly_check_q).fetchone()[0]
        
        if poly_count > 0:
            area_q = ""
            if step == 'step_0':
                area_q = f"""
                    SELECT 
                        MIN(ST_Area({geom_expr}::GEOGRAPHY)) / 1000000.0,
                        MAX(ST_Area({geom_expr}::GEOGRAPHY)) / 1000000.0,
                        STDDEV(ST_Area({geom_expr}::GEOGRAPHY)) / 1000000.0,
                        APPROX_QUANTILE(ST_Area({geom_expr}::GEOGRAPHY), 0.2) / 1000000.0,
                        APPROX_QUANTILE(ST_Area({geom_expr}::GEOGRAPHY), 0.4) / 1000000.0,
                        APPROX_QUANTILE(ST_Area({geom_expr}::GEOGRAPHY), 0.6) / 1000000.0,
                        APPROX_QUANTILE(ST_Area({geom_expr}::GEOGRAPHY), 0.8) / 1000000.0
                    FROM read_parquet('{file_path}')
                    WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')
                """
                stats["area_unit"] = "km² (geography)"
            else:
                area_q = f"""
                    SELECT 
                        MIN(ST_Area({geom_expr})) / 1000000.0,
                        MAX(ST_Area({geom_expr})) / 1000000.0,
                        STDDEV(ST_Area({geom_expr})) / 1000000.0,
                        APPROX_QUANTILE(ST_Area({geom_expr}), 0.2) / 1000000.0,
                        APPROX_QUANTILE(ST_Area({geom_expr}), 0.4) / 1000000.0,
                        APPROX_QUANTILE(ST_Area({geom_expr}), 0.6) / 1000000.0,
                        APPROX_QUANTILE(ST_Area({geom_expr}), 0.8) / 1000000.0
                    FROM read_parquet('{file_path}')
                    WHERE ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')
                """
                
            try:
                res = conn.execute(area_q).fetchone()
                if res and res[0] is not None:
                    stats["area"] = {
                        "min": res[0], "max": res[1], "stddev": res[2] or 0.0,
                        "q20": res[3], "q40": res[4], "q60": res[5], "q80": res[6]
                    }
            except duckdb.Error:
                pass
                
            h3_cols = [c for c in root_cols if c.startswith("h3_res")]
            for h3_col in h3_cols:
                h3_q = f"""
                    SELECT 
                        MIN(length({h3_col})),
                        MAX(length({h3_col})),
                        STDDEV(length({h3_col})),
                        APPROX_QUANTILE(length({h3_col}), 0.2),
                        APPROX_QUANTILE(length({h3_col}), 0.4),
                        APPROX_QUANTILE(length({h3_col}), 0.6),
                        APPROX_QUANTILE(length({h3_col}), 0.8)
                    FROM read_parquet('{file_path}')
                    WHERE {h3_col} IS NOT NULL AND ST_GeometryType({geom_expr}) IN ('POLYGON', 'MULTIPOLYGON')
                """
                try:
                    res_h3 = conn.execute(h3_q).fetchone()
                    if res_h3 and res_h3[0] is not None:
                        stats["h3"][h3_col] = {
                            "min": res_h3[0], "max": res_h3[1], "stddev": res_h3[2] or 0.0,
                            "q20": res_h3[3], "q40": res_h3[4], "q60": res_h3[5], "q80": res_h3[6]
                        }
                except duckdb.Error:
                    pass
                    
    except duckdb.BinderException:
        pass
        
    return stats

def audit_parquet_files(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> dict:
    run_dir = base_dir / "data" / "runs" / run_name
    results = {}
    file_pattern = re.compile(r'([a-z]+)_([a-z_]+?)_[a-zA-Z0-9_]+.*')

    # [STEP 2] File Scanning (For HTML)
    parquet_files = []
    for step in ['step_0', 'step_1', 'step_2']:
        step_dir = run_dir / step
        if step_dir.exists():
            for f in step_dir.iterdir():
                if f.is_file() and not f.name.startswith('.') and 'isochrones' not in f.name and 'clipped' not in f.name:
                     parquet_files.append((step, f))

    print(f"\n📊 Starting Native DuckDB Semantic Audit for HTML Matrices...")

    # [STEP 4] Deep Semantic Parsing
    for step, file_path in parquet_files:
        file_name = file_path.name
        match = file_pattern.search(file_name)
        
        if not match:
             try:
                 theme = conn.execute(f"SELECT theme FROM read_parquet('{file_path}') LIMIT 1").fetchone()[0]
                 feature_type = conn.execute(f"SELECT type FROM read_parquet('{file_path}') LIMIT 1").fetchone()[0]
             except Exception:
                 continue
        else:
             theme = match.group(1)
             feature_type = match.group(2)
            
        schema_key = f"{step}_{theme}_{feature_type}"

        print(f"     [HTML] Profiling Matrix & Distributions: {step.upper()} | {theme}_{feature_type}...")
        
        str_path = str(file_path).replace('\\', '/')
        
        # [STEP 4.1] Fetch Root Columns
        root_cols_query = f"SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}'))"
        try:
             root_cols_res = conn.execute(root_cols_query).fetchall()
             root_cols = [r[0] for r in root_cols_res if r[0] != 'misc']
        except duckdb.Error:
             continue
        
        root_stats = {}
        for col in root_cols:
            pct, uniq = get_field_stats(conn, str_path, f'"{col}"')
            if pct is not None:
                root_stats[col] = {'pct': pct, 'unique': uniq}

        # [STEP 4.2] Fetch Dynamic Misc Schema
        misc_type_query = f"SELECT column_type FROM (DESCRIBE SELECT * FROM read_parquet('{str_path}')) WHERE column_name = 'misc'"
        try:
            misc_type_res = conn.execute(misc_type_query).fetchone()
            if misc_type_res:
                struct_str = misc_type_res[0]
                all_misc_keys = get_top_level_struct_keys(struct_str)
            else:
                all_misc_keys = []
        except duckdb.BinderException:
            all_misc_keys = []
            
        semantic_reserved = {"class", "subclass", "subtype", "confidence", "sources", "categories"}
        dynamic_contextual_keys = [k for k in all_misc_keys if k not in semantic_reserved]
        
        id_pct = root_stats.get("id", {}).get('pct', 0.0)
        geo_pct = root_stats.get("geometry", {}).get('pct', 0.0)
        theme_pct = root_stats.get("theme", {}).get('pct', 0.0)
        type_pct = root_stats.get("type", {}).get('pct', 0.0)
        ver_pct = root_stats.get("version", {}).get('pct', 0.0)
        h3_pct = root_stats.get("h3_res8", {}).get('pct') 
        
        # [STEP 4.3] Semantic Fields Audit
        subtype_pct = get_field_presence(conn, str_path, 'misc."subtype"')
        class_pct = get_field_presence(conn, str_path, 'misc."class"')
        subclass_pct = get_field_presence(conn, str_path, 'misc."subclass"')
        conf_pct = get_field_presence(conn, str_path, 'misc."confidence"')
        src_conf_pct = get_field_presence(conn, str_path, 'misc.sources[1]."confidence"')
        cat_prim_pct = get_field_presence(conn, str_path, 'misc.categories."primary"')
        cat_alt_pct = get_field_presence(conn, str_path, 'misc.categories."alternate"')

        contextual_stats = {}
        for key in dynamic_contextual_keys:
            pct, uniq = get_field_stats(conn, str_path, f'misc."{key}"')
            if pct is not None:
                contextual_stats[key] = {'pct': pct, 'unique': uniq}

        misc_all_stats = {}
        for key in all_misc_keys:
            pct, uniq = get_field_stats(conn, str_path, f'misc."{key}"')
            if pct is not None:
                misc_all_stats[key] = {'pct': pct, 'unique': uniq}

        # [STEP 4.4] Distribution Audit (ALL values & Quintiles)
        dist_targets = {
            "theme": "theme",
            "type": "type",
            "subtype": 'misc."subtype"',
            "class": 'misc."class"',
            "subclass": 'misc."subclass"',
            "confidence": 'misc."confidence"',
            "sources_confidence": 'misc.sources[1]."confidence"',
            "cat_primary": 'misc.categories."primary"',
            "cat_alternate": 'misc.categories."alternate"'
        }
        distributions = {}
        for d_key, d_path in dist_targets.items():
            presence = get_field_presence(conn, str_path, d_path)
            if presence is not None and presence > 0:
                null_pct = 100.0 - presence
                if 'confidence' in d_key:
                    values = get_confidence_distribution(conn, str_path, d_path)
                else:
                    values = get_field_distribution(conn, str_path, d_path)
                distributions[d_key] = {"null_pct": null_pct, "values": values}
            else:
                distributions[d_key] = None

        # [STEP 4.5] Spatial Area & H3 Arrays Stats for Polygons
        spatial_stats = get_spatial_and_h3_stats(conn, str_path, root_cols, step)

        results[schema_key] = {
            "step": step,
            "theme": theme,
            "type": feature_type,
            "root_columns": root_stats,
            "common": {
                "id": id_pct, "geometry": geo_pct, "theme": theme_pct, 
                "type": type_pct, "version": ver_pct, "h3_resX": h3_pct
            },
            "semantic": {
                "subtype": subtype_pct,
                "class": class_pct,
                "subclass": subclass_pct,
                "confidence": conf_pct,
                "sources_confidence": src_conf_pct,
                "cat_primary": cat_prim_pct,
                "cat_alternate": cat_alt_pct
            },
            "contextual": contextual_stats,
            "misc_all": misc_all_stats,
            "distributions": distributions,
            "spatial": spatial_stats
        }

    return results

def format_cell(pct: float, cardinality: str) -> str:
    if pct is None: return '<span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">-</span>'
    pct_text = f"{int(pct)}% présent" if pct.is_integer() else f"{pct:.1f}% présent"
    return f'<div style="line-height: 1.3;"><span class="badge-tc">{cardinality}</span><br><span class="tc-desc" style="font-size: 0.8em; color: var(--pico-muted-color); display: inline-block; margin-top: 3px;">{pct_text}</span></div>'

def format_dist_cell(dist_data: dict) -> str:
    if not dist_data: return '<span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">-</span>'
    null_pct = dist_data["null_pct"]
    null_str = f"{int(null_pct)}%" if null_pct.is_integer() else f"{null_pct:.1f}%"
    
    html = f'<div style="font-size: 0.80rem; color: var(--pico-muted-color); border-bottom: 1px solid #334155; padding-bottom: 4px; margin-bottom: 6px;">Null: {null_str}</div>'
    html += '<div style="display: flex; flex-direction: column; gap: 4px; max-height: 300px; overflow-y: auto; padding-right: 4px;">'
    
    for val, pct in dist_data["values"]:
        display_val = val[:35] + '...' if len(val) > 35 else val
        if display_val == "": display_val = "<i>empty</i>"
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
    
    html += f'<div style="font-size: 0.8rem; color: var(--pico-color); margin-bottom: 6px;">'
    html += f'<span style="color: #fbbf24;">Min:</span> {fmt(stats["min"])} | '
    html += f'<span style="color: #fbbf24;">Max:</span> {fmt(stats["max"])} | '
    html += f'<span style="color: #fbbf24;">σ:</span> {fmt(stats["stddev"])}'
    html += f'</div>'
    
    html += f'<div style="display: flex; gap: 4px; flex-wrap: wrap;">'
    html += f'<span class="badge-tc" style="background-color: rgba(168, 85, 247, 0.15); color: #c084fc; border-color: rgba(168, 85, 247, 0.4); font-size: 0.75rem;">Q1 (20%): &le; {fmt(stats["q20"])}</span>'
    html += f'<span class="badge-tc" style="background-color: rgba(168, 85, 247, 0.15); color: #c084fc; border-color: rgba(168, 85, 247, 0.4); font-size: 0.75rem;">Q2 (40%): &le; {fmt(stats["q40"])}</span>'
    html += f'<span class="badge-tc" style="background-color: rgba(168, 85, 247, 0.15); color: #c084fc; border-color: rgba(168, 85, 247, 0.4); font-size: 0.75rem;">Q3 (60%): &le; {fmt(stats["q60"])}</span>'
    html += f'<span class="badge-tc" style="background-color: rgba(168, 85, 247, 0.15); color: #c084fc; border-color: rgba(168, 85, 247, 0.4); font-size: 0.75rem;">Q4 (80%): &le; {fmt(stats["q80"])}</span>'
    html += f'</div></div>'
    
    return html

def generate_html(schemas_data: dict, output_path: str, run_name: str) -> None:
    # [STEP 5] HTML Generation
    dict_rows, matrix_rows, contextual_rows, dist_rows, spatial_rows = "", "", "", "", ""

    sorted_schemas = sorted(schemas_data.items(), key=lambda item: (item[1]["step"], item[1]["theme"], item[1]["type"]))

    for schema, data in sorted_schemas:
        step_badge = f'<span class="badge-step" style="background-color: #64748b; font-size: 0.8rem; margin-right: 8px;">{data["step"].upper()}</span>'
        
        sem = data["semantic"]
        com = data["common"]
        ctx_filtered = data["contextual"]
        root_cols = data.get("root_columns", {})
        misc_all = data.get("misc_all", {})
        dists = data.get("distributions", {})
        spat = data.get("spatial", {})
        
        # Dictionary Section
        semantic_badges = []
        if sem["class"] is not None: semantic_badges.append('<span class="badge-tc">class</span>')
        if sem["subclass"] is not None: semantic_badges.append('<span class="badge-tc">subclass</span>')
        if sem["subtype"] is not None: semantic_badges.append('<span class="badge-tc">subtype</span>')
        if sem["cat_primary"] is not None: semantic_badges.append('<span class="badge-tc">categories.primary</span>')
        if sem["cat_alternate"] is not None: semantic_badges.append('<span class="badge-tc">categories.alternate</span>')
        sem_html = f'<div class="io-block">{" ".join(semantic_badges)}</div>' if semantic_badges else '<div class="io-block"><span class="badge-tc-na">N/A</span> No semantic hierarchy available.</div>'
        ctx_list = list(ctx_filtered.keys())
        ctx_html = f'<div class="schema-code">Contextual (misc): {", ".join(ctx_list)}.</div>' if ctx_list else ''
        quality_html = '<span class="badge-tc-na">N/A</span>'
        if sem["confidence"] is not None and sem["sources_confidence"] is not None: quality_html = '<code>confidence</code> (Root of <code>misc</code>)<br><code>sources[].confidence</code>'
        elif sem["confidence"] is not None: quality_html = '<code>confidence</code> (Root of <code>misc</code>)'
        elif sem["sources_confidence"] is not None: quality_html = '<code>sources[].confidence</code>'
        
        h3_badge = '<span class="badge-tc">h3_resX</span>' if com["h3_resX"] is not None else '<span class="badge-tc-na" style="text-decoration: line-through;">h3_resX</span>'
        common_fields_html = f'<div class="io-block"><span class="badge-tc">id</span> <span class="badge-tc">geometry</span> <span class="badge-tc">theme</span> <span class="badge-tc">type</span> <span class="badge-tc">version</span> {h3_badge}</div>'

        dict_rows += f"<tr><td style='vertical-align: middle;'>{step_badge}<span class='badge-step badge-step-schema'>{data['theme']}</span><br><code>{data['type']}</code></td><td style='vertical-align: middle;'>{common_fields_html}</td><td style='vertical-align: middle;'>{sem_html}{ctx_html}</td><td style='vertical-align: middle;'>{quality_html}</td></tr>"

        # Matrix Section
        matrix_rows += f"""<tr>
            <td style="text-align: left; vertical-align: middle;">{step_badge}<span class="badge-step badge-step-schema">{data['theme']}</span></td>
            <td style="text-align: left; vertical-align: middle;"><code>{data['type']}</code></td>
            <td style="vertical-align: middle;">{format_cell(com["id"], '1-1')}</td>
            <td style="vertical-align: middle;">{format_cell(com["geometry"], '1-1')}</td>
            <td style="vertical-align: middle;">{format_cell(com["theme"], '1-1')}</td>
            <td style="vertical-align: middle;">{format_cell(com["type"], '1-1')}</td>
            <td style="vertical-align: middle;">{format_cell(com["version"], '1-1')}</td>
            <td style="vertical-align: middle; border-right: 2px solid var(--pico-muted-border-color);">{format_cell(com["h3_resX"], '0-n')}</td>
            <td style="vertical-align: middle;">{format_cell(sem["subtype"], '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem["class"], '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem["subclass"], '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem["confidence"], '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem["sources_confidence"], '0-n')}</td>
            <td style="vertical-align: middle;">{format_cell(sem["cat_primary"], '0-1')}</td>
            <td style="vertical-align: middle;">{format_cell(sem["cat_alternate"], '0-n')}</td>
        </tr>"""

        # Contextual Section
        root_badges = []
        for field, stats in sorted(root_cols.items()):
            pct = stats['pct']
            pct_str = f"{int(pct)}%" if pct.is_integer() else f"{pct:.1f}%"
            root_badges.append(f'<span class="badge-tc" style="background-color: rgba(245, 158, 11, 0.15); color: #fbbf24; border-color: rgba(245, 158, 11, 0.4);">{field} <span style="opacity:0.7; margin-left:4px;">({pct_str} | {stats["unique"]} uniq)</span></span>')

        misc_badges = []
        for field, stats in sorted(misc_all.items()):
            pct = stats['pct']
            pct_str = f"{int(pct)}%" if pct.is_integer() else f"{pct:.1f}%"
            misc_badges.append(f'<span class="badge-tc" style="background-color: rgba(59, 130, 246, 0.15); color: #60a5fa; border-color: rgba(59, 130, 246, 0.4);">misc.{field} <span style="opacity:0.7; margin-left:4px;">({pct_str} | {stats["unique"]} uniq)</span></span>')
        
        ctx_badges_html = '<div style="display: flex; flex-wrap: wrap; gap: 8px;">' + "".join(root_badges) + "".join(misc_badges) + '</div>' if (root_badges or misc_badges) else '<span class="badge-tc-na">No attributes found</span>'
        contextual_rows += f"<tr><td style='vertical-align: middle;'>{step_badge}<span class='badge-step badge-step-schema'>{data['theme']}</span></td><td style='vertical-align: middle;'><code>{data['type']}</code></td><td style='vertical-align: middle;'>{ctx_badges_html}</td></tr>"

        # Distributions Section
        dist_rows += f"""<tr>
            <td style="text-align: left; vertical-align: top;">{step_badge}<span class="badge-step badge-step-schema">{data['theme']}</span></td>
            <td style="text-align: left; vertical-align: top;"><code>{data['type']}</code></td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("theme"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("type"))}</td>
            <td style="vertical-align: top; border-left: 2px solid var(--pico-muted-border-color);">{format_dist_cell(dists.get("subtype"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("class"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("subclass"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("confidence"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("sources_confidence"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("cat_primary"))}</td>
            <td style="vertical-align: top;">{format_dist_cell(dists.get("cat_alternate"))}</td>
        </tr>"""

        # Spatial Section
        if spat and spat.get("area"):
            area_html = format_spatial_block(f"ST_Area ({spat.get('area_unit', 'km²')})", spat["area"], "float")
            
            h3_html = ""
            if spat.get("h3"):
                for h3_col, h3_stats in sorted(spat.get("h3", {}).items()):
                    h3_html += format_spatial_block(f"Array Length: {h3_col}", h3_stats, "int")
            else:
                h3_html = '<span class="badge-tc-na" style="color: #64748b; background: transparent; border-color: #334155;">No H3 Data</span>'
                
            spatial_rows += f"""
                <tr>
                    <td style="vertical-align: top;">{step_badge}<span class="badge-step badge-step-schema">{data['theme']}</span></td>
                    <td style="vertical-align: top;"><code>{data['type']}</code></td>
                    <td style="vertical-align: top; border-right: 2px solid var(--pico-muted-border-color);">{area_html}</td>
                    <td style="vertical-align: top;">{h3_html}</td>
                </tr>"""

    html_content = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>GEO ETL - Native Semantic Audit ({run_name})</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
    <style>
        :root {{ --pico-font-size: 1.05rem; }}
        body {{ padding: 20px; font-size: var(--pico-font-size); }}
        .step-card {{ background-color: var(--pico-form-element-disabled-background-color); border: 1px solid var(--pico-form-element-border-color); border-radius: var(--pico-border-radius); padding: 1.5rem 2rem; margin-bottom: 2rem; box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1); }}
        .step-title {{ color: var(--pico-primary); border-bottom: 2px solid var(--pico-primary-background); padding-bottom: 0.5rem; margin-bottom: 1.5rem; font-size: 1.5rem; }}
        ul.level-1 {{ list-style-type: none; padding-left: 0; }}
        ul.level-1 > li {{ margin-bottom: 1.5rem; font-weight: 600; color: var(--pico-h1-color); }}
        ul.level-2 {{ list-style-type: none; padding-left: 1.2rem; margin-top: 0.5rem; border-left: 2px solid var(--pico-muted-border-color); }}
        ul.level-2 > li {{ margin-bottom: 0.5rem; font-weight: normal; color: var(--pico-color); font-size: 0.95em; }}
        .num-badge {{ background-color: var(--pico-primary-background); color: var(--pico-primary-inverse); padding: 0.1rem 0.5rem; border-radius: 4px; font-family: monospace; font-size: 0.9em; margin-right: 0.5rem; }}
        .sub-badge {{ color: var(--pico-muted-color); font-family: monospace; font-size: 0.9em; margin-right: 0.5rem; }}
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
        <h1>Native GeoParquet Audit</h1>
        <p>Run: <code>{run_name}</code></p>
    </hgroup>

    <!-- 1. DICTIONARY SECTION -->
    <section class="step-card" id="semantic-dictionary">
        <h2 class="step-title">Step 1 Addendum: Semantic Schema Dictionary</h2>
        <ul class="level-1">
            <li><span class="num-badge">1.</span> Semantic Attributes Mapping.
                <ul class="level-2">
                    <li><span class="sub-badge">1.1</span> Dynamically maps common and semantic attributes extracted natively from DuckDB Parquet inspection.</li>
                </ul>
            </li>
        </ul>
        <div class="overflow-auto"><table class="striped"><thead><tr><th style="width: 15%;">Theme / Type</th><th style="width: 25%;">Common Fields</th><th style="width: 35%;">Semantic Attributes (<code>misc</code>)</th><th style="width: 25%;">Quality (Confidence Path)</th></tr></thead><tbody>{dict_rows}</tbody></table></div>
    </section>

    <!-- 2. MATRIX SECTION -->
    <section class="step-card" id="semantic-matrix">
        <h2 class="step-title">Step 2 Addendum: Semantic Schema Matrix</h2>
        <ul class="level-1">
            <li><span class="num-badge">1.</span> Exact Presence & Cardinality Matrix.
                <ul class="level-2">
                    <li><span class="sub-badge">1.1</span> Explicitly exposes Overture's structural heterogeneity and Cardinality bounds (<code>1-1</code>, <code>0-1</code>, <code>0-n</code>).</li>
                    <li><span class="sub-badge">1.2</span> <strong>% Présent</strong> is calculated using precise native SQL COUNT queries directly on the physical Parquet files.</li>
                </ul>
            </li>
        </ul>
        <div class="overflow-auto"><table class="striped" style="text-align: center;"><thead><tr><th style="text-align: left;">Theme</th><th style="text-align: left;">Type</th><th><code>id</code></th><th><code>geometry</code></th><th><code>theme</code></th><th><code>type</code></th><th><code>version</code></th><th style="border-right: 2px solid var(--pico-muted-border-color);"><code>h3_resX</code></th><th><code>subtype</code></th><th><code>class</code></th><th><code>subclass</code></th><th><code>confidence</code></th><th><code>sources[].confidence</code></th><th><code>categories.primary</code></th><th><code>categories.alternate</code></th></tr></thead><tbody>{matrix_rows}</tbody></table></div>
    </section>
    
    <!-- 3. CONTEXTUAL SECTION -->
    <section class="step-card" id="semantic-contextual">
        <h2 class="step-title">Step 3 Addendum: Comprehensive Attributes Presence</h2>
        <ul class="level-1">
            <li><span class="num-badge">1.</span> Native Contextual Fields Analysis.
                <ul class="level-2">
                    <li><span class="sub-badge">1.1</span> Evaluates exact SQL presence (<strong>% Présent</strong>) and the total number of <strong>Unique Values</strong> for 100% of attributes.</li>
                    <li><span class="sub-badge">1.2</span> <span class="badge-tc" style="background-color: rgba(245, 158, 11, 0.15); color: #fbbf24; border-color: rgba(245, 158, 11, 0.4);">Root Fields</span> represent top-level Parquet columns.</li>
                    <li><span class="sub-badge">1.3</span> <span class="badge-tc" style="background-color: rgba(59, 130, 246, 0.15); color: #60a5fa; border-color: rgba(59, 130, 246, 0.4);">misc.* Fields</span> represent dynamically discovered contextual keys inside the <code>misc</code> STRUCT.</li>
                </ul>
            </li>
        </ul>
        <div class="overflow-auto"><table class="striped" style="text-align: left;"><thead><tr><th style="width: 15%;">Theme</th><th style="width: 15%;">Type</th><th style="width: 70%;">Attributes Mapping & Presence Matrix</th></tr></thead><tbody>{contextual_rows}</tbody></table></div>
    </section>

    <!-- 4. DISTRIBUTIONS SECTION -->
    <section class="step-card" id="semantic-distributions">
        <h2 class="step-title">Step 4 Addendum: Value Distributions (Comprehensive)</h2>
        <ul class="level-1">
            <li><span class="num-badge">1.</span> Semantic Diversity Profiling.
                <ul class="level-2">
                    <li><span class="sub-badge">1.1</span> Displays <strong>all unique values</strong> discovered for core semantic properties across the GeoParquet files.</li>
                    <li><span class="sub-badge">1.2</span> Confidence fields are grouped into strict quintile bins (e.g. 81-100%, 61-80%).</li>
                    <li><span class="sub-badge">1.3</span> Frequencies are calculated relative to the <strong>total number of rows</strong> in the dataset.</li>
                </ul>
            </li>
        </ul>
        <div class="overflow-auto"><table class="striped" style="text-align: center;"><thead><tr><th style="text-align: left;">Theme</th><th style="text-align: left;">Type</th><th><code>theme</code></th><th><code>type</code></th><th style="border-left: 2px solid var(--pico-muted-border-color);"><code>subtype</code></th><th><code>class</code></th><th><code>subclass</code></th><th><code>confidence</code></th><th><code>sources[].confidence</code></th><th><code>categories.primary</code></th><th><code>categories.alternate</code></th></tr></thead><tbody>{dist_rows}</tbody></table></div>
    </section>

    <!-- 5. SPATIAL & H3 ARRAYS SECTION -->
    <section class="step-card" id="spatial-profiling">
        <h2 class="step-title">Step 5 Addendum: Geometric & H3 Array Statistics (Polygons)</h2>
        <ul class="level-1">
            <li><span class="num-badge">1.</span> Native Area & Indexing Analytics.
                <ul class="level-2">
                    <li><span class="sub-badge">1.1</span> Calculates precise geometric metrics (in square kilometers or square degrees) strictly for <code>POLYGON</code> and <code>MULTIPOLYGON</code> entities.</li>
                    <li><span class="sub-badge">1.2</span> Evaluates array lengths for corresponding H3 indexing mapping (e.g., number of cells required to cover the polygon).</li>
                    <li><span class="sub-badge">1.3</span> Outputs Min, Max, Standard Deviation (σ), and Quantiles (Q1 to Q4).</li>
                </ul>
            </li>
        </ul>
        <div class="overflow-auto">
            <table class="striped" style="text-align: left;">
                <thead>
                    <tr>
                        <th style="width: 15%;">Theme</th>
                        <th style="width: 15%;">Type</th>
                        <th style="width: 35%; border-right: 2px solid var(--pico-muted-border-color);">Geometry Area</th>
                        <th style="width: 35%;">H3 Index Arrays</th>
                    </tr>
                </thead>
                <tbody>{spatial_rows}
                </tbody>
            </table>
        </div>
    </section>
</body>
</html>
"""

    try:
        # [STEP 6] Export output to File
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(html_content)
        print(f"\n✅ Successfully generated HTML Audit ({len(schemas_data)} schemas analyzed) at: {output_path}")
    except IOError as e:
        print(f"❌ Error writing HTML output: {e}")

def main():
    if len(sys.argv) < 2:
        print("❌ Error: Missing run_name parameter.")
        print("Usage: python tools/dictionary_matrix_parquet.py <run_name>")
        print("Example: docker exec -it geo-etl python tools/dictionary_matrix_parquet.py ISO_20260917T224647")
        sys.exit(1)
        
    run_name = sys.argv[1]
    
    project_root = Path(__file__).resolve().parent.parent
    audit_dir = project_root / "data" / "audit" / run_name
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    # [STEP 1] Setup & Initialization: DuckDB in-memory with Spatial
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    
    try:
        txt_path = generate_txt_audit(run_name, project_root, conn)
        print(f"✅ TXT Audit successfully generated at: {txt_path}")
        
        schemas_data = audit_parquet_files(run_name, project_root, conn)
        
        if not schemas_data:
            print("⚠️ Warning: No valid Step 0/1/2 schemas extracted for the HTML Matrix.")
        else:
            output_html_path = audit_dir / f"semantic_audit_{run_name}.html"
            generate_html(schemas_data, str(output_html_path), run_name)
            
    finally:
        conn.close()

if __name__ == "__main__":
    main()
