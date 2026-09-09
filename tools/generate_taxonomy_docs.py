"""
Overture Maps Taxonomy Documentation Generator (Pico CSS Dark Mode)
===================================================================

Objectives:
-----------
Reads the raw overture_categories.csv reference file from versioned schema 
directories and generates an interactive, hierarchical Taxonomy Browser.
This version uses Pico CSS (Dark Mode default) to match the schema documentation.

Usage:
------
$ docker exec -it geo-etl python tools/generate_taxonomy_docs.py
"""

import csv
import os

def build_md_tree(node, level=0):
    """Recursively builds a nested Markdown list from the taxonomy tree."""
    md = ""
    indent = "    " * level
    for key, subtree in sorted(node.items()):
        display_name = key.replace('_', ' ').title()
        md += f"{indent}* **{display_name}** (`{key}`)\n"
        if subtree:
            md += build_md_tree(subtree, level + 1)
    return md

def build_html_tree(node):
    """Recursively builds an interactive HTML tree using <details> tags."""
    html = ""
    for key, subtree in sorted(node.items()):
        display_name = key.replace('_', ' ').title()
        if subtree:
            html += f'<details>\n'
            html += f'  <summary>{display_name} <span class="tech-code">({key})</span></summary>\n'
            html += f'  <div class="subtree">\n'
            html += build_html_tree(subtree)
            html += f'  </div>\n'
            html += f'</details>\n'
        else:
            html += f'<div class="leaf">📄 {display_name} <span class="tech-code">({key})</span></div>\n'
    return html

def process_taxonomy_for_version(csv_path, schema_folder, docs_base_dir):
    version_name = schema_folder.replace('schema_', '')
    
    out_dir_md = os.path.join(docs_base_dir, schema_folder, 'md')
    out_dir_html = os.path.join(docs_base_dir, schema_folder, 'html')
    
    os.makedirs(out_dir_md, exist_ok=True)
    os.makedirs(out_dir_html, exist_ok=True)
    
    out_md = os.path.join(out_dir_md, 'places_taxonomy_browser.md')
    out_html = os.path.join(out_dir_html, 'places_taxonomy_browser.html')
    
    print(f"\nReading taxonomy from {csv_path}...")
    
    tree = {}
    total_categories = 0
    
    with open(csv_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f, delimiter=';')
        reader.fieldnames = [name.strip() for name in reader.fieldnames]
        
        for row in reader:
            raw_path = row.get('Overture Taxonomy', '').strip()
            clean_path = raw_path.strip('[]')
            
            if not clean_path:
                continue
                
            path_items = [item.strip() for item in clean_path.split(',')]
            
            current_level = tree
            for item in path_items:
                if item not in current_level:
                    current_level[item] = {}
                current_level = current_level[item]
            
            total_categories += 1

    # 1. Generate Markdown content
    md_content = f"# Data Dictionary: Places Taxonomy Browser ({version_name})\n\n"
    md_content += f"Hierarchical view of the **{total_categories}** available categories for the Overture Maps `places` theme.\n\n"
    md_content += build_md_tree(tree)

    with open(out_md, 'w', encoding='utf-8') as f:
        f.write(md_content)

    # 2. Generate HTML content (Pico CSS Dark Mode)
    html_tree = build_html_tree(tree)

    html_content = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Places Taxonomy Browser ({version_name})</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
    <style>
        body {{ padding-top: 2rem; padding-bottom: 3rem; }}
        .browser-container {{ 
            background-color: var(--pico-form-element-disabled-background-color); 
            border: 1px solid var(--pico-form-element-border-color); 
            border-radius: var(--pico-border-radius); 
            padding: 1.5rem; 
        }}
        
        /* Tree Styles adapted for Pico */
        details {{ margin-bottom: 0.25rem; border-bottom: none; padding-bottom: 0; }}
        summary {{ 
            padding: 0.5rem 0.75rem; 
            border-radius: var(--pico-border-radius); 
            font-weight: 500; 
            transition: background-color 0.2s; 
            margin-bottom: 0;
        }}
        summary:hover, .leaf:hover {{ 
            background-color: var(--pico-form-element-active-background-color); 
            color: var(--pico-primary-hover); 
        }}
        /* Disable default Pico details bottom margin */
        details[open] > summary {{ margin-bottom: 0; }}
        
        .subtree {{ 
            margin-left: 1.5rem; 
            padding-left: 0.5rem; 
            border-left: 1px solid var(--pico-muted-border-color); 
            margin-top: 0.25rem; 
        }}
        .leaf {{ 
            padding: 0.5rem 0.75rem 0.5rem 1.5rem; 
            color: var(--pico-color); 
            font-size: 0.95em; 
            transition: background-color 0.2s;
        }}
        
        /* Meta info styling */
        .tech-code {{ 
            color: var(--pico-muted-color); 
            font-family: monospace; 
            font-size: 0.85em; 
            margin-left: 0.5rem; 
            background: var(--pico-background-color); 
            padding: 0.1rem 0.5rem; 
            border-radius: 12px; 
            border: 1px solid var(--pico-muted-border-color);
        }}
    </style>
</head>
<body class="container">
    <hgroup>
        <h1>Places Taxonomy Browser</h1>
        <p>Version {version_name}</p>
    </hgroup>
    
    <p>Explore the hierarchical structure of the <strong>{total_categories}</strong> available categories.</p>
    
    <div class="browser-container">
        {html_tree}
    </div>
</body>
</html>"""

    with open(out_html, 'w', encoding='utf-8') as f:
        f.write(html_content)
        
    print(f"-> Success! Pico CSS Taxonomy Browser generated for {version_name} in:\n   - {out_md}\n   - {out_html}")

def main():
    base_in_dir = 'data/in'
    docs_base_dir = os.path.join(base_in_dir, 'schema_documentation')

    schema_versions = [d for d in os.listdir(base_in_dir) 
                       if os.path.isdir(os.path.join(base_in_dir, d)) and d.startswith('schema_v')]

    if not schema_versions:
        print(f"No schema directories found matching 'schema_v*' in {base_in_dir}")
        return

    for schema_folder in schema_versions:
        csv_path = os.path.join(base_in_dir, schema_folder, 'overture_categories.csv')
        
        if os.path.exists(csv_path):
            process_taxonomy_for_version(csv_path, schema_folder, docs_base_dir)
        else:
            print(f"\nSkipping {schema_folder}: 'overture_categories.csv' not found inside.")

    print("\nAll done!")

if __name__ == "__main__":
    main()