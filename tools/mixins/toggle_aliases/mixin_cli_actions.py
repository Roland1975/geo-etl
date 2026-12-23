# tools/mixins/toggle_aliases/mixin_cli_actions.py

from datetime import datetime
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from config.settings import CONFIG, get_latest_override_file, load_config
from core.utils.utils_config import load_toi_typology_catalog, parse_toi_ring_slug, resolve_toi_context
from core.utils.execution.exec_gtfs_profiles import load_gtfs_profiles_cfg, resolve_active_gtfs_profile
from core.utils.utils_dag_routing import get_dag_spec
from core.utils.utils_execution import resolve_active_overture_release
from core.utils.utils_geometry import compute_halo_bbox, load_perimeter_spec
from core.utils.utils_logging_cli import format_dag_routing_lines

_CATALOG_VERSION_RE = re.compile(r"^v\d+\.\d{1,2}(?:\.\d{2})?(?:_beta\d{3})?$")


class ToggleCliActionsMixin:
    """[TOOL-DEVEX-01], [TOOL-DEVEX-05], [GLOBAL-CFG-2] & [GLOBAL-ARC-35] Orthogonal override file generation and console audit mixin."""

    @classmethod
    def _resolve_and_validate_dataset_bounds(
        cls: Any, resolved_toi: str, dataset_override: Optional[str], base_config: Dict[str, Any],
    ) -> str:
        spec = load_perimeter_spec(base_config, resolved_toi, require_enabled=True)
        toi_k = f"global.toi_{resolved_toi}"
        if toi_k in base_config: toi_bbox = base_config[toi_k]
        elif spec is not None: toi_bbox = list(spec["bbox"])
        elif toi_k in CONFIG: toi_bbox = CONFIG[toi_k]
        else: raise KeyError(f"[GLOBAL-ARC-25] [GLOBAL-CFG-2] Missing bounding box key '{toi_k}'.")
        halo_km = float(spec["halo_buffer_km"]) if spec is not None else float(base_config["global.halo_buffer_km"])
        req_bbox = compute_halo_bbox(toi_bbox, halo_km)
        req_xmin, req_ymin, req_xmax, req_ymax = req_bbox
        if dataset_override is not None and str(dataset_override).strip(): resolved_dataset = str(dataset_override).strip()
        elif spec is not None and "ring_overture_dataset" in spec: resolved_dataset = str(spec["ring_overture_dataset"]).strip()
        else:
            typ_catalog = load_toi_typology_catalog(base_config)
            resolved_dataset = str(typ_catalog[resolved_toi]["overture_dataset"]).strip() if resolved_toi in typ_catalog else resolved_toi
        is_dl = resolved_dataset in ("datalake", "regional_datalake")
        ds_k = "global.overture_datalake_bbox" if (is_dl and ("global.overture_datalake_bbox" in base_config or "global.overture_datalake_bbox" in CONFIG)) else f"global.toi_{resolved_dataset}"
        if ds_k in base_config: ds_bbox = base_config[ds_k]
        elif ds_k in CONFIG: ds_bbox = CONFIG[ds_k]
        else: raise KeyError(f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Unknown dataset bounding box key '{ds_k}'.")
        ds_spec = None if is_dl else load_perimeter_spec(base_config, resolved_dataset, require_enabled=False)
        ds_halo = float(ds_spec["halo_buffer_km"]) if ds_spec is not None else 0.0
        ds_eff_bbox = compute_halo_bbox(ds_bbox, ds_halo)
        xmin_ds, ymin_ds, xmax_ds, ymax_ds = ds_eff_bbox
        if xmin_ds > req_xmin or ymin_ds > req_ymin or xmax_ds < req_xmax or ymax_ds < req_ymax:
            raise ValueError(f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Spatial truncation guard: dataset '{resolved_dataset}' BBOX (+{ds_halo:.1f} km halo) {ds_eff_bbox} does not cover toi '{resolved_toi}' + halo {halo_km:.1f} km BBOX {req_bbox}.")
        return resolved_dataset

    @classmethod
    def generate_override_file(
        cls: Any, active_stages: Set[str], execution_order: List[Any], ini_dir_name: str = "ini",
        override_dir: Optional[Path] = None, toi_override: Optional[str] = None,
        dataset_override: Optional[str] = None, release_override: Optional[str] = None,
        runs_base_dir: Optional[Path] = None, input_fn: Optional[Callable[[str], str]] = None,
        dag_name: Optional[str] = None, osm_release_override: Optional[str] = None,
        gtfs_release_override: Optional[str] = None, gtfs_profile_override: Optional[str] = None,
        lean_mode: bool = False, drop_override: Optional[str] = None,
        baseline_run_override: Optional[str] = None, graph_hash_override: Optional[str] = None,
        res6_scope_override: Optional[str] = None, catalog_version_override: Optional[str] = None,
    ) -> Path:
        base_config = load_config(ini_dir_name=ini_dir_name, apply_override=False)
        extra_global_lines: List[str] = []
        if drop_override is not None and str(drop_override).strip():
            clean_drop = str(drop_override).strip().strip('"').strip("'")
            base_config["global.active_infra_drop"] = clean_drop
            extra_global_lines.append(f'active_infra_drop = "{clean_drop}"')
            if osm_release_override is None or not str(osm_release_override).strip(): osm_release_override = clean_drop
            if gtfs_release_override is None or not str(gtfs_release_override).strip(): gtfs_release_override = clean_drop
        if osm_release_override is not None and str(osm_release_override).strip():
            clean_osm = str(osm_release_override).strip().strip('"').strip("'")
            base_config["global.osm_release"] = clean_osm
            extra_global_lines.append(f'osm_release = "{clean_osm}"')
            if "global.valhalla_osm_pbf_path" in base_config:
                orig_pbf = Path(str(base_config["global.valhalla_osm_pbf_path"]).strip().strip('"').strip("'"))
                new_pbf = (orig_pbf.parents[1] / clean_osm / orig_pbf.name).as_posix()
                base_config["global.valhalla_osm_pbf_path"] = new_pbf
                extra_global_lines.append(f'valhalla_osm_pbf_path = "{new_pbf}"')
        if gtfs_release_override is not None and str(gtfs_release_override).strip():
            clean_gtfs = str(gtfs_release_override).strip().strip('"').strip("'")
            base_config["global.gtfs_release"] = clean_gtfs
            extra_global_lines.append(f'gtfs_release = "{clean_gtfs}"')
        if "dag.execution_order" not in base_config: base_config["dag.execution_order"] = execution_order
        dag_spec = get_dag_spec(base_config, dag_name)
        clean_catalog_version: Optional[str] = None
        if catalog_version_override is not None:
            if str(dag_spec["name"]) != "exports":
                raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] --catalog-version override is only allowed for dag 'exports' (got '{dag_spec['name']}').")
            raw_cv = str(catalog_version_override)
            if any(ch in raw_cv for ch in ("\n", "\r", '"', "'", ";", "#", "/", "\\")) or ".." in raw_cv:
                raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Invalid control/injection character in --catalog-version override: {raw_cv!r}.")
            clean_catalog_version = raw_cv.strip()
            if not clean_catalog_version or _CATALOG_VERSION_RE.fullmatch(clean_catalog_version) is None:
                raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Invalid --catalog-version format {raw_cv!r} (expected ^v\\d+\\.\\d{{1,2}}(?:\\.\\d{{2}})?(?:_beta\\d{{3}})?$).")
            base_config["exp_build_canonical_packs.catalog_version"] = clean_catalog_version
        if dag_spec["order_key"] not in base_config: base_config[dag_spec["order_key"]] = execution_order
        prefix, run_id_fields = str(dag_spec["prefix"]), list(dag_spec["run_id_fields"])

        target_override_dir = override_dir if override_dir is not None else Path("override")
        target_override_dir.mkdir(parents=True, exist_ok=True)
        override_path = target_override_dir / f"{prefix}_{datetime.now().strftime('%Y%m%d%H%M%S')}_override.ini"
        header_block = f"; {override_path.as_posix()}"
        target_runs_dir = runs_base_dir if runs_base_dir is not None else Path(str(base_config["global.output_base_dir"]))
        pin_res = cls.resolve_lineage_pinning_overrides(
            base_config=base_config, runs_base_dir=target_runs_dir,
            baseline_run_override=baseline_run_override, graph_hash_override=graph_hash_override,
            res6_scope_override=res6_scope_override, toi_override=toi_override,
            dataset_override=dataset_override, release_override=release_override,
            gtfs_profile_override=gtfs_profile_override,
        )
        toi_override, dataset_override = pin_res["toi_override"], pin_res["dataset_override"]
        release_override, gtfs_profile_override = pin_res["release_override"], pin_res["gtfs_profile_override"]
        extra_global_lines.extend(pin_res["extra_global_lines"])

        resolved_toi = cls._resolve_override_param(toi_override.strip() if toi_override else None, "global.active_toi", base_config, "").strip().strip('"').strip("'")
        if not resolved_toi: raise KeyError("[GLOBAL-ARC-25] [GLOBAL-CFG-2] Missing required key 'global.active_toi'.")
        if toi_override is not None and str(toi_override).strip():
            toi_k_chk = f"global.toi_{resolved_toi}"
            if toi_k_chk not in base_config and toi_k_chk not in CONFIG and parse_toi_ring_slug(resolved_toi, base_config) is None:
                raise KeyError(f"[GLOBAL-ARC-25] [GLOBAL-CFG-2] Missing bounding box key '{toi_k_chk}'.")
        perim_spec = resolve_toi_context(base_config, resolved_toi, require_enabled=True)
        if gtfs_profile_override is not None and str(gtfs_profile_override).strip():
            clean_prof = str(gtfs_profile_override).strip().strip('"').strip("'")
            is_infra_no_toi = (str(dag_spec["name"]) == "infra") and not (toi_override is not None and str(toi_override).strip())
            if perim_spec is not None and not is_infra_no_toi:
                base_config["global.active_countries"] = list(perim_spec["active_countries"])
                prof = resolve_active_gtfs_profile(base_config, profile_id_override=clean_prof)
                if str(prof["osm_bundle_id"]) != str(perim_spec["osm_bundle_id"]):
                    raise ValueError(f"[GLOBAL-DEF-TOI] [REG-GEN-DAT-01] GTFS profile '{clean_prof}' osm_bundle_id='{prof['osm_bundle_id']}' != perimeter '{resolved_toi}' osm_bundle_id='{perim_spec['osm_bundle_id']}'.")
            else:
                prof_map = load_gtfs_profiles_cfg(base_config)
                if clean_prof not in prof_map:
                    raise KeyError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-25] Unknown GTFS profile_id '{clean_prof}'")
                prof = resolve_active_gtfs_profile(base_config, profile_id_override=clean_prof)
                if is_infra_no_toi and perim_spec is not None and str(prof["osm_bundle_id"]) != str(perim_spec["osm_bundle_id"]):
                    base_config["global.active_osm_bundle"] = str(prof["osm_bundle_id"])
                    extra_global_lines.append(f'active_osm_bundle = "{prof["osm_bundle_id"]}"')
            base_config["global.active_gtfs_profile"] = clean_prof
            extra_global_lines.append(f'active_gtfs_profile = "{clean_prof}"')

        stage_headers: Dict[str, str] = {"exp_build_canonical_packs": f'catalog_version = "{clean_catalog_version}"'} if clean_catalog_version else {}
        rel_cfg = base_config if "global.overture_release" in base_config else CONFIG
        if "global.overture_source_dataset" in run_id_fields:
            resolved_dataset = cls._resolve_and_validate_dataset_bounds(resolved_toi, dataset_override, base_config)
            resolved_release = cls._resolve_override_param(release_override, "global.overture_release", base_config, "").strip().strip('"').strip("'")
            if not resolved_release: raise KeyError("[GLOBAL-ARC-25] [GLOBAL-CFG-2] Missing required key 'global.overture_release'.")
            glob_rel = resolve_active_overture_release(rel_cfg) if resolved_release.lower() == "active" else resolved_release
            known_fields = {"global.overture_release": glob_rel, "global.overture_source_dataset": resolved_dataset, "global.active_toi": resolved_toi}
            glob_parts = [known_fields[fk] if fk in known_fields else cls._resolve_override_param(None, fk, base_config, "*").strip().strip('"').strip("'") for fk in run_id_fields]
            triplet_glob = f"{prefix}_*_{'_'.join(glob_parts)}"
            extra_global_lines.extend([f"overture_release = {resolved_release}", f"overture_source_dataset = {resolved_dataset}"])
        elif "overture_fetch_raw.candidate_release" in run_id_fields:
            ds_k, cr_k = "overture_fetch_raw.candidate_dataset", "overture_fetch_raw.candidate_release"
            resolved_cand_ds = cls._resolve_override_param(dataset_override, ds_k, base_config, resolved_toi).strip().strip('"').strip("'")
            is_cand_dl = resolved_cand_ds in ("datalake", "regional_datalake")
            cand_toi_k = "global.overture_datalake_bbox" if (is_cand_dl and ("global.overture_datalake_bbox" in base_config or "global.overture_datalake_bbox" in CONFIG)) else f"global.toi_{resolved_cand_ds}"
            if cand_toi_k not in base_config and cand_toi_k not in CONFIG: raise KeyError(f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Unknown dataset bounding box key '{cand_toi_k}'.")
            resolved_cand_rel = cls._resolve_override_param(release_override, cr_k, base_config, "").strip().strip('"').strip("'")
            if not resolved_cand_rel or resolved_cand_rel.lower() == "active": resolved_cand_rel = resolve_active_overture_release(rel_cfg)
            base_config[cr_k], base_config[ds_k] = resolved_cand_rel, resolved_cand_ds
            stage_headers = {"overture_fetch_raw": f"candidate_release = {resolved_cand_rel}\ncandidate_dataset = {resolved_cand_ds}\nlean_mode = {bool(lean_mode)}"}
            triplet_glob = f"{prefix}_*_{resolved_cand_rel}_{resolved_cand_ds}"
        else:
            if bool(dag_spec["requires_overture_preflight"]):
                resolved_dataset = cls._resolve_and_validate_dataset_bounds(resolved_toi, dataset_override, base_config)
                resolved_release = cls._resolve_override_param(release_override, "global.overture_release", base_config, "").strip().strip('"').strip("'")
                if not resolved_release: raise KeyError("[GLOBAL-ARC-25] [GLOBAL-CFG-2] Missing required key 'global.overture_release'.")
                extra_global_lines.extend([f"overture_release = {resolved_release}", f"overture_source_dataset = {resolved_dataset}"])
            else:
                if dataset_override is not None and str(dataset_override).strip(): extra_global_lines.append(f"overture_source_dataset = {cls._resolve_and_validate_dataset_bounds(resolved_toi, dataset_override, base_config)}")
                if release_override is not None and str(release_override).strip(): extra_global_lines.append(f"overture_release = {str(release_override).strip()}")
            field_vals = [resolved_toi if fk == "global.active_toi" else cls._resolve_override_param(None, fk, base_config, "*") for fk in run_id_fields]
            triplet_glob = f"{prefix}_*_{'_'.join(field_vals)}" if field_vals else f"{prefix}_*"

        normalized_order = cls._normalize_execution_order(execution_order)
        if perim_spec is not None:
            p_glob = cls._build_perimeter_override_lines(perim_spec)
            cli_keys = {ln.split("=", 1)[0].strip() for ln in extra_global_lines}
            extra_global_lines = [ln for ln in p_glob if ln.split("=", 1)[0].strip() not in cli_keys] + extra_global_lines
        chosen_cache: Dict[Tuple[str, ...], Path] = {}
        sections_blocks = cls.build_override_sections(
            normalized_order=normalized_order, active_stages=active_stages, base_config=base_config,
            header_block=header_block, resolved_toi=resolved_toi, target_runs_dir=target_runs_dir,
            triplet_glob=triplet_glob, chosen_cache=chosen_cache, input_fn=input_fn,
            extra_global_lines=extra_global_lines, stage_headers=stage_headers,
        )
        override_path.write_text("\n\n".join(sections_blocks) + "\n", encoding="utf-8")
        return override_path

    @staticmethod
    def print_audit(
        execution_order: List[Any], ini_dir_name: str = "ini",
        override_dir: Optional[Path] = None, dag_name: Optional[str] = None,
    ) -> None:
        base_cfg = load_config(ini_dir_name=ini_dir_name, apply_override=False)
        if "dag.execution_order" not in base_cfg: base_cfg["dag.execution_order"] = execution_order
        dag_spec = get_dag_spec(base_cfg, dag_name)
        active_dag, prefix = str(dag_spec["name"]), str(dag_spec["prefix"])
        latest_override = get_latest_override_file(override_dir, dag_prefix=prefix)
        print(f"\n🔍 Active Override: {latest_override.as_posix() if latest_override else 'NONE'}")
        ov_dir_str = override_dir.as_posix() if override_dir else None
        config = load_config(ini_dir_name=ini_dir_name, override_dir_name=ov_dir_str, apply_override=True, dag_name=dag_name)
        if dag_spec["order_key"] not in config: config[dag_spec["order_key"]] = execution_order
        for line in format_dag_routing_lines(config, colorize=True, dag_name=active_dag): print(line)
