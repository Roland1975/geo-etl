# executors/exec_overture_build_morphology_store.py

from functools import partial
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.logic_overture_build_division_store import OvertureDivisionStoreProcessor
from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import overture_swap_lock, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)

_OUT_TABLES: Dict[str, str] = {
    "ov_road_topology_res12": "ov_topo",
    "ov_road_magnets_res12": "ov_mag",
    "ov_building_3d_bosa_res12": "ov_b3d",
    "ov_division_lookup": "ov_div",
    "ov_highway_access_targets": "ov_hw",
    "ov_super_magnet_features": "ov_feat",
    "ov_magnet_bosa_stats_res12": "ov_stats",
    "ov_magnet_nuisances_res12": "ov_nuis",
}


class OvertureBuildMorphologyStoreExecutor(BaseExecutor):
    """
    [REG-GEN-SRC-01], [REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    DAG OVERTURE Stage 50: Overture-only morphology, 0D divisions, 1-M facade snapping, BOSA 3D & 7 nuisances (0 GTFS).
    """

    def _export_phase1_and_drop(
        self, conn: Any, derived_dir: Path, validator: ParquetContractValidator,
        out_tables: Dict[str, str], phase1_meta: Dict[str, Tuple[Path, int]],
    ) -> None:
        """[REG-DL-03] [GLOBAL-ARC-50] Flushes Phase-1 morphology tables to Parquet and drops them before Phase-2."""
        derived_dir.mkdir(parents=True, exist_ok=True)
        p_topo = derived_dir / "ov_road_topology_res12.parquet"
        p_mag = derived_dir / "ov_road_magnets_res12.parquet"
        p_div = derived_dir / "ov_division_lookup.parquet"
        p_hw = derived_dir / "ov_highway_access_targets.parquet"
        phase1_meta["ov_road_topology_res12"] = (p_topo, self.export_and_validate(conn, out_tables["ov_road_topology_res12"], p_topo, validator.get_contract("ov_road_topology_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12, class_prio, segment_id", strict_row_group=True))
        phase1_meta["ov_road_magnets_res12"] = (p_mag, self.export_and_validate(conn, out_tables["ov_road_magnets_res12"], p_mag, validator.get_contract("ov_road_magnets_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True))
        phase1_meta["ov_division_lookup"] = (p_div, self.export_and_validate(conn, out_tables["ov_division_lookup"], p_div, validator.get_contract("ov_division_lookup"), "[REG-DL-03]", require_misc=False, order_by="div_hash_id", strict_row_group=True))
        phase1_meta["ov_highway_access_targets"] = (p_hw, self.export_and_validate(conn, out_tables["ov_highway_access_targets"], p_hw, validator.get_contract("ov_highway_access_targets"), "[REG-DL-03]", require_misc=False, order_by="target_slug, target_res12", strict_row_group=True))
        for cid in ("ov_road_topology_res12", "ov_road_magnets_res12", "ov_division_lookup", "ov_highway_access_targets"):
            conn.execute(f"DROP TABLE IF EXISTS {out_tables[cid]};")

    def execute(self) -> None:
        logger.info(f"Starting Executor: OVERTURE Stage 50 Morphology Store under stage '{self.dag_id}'.")
        self.require_config_keys(
            "road_magnets_cfg_csv",
            "street_lexical_rules_cfg_csv",
            "daas_variables_cfg_csv",
            "filter_entity_store_cfg_csv",
            "facade_snapping_cfg_csv",
            "poi_to_building_cat_cfg_csv",
            "building_3d_rules_cfg_csv",
            "local_nuisances_cfg_csv",
            "road_densify_step_m",
            "true_intersection_max_dist_m",
            "min_unnamed_green_area_m2",
            "gross_area_per_unit_m2",
            "h3_res8_halo_ring_k",
            "morphology_memory_limit_gb",
            "export_ascii_reports",
            "persistent_fallback_dir",
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
            "global.overture_base_dir",
            "global.metric_crs",
            "global.default_country_iso2",
            "global.export_parquet",
        )
        for dep_id in ("overture_build_division_store", "overture_profile_territory_rules"):
            if dep_id in self.inputs_dict:
                logger.info(f"[REG-DL-03] Consuming upstream {dep_id} context: {self.inputs_dict[dep_id].as_posix()}")

        release = str(self.config["overture_fetch_raw.candidate_release"]).strip()
        dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip()
        base_dir = Path(str(self.config["global.overture_base_dir"]).strip())
        target_dir = base_dir / release / dataset
        derived_dir = target_dir / "derived" / "morphology"
        div_dir = target_dir / "derived" / "divisions"

        req_raw: Dict[str, Path] = {
            sk: target_dir / f"raw_{sk}_{dataset}.parquet"
            for sk in ("transportation_segment", "addresses_address", "buildings_building", "base_land_use", "places_place")
        }
        div_bridge_pq = div_dir / "division_h3_res9_bridge.parquet"
        missing = [p for p in (*req_raw.values(), div_bridge_pq) if not p.is_file()]
        if missing:
            raise FileNotFoundError(
                f"[REG-DL-03] Missing mandatory Stage 50 inputs under '{target_dir.as_posix()}': {[p.name for p in missing]}."
            )

        raw_water_pq = target_dir / f"raw_base_water_{dataset}.parquet"
        if raw_water_pq.is_file():
            logger.info(f"[REG-DL-03] Optional base_water present: {raw_water_pq.name}")
        raw_exprs = {sk: f"read_parquet('{p.as_posix()}')" for sk, p in req_raw.items()}
        div_contours: Dict[int, str] = {}
        for lvl, _, out_fname in OvertureDivisionStoreProcessor.resolve_overture_division_level_specs(self.config):
            c_p = div_dir / out_fname
            if c_p.is_file():
                div_contours[lvl] = f"read_parquet('{c_p.as_posix()}')"
        addr_prof_pq = target_dir / "derived" / "profiles" / "address_profile_by_cell.parquet"
        addr_prof_expr: Optional[str] = f"read_parquet('{addr_prof_pq.as_posix()}')" if addr_prof_pq.is_file() else None

        metric_crs = str(self.config["global.metric_crs"])
        mem_gb = int(self.config["overture_build_morphology_store.morphology_memory_limit_gb"])
        export_pq = bool(self.config["global.export_parquet"])
        export_reports = bool(self.config["overture_build_morphology_store.export_ascii_reports"])
        validator = ParquetContractValidator(metric_crs=metric_crs)
        out_tables = dict(_OUT_TABLES)
        exported_files: List[Path] = []

        with self.managed_processor(
            OvertureMorphologyStoreProcessor,
            context_id=f"exec_{self.dag_id}",
            morphology_memory_limit_gb=mem_gb,
        ) as (conn, processor):
            with overture_swap_lock(self.config, exclusive=True):
                phase1_meta: Dict[str, Tuple[Path, int]] = {}
                processor.process_overture_morphology(
                    raw_exprs=raw_exprs,
                    div_bridge_expr=f"read_parquet('{div_bridge_pq.as_posix()}')",
                    div_contour_exprs=div_contours,
                    addr_profile_expr=addr_prof_expr,
                    out_tables=out_tables,
                    on_phase1_complete=partial(self._export_phase1_and_drop, conn, derived_dir, validator, out_tables, phase1_meta),
                )
                derived_dir.mkdir(parents=True, exist_ok=True)
                p_topo = derived_dir / "ov_road_topology_res12.parquet"
                p_mag = derived_dir / "ov_road_magnets_res12.parquet"
                p_b3d = derived_dir / "ov_building_3d_bosa_res12.parquet"
                p_div = derived_dir / "ov_division_lookup.parquet"
                p_hw = derived_dir / "ov_highway_access_targets.parquet"
                p_feat = derived_dir / "ov_super_magnet_features.parquet"
                p_stats = derived_dir / "ov_magnet_bosa_stats_res12.parquet"
                p_nuis = derived_dir / "ov_magnet_nuisances_res12.parquet"
                if not phase1_meta:
                    self._export_phase1_and_drop(conn, derived_dir, validator, out_tables, phase1_meta)
                files_meta: List[Tuple[str, Path, int]] = [
                    ("ov_road_topology_res12", p_topo, phase1_meta["ov_road_topology_res12"][1]),
                    ("ov_road_magnets_res12", p_mag, phase1_meta["ov_road_magnets_res12"][1]),
                    ("ov_building_3d_bosa_res12", p_b3d, self.export_and_validate(conn, out_tables["ov_building_3d_bosa_res12"], p_b3d, validator.get_contract("ov_building_3d_bosa_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12, h3_res9, entity_id", strict_row_group=True)),
                    ("ov_division_lookup", p_div, phase1_meta["ov_division_lookup"][1]),
                    ("ov_highway_access_targets", p_hw, phase1_meta["ov_highway_access_targets"][1]),
                    ("ov_super_magnet_features", p_feat, self.export_and_validate(conn, out_tables["ov_super_magnet_features"], p_feat, validator.get_contract("ov_super_magnet_features"), "[REG-DL-03]", require_misc=False, order_by="COALESCE(h3_res12, 0), entity_role, entity_id", strict_row_group=True)),
                    ("ov_magnet_bosa_stats_res12", p_stats, self.export_and_validate(conn, out_tables["ov_magnet_bosa_stats_res12"], p_stats, validator.get_contract("ov_magnet_bosa_stats_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True)),
                    ("ov_magnet_nuisances_res12", p_nuis, self.export_and_validate(conn, out_tables["ov_magnet_nuisances_res12"], p_nuis, validator.get_contract("ov_magnet_nuisances_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True)),
                ]
                if export_pq:
                    exported_files.extend(p for _, p, _ in files_meta)

                manifest_path = processor.write_morphology_manifest_atomic(
                    derived_dir=derived_dir, release=release, dataset=dataset, files_meta=files_meta,
                )
                if export_reports:
                    audit_exprs = {
                        cid: (f"read_parquet('{phase1_meta[cid][0].as_posix()}')" if cid in phase1_meta else tbl)
                        for cid, tbl in out_tables.items()
                    }
                    _, rep_txt = processor.generate_morphology_audit_report(self.out_dir, derived_dir, audit_exprs)
                    logger.info(f"   📋 Generated OVERTURE Stage 50 Morphology Report: {rep_txt.as_posix()}")

                summary_str = ", ".join(f"{k}={c}" for k, _, c in files_meta)
                logger.info(
                    f"[REG-DL-03] OVERTURE Stage 50 Morphology Store built -> {summary_str}, "
                    f"manifest={manifest_path.as_posix()}."
                )
        self.finalize_audits(files=exported_files, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    OvertureBuildMorphologyStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()
