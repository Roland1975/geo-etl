# core/logic_infra_build_isochrones_res9.py

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.engine import get_duckdb_connection
from core.mixins.infra_build_isochrones_res9 import InfraManifestPublisherMixin, IsoExporterMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_valhalla_cache import prune_valhalla_cache, resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
from core.utils.execution.exec_valhalla_v3_layout import (
    format_h3_res6_v3_partition_filename,
    resolve_valhalla_v3_cache_paths,
)
from core.utils.geometry.infra_maps_geojson import (
    build_osm_and_overture_footprints_geojson,
    build_profile_coverage_geojson,
    build_profiles_bboxes_geojson,
    build_toi_perimeters_crescendo_geojson,
)
from tools.build_valhalla_isochrones import ValhallaIsochronesTool
from tools.mixins.build_valhalla_isochrones.mixin_iso_origins import IsoOriginsMixin

logger = logging.getLogger(__name__)


def export_infra_maps(
    config: Mapping[str, Any],
    profile_override: Optional[str] = None,
    conn: Optional[duckdb.DuckDBPyConnection] = None,
) -> Dict[str, Any]:
    """[TOOL-DEVEX-02] [REG-VAL-11] Exports the 4 geojson.io diagnostic maps atomically into global.infra_maps_dir."""
    maps_raw = str(config["global.infra_maps_dir"]).strip().strip('"').strip("'")
    if not maps_raw:
        raise ValueError("[TOOL-DEVEX-02] [GLOBAL-ARC-25] Empty global.infra_maps_dir configuration.")
    maps_dir = Path(maps_raw)

    norm_prof = (
        profile_override.strip().strip('"').strip("'")
        if (profile_override is not None and profile_override.strip())
        else None
    )
    try:
        prof = resolve_active_gtfs_profile(config, profile_id_override=norm_prof)
    except (KeyError, ValueError) as exc:
        raise ValueError(f"[TOOL-DEVEX-02] [GLOBAL-ARC-27] Invalid GTFS profile selection: {exc}") from exc

    eff_cfg = dict(config)
    eff_cfg["global.active_gtfs_profile"] = str(prof["profile_id"])
    eff_cfg["global.active_osm_bundle"] = str(prof["osm_bundle_id"])
    cache_info = resolve_valhalla_cache_paths(eff_cfg)
    pid = str(cache_info["profile_id"])
    th = str(cache_info["tiles_hash"])

    owned_conn: Optional[duckdb.DuckDBPyConnection] = None
    active_conn = conn
    if active_conn is None and "global.overture_base_dir" in eff_cfg:
        act_dir = Path(str(eff_cfg["global.overture_base_dir"]).strip().strip('"').strip("'")) / "active"
        if act_dir.is_dir() and any(act_dir.glob("*/raw_divisions_division_area_*.parquet")):
            owned_conn = get_duckdb_connection(
                {"engine.mode": "memory", "engine.temp_dir": str(eff_cfg["engine.temp_dir"])},
                context_id="infra_maps_geojson",
            )
            active_conn = owned_conn

    try:
        p1 = build_profiles_bboxes_geojson(eff_cfg)
        p2 = build_toi_perimeters_crescendo_geojson(eff_cfg, conn=active_conn)
        p3 = build_profile_coverage_geojson(eff_cfg, profile_id_override=pid)
        p4 = build_osm_and_overture_footprints_geojson(eff_cfg, conn=active_conn)
    finally:
        if owned_conn is not None:
            owned_conn.close()

    maps_dir.mkdir(parents=True, exist_ok=True)
    files_out: Dict[str, Path] = {}
    counts_out: Dict[str, int] = {}
    for key, fname, payload in (
        ("profiles_bboxes", "01_profiles_bboxes.geojson", p1),
        ("toi_perimeters_crescendo", "02_toi_perimeters_crescendo.geojson", p2),
        ("profile_coverage", f"03_{pid}__{th}_coverage.geojson", p3),
        ("osm_and_overture_footprints", "04_osm_and_overture_footprints.geojson", p4),
    ):
        out_path = maps_dir / fname
        tmp_path = out_path.parent / f".{out_path.name}.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_path, out_path)
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"[TOOL-DEVEX-02] [GLOBAL-ARC-27] Atomic GeoJSON write failed for '{out_path.as_posix()}': {exc}"
            ) from exc
        files_out[key] = out_path
        counts_out[key] = len(payload["features"])
    return {
        "maps_dir": maps_dir,
        "profile_id": pid,
        "tiles_hash": th,
        "files": files_out,
        "feature_counts": counts_out,
    }


class InfraBuildIsochronesRes9Processor(InfraManifestPublisherMixin, IsoExporterMixin, BaseProcessor):
    """[REG-VAL-10], [REG-VAL-11], [REG-VAL-12] & [GLOBAL-ARC-52] OSM-only shared H3 Res 6 pyramid v3 isochrones & infra_manifest publisher."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def _inspect_pyramid_coverage(
        self, v3_paths: Dict[str, Any], req_tiles: Sequence[str], min_tr_ratio: float = 0.0,
    ) -> Tuple[List[str], List[str], List[str], Optional[float], bool]:
        _ = min_tr_ratio
        sh_dir = Path(v3_paths["shared_isochrones_dir"])
        m_path = Path(v3_paths["manifest_path"])
        if not (sh_dir.is_dir() and m_path.is_file()):
            return list(req_tiles), [], [], None, False
        m_doc = json.loads(m_path.read_text(encoding="utf-8"))
        if not isinstance(m_doc, dict) or m_doc.get("osm_graph_hash") != v3_paths["osm_graph_hash"]:
            return list(req_tiles), [], [], None, False
        sh_meta = m_doc.get("tables", {}).get("shared_isochrones", {}).get("tiles")
        if not isinstance(sh_meta, dict):
            return list(req_tiles), [], [], None, False
        sh_parts = list_h3_res6_partitions(sh_dir)
        missing: List[str] = []
        satisfied: List[str] = []
        sentinels: List[str] = []
        for t in req_tiles:
            sm = sh_meta.get(t)
            ok_sh = t in sh_parts and sh_parts[t].is_file() and isinstance(sm, dict) and sm.get("status") == "complete"
            if ok_sh:
                satisfied.append(t)
                if isinstance(sm, dict) and (sm.get("sentinel") or int(sm.get("rows", 0)) == 0):
                    sentinels.append(t)
            else:
                missing.append(t)
        if missing:
            return missing, satisfied, sorted(sentinels), None, False
        pyr_contract = ParquetContractValidator().get_contract("valhalla_isochrones_pyramid")
        for t in req_tiles:
            ParquetContractValidator.validate_file(self.conn, sh_parts[t], pyr_contract, require_misc=False, rule_tag="[REG-VAL-12]")
        return [], satisfied, sorted(sentinels), None, True

    def process_build_isochrones_res9(
        self, run_dir: Path, out_dir: Path, skip_health_check: bool = True,
        cache_layout: str = "h3_res6_v3", habitable_origins_parquet: Optional[Path] = None,
        publish_manifest: bool = True,
    ) -> Dict[str, Any]:
        if str(cache_layout).strip().lower() not in ("h3_res6_v3", "pyramid"):
            tagged_msg = f"[REG-VAL-12] Unsupported Stage 40 cache_layout={cache_layout!r}: legacy_v2 is retired; use 'h3_res6_v3'."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        v3_paths = resolve_valhalla_v3_cache_paths(self.config)
        toi_name, _ = IsoOriginsMixin.resolve_toi_bbox(self.config)
        req_tiles = compute_toi_required_h3_res6(self.config, toi_slug=toi_name)
        force_rebuild = bool(self.config["infra_build_isochrones_res9.force_rebuild_isochrones"])
        missing_t, skipped_t, sentinel_t, v3_reused_ratio, is_idemp = (
            (list(req_tiles), [], [], None, False) if force_rebuild else self._inspect_pyramid_coverage(v3_paths, req_tiles)
        )
        if is_idemp and not missing_t:
            status, computed_t, v3_ratio, complete_n = "skipped_idempotent", [], v3_reused_ratio, True
            logger.info(f"[REG-VAL-12] Skipping shared OSM pyramid v3 isochrones rebuild (idempotent hit: TOI={toi_name}, tiles={len(req_tiles)}, sentinels={len(sentinel_t)}).")
        else:
            res_iso = ValhallaIsochronesTool(config=self.config).execute(
                toi_override=toi_name, h3_res6_override=list(req_tiles) if force_rebuild else missing_t,
                force_rebuild=force_rebuild, skip_health_check=skip_health_check, config_override=self.config,
                cache_layout="h3_res6_v3", habitable_origins_parquet=habitable_origins_parquet, scope_filter="shared",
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
            pruned_r = prune_valhalla_cache(self.config, prune_all=False) if bool(self.config["infra_build_isochrones_res9.prune_obsolete_cache"]) else None
            mp_str, maps_str, pruned_v = (
                infra_mp.as_posix(),
                maps_s["maps_dir"].as_posix() if maps_s is not None else "skipped",
                pruned_r if pruned_r is not None else "skipped",
            )
        else:
            mp_str, maps_str, pruned_v = "deferred_to_stage50", "deferred_to_stage50", "deferred_to_stage50"
        sh_dir, tr_dir = Path(v3_paths["shared_isochrones_dir"]), Path(v3_paths["transit_isochrones_dir"])
        sh_parts = list_h3_res6_partitions(sh_dir)
        val_parts = [sh_parts.get(t, sh_dir / format_h3_res6_v3_partition_filename(t, "isochrones_shared", str(v3_paths["osm_graph_hash"]))) for t in req_tiles]
        comp_parts = [sh_parts.get(t, sh_dir / format_h3_res6_v3_partition_filename(t, "isochrones_shared", str(v3_paths["osm_graph_hash"]))) for t in computed_t]
        v3_summary: Dict[str, Any] = {
            "cache_layout": "h3_res6_v3", "scope_filter": "shared", "status": status, "toi": toi_name,
            "osm_graph_hash": str(v3_paths["osm_graph_hash"]), "tiles_hash": str(v3_paths["tiles_hash"]),
            "graph_hash": str(v3_paths["tiles_hash"]), "profile_id": str(v3_paths["profile_id"]),
            "output_path": sh_dir, "output_dir": sh_dir, "shared_isochrones_dir": sh_dir, "transit_isochrones_dir": tr_dir,
            "required_tiles": req_tiles, "computed_tiles": computed_t, "skipped_tiles": skipped_t, "sentinel_tiles": sentinel_t,
            "complete_n_of_n": complete_n, "validated_partitions": val_parts, "computed_partitions": comp_parts,
            "manifest_path": Path(v3_paths["manifest_path"]).as_posix(),
            "profile_manifest_path": Path(v3_paths["profile_manifest_path"]).as_posix(),
            "transit_vs_pedestrian_ratio": v3_ratio, "infra_manifest_path": mp_str, "infra_maps_dir": maps_str, "pruned_cache": pruned_v,
        }
        if bool(self.config["infra_build_isochrones_res9.export_ascii_reports"]):
            self.generate_infra_isochrones_report(out_dir, v3_summary)
        return v3_summary
