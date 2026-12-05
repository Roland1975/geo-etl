# core/mixins/infra_build_isochrones_res9/mixin_infra_manifest_publisher.py

from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.utils.config.infra_prepared_resolver import load_infra_prepared_manifest
from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint, resolve_active_gtfs_profile
from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path
from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint
from core.utils.execution.exec_valhalla_h3_coverage import compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
from core.utils.execution.exec_valhalla_manifest_refs import resolve_valhalla_cache_dir_names
from core.utils.geometry.halo_envelope import compute_halo_bbox, load_perimeter_spec
from core.utils.stats.stats_ascii_formatter import format_ascii_table
from core.utils.time_capsule.capsule_lineage import compute_cache_res6_hash, compute_valhalla_graph_hash

logger = logging.getLogger(__name__)


class InfraManifestPublisherMixin:
    """[REG-VAL-11], [REG-VAL-12] & [GLOBAL-ARC-52] Atomic infra_v3 infra_manifest.json publisher and ASCII reporter."""

    @staticmethod
    def publish_infra_manifest_atomic(
        config: Dict[str, Any], graph_hash: str, toi_name: str, run_id: str,
        overture_lineage: Optional[Dict[str, Any]] = None, v3_paths: Optional[Dict[str, Any]] = None,
    ) -> Path:
        manifest_path = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        tiles_hash = str(graph_hash).strip()
        active_profile = resolve_active_gtfs_profile(config)
        profile_id, osm_bundle_id = str(active_profile["profile_id"]), str(active_profile["osm_bundle_id"])
        ref_date, ref_time = str(active_profile["transit_reference_date"]), str(active_profile["transit_reference_time"])
        gtfs_bundle_hash, _ = compute_gtfs_bundle_fingerprint(config)
        osm_rel, gtfs_rel = str(config["global.osm_release"]).strip().strip('"').strip("'"), str(config["global.gtfs_release"]).strip().strip('"').strip("'")
        gtfs_patched_base = Path(str(config["global.gtfs_patched_base_dir"]).strip().strip('"').strip("'"))
        transit_base = Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'"))
        tiles_base = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
        cache_base = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
        cache_dir_name, profile_dir_name = resolve_valhalla_cache_dir_names(osm_bundle_id, tiles_hash, profile_id, gtfs_bundle_hash)
        cache_dir = cache_base / cache_dir_name

        lock_path = resolve_infra_swap_lock_path(config)
        with infra_swap_lock(lock_path, exclusive=True):
            legacy_fp: Optional[str] = None; previous_revision_id: Optional[str] = None; tois_set = {toi_name}
            if manifest_path.is_file():
                existing = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    prev_rev = existing.get("revision_id")
                    if isinstance(prev_rev, str) and prev_rev.strip(): previous_revision_id = prev_rev.strip()
                    same_tiles = existing.get("tiles_hash") == tiles_hash or existing.get("graph_hash") == tiles_hash
                    if same_tiles and isinstance(existing.get("legacy_fingerprint"), str) and existing["legacy_fingerprint"]: legacy_fp = existing["legacy_fingerprint"]
                    if same_tiles and existing.get("active_gtfs_profile") == profile_id and isinstance(existing.get("isochrones_coverage_tois"), list):
                        tois_set.update(t.strip() for t in existing["isochrones_coverage_tois"] if isinstance(t, str) and t.strip())

            now_utc = datetime.now(timezone.utc)
            revisions_dir, profiles_dir = manifest_path.parent / "revisions", manifest_path.parent / "profiles"
            revisions_dir.mkdir(parents=True, exist_ok=True); profiles_dir.mkdir(parents=True, exist_ok=True)
            base_rev = f"REV_{now_utc.strftime('%Y%m%dT%H%M%S')}_{profile_id}_{tiles_hash}"
            revision_id, rev_seq = base_rev, 1
            while (revisions_dir / f"{revision_id}.json").exists():
                revision_id = f"{base_rev}_{rev_seq}"; rev_seq += 1

            prof_cache_dir = cache_dir / "profiles" / profile_dir_name
            prof_manifest_p = prof_cache_dir / "profile_cache_manifest.json"
            iso_dir = prof_cache_dir / "valhalla_isochrones_res9"
            iso_monolith = prof_cache_dir / "valhalla_isochrones_res9.parquet"
            pm_doc: Dict[str, Any] = {}
            if prof_manifest_p.is_file():
                try:
                    loaded_pm = json.loads(prof_manifest_p.read_text(encoding="utf-8"))
                    if isinstance(loaded_pm, dict):
                        pm_doc = loaded_pm
                except (OSError, ValueError) as exc:
                    logger.warning("[REG-VAL-12] Ignoring unreadable profile manifest %s: %s", prof_manifest_p.as_posix(), exc)
            pm_tables = pm_doc.get("tables") if isinstance(pm_doc.get("tables"), dict) else {}
            iso_entry = pm_tables.get("valhalla_isochrones_res9") if isinstance(pm_tables, dict) else None
            tiles_meta = iso_entry.get("tiles") if isinstance(iso_entry, dict) else None
            disk_parts = list_h3_res6_partitions(iso_dir)
            valid_tiles: Dict[str, Dict[str, Any]] = (
                {
                    t: m for t, m in tiles_meta.items()
                    if isinstance(m, dict) and t in disk_parts and m.get("status") in ("complete", "partial")
                }
                if isinstance(tiles_meta, dict) else {}
            )
            covered_cnt = len(valid_tiles)
            complete_cnt = sum(1 for m in valid_tiles.values() if m.get("status") == "complete")
            pm_layout = str(pm_doc.get("cache_layout", "")).strip()
            cache_layout = (
                pm_layout
                if pm_layout in ("h3_res6_v1", "h3_res6_v2")
                else ("h3_res6_v2" if (bool(valid_tiles) or bool(disk_parts) or not iso_monolith.is_file()) else "monolithic")
            )
            cand_tois = set(tois_set)
            for m_meta in valid_tiles.values():
                raw_ct = m_meta.get("covered_tois")
                if isinstance(raw_ct, list):
                    for ct in raw_ct:
                        if isinstance(ct, str) and ct.strip():
                            cand_tois.add(ct.strip())
            if valid_tiles:
                coverage_tois: List[str] = []
                for c_toi in sorted(cand_tois):
                    c_key = f"global.toi_{c_toi}"
                    if c_key in config:
                        spec_c = load_perimeter_spec(config, c_toi, require_enabled=False)
                        c_halo = float(spec_c["halo_buffer_km"]) if spec_c is not None else float(config["global.halo_buffer_km"])
                        ab = compute_halo_bbox([float(x) for x in config[c_key]], c_halo)
                        req_t = compute_toi_required_h3_res6(config, toi_slug=c_toi, profile_id_override=profile_id)
                        all_ok = bool(req_t)
                        for t_hex in req_t:
                            t_m = valid_tiles.get(t_hex)
                            if t_m is None:
                                all_ok = False
                                break
                            if t_m.get("status") == "complete":
                                continue
                            raw_t_cov = t_m.get("covered_tois")
                            t_cov_list = [str(x).strip() for x in (raw_t_cov if isinstance(raw_t_cov, list) else []) if isinstance(x, str) and x.strip()]
                            t_ok = c_toi in t_cov_list
                            if not t_ok:
                                for cov_t in t_cov_list:
                                    cov_k = f"global.toi_{cov_t}"
                                    if cov_k in config:
                                        cb = [float(x) for x in config[cov_k]]
                                        if len(ab) == 4 and len(cb) == 4 and cb[0] <= ab[0] and cb[1] <= ab[1] and cb[2] >= ab[2] and cb[3] >= ab[3]:
                                            t_ok = True
                                            break
                            if not t_ok:
                                all_ok = False
                                break
                        if all_ok:
                            coverage_tois.append(c_toi)
                    elif any(c_toi in (m_meta.get("covered_tois") or []) for m_meta in valid_tiles.values()):
                        coverage_tois.append(c_toi)
            else:
                coverage_tois = sorted(tois_set)

            compiled_h3_res6_tiles: List[str] = sorted(valid_tiles.keys())
            prep_manifest: Optional[Dict[str, Any]] = None
            try:
                prep_manifest = load_infra_prepared_manifest(config)
            except (OSError, ValueError) as exc:
                logger.warning("[REG-VAL-11] Ignoring unreadable infra prepared manifest: %s", exc)
            drop_date = ""
            if "global.active_infra_drop" in config:
                drop_date = str(config["global.active_infra_drop"]).strip().strip('"').strip("'")
            if not drop_date and isinstance(prep_manifest, dict) and "drop_id" in prep_manifest:
                drop_date = str(prep_manifest["drop_id"]).strip()
            if not drop_date:
                drop_date = osm_rel

            osm_pbf_hash = ""
            if (
                isinstance(prep_manifest, dict)
                and "pbf_output_sha256" in prep_manifest
                and str(prep_manifest["pbf_output_sha256"]).strip()
                and osm_bundle_id == "benelux_fr_de__osm"
            ):
                osm_pbf_hash = str(prep_manifest["pbf_output_sha256"]).strip()
            else:
                _, fp_manifest = compute_valhalla_graph_fingerprint(config)
                if isinstance(fp_manifest.get("osm_pbf"), dict) and fp_manifest["osm_pbf"].get("sample_sha256"):
                    osm_pbf_hash = str(fp_manifest["osm_pbf"]["sample_sha256"]).strip()
                elif isinstance(fp_manifest.get("osm_pbfs"), list):
                    shas = sorted(
                        str(it["sample_sha256"]).strip()
                        for it in fp_manifest["osm_pbfs"]
                        if isinstance(it, dict) and it.get("sample_sha256")
                    )
                    if shas:
                        osm_pbf_hash = hashlib.sha256(json.dumps(shas, separators=(",", ":")).encode("utf-8")).hexdigest()

            valhalla_graph_hash = compute_valhalla_graph_hash(
                tiles_hash, osm_pbf_hash, gtfs_bundle_hash, compiled_h3_res6_tiles
            )
            cache_res6_hash = compute_cache_res6_hash(
                tiles_hash,
                gtfs_bundle_hash,
                profile_id,
                compiled_h3_res6_tiles,
                {
                    "edges_res11_cache": cache_dir / "edges_res11_cache",
                    "macro_edges_res9_cache": cache_dir / "macro_edges_res9_cache",
                    "transit_probes_res9_cache": prof_cache_dir / "transit_probes_res9_cache",
                    "valhalla_isochrones_res9": iso_dir,
                },
            )

            doc: Dict[str, Any] = {
                "schema_version": "infra_v3",
                "revision_id": revision_id,
                "previous_revision_id": previous_revision_id,
                "active_gtfs_profile": profile_id,
                "osm_bundle_id": osm_bundle_id,
                "drop_date": drop_date,
                "osm_pbf_hash": osm_pbf_hash,
                "gtfs_bundle_hash": gtfs_bundle_hash,
                "tiles_hash": tiles_hash,
                "graph_hash": tiles_hash,
                "valhalla_graph_hash": valhalla_graph_hash,
                "cache_res6_hash": cache_res6_hash,
                "compiled_h3_res6_tiles": compiled_h3_res6_tiles,
                "osm_release": osm_rel,
                "gtfs_release": gtfs_rel,
                "transit_reference_date": ref_date,
                "transit_reference_time": ref_time,
                "producer_run_id": run_id,
                "updated_at_utc": now_utc.isoformat(),
                "cache_layout": cache_layout,
                "isochrones_covered_h3_res6_count": covered_cnt,
                "isochrones_complete_h3_res6_count": complete_cnt,
                "isochrones_coverage_tois": coverage_tois,
                "active_artifacts": {
                    "gtfs_patched": (gtfs_patched_base / gtfs_bundle_hash).as_posix(),
                    "transit_baseline": (transit_base / gtfs_bundle_hash).as_posix(),
                    "valhalla_tiles": (tiles_base / tiles_hash).as_posix(),
                    "valhalla_tiles_active": (tiles_base / "active").as_posix(),
                    "valhalla_tiles_tar": (tiles_base / "active" / "valhalla_tiles.tar").as_posix(),
                    "valhalla_cache": cache_dir.as_posix(),
                    "valhalla_profile_cache": prof_cache_dir.as_posix(),
                },
            }
            if legacy_fp is not None:
                doc["legacy_fingerprint"] = legacy_fp
            if isinstance(overture_lineage, dict):
                for lk in ("overture_release", "overture_dataset", "overture_origins_hash", "overture_targets_hash", "routing_cfg_hash"):
                    if lk in overture_lineage:
                        doc[lk] = str(overture_lineage[lk])
            if isinstance(v3_paths, dict):
                doc["osm_graph_hash"] = str(v3_paths["osm_graph_hash"])
                doc["v3_cache_layout"] = "h3_res6_v3"
                doc["active_artifacts"]["valhalla_v3_cache"] = Path(v3_paths["cache_dir"]).as_posix()
                doc["active_artifacts"]["valhalla_v3_profile_cache"] = Path(v3_paths["profile_cache_dir"]).as_posix()
                v3_cm = json.loads(Path(v3_paths["manifest_path"]).read_text(encoding="utf-8")) if Path(v3_paths["manifest_path"]).is_file() else {}
                v3_pm = json.loads(Path(v3_paths["profile_manifest_path"]).read_text(encoding="utf-8")) if Path(v3_paths["profile_manifest_path"]).is_file() else {}
                v3_ct = v3_cm.get("tables") if isinstance(v3_cm, dict) and isinstance(v3_cm.get("tables"), dict) else {}
                v3_pt = v3_pm.get("tables") if isinstance(v3_pm, dict) and isinstance(v3_pm.get("tables"), dict) else {}
                v3_comp: Dict[str, Any] = {}
                for tk, src_t in (("shared_isochrones", v3_ct), ("transit_isochrones", v3_pt), ("edges_res11_cache", v3_ct), ("macro_edges_res9_cache", v3_ct), ("transit_probes_res9_cache", v3_pt)):
                    te = src_t.get(tk) if isinstance(src_t, dict) else None
                    v3_comp[tk] = {"complete": int(te.get("complete_tiles_count", 0)), "total": int(te.get("total_tiles_count", 0)), "is_complete_n_of_n": bool(te.get("is_complete_n_of_n", False))} if isinstance(te, dict) else {"complete": 0, "total": 0, "is_complete_n_of_n": False}
                doc["v3_tables_complete"] = v3_comp

            payload = json.dumps(doc, indent=2, sort_keys=True) + "\n"
            targets = (
                revisions_dir / f"{revision_id}.json",
                profiles_dir / f"{profile_id}.json",
                manifest_path,
            )
            for target_p in targets:
                tmp_path = target_p.parent / f".{target_p.name}.tmp.{os.getpid()}"
                try:
                    tmp_path.write_text(payload, encoding="utf-8")
                    os.replace(tmp_path, target_p)
                except Exception as exc:
                    tmp_path.unlink(missing_ok=True)
                    logger.error(f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Failed publishing {target_p}: {exc}")
                    raise RuntimeError(
                        f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Failed publishing {target_p}: {exc}"
                    ) from exc
        return manifest_path

    @staticmethod
    def generate_infra_isochrones_report(out_dir: Path, summary: Dict[str, Any]) -> Path:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        report_path = reports_dir / "01_report_infra_build_isochrones_res9.txt"
        rows: List[Tuple[str, ...]] = [
            ("status", str(summary["status"])),
            ("toi", str(summary["toi"])),
            ("graph_hash", str(summary["graph_hash"])),
            ("isochrones_path", str(summary["output_path"])),
            ("transit_vs_pedestrian_ratio", str(summary["transit_vs_pedestrian_ratio"])),
            ("infra_manifest_path", str(summary["infra_manifest_path"])),
            ("pruned_cache", str(summary["pruned_cache"])),
        ]
        tbl = format_ascii_table(("Metric", "Value"), rows)
        report_path.write_text(
            f"=== INFRA STAGE 40: OFFLINE ISOCHRONES RES 9 & INFRA MANIFEST PUBLISH ===\n\n{tbl}\n",
            encoding="utf-8",
        )
        return report_path
