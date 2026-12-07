# core/logic_infra_build_transit_probes.py

import logging, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import duckdb, pyarrow as pa

from core.base_processor import BaseProcessor
from core.logic_infra_build_routing_pillars import InfraBuildRoutingPillarsProcessor
from core.udfs.udfs_spatial import _H3_PARENT_MACRO_SQL
from core.utils.dag.infra_pillars_guard import compute_infra_routing_cfg_hash
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from core.utils.utils_execution import log_perf
from core.utils.utils_stats import format_ascii_table

logger = logging.getLogger(__name__)
_SQL_DIR = Path("core/sql/infra_build_transit_probes")
_STAGE_ID = "infra_build_transit_probes"
_PILLARS_STAGE_ID = "infra_build_routing_pillars"
_PROBE_MAX_TT_SEC, _HUB_MIN_DIST_M, _STOP_ACCESS_GRID_M = 7200, 500.0, 3000.0
_OFFSET_WALK_MPS, _OFFSET_AUTO_MPS = 1.33, 9.70
_TRANSIT_WAIT_SEC, _TRANSIT_RAIL_MPS, _TRANSIT_BUS_MPS = 180.0, 6.5, 4.8
_TRANSIT_FB_WALK_SEC, _PROBE_FB_TT_SEC = 300.0, 900
__all__ = ["InfraBuildTransitProbesProcessor"]


class InfraBuildTransitProbesProcessor(BaseProcessor):
    """[REG-VAL-06], [REG-VAL-11], [GLOBAL-ARC-10], [GLOBAL-ARC-20], [GLOBAL-ARC-25], [GLOBAL-ARC-27],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-49], [GLOBAL-ARC-51], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    INFRA Stage 55: Intrinsic block_res8 -> parent_res9 transit probes guided by iso_transit(60m) & manifest publish."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)
        mem_k = f"{_STAGE_ID}.probes_memory_limit_gb" if f"{_STAGE_ID}.probes_memory_limit_gb" in self.config else f"{_PILLARS_STAGE_ID}.pillars_memory_limit_gb"
        self.probes_memory_limit_gb: int = max(1, int(self.config[mem_k]))
        self.conn.execute(f"SET memory_limit = '{self.probes_memory_limit_gb}GB'")

    def publish_stage50_infra_manifest(
        self, v3_paths: Dict[str, Any], lineage_hashes: Dict[str, str], run_id: str,
        overture_release: str, overture_dataset: str, stage_id: str = _STAGE_ID,
    ) -> Dict[str, Any]:
        """[REG-VAL-11] [GLOBAL-ARC-52] Delegates atomic infra_manifest.json publication with Stage 55 prune switch."""
        return InfraBuildRoutingPillarsProcessor.publish_stage50_infra_manifest(
            self, v3_paths=v3_paths, lineage_hashes=lineage_hashes, run_id=run_id,
            overture_release=overture_release, overture_dataset=overture_dataset, stage_id=stage_id,
        )

    def _prepare_probe_inputs(
        self, ov_routing_exprs: Dict[str, str], targets_0d_transit_expr: str, elected_nms_poles_infra_expr: str,
    ) -> None:
        """[REG-VAL-06] [REG-VAL-11] [GLOBAL-ARC-49] Loads Stage 55 CSVs, origins, radii & hub macro targets."""
        self.conn.execute(_H3_PARENT_MACRO_SQL)
        self.load_cfg_csv_to_temp_table(f"{_PILLARS_STAGE_ID}.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples")
        self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_cfg_routing_tuples_36 AS SELECT * FROM tmp_cfg_routing_tuples")
        self.load_cfg_csv_to_temp_table(f"{_PILLARS_STAGE_ID}.road_magnets_cfg_csv", "tmp_cfg_road_magnets_36")
        orig_expr = ov_routing_exprs["ov_origins_res11"]
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_infra_all_origins AS "
            "SELECT origin_res11::BIGINT AS origin_res11, COALESCE(NULLIF(h3_res9, 0), h3_to_parent_macro(origin_res11, 9))::BIGINT AS h3_res9, "
            "COALESCE(NULLIF(h3_res8, 0), h3_to_parent_macro(origin_res11, 8))::BIGINT AS block_res8, h3_to_parent_macro(origin_res11, 6)::BIGINT AS h3_res6, "
            "road_class::VARCHAR AS road_class, flow_direction::VARCHAR AS flow_direction, is_true_intersection::BOOLEAN AS is_true_intersection, "
            f"n_child_res12::SMALLINT AS n_child_res12, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {orig_expr} "
            "WHERE origin_res11 IS NOT NULL AND origin_res11 > 0"
        )
        rare_radii = [float(x) for x in self.config[f"{_PILLARS_STAGE_ID}.macro_rare_radii_m"]]
        if len(rare_radii) != 3 or any(r <= 0 for r in rare_radii):
            logger.error(f"[REG-VAL-11] [GLOBAL-ARC-25] macro_rare_radii_m must have 3 positive radii, got {rare_radii}.")
            raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-25] macro_rare_radii_m must have 3 positive radii, got {rare_radii}.")
        self.conn.register("v_stage55_radii", pa.Table.from_pydict({"tier_idx": pa.array([1, 2, 3], type=pa.int32()), "radius_m": pa.array(rare_radii, type=pa.float64())}))
        try:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_infra_macro_radii AS SELECT * FROM v_stage55_radii")
        finally:
            self.conn.unregister("v_stage55_radii")
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_infra_macro_all_targets AS WITH raw_u AS ("
            f"SELECT entity_id::VARCHAR AS entity_id, tuple_slug::VARCHAR AS tuple_slug, target_res11::BIGINT AS target_res11, x_3812::DOUBLE AS x_3812, y_3812::DOUBLE AS y_3812, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM {ov_routing_exprs['targets_0d_overture_res11']} "
            f"UNION ALL SELECT entity_id::VARCHAR, tuple_slug::VARCHAR, target_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {targets_0d_transit_expr} "
            f"UNION ALL SELECT entity_id::VARCHAR, tuple_slug::VARCHAR, target_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {ov_routing_exprs['ov_targets_1d_line_res11']} "
            f"UNION ALL SELECT entity_id::VARCHAR, tuple_slug::VARCHAR, anchor_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {ov_routing_exprs['ov_targets_2d_single_street']} "
            f"UNION ALL SELECT entity_id::VARCHAR, tuple_slug::VARCHAR, anchor_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {ov_routing_exprs['ov_targets_2d_multi_street']} "
            f"UNION ALL SELECT pole_id::VARCHAR, pole_stratum_slug::VARCHAR, target_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {ov_routing_exprs['ov_elected_nms_poles_res11']} "
            f"UNION ALL SELECT pole_id::VARCHAR, pole_stratum_slug::VARCHAR, target_res11::BIGINT, x_3812::DOUBLE, y_3812::DOUBLE, lon::DOUBLE, lat::DOUBLE FROM {elected_nms_poles_infra_expr}) "
            "SELECT u.entity_id, TRIM(cfg.quota_group_slug)::VARCHAR AS quota_group_slug, u.target_res11, h3_to_parent_macro(u.target_res11, 9)::BIGINT AS target_res9, h3_to_parent_macro(u.target_res11, 6)::BIGINT AS h3_res6, FALSE::BOOLEAN AS is_dense_grp, "
            "FIRST(u.x_3812 ORDER BY u.entity_id ASC)::DOUBLE AS x_3812, FIRST(u.y_3812 ORDER BY u.entity_id ASC)::DOUBLE AS y_3812, FIRST(u.lon ORDER BY u.entity_id ASC)::DOUBLE AS lon, FIRST(u.lat ORDER BY u.entity_id ASC)::DOUBLE AS lat, "
            "MAX(CAST(TRIM(cfg.knn_quota) AS INTEGER))::INTEGER AS knn_quota, MAX(CAST(TRIM(cfg.knn_safety_margin) AS INTEGER))::INTEGER AS knn_safety_margin, FALSE::BOOLEAN AS elig_walk, FALSE::BOOLEAN AS elig_bike, TRUE::BOOLEAN AS elig_auto "
            "FROM raw_u u JOIN tmp_cfg_routing_tuples_36 cfg ON u.tuple_slug = TRIM(cfg.tuple_slug) "
            "WHERE LOWER(TRIM(cfg.enabled)) = 'true' AND LOWER(TRIM(cfg.is_macro_regional_target)) = 'true' AND TRIM(cfg.routing_stratum) IN ('STRATUM_0_DISCRETE_POLE', 'STRATUM_3_CATCHMENT_R9') "
            "AND CAST(TRIM(cfg.knn_quota) AS INTEGER) > 0 AND TRIM(cfg.quota_group_slug) IN ('nms_n3_urban_core_hub', 'sncb_rail') AND u.target_res11 > 0 GROUP BY 1, 2, 3, 4, 5, 6"
        )

    def generate_infra_probes_audit_report(self, out_dir: Path, summary: Dict[str, Any]) -> Tuple[Path, Path]:
        """[REG-VAL-06] [REG-VAL-11] [TOOL-AUDIT-00] Emits audit_infra_transit_probes.parquet & Stage 55 ASCII report."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq, report_txt = reports_dir / "audit_infra_transit_probes.parquet", reports_dir / "01_report_infra_transit_probes.txt"
        pr = summary["probes"]
        self.export_audit_parquet(
            f"SELECT 'transit_probes_res9_cache'::VARCHAR AS artifact, {int(pr['complete_tiles'])}::BIGINT AS complete_tiles, "
            f"{int(pr['required_tiles'])}::BIGINT AS required_tiles, {int(pr['sentinels'])}::BIGINT AS sentinels, "
            f"{int(pr['skipped_tiles'])}::BIGINT AS skipped_tiles, {int(pr['http_reqs'])}::BIGINT AS http_reqs, "
            f"{int(pr['macro_auto_reused'])}::BIGINT AS macro_auto_reused, {int(pr['iso60_shortcircuited'])}::BIGINT AS iso60_shortcircuited, "
            f"{int(pr['total_rows'])}::BIGINT AS total_rows, {float(pr['max_tt_transit_s']):.2f}::DOUBLE AS max_tt_transit_s, "
            f"{int(pr['extreme_ratio_cnt'])}::BIGINT AS extreme_ratio_cnt",
            audit_pq,
        )
        t1_rows: List[Tuple[str, ...]] = [(
            "transit_probes_res9_cache", f"{pr['complete_tiles']}/{pr['required_tiles']}", f"{pr['sentinels']:,}",
            f"{pr['skipped_tiles']:,}", f"{pr['macro_auto_reused']:,}", f"{pr['iso60_shortcircuited']:,}",
            f"{pr['http_reqs']:,}", f"{pr['total_rows']:,}",
        )]
        all_comp = pr["complete_tiles"] == pr["required_tiles"]
        pr_ok = float(pr["max_tt_transit_s"]) <= 7200.0 and int(pr["extreme_ratio_cnt"]) == 0
        probes: List[Tuple[str, ...]] = [
            ("PROBE_COMPLETE_N_OF_N", f"probes={pr['complete_tiles']}/{pr['required_tiles']} | sentinels={pr['sentinels']} | skipped={pr['skipped_tiles']}", "OK" if all_comp else "WARN"),
            ("PROBE_TRANSIT_VS_AUTO_HUB_RATIO", f"max_tt_transit_s={pr['max_tt_transit_s']:.1f}s | extreme_ratio_cnt(>50x)={pr['extreme_ratio_cnt']} | macro_auto_reused={pr['macro_auto_reused']} | iso60_shortcircuited={pr['iso60_shortcircuited']}", "OK" if pr_ok else "WARN"),
            ("PROBE_LINEAGE_HASHES", f"osm={summary['osm_graph_hash']} | orig={summary['overture_origins_hash']} | tgt={summary['overture_targets_hash']} | rcfg={summary['routing_cfg_hash']}", "OK"),
            ("PROBE_MEMORY_CAP", f"probes_memory_limit_gb={summary['memory_limit_gb']}GB | elapsed={summary['elapsed_s']:.2f}s", "OK"),
        ]
        report_txt.write_text("\n".join([
            "=" * 115, "REPORT 01 — INFRA STAGE 55 INTRINSIC TRANSIT PROBES (ISO_TRANSIT 60M) & MANIFEST PUBLISH", "=" * 115, "",
            "--- TABLE 1: PROFILE-SCOPED TRANSIT PROBES H3 RES 6 COVERAGE & INCREMENTAL CACHE ---",
            format_ascii_table(("Probe_Cache", "Complete", "Sentinels", "Idemp_Skip", "Macro_Reused", "Iso60_Short", "HTTP_Reqs", "Total_Rows"), t1_rows), "",
            "--- TABLE 2: STAGE 55 BLINDSPOT PROBES ---", format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), probes), "",
        ]), encoding="utf-8")
        return audit_pq, report_txt

    def process_build_transit_probes(
        self, ov_routing_exprs: Dict[str, str], targets_0d_transit_expr: str, elected_nms_poles_infra_expr: str,
        lineage_hashes: Dict[str, str], required_tiles: Optional[Sequence[str]] = None, reports_out_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """[REG-VAL-06] [REG-VAL-11] Orchestrates Stage 55 intrinsic block_res8 -> parent_res9 transit probes."""
        t0, c = time.time(), self.config
        v3_paths = resolve_valhalla_v3_cache_paths(c)
        routing_cfg_hash = compute_infra_routing_cfg_hash(c)
        eff_hashes = {
            "overture_origins_hash": str(lineage_hashes["overture_origins_hash"]),
            "overture_targets_hash": str(lineage_hashes["overture_targets_hash"]),
            "routing_cfg_hash": routing_cfg_hash,
        }
        req_tiles = sorted(set(required_tiles)) if required_tiles is not None else compute_toi_required_h3_res6(c)
        orig_expr = ov_routing_exprs["ov_origins_res11"]
        if int((self.conn.execute(f"SELECT COUNT(*) FROM {orig_expr}").fetchone() or (0,))[0]) == 0:
            pr_stats, _, pr_paths = InfraBuildRoutingPillarsProcessor.compile_transit_probes_waves(self, v3_paths, req_tiles, eff_hashes, targets_0d_transit_expr, empty_mode=True, stage_id=_STAGE_ID)
            summary: Dict[str, Any] = {
                "v3_paths": v3_paths, "lineage_hashes": eff_hashes, "osm_graph_hash": v3_paths["osm_graph_hash"], **eff_hashes,
                "probes": pr_stats, "validated_partitions": pr_paths, "memory_limit_gb": self.probes_memory_limit_gb, "elapsed_s": round(time.time() - t0, 2),
            }
            if reports_out_dir is not None and bool(c[f"{_STAGE_ID}.export_ascii_reports"]):
                self.generate_infra_probes_audit_report(reports_out_dir, summary)
            return summary

        try:
            self._prepare_probe_inputs(ov_routing_exprs, targets_0d_transit_expr, elected_nms_poles_infra_expr)
            max_tt = min(int(c["global.valhalla_max_stored_tt_sec"]), _PROBE_MAX_TT_SEC)
            sql_rendered = self.render_sql(
                (_SQL_DIR / "01_transit_probes_iso60.sql").read_text(encoding="utf-8"),
                point_fallback_buffer_m=_HUB_MIN_DIST_M, out_targets_0d_table=targets_0d_transit_expr, stop_access_grid_m=_STOP_ACCESS_GRID_M,
                offset_walk_mps=_OFFSET_WALK_MPS, offset_auto_mps=_OFFSET_AUTO_MPS, transit_fallback_walk_sec=_TRANSIT_FB_WALK_SEC,
                transit_wait_penalty_sec=_TRANSIT_WAIT_SEC, transit_tram_rail_speed_mps=_TRANSIT_RAIL_MPS, transit_bus_speed_mps=_TRANSIT_BUS_MPS,
                probe_fallback_tt_sec=_PROBE_FB_TT_SEC, max_stored_tt_sec=max_tt,
            )
            pr_stats, _, pr_paths = InfraBuildRoutingPillarsProcessor.compile_transit_probes_waves(
                self, v3_paths, req_tiles, eff_hashes, targets_0d_transit_expr, rendered_sql=sql_rendered, stage_id=_STAGE_ID,
            )
        finally:
            self.conn.execute(
                "DROP TABLE IF EXISTS tmp_infra_macro_all_targets; DROP TABLE IF EXISTS tmp_infra_macro_radii; "
                "DROP TABLE IF EXISTS tmp_infra_all_origins; DROP TABLE IF EXISTS tmp_infra_wave_origins; "
                "DROP TABLE IF EXISTS tmp_infra_wave_probes_final"
            )
        log_perf("55.1 Intrinsic Transit Probes iso_transit(60m) Waves", t0, _STAGE_ID, conn=self.conn)
        summary = {
            "v3_paths": v3_paths, "lineage_hashes": eff_hashes, "osm_graph_hash": v3_paths["osm_graph_hash"], **eff_hashes,
            "probes": pr_stats, "validated_partitions": pr_paths, "memory_limit_gb": self.probes_memory_limit_gb, "elapsed_s": round(time.time() - t0, 2),
        }
        if reports_out_dir is not None and bool(c[f"{_STAGE_ID}.export_ascii_reports"]):
            self.generate_infra_probes_audit_report(reports_out_dir, summary)
        return summary
