# tools/mixins/reproduce_script/mixin_reproduce_lineage.py

import configparser
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
from typing import Any, Dict, Mapping, Optional

from core.utils.utils_config import resolve_toi_context
from core.utils.utils_dag_routing import get_dag_spec, infer_run_dag, list_registered_dags, resolve_run_dir
from tools.mixins.toggle_aliases.mixin_cli_actions import ToggleCliActionsMixin

logger = logging.getLogger(__name__)
_RELEASE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:\.\d+)?$")


class ReproduceLineageMixin:
    """[TOOL-DEVEX-13] [GLOBAL-ARC-25] [GLOBAL-ARC-27] Forward/Reverse lineage and runtime auto-resolution mixin."""

    @classmethod
    def resolve_forward_context(cls: Any, config: Mapping[str, Any], root_dir: Path, toi: str, dataset: Optional[str] = None, profile: Optional[str] = None, release: str = "auto", drop_date: str = "auto", fetch_overture: bool = True, fetch_osm: bool = False, fetch_gtfs: bool = False) -> Dict[str, Any]:
        clean_toi = str(toi).strip()
        if not clean_toi:
            logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Empty 'toi' provided in forward mode.")
            raise ValueError("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Empty 'toi' in forward mode.")
        _ = config["global.perimeters_toi_cfg_csv"]
        toi_ctx = resolve_toi_context(config, toi_slug=clean_toi, require_enabled=True)
        if toi_ctx is None:
            logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Unable to resolve TOI context for '%s'.", clean_toi)
            raise ValueError(f"[TOOL-DEVEX-13] [GLOBAL-ARC-27] Unknown TOI '{clean_toi}' in forward mode.")
        ds_arg = str(dataset).strip() if (dataset is not None and str(dataset).strip()) else None
        resolved_dataset = ToggleCliActionsMixin._resolve_and_validate_dataset_bounds(clean_toi, ds_arg, dict(config))
        prof_arg = str(profile).strip() if (profile is not None and str(profile).strip()) else ""
        resolved_profile = prof_arg or str(toi_ctx["default_gtfs_profile"]).strip() or str(config["global.active_gtfs_profile"]).strip().strip('"').strip("'")
        osm_bundle_id = str(toi_ctx["osm_bundle_id"]).strip() or str(config["global.active_osm_bundle"]).strip().strip('"').strip("'")
        _ = root_dir
        return {
            "mode": "forward", "target_dag": "iso", "run_id": "", "capsule_rel_path": "",
            "toi": clean_toi, "dataset": resolved_dataset, "profile": resolved_profile, "osm_bundle_id": osm_bundle_id,
            "release": (str(release).strip() or "auto"), "drop_date": (str(drop_date).strip() or "auto"),
            "fetch_overture": bool(fetch_overture), "fetch_osm": bool(fetch_osm), "fetch_gtfs": bool(fetch_gtfs),
            "lean_mode": False, "overture_enabled": True, "overture_stages": "0-60" if fetch_overture else "30-60",
            "infra_enabled": True, "infra_run_0_30": bool(fetch_osm or fetch_gtfs), "infra_stages_0_30": "0-30",
            "infra_run_40_55": True, "infra_stages_40_55": "40-55", "iso_enabled": True, "iso_stages": "0-100",
            "pinned_baseline_run": "", "pinned_graph_hash": "", "pinned_res6_scope": "",
            "provenance": {"overture": "forward_greenfield", "infra": "forward_greenfield", "iso": "forward_greenfield"},
        }

    @classmethod
    def resolve_capsule_lineage_chain(cls: Any, config: Mapping[str, Any], root_dir: Path, run_override: Optional[str] = None, dag_name: Optional[str] = None) -> Dict[str, Any]:
        runs_base, ov_base, ov_man_p, inf_man_p, inf_prep_p = [
            Path(r) if Path(r).is_absolute() else (root_dir / r)
            for r in (str(config[k]).strip().strip('"').strip("'") for k in ("global.output_base_dir", "global.overture_base_dir", "global.overture_manifest_path", "global.infra_manifest_path", "global.infra_prepared_dir"))
        ]
        clean_run = str(run_override).strip() if (run_override is not None and str(run_override).strip()) else None
        clean_dag = str(dag_name).strip() if (dag_name is not None and str(dag_name).strip()) else None

        cap_dir: Optional[Path] = None
        try:
            cap_dir = resolve_run_dir(config, run_override=clean_run, dag_name=clean_dag, root_dir=root_dir, error_tag="[TOOL-DEVEX-13]")
        except FileNotFoundError:
            dags_all = [str(get_dag_spec(config, clean_dag)["name"])] if clean_dag else list_registered_dags(config)
            if clean_run:
                rname = Path(clean_run).name
                cand_dags = [inf_d] if (inf_d := infer_run_dag(config, rname)) else dags_all
                cap_dir = next((c for c in [*(runs_base / d / "_archive" / rname for d in cand_dags), runs_base / "_archive" / rname] if c.is_dir()), None)
            else:
                arch_cands = sorted(
                    (p for d in dags_all for ad in (runs_base / d / "_archive", runs_base / "_archive") if ad.is_dir() for p in ad.iterdir() if p.is_dir() and p.name.startswith(f"{str(get_dag_spec(config, d)['prefix']).strip()}_")),
                    key=lambda d: (d.name.split("_", 2)[1] if "_" in d.name else "", d.stat().st_mtime, d.name), reverse=True,
                )
                cap_dir = arch_cands[0] if arch_cands else None
        if cap_dir is None:
            logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Time Capsule run not found: '%s' (dag=%s).", clean_run or "<latest>", clean_dag or "auto")
            raise FileNotFoundError(f"[TOOL-DEVEX-13] [GLOBAL-ARC-27] Time Capsule run not found: '{clean_run or '<latest>'}' under '{runs_base.as_posix()}'.")

        lin_doc: Dict[str, Any] = json.loads((cap_dir / "lineage_manifest.json").read_text(encoding="utf-8")) if (cap_dir / "lineage_manifest.json").is_file() else {}
        dag_spec = get_dag_spec(config, (str(lin_doc.get("dag_name") or "").strip() or (infer_run_dag(config, cap_dir.name) or "") or (clean_dag or "")) or None)
        target_dag, prefix, exec_order = str(dag_spec["name"]), str(dag_spec["prefix"]), list(dag_spec["execution_order"])
        ini_files, ini_doc = sorted(cap_dir.glob(f"{prefix}_*_override.ini")), configparser.RawConfigParser()
        if (ini_p := (ini_files[-1] if ini_files else ((cap_dir / "settings.ini") if (cap_dir / "settings.ini").is_file() else None))) is not None: ini_doc.read(ini_p, encoding="utf-8")

        all_idxs = [int(s["idx"]) for s in exec_order]
        active_idxs = [int(s["idx"]) for s in exec_order if (not ini_doc.has_option(str(s["id"]), "enabled")) or ini_doc[str(s["id"])]["enabled"].strip().lower() == "true"] or all_idxs
        if active_idxs == all_idxs and target_dag == "iso": tgt_stages = "0-100"
        elif active_idxs == all_idxs and target_dag == "overture": tgt_stages = "0-60"
        elif len(active_idxs) == 1: tgt_stages = str(active_idxs[0])
        elif len(active_idxs) >= 3 and all_idxs[all_idxs.index(active_idxs[0]):all_idxs.index(active_idxs[-1]) + 1] == active_idxs: tgt_stages = f"{active_idxs[0]}-{active_idxs[-1]}"
        else: tgt_stages = ",".join(str(i) for i in active_idxs)

        release = str(lin_doc.get("overture_release") or (ini_doc["overture_fetch_raw"]["candidate_release"] if ini_doc.has_option("overture_fetch_raw", "candidate_release") else "") or (ini_doc["global"]["overture_release"] if ini_doc.has_option("global", "overture_release") else "")).strip().strip('"').strip("'")
        dataset = str(lin_doc.get("overture_dataset") or (ini_doc["overture_fetch_raw"]["candidate_dataset"] if ini_doc.has_option("overture_fetch_raw", "candidate_dataset") else "") or (ini_doc["global"]["overture_source_dataset"] if ini_doc.has_option("global", "overture_source_dataset") else "")).strip().strip('"').strip("'")
        toi = str(lin_doc.get("active_toi") or (ini_doc["global"]["active_toi"] if ini_doc.has_option("global", "active_toi") else "")).strip().strip('"').strip("'")
        drop_date = str(lin_doc.get("drop_date") or (ini_doc["global"]["active_infra_drop"] if ini_doc.has_option("global", "active_infra_drop") else "") or (ini_doc["global"]["osm_release"] if ini_doc.has_option("global", "osm_release") else "")).strip().strip('"').strip("'")
        profile = str(lin_doc.get("profile") or (ini_doc["global"]["active_gtfs_profile"] if ini_doc.has_option("global", "active_gtfs_profile") else "")).strip().strip('"').strip("'")
        osm_bundle_id = str(lin_doc.get("osm_bundle_id") or (ini_doc["global"]["active_osm_bundle"] if ini_doc.has_option("global", "active_osm_bundle") else "")).strip().strip('"').strip("'")
        lean_mode = ini_doc["overture_fetch_raw"]["lean_mode"].strip().lower() == "true" if ini_doc.has_option("overture_fetch_raw", "lean_mode") else False
        pin_base = str(lin_doc.get("pinned_baseline_run") or (ini_doc["global"]["pinned_baseline_run"] if ini_doc.has_option("global", "pinned_baseline_run") else "")).strip().strip('"').strip("'")
        pin_hash = str(lin_doc.get("pinned_graph_hash") or (ini_doc["global"]["pinned_graph_hash"] if ini_doc.has_option("global", "pinned_graph_hash") else "")).strip().strip('"').strip("'")
        raw_pr6 = lin_doc.get("pinned_res6_scope")
        pin_r6 = ",".join(str(x).strip() for x in raw_pr6 if str(x).strip()) if isinstance(raw_pr6, list) else str(raw_pr6 or (ini_doc["global"]["pinned_res6_scope"] if ini_doc.has_option("global", "pinned_res6_scope") else "")).strip().strip('"').strip("'")

        ov_doc: Dict[str, Any] = json.loads(ov_man_p.read_text(encoding="utf-8")) if ov_man_p.is_file() else {}
        inf_doc: Dict[str, Any] = json.loads(inf_man_p.read_text(encoding="utf-8")) if inf_man_p.is_file() else {}
        prep_doc: Dict[str, Any] = json.loads((inf_prep_p / "active" / "infra_prepared_manifest.json").read_text(encoding="utf-8")) if (inf_prep_p / "active" / "infra_prepared_manifest.json").is_file() else {}
        ov_en, ov_stages, inf_en, inf_0_30, inf_s_0_30, inf_40_55, inf_s_40_55, iso_en, iso_stages, ov_run_id = True, "0-60", False, False, "0-30", False, "40-55", False, "", (cap_dir.name if target_dag == "overture" else str(lin_doc.get("overture_run_id") or "").strip())
        prov: Dict[str, str] = {"overture": "skipped", "infra": "skipped", "iso": "skipped"}

        if target_dag == "overture":
            ov_stages, prov["overture"] = tgt_stages, f"capsule:{cap_dir.name}"
        else:
            inf_en, inf_order = True, list(get_dag_spec(config, "infra")["execution_order"])
            inf_low_all, inf_hi_all = [int(s["idx"]) for s in inf_order if int(s["idx"]) <= 30], [int(s["idx"]) for s in inf_order if int(s["idx"]) >= 40]
            if target_dag == "infra":
                lo_i, hi_i = [i for i in active_idxs if i <= 30], [i for i in active_idxs if i >= 40]
                inf_0_30, inf_40_55, prov["infra"] = bool(lo_i), bool(hi_i), f"capsule:{cap_dir.name}"
                inf_s_0_30, inf_s_40_55 = ("0-30" if lo_i == inf_low_all else (",".join(str(i) for i in lo_i) or "0-30")), ("40-55" if hi_i == inf_hi_all else (",".join(str(i) for i in hi_i) or "40-55"))
            else:
                iso_en, iso_stages, prov["iso"] = True, tgt_stages, f"capsule:{cap_dir.name}"
                rev_doc, rev_id, rev_dir = {}, "", inf_man_p.parent / "revisions"
                want_th, want_gh = str(lin_doc.get("tiles_hash") or "").strip(), str(lin_doc.get("gtfs_bundle_hash") or "").strip()
                if rev_dir.is_dir() and (want_th or want_gh):
                    for rf in sorted(rev_dir.glob("REV_*.json"), reverse=True):
                        rd: Dict[str, Any] = json.loads(rf.read_text(encoding="utf-8"))
                        if (not want_th or str(rd.get("tiles_hash") or "") == want_th) and (not want_gh or str(rd.get("gtfs_bundle_hash") or "") == want_gh):
                            rev_doc, rev_id = rd, str(rd.get("revision_id") or rf.stem)
                            break
                inf_prod = str(rev_doc.get("producer_run_id") or inf_doc.get("producer_run_id") or "").strip()
                inf_cap = next((p for p in (runs_base / "infra" / inf_prod, runs_base / "infra" / "_archive" / inf_prod, runs_base / inf_prod) if inf_prod and p.is_dir()), None) or next(iter(sorted((p for ad in (runs_base / "infra", runs_base / "infra" / "_archive") if ad.is_dir() for p in ad.iterdir() if p.is_dir() and p.name.startswith("INFRA_") and (not profile or profile in p.name)), key=lambda d: d.name, reverse=True)), None)
                if inf_cap is not None:
                    i_files, i_ini = sorted(inf_cap.glob("INFRA_*_override.ini")), configparser.RawConfigParser()
                    if (i_p := (i_files[-1] if i_files else ((inf_cap / "settings.ini") if (inf_cap / "settings.ini").is_file() else None))) is not None: i_ini.read(i_p, encoding="utf-8")
                    i_act = [int(s["idx"]) for s in inf_order if (not i_ini.has_option(str(s["id"]), "enabled")) or i_ini[str(s["id"])]["enabled"].strip().lower() == "true"] or (inf_low_all + inf_hi_all)
                    lo_i, hi_i = [i for i in i_act if i <= 30], [i for i in i_act if i >= 40]
                    inf_0_30, inf_40_55, prov["infra"] = bool(lo_i), bool(hi_i), f"capsule:{inf_cap.name}"
                    inf_s_0_30, inf_s_40_55 = ("0-30" if lo_i == inf_low_all else (",".join(str(i) for i in lo_i) or "0-30")), ("40-55" if hi_i == inf_hi_all else (",".join(str(i) for i in hi_i) or "40-55"))
                else:
                    src_i = rev_doc or inf_doc
                    drop_date = drop_date or str(src_i.get("drop_date") or src_i.get("osm_release") or prep_doc.get("drop_id") or "").strip()
                    profile, osm_bundle_id = profile or str(src_i.get("active_gtfs_profile") or "").strip(), osm_bundle_id or str(src_i.get("osm_bundle_id") or "").strip()
                    release, dataset = release or str(src_i.get("overture_release") or "").strip(), dataset or str(src_i.get("overture_dataset") or "").strip()
                    inf_0_30, inf_40_55, prov["infra"] = True, True, (f"infra_revision:{rev_id}" if rev_id else "active_infra_manifest")

            release, dataset = release or str(inf_doc.get("overture_release") or ov_doc.get("active_release") or "").strip(), dataset or str(inf_doc.get("overture_dataset") or "").strip()
            ds_p = (ov_base / release / dataset / "dataset_manifest.json") if (release and dataset) else None
            ds_doc: Dict[str, Any] = json.loads(ds_p.read_text(encoding="utf-8")) if (ds_p is not None and ds_p.is_file()) else {}
            ov_ds_meta: Dict[str, Any] = m if isinstance(ov_doc.get("datasets"), dict) and isinstance((m := ov_doc["datasets"].get(dataset)), dict) else {}
            ov_prod = str(lin_doc.get("overture_run_id") or ov_ds_meta.get("derived_run_id") or ds_doc.get("derived_run_id") or ds_doc.get("producer_run_id") or ov_ds_meta.get("producer_run_id") or "").strip()
            ov_cap = next((p for p in (runs_base / "overture" / ov_prod, runs_base / "overture" / "_archive" / ov_prod, runs_base / ov_prod) if ov_prod and p.is_dir()), None) or (next(iter(sorted((p for ad in (runs_base / "overture", runs_base / "overture" / "_archive") if ad.is_dir() for p in ad.iterdir() if p.is_dir() and p.name.startswith("OVERTURE_") and f"_{release}_{dataset}" in p.name), key=lambda d: d.name, reverse=True)), None) if (release and dataset) else None)
            if ov_cap is not None:
                o_order = list(get_dag_spec(config, "overture")["execution_order"])
                o_all, o_files, o_ini = [int(s["idx"]) for s in o_order], sorted(ov_cap.glob("OVERTURE_*_override.ini")), configparser.RawConfigParser()
                if (o_p := (o_files[-1] if o_files else ((ov_cap / "settings.ini") if (ov_cap / "settings.ini").is_file() else None))) is not None: o_ini.read(o_p, encoding="utf-8")
                o_act = [int(s["idx"]) for s in o_order if (not o_ini.has_option(str(s["id"]), "enabled")) or o_ini[str(s["id"])]["enabled"].strip().lower() == "true"] or o_all
                ov_stages = "0-60" if o_act == o_all else (f"{o_act[0]}-{o_act[-1]}" if len(o_act) >= 3 and o_all[o_all.index(o_act[0]):o_all.index(o_act[-1]) + 1] == o_act else ",".join(str(i) for i in o_act))
                lean_mode, ov_run_id, prov["overture"] = (o_ini["overture_fetch_raw"]["lean_mode"].strip().lower() == "true" if o_ini.has_option("overture_fetch_raw", "lean_mode") else bool(ds_doc.get("lean_mode", False))), ov_cap.name, f"capsule:{ov_cap.name}"
            else:
                ov_stages, lean_mode, ov_run_id, prov["overture"] = "0-60", bool(ds_doc.get("lean_mode", False)), ov_prod, "active_overture_manifest"

        release = release or str(ov_doc.get("active_release") or "").strip() or "auto"
        drop_date = drop_date or str(inf_doc.get("drop_date") or prep_doc.get("drop_id") or "").strip() or str(config["global.active_infra_drop"]).strip().strip('"').strip("'")
        profile = profile or str(inf_doc.get("active_gtfs_profile") or "").strip() or str(config["global.active_gtfs_profile"]).strip().strip('"').strip("'")
        osm_bundle_id = osm_bundle_id or str(inf_doc.get("osm_bundle_id") or "").strip() or str(config["global.active_osm_bundle"]).strip().strip('"').strip("'")
        toi = toi or str(config["global.active_toi"]).strip().strip('"').strip("'")
        cap_rel = cap_dir.relative_to(root_dir).as_posix() if cap_dir.is_relative_to(root_dir) else (cap_dir.resolve().relative_to(root_dir.resolve()).as_posix() if cap_dir.resolve().is_relative_to(root_dir.resolve()) else cap_dir.as_posix())
        return {
            "mode": "reverse", "target_dag": target_dag, "run_id": cap_dir.name, "capsule_rel_path": cap_rel,
            "toi": toi, "dataset": dataset or toi, "profile": profile, "osm_bundle_id": osm_bundle_id, "release": release,
            "overture_run_id": ov_run_id, "drop_date": drop_date, "fetch_overture": ov_stages.startswith("0"), "fetch_osm": False, "fetch_gtfs": False,
            "lean_mode": lean_mode, "overture_enabled": ov_en, "overture_stages": ov_stages, "infra_enabled": inf_en,
            "infra_run_0_30": inf_0_30, "infra_stages_0_30": inf_s_0_30, "infra_run_40_55": inf_40_55, "infra_stages_40_55": inf_s_40_55,
            "iso_enabled": iso_en, "iso_stages": iso_stages, "pinned_baseline_run": pin_base, "pinned_graph_hash": pin_hash, "pinned_res6_scope": pin_r6, "provenance": prov,
        }

    @classmethod
    def resolve_runtime_auto_release(cls: Any, config: Mapping[str, Any], root_dir: Path, fetch_overture: bool = False, stac_releases_fn: Optional[Any] = None) -> str:
        ov_base, ov_man_p = [Path(r) if Path(r).is_absolute() else (root_dir / r) for r in (str(config["global.overture_base_dir"]).strip().strip('"').strip("'"), str(config["global.overture_manifest_path"]).strip().strip('"').strip("'"))]
        if fetch_overture:
            try:
                if stac_releases_fn is not None: raw_rels = stac_releases_fn()
                else:
                    from overturemaps.core import get_available_releases
                    raw_rels = get_available_releases()
                if isinstance(raw_rels, tuple) and len(raw_rels) == 2 and isinstance(raw_rels[0], (list, tuple, set)): raw_rels = [raw_rels[1]] if str(raw_rels[1] or "").strip() else list(raw_rels[0])
                rels = sorted({str(r).strip() for r in (raw_rels or []) if r is not None and str(r).strip()})
            except Exception as exc:
                logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Failed to query Overture STAC releases: %s", exc)
                raise RuntimeError(f"[TOOL-DEVEX-13] [GLOBAL-ARC-27] Failed to query Overture STAC releases: {exc}") from exc
            if not rels:
                logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Overture STAC returned an empty release list.")
                raise RuntimeError("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Overture STAC returned an empty release list.")
            return rels[-1]
        if ov_man_p.is_file() and (act_rel := str(json.loads(ov_man_p.read_text(encoding="utf-8")).get("active_release") or "").strip()): return act_rel
        active_link = ov_base / "active"
        if (active_link.is_symlink() or active_link.is_dir()) and (res_n := active_link.resolve().name) and res_n != "active": return res_n
        if ov_base.is_dir() and (local_dirs := sorted((p.name for p in ov_base.iterdir() if p.is_dir() and _RELEASE_DIR_RE.match(p.name)), reverse=True)): return local_dirs[0]
        logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] No local Overture release found under '%s'.", ov_base.as_posix())
        raise FileNotFoundError(f"[TOOL-DEVEX-13] [GLOBAL-ARC-27] No local Overture release found under '{ov_base.as_posix()}'.")

    @classmethod
    def resolve_runtime_auto_drop(cls: Any, config: Mapping[str, Any], root_dir: Path, fetch_osm: bool = False, fetch_gtfs: bool = False, utc_now_fn: Optional[Any] = None) -> str:
        if fetch_osm or fetch_gtfs: return str((utc_now_fn() if utc_now_fn is not None else datetime.now(timezone.utc)).strftime("%Y-%m-%d"))
        inf_man_p, inf_prep_p = [Path(r) if Path(r).is_absolute() else (root_dir / r) for r in (str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"), str(config["global.infra_prepared_dir"]).strip().strip('"').strip("'"))]
        if inf_man_p.is_file() and (val := str((d := json.loads(inf_man_p.read_text(encoding="utf-8"))).get("drop_date") or d.get("osm_release") or "").strip()): return val
        prep_p = inf_prep_p / "active" / "infra_prepared_manifest.json"
        if prep_p.is_file() and (val := str(json.loads(prep_p.read_text(encoding="utf-8")).get("drop_id") or "").strip()): return val
        if cfg_drop := str(config["global.active_infra_drop"]).strip().strip('"').strip("'"): return cfg_drop
        logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Unable to resolve active INFRA drop date from manifests or config.")
        raise ValueError("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Unable to resolve active INFRA drop date.")
