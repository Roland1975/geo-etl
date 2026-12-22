# executors/exec_enrich_gtfs_layer_res12.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import h3.api.basic_int as h3_int

from core.logic_enrich_gtfs_layer_res12 import EnrichGtfsLayerRes12Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_overture_derived import resolve_overture_derived_root
from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.execution.exec_valhalla_h3_coverage import (
    compute_toi_required_h3_res6,
    parse_pinned_res6_scope,
)
from core.utils.utils_execution import trigger_continuous_audits
from executors.base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class EnrichGtfsLayerRes12Executor(BaseExecutor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-14], [GLOBAL-ARC-25],
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-50], [GLOBAL-ARC-52] & [TOOL-AUDIT-00]
    DAG Stage 15: Lean GTFS Layer Enrichment Res 12 (direct OVERTURE v3 magnets + INFRA GTFS baseline).
    """

    def _resolve_inputs(self) -> Tuple[Path, Path, Path, List[int], List[int]]:
        """1. Resolves OVERTURE v3 ov_road_magnets_res12, active TOI & halo k=1 Res 6 tiles, and INFRA GTFS baseline Parquets."""
        base_dir = self.resolve_workspace_root()
        ov_release = resolve_active_overture_release(self.config)
        ov_dataset = str(self.config["global.overture_source_dataset"]).strip().strip('"').strip("'")
        active_toi = str(self.config["global.active_toi"]).strip().strip('"').strip("'")
        ds_entry: Optional[Dict[str, Any]] = None if "global.overture_manifest_path" in self.config else {}

        ov_mag_pq: Optional[Path] = None
        for cand_ds in dict.fromkeys(c for c in (ov_dataset, active_toi) if c):
            try:
                derived_root = resolve_overture_derived_root(
                    self.config, release=ov_release, dataset=cand_ds, root_dir=base_dir, ds_entry=ds_entry
                )
            except FileNotFoundError:
                continue
            cand_pq = derived_root / "morphology" / "ov_road_magnets_res12.parquet"
            if cand_pq.is_file():
                if cand_ds != ov_dataset:
                    logger.info(f"[REG-SUPER-01] Stage 15 Overture dataset fallback '{ov_dataset}' -> active_toi='{cand_ds}'.")
                ov_mag_pq = cand_pq
                break
        if ov_mag_pq is None:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-SUPER-01] Missing ov_road_magnets_res12.parquet for Overture '{ov_release}/{ov_dataset}' (fallback active_toi='{active_toi}')."
            logger.error(tagged_msg)
            raise FileNotFoundError(tagged_msg)

        toi_hex = set(compute_toi_required_h3_res6(self.config, toi_slug=active_toi))
        pinned_hex = parse_pinned_res6_scope(self.config["global.pinned_res6_scope"])
        if pinned_hex:
            toi_hex = toi_hex & set(pinned_hex)
        toi_res6_ints = sorted(int(h, 16) for h in toi_hex)
        halo_res6_ints = sorted({int(n) for h in toi_hex for n in h3_int.grid_disk(int(h, 16), 1)})

        gtfs_hash, _ = compute_gtfs_bundle_fingerprint(self.config)
        tb_root_raw = Path(str(self.config["global.transit_baseline_dir"]).strip().strip('"').strip("'"))
        tb_root = tb_root_raw if tb_root_raw.is_absolute() else (base_dir / tb_root_raw)
        tb_dir = tb_root / gtfs_hash
        if not tb_dir.is_dir() and "global.infra_manifest_path" in self.config:
            man_p = Path(str(self.config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
            if man_p.is_file():
                m_doc: Any = None
                try:
                    m_doc = json.loads(man_p.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    logger.warning(f"[REG-SUPER-01] Ignoring unreadable infra manifest {man_p}: {exc}")
                if isinstance(m_doc, dict) and isinstance(m_doc.get("active_artifacts"), dict):
                    tb_raw = m_doc["active_artifacts"].get("transit_baseline")
                    if isinstance(tb_raw, str) and tb_raw.strip():
                        cand = Path(tb_raw)
                        if cand.is_dir() and tb_root.resolve() in cand.resolve().parents:
                            if m_doc.get("gtfs_bundle_hash") != gtfs_hash:
                                logger.error(
                                    f"[GLOBAL-ARC-14] [REG-SUPER-01] Infra manifest gtfs_bundle_hash drift in "
                                    f"{man_p.as_posix()}: manifest={m_doc.get('gtfs_bundle_hash')!r} != live={gtfs_hash!r}."
                                )
                                raise RuntimeError(
                                    f"[GLOBAL-ARC-14] [REG-SUPER-01] Infra manifest gtfs_bundle_hash drift in "
                                    f"{man_p.as_posix()}: manifest={m_doc.get('gtfs_bundle_hash')!r} != live={gtfs_hash!r}."
                                )
                            tb_dir = cand

        stop_pq = tb_dir / "transit_stop_baseline.parquet"
        route_pq = tb_dir / "transit_route_baseline.parquet"
        for req_pq in (stop_pq, route_pq):
            if not req_pq.is_file():
                logger.error(f"[GLOBAL-ARC-14] [REG-SUPER-01] Missing INFRA GTFS baseline artifact at {req_pq.as_posix()}.")
                raise FileNotFoundError(f"[GLOBAL-ARC-14] [REG-SUPER-01] Missing INFRA GTFS baseline artifact at {req_pq.as_posix()}.")
        return ov_mag_pq, stop_pq, route_pq, toi_res6_ints, halo_res6_ints

    def execute(self) -> None:
        """2. Runs EnrichGtfsLayerRes12Processor and exports/validates both scalar GeoParquet outputs."""
        logger.info(f"Starting Executor: Lean GTFS Layer Enrichment Res 12 under stage '{self.dag_id}'.")
        self.require_config_keys(
            "facade_snapping_cfg_csv", "gtfs_route_types_cfg_csv", "local_nuisances_cfg_csv",
            "h3_res8_halo_ring_k", "route_segmentize_step_m", "export_ascii_reports",
            "global.active_toi", "global.metric_crs", "global.overture_base_dir",
            "global.transit_baseline_dir", "global.pinned_res6_scope",
            "global.overture_source_dataset",
        )
        ov_mag_pq, stop_pq, route_pq, toi_res6_ints, halo_res6_ints = self._resolve_inputs()
        t_feat, t_nuis = "out_gtfs_magnet_features", "out_gtfs_magnet_nuisances_res12"
        pq_feat = self.out_dir / "gtfs_magnet_features.parquet"
        pq_nuis = self.out_dir / "gtfs_magnet_nuisances_res12.parquet"
        validator = ParquetContractValidator(metric_crs=str(self.config["global.metric_crs"]))
        exported_files: List[Path] = []

        with self.managed_processor(EnrichGtfsLayerRes12Processor, context_id=f"exec_{self.dag_id}") as (conn, proc):
            reports = proc.process_enrich_gtfs_layer(
                road_magnets_expr=f"read_parquet('{ov_mag_pq.as_posix()}')",
                transit_stop_expr=f"read_parquet('{stop_pq.as_posix()}')",
                transit_route_expr=f"read_parquet('{route_pq.as_posix()}')",
                out_features_table=t_feat,
                out_nuisances_table=t_nuis,
                toi_res6_ints=toi_res6_ints,
                reports_out_dir=self.out_dir,
                halo_res6_ints=halo_res6_ints,
            )
            c_feat = self.export_and_validate(
                conn, t_feat, pq_feat, validator.get_contract("gtfs_magnet_features"),
                rule_tag="[REG-SUPER-01]", require_misc=False,
                order_by="COALESCE(h3_res12, 0), entity_role, entity_id", strict_row_group=True,
            )
            c_nuis = self.export_and_validate(
                conn, t_nuis, pq_nuis, validator.get_contract("gtfs_magnet_nuisances_res12"),
                rule_tag="[REG-SUPER-01]", require_misc=False,
                order_by="h3_res12", strict_row_group=True,
            )
            exported_files.extend([pq_feat, pq_nuis])
            logger.info(
                f"Successfully enriched GTFS Res 12 -> \033[1;92m{c_feat}\033[0m transit stops, "
                f"\033[1;92m{c_nuis}\033[0m magnet nuisances & \033[1;92m{len(reports)}\033[0m ASCII reports."
            )
        self.finalize_audits(files=exported_files, audit_fn=trigger_continuous_audits)


def run(config: Dict[str, Any], run_dir: Path, dag_id: str, inputs_dict: Dict[str, Path]) -> None:
    EnrichGtfsLayerRes12Executor(config, run_dir, dag_id, inputs_dict).execute()
