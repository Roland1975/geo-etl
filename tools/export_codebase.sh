#!/bin/bash
# tools/export_codebase.sh
# VERSION ID: EXP32
#
# ==============================================================================
# UTILISATION INDÉPENDANTE :
# Ce script permet de concaténer l'ensemble de la codebase pertinente
# dans un fichier texte unique pour faciliter les audits de code ou les LLMs.
# Il doit toujours être exécuté depuis la racine du projet.
#
# Rendre exécutable (une seule fois) :
#   chmod +x tools/export_codebase.sh
#
# Commande :
#   ./tools/export_codebase.sh <version>
#
# Exemple :
#   ./tools/export_codebase.sh v0.32
# ==============================================================================

export_codebase() {
    local version=$1

    # Vérification stricte (Fail-Fast) du paramètre de version
    if [ -z "$version" ]; then
        echo "❌ Erreur : Le paramètre de version est strictement requis."
        echo "💡 Usage : ./tools/export_codebase.sh v0.32"
        exit 1
    fi

    local output_dir="data"
    local output_file="${output_dir}/code_a_auditer_${version}.txt"

    # Création du dossier data/ s'il n'existe pas encore
    mkdir -p "$output_dir"

    echo "📦 Extraction de la codebase vers ${output_file}..."

    # Pipeline Git et Grep pour filtrer et concaténer les fichiers
    # (Inclut .py, .ini, .sql, .html, Dockerfile, docker-compose.yml, requirements.txt)
    git ls-files | grep -E '\.(py|ini|sql|html|sh)$|^Dockerfile$|^Makefile$|^docker-compose\.yml$|^requirements\.txt$' | grep -v '^reg/' | while read -r f; do
        if [ -f "$f" ]; then
            echo -e "\n\n========================================\nFILE : $f\n========================================"
            cat "$f"
        fi
    done > "$output_file"

    echo "✅ Export terminé avec succès : ${output_file}"
}

# Exécution de la fonction avec le premier argument passé au script
export_codebase "$1"