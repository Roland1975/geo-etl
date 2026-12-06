# executors/exec_build_daas_index_res12.py

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.geometry.halo_envelope import compute_halo_bbox, load_perimeter_spec
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildDaasIndexRes12Executor(BaseExecutor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [GLOBAL-ARC-50]
    DAG Stage 21: 3D BOSA Cascade, Commercial Brands, 24 DaaS Variables & 63-Column Super Magnet Index.
    """

    def _discover_daas_index_inputs(
        self,
    ) -> Tuple[
        Optional[str], Optional[str], Optional[str], Optional[str],
        Optional[str], Optional[str], Optional[str], Dict[str, str],
    ]:
        """1. Resolves OVERTURE v3 derived/morphology, Stage 15 GTFS enrichment, and BBOX-pruned raw Overture tables."""
        gtfs_feat = self._resolve_pq("enrich_gtfs_layer_res12", "gtfs_magnet_features.parquet")
        gtfs_nuis = self._resolve_pq("enrich_gtfs_layer_res12", "gtfs_magnet_nuisances_res12.parquet")
        road_mags = self.resolve_overture_v3_expr("ov_road_magnets_res12.parquet", subdir="morphology", scope="toi")
        ov_bosa = self.resolve_overture_v3_expr("ov_magnet_bosa_stats_res12.parquet", subdir="morphology", scope="toi")
        ov_nuis = self.resolve_overture_v3_expr("ov_magnet_nuisances_res12.parquet", subdir="morphology", scope="toi")
        mag_feats = self.resolve_overture_v3_expr("ov_super_magnet_features.parquet", subdir="morphology", scope="halo", extra_expr=gtfs_feat)
        bld_3d = self.resolve_overture_v3_expr("ov_building_3d_bosa_res12.parquet", subdir="morphology", scope="halo")

        if ov_bosa and gtfs_nuis:
            mag_stats: Optional[str] = (
                f"(SELECT o.*, COALESCE(g.n_stops, 0)::SMALLINT AS n_stops, COALESCE(g.n_routes, 0)::SMALLINT AS n_routes, "
                f"COALESCE(g.has_tram, FALSE)::BOOLEAN AS has_tram, COALESCE(g.has_bus, FALSE)::BOOLEAN AS has_bus "
                f"FROM {ov_bosa} o LEFT JOIN {gtfs_nuis} g ON o.h3_res12 = g.h3_res12)"
            )
        elif ov_bosa:
            mag_stats = f"(SELECT o.*, 0::SMALLINT AS n_stops, 0::SMALLINT AS n_routes, FALSE::BOOLEAN AS has_tram, FALSE::BOOLEAN AS has_bus FROM {ov_bosa} o)"
        else:
            mag_stats = None

        if ov_nuis and gtfs_nuis:
            mag_nuis: Optional[str] = (
                f"(SELECT o.magnet_id, o.h3_res12, o.h3_res9, o.h3_res8, o.dist_motorway_track_m, o.dist_primary_track_m, "
                f"g.dist_rail_track_m, g.dist_tram_track_m, g.dist_bus_route_m, o.dist_industrial_m, o.dist_nightlife_m, "
                f"o.dist_park_perim_m, o.dist_campus_perim_m, o.dist_aerodrome_perim_m "
                f"FROM {ov_nuis} o LEFT JOIN {gtfs_nuis} g ON o.h3_res12 = g.h3_res12)"
            )
        elif ov_nuis:
            mag_nuis = (
                f"(SELECT o.magnet_id, o.h3_res12, o.h3_res9, o.h3_res8, o.dist_motorway_track_m, o.dist_primary_track_m, "
                f"NULL::DOUBLE AS dist_rail_track_m, NULL::DOUBLE AS dist_tram_track_m, NULL::DOUBLE AS dist_bus_route_m, "
                f"o.dist_industrial_m, o.dist_nightlife_m, o.dist_park_perim_m, o.dist_campus_perim_m, o.dist_aerodrome_perim_m FROM {ov_nuis} o)"
            )
        else:
            mag_nuis = None

        clip_road: Optional[str] = None
        flt_tables: Dict[str, str] = {}
        if "global.overture_base_dir" in self.config and ("global.overture_source_dataset" in self.config or "ingest_overture_transit.overture_source_dataset" in self.config):
            ov_base_raw = Path(str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'"))
            ov_base = ov_base_raw if ov_base_raw.is_absolute() else (self.resolve_workspace_root() / ov_base_raw)
            ds_k = "global.overture_source_dataset" if "global.overture_source_dataset" in self.config else "ingest_overture_transit.overture_source_dataset"
            ov_ds = str(self.config[ds_k]).strip().strip('"').strip("'")
            active_toi = str(self.config["global.active_toi"]).strip().strip('"').strip("'") if "global.active_toi" in self.config else ""
            try:
                ov_rel = resolve_active_overture_release(self.config)
            except (FileNotFoundError, KeyError, ValueError):
                ov_rel = ""
            if ov_rel:
                if not (ov_base / ov_rel / ov_ds).is_dir() and active_toi and (ov_base / ov_rel / active_toi).is_dir():
                    ov_ds = active_toi
                ds_dir = ov_base / ov_rel / ov_ds
                bbox_where = ""
                if active_toi:
                    spec = load_perimeter_spec(self.config, active_toi, require_enabled=False)
                    raw_bb = list(self.config[f"global.toi_{active_toi}"]) if f"global.toi_{active_toi}" in self.config else (list(spec["bbox"]) if spec is not None else [])
                    if len(raw_bb) == 4:
                        halo_km = float(spec["halo_buffer_km"]) if spec is not None else float(self.config["global.halo_buffer_km"])
                        hbb = compute_halo_bbox(raw_bb, max(halo_km, 2.0))
                        bbox_where = f" WHERE bbox.xmax >= {hbb[0]} AND bbox.xmin <= {hbb[2]} AND bbox.ymax >= {hbb[1]} AND bbox.ymin <= {hbb[3]}"
                for sch in ("transportation_segment", "base_land_use", "places_place"):
                    raw_p = ds_dir / f"raw_{sch}_{ov_ds}.parquet"
                    if raw_p.is_file():
                        esc = raw_p.as_posix().replace("'", "''")
                        expr = f"(SELECT * FROM read_parquet('{esc}', hive_partitioning=false){bbox_where})"
                        if sch == "transportation_segment":
                            clip_road = expr
                        else:
                            flt_tables[sch] = expr
        return road_mags, mag_stats, mag_feats, bld_3d, mag_nuis, clip_road, None, flt_tables

    def execute(self) -> None:
        """1. Runs BuildDaasIndexRes12Processor and exports/validates super_magnet_index.parquet."""
        logger.info(f"Starting Executor: Build DaaS Index Res 12 & Super Magnet Index under stage '{self.dag_id}'.")
        self.require_config_keys(
            "daas_variables_cfg_csv",
            "brands_affluence_cfg_csv",
            "filter_entity_store_cfg_csv",
            "building_3d_rules_cfg_csv",
            "road_magnets_cfg_csv",
        )

        (
            road_mags,
            mag_stats,
            mag_feats,
            bld_3d,
            mag_nuis,
            clip_road,
            ent_bld,
            flt_tables,
        ) = self._discover_daas_index_inputs()

        t_idx = "out_super_magnet_index"
        pq_idx = self.out_dir / "super_magnet_index.parquet"

        with self.managed_processor(BuildDaasIndexRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_daas_index_res12(
                road_mags,
                mag_stats,
                mag_feats,
                bld_3d,
                mag_nuis,
                clip_road,
                ent_bld,
                flt_tables,
                t_idx,
                reports_out_dir=self.out_dir,
            )
            c_idx = self.export_and_validate(
                conn,
                t_idx,
                pq_idx,
                ParquetContractValidator.get_super_magnet_index_contract(metric_crs=proc.metric_crs),
                rule_tag="[REG-SUPER-01]",
                require_misc=False,
                order_by="h3_res12",
                strict_row_group=True,
            )
            logger.info(
                f"Successfully built DaaS Index Res 12 -> \033[1;92m{c_idx}\033[0m super magnets (63 cols) "
                f"& \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
        self.finalize_audits(glob_pattern="*.parquet", audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildDaasIndexRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
