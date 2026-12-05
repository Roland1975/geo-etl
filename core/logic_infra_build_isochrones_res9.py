# core/logic_infra_build_isochrones_res9.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.infra_build_isochrones_res9 import InfraManifestPublisherMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_cache import (
    prune_valhalla_cache,
    resolve_valhalla_cache_paths,
)
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions, resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_manifest_refs import format_h3_res6_partition_filename
from core.utils.execution.exec_valhalla_v3_layout import (
    format_h3_res6_v3_partition_filename,
    resolve_valhalla_v3_cache_paths,
)
from core.utils.geometry.halo_envelope import compute_halo_bbox
from tools.build_valhalla_isochrones import ValhallaIsochronesTool
from tools.export_infra_maps import export_infra_maps
from tools.mixins.build_valhalla_isochrones.mixin_iso_exporter import IsoExporterMixin
from tools.mixins.build_valhalla_isochrones.mixin_iso_origins import IsoOriginsMixin

logger = logging.getLogger(__name__)


class InfraBuildIsochronesRes9Processor(InfraManifestPublisherMixin, BaseProcessor):
    """[REG-VAL-10], [REG-VAL-11], [REG-VAL-12] & [GLOBAL-ARC-52] Incremental H3 Res 6 isochrones & infra_manifest publisher."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def _inspect_tile_coverage(
        self,
        cache_info: Dict[str, Any],
        toi_name: str,
        toi_bbox: Sequence[float],
        req_tiles: Sequence[str],
        min_tr_ratio: float,
    ) -> Tuple[List[str], List[str], Optional[float]]:
        iso_dir: Path = cache_info["isochrones_res9_dir"]
        profile_manifest_path: Path = cache_info["profile_manifest_path"]
        if not (iso_dir.is_dir() and profile_manifest_path.is_file()):
            return list(req_tiles), [], None
        doc = json.loads(profile_manifest_path.read_text(encoding="utf-8"))
        expected_hash = str(cache_info["tiles_hash"])
        if not isinstance(doc, dict) or doc.get("profile_id") != cache_info["profile_id"]:
            return list(req_tiles), [], None
        if doc.get("tiles_hash") != expected_hash and doc.get("graph_hash") != expected_hash:
            return list(req_tiles), [], None
        iso_meta = doc.get("tables", {}).get("valhalla_isochrones_res9")
        tiles_meta = iso_meta.get("tiles") if isinstance(iso_meta, dict) else None
        if not isinstance(tiles_meta, dict):
            return list(req_tiles), [], None

        disk_parts = list_h3_res6_partitions(iso_dir)
        satisfied: List[str] = []
        missing: List[str] = []
        for t in req_tiles:
            tile_p = disk_parts.get(t)
            t_meta = tiles_meta.get(t)
            is_ok = False
            if tile_p is not None and tile_p.is_file() and isinstance(t_meta, dict):
                st = t_meta.get("status")
                if st == "complete":
                    is_ok = True
                elif st == "partial":
                    cov_tois = t_meta.get("covered_tois")
                    if isinstance(cov_tois, list):
                        for c_toi in cov_tois:
                            c_str = str(c_toi).strip()
                            if c_str == toi_name:
                                is_ok = True
                                break
                            c_key = f"global.toi_{c_str}"
                            if c_key in self.config:
                                cb = self.config[c_key]
                                if (
                                    isinstance(cb, (list, tuple))
                                    and len(cb) == 4
                                    and float(cb[0]) <= toi_bbox[0]
                                    and float(cb[1]) <= toi_bbox[1]
                                    and float(cb[2]) >= toi_bbox[2]
                                    and float(cb[3]) >= toi_bbox[3]
                                ):
                                    is_ok = True
                                    break
            if is_ok:
                satisfied.append(t)
            else:
                missing.append(t)

        if missing:
            return missing, satisfied, None
        raw_ratio = iso_meta.get("transit_vs_pedestrian_ratio")
        if raw_ratio is None or float(raw_ratio) <= min_tr_ratio:
            return list(req_tiles), [], None
        contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        for t in req_tiles:
            ParquetContractValidator.validate_file(
                self.conn, disk_parts[t], contract, require_misc=False, rule_tag="[REG-VAL-12]"
            )
        modes = iso_meta.get("modes")
        ratio = (
            IsoExporterMixin.verify_multimodal_gtfs_coverage(modes, min_ratio=min_tr_ratio)
            if isinstance(modes, dict) and modes
            else float(raw_ratio)
        )
        return [], satisfied, ratio

    def _inspect_pyramid_coverage(
        self, v3_paths: Dict[str, Any], req_tiles: Sequence[str], min_tr_ratio: float,
    ) -> Tuple[List[str], List[str], List[str], Optional[float], bool]:
        sh_dir, tr_dir = Path(v3_paths["shared_isochrones_dir"]), Path(v3_paths["transit_isochrones_dir"])
        m_path, pm_path = Path(v3_paths["manifest_path"]), Path(v3_paths["profile_manifest_path"])
        if not (sh_dir.is_dir() and tr_dir.is_dir() and m_path.is_file() and pm_path.is_file()):
            return list(req_tiles), [], [], None, False
        m_doc, p_doc = json.loads(m_path.read_text(encoding="utf-8")), json.loads(pm_path.read_text(encoding="utf-8"))
        if not isinstance(m_doc, dict) or not isinstance(p_doc, dict) or m_doc.get("osm_graph_hash") != v3_paths["osm_graph_hash"] or p_doc.get("profile_id") != v3_paths["profile_id"] or p_doc.get("gtfs_bundle_hash") != v3_paths["gtfs_bundle_hash"]:
            return list(req_tiles), [], [], None, False
        sh_meta = m_doc.get("tables", {}).get("shared_isochrones", {}).get("tiles")
        tr_meta = p_doc.get("tables", {}).get("transit_isochrones", {}).get("tiles")
        if not isinstance(sh_meta, dict) or not isinstance(tr_meta, dict):
            return list(req_tiles), [], [], None, False
        sh_parts, tr_parts = list_h3_res6_partitions(sh_dir), list_h3_res6_partitions(tr_dir)
        missing: List[str] = []; satisfied: List[str] = []; sentinels: List[str] = []
        for t in req_tiles:
            sm, tm = sh_meta.get(t), tr_meta.get(t)
            ok_sh = t in sh_parts and sh_parts[t].is_file() and isinstance(sm, dict) and sm.get("status") == "complete"
            ok_tr = t in tr_parts and tr_parts[t].is_file() and isinstance(tm, dict) and tm.get("status") == "complete"
            if ok_sh and ok_tr:
                satisfied.append(t)
                if (isinstance(sm, dict) and (sm.get("sentinel") or int(sm.get("rows", 0)) == 0)) or (isinstance(tm, dict) and (tm.get("sentinel") or int(tm.get("rows", 0)) == 0)):
                    sentinels.append(t)
            else:
                missing.append(t)
        if missing: return missing, satisfied, sorted(sentinels), None, False
        pyr_contract = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        for t in req_tiles:
            ParquetContractValidator.validate_file(self.conn, sh_parts[t], pyr_contract, require_misc=False, rule_tag="[REG-VAL-12]")
            ParquetContractValidator.validate_file(self.conn, tr_parts[t], pyr_contract, require_misc=False, rule_tag="[REG-VAL-12]")
        r9_stats: Dict[str, Dict[str, Any]] = {}
        for d_p, m_nm in ((sh_dir, "pedestrian"), (tr_dir, "transit")):
            pq_e, _ = resolve_partition_parquet_expr(d_p, required_tiles=req_tiles)
            if pq_e:
                row = self.conn.execute(f"SELECT COUNT(DISTINCT origin_h3)::BIGINT, COUNT(*)::BIGINT, ROUND(COUNT(*)::DOUBLE / NULLIF(COUNT(DISTINCT origin_h3), 0), 2) FROM {pq_e} WHERE mode = '{m_nm}' AND origin_res = 9").fetchone()
                if row and int(row[0] or 0) > 0:
                    r9_stats[m_nm] = {"origin_res": 9, "origins": int(row[0]), "rows": int(row[1]), "avg_targets_per_origin": float(row[2] or 0.0)}
        return [], satisfied, sorted(sentinels), IsoExporterMixin.verify_multimodal_gtfs_coverage(r9_stats, min_ratio=min_tr_ratio), True

    def process_build_isochrones_res9(
        self, run_dir: Path, out_dir: Path, skip_health_check: bool = True,
        cache_layout: str = "legacy_v2", habitable_origins_parquet: Optional[Path] = None,
        publish_manifest: bool = True,
    ) -> Dict[str, Any]:
        if str(cache_layout).strip().lower() in ("h3_res6_v3", "pyramid"):
            v3_paths = resolve_valhalla_v3_cache_paths(self.config)
            toi_name, _ = IsoOriginsMixin.resolve_toi_bbox(self.config)
            req_tiles = compute_toi_required_h3_res6(self.config, toi_slug=toi_name)
            min_tr_ratio, force_rebuild = float(self.config["global.valhalla_isochrone_min_transit_vs_ped_ratio"]), bool(self.config["infra_build_isochrones_res9.force_rebuild_isochrones"])
            missing_t, skipped_t, sentinel_t, v3_reused_ratio, is_idemp = (list(req_tiles), [], [], None, False) if force_rebuild else self._inspect_pyramid_coverage(v3_paths, req_tiles, min_tr_ratio)
            if is_idemp and not missing_t:
                status, computed_t, v3_ratio, complete_n = "skipped_idempotent", [], v3_reused_ratio, True
                logger.info(f"[REG-VAL-12] Skipping pyramid v3 isochrones rebuild (idempotent hit: TOI={toi_name}, tiles={len(req_tiles)}, sentinels={len(sentinel_t)}).")
            else:
                res_iso = ValhallaIsochronesTool(config=self.config).execute(
                    toi_override=toi_name, h3_res6_override=list(req_tiles) if force_rebuild else missing_t,
                    force_rebuild=force_rebuild, skip_health_check=skip_health_check, config_override=self.config,
                    cache_layout="h3_res6_v3", habitable_origins_parquet=habitable_origins_parquet,
                )
                v3_ratio, computed_t = res_iso["transit_vs_pedestrian_ratio"], list(res_iso["computed_tiles"])
                sentinel_t, skipped_t, complete_n = sorted(set(sentinel_t) | set(res_iso["sentinel_tiles"])), [t for t in req_tiles if t not in set(computed_t)], bool(res_iso["complete_n_of_n"])
                status = "rebuilt" if (force_rebuild or len(computed_t) == len(req_tiles)) else "rebuilt_incremental"
            if publish_manifest:
                infra_mp = self.publish_infra_manifest_atomic(config=self.config, graph_hash=str(v3_paths["tiles_hash"]), toi_name=toi_name, run_id=run_dir.name)
                maps_raw = str(self.config["global.infra_maps_dir"]).strip().strip('"').strip("'")
                maps_s = export_infra_maps(self.config) if (maps_raw and not (infra_mp.is_absolute() and not Path(maps_raw).is_absolute())) else None
                pruned_r = prune_valhalla_cache(self.config, prune_all=False) if bool(self.config["infra_build_isochrones_res9.prune_obsolete_cache"]) else None
                mp_str, maps_str, pruned_v = infra_mp.as_posix(), (maps_s["maps_dir"].as_posix() if maps_s is not None else "skipped"), (pruned_r if pruned_r is not None else "skipped")
            else:
                mp_str, maps_str, pruned_v = "deferred_to_stage50", "deferred_to_stage50", "deferred_to_stage50"
            sh_dir, tr_dir = Path(v3_paths["shared_isochrones_dir"]), Path(v3_paths["transit_isochrones_dir"])
            sh_parts, tr_parts = list_h3_res6_partitions(sh_dir), list_h3_res6_partitions(tr_dir)
            val_parts = [sh_parts.get(t, sh_dir / format_h3_res6_v3_partition_filename(t, "isochrones_shared", str(v3_paths["osm_graph_hash"]))) for t in req_tiles] + [tr_parts.get(t, tr_dir / format_h3_res6_v3_partition_filename(t, "isochrones_transit", str(v3_paths["gtfs_bundle_hash"]))) for t in req_tiles]
            v3_summary: Dict[str, Any] = {
                "cache_layout": "h3_res6_v3", "status": status, "toi": toi_name, "osm_graph_hash": str(v3_paths["osm_graph_hash"]),
                "tiles_hash": str(v3_paths["tiles_hash"]), "graph_hash": str(v3_paths["tiles_hash"]), "profile_id": str(v3_paths["profile_id"]),
                "output_path": sh_dir, "output_dir": sh_dir, "shared_isochrones_dir": sh_dir, "transit_isochrones_dir": tr_dir,
                "required_tiles": req_tiles, "computed_tiles": computed_t, "skipped_tiles": skipped_t, "sentinel_tiles": sentinel_t,
                "complete_n_of_n": complete_n, "validated_partitions": val_parts, "manifest_path": Path(v3_paths["manifest_path"]).as_posix(),
                "profile_manifest_path": Path(v3_paths["profile_manifest_path"]).as_posix(), "transit_vs_pedestrian_ratio": v3_ratio,
                "infra_manifest_path": mp_str, "infra_maps_dir": maps_str, "pruned_cache": pruned_v,
            }
            if bool(self.config["infra_build_isochrones_res9.export_ascii_reports"]): self.generate_infra_isochrones_report(out_dir, v3_summary)
            return v3_summary

        cache_info = resolve_valhalla_cache_paths(self.config)
        tiles_hash = str(cache_info["tiles_hash"])
        profile_id = str(cache_info["profile_id"])
        iso_dir: Path = cache_info["isochrones_res9_dir"]
        profile_manifest_path: Path = cache_info["profile_manifest_path"]
        toi_name, toi_bbox = IsoOriginsMixin.resolve_toi_bbox(self.config)
        halo_km = float(self.config["global.halo_buffer_km"])
        eff_bbox = compute_halo_bbox(toi_bbox, halo_km)
        req_tiles = compute_toi_required_h3_res6(self.config, toi_slug=toi_name)
        min_tr_ratio = float(self.config["global.valhalla_isochrone_min_transit_vs_ped_ratio"])
        force_rebuild = bool(self.config["infra_build_isochrones_res9.force_rebuild_isochrones"])

        missing_tiles: List[str]
        skipped_tiles: List[str]
        reused_ratio: Optional[float]
        if force_rebuild:
            missing_tiles, skipped_tiles, reused_ratio = list(req_tiles), [], None
        else:
            missing_tiles, skipped_tiles, reused_ratio = self._inspect_tile_coverage(
                cache_info, toi_name, eff_bbox, req_tiles, min_tr_ratio
            )

        if reused_ratio is not None and not missing_tiles:
            status = "skipped_idempotent"
            computed_tiles: List[str] = []
            ratio: Optional[float] = reused_ratio
            logger.info(
                f"[REG-VAL-12] Skipping offline isochrones rebuild (idempotent hit: TOI={toi_name}, "
                f"profile={profile_id}, tiles={len(req_tiles)}, ratio={ratio:.2f}x, dir={iso_dir.as_posix()})."
            )
        else:
            target_tiles = list(req_tiles) if force_rebuild else missing_tiles
            res_iso = ValhallaIsochronesTool(config=self.config).execute(
                toi_override=toi_name,
                h3_res6_override=target_tiles,
                force_rebuild=force_rebuild,
                skip_health_check=skip_health_check,
                config_override=self.config,
            )
            ratio = res_iso["transit_vs_pedestrian_ratio"]
            computed_tiles = list(res_iso["computed_tiles"])
            computed_set = set(computed_tiles)
            skipped_tiles = [t for t in req_tiles if t not in computed_set]
            status = "rebuilt" if (force_rebuild or len(computed_tiles) == len(req_tiles)) else "rebuilt_incremental"

        if publish_manifest:
            infra_manifest_path = self.publish_infra_manifest_atomic(config=self.config, graph_hash=tiles_hash, toi_name=toi_name, run_id=run_dir.name)
            maps_raw = str(self.config["global.infra_maps_dir"]).strip().strip('"').strip("'")
            maps_summary = export_infra_maps(self.config) if (maps_raw and not (infra_manifest_path.is_absolute() and not Path(maps_raw).is_absolute())) else None
            pruned_res = prune_valhalla_cache(self.config, prune_all=False) if bool(self.config["infra_build_isochrones_res9.prune_obsolete_cache"]) else None
            mp_s, maps_s2, pr_s = infra_manifest_path.as_posix(), (maps_summary["maps_dir"].as_posix() if maps_summary is not None else "skipped"), (pruned_res if pruned_res is not None else "skipped")
        else:
            mp_s, maps_s2, pr_s = "deferred_to_stage50", "deferred_to_stage50", "deferred_to_stage50"

        final_parts = list_h3_res6_partitions(iso_dir)
        is_v2, gtfs_hash = str(cache_info["cache_layout"]) == "h3_res6_v2", str(cache_info["gtfs_bundle_hash"])
        summary: Dict[str, Any] = {
            "status": status, "toi": toi_name, "tiles_hash": tiles_hash, "graph_hash": tiles_hash, "profile_id": profile_id,
            "output_path": iso_dir, "output_dir": iso_dir, "required_tiles": req_tiles, "computed_tiles": computed_tiles, "skipped_tiles": skipped_tiles,
            "validated_partitions": [final_parts[t] if t in final_parts else (iso_dir / (format_h3_res6_partition_filename(t, "isochrones_res9", gtfs_hash) if is_v2 else f"h3_res6={t}.parquet")) for t in req_tiles],
            "computed_partitions": [final_parts[t] if t in final_parts else (iso_dir / (format_h3_res6_partition_filename(t, "isochrones_res9", gtfs_hash) if is_v2 else f"h3_res6={t}.parquet")) for t in computed_tiles],
            "profile_manifest_path": profile_manifest_path.as_posix(), "transit_vs_pedestrian_ratio": ratio,
            "infra_manifest_path": mp_s, "infra_maps_dir": maps_s2, "pruned_cache": pr_s,
        }
        if bool(self.config["infra_build_isochrones_res9.export_ascii_reports"]):
            self.generate_infra_isochrones_report(out_dir, summary)
        return summary
