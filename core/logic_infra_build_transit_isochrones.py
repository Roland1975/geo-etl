# core/logic_infra_build_transit_isochrones.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.logic_infra_build_isochrones_res9 import InfraBuildIsochronesRes9Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_cache import prune_valhalla_cache
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions, resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_v3_layout import (
    format_h3_res6_v3_partition_filename,
    resolve_valhalla_v3_cache_paths,
)
from core.utils.stats.stats_ascii_formatter import format_ascii_table
from tools.build_valhalla_isochrones import ValhallaIsochronesTool
from tools.export_infra_maps import export_infra_maps
from tools.mixins.build_valhalla_isochrones.mixin_iso_exporter import IsoExporterMixin
from tools.mixins.build_valhalla_isochrones.mixin_iso_origins import IsoOriginsMixin

logger = logging.getLogger(__name__)


class InfraBuildTransitIsochronesProcessor(BaseProcessor):
    """[REG-VAL-10], [REG-VAL-11], [REG-VAL-12] & [GLOBAL-ARC-52] Profile-scoped GTFS transit H3 Res 6 pyramid v3 isochrones & infra_manifest publisher."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    @staticmethod
    def publish_infra_manifest_atomic(
        config: Dict[str, Any], graph_hash: str, toi_name: str, run_id: str,
        overture_lineage: Optional[Dict[str, Any]] = None, v3_paths: Optional[Dict[str, Any]] = None,
    ) -> Path:
        return InfraBuildIsochronesRes9Processor.publish_infra_manifest_atomic(
            config=config, graph_hash=graph_hash, toi_name=toi_name, run_id=run_id,
            overture_lineage=overture_lineage, v3_paths=v3_paths,
        )

    def _inspect_transit_pyramid_coverage(
        self, v3_paths: Dict[str, Any], req_tiles: Sequence[str], min_tr_ratio: float,
    ) -> Tuple[List[str], List[str], List[str], Optional[float], bool]:
        sh_dir, tr_dir = Path(v3_paths["shared_isochrones_dir"]), Path(v3_paths["transit_isochrones_dir"])
        pm_path = Path(v3_paths["profile_manifest_path"])
        if not (tr_dir.is_dir() and pm_path.is_file()):
            return list(req_tiles), [], [], None, False
        p_doc = json.loads(pm_path.read_text(encoding="utf-8"))
        if (
            not isinstance(p_doc, dict)
            or p_doc.get("profile_id") != v3_paths["profile_id"]
            or p_doc.get("gtfs_bundle_hash") != v3_paths["gtfs_bundle_hash"]
        ):
            return list(req_tiles), [], [], None, False
        tr_meta = p_doc.get("tables", {}).get("transit_isochrones", {}).get("tiles")
        if not isinstance(tr_meta, dict):
            return list(req_tiles), [], [], None, False
        tr_parts = list_h3_res6_partitions(tr_dir)
        missing: List[str] = []
        satisfied: List[str] = []
        sentinels: List[str] = []
        for t in req_tiles:
            tm = tr_meta.get(t)
            ok_tr = t in tr_parts and tr_parts[t].is_file() and isinstance(tm, dict) and tm.get("status") == "complete"
            if ok_tr:
                satisfied.append(t)
                if isinstance(tm, dict) and (tm.get("sentinel") or int(tm.get("rows", 0)) == 0):
                    sentinels.append(t)
            else:
                missing.append(t)
        if missing:
            return missing, satisfied, sorted(sentinels), None, False
        pyr_contract = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        for t in req_tiles:
            ParquetContractValidator.validate_file(self.conn, tr_parts[t], pyr_contract, require_misc=False, rule_tag="[REG-VAL-12]")
        r9_stats: Dict[str, Dict[str, Any]] = {}
        for d_p, m_nm in ((sh_dir, "pedestrian"), (tr_dir, "transit")):
            pq_e, _ = resolve_partition_parquet_expr(d_p, required_tiles=req_tiles)
            if pq_e:
                row = self.conn.execute(
                    f"SELECT COUNT(DISTINCT origin_h3)::BIGINT, COUNT(*)::BIGINT, "
                    f"ROUND(COUNT(*)::DOUBLE / NULLIF(COUNT(DISTINCT origin_h3), 0), 2) "
                    f"FROM {pq_e} WHERE mode = '{m_nm}' AND origin_res = 9"
                ).fetchone()
                if row and int(row[0] or 0) > 0:
                    r9_stats[m_nm] = {
                        "origin_res": 9, "origins": int(row[0]), "rows": int(row[1]),
                        "avg_targets_per_origin": float(row[2] or 0.0),
                    }
        return [], satisfied, sorted(sentinels), IsoExporterMixin.verify_multimodal_gtfs_coverage(r9_stats, min_ratio=min_tr_ratio), True

    def process_build_transit_isochrones(
        self, run_dir: Path, out_dir: Path, skip_health_check: bool = True,
        cache_layout: str = "h3_res6_v3", habitable_origins_parquet: Optional[Path] = None,
        publish_manifest: bool = True,
    ) -> Dict[str, Any]:
        if str(cache_layout).strip().lower() not in ("h3_res6_v3", "pyramid"):
            tagged_msg = f"[REG-VAL-12] Unsupported Stage 45 cache_layout={cache_layout!r}: legacy_v2 is retired; use 'h3_res6_v3'."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        v3_paths = resolve_valhalla_v3_cache_paths(self.config)
        toi_name, _ = IsoOriginsMixin.resolve_toi_bbox(self.config)
        req_tiles = compute_toi_required_h3_res6(self.config, toi_slug=toi_name)
        min_tr_ratio = float(self.config["global.valhalla_isochrone_min_transit_vs_ped_ratio"])
        force_rebuild = bool(self.config["infra_build_transit_isochrones.force_rebuild_transit_isochrones"])
        missing_t, skipped_t, sentinel_t, v3_reused_ratio, is_idemp = (
            (list(req_tiles), [], [], None, False) if force_rebuild else self._inspect_transit_pyramid_coverage(v3_paths, req_tiles, min_tr_ratio)
        )
        if is_idemp and not missing_t:
            status, computed_t, v3_ratio, complete_n = "skipped_idempotent", [], v3_reused_ratio, True
            logger.info(f"[REG-VAL-12] Skipping transit pyramid v3 isochrones rebuild (idempotent hit: TOI={toi_name}, tiles={len(req_tiles)}, sentinels={len(sentinel_t)}).")
        else:
            res_iso = ValhallaIsochronesTool(config=self.config).execute(
                toi_override=toi_name, h3_res6_override=list(req_tiles) if force_rebuild else missing_t,
                force_rebuild=force_rebuild, skip_health_check=skip_health_check, config_override=self.config,
                cache_layout="h3_res6_v3", habitable_origins_parquet=habitable_origins_parquet, scope_filter="profile",
            )
            v3_ratio, computed_t = res_iso["transit_vs_pedestrian_ratio"], list(res_iso["computed_tiles"])
            sentinel_t, skipped_t, complete_n = (
                sorted(set(sentinel_t) | set(res_iso["sentinel_tiles"])),
                [t for t in req_tiles if t not in set(computed_t)],
                bool(res_iso["complete_n_of_n"]),
            )
            status = "rebuilt" if (force_rebuild or len(computed_t) == len(req_tiles)) else "rebuilt_incremental"
        if publish_manifest:
            infra_mp = self.publish_infra_manifest_atomic(
                config=self.config, graph_hash=str(v3_paths["tiles_hash"]),
                toi_name=toi_name, run_id=run_dir.name, v3_paths=v3_paths,
            )
            maps_raw = str(self.config["global.infra_maps_dir"]).strip().strip('"').strip("'")
            maps_s = export_infra_maps(self.config) if (maps_raw and not (infra_mp.is_absolute() and not Path(maps_raw).is_absolute())) else None
            pruned_r = prune_valhalla_cache(self.config, prune_all=False) if bool(self.config["infra_build_transit_isochrones.prune_obsolete_cache"]) else None
            mp_str, maps_str, pruned_v = (
                infra_mp.as_posix(),
                maps_s["maps_dir"].as_posix() if maps_s is not None else "skipped",
                pruned_r if pruned_r is not None else "skipped",
            )
        else:
            mp_str, maps_str, pruned_v = "deferred_to_stage50", "deferred_to_stage50", "deferred_to_stage50"
        sh_dir, tr_dir = Path(v3_paths["shared_isochrones_dir"]), Path(v3_paths["transit_isochrones_dir"])
        tr_parts = list_h3_res6_partitions(tr_dir)
        val_parts = [tr_parts.get(t, tr_dir / format_h3_res6_v3_partition_filename(t, "isochrones_transit", str(v3_paths["gtfs_bundle_hash"]))) for t in req_tiles]
        comp_parts = [tr_parts.get(t, tr_dir / format_h3_res6_v3_partition_filename(t, "isochrones_transit", str(v3_paths["gtfs_bundle_hash"]))) for t in computed_t]
        v3_summary: Dict[str, Any] = {
            "cache_layout": "h3_res6_v3", "scope_filter": "profile", "status": status, "toi": toi_name,
            "osm_graph_hash": str(v3_paths["osm_graph_hash"]), "tiles_hash": str(v3_paths["tiles_hash"]),
            "graph_hash": str(v3_paths["tiles_hash"]), "profile_id": str(v3_paths["profile_id"]),
            "output_path": tr_dir, "output_dir": tr_dir, "shared_isochrones_dir": sh_dir, "transit_isochrones_dir": tr_dir,
            "required_tiles": req_tiles, "computed_tiles": computed_t, "skipped_tiles": skipped_t, "sentinel_tiles": sentinel_t,
            "complete_n_of_n": complete_n, "validated_partitions": val_parts, "computed_partitions": comp_parts,
            "manifest_path": Path(v3_paths["manifest_path"]).as_posix(),
            "profile_manifest_path": Path(v3_paths["profile_manifest_path"]).as_posix(),
            "transit_vs_pedestrian_ratio": v3_ratio, "infra_manifest_path": mp_str, "infra_maps_dir": maps_str, "pruned_cache": pruned_v,
        }
        if bool(self.config["infra_build_transit_isochrones.export_ascii_reports"]):
            reports_dir = out_dir / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            rows: List[Tuple[str, ...]] = [
                ("status", str(v3_summary["status"])), ("toi", str(v3_summary["toi"])),
                ("graph_hash", str(v3_summary["graph_hash"])), ("isochrones_path", str(v3_summary["output_path"])),
                ("transit_vs_pedestrian_ratio", str(v3_summary["transit_vs_pedestrian_ratio"])),
                ("infra_manifest_path", str(v3_summary["infra_manifest_path"])), ("pruned_cache", str(v3_summary["pruned_cache"])),
            ]
            tbl = format_ascii_table(("Metric", "Value"), rows)
            (reports_dir / "01_report_infra_build_transit_isochrones.txt").write_text(
                f"=== INFRA STAGE 45: PROFILE-SCOPED GTFS TRANSIT ISOCHRONES & MANIFEST PUBLISH ===\n\n{tbl}\n",
                encoding="utf-8",
            )
        return v3_summary
