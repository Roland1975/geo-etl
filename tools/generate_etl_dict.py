
"""
GEO ETL - Internal Engineered Schema Documentation Generator
==========================================================

Objectives:
-----------
[GLOBAL-DOC-1] Generates the Data Dictionary for the internal tables produced by 
the ETL pipeline (Steps 1 to 4). It strictly decouples Overture's raw schema 
from the engineered spatial tables (Master, Clipped, Isochrones).
[GLOBAL-ARC-10] Aligns documentation strictly with the physical reality of the 
GeoParquet exports (including the 'misc' STRUCT, spatial properties, and H3 arrays).

Usage:
------
$ docker exec -it geo-etl python tools/generate_etl_dict.py
"""

import os

def _write_custom_doc(out_md: str, out_html: str, doc_title: str, props_dict: dict) -> None:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Generates the specific Markdown and HTML layouts for engineered schemas.
    2. Writes files to disk.
    """
    # Markdown Assembly
    md_content = f"# Data Dictionary: {doc_title}\n\n"
    md_content += "**Legend:**\n"
    md_content += "* **Key Presence**: `Mandatory` (Key always in JSON) vs `Optional` (Key might be absent).\n"
    md_content += "* **Cardinality**: `[0..1]` (Value can be null/empty), `[1..1]` (Value strictly required), `[0..N]`, `[1..N]`.\n\n"
    md_content += "## Technical & Analytical Attributes\n\n"
    
    html_rows = ""
    for key, val in props_dict.items():
        desc = val.get('description', '')
        type_val = val.get('type', '')
        is_req = val.get('req', False)
        cardinality = val.get('cardinality', "[1..1]" if is_req else "[0..1]")
        presence = "Mandatory" if is_req else "Optional"
        
        md_content += f"* **`{key}`** : {desc}<br>*(Type: `{type_val}`, Presence: `{presence}`, Cardinality: `{cardinality}`)*\n"
        
        presence_html = f"<strong>{presence}</strong>" if is_req else f"<span class='secondary'>{presence}</span>"
        html_rows += f"<tr><td><code>{key}</code></td><td>{desc}</td><td><code>{type_val}</code></td><td>{presence_html}</td><td><code>{cardinality}</code></td><td><em>-</em></td></tr>\n"
        
    with open(out_md, 'w', encoding='utf-8') as f:
        f.write(md_content)

    # HTML Assembly
    html_complete = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Doc {doc_title}</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
    <style>
        body {{ padding-top: 2rem; padding-bottom: 3rem; }}
        .legend-card {{ padding: 1rem; margin-bottom: 2rem; background-color: var(--pico-form-element-disabled-background-color); border-radius: var(--pico-border-radius); border: 1px solid var(--pico-form-element-border-color); }}
        .tech-table th {{ color: var(--pico-primary-hover); }}
        .tech-table tbody tr {{ background-color: var(--pico-form-element-disabled-background-color); }}
        .secondary {{ color: var(--pico-muted-color); font-weight: normal; }}
        code {{ font-size: 0.85em; }}
        h2 {{ margin-top: 2.5rem; }}
    </style>
</head>
<body class="container">
    <hgroup>
        <h1>Data Dictionary</h1>
        <p>{doc_title}</p>
    </hgroup>
    <div class="legend-card">
        <strong>Legend:</strong><br>
        • <strong>Key Presence</strong>: <code>Mandatory</code> (The key is always present) vs <code>Optional</code> (The key may be absent).<br>
        • <strong>Value Cardinality</strong>: <code>[0..1]</code> (Can be null), <code>[1..1]</code> (Strictly required), <code>[0..N]</code> (Optional array), <code>[1..N]</code> (Required array).
    </div>
    <h2>Technical & Analytical Attributes</h2>
    <div class="overflow-auto">
        <table class="tech-table striped">
            <thead>
                <tr><th>Property</th><th>Description</th><th>Type</th><th>Key Presence</th><th>Value Cardinality</th><th>Possible Values</th></tr>
            </thead>
            <tbody>
                {html_rows}
            </tbody>
        </table>
    </div>
</body>
</html>"""

    with open(out_html, 'w', encoding='utf-8') as f:
        f.write(html_complete)


def main():
    """
    [GLOBAL-DOC-1] Generates the Data Dictionary for the engineered ETL tables.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Define static data contracts reflecting core/engine.py dynamics.
    2. Establish output directories under data/in/schema_documentation/etl_schemas.
    3. Generate the Master Table documentation (Steps 1 & 2).
    4. Generate the Clipped Table documentation (Step 3).
    5. Generate the Isochrones Table documentation (Step 4).
    """
    base_out_dir = os.path.join('data', 'in', 'schema_documentation', 'etl_schemas')
    out_dir_md = os.path.join(base_out_dir, 'md')
    out_dir_html = os.path.join(base_out_dir, 'html')
    
    os.makedirs(out_dir_md, exist_ok=True)
    os.makedirs(out_dir_html, exist_ok=True)
    
    print(f"Generating ETL Pipeline Schemas in {base_out_dir}...")

    # ---------------------------------------------------------
    # 1. Master Table Schema (Output of Step 1 & 2)
    # ---------------------------------------------------------
    master_title = "Engineered - Master Table (Steps 1 & 2)"
    master_props = {
        "id": {"description": "The unique Overture Maps feature identifier.", "type": "VARCHAR", "req": True},
        "geometry": {"description": "The natively parsed spatial geometry reprojected to EPSG:3812 (Lambert 2008).", "type": "GEOMETRY", "req": True},
        "theme": {"description": "The Overture thematic category (e.g., 'places', 'buildings').", "type": "VARCHAR", "req": True},
        "type": {"description": "The internal Overture feature type.", "type": "VARCHAR", "req": True},
        "version": {"description": "The data version iteration identifier.", "type": "INTEGER", "req": True},
        "misc": {"description": "DuckDB STRUCT enclosing all specific business metadata properties (e.g., class, subtype, names, brand). Accessed via dot notation.", "type": "STRUCT", "req": True},
        "h3_res8": {"description": "Array of H3 hexagonal indices at resolution 8.", "type": "BIGINT[]", "req": True, "cardinality": "[0..N]"},
        "h3_res9": {"description": "Array of H3 hexagonal indices at resolution 9.", "type": "BIGINT[]", "req": True, "cardinality": "[0..N]"},
        "h3_res10": {"description": "Array of H3 hexagonal indices at resolution 10.", "type": "BIGINT[]", "req": True, "cardinality": "[0..N]"},
        "h3_res11": {"description": "Array of H3 hexagonal indices at resolution 11.", "type": "BIGINT[]", "req": True, "cardinality": "[0..N]"},
        "h3_res12": {"description": "Array of H3 hexagonal indices at resolution 12.", "type": "BIGINT[]", "req": True, "cardinality": "[0..N]"}
    }
    _write_custom_doc(os.path.join(out_dir_md, "etl_master_table.md"), 
                      os.path.join(out_dir_html, "etl_master_table.html"), 
                      master_title, master_props)

    # ---------------------------------------------------------
    # 2. Clipped Table Schema (Output of Step 3)
    # ---------------------------------------------------------
    clipped_title = "Engineered - Spatial Clipping 1-N (Step 3)"
    clipped_props = {
        "h3_index": {"description": "The target H3 hexagonal cell index defining the spatial partition.", "type": "BIGINT", "req": True},
        "id": {"description": "The original Overture feature identifier.", "type": "VARCHAR", "req": True},
        "clipped_geom": {"description": "The native geometry cleanly intersected with the H3 cell boundary (EPSG:3812).", "type": "GEOMETRY", "req": True}
    }
    _write_custom_doc(os.path.join(out_dir_md, "etl_step3_clipping.md"), 
                      os.path.join(out_dir_html, "etl_step3_clipping.html"), 
                      clipped_title, clipped_props)

    # ---------------------------------------------------------
    # 3. Isochrones Table Schema (Output of Step 4)
    # ---------------------------------------------------------
    isochrones_title = "Engineered - Valhalla Isochrones (Step 4)"
    isochrones_props = {
        "id": {"description": "The original POI identifier serving as the routing origin.", "type": "VARCHAR", "req": True},
        "costing": {"description": "The transport mode utilized (e.g., auto, bicycle, pedestrian).", "type": "VARCHAR", "req": True},
        "contour": {"description": "The isochrone time contour value expressed in minutes.", "type": "INTEGER", "req": True},
        "isochrone_geom": {"description": "The analytical routing polygon generalized and natively reprojected to EPSG:3812.", "type": "MULTIPOLYGON", "req": True}
    }
    _write_custom_doc(os.path.join(out_dir_md, "etl_step4_isochrones.md"), 
                      os.path.join(out_dir_html, "etl_step4_isochrones.html"), 
                      isochrones_title, isochrones_props)

    print("✅ Successfully generated ETL internal schemas documentation.")

if __name__ == "__main__":
    main()