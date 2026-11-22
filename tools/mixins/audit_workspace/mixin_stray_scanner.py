# tools/mixins/audit_workspace/mixin_stray_scanner.py
# VERSION ID: 24

from pathlib import Path
import shutil
from typing import List, Tuple

LEGACY_FILES_TO_ELIMINATE: Tuple[str, ...] = (
    "core/filters.py",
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
    "config/contracts/contract_build_super_magnet_store.yaml",
    "tools/night_auditor.py",
    "tools/run_om_agy.py",
    "tools/run_patches.py",
    "tools/watch_patches_tuxedo1.sh",
)

EXPECTED_MIXIN_SUBDIRS: Tuple[str, ...] = (
    "core/mixins/base_processor",
    "core/mixins/base_mapreduce",
    "core/mixins/ingest_overture_transit",
    "core/mixins/build_entity_store",
    "core/mixins/build_entity_clipped_store",
    "core/mixins/filter_entity_store",
    "core/mixins/build_division_store",
    "core/mixins/build_road_magnets_res12",
    "core/mixins/snap_facade_entities_res12",
    "core/mixins/compute_local_nuisances_res12",
    "core/mixins/build_daas_index_res12",
    "core/mixins/prep_origins_res11",
    "core/mixins/build_pyramid_poles_nms",
    "core/mixins/prep_targets_0d_point",
    "core/mixins/prep_targets_1d_line",
    "core/mixins/prep_targets_2d_single_street",
    "core/mixins/prep_targets_2d_multi_street",
    "core/mixins/route_valhalla_sparse_res11",
    "core/mixins/probe_regional_macro_routes",
    "core/mixins/backprop_tt_edges_res12",
    "core/mixins/compute_tt_matrix_res12",
    "core/mixins/build_wide_feature_table_res12",
    "executors/mixins/base_executor",
    "tools/mixins/audit_fractal",
    "tools/mixins/audit_overture",
    "tools/mixins/audit_workspace",
    "tools/mixins/batch_scheduler",
    "tools/mixins/build_transit_baseline",
    "tools/mixins/build_valhalla_isochrones",
    "tools/mixins/export_codebase",
    "tools/mixins/export_validate",
    "tools/mixins/generate_docs",
    "tools/mixins/sync_headers",
    "tools/mixins/toggle_aliases",
)


class StrayScannerMixin:
    """[GLOBAL-ARC-31] Detects and purges legacy files and empty deleted package directories."""

    @staticmethod
    def collect_stray_files(
        root_dir: Path, clean_stray: bool = False
    ) -> Tuple[List[Path], List[str]]:
        for rel_pkg in ("core", "executors", "tools", "tests"):
            pkg_root = root_dir / rel_pkg
            if not pkg_root.exists():
                continue
            for sub in sorted(pkg_root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if sub.is_dir() and sub.name != "__pycache__":
                    for pyc in sub.glob("__pycache__"):
                        shutil.rmtree(pyc, ignore_errors=True)
                    if not any(sub.iterdir()):
                        sub.rmdir()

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
