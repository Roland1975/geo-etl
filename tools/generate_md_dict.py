"""
Overture Maps Schema Documentation Generator (V6 - Pico CSS Dark Mode)
======================================================================

Objectives:
-----------
Parses nested JSON/YAML schemas into clean Data Dictionaries.
This version uses Pico CSS for a clean, semantic, out-of-the-box 
responsive design, forced into Dark Mode by default.

Usage:
------
$ docker exec -it geo-etl python tools/generate_md_dict.py
"""

import jsonref
import yaml
import os
import requests

def yaml_loader(uri, **kwargs):
    if uri.startswith('http'):
        response = requests.get(uri)
        return yaml.safe_load(response.text)
    else:
        local_path = uri.replace('file://', '')
        with open(local_path, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)

def parse_and_generate_docs(yaml_path, base_dir, out_md, out_html, theme_name, feature_name, version_name):
    base_uri = f"file://{os.path.abspath(base_dir)}/"
    
    with open(yaml_path, 'r', encoding='utf-8') as f:
        schema = yaml.safe_load(f)
        
    resolved_schema = jsonref.replace_refs(schema, base_uri=base_uri, loader=yaml_loader)
    doc_title = f"{theme_name.capitalize()} - {feature_name.capitalize()} ({version_name})"

    global_required = set()
    merged_properties = {}

    def traverse_schema(block):
        if not isinstance(block, dict): return
        
        if 'required' in block and isinstance(block['required'], list):
            reqs = [r for r in block['required'] if r != 'properties']
            global_required.update(reqs)
            
        if 'properties' in block and isinstance(block['properties'], dict):
            for key, val in block['properties'].items():
                if key == 'properties':
                    traverse_schema(val)
                else:
                    if key not in merged_properties:
                        merged_properties[key] = val.copy()
                    else:
                        existing_enum = merged_properties[key].get('enum', [])
                        if 'enum' in val: existing_enum.extend(val['enum'])
                        if 'const' in val: existing_enum.append(val['const'])
                        if existing_enum:
                            merged_properties[key]['enum'] = list(set(existing_enum))
        
        for key in ['allOf', 'anyOf', 'oneOf']:
            if key in block and isinstance(block[key], list):
                for sub_block in block[key]:
                    traverse_schema(sub_block)

    traverse_schema(resolved_schema)

    if not merged_properties:
        return

    # ==========================================
    # Split Properties: Technical vs Business
    # ==========================================
    tech_keys_list = ['id', 'geometry', 'bbox', 'theme', 'type', 'version']
    
    tech_props = {k: v for k, v in merged_properties.items() if k in tech_keys_list}
    biz_props = {k: v for k, v in merged_properties.items() if k not in tech_keys_list}

    def generate_content(props_dict):
        md_text = ""
        html_text = ""
        
        for key, val in props_dict.items():
            desc = val.get('description', 'No description provided.')
            desc = " ".join(desc.split())
            
            raw_type = val.get('type')
            is_nullable = False
            type_val = 'complex object'
            
            if isinstance(raw_type, list):
                if 'null' in raw_type:
                    is_nullable = True
                non_null_types = [t for t in raw_type if t != 'null']
                type_val = non_null_types[0] if non_null_types else 'unknown'
            elif isinstance(raw_type, str):
                type_val = raw_type
            else:
                if 'items' in val: type_val = 'array'
                elif 'enum' in val or 'const' in val: type_val = 'string'
            
            is_required = key in global_required
            key_presence = "Mandatory" if is_required else "Optional"
            
            if type_val == 'array':
                min_i = val.get('minItems', 0)
                max_i = val.get('maxItems', 'N')
                if not is_required: min_i = 0
                cardinality = f"[{min_i}..{max_i}]"
            else:
                if is_required and not is_nullable:
                    cardinality = "[1..1]"
                else:
                    cardinality = "[0..1]"
                
            possible_values = ""
            if 'enum' in val:
                possible_values = ", ".join([str(e) for e in val['enum']])
                
            md_text += f"* **`{key}`** : {desc}<br>*(Type: `{type_val}`, Presence: `{key_presence}`, Cardinality: `{cardinality}`)*\n"
            if possible_values:
                md_text += f"    * *Possible values*: `{possible_values}`\n"
                
            html_vals = f"<code>{possible_values}</code>" if possible_values else "<em>-</em>"
            presence_html = f"<strong>{key_presence}</strong>" if is_required else f"<span class='secondary'>{key_presence}</span>"
            
            html_text += f"""
            <tr>
                <td><code>{key}</code></td>
                <td>{desc}</td>
                <td><code>{type_val}</code></td>
                <td>{presence_html}</td>
                <td><code>{cardinality}</code></td>
                <td>{html_vals}</td>
            </tr>"""
            
        return md_text, html_text

    md_tech, html_tech = generate_content(tech_props)
    md_biz, html_biz = generate_content(biz_props)

    # ==========================================
    # Markdown Assembly
    # ==========================================
    md_content = f"# Data Dictionary: {doc_title}\n\n"
    md_content += "**Legend:**\n"
    md_content += "* **Key Presence**: `Mandatory` (Key always in JSON) vs `Optional` (Key might be absent).\n"
    md_content += "* **Cardinality**: `[0..1]` (Value can be null/empty), `[1..1]` (Value strictly required), `[0..N]`, `[1..N]`.\n\n"
    
    if md_tech:
        md_content += "## Technical Attributes\n\n" + md_tech + "\n"
    if md_biz:
        md_content += "## Business Attributes\n\n" + md_biz

    with open(out_md, 'w', encoding='utf-8') as f:
        f.write(md_content)

    # ==========================================
    # HTML Assembly (Pico CSS)
    # ==========================================
    html_complete = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Doc {doc_title}</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
    <style>
        body {{ padding-top: 2rem; padding-bottom: 3rem; }}
        .legend-card {{ 
            padding: 1rem; 
            margin-bottom: 2rem; 
            background-color: var(--pico-form-element-disabled-background-color); 
            border-radius: var(--pico-border-radius); 
            border: 1px solid var(--pico-form-element-border-color);
        }}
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
        • <strong>Key Presence</strong>: <code>Mandatory</code> (The key is always present in the payload) vs <code>Optional</code> (The key may be completely absent).<br>
        • <strong>Value Cardinality</strong>: <code>[0..1]</code> (Value can be null/empty), <code>[1..1]</code> (Value is strictly required), <code>[0..N]</code> (Optional array), <code>[1..N]</code> (Required array).
    </div>"""

    if html_tech:
        html_complete += f"""
    <h2>Technical Attributes</h2>
    <div class="overflow-auto">
        <table class="tech-table striped">
            <thead>
                <tr><th>Property</th><th>Description</th><th>Type</th><th>Key Presence</th><th>Value Cardinality</th><th>Possible Values</th></tr>
            </thead>
            <tbody>
                {html_tech}
            </tbody>
        </table>
    </div>"""

    if html_biz:
        html_complete += f"""
    <h2>Business Attributes</h2>
    <div class="overflow-auto">
        <table class="striped">
            <thead>
                <tr><th>Property</th><th>Description</th><th>Type</th><th>Key Presence</th><th>Value Cardinality</th><th>Possible Values</th></tr>
            </thead>
            <tbody>
                {html_biz}
            </tbody>
        </table>
    </div>"""

    html_complete += """
</body>
</html>"""

    with open(out_html, 'w', encoding='utf-8') as f:
        f.write(html_complete)


def main():
    base_in_dir = 'data/in'
    docs_base_dir = os.path.join(base_in_dir, 'schema_documentation')

    schema_versions = [d for d in os.listdir(base_in_dir) 
                       if os.path.isdir(os.path.join(base_in_dir, d)) and d.startswith('schema_v')]

    if not schema_versions:
        print(f"No schema directories found in {base_in_dir}")
        return

    for schema_folder in schema_versions:
        version_name = schema_folder.replace('schema_', '')
        full_schema_dir = os.path.join(base_in_dir, schema_folder)
        
        out_dir_md = os.path.join(docs_base_dir, schema_folder, 'md')
        out_dir_html = os.path.join(docs_base_dir, schema_folder, 'html')
        
        os.makedirs(out_dir_md, exist_ok=True)
        os.makedirs(out_dir_html, exist_ok=True)
        
        ignored_files = ['defs.yaml', 'schema.yaml', 'wrapper.yaml', 'segment_complet.yaml', 'segment_swagger.yaml', 'segment_swagger_2.yaml']
        
        print(f"\nScanning {full_schema_dir}...")
        
        for root, dirs, files in os.walk(full_schema_dir):
            theme = os.path.basename(root)
            for file in files:
                if file.endswith('.yaml') and file not in ignored_files:
                    yaml_path = os.path.join(root, file)
                    feature = file.replace('.yaml', '')
                    
                    out_md = os.path.join(out_dir_md, f"{theme}_{feature}.md")
                    out_html = os.path.join(out_dir_html, f"{theme}_{feature}.html")
                    
                    try:
                        parse_and_generate_docs(yaml_path, root, out_md, out_html, theme, feature, version_name)
                    except Exception as e:
                        print(f"   [!] Error on {yaml_path}: {e}")

    print(f"\nDone! Pico CSS Documentation generated inside: {docs_base_dir}")

if __name__ == "__main__":
    main()