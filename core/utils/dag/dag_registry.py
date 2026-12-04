# core/utils/dag/dag_registry.py

from typing import Any, Dict, List, Mapping, Optional, Set

_ISO_DEFAULT_RUN_ID_FIELDS: List[str] = [
    "ingest_overture_transit.overture_release",
    "ingest_overture_transit.overture_source_dataset",
    "global.active_toi",
]


def list_registered_dags(config: Mapping[str, Any]) -> List[str]:
    """[GLOBAL-ARC-52] Returns the ordered list of registered DAG names from [dags].registry."""
    if "dags.registry" in config:
        raw = config["dags.registry"]
        if not isinstance(raw, list) or not raw or not all(isinstance(d, str) and d.strip() for d in raw):
            raise ValueError(
                "[GLOBAL-ARC-52] 'dags.registry' must be a non-empty list of non-empty DAG names."
            )
        dags = [d.strip() for d in raw]
        if len(dags) != len(set(dags)):
            raise ValueError(f"[GLOBAL-ARC-52] Duplicate DAG names in 'dags.registry': {dags}.")
        return dags
    if "dag.execution_order" in config:
        return ["iso"]
    raise KeyError(
        "[GLOBAL-ARC-52] [GLOBAL-ARC-25] Missing 'dags.registry' (and legacy 'dag.execution_order') in configuration."
    )


def get_dag_spec(config: Mapping[str, Any], dag_name: Optional[str] = None) -> Dict[str, Any]:
    """[GLOBAL-ARC-52] Resolves a DAG's prefix, order_key, execution_order, and run_id_fields."""
    registered = list_registered_dags(config)
    if dag_name is not None and str(dag_name).strip():
        target = str(dag_name).strip()
    elif "dags.default_dag" in config and str(config["dags.default_dag"]).strip():
        target = str(config["dags.default_dag"]).strip()
    else:
        target = "iso"

    if target not in registered:
        raise KeyError(
            f"[GLOBAL-ARC-52] [GLOBAL-ARC-25] Unknown DAG '{target}' (registered={registered})."
        )

    prefix_k = f"dags.{target}.prefix"
    order_k = f"dags.{target}.order_key"
    fields_k = f"dags.{target}.run_id_fields"

    if target == "iso" and prefix_k not in config and order_k not in config and fields_k not in config:
        if "dag.execution_order" not in config:
            raise KeyError("[GLOBAL-ARC-52] [GLOBAL-ARC-25] Missing 'dag.execution_order' for DAG 'iso'.")
        return {
            "name": "iso",
            "prefix": "ISO",
            "order_key": "dag.execution_order",
            "execution_order": config["dag.execution_order"],
            "run_id_fields": list(_ISO_DEFAULT_RUN_ID_FIELDS),
            "requires_infra_preflight": True,
            "requires_overture_preflight": True,
            "requires_footprint_preflight": True,
        }

    for req_k in (prefix_k, order_k, fields_k):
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
    pf_k = f"dags.{target}.requires_infra_preflight"
    requires_infra_preflight = bool(config[pf_k]) if pf_k in config else False
    ov_pf_k = f"dags.{target}.requires_overture_preflight"
    requires_overture_preflight = bool(config[ov_pf_k]) if ov_pf_k in config else False
    fp_pf_k = f"dags.{target}.requires_footprint_preflight"
    requires_footprint_preflight = bool(config[fp_pf_k]) if fp_pf_k in config else False
    return {
        "name": target,
        "prefix": prefix,
        "order_key": order_key,
        "execution_order": execution_order,
        "run_id_fields": [str(f).strip() for f in run_id_fields],
        "requires_infra_preflight": requires_infra_preflight,
        "requires_overture_preflight": requires_overture_preflight,
        "requires_footprint_preflight": requires_footprint_preflight,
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
