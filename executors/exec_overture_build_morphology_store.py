# executors/exec_overture_build_morphology_store.py

from functools import partial
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import duckdb
import pyarrow.parquet as pq

from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import materialize_derived_hardlinks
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

    def _flush_phase2_table(
        self, conn: duckdb.DuckDBPyConnection, out_tables: Dict[str, str], derived_dir: Path,
        validator: ParquetContractValidator, cid: str, p2_by_id: Dict[str, Tuple[Path, int]],
        flushed_cids: Set[str], drop_after: bool,
    ) -> None:
        pq_path, ctr = derived_dir / f"{cid}.parquet", validator.get_contract(cid)
        if cid == "ov_building_3d_bosa_res12":
            cnt = self.export_and_validate(conn, out_tables[cid], pq_path, ctr, "[REG-DL-03]", require_misc=False, order_by="h3_res12, h3_res9, entity_id", strict_row_group=True)
        elif cid == "ov_super_magnet_features":
            cnt = self.export_and_validate(conn, out_tables[cid], pq_path, ctr, "[REG-DL-03]", require_misc=False, order_by="COALESCE(h3_res12, 0), entity_role, entity_id", strict_row_group=True)
        elif cid == "ov_magnet_bosa_stats_res12":
            cnt = self.export_and_validate(conn, out_tables[cid], pq_path, ctr, "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True)
        elif cid == "ov_magnet_nuisances_res12":
            cnt = self.export_and_validate(conn, out_tables[cid], pq_path, ctr, "[REG-DL-03]", require_misc=False, order_by="h3_res12", strict_row_group=True)
        else:
            cnt = self.export_and_validate(conn, out_tables[cid], pq_path, ctr, "[REG-DL-03]", require_misc=False, order_by="h3_res9", strict_row_group=True)
        p2_by_id[cid] = (pq_path, cnt)
        if drop_after:
            flushed_cids.add(cid)
            conn.execute(f"DROP TABLE IF EXISTS {out_tables[cid]};")

    def _flush_phase2_tables(
        self, conn: duckdb.DuckDBPyConnection, out_tables: Dict[str, str], derived_dir: Path,
        validator: ParquetContractValidator, cids: Tuple[str, ...],
        p2_by_id: Dict[str, Tuple[Path, int]], flushed_cids: Set[str],
    ) -> None:
        for cid in cids:
            self._flush_phase2_table(conn, out_tables, derived_dir, validator, cid, p2_by_id, flushed_cids, drop_after=True)

    @staticmethod
    def _resolve_src_derived_root(up_dir: Optional[Path], sub: str) -> Optional[Path]:
        if up_dir is None:
            return None
        if up_dir.name == sub and up_dir.is_dir():
            return up_dir.parent
        if (up_dir / "derived" / sub).is_dir():
            return up_dir / "derived"
        if (up_dir.parent / "derived" / sub).is_dir():
            return up_dir.parent / "derived"
        if (up_dir / sub).is_dir():
            return up_dir
        return None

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
        derived_root = self.run_dir / "derived"
        derived_dir = derived_root / "morphology"

        prof_up = self.inputs_dict["overture_profile_territory_rules"] if "overture_profile_territory_rules" in self.inputs_dict else None
        road_up = self.inputs_dict["overture_build_road_network"] if "overture_build_road_network" in self.inputs_dict else None
        prof_src = self._resolve_src_derived_root(prof_up, "profiles")
        road_src = self._resolve_src_derived_root(road_up, "morphology")

        for sub in ("profiles", "divisions"):
            local_sub = derived_root / sub
            if local_sub.is_dir() and any(local_sub.iterdir()):
                continue
            src = next(
                (s for s in (prof_src, road_src) if s is not None and s.resolve() != derived_root.resolve() and (s / sub).is_dir()),
                None,
            )
            if src is not None:
                hl = materialize_derived_hardlinks(src, derived_root, subdirs=(sub,))
                logger.info(
                    f"[REG-DL-03] Materialized upstream '{sub}' into '{local_sub.as_posix()}' "
                    f"from '{src.as_posix()}' (linked={hl['linked']}, copied={hl['copied']}, skipped={hl['skipped']})."
                )

        phase1_paths: Dict[str, Path] = {cid: derived_dir / fname for cid, fname in _PHASE1_FILES}
        if any(not p.is_file() for p in phase1_paths.values()) and road_src is not None and road_src.resolve() != derived_root.resolve():
            hl = materialize_derived_hardlinks(road_src, derived_root, subdirs=("morphology",))
            # [REG-DL-03] Unlink stale Phase 2 hardlinks before DuckDB COPY O_TRUNC to preserve upstream capsule immutability
            for cid in _PHASE2_TABLES:
                (derived_dir / f"{cid}.parquet").unlink(missing_ok=True)
            (derived_dir / "morphology_manifest.json").unlink(missing_ok=True)
            logger.info(
                f"[REG-DL-03] Materialized Phase 1 morphology hardlinks into '{derived_dir.as_posix()}' "
                f"from '{road_src.as_posix()}' (linked={hl['linked']}, copied={hl['copied']}, skipped={hl['skipped']}; unlinked Phase 2 targets)."
            )

        req_raw: Dict[str, Path] = {
            sk: target_dir / f"raw_{sk}_{dataset}.parquet"
            for sk in ("transportation_segment", "addresses_address", "buildings_building", "base_land_use", "places_place")
        }
        missing = [p for p in (*req_raw.values(), *phase1_paths.values()) if not p.is_file()]
        if missing:
            raise FileNotFoundError(
                f"[REG-DL-03] Missing mandatory Stage 50 inputs (capsule='{derived_root.as_posix()}', raw='{target_dir.as_posix()}'): "
                f"{[p.name for p in missing]}."
            )

        raw_water_pq = target_dir / f"raw_base_water_{dataset}.parquet"
        if raw_water_pq.is_file():
            logger.info(f"[REG-DL-03] Optional base_water present: {raw_water_pq.name}")
        raw_exprs = {sk: f"read_parquet('{p.as_posix()}')" for sk, p in req_raw.items()}
        road_network_exprs = {
            "ov_road_topology_res12": f"read_parquet('{phase1_paths['ov_road_topology_res12'].as_posix()}')",
            "ov_road_magnets_res12": f"read_parquet('{phase1_paths['ov_road_magnets_res12'].as_posix()}')",
        }
        addr_prof_pq = derived_root / "profiles" / "address_profile_by_cell.parquet"
        addr_prof_expr: Optional[str] = f"read_parquet('{addr_prof_pq.as_posix()}')" if addr_prof_pq.is_file() else None
        div_bridge_pq = derived_root / "divisions" / "division_h3_res9_bridge.parquet"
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
                derived_dir.mkdir(parents=True, exist_ok=True)
                p2_by_id: Dict[str, Tuple[Path, int]] = {}
                flushed_cids: Set[str] = set()
                phase2_cids = tuple(out_tables.keys())
                on_p2a_mid = (
                    partial(
                        self._flush_phase2_tables, conn, out_tables, derived_dir, validator,
                        ("ov_building_3d_bosa_res12", "ov_magnet_bosa_stats_res12"),
                        p2_by_id, flushed_cids,
                    )
                    if export_pq
                    else None
                )
                on_p2a = (
                    partial(
                        self._flush_phase2_tables, conn, out_tables, derived_dir, validator,
                        ("ov_super_magnet_features",),
                        p2_by_id, flushed_cids,
                    )
                    if export_pq
                    else None
                )
                on_p2b = (
                    partial(
                        self._flush_phase2_tables, conn, out_tables, derived_dir, validator,
                        ("ov_magnet_nuisances_res12",),
                        p2_by_id, flushed_cids,
                    )
                    if export_pq
                    else None
                )
                processor.process_overture_morphology(
                    raw_exprs=raw_exprs,
                    div_bridge_expr=div_bridge_expr,
                    addr_profile_expr=addr_prof_expr,
                    out_tables=out_tables,
                    road_network_exprs=road_network_exprs,
                    on_phase2a_ready=on_p2a,
                    on_phase2b_ready=on_p2b,
                    on_phase2a_mid=on_p2a_mid,
                )
                for cid in phase2_cids:
                    if cid not in p2_by_id:
                        self._flush_phase2_table(conn, out_tables, derived_dir, validator, cid, p2_by_id, flushed_cids, drop_after=False)
                if export_pq:
                    exported_files.extend(p2_by_id[cid][0] for cid in phase2_cids)

                phase1_rows = {cid: int(pq.read_metadata(p.as_posix()).num_rows) for cid, p in phase1_paths.items()}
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
                        **{
                            cid: (f"read_parquet('{p2_by_id[cid][0].as_posix()}')" if cid in flushed_cids else tbl)
                            for cid, tbl in out_tables.items()
                        },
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
