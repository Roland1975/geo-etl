# executors/exec_ingest_overture_transit.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, List

from core.logic_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import (
    compute_gtfs_bundle_fingerprint,
    resolve_active_overture_release,
    trigger_continuous_audits,
)
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class IngestOvertureTransitExecutor(BaseExecutor):
    """
    [GLOBAL-ARC-12], [GLOBAL-ARC-14], [GLOBAL-ARC-31], [REG-DL-01] & [REG-GTFS-01] Pure Semantic Mapping Engine
    driven by BaseExecutor and run-consolidated ingest_overture_transit_cfg_csv with Fail-Fast GTFS baseline enforcement.
    """
    def execute(self) -> None:
        logger.info(f"Starting Executor: Semantic Mapping (Data-Driven) under stage '{self.dag_id}'.")
        try:
            _ = str(self.config[f"{self.dag_id}.overture_release"])
            overture_base = str(self.config["global.overture_base_dir"])
            source_dataset = str(self.config[f"{self.dag_id}.overture_source_dataset"])
            transit_baseline_rel = str(self.config["global.transit_baseline_dir"])
            _ = str(self.config[f"{self.dag_id}.ingest_overture_transit_cfg_csv"])
            _ = str(self.config[f"{self.dag_id}.gtfs_sources_cfg_csv"])
            export_pq = bool(self.config["global.export_parquet"])
            _ = int(self.config["global.parquet_row_group_size"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required key in executor initialization: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required key in executor initialization: {e}"
            ) from e

        release_version = resolve_active_overture_release(self.config)

        base_dir = self.run_dir.parents[2]
        overture_in_dir = base_dir / overture_base / release_version / source_dataset
        gtfs_bundle_hash, _ = compute_gtfs_bundle_fingerprint(self.config)
        tb_root = base_dir / transit_baseline_rel
        transit_baseline_dir = tb_root / gtfs_bundle_hash
        if not transit_baseline_dir.is_dir() and "global.infra_manifest_path" in self.config:
            manifest_p = Path(str(self.config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
            if manifest_p.is_file():
                m_doc: Any = None
                try:
                    m_doc = json.loads(manifest_p.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    logger.warning(f"[REG-GTFS-01] Ignoring unreadable infra manifest {manifest_p}: {exc}")
                if isinstance(m_doc, dict) and isinstance(m_doc.get("active_artifacts"), dict):
                    tb_raw = m_doc["active_artifacts"].get("transit_baseline")
                    if isinstance(tb_raw, str) and tb_raw.strip():
                        cand = Path(tb_raw)
                        tb_root_res = tb_root.resolve()
                        if cand.is_dir() and tb_root_res in cand.resolve().parents:
                            if m_doc.get("gtfs_bundle_hash") != gtfs_bundle_hash:
                                tagged_msg = f"[GLOBAL-ARC-14] [REG-GTFS-01] Infra manifest gtfs_bundle_hash drift in {manifest_p.as_posix()}: manifest={m_doc.get('gtfs_bundle_hash')!r} != live={gtfs_bundle_hash!r}."
                                logger.error(tagged_msg)
                                raise RuntimeError(tagged_msg)
                            transit_baseline_dir = cand

        schemas_to_run = self.get_active_schemas()
        if not schemas_to_run:
            logger.warning(f"No schemas activated for stage '{self.dag_id}' in configuration.")
            return

        ssot_data = ParquetContractValidator._load_yaml()
        contracts_list = ssot_data.get("contracts", [])
        exported_files: List[Path] = []

        with self.managed_processor(SemanticMappingProcessor, context_id=f"exec_mapping_{self.dag_id}") as (conn, processor):
            cfg_rows = processor.get_schemas_cfg()
            for schema in schemas_to_run:
                row_cfg = self.resolve_enabled_schema_row(cfg_rows, schema)
                if row_cfg is None:
                    continue

                theme, feature_type = schema.split("_", 1)
                out_file = self.out_dir / f"{schema}.parquet"

                contract = next(
                    (
                        c for c in contracts_list
                        if ParquetContractValidator._normalize_executor_id(str(c.get("executor", ""))).startswith(
                            "exec_ingest_overture_transit"
                        )
                        and c.get("theme") == theme
                        and c.get("type") == feature_type
                    ),
                    None
                )
                if not contract:
                    raise ValueError(
                        f"[GLOBAL-ARC-30] Missing SSOT contract for '{schema}' mapped to 'exec_ingest_overture_transit'."
                    )

                src_kind = row_cfg["source_kind"]
                if src_kind == "GTFS_BASELINE":
                    raw_file = transit_baseline_dir / f"{schema}_baseline.parquet"
                    if not raw_file.exists():
                        logger.error(
                            f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing transit baseline Parquet at {raw_file.as_posix()} "
                            f"for active schema '{schema}'; run 'make infra' or disable global.{schema} in 01_global_routing_cube.ini."
                        )
                        raise FileNotFoundError(
                            f"[GLOBAL-ARC-14] [REG-GTFS-01] Missing transit baseline Parquet at {raw_file.as_posix()} "
                            f"for active schema '{schema}'; run 'make infra' or disable global.{schema} in 01_global_routing_cube.ini."
                        )
                    logger.info(f"   -> Mapping Local Baseline: '{schema}' via CSV & SSOT Contract...")
                else:
                    raw_file = overture_in_dir / f"raw_{schema}_{source_dataset}.parquet"
                    if not raw_file.exists():
                        logger.error(
                            f"[GLOBAL-ARC-14] [REG-DL-03] Missing raw Overture Parquet at {raw_file.as_posix()} "
                            f"for active schema '{schema}' (release={release_version}, dataset={source_dataset})."
                        )
                        raise FileNotFoundError(
                            f"[GLOBAL-ARC-14] [REG-DL-03] Missing raw Overture Parquet at {raw_file.as_posix()} "
                            f"for active schema '{schema}' (release={release_version}, dataset={source_dataset}); "
                            f'run \'make overture-activate aliases="0-20" release={release_version} dataset={source_dataset} && make overture\'.'
                        )
                    logger.info(f"   -> Mapping Overture Raw Data: '{schema}' via CSV & SSOT Contract...")

                count = processor.process_raw_download(raw_file, out_file, contract, schema_cfg=row_cfg)
                expected_schema = {
                    col["name"]: col["type"]
                    for col in contract.get("columns", [])
                    if "name" in col and "type" in col
                }
                ParquetContractValidator.validate_file(
                    conn, out_file, expected_schema, require_misc=True, rule_tag="[GLOBAL-ARC-36]"
                )
                logger.info(f"      Successfully mapped {schema} -> \033[1;92m{count}\033[0m entries extracted.")
                exported_files.append(out_file)

            if export_pq and exported_files:
                _, rep_txt = processor.generate_ingest_audit_report(self.out_dir, exported_files, cfg_rows)
                logger.info(f"   📋 Generated Ingest Health & Blindspots Report: {rep_txt.as_posix()}")

        self.finalize_audits(audit_fn=trigger_continuous_audits, files=exported_files)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    IngestOvertureTransitExecutor(config, run_dir, dag_id, inputs_dict).execute()
