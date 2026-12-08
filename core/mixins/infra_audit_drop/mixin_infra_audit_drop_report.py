# core/mixins/infra_audit_drop/mixin_infra_audit_drop_report.py

import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from core.utils.config.infra_prepared_resolver import load_infra_prepared_manifest
from core.utils.config.ssot_footprint_resolver import resolve_toi_context
from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint, resolve_active_gtfs_profile
from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint
from core.utils.execution.exec_valhalla_h3_coverage import compute_profile_required_h3_res6, compute_toi_required_h3_res6
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions
from core.utils.execution.exec_valhalla_manifest_refs import resolve_valhalla_cache_dir_names
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths
from core.utils.stats.stats_ascii_formatter import format_ascii_table


class InfraAuditDropReportMixin:
    """[GLOBAL-ARC-52] [GLOBAL-ARC-32] [GLOBAL-DEF-TOI] [TOOL-AUDIT-00] Read-only dry-run hashes, H3 Res 6 Crescendo plan & ASCII report mixin."""

    def audit_prepared_state(
        self: Any, config: Mapping[str, Any], drop_id: str, pbf_sha: Mapping[str, str], gtfs_sha: Mapping[str, str],
    ) -> Tuple[List[Dict[str, Any]], bool]:
        manifest: Optional[Dict[str, Any]] = None
        try: manifest = load_infra_prepared_manifest(config, drop_override=drop_id)
        except (ValueError, OSError): manifest = None
        prep_dir = Path(str(config["global.infra_prepared_dir"]).strip().strip('"').strip("'")) / drop_id
        pbf_out, gtfs_norm = prep_dir / "benelux_fr_de__osm.osm.pbf", prep_dir / "gtfs_normalized"
        pbf_match = manifest is not None and "pbf_inputs_sha256" in manifest and manifest["pbf_inputs_sha256"] == dict(pbf_sha)
        gtfs_match = manifest is not None and "gtfs_inputs_sha256" in manifest and manifest["gtfs_inputs_sha256"] == dict(gtfs_sha)
        up_to_date = bool(pbf_out.is_file() and gtfs_norm.is_dir() and pbf_match and gtfs_match)
        size_bytes = int(pbf_out.stat().st_size) if pbf_out.is_file() else 0
        details = f"pbf_out={pbf_out.is_file()} gtfs_norm={gtfs_norm.is_dir()} pbf_sha_match={pbf_match} gtfs_sha_match={gtfs_match}"
        row: Dict[str, Any] = {
            "check_scope": "prepared_state", "item_key": f"infra_prepared:{drop_id}", "country_iso2": "*",
            "status": "OK" if up_to_date else "WARN", "action_plan": "PREPARED_UP_TO_DATE" if up_to_date else "PREPARE_REQUIRED",
            "target_gtfs_bundle_hash": "", "target_tiles_hash": "", "size_bytes": size_bytes, "details": details,
        }
        return [row], up_to_date

    def simulate_profile_fingerprints_and_stages(
        self: Any, config: Mapping[str, Any], drop_id: str, profile_spec: Mapping[str, Any], prepared_up_to_date: bool,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        pid, bundle_id = str(profile_spec["profile_id"]), str(profile_spec["osm_bundle_id"])
        sim_cfg: Dict[str, Any] = dict(config)
        sim_cfg["global.active_gtfs_profile"], sim_cfg["global.active_osm_bundle"] = pid, bundle_id
        sim_cfg["global.active_infra_drop"], sim_cfg["global.osm_release"], sim_cfg["global.gtfs_release"] = drop_id, drop_id, drop_id
        try: gtfs_hash, _ = compute_gtfs_bundle_fingerprint(sim_cfg, profile_id_override=pid)
        except (FileNotFoundError, ValueError, KeyError, RuntimeError): gtfs_hash = "UNAVAILABLE"
        try: tiles_hash, _ = compute_valhalla_graph_fingerprint(sim_cfg)
        except (FileNotFoundError, ValueError, KeyError, RuntimeError): tiles_hash = "UNAVAILABLE"
        v3_paths: Optional[Dict[str, Any]] = None
        try: v3_paths = resolve_valhalla_v3_cache_paths(sim_cfg)
        except (FileNotFoundError, ValueError, KeyError, RuntimeError): v3_paths = None
        osm_graph_hash = str(v3_paths["osm_graph_hash"]) if v3_paths is not None else "UNAVAILABLE"

        infra_mp = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
        gtfs_patched_mp = Path(str(config["global.gtfs_patched_base_dir"]).strip().strip('"').strip("'")) / gtfs_hash / "gtfs_patched_manifest.json"
        baseline_mp = Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'")) / gtfs_hash / "transit_baseline_manifest.json"
        tiles_mp = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'")) / tiles_hash / "valhalla_tiles_manifest.json"
        vc_root = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
        if tiles_hash != "UNAVAILABLE" and gtfs_hash != "UNAVAILABLE":
            v2_cdir, v2_pdir = resolve_valhalla_cache_dir_names(bundle_id, tiles_hash, pid, gtfs_hash)
            v2_cache_base = (vc_root / v2_cdir) if (vc_root / v2_cdir).is_dir() else (vc_root / tiles_hash)
            v2_prof_dir = (v2_cache_base / "profiles" / v2_pdir) if (v2_cache_base / "profiles" / v2_pdir).is_dir() else (v2_cache_base / "profiles" / pid)
        else:
            v2_c = (vc_root / f"{bundle_id}__{tiles_hash}") if tiles_hash != "UNAVAILABLE" else None
            v2_cache_base = v2_c if (v2_c is not None and v2_c.is_dir()) else (vc_root / tiles_hash)
            v2_prof_dir = v2_cache_base / "profiles" / pid
        v2_cm, v2_pm = v2_cache_base / "cache_manifest.json", v2_prof_dir / "profile_cache_manifest.json"
        if v3_paths is not None:
            v3_cdir, v3_cm, v3_pm = Path(v3_paths["cache_dir"]), Path(v3_paths["manifest_path"]), Path(v3_paths["profile_manifest_path"])
            has_v3 = v3_cm.is_file() or v3_pm.is_file() or v3_cdir.is_dir()
        else:
            v3_cm, v3_pm, has_v3 = v2_cm, v2_pm, False
        use_v3 = v3_paths is not None and (has_v3 or not (v2_cm.is_file() or v2_pm.is_file()))
        cache_mp, prof_cache_mp = (v3_cm, v3_pm) if use_v3 else (v2_cm, v2_pm)
        layout = "h3_res6_v3" if use_v3 else "h3_res6_v2"

        loaded: Dict[str, Optional[Dict[str, Any]]] = {}
        for key, path in (("infra", infra_mp), ("gtfs_patched", gtfs_patched_mp), ("baseline", baseline_mp), ("tiles", tiles_mp), ("cache", cache_mp), ("prof_cache", prof_cache_mp)):
            if path.is_file():
                try:
                    raw_j = json.loads(path.read_text(encoding="utf-8"))
                    loaded[key] = raw_j if isinstance(raw_j, dict) else None
                except (OSError, json.JSONDecodeError, ValueError):
                    loaded[key] = None
            else:
                loaded[key] = None

        infra_m = loaded["infra"]
        active_tiles = str(infra_m["tiles_hash"]) if (infra_m is not None and "tiles_hash" in infra_m) else "NONE"
        active_gtfs = str(infra_m["gtfs_bundle_hash"]) if (infra_m is not None and "gtfs_bundle_hash" in infra_m) else "NONE"
        hashes_ok = gtfs_hash != "UNAVAILABLE" and tiles_hash != "UNAVAILABLE"
        cm_tbls: Dict[str, Any] = loaded["cache"]["tables"] if (loaded["cache"] is not None and "tables" in loaded["cache"] and isinstance(loaded["cache"]["tables"], dict)) else {}
        pm_tbls: Dict[str, Any] = loaded["prof_cache"]["tables"] if (loaded["prof_cache"] is not None and "tables" in loaded["prof_cache"] and isinstance(loaded["prof_cache"]["tables"], dict)) else {}
        rows: List[Dict[str, Any]] = [{
            "check_scope": "profile_fingerprint", "item_key": pid, "country_iso2": str(profile_spec["country_iso2"]),
            "status": "OK" if hashes_ok else "WARN",
            "action_plan": "HASH_MATCH_ACTIVE" if (hashes_ok and tiles_hash == active_tiles and gtfs_hash == active_gtfs) else "HASH_DELTA",
            "target_gtfs_bundle_hash": gtfs_hash, "target_tiles_hash": tiles_hash, "size_bytes": 0,
            "details": f"active_gtfs={active_gtfs} active_tiles={active_tiles} ref={profile_spec['transit_reference_date']}T{profile_spec['transit_reference_time']}",
        }]
        base_checks: Tuple[Tuple[str, bool, str], ...] = (
            ("infra_prepare", prepared_up_to_date, f"drop={drop_id}"),
            ("infra_prep_gtfs", gtfs_hash != "UNAVAILABLE" and loaded["gtfs_patched"] is not None, f"manifest={gtfs_patched_mp.is_file()}"),
            ("infra_build_transit_baseline", gtfs_hash != "UNAVAILABLE" and loaded["baseline"] is not None, f"manifest={baseline_mp.is_file()}"),
            ("infra_build_valhalla_graph", tiles_hash != "UNAVAILABLE" and loaded["tiles"] is not None, f"manifest={tiles_mp.is_file()}"),
        )
        if use_v3:
            cache_checks: Tuple[Tuple[str, bool, str], ...] = (
                ("infra_build_isochrones_res9", hashes_ok and loaded["cache"] is not None and ("shared_isochrones" in cm_tbls or not cm_tbls), f"layout={layout} shared_iso={'shared_isochrones' in cm_tbls} cache={cache_mp.is_file()}"),
                ("infra_build_transit_isochrones", hashes_ok and loaded["prof_cache"] is not None and ("transit_isochrones" in pm_tbls or not pm_tbls), f"layout={layout} transit_iso={'transit_isochrones' in pm_tbls} prof_cache={prof_cache_mp.is_file()}"),
                ("infra_build_routing_pillars", hashes_ok and loaded["cache"] is not None and "edges_res11_cache" in cm_tbls and "macro_edges_res9_cache" in cm_tbls, f"layout={layout} edges={'edges_res11_cache' in cm_tbls} macro={'macro_edges_res9_cache' in cm_tbls}"),
                ("infra_build_transit_probes", hashes_ok and loaded["prof_cache"] is not None and "transit_probes_res9_cache" in pm_tbls, f"layout={layout} probes={'transit_probes_res9_cache' in pm_tbls} prof_cache={prof_cache_mp.is_file()}"),
            )
        else:
            cache_checks = (
                ("infra_build_isochrones_res9", tiles_hash != "UNAVAILABLE" and loaded["cache"] is not None and loaded["prof_cache"] is not None, f"layout={layout} cache={cache_mp.is_file()} prof_cache={prof_cache_mp.is_file()}"),
                ("infra_build_transit_isochrones", tiles_hash != "UNAVAILABLE" and loaded["prof_cache"] is not None, f"layout={layout} prof_cache={prof_cache_mp.is_file()}"),
                ("infra_build_routing_pillars", tiles_hash != "UNAVAILABLE" and loaded["cache"] is not None and (("edges_res11_cache" in cm_tbls and "macro_edges_res9_cache" in cm_tbls) or not cm_tbls), f"layout={layout} cache={cache_mp.is_file()}"),
                ("infra_build_transit_probes", tiles_hash != "UNAVAILABLE" and loaded["prof_cache"] is not None and ("transit_probes_res9_cache" in pm_tbls or not pm_tbls), f"layout={layout} prof_cache={prof_cache_mp.is_file()}"),
            )
        stages_map: Dict[str, str] = {}
        for st_name, is_ready, detail_txt in (*base_checks, *cache_checks):
            act = "SKIP" if is_ready else "REBUILD"
            stages_map[st_name] = act
            rows.append({
                "check_scope": "stage_plan", "item_key": f"{st_name}@{pid}", "country_iso2": str(profile_spec["country_iso2"]),
                "status": "OK" if is_ready else "WARN", "action_plan": act,
                "target_gtfs_bundle_hash": gtfs_hash, "target_tiles_hash": tiles_hash, "size_bytes": 0, "details": detail_txt,
            })
        meta = {
            "profile_id": pid, "gtfs_bundle_hash": gtfs_hash, "tiles_hash": tiles_hash, "osm_graph_hash": osm_graph_hash,
            "cache_layout": layout, "active_gtfs_hash": active_gtfs, "active_tiles_hash": active_tiles, "stages": stages_map,
        }
        return rows, meta

    def audit_h3_res6_crescendo_plan(
        self: Any, config: Mapping[str, Any], profile_id: str, target_gtfs_hash: str,
        target_tiles_hash: str, active_tiles_hash: str, toi_tiles_cache: Dict[str, List[str]],
    ) -> List[Dict[str, Any]]:
        csv_path = Path(str(config["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'"))
        lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        toi_specs: List[Dict[str, Any]] = []
        for raw in csv.DictReader(lines):
            if raw["enabled"].strip().lower() == "true":
                spec = resolve_toi_context(config, toi_slug=raw["toi_slug"].strip(), require_enabled=False)
                if spec is not None: toi_specs.append(spec)
        toi_specs.sort(key=lambda s: (int(s["scale_order"]), str(s["toi_slug"])))

        prof_meta = resolve_active_gtfs_profile(config, profile_id_override=profile_id)
        poly_scope, prof_iso2 = str(prof_meta["prune_polygon_scope"]), str(prof_meta["country_iso2"])
        sim_cfg: Dict[str, Any] = dict(config)
        sim_cfg["global.active_gtfs_profile"], sim_cfg["global.active_osm_bundle"] = profile_id, str(prof_meta["osm_bundle_id"])
        drop_eff = str(config["global.active_infra_drop"]).strip().strip('"').strip("'")
        if drop_eff:
            sim_cfg["global.osm_release"], sim_cfg["global.gtfs_release"] = drop_eff, drop_eff

        use_v3 = False
        sh_iso_p: Set[str] = set()
        tr_iso_p: Set[str] = set()
        edges_p: Set[str] = set()
        macro_p: Set[str] = set()
        probes_p: Set[str] = set()
        iso_p: Set[str] = set()
        if target_tiles_hash != "UNAVAILABLE":
            v3_paths: Optional[Dict[str, Any]] = None
            try: v3_paths = resolve_valhalla_v3_cache_paths(sim_cfg)
            except (FileNotFoundError, ValueError, KeyError, RuntimeError): v3_paths = None
            if v3_paths is not None and (Path(v3_paths["cache_dir"]).is_dir() or Path(v3_paths["manifest_path"]).is_file()):
                use_v3 = True
                sh_iso_p = set(list_h3_res6_partitions(Path(v3_paths["shared_isochrones_dir"])))
                tr_iso_p = set(list_h3_res6_partitions(Path(v3_paths["transit_isochrones_dir"])))
                edges_p = set(list_h3_res6_partitions(Path(v3_paths["edges_res11_dir"])))
                macro_p = set(list_h3_res6_partitions(Path(v3_paths["macro_edges_res9_dir"])))
                probes_p = set(list_h3_res6_partitions(Path(v3_paths["transit_probes_res9_dir"])))
                iso_p = sh_iso_p & tr_iso_p
            else:
                vc_root = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))
                v2_bases = [d for d in sorted(vc_root.glob(f"*__{target_tiles_hash}")) if d.is_dir()] if vc_root.is_dir() else []
                cache_base = v2_bases[0] if v2_bases else (vc_root / target_tiles_hash)
                profs_dir = cache_base / "profiles"
                v2_prof = profs_dir / f"{profile_id}__{target_gtfs_hash}" if target_gtfs_hash != "UNAVAILABLE" else None
                prof_base = v2_prof if (v2_prof is not None and v2_prof.is_dir()) else (profs_dir / profile_id)
                edges_p = set(list_h3_res6_partitions(cache_base / "edges_res11_cache"))
                macro_p = set(list_h3_res6_partitions(cache_base / "macro_edges_res9_cache"))
                probes_p = set(list_h3_res6_partitions(prof_base / "transit_probes_res9_cache"))
                iso_p = set(list_h3_res6_partitions(prof_base / "valhalla_isochrones_res9"))
                sh_iso_p = tr_iso_p = iso_p

        invalidated = (target_tiles_hash == "UNAVAILABLE") if use_v3 else (target_tiles_hash == "UNAVAILABLE" or (active_tiles_hash != "NONE" and target_tiles_hash != active_tiles_hash))
        prof_key = f"__PROFILE__:{poly_scope}"
        if prof_key not in toi_tiles_cache:
            toi_tiles_cache[prof_key] = compute_profile_required_h3_res6(config, profile_id_override=profile_id)
        prof_set = set(toi_tiles_cache[prof_key])
        prof_total = len(prof_set)
        p_iso, p_sh, p_tr = len(prof_set & iso_p), len(prof_set & sh_iso_p), len(prof_set & tr_iso_p)
        p_edges, p_macro, p_probes = len(prof_set & edges_p), len(prof_set & macro_p), len(prof_set & probes_p)
        p_partial = (p_iso > 0) or (use_v3 and (p_sh > 0 or p_tr > 0 or p_edges > 0 or p_macro > 0))
        p_act = "REBUILD_ALL" if invalidated else ("KEEP_CACHE" if p_iso >= prof_total else ("BUILD_DELTA" if p_partial else "REBUILD_ALL"))
        rows: List[Dict[str, Any]] = [{
            "check_scope": "h3_res6_profile", "item_key": f"PROFILE:{profile_id}", "country_iso2": prof_iso2,
            "status": "OK" if p_act == "KEEP_CACHE" else "WARN", "action_plan": p_act,
            "target_gtfs_bundle_hash": target_gtfs_hash, "target_tiles_hash": target_tiles_hash, "size_bytes": prof_total,
            "details": f"scope={poly_scope} iso={p_iso}/{prof_total} shared_iso={p_sh}/{prof_total} transit_iso={p_tr}/{prof_total} edges={p_edges}/{prof_total} macro={p_macro}/{prof_total} probes={p_probes}/{prof_total}",
        }]
        for spec in toi_specs:
            slug, scale_order = str(spec["toi_slug"]), int(spec["scale_order"])
            cache_k = f"{poly_scope}:{slug}"
            if cache_k not in toi_tiles_cache:
                try: toi_tiles_cache[cache_k] = compute_toi_required_h3_res6(config, toi_slug=slug, profile_id_override=profile_id)
                except ValueError:
                    rows.append({
                        "check_scope": "h3_res6_toi", "item_key": f"S{scale_order}:{slug}@{profile_id}", "country_iso2": str(spec["default_country_iso2"]),
                        "status": "FAIL", "action_plan": "OUT_OF_PROFILE_POLYGON", "target_gtfs_bundle_hash": target_gtfs_hash,
                        "target_tiles_hash": target_tiles_hash, "size_bytes": 0, "details": f"scale={scale_order} disjoint_from_profile={profile_id}",
                    })
                    continue
            req_set = set(toi_tiles_cache[cache_k])
            total = len(toi_tiles_cache[cache_k])
            iso_cov, sh_cov, tr_cov = len(req_set & iso_p), len(req_set & sh_iso_p), len(req_set & tr_iso_p)
            edges_cov, macro_cov, probes_cov = len(req_set & edges_p), len(req_set & macro_p), len(req_set & probes_p)
            has_partial = (iso_cov > 0) or (use_v3 and (sh_cov > 0 or tr_cov > 0 or edges_cov > 0 or macro_cov > 0))
            action = "REBUILD_ALL" if invalidated else ("KEEP_CACHE" if iso_cov >= total else ("BUILD_DELTA" if has_partial else "REBUILD_ALL"))
            rows.append({
                "check_scope": "h3_res6_toi", "item_key": f"S{scale_order}:{slug}@{profile_id}", "country_iso2": str(spec["default_country_iso2"]),
                "status": "OK" if action == "KEEP_CACHE" else "WARN", "action_plan": action,
                "target_gtfs_bundle_hash": target_gtfs_hash, "target_tiles_hash": target_tiles_hash, "size_bytes": total,
                "details": f"scale={scale_order} iso={iso_cov}/{total} shared_iso={sh_cov}/{total} transit_iso={tr_cov}/{total} edges={edges_cov}/{total} macro={macro_cov}/{total} probes={probes_cov}/{total}",
            })
        return rows

    def format_infra_audit_ascii_report(
        self: Any,
        summary: Mapping[str, Any],
        out_dir: Optional[Path] = None,
    ) -> str:
        all_rows: List[Mapping[str, Any]] = list(summary["rows"])
        lines: List[str] = [
            "================================================================================",
            f"INFRA DROP READ-ONLY PRE-FLIGHT AUDIT REPORT — DROP: {summary['drop_id']}",
            "================================================================================",
            f"COUNTS   : OK={summary['ok_count']} | WARN={summary['warn_count']} | FAIL={summary['fail_count']} | TOTAL={len(all_rows)}",
            f"PROFILES : {', '.join(summary['profiles'])}",
            "",
            "[CONTROL 1] RAW DROP ARCHIVES (OSM / GTFS) & 5-COUNTRY COVERAGE",
        ]
        c1 = [r for r in all_rows if r["check_scope"] in ("osm", "osm_cfg_enabled", "gtfs", "gtfs_cfg_required", "country_coverage")]
        lines.append(format_ascii_table(
            ("SCOPE", "ITEM_KEY", "ISO2", "STATUS", "ACTION_PLAN", "SIZE_B", "DETAILS"),
            [(r["check_scope"], r["item_key"], r["country_iso2"], r["status"], r["action_plan"], str(r["size_bytes"]), r["details"]) for r in c1],
        ))
        lines.append("")
        lines.append("[CONTROL 2 & 3] PREPARED STATE, DRY-RUN FINGERPRINTS & STAGE ACTION PLAN")
        c23 = [r for r in all_rows if r["check_scope"] in ("prepared_state", "profile_fingerprint", "stage_plan")]
        lines.append(format_ascii_table(
            ("SCOPE", "ITEM_KEY", "STATUS", "ACTION_PLAN", "GTFS_HASH", "TILES_HASH", "DETAILS"),
            [(r["check_scope"], r["item_key"], r["status"], r["action_plan"], r["target_gtfs_bundle_hash"] or "-", r["target_tiles_hash"] or "-", r["details"]) for r in c23],
        ))
        lines.append("")
        lines.append("[CONTROL 3B] H3 RES 6 CRESCENDO CACHE PLAN (ORDERED BY scale_order 1..6)")
        c3b = [r for r in all_rows if r["check_scope"] in ("h3_res6_profile", "h3_res6_toi")]
        lines.append(format_ascii_table(
            ("ITEM_KEY", "ISO2", "STATUS", "ACTION_PLAN", "TILES_HASH", "REQ_R6", "COVERAGE"),
            [(r["item_key"], r["country_iso2"], r["status"], r["action_plan"], r["target_tiles_hash"] or "-", str(r["size_bytes"]), r["details"]) for r in c3b],
        ))
        lines.append("")
        lines.append("[CONTROL 3C] TOI GEOMETRY & CATALOG GTFS OPERATORS COVERAGE")
        c3c = [r for r in all_rows if r["check_scope"] == "toi_infra_coverage"]
        lines.append(format_ascii_table(
            ("ITEM_KEY", "ISO2", "STATUS", "ACTION_PLAN", "GTFS_HASH", "DETAILS"),
            [(r["item_key"], r["country_iso2"], r["status"], r["action_plan"], r["target_gtfs_bundle_hash"] or "-", r["details"]) for r in c3c],
        ))
        report_text = "\n".join(lines) + "\n"
        if out_dir is not None:
            rep_dir = out_dir / "reports"
            rep_dir.mkdir(parents=True, exist_ok=True)
            (rep_dir / "infra_audit_drop_report.txt").write_text(report_text, encoding="utf-8")
        return report_text
