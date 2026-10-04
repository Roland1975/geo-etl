# tools/export_codebase.py
# VERSION ID: 03

import os
import argparse
import re
from pathlib import Path

# Règles d'exclusion strictes (remplace la complexité du .gitignore)
EXCLUDED_DIRS = {
    '.git', '__pycache__', '.pytest_cache', '.mypy_cache', '.vscode', '.idea',
    'env', 'venv', 'ENV', 'venv-geo-etl', 'data', 'tmp', 'fake_run', 'qgis_profile'
}
EXCLUDED_EXTS = {'.pyc', '.pyo', '.parquet', '.log'}
EXCLUDED_FILES = {'code_a_auditer.txt', 'docs_overture.txt'}

def get_physical_files(version: str) -> list[str]:
    """
    Parcourt l'arborescence physique réelle sans aucune dépendance à Git.
    Gère explicitement l'inclusion ciblée du dossier 'docs/{version}/'.
    """
    all_files = []
    
    for root, dirs, files in os.walk('.'):
        rel_root = os.path.relpath(root, '.')
        if rel_root == '.':
            rel_root = ''
            
        # Élagage Top-Down : Empêche la fouille des dossiers exclus
        dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
        
        # Règle spéciale pour 'docs/' : on ne garde strictement que la macro-version demandée
        if rel_root.startswith('docs'):
            parts = rel_root.split(os.sep)
            if len(parts) >= 2 and parts[1] != version:
                continue
            if len(parts) >= 3 and parts[2] not in ['yaml']:
                continue
                
        for file in files:
            # Exclusions basiques
            if file in EXCLUDED_FILES or any(file.endswith(ext) for ext in EXCLUDED_EXTS):
                continue
                
            rel_path = os.path.join(rel_root, file).replace('\\', '/').lstrip('/')
            
            # Application stricte des règles pour docs/
            if rel_path.startswith(f'docs/{version}/'):
                if not (rel_path.endswith('.yaml') or rel_path.endswith('prompt_initio.txt')):
                    continue

            all_files.append(rel_path)
                
    return sorted(all_files)

def export_codebase(version: str) -> None:
    output_dir = Path("data")
    output_dir.mkdir(parents=True, exist_ok=True)
    final_file = output_dir / f"export_full_{version}.txt"

    print(f"📦 Packaging physical project context for LLM ingestion into {final_file.as_posix()}...")

    all_files = get_physical_files(version)

    with open(final_file, "w", encoding="utf-8") as out_f:
        # ======================================================================
        # SECTION 1: META-PROMPT (Lois fondamentales - Lues en premier par l'IA)
        # ======================================================================
        out_f.write("================================================================================\n")
        out_f.write("[SECTION 1: META-PROMPT]\n")
        out_f.write("================================================================================\n")
        
        meta_prompt_file = Path("meta_prompt.yaml")
        if meta_prompt_file.is_file():
            with open(meta_prompt_file, "r", encoding="utf-8") as f:
                out_f.write(f.read().strip())
        else:
            warning_msg = f"⚠️ WARNING: Meta-prompt not found at {meta_prompt_file.as_posix()}.\n"
            out_f.write(warning_msg)
            print(warning_msg.strip())
        out_f.write("\n\n")

        # ======================================================================
        # SECTION 2: PROJECT TREE
        # ======================================================================
        out_f.write("================================================================================\n")
        out_f.write("[SECTION 2: PROJECT TREE]\n")
        out_f.write("================================================================================\n")
        for filepath in all_files:
            out_f.write(f"{filepath}\n")
        out_f.write("\n\n")

        # ======================================================================
        # SECTION 3: YAML CONTRACTS (Spécifications métier)
        # ======================================================================
        out_f.write("================================================================================\n")
        out_f.write("[SECTION 3: YAML CONTRACTS]\n")
        out_f.write("================================================================================\n")
        
        yaml_dir = Path(f"docs/{version}/yaml")
        if yaml_dir.is_dir():
            yaml_files = sorted(yaml_dir.rglob("*.yaml"))
            for yf in yaml_files:
                if yf.is_file():
                    out_f.write(f"\n\n========================================\nFILE : {yf.as_posix()}\n========================================\n")
                    with open(yf, "r", encoding="utf-8") as src_f:
                        out_f.write(src_f.read())
        else:
            warning_msg = f"⚠️ WARNING: YAML directory not found at {yaml_dir.as_posix()}.\n"
            out_f.write(warning_msg)
            print(warning_msg.strip())
        out_f.write("\n\n")

        # ======================================================================
        # SECTION 4: CODEBASE
        # ======================================================================
        out_f.write("================================================================================\n")
        out_f.write("[SECTION 4: CODEBASE]\n")
        out_f.write("================================================================================\n")
        
        include_pattern = re.compile(r'\.(py|ini|sql|html|sh|yaml|j2)$|^Dockerfile$|^Makefile$|^docker-compose\.yml$|^requirements\.txt$|^README\.md$')
        
        for filepath in all_files:
            if filepath.startswith("reg/"): continue
            if filepath.startswith(f"docs/{version}/yaml/") and filepath.endswith(".yaml"): continue
            if filepath == f"docs/{version}/prompt_initio.txt": continue
            if filepath == "meta_prompt.yaml": continue
            
            if include_pattern.search(filepath):
                out_f.write(f"\n\n========================================\nFILE : {filepath}\n========================================\n")
                with open(filepath, "r", encoding="utf-8") as src_f:
                    out_f.write(src_f.read())
        out_f.write("\n\n")

        # ======================================================================
        # SECTION 5: PROMPT INITIO (Objectif immédiat - Lu en dernier par l'IA)
        # ======================================================================
        out_f.write("================================================================================\n")
        out_f.write("[SECTION 5: PROMPT INITIO]\n")
        out_f.write("================================================================================\n")
        
        prompt_file = Path(f"docs/{version}/prompt_initio.txt")
        if prompt_file.is_file():
            with open(prompt_file, "r", encoding="utf-8") as prompt_f:
                out_f.write(prompt_f.read().strip())
        else:
            warning_msg = f"⚠️ WARNING: Prompt file not found at {prompt_file.as_posix()}.\n"
            out_f.write(warning_msg)
            print(warning_msg.strip())
        out_f.write("\n\n")

    print(f"✅ Physical export completed successfully: {final_file.as_posix()}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract GEO ETL codebase physically to a single file without Git.")
    parser.add_argument("version", type=str, help="Target version (e.g., v0.52)")
    args = parser.parse_args()
    export_codebase(args.version)