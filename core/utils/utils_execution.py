# core/utils/utils_execution.py

from core.telemetry_docker import (
    _ensure_telemetry_daemon,
    format_dual_docker_telemetry,
    format_stage_initial_telemetry,
    format_stage_summary_telemetry,
    init_telemetry_db,
    record_heartbeat_parquet,
    reset_docker_peaks,
)
from core.utils.dag.dag_dep_resolver import (
    resolve_dependencies,
    trigger_continuous_audits,
)
from core.utils.dag.dag_stage_paths import get_stage_dir_name, get_stage_run_dir
from core.utils.execution.exec_batch_runner import (
    call_valhalla_matrix_batch,
    execute_concurrent_batch,
    get_thread_valhalla_session,
    write_valhalla_chunk_parquet,
)
from core.utils.execution.exec_gtfs_profiles import (
    compute_gtfs_bundle_fingerprint,
    load_gtfs_profiles_cfg,
    load_gtfs_prune_polygons_cfg,
    resolve_active_gtfs_profile,
)
from core.utils.execution.exec_infra_locks import (
    infra_swap_lock,
    resolve_infra_swap_lock_path,
    valhalla_cache_write_lock,
)
from core.utils.execution.exec_overture_locks import (
    overture_swap_lock,
    resolve_active_overture_release,
    resolve_overture_manifest_path,
    resolve_overture_swap_lock_path,
)
from core.utils.execution.exec_perf_logger import (
    get_max_threads,
    heartbeat_monitor,
    log_perf,
)
from core.utils.execution.exec_progress_tracker import ProgressTracker
from core.utils.execution.exec_valhalla_cache import (
    compute_valhalla_graph_fingerprint,
    prune_valhalla_cache,
    resolve_valhalla_cache_paths,
    write_valhalla_cache_manifest,
)
from core.utils.execution.exec_valhalla_cache_sql import (
    bind_cached_edges_view,
    coalesce_valhalla_r7_tasks,
    split_edge_cache_delta,
    upsert_edge_cache_atomic,
)
from core.utils.execution.exec_valhalla_h3_coverage import (
    compute_profile_required_h3_res6,
    compute_toi_required_h3_res6,
    parse_pinned_res6_scope,
    resolve_profile_polygon_wkt,
)
from core.utils.execution.exec_valhalla_h3_partitions import (
    build_h3_res6_tile_origins,
    compute_required_h3_res6,
    list_h3_res6_partitions,
    resolve_partition_parquet_expr,
)
from core.utils.execution.exec_valhalla_habitable_index import (
    init_polyfill_worker_threads,
    preload_habitable_origins_by_res6,
    spawn_thread_cap_env,
    terminate_spawn_pool_workers,
)
from core.utils.execution.exec_valhalla_isochrone_mask import (
    apply_sparse_isochrone_prefilter,
    build_sparse_delta_items_from_view,
    load_valhalla_routing_profiles_csv,
    resolve_isochrones_res9_mask_info,
)
from core.utils.execution.exec_valhalla_manifest_refs import (
    format_h3_res6_partition_filename,
    resolve_protected_valhalla_tiles_hashes,
    resolve_valhalla_cache_dir_names,
)
from core.utils.execution.exec_valhalla_probe_cache import (
    fetch_valhalla_block_batches,
    finalize_valhalla_edge_cache_view,
    split_probe_cache_delta,
    upsert_probe_cache_atomic,
)
from core.utils.execution.exec_valhalla_v3_layout import (
    compute_osm_graph_fingerprint,
    format_h3_res6_v3_partition_filename,
    resolve_valhalla_v3_cache_paths,
    write_valhalla_v3_manifests_atomic,
)
from core.utils.execution.exec_wide12_radial_borders import (
    compute_effective_radial_delta_max,
    export_tier_border_parquets,
    finalize_tier_border_parquets,
    query_tier_border_window_deltas,
)

__all__ = [
    "_ensure_telemetry_daemon",
    "reset_docker_peaks",
    "format_dual_docker_telemetry",
    "init_telemetry_db",
    "record_heartbeat_parquet",
    "format_stage_initial_telemetry",
    "format_stage_summary_telemetry",
    "ProgressTracker",
    "log_perf",
    "heartbeat_monitor",
    "execute_concurrent_batch",
    "get_thread_valhalla_session",
    "write_valhalla_chunk_parquet",
    "call_valhalla_matrix_batch",
    "load_gtfs_prune_polygons_cfg",
    "load_gtfs_profiles_cfg",
    "resolve_active_gtfs_profile",
    "compute_gtfs_bundle_fingerprint",
    "resolve_infra_swap_lock_path",
    "infra_swap_lock",
    "valhalla_cache_write_lock",
    "resolve_overture_swap_lock_path",
    "overture_swap_lock",
    "resolve_overture_manifest_path",
    "resolve_active_overture_release",
    "compute_valhalla_graph_fingerprint",
    "resolve_valhalla_cache_paths",
    "write_valhalla_cache_manifest",
    "prune_valhalla_cache",
    "format_h3_res6_partition_filename",
    "resolve_protected_valhalla_tiles_hashes",
    "resolve_valhalla_cache_dir_names",
    "split_edge_cache_delta",
    "coalesce_valhalla_r7_tasks",
    "upsert_edge_cache_atomic",
    "bind_cached_edges_view",
    "resolve_profile_polygon_wkt",
    "compute_profile_required_h3_res6",
    "compute_toi_required_h3_res6",
    "parse_pinned_res6_scope",
    "build_h3_res6_tile_origins",
    "compute_required_h3_res6",
    "list_h3_res6_partitions",
    "resolve_partition_parquet_expr",
    "preload_habitable_origins_by_res6",
    "spawn_thread_cap_env",
    "init_polyfill_worker_threads",
    "terminate_spawn_pool_workers",
    "load_valhalla_routing_profiles_csv",
    "resolve_isochrones_res9_mask_info",
    "apply_sparse_isochrone_prefilter",
    "build_sparse_delta_items_from_view",
    "fetch_valhalla_block_batches",
    "finalize_valhalla_edge_cache_view",
    "split_probe_cache_delta",
    "upsert_probe_cache_atomic",
    "compute_osm_graph_fingerprint",
    "resolve_valhalla_v3_cache_paths",
    "format_h3_res6_v3_partition_filename",
    "write_valhalla_v3_manifests_atomic",
    "compute_effective_radial_delta_max",
    "export_tier_border_parquets",
    "finalize_tier_border_parquets",
    "query_tier_border_window_deltas",
    "get_max_threads",
    "get_stage_dir_name",
    "get_stage_run_dir",
    "resolve_dependencies",
    "trigger_continuous_audits",
]
