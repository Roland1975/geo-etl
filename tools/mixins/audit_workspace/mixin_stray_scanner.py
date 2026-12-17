# tools/mixins/audit_workspace/mixin_stray_scanner.py

from pathlib import Path
import shutil
from typing import Any, List, Mapping, Optional, Tuple

LEGACY_FILES_TO_ELIMINATE: Tuple[str, ...] = (
    "core/filters.py", "core/mixins/mixin_batch_spill.py",
    "core/mixins/mixin_clip_worker.py", "core/mixins/mixin_concurrency.py",
    "core/mixins/mixin_context_res10.py", "core/mixins/mixin_cube_mappers.py",
    "core/mixins/mixin_cube_super_wide.py", "core/mixins/mixin_cube_thematic.py",
    "core/mixins/mixin_introspection.py", "core/mixins/mixin_reduce_analytical.py",
    "core/mixins/mixin_reduce_renderers.py", "core/mixins/mixin_semantic_filter.py",
    "core/mixins/mixin_super_master.py", "core/mixins/mixin_valhalla_worker.py",
    "core/mixins/mixin_wide_lookups.py", "core/mixins/mixin_wide_res11.py",
    "executors/mixins/mixin_discovery.py", "executors/mixins/mixin_export_audit.py",
    "tools/audit_fractal_targets.py", "tools/gtfs_pruner.py",
    "tools/utils_audit_workspace.py", "tools/utils_export_codebase.py",
    "tools/utils_export_validate.py", "tools/utils_markdown.py",
    "tools/utils_night_auditor.py", "tools/utils_toggle_aliases.py",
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
    "tools/build_datalake.py",
    "core/utils/config/datalake_manifest_resolver.py",
    "makefiles/01_pipeline_devex.mk",
    "makefiles/02_infra_valhalla.mk",
    "makefiles/03_qa_release.mk",
    "config/ini/00_global.ini",
    "config/ini/01_global_routing_cube.ini",
    "config/ini/02_crossborder_perimeters.ini",
    "config/ini/00_infra_dag.ini",
    "config/ini/00_overture_dag.ini",
    "config/ini/ingest_overture_transit.ini",
    "config/ini/build_entity_store.ini",
    "config/ini/build_entity_clipped_store.ini",
    "config/ini/filter_entity_store.ini",
    "config/ini/build_division_store.ini",
    "config/ini/build_road_magnets_res12.ini",
    "config/ini/snap_facade_entities_res12.ini",
    "config/ini/compute_local_nuisances_res12.ini",
    "config/ini/build_daas_index_res12.ini",
    "config/ini/prep_origins_res11.ini",
    "config/ini/build_pyramid_poles_nms.ini",
    "config/ini/prep_targets_0d_point.ini",
    "config/ini/prep_targets_1d_line.ini",
    "config/ini/prep_targets_2d_single_street.ini",
    "config/ini/prep_targets_2d_multi_street.ini",
    "config/ini/route_valhalla_sparse_res11.ini",
    "config/ini/probe_regional_macro_routes.ini",
    "config/ini/backprop_tt_edges_res12.ini",
    "config/ini/compute_tt_matrix_res12.ini",
    "config/ini/build_wide_feature_table_res12.ini",
    "config/ini/iso_route_valhalla_sparse_res11.ini",
    "config/ini/iso_probe_regional_macro_routes.ini",
    "config/contracts/contract_route_valhalla_sparse_res11.yaml",
    "config/contracts/contract_probe_regional_macro_routes.yaml",
    "executors/exec_route_valhalla_sparse_res11.py",
    "executors/exec_probe_regional_macro_routes.py",
    "core/logic_route_valhalla_sparse_res11.py",
    "core/logic_probe_regional_macro_routes.py",
    "core/mixins/route_valhalla_sparse_res11/__init__.py",
    "core/mixins/route_valhalla_sparse_res11/mixin_valhalla_sparse_audit.py",
    "core/mixins/probe_regional_macro_routes/__init__.py",
    "core/mixins/probe_regional_macro_routes/mixin_macro_routes_audit.py",
    "core/sql/route_valhalla_sparse_res11/01_unify_targets_and_blocks.sql",
    "core/sql/route_valhalla_sparse_res11/02_finalize_sparse_edges.sql",
    "core/sql/probe_regional_macro_routes/01_macro_parents_and_targets.sql",
    "core/sql/probe_regional_macro_routes/02_finalize_macro_edges.sql",
    "docs/ssot/yaml/pipeline/route_valhalla_sparse_res11.yaml",
    "docs/ssot/yaml/pipeline/probe_regional_macro_routes.yaml",
    "config/ini/iso_prep_origins_res11.ini", "config/ini/iso_prep_targets_1d_line.ini",
    "config/ini/iso_prep_targets_2d_single_street.ini", "config/ini/iso_prep_targets_2d_multi_street.ini",
    "config/contracts/contract_prep_origins_res11.yaml", "config/contracts/contract_prep_targets_1d_line.yaml",
    "config/contracts/contract_prep_targets_2d_single_street.yaml", "config/contracts/contract_prep_targets_2d_multi_street.yaml",
    "executors/exec_prep_origins_res11.py", "executors/exec_prep_targets_1d_line.py",
    "executors/exec_prep_targets_2d_single_street.py", "executors/exec_prep_targets_2d_multi_street.py",
    "core/logic_prep_origins_res11.py", "core/logic_prep_targets_1d_line.py",
    "core/logic_prep_targets_2d_single_street.py", "core/logic_prep_targets_2d_multi_street.py",
    "core/mixins/prep_origins_res11/__init__.py", "core/mixins/prep_origins_res11/mixin_prep_origins_audit.py",
    "core/mixins/prep_targets_1d_line/__init__.py", "core/mixins/prep_targets_1d_line/mixin_prep_targets_1d_audit.py",
    "core/mixins/prep_targets_2d_single_street/__init__.py", "core/mixins/prep_targets_2d_single_street/mixin_prep_targets_2d_single_audit.py",
    "core/mixins/prep_targets_2d_multi_street/__init__.py", "core/mixins/prep_targets_2d_multi_street/mixin_prep_targets_2d_multi_audit.py",
    "core/sql/prep_origins_res11/01_origins_and_res12_map.sql", "core/sql/prep_targets_1d_line/01_targets_1d_onramps_and_intersections.sql",
    "core/sql/prep_targets_2d_single_street/01_poly_perimeter_candidates.sql", "core/sql/prep_targets_2d_single_street/02_single_street_tiers.sql",
    "core/sql/prep_targets_2d_multi_street/01_poly_perimeter_candidates.sql", "core/sql/prep_targets_2d_multi_street/02_multi_street_tiers.sql",
    "docs/ssot/yaml/pipeline/prep_origins_res11.yaml", "docs/ssot/yaml/pipeline/prep_targets_1d_line.yaml",
    "docs/ssot/yaml/pipeline/prep_targets_2d_single_street.yaml", "docs/ssot/yaml/pipeline/prep_targets_2d_multi_street.yaml",
    "config/ini/iso_ingest_overture_transit.ini", "config/ini/iso_build_entity_store.ini", "config/ini/iso_build_entity_clipped_store.ini", "config/ini/iso_filter_entity_store.ini",
    "config/ini/iso_build_road_magnets_res12.ini", "config/ini/iso_snap_facade_entities_res12.ini", "config/ini/iso_compute_local_nuisances_res12.ini",
    "config/contracts/contract_build_entity_store.yaml", "config/contracts/contract_build_entity_clipped_store.yaml", "config/contracts/contract_build_road_magnets_res12.yaml",
    "config/contracts/contract_snap_facade_entities_res12.yaml", "config/contracts/contract_compute_local_nuisances_res12.yaml", "config/csv/build_entity_store_cfg.csv",
    "executors/exec_ingest_overture_transit.py", "executors/exec_build_entity_store.py", "executors/exec_build_entity_clipped_store.py", "executors/exec_filter_entity_store.py",
    "executors/exec_build_road_magnets_res12.py", "executors/exec_snap_facade_entities_res12.py", "executors/exec_compute_local_nuisances_res12.py",
    "core/logic_ingest_overture_transit.py", "core/logic_build_entity_store.py", "core/logic_build_entity_clipped_store.py", "core/logic_filter_entity_store.py",
    "core/logic_build_road_magnets_res12.py", "core/logic_snap_facade_entities_res12.py", "core/logic_compute_local_nuisances_res12.py",
    "core/mixins/ingest_overture_transit/__init__.py", "core/mixins/ingest_overture_transit/mixin_ingest_audit_report.py", "core/mixins/ingest_overture_transit/mixin_ingest_rail_fallback.py", "core/mixins/ingest_overture_transit/mixin_ingest_safe_path.py",
    "core/mixins/build_entity_store/__init__.py", "core/mixins/build_entity_store/mixin_entity_store_audit.py", "core/mixins/build_entity_clipped_store/__init__.py", "core/mixins/build_entity_clipped_store/mixin_clip_worker.py", "core/mixins/build_entity_clipped_store/mixin_clipped_audit.py",
    "core/mixins/filter_entity_store/__init__.py", "core/mixins/filter_entity_store/mixin_filter_2d_audit.py", "core/mixins/build_road_magnets_res12/__init__.py", "core/mixins/build_road_magnets_res12/mixin_road_magnets_audit.py",
    "core/mixins/snap_facade_entities_res12/__init__.py", "core/mixins/snap_facade_entities_res12/mixin_facade_snapping_audit.py", "core/mixins/snap_facade_entities_res12/mixin_facade_snapping_links.py", "core/mixins/compute_local_nuisances_res12/__init__.py", "core/mixins/compute_local_nuisances_res12/mixin_local_nuisances_audit.py",
    "core/sql/ingest_overture_transit/01_standard_gauge_rail_fallback.sql", "core/sql/ingest_overture_transit/02_ingest_audit_probes.sql", "core/sql/build_entity_store/01_line_h3.sql", "core/sql/build_entity_store/02_entity_store_audit.sql",
    "core/sql/build_entity_clipped_store/01_clip_and_dump.sql", "core/sql/build_entity_clipped_store/02_clipped_audit.sql", "core/sql/filter_entity_store/01_dedup_points.sql", "core/sql/filter_entity_store/02_filter_2d_audit.sql",
    "core/sql/build_road_magnets_res12/01_road_topo_and_magnets.sql", "core/sql/build_road_magnets_res12/02_divisions_and_hw_targets.sql", "core/sql/compute_local_nuisances_res12/01_local_nuisances_and_perimeters.sql",
    "core/sql/snap_facade_entities_res12/01_transit_and_land_use_links.sql", "core/sql/snap_facade_entities_res12/02_buildings_addresses_pois_links.sql", "core/sql/snap_facade_entities_res12/03_bosa_3d_and_final_tables.sql",
    "docs/ssot/yaml/pipeline/ingest_overture_transit.yaml", "docs/ssot/yaml/pipeline/build_entity_store.yaml", "docs/ssot/yaml/pipeline/build_entity_clipped_store.yaml", "docs/ssot/yaml/pipeline/filter_entity_store.yaml",
    "docs/ssot/yaml/pipeline/build_road_magnets_res12.yaml", "docs/ssot/yaml/pipeline/snap_facade_entities_res12.yaml", "docs/ssot/yaml/pipeline/compute_local_nuisances_res12.yaml",
)

BASE_MIXIN_SUBDIRS: Tuple[str, ...] = (
    "core/mixins/base_processor",
    "core/mixins/base_mapreduce",
    "executors/mixins/base_executor",
)

TOOL_MIXIN_SUBDIRS: Tuple[str, ...] = (
    "tools/mixins/audit_fractal",
    "tools/mixins/audit_overture",
    "tools/mixins/audit_workspace",
    "tools/mixins/batch_scheduler",
    "tools/mixins/build_transit_baseline",
    "tools/mixins/build_valhalla_isochrones",
    "tools/mixins/capsule_widget",
    "tools/mixins/clean_datalake",
    "tools/mixins/datalake_cockpit",
    "tools/mixins/discover_sources",
    "tools/mixins/export_codebase",
    "tools/mixins/export_validate",
    "tools/mixins/generate_docs",
    "tools/mixins/impact_graph",
    "tools/mixins/inspect_capsule",
    "tools/mixins/manage_pins",
    "tools/mixins/metrics_forecast",
    "tools/mixins/migrate_infra_layout",
    "tools/mixins/om_manager",
    "tools/mixins/overture_admin",
    "tools/mixins/prepare_infra_sources",
    "tools/mixins/reproduce_script",
    "tools/mixins/sandbox_validator",
    "tools/mixins/sync_headers",
    "tools/mixins/toggle_aliases",
)


class StrayScannerMixin:
    """[GLOBAL-ARC-31] & [GLOBAL-ARC-52] Detects and purges legacy files and empty deleted package directories."""

    @staticmethod
    def resolve_expected_mixin_subdirs(config: Optional[Mapping[str, Any]] = None) -> Tuple[str, ...]:
        from config.settings import CONFIG
        from core.utils.utils_dag_routing import get_all_dag_stage_ids

        active_cfg = config if config is not None else CONFIG
        stage_dirs = tuple(f"core/mixins/{sid}" for sid in sorted(get_all_dag_stage_ids(active_cfg)))
        return BASE_MIXIN_SUBDIRS + stage_dirs + TOOL_MIXIN_SUBDIRS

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


EXPECTED_MIXIN_SUBDIRS: Tuple[str, ...] = StrayScannerMixin.resolve_expected_mixin_subdirs()
