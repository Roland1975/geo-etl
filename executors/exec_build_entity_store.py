# executors/exec_build_entity_store.py

import logging
from pathlib import Path
from typing import Any, Dict, List

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import resolve_active_overture_release, trigger_continuous_audits
from core.utils.utils_geometry import build_effective_toi_polygon_wkt
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class BuildEntityStoreExecutor(BaseExecutor):
    """
    [REG-GEN-SRC-01], [GLOBAL-ARC-31], [GLOBAL-ARC-42] & [GLOBAL-ARC-48]
    Spatial Anchoring, Master C++ Clipping/Reprojection/Simplification & Spawn Multi-Process H3 Indexing.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Spatial Indexing & H3 Polyfill under stage '{self.dag_id}'.")
        self.require_config_keys(
            "global.toi", "global.h3_resolutions", "global.segmentize_step_m",
            "building_min_area_m2", "simplify_tolerance_m", "build_entity_store_cfg_csv",
            "global.export_parquet", "global.metric_crs",
        )
        toi_bbox = self.config["global.toi"]
        h3_resolutions = self.config["global.h3_resolutions"]
        export_pq = bool(self.config["global.export_parquet"])
        metric_crs = str(self.config["global.metric_crs"])

        contract = ParquetContractValidator.get_master_schema_contract(
            h3_resolutions, include_siblings=False, metric_crs=metric_crs
        )
        area_file = None
        if "global.overture_base_dir" in self.config and "ingest_overture_transit.overture_source_dataset" in self.config:
            ov_base_raw = str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'")
            ov_base_cand = (self.run_dir.parents[2] / ov_base_raw) if len(self.run_dir.parents) >= 3 else Path(ov_base_raw)
            ov_base = ov_base_cand if ov_base_cand.is_dir() else Path(ov_base_raw)
            ds_name = str(self.config["ingest_overture_transit.overture_source_dataset"]).strip().strip('"').strip("'")
            if ov_base.is_dir():
                try:
                    rel_name = resolve_active_overture_release(self.config)
                    env_cand = ov_base / rel_name / ds_name / "derived" / "divisions" / "country_envelopes.parquet"
                    if env_cand.is_file():
                        area_file = env_cand
                except (FileNotFoundError, KeyError, ValueError):
                    area_file = None
        if area_file is None:
            area_file = self.find_upstream_file("divisions_division_area.parquet")
        clip_poly_wkt: Any = None
        clip_poly_bbox: Any = None
        clip_poly_is_rect = True
        if area_file is not None:
            with self.managed_processor(SpatialIndexingProcessor, context_id=f"exec_clip_{self.dag_id}") as (c_clip, _):
                _, clip_poly_wkt, clip_poly_bbox, clip_poly_is_rect = build_effective_toi_polygon_wkt(
                    c_clip,
                    f"read_parquet('{area_file.as_posix()}')",
                    toi_bbox,
                    self.config["global.active_countries"],
                    halo_buffer_km=float(self.config["global.halo_buffer_km"]),
                    metric_crs=metric_crs,
                )
        total_saved = 0
        exported_files: List[Path] = []
        input_counts: Dict[str, int] = {}

        for schema in self.get_active_schemas():
            theme, feature_type = schema.split("_", 1)
            local_in = (
                self.find_upstream_file(f"{schema}.parquet")
                or self.find_upstream_file(f"raw_{schema}.parquet")
                or self.find_upstream_file(f"raw_{schema}_{self.toi_name}.parquet")
            )
            if not local_in:
                logger.warning(f"Source file for {schema} not found in any upstream dependency. Skipping.")
                continue

            table_name = f"out_master_{schema}"
            out_parquet = self.out_dir / f"{schema}.parquet"
            logger.info(f"Executing H3 Indexing & Geometry processing for: {schema}...")

            with self.managed_processor(
                SpatialIndexingProcessor,
                context_id=f"exec_idx_{schema}",
                toi_bbox=toi_bbox,
                h3_resolutions=h3_resolutions,
                clip_poly_wkt=clip_poly_wkt,
                clip_poly_bbox=clip_poly_bbox,
                clip_poly_is_rect=clip_poly_is_rect,
            ) as (conn, processor):
                if self.resolve_enabled_schema_row(processor.get_entity_cfg(), schema) is None:
                    continue
                res_in = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{local_in.as_posix()}')").fetchone()
                input_counts[schema] = int(res_in[0]) if res_in else 0
                processor.process_feature(
                    f"read_parquet('{local_in.as_posix()}')", table_name, theme, feature_type, stream_view=True
                )
                count = self.export_and_validate(
                    conn, table_name, out_parquet, contract, "[REG-H3-SCH-01]", require_misc=True, strict_row_group=True
                )
                logger.info(f"Successfully processed {schema} -> \033[1;92m{count}\033[0m entries saved.")
                total_saved += count
                exported_files.append(out_parquet)

        if export_pq and exported_files:
            with self.managed_processor(SpatialIndexingProcessor, context_id=f"exec_audit_{self.dag_id}") as (_, proc_a):
                _, rep_txt = proc_a.generate_entity_store_audit_report(self.out_dir, exported_files, input_counts)
                logger.info(f"   📋 Generated Entity Store Indexing & Pruning Report: {rep_txt.as_posix()}")

        logger.info(f"Spatial Indexing processing successfully concluded. Total geometries processed: \033[1;92m{total_saved}\033[0m.")
        self.finalize_audits(audit_fn=trigger_continuous_audits, files=exported_files if export_pq else None)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    BuildEntityStoreExecutor(config, run_dir, dag_id, inputs_dict).execute()
