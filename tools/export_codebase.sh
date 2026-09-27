#!/bin/bash
# tools/export_codebase.sh
# VERSION ID: EXP38
#
# ==============================================================================
# INDEPENDENT USAGE:
# This script extracts the codebase and tree structure by STRICTLY respecting 
# .gitignore rules while validating physical file existence to drop Git "ghosts".
# ==============================================================================

export_codebase() {
    local version=$1

    # Strict validation of the version parameter
    if [ -z "$version" ]; then
        echo "❌ Error: The version parameter is strictly required."
        echo "💡 Usage: ./tools/export_codebase.sh v0.38"
        exit 1
    fi

    local output_dir="data"
    local code_file="${output_dir}/code_${version}.txt"
    local tree_file="${output_dir}/arborescence_${version}.txt"

    mkdir -p "$output_dir"

    echo "📦 Extracting codebase to ${code_file} (respecting .gitignore)..."

    # git ls-files:
    # -c (cached/tracked)
    # -o (others/untracked)
    # --exclude-standard (strictly apply .gitignore rules)
    git ls-files -c -o --exclude-standard | \
        grep -E '\.(py|ini|sql|html|sh|yaml|j2)$|^Dockerfile$|^Makefile$|^docker-compose\.yml$|^requirements\.txt$' | \
        grep -v '^reg/' | while read -r f; do
        
        # Check physical existence to eliminate deleted files still in Git index
        if [ -f "$f" ]; then
            echo -e "\n\n========================================\nFILE : $f\n========================================"
            cat "$f"
        fi
    done > "$code_file"

    echo "🌳 Generating project tree to ${tree_file}..."

    # Generate tree using the exact same logic (No ghosts, strict .gitignore)
    if command -v tree &> /dev/null; then
        git ls-files -c -o --exclude-standard | while read -r f; do [ -f "$f" ] && echo "$f"; done | tree --fromfile . > "$tree_file"
    else
        echo "⚠️ 'tree' command not found. Falling back to Git flat index."
        git ls-files -c -o --exclude-standard | while read -r f; do [ -f "$f" ] && echo "$f"; done | sort > "$tree_file"
    fi

    echo "✅ Export completed successfully:"
    echo "   -> Source Code: ${code_file}"
    echo "   -> Directory Tree: ${tree_file}"
}

export_codebase "$1"