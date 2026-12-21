# config/settings.py

import ast
import configparser
import csv
from pathlib import Path
import re
from typing import Any, List, Optional, Set, Tuple

_TOI_RING_SLUG_RE = re.compile(r"^([a-z0-9_]+)_ring(\d+)_res6$")

OVERTURE_SCHEMAS = [
    "addresses_address", "base_bathymetry", "base_infrastructure", "base_land", "base_land_cover", "base_land_use",
    "base_water", "buildings_building", "buildings_building_part", "divisions_division", "divisions_division_area",
    "divisions_division_boundary", "places_place", "transportation_connector", "transportation_segment", "transit_stop", "transit_route",
]


class StrictConfig(dict):
    """[GLOBAL-ARC-25] Strict Configuration Enforcement forbidding .get() and missing keys."""
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

    def __getitem__(self, key: str) -> Any:
        try:
            return super().__getitem__(key)
        except KeyError as e:
            raise KeyError(f"[GLOBAL-ARC-25] Strict Configuration Enforcement: Missing required configuration key '{key}' in INI fragments.") from e

    def get(self, key: str, default: Any = None) -> Any:
        raise AttributeError("[GLOBAL-ARC-25] Permissive .get() is strictly forbidden to prevent silent fallback values. Use direct dictionary access config['key'].")


def get_latest_override_file(override_dir: Optional[Path] = None, dag_prefix: Optional[str] = None) -> Optional[Path]:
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


def resolve_ini_file_path(ini_dir: Path, stage_id: str, dag_name: Optional[str] = None) -> Path:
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


def _resolve_ring_toi_bbox(cfg: StrictConfig, active_toi: str) -> Optional[List[float]]:
    """[GLOBAL-DEF-TOI] Resolves dynamic '<base>_ring<k>_res6' WGS84 BBOX autonomously without core.* imports."""
    clean_slug = str(active_toi).strip().strip('"').strip("'")
    match = _TOI_RING_SLUG_RE.match(clean_slug)
    if match is None:
        return None
    base_slug, k_val = match.group(1), int(match.group(2))
    if base_slug.endswith("_res6") or _TOI_RING_SLUG_RE.match(base_slug) is not None:
        raise ValueError(f"[GLOBAL-DEF-TOI] Nested ring TOI slug is forbidden: '{clean_slug}'.")
    allowed_ks = tuple(int(v) for v in cfg["perimeters_toi.ring_ks"])
    if k_val not in allowed_ks:
        raise ValueError(f"[GLOBAL-DEF-TOI] Ring order k={k_val} in '{clean_slug}' is outside allowed ring_ks={list(allowed_ks)}.")
    pattern = str(cfg["perimeters_toi.ring_suffix_pattern"]).strip().strip('"').strip("'")
    if pattern.format(base=base_slug, k=k_val) != clean_slug:
        raise ValueError(f"[GLOBAL-DEF-TOI] Ring TOI slug '{clean_slug}' does not match ring_suffix_pattern '{pattern}'.")
    clip_to_profile = bool(cfg["perimeters_toi.ring_clip_to_profile"])
    base_key = f"global.toi_{base_slug}"
    if base_key not in cfg:
        return None
    base_bbox = cfg[base_key]
    if not isinstance(base_bbox, (list, tuple)) or len(base_bbox) != 4:
        raise ValueError(f"[GLOBAL-DEF-TOI] Expected 4-element base_bbox for '{base_slug}', got {base_bbox!r}.")
    min_lon, min_lat, max_lon, max_lat = (float(v) for v in base_bbox)
    if min_lon >= max_lon or min_lat >= max_lat:
        raise ValueError(f"[GLOBAL-DEF-TOI] Invalid base_bbox ordering for '{base_slug}': {[min_lon, min_lat, max_lon, max_lat]}.")
    import h3.api.basic_int as h3_int
    import shapely.geometry as sgeom
    import shapely.wkt as swkt

    geoms_to_fill: List[Any] = [sgeom.box(min_lon, min_lat, max_lon, max_lat)]
    if clip_to_profile and "global.gtfs_profiles_cfg_csv" in cfg and "global.active_gtfs_profile" in cfg:
        repo_root = Path(__file__).parent.parent
        csv_paths: List[Path] = []
        for ck in ("global.gtfs_profiles_cfg_csv", "global.gtfs_prune_polygons_cfg_csv"):
            raw_p = str(cfg[ck]).strip().strip('"').strip("'")
            p_csv = Path(raw_p) if Path(raw_p).is_absolute() else (repo_root / raw_p)
            if not p_csv.is_file():
                raise FileNotFoundError(f"[GLOBAL-ARC-25] [GLOBAL-DEF-TOI] Missing CSV '{ck}': {p_csv}")
            csv_paths.append(p_csv)
        pid = str(cfg["global.active_gtfs_profile"]).strip().strip('"').strip("'")
        prof_row = next((r for r in csv.DictReader(ln for ln in csv_paths[0].read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")) if str(r["profile_id"]).strip() == pid), None)
        if prof_row is None:
            raise KeyError(f"[GLOBAL-ARC-25] [GLOBAL-DEF-TOI] Unknown active GTFS profile '{pid}' in {csv_paths[0]}.")
        if str(prof_row["enabled"]).strip().lower() != "true":
            raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-DEF-TOI] GTFS profile '{pid}' is disabled.")
        scope = str(prof_row["prune_polygon_scope"]).strip()
        poly_row = next((r for r in csv.DictReader(ln for ln in csv_paths[1].read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")) if str(r["prune_polygon_scope"]).strip() == scope), None)
        if poly_row is None or str(poly_row["enabled"]).strip().lower() != "true":
            raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-DEF-TOI] Missing or disabled GTFS prune polygon scope '{scope}'.")
        try:
            profile_geom = swkt.loads(str(poly_row["polygon_wkt"]).strip())
        except Exception as exc:
            raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-DEF-TOI] Invalid GTFS prune polygon WKT for '{scope}': {exc}") from exc
        if profile_geom.is_empty or not profile_geom.is_valid:
            raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-DEF-TOI] Empty or invalid GTFS prune polygon geometry for '{scope}'.")
        clipped = geoms_to_fill[0].intersection(profile_geom)
        if clipped.is_empty or clipped.area <= 0.0:
            raise ValueError(f"[GLOBAL-DEF-TOI] Base BBOX {[min_lon, min_lat, max_lon, max_lat]} is disjoint from GTFS profile '{pid}'.")
        geoms_to_fill = [clipped, profile_geom]

    tile_sets: List[Set[int]] = []
    for root_geom in geoms_to_fill:
        atomic: List[Any] = []
        stack: List[Any] = [root_geom]
        while stack:
            cur = stack.pop()
            if not cur.is_empty:
                stack.extend(cur.geoms) if hasattr(cur, "geoms") else atomic.append(cur)
        tiles_r6: Set[int] = set()
        for res, step_deg in ((8, 0.0005), (9, 0.00015)):
            cells_res: Set[int] = set()
            for g in atomic:
                if g.geom_type == "Polygon":
                    if g.is_valid and g.area >= 1e-12 and len(g.exterior.coords) >= 4:
                        cells_res.update(h3_int.polygon_to_cells(h3_int.geo_to_h3shape(sgeom.mapping(g)), res))
                    cells_res.update(int(h3_int.latlng_to_cell(c[1], c[0], res)) for rg in (g.exterior, *g.interiors) for c in rg.segmentize(step_deg).coords)
                elif g.geom_type in ("LineString", "LinearRing"):
                    cells_res.update(int(h3_int.latlng_to_cell(c[1], c[0], res)) for c in g.segmentize(step_deg).coords)
                elif g.geom_type == "Point":
                    cells_res.add(int(h3_int.latlng_to_cell(g.y, g.x, res)))
            if not cells_res and not root_geom.centroid.is_empty:
                cells_res.add(int(h3_int.latlng_to_cell(root_geom.centroid.y, root_geom.centroid.x, res)))
            tiles_r6.update(int(h3_int.cell_to_parent(c, 6)) for c in cells_res)
        tile_sets.append(tiles_r6)
    dilated = {int(nb) for c6 in tile_sets[0] for nb in h3_int.grid_disk(c6, k_val)}
    tiles_k = sorted(dilated & tile_sets[1]) if len(tile_sets) == 2 else sorted(dilated)
    if not tiles_k:
        raise ValueError(f"[GLOBAL-DEF-TOI] Empty H3 Res 6 tile set for ring_k={k_val} and base_bbox={[min_lon, min_lat, max_lon, max_lat]}.")
    pts = [pt for c6 in tiles_k for pt in h3_int.cell_to_boundary(c6)]
    return [round(min(p[1] for p in pts), 6), round(min(p[0] for p in pts), 6), round(max(p[1] for p in pts), 6), round(max(p[0] for p in pts), 6)]


def load_config(ini_dir_name: str = "ini", override_dir_name: Optional[str] = None, apply_override: bool = True, dag_name: Optional[str] = None) -> StrictConfig:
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
    active_dag_name: Optional[str] = None
    if dag_name is not None and str(dag_name).strip():
        clean_dag = str(dag_name).strip()
        if not (parser.has_section(f"dags.{clean_dag}") and parser.has_option(f"dags.{clean_dag}", "prefix")):
            raise KeyError(f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Unknown DAG '{clean_dag}' in [dags] registry.")
        if parser.has_option("dags", "registry"):
            reg_vals = ast.literal_eval(parser["dags"]["registry"].strip())
            if not isinstance(reg_vals, list) or clean_dag not in [str(d).strip() for d in reg_vals]:
                raise KeyError(f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Unknown DAG '{clean_dag}' in [dags] registry.")
        dag_prefix = parser[f"dags.{clean_dag}"]["prefix"].strip()
        active_dag_name = clean_dag
    elif parser.has_option("dags", "default_dag"):
        eff_dag = parser["dags"]["default_dag"].strip()
        if not (parser.has_section(f"dags.{eff_dag}") and parser.has_option(f"dags.{eff_dag}", "prefix")):
            raise KeyError(f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Default DAG '{eff_dag}' missing [dags.{eff_dag}].prefix.")
        dag_prefix = parser[f"dags.{eff_dag}"]["prefix"].strip()
        active_dag_name = eff_dag

    override_sets_active_profile = False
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
            ov_parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
            ov_parser.read(str(latest_ov), encoding="utf-8")
            override_sets_active_profile = ov_parser.has_option("engine", "active_profile")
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
            ring_bbox = _resolve_ring_toi_bbox(cfg, active_toi)
            if ring_bbox is not None:
                cfg[toi_key] = ring_bbox
        if toi_key not in cfg:
            raise KeyError(f"[GLOBAL-ARC-25] Active TOI '{active_toi}' lacks key '{toi_key}'.")
        cfg["global.toi"] = cfg[toi_key]

    prof_name: Optional[str] = None
    dag_prof_key = f"dags.{active_dag_name}.engine_profile" if active_dag_name is not None else None
    if override_sets_active_profile and "engine.active_profile" in cfg:
        prof_name = str(cfg["engine.active_profile"]).strip().lower()
    elif dag_prof_key is not None and dag_prof_key in cfg and str(cfg[dag_prof_key]).strip():
        prof_name = str(cfg[dag_prof_key]).strip().lower()
        cfg["engine.active_profile"] = prof_name
    elif "engine.active_profile" in cfg:
        prof_name = str(cfg["engine.active_profile"]).strip().lower()

    if prof_name is not None:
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