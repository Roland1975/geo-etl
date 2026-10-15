# steps/utils_semantic_render.py
# VERSION ID: 10

import logging
from pathlib import Path
from typing import Dict, Any, List, Set

from config.ui_labels import UI_SEMANTIC as UI
from steps.base_qa_controller import BaseQAController

logger = logging.getLogger(__name__)


def generate_step_html(
    target_role: str,
    schemas_data: Dict[str, Any],
    output_path: str,
    run_name: str,
    base_dir: Path,
    filter_mappings: Dict[str, str]
) -> None:
    """
    [GLOBAL-ARC-31] & [TOOL-AUDIT-02] Renders the role-specific semantic Jinja2 HTML dashboard via BaseQAController.
    """
    filtered_schemas = {k: v for k, v in schemas_data.items() if v["step"] == target_role}
    sorted_schemas = sorted(filtered_schemas.items(), key=lambda item: (item[1]["theme"], item[1]["type"]))

    if not sorted_schemas:
        return

    controller = BaseQAController(run_name=run_name, base_dir=base_dir)
    controller.render_to_file(
        "semantic_step_audit.html.j2",
        Path(output_path),
        UI=UI,
        run_name=run_name,
        target_step=target_role,
        sorted_schemas=sorted_schemas,
        is_step_0=(target_role == "semantic_mapping"),
        FILTER_MAPPINGS=filter_mappings
    )
    logger.info(f"✅ Generated Stage-Specific HTML Audit ({target_role.upper()}) at: {output_path}")


def generate_compare_html(
    schemas_data: Dict[str, Any],
    output_path: str,
    run_name: str,
    ini_filters: Dict[str, List[str]],
    base_dir: Path,
    filter_mappings: Dict[str, str]
) -> None:
    """
    [UI-PORTAL-01] & [GLOBAL-ARC-31] Renders the global comparison Jinja2 HTML dashboard via BaseQAController.
    Maps DAG qa_roles ('semantic_mapping', 'spatial_indexing', 'semantic_filtering') onto comparison slots.
    """
    compare_matrix: Dict[str, Any] = {}
    for _, data in schemas_data.items():
        theme, feature_type, role_name = data["theme"], data["type"], str(data["step"])
        group_key = f"{theme}_{feature_type}"
        if group_key not in compare_matrix:
            compare_matrix[group_key] = {
                "theme": theme,
                "type": feature_type,
                "semantic_mapping": None,
                "spatial_indexing": None,
                "semantic_filtering": None
            }
        if role_name in compare_matrix[group_key]:
            compare_matrix[group_key][role_name] = data

    groups_context = []

    for group_key, multi_stage_data in sorted(compare_matrix.items()):
        theme, ftype = multi_stage_data["theme"], multi_stage_data["type"]
        schema_key = f"{theme}_{ftype}"

        target_filter = filter_mappings.get(schema_key, "")
        allowed_values = ini_filters.get(schema_key, [])

        mapping_data = multi_stage_data.get("semantic_mapping")
        indexing_data = multi_stage_data.get("spatial_indexing")
        filtering_data = multi_stage_data.get("semantic_filtering")
        row_0 = mapping_data["total_rows"] if mapping_data else 0
        row_1 = indexing_data["total_rows"] if indexing_data else 0
        row_2 = filtering_data["total_rows"] if filtering_data else 0
        loss_1_pct = f"{-((row_0 - row_1) / row_0 * 100):.1f}%" if row_0 > 0 else "0%"
        loss_2_pct = f"{-((row_1 - row_2) / row_1 * 100):.1f}%" if row_1 > 0 else "0%"

        unified_fields: Set[str] = set()
        sem_keys = [
            "subtype", "class", "subclass", "basic_category",
            "confidence", "sources_confidence", "cat_primary", "cat_alternate"
        ]
        for s in [mapping_data, indexing_data, filtering_data]:
            if not s:
                continue
            for k in ["id", "geometry", "theme", "type", "version"]:
                if s["common"].get(k, {}).get("pct", 0) > 0:
                    unified_fields.add(k)
            for k in s.get("common", {}).keys():
                if k.startswith("h3_res") and s["common"].get(k, {}).get("pct", 0) > 0:
                    unified_fields.add(k)
            for k in sem_keys:
                if s["semantic"].get(k, {}).get("pct", 0) > 0:
                    unified_fields.add(k)
            for k in s.get("misc_all", {}).keys():
                unified_fields.add(k)
            for k in s.get("root_columns", {}).keys():
                if k not in ["bbox", "update_time", "updatetime"]:
                    unified_fields.add(k)

        if "categories" in unified_fields and "cat_primary" in unified_fields:
            unified_fields.discard("categories")

        allowed_base = {"id", "geometry", "theme", "type", "version"}

        for s in [mapping_data, indexing_data, filtering_data]:
            if s:
                for k in s.get("common", {}).keys():
                    if k.startswith("h3_res") and s["common"].get(k, {}).get("pct", 0) > 0:
                        allowed_base.add(k)

        ui_to_internal = {
            "categories.primary": "cat_primary",
            "categories.alternate": "cat_alternate",
            "sources[].confidence": "sources_confidence"
        }
        internal_target = ui_to_internal.get(target_filter, target_filter)

        if internal_target:
            allowed_base.add(internal_target)
            allowed_base.add(target_filter)

        unified_fields = unified_fields.intersection(allowed_base)

        def field_sort_weight(f: str) -> tuple:
            core = ["id", "geometry", "theme", "type", "version"]
            sem = [
                "subtype", "class", "subclass", "basic_category",
                "cat_primary", "cat_alternate", "confidence", "sources_confidence"
            ]
            if f in core:
                return (0, core.index(f))
            if f.startswith("h3_res"):
                return (0, 99)
            if f in sem:
                return (1, sem.index(f))
            return (2, f)

        SEM_DISPLAY = {
            "cat_primary": "categories.primary",
            "cat_alternate": "categories.alternate",
            "sources_confidence": "sources[].confidence"
        }

        field_objects = []
        for field in sorted(list(unified_fields), key=field_sort_weight):
            display_field = SEM_DISPLAY.get(field, field)
            is_root = field in ["id", "geometry", "theme", "type", "version"] or field.startswith("h3_")

            stats_0 = (
                mapping_data.get("semantic", {}).get(field)
                or mapping_data.get("common", {}).get(field)
                or mapping_data.get("root_columns", {}).get(field)
                if mapping_data else None
            )
            stats_1 = (
                indexing_data.get("semantic", {}).get(field)
                or indexing_data.get("common", {}).get(field)
                or indexing_data.get("misc_all", {}).get(field)
                if indexing_data else None
            )
            stats_2 = (
                filtering_data.get("semantic", {}).get(field)
                or filtering_data.get("common", {}).get(field)
                or filtering_data.get("misc_all", {}).get(field)
                if filtering_data else None
            )

            field_objects.append({
                "name": field,
                "display": display_field,
                "is_root": is_root,
                "sort_weight": field_sort_weight(field)[0],
                "stats_0": stats_0,
                "stats_1": stats_1,
                "stats_2": stats_2
            })

        groups_context.append({
            "group_key": group_key,
            "theme": theme,
            "type": ftype,
            "target_filter": target_filter,
            "allowed_values": allowed_values,
            "fields": field_objects,
            "s0": {"rows": row_0, "data": mapping_data},
            "s1": {"rows": row_1, "loss": loss_1_pct, "data": indexing_data},
            "s2": {"rows": row_2, "loss": loss_2_pct, "data": filtering_data},
            "max_benchmark": max(row_0, row_1, row_2)
        })

    controller = BaseQAController(run_name=run_name, base_dir=base_dir)
    controller.render_to_file(
        "semantic_compare.html.j2",
        Path(output_path),
        UI=UI,
        run_name=run_name,
        groups=groups_context
    )
    logger.info(f"✅ Generated Comparison Dashboard HTML at: {output_path}")