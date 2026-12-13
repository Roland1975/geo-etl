# config/settings.py

import ast
import configparser
import csv
from pathlib import Path
from typing import Any, List, Optional, Tuple

OVERTURE_SCHEMAS = [
    "addresses_address", "base_bathymetry", "base_infrastructure",
    "base_land", "base_land_cover", "base_land_use", "base_water",
    "buildings_building", "buildings_building_part",
    "divisions_division", "divisions_division_area", "divisions_division_boundary",
    "places_place", "transportation_connector", "transportation_segment",
    "transit_stop", "transit_route",
]


class StrictConfig(dict):
    """[GLOBAL-ARC-25] Strict Configuration Enforcement forbidding .get() and missing keys."""
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

    def __getitem__(self, key: str) -> Any:
        try:
            return super().__getitem__(key)
        except KeyError as e:
            raise KeyError(
                f"[GLOBAL-ARC-25] Strict Configuration Enforcement: "
                f"Missing required configuration key '{key}' in INI fragments."
            ) from e

    def get(self, key: str, default: Any = None) -> Any:
        raise AttributeError(
            "[GLOBAL-ARC-25] Permissive .get() is strictly forbidden to prevent silent "
            "fallback values. Use direct dictionary access config['key']."
        )


def get_latest_override_file(
    override_dir: Optional[Path] = None,
    dag_prefix: Optional[str] = None,
) -> Optional[Path]:
    """[GLOBAL-ARC-35] & [GLOBAL-ARC-52] Returns the most recent override/<PREFIX>_*_override.ini file if any exists."""
    target = override_dir if override_dir is not None else (Path(__file__).parent.parent / "override")
    if not target.exists() or not target.is_dir():
        return None
    pattern = f"{dag_prefix.strip()}_*_override.ini" if (dag_prefix is not None and dag_prefix.strip()) else "*_override.ini"
    files = sorted(target.glob(pattern), reverse=True)
    return files[0] if files else None


def _ini_load_priority(path: Path) -> Tuple[int, str]:
    """[GLOBAL-CFG-1] Deterministic 4-level INI load priority: global(0) -> *_dag(1) -> common(2) -> stages(3)."""
    name = path.name
    if name.endswith("_dag.ini"):
        return (1, name)
    if name.startswith(("global_", "00_", "01_", "02_")) or name == "perimeters_toi.ini":
        return (0, name)
    if name.startswith("common_"):
        return (2, name)
    return (3, name)


def resolve_ini_file_path(
    ini_dir: Path,
    stage_id: str,
    dag_name: Optional[str] = None,
) -> Path:
    """[GLOBAL-CFG-1] & [GLOBAL-ARC-52] Resolves stage INI path with DAG prefix and legacy fallback."""
    if not stage_id or not stage_id.strip():
        raise ValueError("[GLOBAL-ARC-25] [GLOBAL-CFG-1] stage_id must not be empty.")
    sid = stage_id.strip()
    clean_dag = dag_name.strip().lower() if dag_name is not None and dag_name.strip() else None
    if clean_dag is not None:
        prefixed_stage = sid.startswith(f"{clean_dag}_") or (clean_dag == "exports" and sid.startswith("exp_"))
        raw_cands: List[Path] = (
            [ini_dir / f"{sid}.ini", ini_dir / f"common_{sid}.ini"]
            if prefixed_stage
            else [ini_dir / f"{clean_dag}_{sid}.ini", ini_dir / f"common_{sid}.ini", ini_dir / f"{sid}.ini"]
        )
    elif sid.startswith(("global_", "common_", "iso_", "infra_", "overture_", "exp_")) or sid.endswith("_dag"):
        raw_cands = [ini_dir / f"{sid}.ini"]
    else:
        raw_cands = [ini_dir / f"iso_{sid}.ini", ini_dir / f"common_{sid}.ini", ini_dir / f"{sid}.ini"]
    candidates = list(dict.fromkeys(raw_cands))
    for cand in candidates:
        if cand.is_file():
            return cand
    return candidates[0] if clean_dag is not None else (ini_dir / f"{sid}.ini")


def load_config(
    ini_dir_name: str = "ini",
    override_dir_name: Optional[str] = None,
    apply_override: bool = True,
    dag_name: Optional[str] = None,
) -> StrictConfig:
    """[GLOBAL-CFG-1], [GLOBAL-ARC-35] & [GLOBAL-ARC-52] Loads INI fragments and DAG-namespaced override into StrictConfig."""
    config_dir = Path(__file__).parent / ini_dir_name
    if not config_dir.exists():
        raise FileNotFoundError(f"[GLOBAL-ARC-25] Missing configuration directory: {config_dir}")
    ini_files = sorted(config_dir.glob("*.ini"), key=_ini_load_priority)
    if not ini_files:
        raise FileNotFoundError(f"[GLOBAL-ARC-25] No INI fragments found in: {config_dir}")

    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    parser.read([str(f) for f in ini_files], encoding="utf-8")

    dag_prefix: Optional[str] = None
    if dag_name is not None and str(dag_name).strip():
        clean_dag = str(dag_name).strip()
        if not (parser.has_section(f"dags.{clean_dag}") and parser.has_option(f"dags.{clean_dag}", "prefix")):
            raise KeyError(f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Unknown DAG '{clean_dag}' in [dags] registry.")
        if parser.has_option("dags", "registry"):
            reg_vals = ast.literal_eval(parser["dags"]["registry"].strip())
            if not isinstance(reg_vals, list) or clean_dag not in [str(d).strip() for d in reg_vals]:
                raise KeyError(f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Unknown DAG '{clean_dag}' in [dags] registry.")
        dag_prefix = parser[f"dags.{clean_dag}"]["prefix"].strip()
    elif parser.has_option("dags", "default_dag"):
        eff_dag = parser["dags"]["default_dag"].strip()
        if not (parser.has_section(f"dags.{eff_dag}") and parser.has_option(f"dags.{eff_dag}", "prefix")):
            raise KeyError(f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Default DAG '{eff_dag}' missing [dags.{eff_dag}].prefix.")
        dag_prefix = parser[f"dags.{eff_dag}"]["prefix"].strip()

    if apply_override:
        if override_dir_name is not None:
            ov_dir = Path(override_dir_name)
        elif ini_dir_name == "ini":
            ov_dir = Path(__file__).parent.parent / "override"
        else:
            ov_dir = Path(ini_dir_name) / "override"
        latest_ov = get_latest_override_file(ov_dir, dag_prefix=dag_prefix)
        if (
            latest_ov is None
            and dag_name is None
            and override_dir_name is not None
            and (ov_dir / "test_override.ini").is_file()
        ):
            latest_ov = ov_dir / "test_override.ini"
        if latest_ov is not None:
            parser.read(str(latest_ov), encoding="utf-8")

    cfg = StrictConfig()
    for section in parser.sections():
        for key, value in parser.items(section):
            v_str = value.strip()
            v_low = v_str.lower()
            if v_low.startswith("true") and (len(v_low) == 4 or v_low[4] in (";", "#", " ")):
                parsed: Any = True
            elif v_low.startswith("false") and (len(v_low) == 5 or v_low[5] in (";", "#", " ")):
                parsed = False
            else:
                try:
                    parsed = ast.literal_eval(v_str)
                except (ValueError, SyntaxError):
                    parsed = v_str
            cfg[f"{section}.{key}"] = parsed

    repo_root = Path(__file__).parent.parent
    for csv_key in ("global.perimeters_toi_cfg_csv", "global.gtfs_profiles_cfg_csv", "global.gtfs_prune_polygons_cfg_csv"):
        if csv_key in cfg:
            raw_csv = str(cfg[csv_key]).strip().strip('"').strip("'")
            if raw_csv and not Path(raw_csv).is_absolute():
                cand = repo_root / raw_csv
                if cand.is_file():
                    cfg[csv_key] = cand.as_posix()

    if "global.perimeters_toi_cfg_csv" in cfg:
        raw_p = str(cfg["global.perimeters_toi_cfg_csv"]).strip().strip('"').strip("'")
        p_csv = Path(raw_p) if Path(raw_p).is_absolute() else (repo_root / raw_p)
        if p_csv.is_file():
            p_lines = [ln for ln in p_csv.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
            for r in csv.DictReader(p_lines):
                slug = str(r["toi_slug"]).strip()
                if slug and f"global.toi_{slug}" not in cfg:
                    cfg[f"global.toi_{slug}"] = [float(r["min_lon"]), float(r["min_lat"]), float(r["max_lon"]), float(r["max_lat"])]

    if "global.active_toi" in cfg:
        active_toi = str(cfg["global.active_toi"])
        cfg["global.toi_name"] = active_toi
        toi_key = f"global.toi_{active_toi}"
        if toi_key not in cfg:
            from core.utils.config.toi_ring_resolver import parse_toi_ring_slug, resolve_toi_ring_spec
            if parse_toi_ring_slug(active_toi, config=cfg) is not None:
                ring_spec = resolve_toi_ring_spec(cfg, active_toi, require_enabled=False)
                if ring_spec is not None:
                    cfg[toi_key] = list(ring_spec["bbox"])
        if toi_key not in cfg:
            raise KeyError(f"[GLOBAL-ARC-25] Active TOI '{active_toi}' lacks key '{toi_key}'.")
        cfg["global.toi"] = cfg[toi_key]

    if "engine.active_profile" in cfg:
        prof_name = str(cfg["engine.active_profile"]).lower()
        prof_key = f"engine.profiles.{prof_name}"
        if prof_key not in cfg:
            raise KeyError(f"[GLOBAL-ARC-25] Active profile '{prof_name}' missing in [engine.profiles].")
        prof = cfg[prof_key]
        for k in ("cpu_max_workers", "io_max_workers", "spatial_batch_size_cpu", "spatial_batch_size_io", "parquet_row_group_size"):
            cfg[f"global.{k}"] = prof[k]
        cfg["engine.max_memory_per_thread"] = prof["max_memory_per_thread"]
        cfg["engine.max_memory_global"] = prof["max_memory_global"]
        if "global.max_threads" not in cfg:
            cfg["global.max_threads"] = prof["cpu_max_workers"]

    return cfg


CONFIG = load_config()