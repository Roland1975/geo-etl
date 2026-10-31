# tools/mixins/audit_workspace/mixin_stray_scanner.py
# VERSION ID: 06

from pathlib import Path
import shutil
from typing import List, Tuple

LEGACY_FILES_TO_ELIMINATE: Tuple[str, ...] = (
    "core/mixins/mixin_batch_spill.py",
    "core/mixins/mixin_clip_worker.py",
    "core/mixins/mixin_concurrency.py",
    "core/mixins/mixin_context_res10.py",
    "core/mixins/mixin_cube_mappers.py",
    "core/mixins/mixin_cube_super_wide.py",
    "core/mixins/mixin_cube_thematic.py",
    "core/mixins/mixin_introspection.py",
    "core/mixins/mixin_reduce_analytical.py",
    "core/mixins/mixin_reduce_renderers.py",
    "core/mixins/mixin_semantic_filter.py",
    "core/mixins/mixin_super_master.py",
    "core/mixins/mixin_valhalla_worker.py",
    "core/mixins/mixin_wide_lookups.py",
    "core/mixins/mixin_wide_res11.py",
    "core/mixins/build_feature_store/mixin_category_paths.py",
    "core/mixins/build_feature_store/mixin_semantic_expressions.py",
    "executors/mixins/mixin_discovery.py",
    "executors/mixins/mixin_export_audit.py",
    "tools/audit_fractal_targets.py",
    "tools/gtfs_pruner.py",
    "tools/utils_audit_workspace.py",
    "tools/utils_export_codebase.py",
    "tools/utils_export_validate.py",
    "tools/utils_markdown.py",
    "tools/utils_night_auditor.py",
    "tools/utils_toggle_aliases.py",
    "tools/mixins/build_transit_baseline/gtfs_extract_queries.py",
    "tools/mixins/sync_headers/header_regex.py",
    "tools/mixins/sync_headers/header_sync.py",
    "tools/mixins/toggle_aliases/toggle_override_builder.py",
    "tools/mixins/night_auditor/night_cli_runner.py",
    "tools/mixins/night_auditor/night_contract.py",
    "tools/mixins/night_auditor/night_inbox.py",
    "tools/mixins/night_auditor/night_payload.py",
    "tools/mixins/night_auditor/night_settings.py",
    "config/night_missions.yaml",
)

EXPECTED_MIXIN_SUBDIRS: Tuple[str, ...] = (
    "core/mixins/base_processor",
    "core/mixins/base_mapreduce",
    "core/mixins/ingest_overture_transit",
    "core/mixins/build_entity_clipped_store",
    "core/mixins/build_feature_store",
    "core/mixins/build_isochrones",
    "core/mixins/build_super_entity_store",
    "core/mixins/base_wide_context",
    "core/mixins/build_context_store_res10",
    "core/mixins/build_wide_feature_table_res11",
    "core/mixins/map_res8_cube",
    "core/mixins/reduce_res8_reports",
    "executors/mixins/base_executor",
    "tools/mixins/audit_fractal",
    "tools/mixins/audit_overture",
    "tools/mixins/audit_tripartite",
    "tools/mixins/audit_workspace",
    "tools/mixins/build_transit_baseline",
    "tools/mixins/export_codebase",
    "tools/mixins/export_validate",
    "tools/mixins/generate_docs",
    "tools/mixins/night_auditor",
    "tools/mixins/sync_headers",
    "tools/mixins/toggle_aliases",
)


class StrayScannerMixin:
    """[GLOBAL-ARC-31] Detects and optionally purges legacy or root-level flat mixin files."""

    @staticmethod
    def collect_stray_files(
        root_dir: Path, clean_stray: bool = False
    ) -> Tuple[List[Path], List[str]]:
        misplaced_dir = root_dir / "core/utils/stats/super_entity"
        if misplaced_dir.exists():
            shutil.rmtree(misplaced_dir, ignore_errors=True)
        stray: List[Path] = [
            root_dir / p for p in LEGACY_FILES_TO_ELIMINATE if (root_dir / p).exists()
        ]
        for m_rel in ("core/mixins", "executors/mixins", "tools/mixins"):
            m_root = root_dir / m_rel
            if m_root.exists():
                for flat_f in sorted(m_root.glob("*.py")):
                    if flat_f.name != "__init__.py" and flat_f not in stray:
                        stray.append(flat_f)

        cleaned: List[str] = []
        if clean_stray and stray:
            for sf in list(stray):
                rel_s = sf.relative_to(root_dir).as_posix()
                sf.unlink(missing_ok=True)
                cleaned.append(rel_s)
            stray = [p for p in stray if p.exists()]
        return stray, cleaned