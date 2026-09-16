#!/usr/bin/env python3
"""
Tool: Parquet Run Auditor (Pure Python via Pandas)
Path: tools/audit_run.py
Description: Orchestrates DuckDB native Python engine to extract a SUMMARIZE report 
             and 2 random rows for every .parquet file in a given run directory.
             Leverages Pandas for infinite column width rendering in the text report.
"""

import sys
from pathlib import Path
import duckdb
import pandas as pd

# [TOOL-AUDIT-01] Force Pandas to display all columns and prevent line wrapping
pd.set_option('display.max_columns', None)
pd.set_option('display.width', 10000)
pd.set_option('display.max_colwidth', 150)

def audit_run(run_name: str):
    project_root = Path(__file__).resolve().parent.parent
    run_dir = project_root / "data" / "runs" / run_name
    output_file = project_root / f"audit_{run_name}.txt"

    if not run_dir.exists():
        print(f"❌ Error: Target directory does not exist -> {run_dir}")
        sys.exit(1)

    parquet_files = sorted(run_dir.rglob("*.parquet"))
    
    if not parquet_files:
        print(f"⚠️ No .parquet files found in {run_dir}")
        sys.exit(1)

    print(f"🔍 Found {len(parquet_files)} Parquet files. Starting DuckDB & Pandas audit...")
    
    # Initialize DuckDB natively
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL AUDIT REPORT ===\n")
        f.write(f"RUN: {run_name}\n")
        f.write(f"FILES: {len(parquet_files)}\n\n")

        for filepath in parquet_files:
            relative_path = filepath.relative_to(project_root)
            print(f"  -> Processing: {filepath.name}")
            
            f.write("=" * 100 + "\n")
            f.write(f"📁 FILE: {relative_path}\n")
            f.write("=" * 100 + "\n\n")

            try:
                # 1. Execute and append the schema summary using Pandas to bypass truncation
                f.write("--- 📊 SUMMARIZE (Schema & Stats) ---\n")
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath}');").df()
                f.write(summary_df.to_string(index=False) + "\n\n")

                # 2. Execute and append the random sample using Pandas
                f.write("--- 🎲 DATA PREVIEW (10 Random Rows) ---\n")
                sample_df = conn.sql(f"SELECT * FROM read_parquet('{filepath}') USING SAMPLE 10 ROWS;").df()
                f.write(sample_df.to_string(index=False) + "\n\n\n")
                
            except Exception as e:
                f.write(f"❌ Error reading file {filepath.name}:\n{str(e)}\n\n\n")

    print(f"\n✅ Audit complete! Report successfully saved to: {output_file.relative_to(project_root)}")

if __name__ == "__main__":
    target_run = "ISO_20260916T215413"
    if len(sys.argv) > 1:
        target_run = sys.argv[1]
    audit_run(target_run)