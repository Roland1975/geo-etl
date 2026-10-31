# core/utils/stats/stats_sql_resolvers.py
# VERSION ID: 01

from typing import Collection, Optional


def resolve_theme_dim_sql(
    dim_name: str,
    struct_keys: Collection[str],
    div_alias: str = "div",
    root_cols: Optional[Collection[str]] = None,
) -> str:
    """[TOOL-STATS-01] & [GLOBAL-ARC-15] Resolves thematic dimension SQL expression[cite: 1]."""
    c = dim_name.strip()
    if c == "has_name":
        name_cols = [
            f'NULLIF(TRIM(CAST(misc."{k}" AS VARCHAR)), \'\')'
            for k in ("name", "name_fr", "name_nl")
            if k in struct_keys
        ]
        has_root = bool(root_cols and "has_name" in root_cols)
        if has_root and name_cols:
            return (
                f"CASE WHEN COALESCE(src.has_name, FALSE) OR COALESCE({', '.join(name_cols)}) IS NOT NULL "
                f"THEN 'true' ELSE 'false' END"
            )
        if has_root:
            return "CASE WHEN COALESCE(src.has_name, FALSE) THEN 'true' ELSE 'false' END"
        return (
            f"CASE WHEN COALESCE({', '.join(name_cols)}) IS NOT NULL THEN 'true' ELSE 'false' END"
            if name_cols
            else "'false'"
        )
    if c == "division":
        return f"COALESCE({div_alias}.division, '<NULL>')"
    f = c.split(".", 1)[1].strip('"') if c.startswith("misc.") else ""
    return (
        ("'<NULL>'" if (struct_keys and f not in struct_keys) else f'COALESCE(CAST(misc."{f}" AS VARCHAR), \'<NULL>\')')
        if f
        else f"COALESCE(CAST({c} AS VARCHAR), '<NULL>')"
    )


def resolve_context_res10_dim_sql(dim_name: str) -> str:
    c = dim_name.strip()
    topo_pfx = (
        "is_face_to_",
        "is_facing_road_with_",
        "has_pass_",
        "has_orphan_",
        "is_isolated_",
        "has_fused_",
    )
    st = (
        "building_type."
        if c.startswith("has_bld_")
        else (
            "topology_type."
            if c.startswith(topo_pfx)
            else ("transportation_type." if c.startswith(("has_road_", "has_route_", "has_stop_")) else "")
        )
    )
    if "." in c or c == "is_eligible_for_res11" or st:
        return f"COALESCE(CAST({st}{c} AS VARCHAR), 'false')"
    return f"COALESCE(CAST(map_extract(accessibility_flags, '{c}')[1] AS VARCHAR), 'false')"