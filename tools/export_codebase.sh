#!/bin/bash
# tools/export_codebase.sh
# VERSION ID: SH032

export_codebase() {
    local version=$1

    # Guard clause: Ensure version parameter is provided
    if [ -z "$version" ]; then
        echo "Error: Version parameter is strictly required. Usage: ./export_codebase.sh v0.32"
        return 1
    fi

    local output_dir="data"
    local output_file="${output_dir}/code_${version}.txt"

    # Ensure the output directory exists before redirection
    mkdir -p "$output_dir"

    echo "Extracting current codebase to ${output_file}..."

    # Execute the Git and Grep pipeline, redirecting output to the versioned file
    git ls-files | grep -E '\.(py|ini|sql)$|^Dockerfile$|^docker-compose\.yml$|^requirements\.txt$' | grep -v '^reg/' | while read -r f; do
        if [ -f "$f" ]; then
            echo -e "\n\n========================================\nFILE : $f\n========================================"
            cat "$f"
        fi
    done > "$output_file"

    echo "Export successfully completed: ${output_file}"
}

# Execute the function passing the first script argument
export_codebase "$1"