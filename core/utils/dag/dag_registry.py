# core/utils/dag/dag_registry.py

from typing import Any, Dict, List, Mapping, Optional, Set


def list_registered_dags(config: Mapping[str, Any]) -> List[str]:
    """[GLOBAL-ARC-52] Returns the ordered list of registered DAG names from [dags].registry."""
    if "dags.registry" not in config:
        raise KeyError(
            "[GLOBAL-ARC-52] [GLOBAL-ARC-25] Missing 'dags.registry' in configuration."
        )
    raw = config["dags.registry"]
    if not isinstance(raw, list) or not raw or not all(isinstance(d, str) and d.strip() for d in raw):
        raise ValueError(
            "[GLOBAL-ARC-52] 'dags.registry' must be a non-empty list of non-empty DAG names."
        )
    dags = [d.strip() for d in raw]
    if len(dags) != len(set(dags)):
        raise ValueError(f"[GLOBAL-ARC-52] Duplicate DAG names in 'dags.registry': {dags}.")
    return dags


def get_dag_spec(config: Mapping[str, Any], dag_name: Optional[str] = None) -> Dict[str, Any]:
    """[GLOBAL-ARC-52] Resolves a DAG's prefix, order_key, execution_order, run_id_fields, and preflight flags."""
    registered = list_registered_dags(config)
    if dag_name is not None and str(dag_name).strip():
        target = str(dag_name).strip()
    elif "dags.default_dag" in config and str(config["dags.default_dag"]).strip():
        target = str(config["dags.default_dag"]).strip()
    else:
        raise KeyError(
            "[GLOBAL-ARC-52] [GLOBAL-ARC-25] Missing 'dags.default_dag' in configuration (no implicit 'iso' fallback)."
        )

    if target not in registered:
        raise KeyError(
            f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Unknown DAG '{target}' (registered={registered})."
        )

    prefix_k = f"dags.{target}.prefix"
    order_k = f"dags.{target}.order_key"
    fields_k = f"dags.{target}.run_id_fields"
    pf_k = f"dags.{target}.requires_infra_preflight"
    ov_pf_k = f"dags.{target}.requires_overture_preflight"
    fp_pf_k = f"dags.{target}.requires_footprint_preflight"
    iso_pf_k = f"dags.{target}.requires_iso_parent_preflight"

    for req_k in (prefix_k, order_k, fields_k, pf_k, ov_pf_k, fp_pf_k, iso_pf_k):
        if req_k not in config:
            raise KeyError(f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Missing required DAG key '{req_k}'.")

    prefix = str(config[prefix_k]).strip()
    order_key = str(config[order_k]).strip()
    run_id_fields = config[fields_k]
    if not prefix or not order_key or not isinstance(run_id_fields, list):
        raise ValueError(
            f"[GLOBAL-ARC-52] Invalid [dags.{target}] spec (prefix={prefix!r}, order_key={order_key!r})."
        )
    if order_key not in config:
        raise KeyError(
            f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Missing execution order key '{order_key}' for DAG '{target}'."
        )
    execution_order = config[order_key]
    if not isinstance(execution_order, list):
        raise ValueError(f"[GLOBAL-ARC-52] '{order_key}' for DAG '{target}' must be a list.")
    for b_k in (pf_k, ov_pf_k, fp_pf_k, iso_pf_k):
        if not isinstance(config[b_k], bool):
            raise ValueError(f"[GLOBAL-ARC-52] '{b_k}' must be a boolean, got {config[b_k]!r}.")
    return {
        "name": target,
        "prefix": prefix,
        "order_key": order_key,
        "execution_order": execution_order,
        "run_id_fields": [str(f).strip() for f in run_id_fields],
        "requires_infra_preflight": config[pf_k],
        "requires_overture_preflight": config[ov_pf_k],
        "requires_footprint_preflight": config[fp_pf_k],
        "requires_iso_parent_preflight": config[iso_pf_k],
    }


def get_all_dag_stage_ids(config: Mapping[str, Any]) -> Set[str]:
    """[GLOBAL-ARC-52] Returns global union of stage IDs across all registered DAGs, rejecting collisions."""
    owners: Dict[str, str] = {}
    for d_name in list_registered_dags(config):
        for entry in get_dag_spec(config, d_name)["execution_order"]:
            sid = str(entry["id"]) if isinstance(entry, dict) else str(entry)
            if sid in owners and owners[sid] != d_name:
                raise ValueError(
                    f"[GLOBAL-ARC-52] Stage ID collision '{sid}' across DAGs '{owners[sid]}' and '{d_name}'."
                )
            owners[sid] = d_name
    return set(owners.keys())


def resolve_stage_dag(config: Mapping[str, Any], stage_id: str) -> str:
    """[GLOBAL-ARC-52] Resolves the owner DAG name for stage_id across all registered DAGs."""
    owners: List[str] = []
    for d_name in list_registered_dags(config):
        for entry in get_dag_spec(config, d_name)["execution_order"]:
            sid = str(entry["id"]) if isinstance(entry, dict) else str(entry)
            if sid == stage_id and d_name not in owners:
                owners.append(d_name)
    if len(owners) > 1:
        raise ValueError(f"[GLOBAL-ARC-52] Stage ID collision '{stage_id}' across DAGs {owners}.")
    if len(owners) == 1:
        return owners[0]
    raise KeyError(f"[GLOBAL-ARC-52] Unknown stage_id '{stage_id}' across registered DAGs.")
