#!/bin/bash
# tools/bootstrap_qa_repo.sh
# VERSION ID: 01
#
# Bootstraps the standalone 'geo-etl-qa' repository from 'geo-etl' by copying
# shared foundational modules and purging all ETL write-pipeline executors.

set -euo pipefail

SRC_DIR="${1:-$(pwd)}"
DEST_DIR="${2:-$(dirname "$SRC_DIR")/geo-etl-qa}"

echo "=================================================="
echo "🚀 BOOTSTRAPPING GEO-ETL-QA REPOSITORY"
echo "   Source      : ${SRC_DIR}"
echo "   Destination : ${DEST_DIR}"
echo "=================================================="

mkdir -p "${DEST_DIR}"/{.devcontainer,api,config/ini,core,steps/sql,steps/templates/components,tools/templates,docs/v1.00/yaml/specs,docs/guides,override,tests/qa_arc,tests/qa_map,tests/qa_qry,tests/qa_aud}

touch "${DEST_DIR}/api/__init__.py"
touch "${DEST_DIR}/core/__init__.py"
touch "${DEST_DIR}/steps/__init__.py"
touch "${DEST_DIR}/tools/__init__.py"
touch "${DEST_DIR}/tests/__init__.py"
touch "${DEST_DIR}/tests/qa_arc/__init__.py"
touch "${DEST_DIR}/tests/qa_map/__init__.py"
touch "${DEST_DIR}/tests/qa_qry/__init__.py"
touch "${DEST_DIR}/tests/qa_aud/__init__.py"
touch "${DEST_DIR}/override/.gitkeep"

SHARED_FILES=(
    ".gitignore"
    "meta_prompt.yaml"
    "mypy.ini"
    "config/settings.py"
    "core/engine.py"
    "core/base_processor.py"
    "core/parquet_contracts.py"
    "core/telemetry_docker.py"
    "core/udfs_geom_wkb.py"
    "core/udfs_h3_indexing.py"
    "core/udfs_morpho_hull.py"
    "core/udfs_spatial.py"
    "core/utils_assertions.py"
    "core/utils_logging_cli.py"
    "core/utils_qa_hub.py"
    "steps/base_qa_controller.py"
    "steps/qa_semantic.py"
    "steps/qa_spatial.py"
    "steps/qa_exploration.py"
    "steps/utils_execution.py"
    "steps/utils_semantic_queries.py"
    "steps/utils_semantic_render.py"
    "steps/templates/portal_style.css"
    "steps/templates/exploration.html.j2"
    "steps/templates/semantic_compare.html.j2"
    "steps/templates/semantic_step_audit.html.j2"
    "steps/templates/spatial_dashboard.html.j2"
    "steps/templates/components/macros_semantic.j2"
    "steps/sql/exploration_net.sql"
    "steps/sql/exploration_poi.sql"
    "tools/export_codebase.py"
    "tools/qa_viewer.py"
    "tools/release.sh"
    "tools/sync_headers.py"
    "tests/base_test.py"
    "tests/utils_mock.py"
)

for rel_file in "${SHARED_FILES[@]}"; do
    if [ -f "${SRC_DIR}/${rel_file}" ]; then
        cp -f "${SRC_DIR}/${rel_file}" "${DEST_DIR}/${rel_file}"
    fi
done

if [ -d "/datadisk/geo-etl-data" ] && [ ! -e "${DEST_DIR}/data" ]; then
    ln -s /datadisk/geo-etl-data "${DEST_DIR}/data"
    echo "🔗 Linked ${DEST_DIR}/data -> /datadisk/geo-etl-data"
elif [ -d "${SRC_DIR}/data" ] && [ ! -e "${DEST_DIR}/data" ]; then
    ln -s "${SRC_DIR}/data" "${DEST_DIR}/data"
    echo "🔗 Linked ${DEST_DIR}/data -> ${SRC_DIR}/data"
fi

echo "✅ Bootstrap structure ready in ${DEST_DIR}."