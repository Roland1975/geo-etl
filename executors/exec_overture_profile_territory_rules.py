# executors/exec_overture_profile_territory_rules.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.logic_overture_profile_territory_rules import OvertureTerritoryProfilerProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import materialize_derived_hardlinks
from core.utils.utils_execution import overture_swap_lock, trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class OvertureProfileTerritoryRulesExecutor(BaseExecutor):
    """
    [REG-GEN-SRC-01], [REG-DL-03], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-50],
    [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    DAG OVERTURE Stage 40: Dataset-Scoped Territory Rules Profiler (Addresses, 3D + building_part,
    POI Brand Chains & Places Quality).
    """

    def execute(self) -> None:
        logger.info(f"Starting Executor: OVERTURE Stage 40 Territory Profiler under stage '{self.dag_id}'.")
        self.require_config_keys(
            "building_3d_rules_cfg_csv",
            "street_lexical_rules_cfg_csv",
            "profiler_memory_limit_gb",
            "unit_3d_signal_min_pct",
            "warn_unit_unmatched_pct",
            "residuals_top_k",
            "min_chain_occurrences",
            "export_ascii_reports",
            "overture_fetch_raw.candidate_release",
            "overture_fetch_raw.candidate_dataset",
            "global.overture_base_dir",
            "global.active_h3_resolution",
            "global.export_parquet",
            "build_daas_index_res12.brands_affluence_cfg_csv",
        )
        upstream_dir = (
            self.inputs_dict["overture_build_division_store"]
            if "overture_build_division_store" in self.inputs_dict
            else None
        )
        if upstream_dir is not None:
            logger.info(f"[REG-DL-03] Consuming upstream overture_build_division_store context: {upstream_dir.as_posix()}")

        release = str(self.config["overture_fetch_raw.candidate_release"]).strip()
        dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip()
        base_dir = Path(str(self.config["global.overture_base_dir"]).strip())
        target_dir = base_dir / release / dataset
        derived_root = self.run_dir / "derived"
        derived_dir = derived_root / "profiles"
        local_div_dir = derived_root / "divisions"
        div_bridge_pq = local_div_dir / "division_h3_res9_bridge.parquet"
        if not div_bridge_pq.is_file() and upstream_dir is not None:
            src_derived_root: Optional[Path] = None
            if (upstream_dir / "division_h3_res9_bridge.parquet").is_file() and upstream_dir.name == "divisions":
                src_derived_root = upstream_dir.parent
            elif (upstream_dir.parent / "derived" / "divisions" / "division_h3_res9_bridge.parquet").is_file():
                src_derived_root = upstream_dir.parent / "derived"
            if src_derived_root is not None:
                hl_counts = materialize_derived_hardlinks(src_derived_root, derived_root, subdirs=("divisions",))
                logger.info(
                    f"[REG-DL-03] Materialized upstream Stage 30 divisions into '{local_div_dir.as_posix()}' "
                    f"from '{src_derived_root.as_posix()}' (linked={hl_counts['linked']}, copied={hl_counts['copied']}, skipped={hl_counts['skipped']})."
                )

        raw_addr_pq = target_dir / f"raw_addresses_address_{dataset}.parquet"
        raw_bld_pq = target_dir / f"raw_buildings_building_{dataset}.parquet"
        raw_plc_pq = target_dir / f"raw_places_place_{dataset}.parquet"
        raw_bp_pq = target_dir / f"raw_buildings_building_part_{dataset}.parquet"

        missing = [p for p in (div_bridge_pq, raw_addr_pq, raw_bld_pq, raw_plc_pq) if not p.is_file()]
        if missing:
            raise FileNotFoundError(
                f"[REG-DL-03] Missing mandatory Stage 40 inputs (capsule='{derived_root.as_posix()}', raw='{target_dir.as_posix()}'): "
                f"{[p.name for p in missing]}."
            )

        bld_part_expr: Optional[str] = f"read_parquet('{raw_bp_pq.as_posix()}')" if raw_bp_pq.is_file() else None
        active_res = int(self.config["global.active_h3_resolution"])
        mem_gb = int(self.config["overture_profile_territory_rules.profiler_memory_limit_gb"])
        warn_unm = float(self.config["overture_profile_territory_rules.warn_unit_unmatched_pct"])
        export_pq = bool(self.config["global.export_parquet"])
        export_reports = bool(self.config["overture_profile_territory_rules.export_ascii_reports"])

        c_addr = ParquetContractValidator.get_address_profile_by_cell_contract()
        c_res = ParquetContractValidator.get_address_unmatched_residuals_contract()
        c_bld = ParquetContractValidator.get_building_3d_calibration_contract()
        c_cat = ParquetContractValidator().get_contract("poi_brand_catalog_full")
        c_poi = ParquetContractValidator.get_poi_brand_chains_contract()
        c_plc = ParquetContractValidator.get_places_quality_calibration_contract()
        exported_files: List[Path] = []

        with self.managed_processor(
            OvertureTerritoryProfilerProcessor,
            context_id=f"exec_{self.dag_id}",
            active_h3_resolution=active_res,
            profiler_memory_limit_gb=mem_gb,
        ) as (conn, processor):
            with overture_swap_lock(self.config, exclusive=True):
                processor.process_territory_profiles(
                    div_bridge_expr=f"read_parquet('{div_bridge_pq.as_posix()}')",
                    addr_expr=f"read_parquet('{raw_addr_pq.as_posix()}')",
                    bld_expr=f"read_parquet('{raw_bld_pq.as_posix()}')",
                    places_expr=f"read_parquet('{raw_plc_pq.as_posix()}')",
                    bld_part_expr=bld_part_expr,
                    out_addr_profile_table="out_ov_address_profile_by_cell",
                    out_addr_residuals_table="out_ov_address_unmatched_residuals",
                    out_bld_cal_table="out_ov_building_3d_calibration",
                    out_poi_chains_table="out_ov_poi_brand_chains",
                    out_places_quality_table="out_ov_places_quality_calibration",
                    out_poi_catalog_table="out_ov_poi_brand_catalog_full",
                )
                derived_dir.mkdir(parents=True, exist_ok=True)
                p_addr = derived_dir / "address_profile_by_cell.parquet"
                n_addr = self.export_and_validate(conn, "out_ov_address_profile_by_cell", p_addr, c_addr, "[GLOBAL-ARC-45]", require_misc=False, order_by="country_iso2, region_scope, language_zone, source_dataset", strict_row_group=True)
                p_res = derived_dir / "address_unmatched_residuals.parquet"
                n_res = self.export_and_validate(conn, "out_ov_address_unmatched_residuals", p_res, c_res, "[GLOBAL-ARC-45]", require_misc=False, order_by="country_iso2, language_zone, field_name, row_count", strict_row_group=True)
                p_bld = derived_dir / "building_3d_calibration.parquet"
                n_bld = self.export_and_validate(conn, "out_ov_building_3d_calibration", p_bld, c_bld, "[GLOBAL-ARC-45]", require_misc=False, order_by='country_iso2, region_scope, subtype, "class"', strict_row_group=True)
                p_cat = derived_dir / "poi_brand_catalog_full.parquet"
                n_cat = self.export_and_validate(conn, "out_ov_poi_brand_catalog_full", p_cat, c_cat, "[GLOBAL-ARC-45]", require_misc=False, order_by="brand_key", strict_row_group=True)
                p_poi = derived_dir / "poi_brand_chains.parquet"
                n_poi = self.export_and_validate(conn, "out_ov_poi_brand_chains", p_poi, c_poi, "[GLOBAL-ARC-45]", require_misc=False, order_by="brand_key", strict_row_group=True)
                p_plc = derived_dir / "places_quality_calibration.parquet"
                n_plc = self.export_and_validate(conn, "out_ov_places_quality_calibration", p_plc, c_plc, "[GLOBAL-ARC-45]", require_misc=False, order_by="country_iso2, basic_category", strict_row_group=True)
                files_meta: List[Tuple[str, Path, int]] = [
                    ("address_profile_by_cell", p_addr, n_addr),
                    ("address_unmatched_residuals", p_res, n_res),
                    ("building_3d_calibration", p_bld, n_bld),
                    ("poi_brand_catalog_full", p_cat, n_cat),
                    ("poi_brand_chains", p_poi, n_poi),
                    ("places_quality_calibration", p_plc, n_plc),
                ]
                if export_pq:
                    exported_files.extend(p for _, p, _ in files_meta)

                csv_meta = processor.export_derived_profile_csvs(
                    derived_dir=derived_dir,
                    out_poi_catalog_table="out_ov_poi_brand_catalog_full",
                    out_addr_residuals_table="out_ov_address_unmatched_residuals",
                    out_bld_cal_table="out_ov_building_3d_calibration",
                    out_places_quality_table="out_ov_places_quality_calibration",
                )
                manifest_path = processor.write_profiles_manifest_atomic(
                    derived_dir=derived_dir, release=release, dataset=dataset, files_meta=files_meta, csv_meta=csv_meta
                )
                if export_reports:
                    _, rep_txt = processor.generate_territory_profile_report(
                        self.out_dir, derived_dir, warn_unmatched_pct=warn_unm
                    )
                    logger.info(f"   📋 Generated OVERTURE Stage 40 Territory Profile Report: {rep_txt.as_posix()}")

                summary_str = ", ".join(f"{k}={c}" for k, _, c in files_meta)
                logger.info(
                    f"[REG-DL-03] OVERTURE Stage 40 Territory Profiler built -> "
                    f"{summary_str}, derived_csvs={len(csv_meta)}, building_part={'YES' if bld_part_expr else 'NO'}, "
                    f"manifest={manifest_path.as_posix()}."
                )
        self.finalize_audits(files=exported_files, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    OvertureProfileTerritoryRulesExecutor(config, run_dir, dag_id, inputs_dict).execute()
