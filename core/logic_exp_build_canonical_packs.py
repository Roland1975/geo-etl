# core/logic_exp_build_canonical_packs.py

import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.exp_build_canonical_packs import ExpPacksAuditMixin, ExpPacksWriterMixin
from core.utils.config.exports_catalog_loader import validate_commercial_exports_catalog
from core.utils.config.ssot_footprint_preflight import load_ssot_csv_rows

logger = logging.getLogger(__name__)


class ExpBuildCanonicalPacksProcessor(ExpPacksAuditMixin, ExpPacksWriterMixin, BaseProcessor):
    """
    [REG-EXP-01], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-20], [GLOBAL-ARC-23], [GLOBAL-ARC-25],
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45],
    [GLOBAL-ARC-49], [GLOBAL-ARC-50], [GLOBAL-ARC-51] & [TOOL-AUDIT-00]
    EXPORTS Stage 10 processor: autonomous SPINE QA derivation and 10 canonical commercial packs builder.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def process_canonical_packs(
        self,
        source_tables: Mapping[str, Any],
        release_dir: Path,
        parent_iso_run_dir: Optional[Path] = None,
        reports_out_dir: Optional[Path] = None,
        root_dir: Optional[Path] = None,
        export_ref_fn: Optional[Callable[..., int]] = None,
    ) -> Dict[str, Any]:
        """Builds autonomous SPINE QA + 10 canonical packs partitioned by territory={slug} and verifies all Fail-Fast invariants."""
        base_root = Path(root_dir) if root_dir is not None else Path(".")
        parent_iso_ref = str(self.config["exp_build_canonical_packs.parent_iso_run"]).strip().strip('"').strip("'")
        catalog_version = str(self.config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")
        release_mode = str(self.config["exp_build_canonical_packs.release_mode"]).strip().strip('"').strip("'").upper()
        max_rows_per_file = int(self.config["exp_build_canonical_packs.max_rows_per_file"])
        chunk_threshold_mb = float(self.config["exp_build_canonical_packs.chunk_threshold_mb"])
        poles_halo_km = float(self.config["exp_build_canonical_packs.poles_halo_buffer_km"])
        export_ascii = bool(self.config["exp_build_canonical_packs.export_ascii_reports"])

        for cfg_key in (
            "exp_build_canonical_packs.commercial_territories_cfg_csv",
            "exp_build_canonical_packs.commercial_portal_routing_cfg_csv",
            "exp_build_canonical_packs.commercial_columns_cfg_csv",
            "exp_build_canonical_packs.gtfs_sources_cfg_csv",
            "exp_build_canonical_packs.routing_tuples_cfg_csv",
        ):
            cfg_p = self.resolve_cfg_path(str(self.config[cfg_key]), base_root)
            if not cfg_p.is_file():
                tagged_msg = f"[REG-EXP-01] [GLOBAL-ARC-25] Missing configured SSOT CSV '{cfg_key}': {cfg_p.as_posix()}"
                logger.error(tagged_msg)
                raise FileNotFoundError(tagged_msg)

        catalog = validate_commercial_exports_catalog(root_dir=base_root)
        gtfs_csv = self.resolve_cfg_path(str(self.config["exp_build_canonical_packs.gtfs_sources_cfg_csv"]), base_root)
        gtfs_rows = load_ssot_csv_rows(gtfs_csv.parent)[gtfs_csv.name]
        try:
            self.load_cfg_csv_to_temp_table("exp_build_canonical_packs.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_exp")

            src = {k: (f"read_parquet('{v.as_posix()}')" if isinstance(v, Path) else str(v)) for k, v in source_tables.items()}
            wide_count_expr = src["wide_feature_count_res12"]
            wide_bool_expr = src["wide_feature_bool_res12"]
            magnet_index_expr = src["super_magnet_index"]
            div_lookup_expr = src["ov_division_lookup"]
            div_bridge_expr = src["division_h3_res9_bridge"]
            origin_map_expr = src["ov_origin_res12_to_res11_map"]
            tt_matrix_expr = src["res12_tt_matrix"]
            pyramid_scores_expr = src["magnet_pyramid_scores_res12"]
            elected_poles_expr = src["elected_nms_poles_res11"]
            targets_0d_expr = src["targets_0d_point_res11"]
            targets_1d_expr = src["ov_targets_1d_line_res11"]
            targets_2d_s1_expr = src["ov_targets_2d_single_street"]
            targets_2d_sn_expr = src["ov_targets_2d_multi_street"]

            logger.info(
                "[REG-EXP-01] Stage 10 start: parent=%s mode=%s catalog=%s max_rows=%d chunk_mb=%.1f halo_km=%.1f",
                parent_iso_ref, release_mode, catalog_version, max_rows_per_file, chunk_threshold_mb, poles_halo_km,
            )
            gtfs_exprs = self._compile_gtfs_reach_sql_exprs(wide_count_expr, gtfs_rows)
            pop_cnt = self._populate_orphan_bool_flags(wide_bool_expr, wide_count_expr, magnet_index_expr)
            logger.info("[REG-EXP-01] Populated cells flagged for orphan probe: %d", pop_cnt)

            sql_dir = Path(__file__).resolve().parent / "sql" / "exp_build_canonical_packs"
            sql_01 = self.render_sql(
                (sql_dir / "01_spine_qa_xborder.sql").read_text(encoding="utf-8"),
                div_bridge_expr=div_bridge_expr,
                wide_count_expr=wide_count_expr,
                magnet_index_expr=magnet_index_expr,
                div_lookup_expr=div_lookup_expr,
                tt_matrix_expr=tt_matrix_expr,
                targets_0d_expr=targets_0d_expr,
                targets_1d_expr=targets_1d_expr,
                targets_2d_s1_expr=targets_2d_s1_expr,
                targets_2d_sn_expr=targets_2d_sn_expr,
                gtfs_surf_expr=gtfs_exprs["gtfs_surf_expr"],
                gtfs_tc_expr=gtfs_exprs["gtfs_tc_expr"],
                gtfs_metro_10m_ped_expr=gtfs_exprs["gtfs_metro_10m_ped_expr"],
                gtfs_tram_10m_ped_expr=gtfs_exprs["gtfs_tram_10m_ped_expr"],
                gtfs_rail_15m_ped_expr=gtfs_exprs["gtfs_rail_15m_ped_expr"],
                gtfs_rail_30m_auto_expr=gtfs_exprs["gtfs_rail_30m_auto_expr"],
                gtfs_bus_10m_ped_expr=gtfs_exprs["gtfs_bus_10m_ped_expr"],
                gtfs_distinct_ops_10m_walk_expr=gtfs_exprs["gtfs_distinct_ops_10m_walk_expr"],
            )
            self.conn.execute(sql_01)
            self.conn.execute(
                "DROP TABLE IF EXISTS tmp_exp_pop_flags; DROP TABLE IF EXISTS tmp_exp_r8_countries; "
                "DROP TABLE IF EXISTS tmp_exp_tgrid; DROP TABLE IF EXISTS tmp_exp_spatial_orphans;"
            )

            sql_02 = self.render_sql(
                (sql_dir / "02_export_blocks.sql").read_text(encoding="utf-8"),
                magnet_index_expr=magnet_index_expr,
                wide_count_expr=wide_count_expr,
                wide_bool_expr=wide_bool_expr,
                origin_map_expr=origin_map_expr,
                tt_matrix_expr=tt_matrix_expr,
                pyramid_scores_expr=pyramid_scores_expr,
                elected_poles_expr=elected_poles_expr,
                out_pack_spine="v_exp_pack_spine_res12",
                out_pack_local="v_exp_pack_local_res12",
                out_pack_magnets_bool="v_exp_pack_magnets_res12_bool",
                out_pack_magnets_pro="v_exp_pack_magnets_res12_pro",
                out_pack_magnets_ent="v_exp_pack_magnets_res12_ent",
                out_pack_poles_hierarchy="v_exp_pack_poles_hierarchy_res12",
                out_poles_ref="v_exp_poles_hierarchy_ref",
                out_pack_gtfs_bool="v_exp_pack_gtfs_tt_res12_bool",
                out_pack_gtfs_mob="v_exp_pack_gtfs_tt_res12_mob",
                out_pack_gtfs_full="v_exp_pack_gtfs_tt_res12_full",
            )
            self.conn.execute(sql_02)

            exported_records = self.export_all_territory_packs(
                release_dir=Path(release_dir),
                territories_cfg=catalog["territories"],
                columns_cfg=catalog["columns"],
                catalog_version=catalog_version,
                max_rows_per_file=max_rows_per_file,
                chunk_threshold_mb=chunk_threshold_mb,
                poles_halo_km=poles_halo_km,
                export_ref_fn=export_ref_fn,
            )
            spine_stats = self.assert_spine_and_packs_invariants(
                wide_count_expr=wide_count_expr,
                magnet_index_expr=magnet_index_expr,
                parent_iso_run_dir=parent_iso_run_dir,
                exported_records=exported_records,
                catalog_version=catalog_version,
            )
            reports: List[Path] = []
            if export_ascii and reports_out_dir is not None:
                reports = self.generate_canonical_packs_audit_report(
                    Path(reports_out_dir) / "reports", spine_stats, exported_records
                )
        finally:
            self.conn.execute(
                "DROP TABLE IF EXISTS tmp_exp_r8_countries; DROP TABLE IF EXISTS tmp_exp_gtfs_reach; "
                "DROP TABLE IF EXISTS tmp_exp_tgrid; DROP TABLE IF EXISTS tmp_exp_pop_flags; "
                "DROP TABLE IF EXISTS tmp_exp_spatial_orphans; DROP TABLE IF EXISTS tmp_exp_spine_qa; "
                "DROP TABLE IF EXISTS tmp_exp_poles_src; DROP TABLE IF EXISTS tmp_exp_chunk_keys; "
                "DROP TABLE IF EXISTS tmp_cfg_routing_tuples_exp;"
            )
        return {
            "exported_records": exported_records,
            "exported_files": [Path(r["path"]) for r in exported_records],
            "spine_stats": spine_stats,
            "reports": reports,
        }
