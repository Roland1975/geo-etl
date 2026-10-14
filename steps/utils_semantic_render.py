# steps/utils_semantic_render.py
# VERSION ID: 07
import logging
import duckdb
from pathlib import Path
from typing import Dict, Any, List, Set
from jinja2 import Environment, FileSystemLoader

from config.ui_labels import UI_SEMANTIC as UI

logger = logging.getLogger(__name__)


def generate_txt_audit(
    run_name: str,
    base_dir: Path,
    conn: duckdb.DuckDBPyConnection,
    parquet_files: List[Path]
) -> Path:
    """
    Generates an ultra-light TXT representation of the Semantic Audit.
    [REG-GEN-SRC-01] Uses dynamically resolved parquet_files instead of blindly globbing the run dir.
    """
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = run_dir / "step_99"
    output_file = audit_dir / f"{run_name}.txt"

    if not parquet_files:
        logger.warning("No .parquet files found in targeted directories for TXT audit.")
        return output_file

    logger.info(f"📄 Starting Ultra-Light TXT Audit ({len(parquet_files)} files)...")
    HEAVY_COLS_TO_DROP = [
        'geometry', 'orig_wgs84', 'geom_3812', 'clipped_geom',
        'isochrone_geom', 'geom_valhalla', 'geom_h3_hull'
    ]

    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL AUDIT REPORT ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n")
        for filepath in parquet_files:
            try:
                relative_path_str = filepath.relative_to(base_dir).as_posix()
            except ValueError:
                relative_path_str = filepath.name

            f.write("=" * 100 + "\n" + f"📁 FILE: {relative_path_str}\n" + "=" * 100 + "\n\n")

            try:
                f.write("--- 📊 SCHEMA & NULL STATS ---\n")
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath.as_posix()}');").df()
                columns_to_keep = ['column_name', 'column_type', 'null_percentage']
                summary_df = summary_df[[c for c in columns_to_keep if c in summary_df.columns]]
                f.write(summary_df.to_string(index=False) + "\n\n")

                f.write("--- 🎲 DATA PREVIEW (2 Random Rows) ---\n")
                sample_df = conn.sql(f"SELECT * FROM read_parquet('{filepath.as_posix()}') LIMIT 2;").df()

                drop_targets = [c for c in HEAVY_COLS_TO_DROP if c in sample_df.columns]
                if drop_targets:
                    sample_df = sample_df.drop(columns=drop_targets)

                sample_df = sample_df.dropna(axis=1, how='all')
                for col in sample_df.columns:
                    sample_df[col] = sample_df[col].astype(str).str.slice(0, 40)

                f.write(sample_df.to_string(index=False) + "\n\n\n")
            except Exception as e:
                logger.error(f"Error reading file {filepath.name} for TXT Audit: {e}")
                raise e

    return output_file


def generate_step_html(
    target_step: str,
    schemas_data: Dict[str, Any],
    output_path: str,
    run_name: str,
    base_dir: Path,
    filter_mappings: Dict[str, str]
) -> None:
    """
    Renders the step-specific semantic Jinja2 HTML dashboard.
    """
    filtered_schemas = {k: v for k, v in schemas_data.items() if v["step"] == target_step}
    sorted_schemas = sorted(filtered_schemas.items(), key=lambda item: (item[1]["theme"], item[1]["type"]))

    if not sorted_schemas:
        return

    env = Environment(loader=FileSystemLoader(str(base_dir / "steps" / "templates")))
    template = env.get_template("semantic_step_audit.html.j2")

    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(template.render(
                UI=UI,
                run_name=run_name,
                target_step=target_step,
                sorted_schemas=sorted_schemas,
                is_step_0=(target_step in ('step_0', 'semantic_mapping')),
                FILTER_MAPPINGS=filter_mappings
            ))
        logger.info(f"✅ Generated Step-Specific HTML Audit ({target_step.upper()}) at: {output_path}")
    except IOError as e:
        logger.error(f"❌ Error writing HTML output for {target_step}: {e}")
        raise e


def generate_compare_html(
    schemas_data: Dict[str, Any],
    output_path: str,
    run_name: str,
    ini_filters: Dict[str, List[str]],
    base_dir: Path,
    filter_mappings: Dict[str, str]
) -> None:
    """
    Renders the global comparison Jinja2 HTML dashboard.
    [UI-PORTAL-01] Maps DAG qa_roles ('semantic_mapping', 'spatial_indexing', 'semantic_filtering')
    seamlessly onto the comparison slots ('step_0', 'step_1', 'step_2').
    """
    role_to_slot = {
        "step_0": "step_0",
        "semantic_mapping": "step_0",
        "step_1": "step_1",
        "spatial_indexing": "step_1",
        "step_2": "step_2",
        "semantic_filtering": "step_2",
    }

    compare_matrix: Dict[str, Any] = {}
    for key, data in schemas_data.items():
        theme, feature_type, step = data["theme"], data["type"], data["step"]
        group_key = f"{theme}_{feature_type}"
        if group_key not in compare_matrix:
            compare_matrix[group_key] = {
                "theme": theme,
                "type": feature_type,
                "step_0": None,
                "step_1": None,
                "step_2": None
            }
        slot = role_to_slot.get(str(step), str(step))
        compare_matrix[group_key][slot] = data

    groups_context = []

    for group_key, multi_step_data in sorted(compare_matrix.items()):
        theme, ftype = multi_step_data["theme"], multi_step_data["type"]
        schema_key = f"{theme}_{ftype}"

        target_filter = filter_mappings.get(schema_key, "")
        allowed_values = ini_filters.get(schema_key, [])

        s0 = multi_step_data.get("step_0")
        s1 = multi_step_data.get("step_1")
        s2 = multi_step_data.get("step_2")
        row_0 = s0["total_rows"] if s0 else 0
        row_1 = s1["total_rows"] if s1 else 0
        row_2 = s2["total_rows"] if s2 else 0
        loss_1_pct = f"{-((row_0 - row_1) / row_0 * 100):.1f}%" if row_0 > 0 else "0%"
        loss_2_pct = f"{-((row_1 - row_2) / row_1 * 100):.1f}%" if row_1 > 0 else "0%"

        unified_fields: Set[str] = set()
        sem_keys = [
            "subtype", "class", "subclass", "basic_category",
            "confidence", "sources_confidence", "cat_primary", "cat_alternate"
        ]
        for s in [s0, s1, s2]:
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

        for s in [s0, s1, s2]:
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
                s0.get("semantic", {}).get(field)
                or s0.get("common", {}).get(field)
                or s0.get("root_columns", {}).get(field)
                if s0 else None
            )
            stats_1 = (
                s1.get("semantic", {}).get(field)
                or s1.get("common", {}).get(field)
                or s1.get("misc_all", {}).get(field)
                if s1 else None
            )
            stats_2 = (
                s2.get("semantic", {}).get(field)
                or s2.get("common", {}).get(field)
                or s2.get("misc_all", {}).get(field)
                if s2 else None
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
            "s0": {"rows": row_0, "data": s0},
            "s1": {"rows": row_1, "loss": loss_1_pct, "data": s1},
            "s2": {"rows": row_2, "loss": loss_2_pct, "data": s2},
            "max_benchmark": max(row_0, row_1, row_2)
        })

    env = Environment(loader=FileSystemLoader(str(base_dir / "steps" / "templates")))
    template = env.get_template("semantic_compare.html.j2")

    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(template.render(
                UI=UI,
                run_name=run_name,
                groups=groups_context
            ))
        logger.info(f"✅ Generated Comparison Dashboard HTML at: {output_path}")
    except IOError as e:
        logger.error(f"❌ Error writing Comparison Dashboard HTML output: {e}")
        raise e