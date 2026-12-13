# core/audit/utils_contract_validator.py

import logging
from pathlib import Path
from typing import Dict, Tuple, Type
import duckdb

from core.audit.utils_parquet_contracts import (
    DYNAMIC_TUPLE_PLACEHOLDERS,
    validate_dynamic_wide_res12_columns,
)

logger = logging.getLogger(__name__)


def _raise_contract_error(msg: str, exc_cls: Type[Exception] = TypeError) -> None:
    tagged_msg = msg if "[" in msg else f"[GLOBAL-ARC-36] {msg}"
    logger.error(tagged_msg)
    raise exc_cls(tagged_msg)


def _verify_z_order_sorting(
    conn: duckdb.DuckDBPyConnection,
    str_path: str,
    fname: str,
    z_key: Tuple[str, ...] = (),
    is_magnet_features: bool = False,
) -> None:
    if not z_key and not is_magnet_features:
        return
    prev_row = conn.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
    prev_preserve = str(prev_row[0]).lower() == "true" if prev_row else False
    conn.execute("PRAGMA preserve_insertion_order=true")
    try:
        if z_key:
            cols_sql = ", ".join(z_key)
            lags_sql = ", ".join(f"LAG({c}) OVER () AS p{i}" for i, c in enumerate(z_key, start=1))
            preds = []
            for i, c in enumerate(z_key, start=1):
                eq_pfx = "".join(f"p{j} = {z_key[j - 1]} AND " for j in range(1, i))
                preds.append(f"({eq_pfx}((p{i} IS NULL AND {c} IS NOT NULL) OR p{i} > {c}))")
            unsorted = conn.execute(
                f"SELECT COUNT(*) FROM (SELECT {cols_sql}, {lags_sql}, "
                f"ROW_NUMBER() OVER () AS rn FROM read_parquet('{str_path}')) "
                f"WHERE rn > 1 AND ({' OR '.join(preds)})"
            ).fetchone()
            if unsorted and unsorted[0] > 0:
                key_lbl = f"({', '.join(z_key)})" if len(z_key) > 1 else z_key[0]
                _raise_contract_error(
                    f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: not ordered by {key_lbl}.",
                    ValueError,
                )
        if is_magnet_features:
            umf = conn.execute(
                f"SELECT COUNT(*) FROM (SELECT COALESCE(h3_res12, 0) AS k1, entity_role AS k2, entity_id AS k3, "
                f"LAG(COALESCE(h3_res12, 0)) OVER () AS p1, LAG(entity_role) OVER () AS p2, "
                f"LAG(entity_id) OVER () AS p3, ROW_NUMBER() OVER () AS rn FROM read_parquet('{str_path}')) "
                f"WHERE k2 IS NULL OR k3 IS NULL OR (rn > 1 AND (p1 > k1 OR (p1 = k1 AND p2 > k2) "
                f"OR (p1 = k1 AND p2 = k2 AND p3 > k3)))"
            ).fetchone()
            if umf and umf[0] > 0:
                _raise_contract_error(
                    f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {fname}: "
                    f"not ordered by (COALESCE(h3_res12, 0), entity_role, entity_id) or NULL entity_role/entity_id.",
                    ValueError,
                )
    finally:
        conn.execute(f"PRAGMA preserve_insertion_order={'true' if prev_preserve else 'false'}")


def is_flat_1nf_contract(expected_contract: Dict[str, str], include_lookup: bool = True) -> bool:
    """[GLOBAL-ARC-45] Returns True if the contract defines a strictly flat scalar 1NF Parquet table."""
    ec = expected_contract
    is_flat_h3 = "isochrone_h3_cell" in ec or "origin_res12" in ec
    is_wide_res12 = bool(DYNAMIC_TUPLE_PLACEHOLDERS.intersection(ec))
    is_wide_res11 = "h3_res11" in ec and "h3_res12" not in ec
    is_div_bridge = "h3_cell" in ec and "hierarchy_level" in ec
    is_div_lookup = include_lookup and (
        ("div_hash_id" in ec and "h3_res12" not in ec)
        or ("h3_res9" in ec and "calm_street_ratio" in ec and "h3_res12" not in ec)
    )
    is_tt_matrix = "h3_res12" in ec and "dist_to_parent_anchor_m" in ec
    is_metrics_registry = (
        ("run_id" in ec and "ts_utc" in ec and "dag_name" in ec)
        or ("run_id" in ec and "stage_id" in ec and "cost_bucket" in ec)
        or ("cell_id" in ec and "palier" in ec and "axe" in ec)
    )
    is_territory_profile = any(
        k in ec for k in ("has_unit_3d_signal", "normalized_pattern", "med_floor_height_m", "brand_key", "inferred_brand_kind", "conf_p50")
    )
    is_prep_flat = any(
        k in ec
        for k in (
            "origin_res11",
            "origin_h3",
            "target_res11",
            "target_node_id",
            "parent_res9",
            "score_n1_retail_loco",
            "elected_cell_h3",
            "local_loco",
        )
    )
    is_commercial_pack = any(
        k in ec
        for k in (
            "qa_status_code", "pole_elected_h3", "cell_coverage_ratio", "local_house_cnt",
            "local_poi_cnt", "gravity_n1_retail_score", "has_cat_education_10m_ped",
            "has_cat_public_transit_10m_ped", "local_transit_stop_cnt",
        )
    )
    return (
        is_flat_h3
        or is_wide_res11
        or is_wide_res12
        or is_div_bridge
        or is_div_lookup
        or is_tt_matrix
        or is_prep_flat
        or is_metrics_registry
        or is_territory_profile
        or is_commercial_pack
    )


def validate_parquet_file_contract(
    conn: duckdb.DuckDBPyConnection,
    file_path: Path,
    expected_contract: Dict[str, str],
    require_misc: bool = True,
    rule_tag: str = "[GLOBAL-ARC-36]",
) -> bool:
    """[GLOBAL-ARC-36], [GLOBAL-ARC-38], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] Parquet validator."""
    try:
        str_path, fname = file_path.as_posix(), file_path.name
        res_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
        is_empty = res_count is not None and res_count[0] == 0
        desc_rows = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
        actual_cols = {r[0]: r[1] for r in desc_rows}
        ec = expected_contract
        is_wide_res12 = bool(DYNAMIC_TUPLE_PLACEHOLDERS.intersection(ec))
        is_wide_res11 = "h3_res11" in ec and "h3_res12" not in ec
        is_magnet_features = "h3_res12" in ec and "entity_role" in ec and "entity_id" in ec
        is_div_bridge = "h3_cell" in ec and "hierarchy_level" in ec
        z_key: Tuple[str, ...] = ()
        if "isochrone_h3_cell" in ec:
            z_key = ("origin_h3_cell", "isochrone_h3_cell")
        elif "origin_res12" in ec:
            z_key = ("origin_res12", "target_res12", "mode")
        elif is_div_bridge:
            z_key = ("h3_cell", "hierarchy_level", "division_id")
        elif "origin_h3" in ec and "target_res9" in ec:
            z_key = ("mode", "origin_h3", "target_res9")
        elif "origin_h3" in ec and "origin_res" in ec and "target_h3" in ec and "target_res" in ec:
            z_key = ("mode", "origin_res", "origin_h3", "target_h3")
        elif "origin_res11" in ec and "target_res11" in ec and "mode" in ec:
            z_key = ("origin_res11", "target_res11", "mode")
        elif "parent_res9" in ec and "target_res11" in ec and "mode" in ec:
            z_key = ("parent_res9", "target_res11", "mode")
        elif "parent_res9" in ec and "hub_res11" in ec:
            z_key = ("parent_res9", "hub_res11")
        elif "h3_res12" in ec and "class_prio" in ec and "segment_id" in ec:
            z_key = ("h3_res12", "class_prio", "segment_id")
        elif "target_res11" in ec and "pole_stratum_slug" in ec and "pole_id" in ec:
            z_key = ("target_res11", "pole_stratum_slug", "pole_id")
        elif "target_node_id" in ec and "tuple_slug" in ec and "entity_id" in ec:
            z_key = ("target_node_id", "tuple_slug", "entity_id")
        elif "target_res11" in ec and "tuple_slug" in ec and "entity_id" in ec and "target_node_id" not in ec and "parent_res9" not in ec:
            z_key = ("target_res11", "tuple_slug", "entity_id")
        elif "h3_res12" in ec and "h3_res9" in ec and "entity_id" in ec and "entity_role" not in ec:
            z_key = ("h3_res12", "h3_res9", "entity_id")
        elif "target_slug" in ec and "target_res12" in ec:
            z_key = ("target_slug", "target_res12")
        elif "h3_cell" in ec and "siblings_ids" in ec and "hierarchy_level" not in ec:
            z_key = ("h3_cell",)
        elif "div_hash_id" in ec and "h3_res12" not in ec:
            z_key = ("div_hash_id",)
        elif "division_id" in ec and "hierarchy_level" in ec and "h3_cell" not in ec:
            z_key = ("division_id",)
        elif "country_iso2" in ec and "division_id" in ec and "area_km2" in ec:
            z_key = ("country_iso2",)
        elif "country_iso2" in ec and "region_scope" in ec and "language_zone" in ec and "source_dataset" in ec:
            z_key = ("country_iso2", "region_scope", "language_zone", "source_dataset")
        elif "country_iso2" in ec and "language_zone" in ec and "field_name" in ec and "row_count" in ec:
            z_key = ("country_iso2", "language_zone", "field_name", "row_count")
        elif "country_iso2" in ec and "region_scope" in ec and "med_floor_height_m" in ec:
            z_key = ("country_iso2", "region_scope", "subtype", "class")
        elif "brand_key" in ec and ("inferred_brand_kind" in ec or "occurrence_count" in ec):
            z_key = ("brand_key",)
        elif "country_iso2" in ec and "basic_category" in ec and "conf_p50" in ec:
            z_key = ("country_iso2", "basic_category")
        elif is_wide_res11:
            z_key = ("h3_res11",)
        elif "h3_res12" in ec and "entity_role" not in ec:
            z_key = ("h3_res12",)
        elif "parent_res9" in ec:
            z_key = ("parent_res9",)
        elif "origin_res11" in ec and "h3_res12" not in ec:
            z_key = ("origin_res11",)
        elif "target_node_id" in ec:
            z_key = ("target_node_id",)
        elif "target_res11" in ec and "target_node_id" not in ec:
            z_key = ("target_res11",)
        elif "h3_res9" in ec and ("local_loco" in ec or ("calm_street_ratio" in ec and "h3_res12" not in ec)):
            z_key = ("h3_res9",)
        elif "pole_id" in ec and "pole_elected_h3" in ec:
            z_key = ("pole_id",)
        elif "h3_res9" in ec and "cell_coverage_ratio" in ec:
            z_key = ("h3_res9",)
        elif "h3_res8" in ec and "cell_coverage_ratio" in ec:
            z_key = ("h3_res8",)
        elif "ts_utc" in ec and "run_id" in ec and "dag_name" in ec:
            z_key = ("ts_utc", "run_id")
        elif "run_id" in ec and "stage_id" in ec and "cost_bucket" in ec:
            z_key = ("run_id", "stage_id")
        elif "cell_id" in ec and "palier" in ec and "axe" in ec:
            z_key = ("palier", "axe")
        has_geom_contract = any(str(t).upper().startswith("GEOMETRY") for t in expected_contract.values())
        if is_flat_1nf_contract(ec):
            for act_col, act_type in actual_cols.items():
                if has_geom_contract and act_col == "bbox" and act_type.upper().startswith("STRUCT("):
                    continue
                if "[" in act_type or any(t in act_type.upper() for t in ("LIST", "ARRAY", "STRUCT", "MAP")):
                    _raise_contract_error(
                        f"[GLOBAL-ARC-45] Flat Schema Violation in {fname}: "
                        f"Nested column '{act_col}' ({act_type}) is strictly forbidden."
                    )
        for col_name, exp_type in expected_contract.items():
            if col_name in DYNAMIC_TUPLE_PLACEHOLDERS:
                continue
            if col_name not in actual_cols:
                _raise_contract_error(
                    f"{rule_tag} Contract Violation: Missing mandatory column '{col_name}' in {fname}",
                    ValueError,
                )
            act_type = actual_cols[col_name]
            n_exp = exp_type.replace('"', "").replace("'", "").replace(" ", "").lower()
            n_act = act_type.replace('"', "").replace("'", "").replace(" ", "").lower()
            if exp_type.startswith("GEOMETRY"):
                if not act_type.startswith("GEOMETRY"):
                    if is_empty and act_type == "BLOB":
                        continue
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected GEOMETRY, got {act_type}")
                if exp_type != "GEOMETRY" and n_exp != n_act:
                    _raise_contract_error(f"{rule_tag} CRS/Geometry mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
            elif exp_type.startswith(("BIGINT[", "VARCHAR[")):
                if not act_type.startswith(exp_type[:7]):
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
            elif exp_type.startswith(("MAP", "STRUCT")):
                pfx = "MAP" if exp_type.startswith("MAP") else "STRUCT"
                if not act_type.startswith(pfx) or (exp_type != pfx and n_exp != n_act):
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
            elif n_exp != n_act:
                _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
        if is_wide_res12:
            validate_dynamic_wide_res12_columns(actual_cols, expected_contract, fname, rule_tag, _raise_contract_error)
        if require_misc and ("misc" not in actual_cols or not actual_cols["misc"].startswith("STRUCT")):
            _raise_contract_error(f"{rule_tag} Contract Violation: 'misc' missing in {fname}")
        if not any(str(t).upper().startswith("GEOMETRY") for t in expected_contract.values()):
            bad_wkb = sorted(c for c in actual_cols if c.lower() in ("geometry", "geom") or c.lower().startswith("wkb"))
            if bad_wkb:
                _raise_contract_error(
                    f"[GLOBAL-ARC-36] Scalar WKB Violation in {fname}: forbidden geometry/WKB column(s) {bad_wkb} on scalar contract."
                )
        if not is_empty:
            _verify_z_order_sorting(conn, str_path, fname, z_key=z_key, is_magnet_features=is_magnet_features)
        return True
    except duckdb.Error as e:
        logger.error(f"[GLOBAL-ARC-27] Failed to introspect {file_path.name}: {e}")
        raise duckdb.Error(f"[GLOBAL-ARC-27] Failed to introspect {file_path.name}: {e}") from e
