# core/utils/dag/dag_run_paths.py

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple, Union

from core.utils.dag.dag_registry import get_dag_spec, list_registered_dags
from core.utils.dag.pin_resolver import PIN_PREFIX, resolve_pin_path


def infer_run_dag(config: Mapping[str, Any], run_id_or_path: Union[str, Path]) -> Optional[str]:
    """[GLOBAL-ARC-52] Infers the registered DAG name matching a run_id or path prefix."""
    raw = str(run_id_or_path).strip().rstrip("/\\")
    if not raw:
        return None
    run_name = Path(raw).name
    pairs: List[Tuple[str, str]] = []
    seen_prefixes: Dict[str, str] = {}
    for d_name in list_registered_dags(config):
        prefix = str(get_dag_spec(config, d_name)["prefix"]).strip()
        if prefix in seen_prefixes:
            raise ValueError(
                f"[GLOBAL-ARC-52] Duplicate DAG prefix '{prefix}' across DAGs '{seen_prefixes[prefix]}' and '{d_name}'."
            )
        seen_prefixes[prefix] = d_name
        pairs.append((d_name, prefix))
    pairs.sort(key=lambda item: (-len(item[1]), item[0]))
    for d_name, prefix in pairs:
        if run_name.startswith(f"{prefix}_"):
            return d_name
    return None


def get_dag_run_dir(
    config: Mapping[str, Any],
    dag_name: str,
    run_id: str,
    runs_base_dir: Optional[Path] = None,
) -> Path:
    """[GLOBAL-ARC-52] Builds the canonical partitioned run directory '<runs_base>/<dag>/<run_id>'."""
    spec = get_dag_spec(config, dag_name)
    clean_id = str(run_id).strip()
    if not clean_id or "/" in clean_id or "\\" in clean_id or clean_id in (".", ".."):
        raise ValueError(
            f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Invalid run_id '{run_id}' for DAG '{spec['name']}'."
        )
    if runs_base_dir is not None:
        base = Path(runs_base_dir)
    else:
        raw_out = str(config["global.output_base_dir"]).strip().strip('"').strip("'")
        if not raw_out:
            raise ValueError("[GLOBAL-ARC-25] [GLOBAL-ARC-52] Empty 'global.output_base_dir' in config.")
        base = Path(raw_out)
    return base / str(spec["name"]) / clean_id


def iter_dag_run_dirs(
    config: Mapping[str, Any],
    runs_base_dir: Optional[Path] = None,
    dag_name: Optional[str] = None,
    glob_pattern: Optional[str] = None,
    root_dir: Optional[Path] = None,
) -> List[Path]:
    """[GLOBAL-ARC-52] Lists Time Capsule runs across partitioned '<base>/<dag>/' and legacy flat '<base>/'."""
    target_dags = (
        [str(get_dag_spec(config, dag_name)["name"])]
        if (dag_name is not None and str(dag_name).strip())
        else list_registered_dags(config)
    )
    if runs_base_dir is not None:
        raw_base = Path(runs_base_dir)
    else:
        raw_out = str(config["global.output_base_dir"]).strip().strip('"').strip("'")
        if not raw_out:
            raise ValueError("[GLOBAL-ARC-25] [GLOBAL-ARC-52] Empty 'global.output_base_dir' in config.")
        raw_base = Path(raw_out)
    base = raw_base if (raw_base.is_absolute() or root_dir is None) else (Path(root_dir) / raw_base)
    if not base.is_dir():
        return []

    dag_prefixes = {d: f"{str(get_dag_spec(config, d)['prefix']).strip()}_" for d in target_dags}
    all_prefixes = tuple(dag_prefixes.values())
    clean_glob = glob_pattern.strip() if (glob_pattern is not None and glob_pattern.strip()) else None
    by_id: Dict[str, Path] = {}

    for d_name in target_dags:
        dag_dir = base / d_name
        if not dag_dir.is_dir():
            continue
        pfx = dag_prefixes[d_name]
        cands = dag_dir.glob(clean_glob) if clean_glob else dag_dir.iterdir()
        for cand in cands:
            if not cand.is_dir() or not cand.name.startswith(pfx):
                continue
            if cand.name in by_id and by_id[cand.name].resolve() != cand.resolve():
                raise ValueError(
                    f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Dual-layout run_id collision for '{cand.name}': "
                    f"'{by_id[cand.name].as_posix()}' vs '{cand.as_posix()}'."
                )
            by_id[cand.name] = cand

    flat_cands = base.glob(clean_glob) if clean_glob else base.iterdir()
    for cand in flat_cands:
        if not cand.is_dir() or not cand.name.startswith(all_prefixes):
            continue
        if cand.name in by_id and by_id[cand.name].resolve() != cand.resolve():
            raise ValueError(
                f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Dual-layout run_id collision for '{cand.name}': "
                f"'{by_id[cand.name].as_posix()}' vs '{cand.as_posix()}'."
            )
        by_id[cand.name] = cand

    return sorted(
        by_id.values(),
        key=lambda d: (d.name.split("_", 2)[1] if "_" in d.name else "", d.stat().st_mtime, d.name),
        reverse=True,
    )


def resolve_run_dir(
    config: Mapping[str, Any],
    run_override: Optional[str] = None,
    runs_base_dir: Optional[Path] = None,
    dag_name: Optional[str] = None,
    root_dir: Optional[Path] = None,
    error_tag: Optional[str] = None,
) -> Path:
    """[GLOBAL-ARC-52] Dual-read resolver for Time Capsule run directories with Fail-Fast collision guard."""
    raw_dag = str(dag_name).strip().lower() if (dag_name is not None and str(dag_name).strip()) else None
    clean_dag = "overture_raw" if raw_dag == "overture_raw" else (str(get_dag_spec(config, raw_dag)["name"]) if raw_dag is not None else None)
    if runs_base_dir is not None:
        raw_base = Path(runs_base_dir)
    else:
        raw_out = str(config["global.output_base_dir"]).strip().strip('"').strip("'")
        if not raw_out:
            raise ValueError("[GLOBAL-ARC-25] [GLOBAL-ARC-52] Empty 'global.output_base_dir' in config.")
        raw_base = Path(raw_out)
    base = raw_base if (raw_base.is_absolute() or root_dir is None) else (Path(root_dir) / raw_base)
    pfx_tag = f"{error_tag.strip()} " if (error_tag and error_tag.strip()) else ""

    if run_override is not None and str(run_override).strip():
        raw_str = str(run_override).strip().rstrip("/\\")
        if raw_str.startswith(PIN_PREFIX):
            try:
                pinned_path = resolve_pin_path(raw_str, data_dir=base.parent, dag_name=clean_dag, allow_bare_alias=False)
            except FileNotFoundError as exc:
                raise FileNotFoundError(f"{pfx_tag}[GLOBAL-ARC-52] {exc}") from exc
            except ValueError as exc:
                raise ValueError(f"{pfx_tag}[GLOBAL-ARC-52] {exc}") from exc
            if pinned_path is None or not pinned_path.is_dir():
                raise ValueError(
                    f"{pfx_tag}[TOOL-DEVEX-14] [GLOBAL-ARC-52] [GLOBAL-ARC-27] Pin '{run_override}' does not resolve to a run directory: '{pinned_path}'."
                )
            return pinned_path
        raw_p = Path(raw_str)
        if raw_p.is_dir():
            return raw_p
        if root_dir is not None and not raw_p.is_absolute() and (Path(root_dir) / raw_p).is_dir():
            return Path(root_dir) / raw_p
        try:
            bare_pin = resolve_pin_path(raw_str, data_dir=base.parent, dag_name=clean_dag, allow_bare_alias=True)
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"{pfx_tag}[GLOBAL-ARC-52] {exc}") from exc
        except ValueError as exc:
            raise ValueError(f"{pfx_tag}[GLOBAL-ARC-52] {exc}") from exc
        if bare_pin is not None:
            if not bare_pin.is_dir():
                raise ValueError(
                    f"{pfx_tag}[TOOL-DEVEX-14] [GLOBAL-ARC-52] [GLOBAL-ARC-27] Pin '{run_override}' does not resolve to a run directory: '{bare_pin.as_posix()}'."
                )
            return bare_pin
        run_name = raw_p.name
        inferred = infer_run_dag(config, run_name)
        part_dags = [inferred] if inferred else ([clean_dag] if (clean_dag and clean_dag != "overture_raw") else list_registered_dags(config))
        candidates = [base / d / run_name for d in part_dags] + [base / run_name]
        found: List[Path] = []
        seen_res: Set[Path] = set()
        for cand in candidates:
            if cand.is_dir():
                res = cand.resolve()
                if res not in seen_res:
                    seen_res.add(res)
                    found.append(cand)
        if len(found) > 1:
            paths_s = ", ".join(p.as_posix() for p in found)
            raise ValueError(
                f"{pfx_tag}[GLOBAL-ARC-52] [GLOBAL-ARC-27] Dual-layout collision for run '{run_override}': [{paths_s}]."
            )
        if len(found) == 1:
            return found[0]
        raise FileNotFoundError(
            f"{pfx_tag}[GLOBAL-ARC-52] [GLOBAL-ARC-27] Time Capsule run directory not found: '{run_override}' (searched '{base.as_posix()}')."
        )

    if clean_dag == "overture_raw":
        raise ValueError(f"{pfx_tag}[TOOL-DEVEX-14] [GLOBAL-ARC-52] [GLOBAL-ARC-27] 'overture_raw' requires an explicit run_override or pin reference.")
    runs = iter_dag_run_dirs(config, runs_base_dir=base, dag_name=clean_dag)
    if not runs:
        d_list = [clean_dag] if clean_dag else list_registered_dags(config)
        lbl = "/".join(f"{str(get_dag_spec(config, d)['prefix']).strip()}_*" for d in d_list)
        raise FileNotFoundError(
            f"{pfx_tag}[GLOBAL-ARC-52] [GLOBAL-ARC-27] No {lbl} Time Capsule directory found in '{base.as_posix()}'."
        )
    return runs[0]
