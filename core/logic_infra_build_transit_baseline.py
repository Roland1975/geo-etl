# core/logic_infra_build_transit_baseline.py

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.infra_build_transit_baseline import InfraTransitManifestMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import compute_gtfs_bundle_fingerprint, resolve_active_gtfs_profile
from tools.build_transit_baseline import TransitBaselineTool

logger = logging.getLogger(__name__)


class InfraBuildTransitBaselineProcessor(InfraTransitManifestMixin, BaseProcessor):
    """[REG-GTFS-01], [GLOBAL-ARC-10], [GLOBAL-ARC-36], [GLOBAL-ARC-38], [GLOBAL-ARC-43] & [GLOBAL-ARC-52] GTFS Baseline compiler."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _export_atomic_baseline_table(
        self,
        queries: List[str],
        out_file: Path,
        contract: Dict[str, str],
        rg_size: int,
    ) -> Tuple[int, int, str]:
        if not queries:
            raise ValueError(f"[REG-GTFS-01] [GLOBAL-ARC-27] Empty SQL query set for {out_file.name}.")
        tmp_file = out_file.parent / f".{out_file.name}.tmp.{os.getpid()}.parquet"
        try:
            self.conn.execute(
                f"COPY (WITH combined AS ({' UNION ALL '.join(queries)}) SELECT * FROM combined) "
                f"TO '{tmp_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
            )
            ParquetContractValidator.validate_file(
                self.conn, tmp_file, contract, require_misc=True, rule_tag="[REG-GTFS-01]"
            )
            os.replace(tmp_file, out_file)
            cnt_row = self.conn.execute(
                f"SELECT COUNT(*) FROM read_parquet('{out_file.as_posix()}')"
            ).fetchone()
            rows_n = int(cnt_row[0]) if cnt_row else 0
            return rows_n, int(out_file.stat().st_size), self._sha256_file(out_file)
        except Exception as exc:
            tmp_file.unlink(missing_ok=True)
            logger.error(f"[REG-GTFS-01] [GLOBAL-ARC-27] Failed exporting {out_file}: {exc}")
            raise RuntimeError(
                f"[REG-GTFS-01] [GLOBAL-ARC-27] Failed exporting {out_file}: {exc}"
            ) from exc

    def process_build_transit_baseline(self, run_dir: Path, out_dir: Path) -> Dict[str, Any]:
        active_profile = resolve_active_gtfs_profile(self.config)
        profile_id = str(active_profile["profile_id"])
        ref_date = str(active_profile["transit_reference_date"])
        ref_time = str(active_profile["transit_reference_time"])
        resolved_ops = TransitBaselineTool.resolve_all_operator_sources(self.config, active_profile, conn=self.conn)
        fp_ops = [
            {
                "operator_name": o["operator_name"],
                "resolved_release_tag": o["resolved_release_tag"],
                "feed_sha256": o["feed_sha256"],
                "prune_polygon_scope": o["prune_polygon_scope"],
                "used_fallback": bool(o["used_fallback"]),
            }
            for o in resolved_ops
        ]
        gtfs_bundle_hash, _ = compute_gtfs_bundle_fingerprint(self.config, operators_resolved=fp_ops)
        patched_dir = (
            Path(str(self.config["global.gtfs_patched_base_dir"]).strip().strip('"').strip("'"))
            / gtfs_bundle_hash
        )
        baseline_dir = (
            Path(str(self.config["global.transit_baseline_dir"]).strip().strip('"').strip("'"))
            / gtfs_bundle_hash
        )
        stop_pq = baseline_dir / "transit_stop_baseline.parquet"
        route_pq = baseline_dir / "transit_route_baseline.parquet"
        manifest_path = baseline_dir / "transit_baseline_manifest.json"
        force_rebuild = bool(self.config["infra_build_transit_baseline.force_rebuild_baseline"])
        stop_contract = ParquetContractValidator.get_transit_stop_baseline_contract()
        route_contract = ParquetContractValidator.get_transit_route_baseline_contract()

        if not force_rebuild and manifest_path.is_file() and stop_pq.is_file() and route_pq.is_file():
            ParquetContractValidator.validate_file(
                self.conn, stop_pq, stop_contract, require_misc=True, rule_tag="[REG-GTFS-01]"
            )
            ParquetContractValidator.validate_file(
                self.conn, route_pq, route_contract, require_misc=True, rule_tag="[REG-GTFS-01]"
            )
            stop_cnt = int(
                (self.conn.execute(f"SELECT COUNT(*) FROM read_parquet('{stop_pq.as_posix()}')").fetchone() or (0,))[0]
            )
            route_cnt = int(
                (self.conn.execute(f"SELECT COUNT(*) FROM read_parquet('{route_pq.as_posix()}')").fetchone() or (0,))[0]
            )
            status = "skipped_idempotent"
            logger.info(f"[REG-GTFS-01] Skipping transit baseline build (idempotent hit: {baseline_dir.as_posix()}).")
        else:
            if not patched_dir.is_dir():
                raise FileNotFoundError(
                    f"[REG-GTFS-01] [GLOBAL-ARC-27] Missing patched GTFS directory: {patched_dir}"
                )
            baseline_dir.mkdir(parents=True, exist_ok=True)
            rt_rows = [r for r in TransitBaselineTool.load_gtfs_route_types_cfg(self.config) if r["enabled"] == "true"]
            min_stops = int(active_profile["gtfs_min_stops_per_trip"])
            rg_size = int(self.config["global.parquet_row_group_size"])
            stop_cases = " ".join(
                f"WHEN CAST(r.route_type AS VARCHAR) = '{rt['gtfs_route_type_code']}' THEN '{rt['stop_label']}'"
                for rt in rt_rows
            )
            route_cases = " ".join(
                f"WHEN CAST(r.route_type AS VARCHAR) = '{rt['gtfs_route_type_code']}' THEN '{rt['route_label']}'"
                for rt in rt_rows
            )
            stops_queries: List[str] = []
            routes_queries: List[str] = []
            for src in resolved_ops:
                op_name = src["operator_name"]
                op_dir = patched_dir / src["folder_name"]
                if not op_dir.is_dir():
                    raise FileNotFoundError(
                        f"[REG-GTFS-01] [GLOBAL-ARC-27] Missing patched operator GTFS dir '{op_name}': {op_dir}"
                    )
                stops_queries.append(
                    TransitBaselineTool.build_operator_stop_query(
                        self.conn, op_name, op_dir, stop_cases, src["id_prefix"], src["default_stop_label"]
                    )
                )
                rq = TransitBaselineTool.build_operator_route_query(
                    op_name, op_dir, route_cases, src["id_prefix"], src["default_route_label"], min_stops
                )
                if rq is not None:
                    routes_queries.append(rq)

            stop_cnt, stop_sz, stop_sha = self._export_atomic_baseline_table(
                stops_queries, stop_pq, stop_contract, rg_size
            )
            route_cnt, route_sz, route_sha = self._export_atomic_baseline_table(
                routes_queries, route_pq, route_contract, rg_size
            )
            self.write_transit_baseline_manifest_atomic(
                baseline_dir=baseline_dir,
                gtfs_bundle_hash=gtfs_bundle_hash,
                profile_id=profile_id,
                ref_date=ref_date,
                ref_time=ref_time,
                operators_resolved=fp_ops,
                producer_run_id=run_dir.name,
                files_meta={
                    stop_pq.name: {"rows": stop_cnt, "size_bytes": stop_sz, "sha256": stop_sha},
                    route_pq.name: {"rows": route_cnt, "size_bytes": route_sz, "sha256": route_sha},
                },
            )
            status = "rebuilt"

        summary: Dict[str, Any] = {
            "status": status,
            "gtfs_bundle_hash": gtfs_bundle_hash,
            "profile_id": profile_id,
            "baseline_dir": baseline_dir.as_posix(),
            "stop_parquet": stop_pq,
            "route_parquet": route_pq,
            "stop_rows": stop_cnt,
            "route_rows": route_cnt,
            "operators_resolved": fp_ops,
            "manifest_path": manifest_path.as_posix(),
        }
        if bool(self.config["infra_build_transit_baseline.export_ascii_reports"]):
            self.generate_infra_transit_baseline_report(out_dir, summary)
        return summary
