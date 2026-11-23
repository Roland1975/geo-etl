# tools/mixins/toggle_aliases/mixin_cli_actions.py

from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from config.settings import CONFIG, get_latest_override_file, load_config
from core.utils.utils_dag_routing import get_dag_spec
from core.utils.utils_logging_cli import format_dag_routing_lines


class ToggleCliActionsMixin:
    """[TOOL-DEVEX-01], [TOOL-DEVEX-05], [GLOBAL-CFG-2] & [GLOBAL-ARC-35] Orthogonal override file generation and console audit mixin."""

    @classmethod
    def _resolve_and_validate_dataset_bounds(
        cls: Any,
        resolved_toi: str,
        dataset_override: Optional[str],
        base_config: Dict[str, Any],
    ) -> str:
        toi_k = f"global.toi_{resolved_toi}"
        if toi_k in base_config:
            toi_bbox = base_config[toi_k]
        elif toi_k in CONFIG:
            toi_bbox = CONFIG[toi_k]
        else:
            raise KeyError(f"[GLOBAL-ARC-25] [GLOBAL-CFG-2] Missing bounding box key '{toi_k}'.")
        xmin_toi, ymin_toi, xmax_toi, ymax_toi = [float(v) for v in toi_bbox]

        if dataset_override is not None and str(dataset_override).strip():
            resolved_dataset = str(dataset_override).strip()
        else:
            cfg_ds = cls._resolve_override_param(
                None,
                "ingest_overture_transit.overture_source_dataset",
                base_config,
                resolved_toi,
            )
            cfg_ds_k = f"global.toi_{cfg_ds}"
            cfg_ds_bbox = (
                base_config[cfg_ds_k]
                if cfg_ds_k in base_config
                else (CONFIG[cfg_ds_k] if cfg_ds_k in CONFIG else None)
            )
            if (
                toi_k in base_config
                or toi_k in CONFIG
                or cfg_ds_bbox is None
                or float(cfg_ds_bbox[0]) > xmin_toi
                or float(cfg_ds_bbox[1]) > ymin_toi
                or float(cfg_ds_bbox[2]) < xmax_toi
                or float(cfg_ds_bbox[3]) < ymax_toi
            ):
                resolved_dataset = resolved_toi
            else:
                resolved_dataset = cfg_ds

        ds_k = f"global.toi_{resolved_dataset}"
        if ds_k in base_config:
            ds_bbox = base_config[ds_k]
        elif ds_k in CONFIG:
            ds_bbox = CONFIG[ds_k]
        else:
            raise KeyError(
                f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Unknown dataset bounding box key '{ds_k}'."
            )
        xmin_ds, ymin_ds, xmax_ds, ymax_ds = [float(v) for v in ds_bbox]
        if xmin_ds > xmin_toi or ymin_ds > ymin_toi or xmax_ds < xmax_toi or ymax_ds < ymax_toi:
            raise ValueError(
                f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Spatial truncation guard: dataset '{resolved_dataset}' "
                f"BBOX {ds_bbox} does not fully cover toi '{resolved_toi}' BBOX {toi_bbox}."
            )
        return resolved_dataset

    @classmethod
    def generate_override_file(
        cls: Any,
        active_aliases: Set[str],
        execution_order: List[Any],
        ini_dir_name: str = "ini",
        override_dir: Optional[Path] = None,
        toi_override: Optional[str] = None,
        dataset_override: Optional[str] = None,
        release_override: Optional[str] = None,
        runs_base_dir: Optional[Path] = None,
        input_fn: Optional[Callable[[str], str]] = None,
        dag_name: Optional[str] = None,
        osm_release_override: Optional[str] = None,
        gtfs_release_override: Optional[str] = None,
    ) -> Path:
        base_config = load_config(ini_dir_name=ini_dir_name, apply_override=False)
        extra_global_lines: List[str] = []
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
            if "global.gtfs_base_dir" in base_config:
                orig_gtfs = Path(str(base_config["global.gtfs_base_dir"]).strip().strip('"').strip("'"))
                new_gtfs = (orig_gtfs.parent / clean_gtfs).as_posix()
                base_config["global.gtfs_base_dir"] = new_gtfs
                extra_global_lines.append(f'gtfs_base_dir = "{new_gtfs}"')
        if "dag.execution_order" not in base_config:
            base_config["dag.execution_order"] = execution_order
        dag_spec = get_dag_spec(base_config, dag_name)
        if dag_spec["order_key"] not in base_config:
            base_config[dag_spec["order_key"]] = execution_order
        prefix = str(dag_spec["prefix"])
        run_id_fields = list(dag_spec["run_id_fields"])

        target_override_dir = override_dir if override_dir is not None else Path("override")
        target_override_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        override_path = target_override_dir / f"{prefix}_{ts}_override.ini"
        header_block = f"; {override_path.as_posix()}"

        resolved_toi = cls._resolve_override_param(
            toi_override, "global.active_toi", base_config, "uccle_churchill"
        )
        target_runs_dir = (
            runs_base_dir if runs_base_dir is not None else Path(str(base_config["global.output_base_dir"]))
        )
        if "ingest_overture_transit.overture_source_dataset" in run_id_fields:
            resolved_dataset = cls._resolve_and_validate_dataset_bounds(
                resolved_toi, dataset_override, base_config
            )
            resolved_release = cls._resolve_override_param(
                release_override,
                "ingest_overture_transit.overture_release",
                base_config,
                "2026-10-21.0",
            )
            triplet_glob = f"{prefix}_*_{resolved_release}_{resolved_dataset}_{resolved_toi}"
            ingest_header = (
                f"overture_release = {resolved_release}\n"
                f"overture_source_dataset = {resolved_dataset}"
            )
        else:
            if toi_override is not None and str(toi_override).strip():
                toi_k = f"global.toi_{resolved_toi}"
                if toi_k not in base_config and toi_k not in CONFIG:
                    raise KeyError(f"[GLOBAL-ARC-25] [GLOBAL-CFG-2] Missing bounding box key '{toi_k}'.")
            ingest_header = ""
            field_vals = [
                resolved_toi if fk == "global.active_toi" else cls._resolve_override_param(None, fk, base_config, "*")
                for fk in run_id_fields
            ]
            triplet_glob = f"{prefix}_*_{'_'.join(field_vals)}" if field_vals else f"{prefix}_*"

        chosen_cache: Dict[Tuple[str, ...], Path] = {}
        sections_blocks = cls.build_override_sections(
            normalized_order=cls._normalize_execution_order(execution_order),
            active_aliases=active_aliases,
            base_config=base_config,
            header_block=header_block,
            resolved_toi=resolved_toi,
            ingest_header=ingest_header,
            target_runs_dir=target_runs_dir,
            triplet_glob=triplet_glob,
            chosen_cache=chosen_cache,
            input_fn=input_fn,
            extra_global_lines=extra_global_lines,
        )
        override_path.write_text("\n\n".join(sections_blocks) + "\n", encoding="utf-8")
        return override_path

    @staticmethod
    def print_audit(
        execution_order: List[Any],
        ini_dir_name: str = "ini",
        override_dir: Optional[Path] = None,
        dag_name: Optional[str] = None,
    ) -> None:
        base_cfg = load_config(ini_dir_name=ini_dir_name, apply_override=False)
        if "dag.execution_order" not in base_cfg:
            base_cfg["dag.execution_order"] = execution_order
        dag_spec = get_dag_spec(base_cfg, dag_name)
        active_dag, prefix = str(dag_spec["name"]), str(dag_spec["prefix"])
        latest_override = get_latest_override_file(override_dir, dag_prefix=prefix)
        ov_str = latest_override.as_posix() if latest_override else "NONE"
        print(f"\n🔍 Active Override: {ov_str}")
        ov_dir_str = override_dir.as_posix() if override_dir else None
        config = load_config(
            ini_dir_name=ini_dir_name, override_dir_name=ov_dir_str, apply_override=True, dag_name=dag_name
        )
        if dag_spec["order_key"] not in config:
            config[dag_spec["order_key"]] = execution_order
        for line in format_dag_routing_lines(config, colorize=True, dag_name=active_dag):
            print(line)