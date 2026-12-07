# executors/exec_overture_build_morphology_store.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import overture_swap_lock, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)

_PHASE1_FILES: Tuple[Tuple[str, str], ...] = (
    ("ov_road_topology_res12", "ov_road_topology_res12.parquet"),
    ("ov_road_magnets_res12", "ov_road_magnets_res12.parquet"),
    ("ov_division_lookup", "ov_division_lookup.parquet"),
    ("ov_highway_access_targets", "ov_highway_access_targets.parquet"),
)
_PHASE2_TABLES: Dict[str, str] = {
    "ov_building_3d_bosa_res12": "ov_b3d",
    "ov_super_magnet_features": "ov_feat",
    "ov_magnet_bosa_stats_res12": "ov_stats",
    "ov_magnet_nuisances_res12": "ov_nuis",
    "ov_road_canopy_res9": "ov_rcanopy",
}


class OvertureBuildMorphologyStoreExecutor(BaseExecutor):
    """
    [REG-GEN-SRC-01], [REG-DL-03], [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    DAG OVERTURE Stage 50: Fresh-DuckDB Overture-only 1-M facade snapping, BOSA 3D, 7 nuisances & Res 9 road canopy (0 GTFS),
    consuming Stage 48 road network Parquets and publishing the unified 9/9 morphology_manifest.json.
    """

    def execute(self) -> None:
        logger.info(f"Starting Executor: OVERTURE Stage 50 Morphology Store under stage '{self.dag_id}'.")
        self.require_config_keys(
            "street_lexical_rules_cfg_csv",
            "filter_entity_store_cfg_csv",
            "facade_snapping_cfg_csv",
            "poi_to_building_cat_cfg_csv",
            "building_3d_rules_cfg_csv",
            "local_nuisances_cfg_csv",
            "overture_build_road_network.road_magnets_cfg_csv",
            "overture_build_road_network.daas_variables_cfg_csv",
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
        for dep_id in ("overture_profile_territory_rules", "overture_build_road_network"):
            if dep_id in self.inputs_dict:
                logger.info(f"[REG-DL-03] Consuming upstream {dep_id} context: {self.inputs_dict[dep_id].as_posix()}")

        release = str(self.config["overture_fetch_raw.candidate_release"]).strip()
        dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip()
        base_dir = Path(str(self.config["global.overture_base_dir"]).strip())
        target_dir = base_dir / release / dataset
        derived_dir = target_dir / "derived" / "morphology"

        req_raw: Dict[str, Path] = {
            sk: target_dir / f"raw_{sk}_{dataset}.parquet"
            for sk in ("transportation_segment", "addresses_address", "buildings_building", "base_land_use", "places_place")
        }
        phase1_paths: Dict[str, Path] = {cid: derived_dir / fname for cid, fname in _PHASE1_FILES}
        missing = [p for p in (*req_raw.values(), *phase1_paths.values()) if not p.is_file()]
        if missing:
            raise FileNotFoundError(
                f"[REG-DL-03] Missing mandatory Stage 50 inputs under '{target_dir.as_posix()}': {[p.name for p in missing]}."
            )

        raw_water_pq = target_dir / f"raw_base_water_{dataset}.parquet"
        if raw_water_pq.is_file():
            logger.info(f"[REG-DL-03] Optional base_water present: {raw_water_pq.name}")
        raw_exprs = {sk: f"read_parquet('{p.as_posix()}')" for sk, p in req_raw.items()}
        road_network_exprs = {
            "ov_road_topology_res12": f"read_parquet('{phase1_paths['ov_road_topology_res12'].as_posix()}')",
            "ov_road_magnets_res12": f"read_parquet('{phase1_paths['ov_road_magnets_res12'].as_posix()}')",
        }
        addr_prof_pq = target_dir / "derived" / "profiles" / "address_profile_by_cell.parquet"
        addr_prof_expr: Optional[str] = f"read_parquet('{addr_prof_pq.as_posix()}')" if addr_prof_pq.is_file() else None
        div_bridge_pq = target_dir / "derived" / "divisions" / "division_h3_res9_bridge.parquet"
        div_bridge_expr: Optional[str] = f"read_parquet('{div_bridge_pq.as_posix()}')" if div_bridge_pq.is_file() else None

        metric_crs = str(self.config["global.metric_crs"])
        mem_gb = int(self.config["overture_build_morphology_store.morphology_memory_limit_gb"])
        export_pq = bool(self.config["global.export_parquet"])
        export_reports = bool(self.config["overture_build_morphology_store.export_ascii_reports"])
        validator = ParquetContractValidator(metric_crs=metric_crs)
        out_tables = dict(_PHASE2_TABLES)
        exported_files: List[Path] = []

        with self.managed_processor(
            OvertureMorphologyStoreProcessor,
            context_id=f"exec_{self.dag_id}",
            morphology_memory_limit_gb=mem_gb,
        ) as (conn, processor):
            with overture_swap_lock(self.config, exclusive=True):
                processor.process_overture_morphology(
                    raw_exprs=raw_exprs,
                    div_bridge_expr=div_bridge_expr,
                    addr_profile_expr=addr_prof_expr,
                    out_tables=out_tables,
                    road_network_exprs=road_network_exprs,
                )
                derived_dir.mkdir(parents=True, exist_ok=True)
                p_b3d = derived_dir / "ov_building_3d_bosa_res12.parquet"
                p_feat = derived_dir / "ov_super_magnet_features.parquet"
                p_stats = derived_dir / "ov_magnet_bosa_stats_res12.parquet"
                p_nuis = derived_dir / "ov_magnet_nuisances_res12.parquet"
                p_rcan = derived_dir / "ov_road_canopy_res9.parquet"
                phase2_meta: List[Tuple[str, Path, int]] = [
                    ("ov_building_3d_bosa_res12", p_b3d, self.export_and_validate(conn, out_tables["ov_building_3d_bosa_res12"], p_b3d, validator.get_contract("ov_building_3d_bosa_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12, h3_res9, entity_id", strict_row_group=True)),
                    ("ov_super_magnet_features", p_feat, self.export_and_validate(conn, out_tables["ov_super_magnet_features"], p_feat, validator.get_contract("ov_super_magnet_features"), "[REG-DL-03]", require_misc=False, order_by="COALESCE(h3_res12, 0), entity_role, entity_id", strict_row_group=True)),
                    ("ov_magnet_bosa_stats_res12", p_stats, self.export_and_validate(conn, out_tables["ov_magnet_bosa_stats_res12"], p_stats, validator.get_contract("ov_magnet_bosa_stats_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True)),
                    ("ov_magnet_nuisances_res12", p_nuis, self.export_and_validate(conn, out_tables["ov_magnet_nuisances_res12"], p_nuis, validator.get_contract("ov_magnet_nuisances_res12"), "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True)),
                    ("ov_road_canopy_res9", p_rcan, self.export_and_validate(conn, out_tables["ov_road_canopy_res9"], p_rcan, validator.get_contract("ov_road_canopy_res9"), "[REG-DL-03]", require_misc=False, order_by="h3_res9", strict_row_group=True)),
                ]
                if export_pq:
                    exported_files.extend(p for _, p, _ in phase2_meta)

                phase1_rows = {cid: int(pq.read_metadata(p.as_posix()).num_rows) for cid, p in phase1_paths.items()}
                p2_by_id = {cid: (p, cnt) for cid, p, cnt in phase2_meta}
                files_meta: List[Tuple[str, Path, int]] = [
                    ("ov_road_topology_res12", phase1_paths["ov_road_topology_res12"], phase1_rows["ov_road_topology_res12"]),
                    ("ov_road_magnets_res12", phase1_paths["ov_road_magnets_res12"], phase1_rows["ov_road_magnets_res12"]),
                    ("ov_building_3d_bosa_res12", p2_by_id["ov_building_3d_bosa_res12"][0], p2_by_id["ov_building_3d_bosa_res12"][1]),
                    ("ov_division_lookup", phase1_paths["ov_division_lookup"], phase1_rows["ov_division_lookup"]),
                    ("ov_highway_access_targets", phase1_paths["ov_highway_access_targets"], phase1_rows["ov_highway_access_targets"]),
                    ("ov_super_magnet_features", p2_by_id["ov_super_magnet_features"][0], p2_by_id["ov_super_magnet_features"][1]),
                    ("ov_magnet_bosa_stats_res12", p2_by_id["ov_magnet_bosa_stats_res12"][0], p2_by_id["ov_magnet_bosa_stats_res12"][1]),
                    ("ov_magnet_nuisances_res12", p2_by_id["ov_magnet_nuisances_res12"][0], p2_by_id["ov_magnet_nuisances_res12"][1]),
                    ("ov_road_canopy_res9", p2_by_id["ov_road_canopy_res9"][0], p2_by_id["ov_road_canopy_res9"][1]),
                ]
                manifest_path = processor.write_morphology_manifest_atomic(
                    derived_dir=derived_dir, release=release, dataset=dataset, files_meta=files_meta,
                )
                if export_reports:
                    audit_exprs = {
                        **{cid: f"read_parquet('{p.as_posix()}')" for cid, p in phase1_paths.items()},
                        **out_tables,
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
