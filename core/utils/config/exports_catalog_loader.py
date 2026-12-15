# core/utils/config/exports_catalog_loader.py

import csv
import logging
from pathlib import Path
import re
from typing import Any, Dict, FrozenSet, List, Tuple

logger = logging.getLogger(__name__)

COMMERCIAL_TERRITORIES_CSV = "config/csv/commercial_territories_cfg.csv"
COMMERCIAL_PORTAL_ROUTING_CSV = "config/csv/commercial_portal_routing_cfg.csv"
COMMERCIAL_COLUMNS_CSV = "config/csv/commercial_columns_cfg.csv"

VALID_COMMERCIAL_BLOCKS: FrozenSet[str] = frozenset({"B1_SPINE", "B2_LOCAL", "B3_MAGNETS", "B4_N1_N2_N3", "B5_GTFS_PEAK_TT"})
VALID_COMMERCIAL_DTYPES: FrozenSet[str] = frozenset({"BIGINT", "INTEGER", "FLOAT", "DOUBLE", "BOOLEAN", "VARCHAR"})
VALID_COMMERCIAL_LICENSES: FrozenSet[str] = frozenset({"CDLA_2_0", "ODBL_1_0", "GTFS"})
VALID_COMMERCIAL_PORTALS: FrozenSet[str] = frozenset({"snowflake", "datarade", "databricks", "carto"})
ACTIVE_COMMERCIAL_PORTALS: FrozenSet[str] = frozenset({"datarade"})
VALID_EXPOSURE_MODES: FrozenSet[str] = frozenset({"PUBLIC_LISTING", "PRIVATE_OFFER", "FREE_SAMPLE", "BYOC_TEMPLATE"})
VALID_COMMERCIAL_TIERS: FrozenSet[str] = frozenset({"DISCOVERY", "PRO", "ENTERPRISE"})
VALID_COMMERCIAL_VERTICALS: FrozenSet[str] = frozenset({"V1_PROPTECH_RESIDENTIAL", "V2_RETAIL_FRANCHISE", "V3_MOBILITY_GTFS", "V4_INSURANCE_CLIMATE_ENV", "V5_INDUSTRY_LOGISTICS", "V6_CROSSBORDER_BENELUX"})
VALID_TERRITORY_CATEGORIES: FrozenSet[str] = frozenset({"CORRIDOR", "NATIONAL", "CROSSBORDER_BASIN", "FREE_SAMPLE"})
VALID_COVERAGE_COMPLETENESS: FrozenSet[str] = frozenset({"FULL_NATIONAL", "BORDER_CORRIDOR", "FREE_SAMPLE"})
VALID_TERRITORY_ISO2: FrozenSet[str] = frozenset({"*", "BE", "LU"})
VALID_CARTO_CATEGORIES: FrozenSet[str] = frozenset({"Housing", "Derived", "Human Mobility"})
VALID_QA_POLICIES: FrozenSet[str] = frozenset({"res12_standard", "res12_clean_analytics", "rollup_bi_res9_res8", "companion_ref"})
VALID_SOURCE_TABLES: FrozenSet[str] = frozenset({"super_magnet_index", "ov_division_lookup", "ov_origin_res12_to_res11_map", "res12_tt_matrix", "wide_feature_count_res12", "wide_feature_bool_res12", "magnet_pyramid_scores_res12", "elected_nms_poles_res11", "DERIVED_SPINE"})

FORBIDDEN_INTERNAL_COL_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:ov_|lineage_|anchor_res|street_norm_|l[1-5]_id$)", re.IGNORECASE),
    re.compile(r"(?:_3812|_3035)$", re.IGNORECASE),
    re.compile(r"^(?:magnet_id|segment_id|div_hash_id|house_numbers|geometry|batch_id|build_id|git_commit|opt_a_priority|h3_res6_v3|overture_v3)$", re.IGNORECASE),
    re.compile(r"sncb_rail", re.IGNORECASE),
)
CARTO_TITLE_RE = re.compile(r"^[A-Za-z0-9 &/+-]+ - [A-Za-z0-9 &/+-]+ \(H3 Resolution (?:8|9|12)\)$")
ANNUAL_EUR_PRICE_RE = re.compile(r"\bEUR\s+(\d+)\s*/\s*yr\b")
_DATARADE_ANNUAL_PRICE_RE = re.compile(r"^Starts at EUR (\d+) / yr$")
_DATARADE_FREE_PRICE_RE = re.compile(r"^EUR 0 / yr$")
_FORBIDDEN_PURCHASE_PRICE_RE = re.compile(r"/\s*purchase\b", re.IGNORECASE)
DATABRICKS_FORBIDDEN_RAW_SKUS: FrozenSet[str] = frozenset({"B1_SPINE", "B2_LOCAL", "pack_spine_res12", "pack_local_res12"})
DATABRICKS_TITLE_PREFIXES: Tuple[str, ...] = ("Belgium", "Luxembourg", "Benelux")
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_BANNED_DTYPE_EXPR_RE = re.compile(r"\b(?:UINT\d*|UTINYINT|USMALLINT|UINTEGER|UBIGINT|INT8|INT16|TINYINT|SMALLINT|GEOMETRY)\b|VARCHAR\[\]", re.IGNORECASE)
_DATARADE_REQUIRED_FORMATS: FrozenSet[str] = frozenset({"parquet_res12", "geoparquet_res9", "gpkg_res9", "csv_res9"})
_DATARADE_REQUIRED_ATTRS: FrozenSet[str] = frozenset({"lat", "lon", "country_iso2", "street_name"})


def load_commercial_territories_cfg(root_dir: Path = Path(".")) -> Dict[str, Dict[str, Any]]:
    """[REG-EXP-01] [GLOBAL-ARC-25] Strictly loads and validates config/csv/commercial_territories_cfg.csv."""
    csv_path = Path(root_dir) / COMMERCIAL_TERRITORIES_CSV
    if not csv_path.is_file():
        logger.error("[REG-EXP-01] [GLOBAL-ARC-25] Missing territories CSV: %s", csv_path.as_posix())
        raise FileNotFoundError(f"[REG-EXP-01] [GLOBAL-ARC-25] Missing CSV file: {csv_path.as_posix()}")
    raw_text = csv_path.read_text(encoding="utf-8")
    if _BANNED_CRS_RE.search(raw_text):
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-10] Banned legacy CRS detected in {COMMERCIAL_TERRITORIES_CSV} (use OGC:CRS84).")
    reader = csv.DictReader([ln for ln in raw_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")])
    required = ("territory_slug", "display_name", "category", "coverage_completeness", "country_iso2", "filter_predicate_sql", "include_unknown_admin", "max_sample_cells", "bounds_caveat_note", "enabled", "contract_ref", "code_entrypoint")
    if not reader.fieldnames or not set(required).issubset(set(reader.fieldnames)):
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Missing required headers in {COMMERCIAL_TERRITORIES_CSV}.")
    rows_by_slug: Dict[str, Dict[str, Any]] = {}
    for raw_row in reader:
        slug, display_name, category = raw_row["territory_slug"].strip(), raw_row["display_name"].strip(), raw_row["category"].strip()
        completeness, country_iso2, predicate_sql = raw_row["coverage_completeness"].strip(), raw_row["country_iso2"].strip(), raw_row["filter_predicate_sql"].strip()
        inc_unk_raw, max_cells_raw, caveat = raw_row["include_unknown_admin"].strip().lower(), raw_row["max_sample_cells"].strip(), raw_row["bounds_caveat_note"].strip()
        enabled_raw, contract_ref, code_ep = raw_row["enabled"].strip().lower(), raw_row["contract_ref"].strip(), raw_row["code_entrypoint"].strip()
        if not slug or slug in rows_by_slug:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Empty or duplicate territory_slug '{slug}' in {COMMERCIAL_TERRITORIES_CSV}.")
        if category not in VALID_TERRITORY_CATEGORIES or completeness not in VALID_COVERAGE_COMPLETENESS:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Invalid category/completeness ({category}/{completeness}) for '{slug}'.")
        if country_iso2 not in VALID_TERRITORY_ISO2:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Forbidden country_iso2 '{country_iso2}' for '{slug}' (allowed: {sorted(VALID_TERRITORY_ISO2)}).")
        if (category == "NATIONAL" or completeness == "FULL_NATIONAL") and (country_iso2 not in ("BE", "LU") or slug.startswith(("nl_", "de_"))):
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Forbidden non-BE/LU national pack '{slug}' (country_iso2='{country_iso2}').")
        if inc_unk_raw not in ("true", "false") or enabled_raw not in ("true", "false") or not max_cells_raw.isdigit():
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Invalid boolean/integer field for territory '{slug}'.")
        if not display_name or not predicate_sql or not caveat or not contract_ref or not code_ep:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Empty mandatory metadata field for territory '{slug}'.")
        rows_by_slug[slug] = {
            "territory_slug": slug, "display_name": display_name, "category": category, "coverage_completeness": completeness,
            "country_iso2": country_iso2, "filter_predicate_sql": predicate_sql, "include_unknown_admin": inc_unk_raw == "true",
            "max_sample_cells": int(max_cells_raw), "bounds_caveat_note": caveat, "enabled": enabled_raw == "true",
            "contract_ref": contract_ref, "code_entrypoint": code_ep,
        }
    return rows_by_slug


def load_commercial_portal_routing_cfg(root_dir: Path = Path(".")) -> Dict[str, Dict[str, Any]]:
    """[REG-EXP-01] [GLOBAL-ARC-25] Strictly loads and validates config/csv/commercial_portal_routing_cfg.csv."""
    csv_path = Path(root_dir) / COMMERCIAL_PORTAL_ROUTING_CSV
    if not csv_path.is_file():
        logger.error("[REG-EXP-01] [GLOBAL-ARC-25] Missing portal routing CSV: %s", csv_path.as_posix())
        raise FileNotFoundError(f"[REG-EXP-01] [GLOBAL-ARC-25] Missing CSV file: {csv_path.as_posix()}")
    raw_text = csv_path.read_text(encoding="utf-8")
    if _BANNED_CRS_RE.search(raw_text):
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-10] Banned legacy CRS detected in {COMMERCIAL_PORTAL_ROUTING_CSV} (use OGC:CRS84).")
    reader = csv.DictReader([ln for ln in raw_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")])
    required = ("route_id", "territory_slug", "sku_id", "target_portal", "exposure_mode", "portal_category", "portal_subcategories_pipe", "portal_use_cases_pipe", "portal_attributes_pipe", "portal_title_template", "portal_pricing_hint", "allow_mcd_eu", "required_formats_pipe", "eula_template", "sample_territory_slug", "enabled", "contract_ref", "code_entrypoint")
    if not reader.fieldnames or not set(required).issubset(set(reader.fieldnames)):
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Missing required headers in {COMMERCIAL_PORTAL_ROUTING_CSV}.")
    rows_by_id: Dict[str, Dict[str, Any]] = {}
    for raw_row in reader:
        route_id, territory_slug, sku_id = raw_row["route_id"].strip(), raw_row["territory_slug"].strip(), raw_row["sku_id"].strip()
        target_portal, exposure_mode, portal_category = raw_row["target_portal"].strip().lower(), raw_row["exposure_mode"].strip(), raw_row["portal_category"].strip()
        subcats = [t.strip() for t in raw_row["portal_subcategories_pipe"].strip().split("|") if t.strip()]
        use_cases = [t.strip() for t in raw_row["portal_use_cases_pipe"].strip().split("|") if t.strip()]
        attrs = [t.strip() for t in raw_row["portal_attributes_pipe"].strip().split("|") if t.strip()]
        title_tpl, pricing_hint, allow_mcd_raw = raw_row["portal_title_template"].strip(), raw_row["portal_pricing_hint"].strip(), raw_row["allow_mcd_eu"].strip().lower()
        req_formats = [t.strip() for t in raw_row["required_formats_pipe"].strip().split("|") if t.strip()]
        eula_tpl, sample_slug, enabled_raw = raw_row["eula_template"].strip(), raw_row["sample_territory_slug"].strip(), raw_row["enabled"].strip().lower()
        contract_ref, code_ep = raw_row["contract_ref"].strip(), raw_row["code_entrypoint"].strip()
        if not route_id or route_id in rows_by_id:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Empty or duplicate route_id '{route_id}' in {COMMERCIAL_PORTAL_ROUTING_CSV}.")
        if target_portal not in VALID_COMMERCIAL_PORTALS or exposure_mode not in VALID_EXPOSURE_MODES:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Invalid portal/mode ({target_portal}/{exposure_mode}) for route '{route_id}'.")
        if allow_mcd_raw not in ("true", "false") or enabled_raw not in ("true", "false"):
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Invalid boolean allow_mcd_eu/enabled for route '{route_id}'.")
        if not all((territory_slug, sku_id, portal_category, subcats, use_cases, attrs, title_tpl, pricing_hint, req_formats, eula_tpl, sample_slug, contract_ref, code_ep)):
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Empty mandatory field for route '{route_id}'.")
        rows_by_id[route_id] = {
            "route_id": route_id, "territory_slug": territory_slug, "sku_id": sku_id, "target_portal": target_portal,
            "exposure_mode": exposure_mode, "portal_category": portal_category, "portal_subcategories": subcats,
            "portal_use_cases": use_cases, "portal_attributes": attrs, "portal_title_template": title_tpl,
            "portal_pricing_hint": pricing_hint, "allow_mcd_eu": allow_mcd_raw == "true", "required_formats": req_formats,
            "eula_template": eula_tpl, "sample_territory_slug": sample_slug, "enabled": enabled_raw == "true",
            "contract_ref": contract_ref, "code_entrypoint": code_ep,
        }
    return rows_by_id


def load_commercial_columns_cfg(root_dir: Path = Path(".")) -> Dict[str, Dict[str, Any]]:
    """[REG-EXP-01] [GLOBAL-ARC-25] Strictly loads and validates config/csv/commercial_columns_cfg.csv."""
    csv_path = Path(root_dir) / COMMERCIAL_COLUMNS_CSV
    if not csv_path.is_file():
        logger.error("[REG-EXP-01] [GLOBAL-ARC-25] Missing columns CSV: %s", csv_path.as_posix())
        raise FileNotFoundError(f"[REG-EXP-01] [GLOBAL-ARC-25] Missing CSV file: {csv_path.as_posix()}")
    raw_text = csv_path.read_text(encoding="utf-8")
    if _BANNED_CRS_RE.search(raw_text):
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-10] Banned legacy CRS detected in {COMMERCIAL_COLUMNS_CSV} (use OGC:CRS84).")
    reader = csv.DictReader([ln for ln in raw_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")])
    required = ("col_name", "block_id", "pack_sku", "tier_min", "verticals_pipe", "source_table", "source_col_or_expr", "public_dtype", "rollup_agg_rule", "license_tag", "qa_policy", "unit", "description", "enabled", "contract_ref", "code_entrypoint")
    if not reader.fieldnames or not set(required).issubset(set(reader.fieldnames)):
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Missing required headers in {COMMERCIAL_COLUMNS_CSV}.")
    rows_by_col: Dict[str, Dict[str, Any]] = {}
    for raw_row in reader:
        col_name, block_id, pack_sku = raw_row["col_name"].strip(), raw_row["block_id"].strip(), raw_row["pack_sku"].strip()
        tier_min, verts_raw, source_table = raw_row["tier_min"].strip(), raw_row["verticals_pipe"].strip(), raw_row["source_table"].strip()
        source_expr, public_dtype, rollup_rule = raw_row["source_col_or_expr"].strip(), raw_row["public_dtype"].strip().upper(), raw_row["rollup_agg_rule"].strip()
        license_tag, qa_policy, enabled_raw = raw_row["license_tag"].strip(), raw_row["qa_policy"].strip(), raw_row["enabled"].strip().lower()
        unit, description = raw_row["unit"].strip(), raw_row["description"].strip()
        contract_ref, code_ep = raw_row["contract_ref"].strip(), raw_row["code_entrypoint"].strip()
        if not col_name or col_name in rows_by_col:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Empty or duplicate col_name '{col_name}' in {COMMERCIAL_COLUMNS_CSV}.")
        if any(pat.search(col_name) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Forbidden internal column name exposed: '{col_name}'.")
        if block_id not in VALID_COMMERCIAL_BLOCKS or tier_min not in VALID_COMMERCIAL_TIERS:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Invalid block_id/tier_min ({block_id}/{tier_min}) for '{col_name}'.")
        verts: List[str] = [] if verts_raw == "NONE" else [v.strip() for v in verts_raw.split("|") if v.strip()]
        if (not verts and verts_raw != "NONE") or set(verts) - VALID_COMMERCIAL_VERTICALS:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Invalid verticals_pipe '{verts_raw}' for '{col_name}'.")
        if source_table not in VALID_SOURCE_TABLES:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Invalid source_table '{source_table}' for '{col_name}'.")
        if public_dtype not in VALID_COMMERCIAL_DTYPES or _BANNED_DTYPE_EXPR_RE.search(source_expr):
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Forbidden dtype/cast '{public_dtype}' / '{source_expr}' for '{col_name}'.")
        if license_tag not in VALID_COMMERCIAL_LICENSES or qa_policy not in VALID_QA_POLICIES or enabled_raw not in ("true", "false"):
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Invalid license/qa_policy/enabled for '{col_name}'.")
        if not all((pack_sku, source_expr, rollup_rule, unit, description, contract_ref, code_ep)):
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-25] Empty mandatory metadata field for '{col_name}'.")
        rows_by_col[col_name] = {
            "col_name": col_name, "block_id": block_id, "pack_sku": pack_sku, "tier_min": tier_min, "verticals": verts,
            "source_table": source_table, "source_col_or_expr": source_expr, "public_dtype": public_dtype,
            "rollup_agg_rule": rollup_rule, "license_tag": license_tag, "qa_policy": qa_policy,
            "unit": unit, "description": description,
            "enabled": enabled_raw == "true", "contract_ref": contract_ref, "code_entrypoint": code_ep,
        }
    return rows_by_col


def validate_commercial_exports_catalog(root_dir: Path = Path(".")) -> Dict[str, Any]:
    """[REG-EXP-01] [GLOBAL-ARC-30] Validates all cross-CSV foreign keys, 4-portal routing rules, and 5-block coverage."""
    territories = load_commercial_territories_cfg(root_dir)
    routes = load_commercial_portal_routing_cfg(root_dir)
    columns = load_commercial_columns_cfg(root_dir)
    active_territories = {k: v for k, v in territories.items() if v["enabled"]}
    if len(active_territories) != 10:
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Expected exactly 10 enabled canonical territories, found {len(active_territories)}.")
    active_routes = [r for r in routes.values() if r["enabled"]]
    if not active_routes:
        raise ValueError("[REG-EXP-01] [GLOBAL-ARC-30] commercial_portal_routing_cfg.csv has 0 enabled routes.")
    datarade_public_territories: List[str] = []
    datarade_private_verticals: List[str] = []
    datarade_free_samples: List[str] = []
    portals_seen: set[str] = set()
    pricing_by_pair: Dict[Tuple[str, str], Dict[str, List[Tuple[str, str, int]]]] = {}
    for r in active_routes:
        rid, portal, t_slug, s_slug, sku = r["route_id"], r["target_portal"], r["territory_slug"], r["sample_territory_slug"], r["sku_id"]
        pricing_hint = r["portal_pricing_hint"]
        portals_seen.add(portal)
        if t_slug not in territories or s_slug not in territories or territories[s_slug]["category"] != "FREE_SAMPLE":
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Invalid territory/sample FK on route '{rid}' ({t_slug}/{s_slug}).")
        if _FORBIDDEN_PURCHASE_PRICE_RE.search(pricing_hint):
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Forbidden '/ purchase' pricing on route '{rid}': {pricing_hint!r}.")
        price_match = ANNUAL_EUR_PRICE_RE.search(pricing_hint)
        if price_match is None:
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Route '{rid}' missing annual 'EUR <int> / yr' pricing: {pricing_hint!r}.")
        price_eur = int(price_match.group(1))
        if (r["exposure_mode"] == "FREE_SAMPLE" and price_eur != 0) or (r["exposure_mode"] != "FREE_SAMPLE" and price_eur <= 0):
            raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Invalid EUR / yr price ({price_eur}) for route '{rid}' (mode={r['exposure_mode']}).")
        tier_bucket = "vertical_block" if (sku in VALID_COMMERCIAL_VERTICALS or sku in VALID_COMMERCIAL_BLOCKS) else ("pro_full" if sku == "PRO_FULL" else ("enterprise" if sku == "ENTERPRISE" else ""))
        if tier_bucket:
            pricing_by_pair.setdefault((portal, t_slug), {"vertical_block": [], "pro_full": [], "enterprise": []})[tier_bucket].append((rid, sku, price_eur))
        if portal == "snowflake":
            if r["allow_mcd_eu"] or r["required_formats"] != ["parquet_res12"] or r["eula_template"] != "CUSTOM_EULA_SNOWFLAKE.md":
                raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Snowflake route '{rid}' violates EU MCD=false / parquet_res12 / EULA invariant.")
        elif portal == "datarade":
            if set(r["required_formats"]) != _DATARADE_REQUIRED_FORMATS or not _DATARADE_REQUIRED_ATTRS.issubset(set(r["portal_attributes"])) or r["eula_template"] != "DIRECT_B2B_EULA_TEMPLATE.md":
                raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Datarade route '{rid}' violates dual-format / attributes / EULA invariant.")
            if r["exposure_mode"] == "FREE_SAMPLE":
                if sku != "FREE_SAMPLE" or territories[t_slug]["category"] != "FREE_SAMPLE" or not _DATARADE_FREE_PRICE_RE.match(pricing_hint) or price_eur != 0:
                    raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Datarade FREE_SAMPLE route '{rid}' must use FREE_SAMPLE SKU/territory and 'EUR 0 / yr'.")
                datarade_free_samples.append(t_slug)
            elif r["exposure_mode"] in ("PUBLIC_LISTING", "PRIVATE_OFFER"):
                if not _DATARADE_ANNUAL_PRICE_RE.match(pricing_hint) or price_eur <= 0:
                    raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Datarade paid route '{rid}' must use 'Starts at EUR <int> / yr' (>0): {pricing_hint!r}.")
                if r["exposure_mode"] == "PUBLIC_LISTING":
                    if sku != "PRO_FULL":
                        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Datarade PUBLIC_LISTING route '{rid}' must use PRO_FULL SKU (got '{sku}').")
                    datarade_public_territories.append(t_slug)
                else:
                    if sku not in VALID_COMMERCIAL_VERTICALS:
                        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Datarade PRIVATE_OFFER route '{rid}' must use V1..V6 vertical SKU (got '{sku}').")
                    datarade_private_verticals.append(sku)
            else:
                raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Unsupported Datarade exposure_mode '{r['exposure_mode']}' on route '{rid}'.")
        elif portal == "databricks":
            if sku in DATABRICKS_FORBIDDEN_RAW_SKUS or r["required_formats"] != ["delta_res12"] or r["eula_template"] != "CUSTOM_EULA_DATABRICKS.md" or not any(r["portal_title_template"].startswith(pfx) for pfx in DATABRICKS_TITLE_PREFIXES):
                raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Databricks route '{rid}' violates derived-only SKU / delta_res12 / country-prefix / EULA invariant.")
        elif portal == "carto":
            if r["portal_category"] not in VALID_CARTO_CATEGORIES or not CARTO_TITLE_RE.match(r["portal_title_template"]) or not {"geoparquet_res9", "geoparquet_res8"}.issubset(set(r["required_formats"])) or r["eula_template"] != "EULA_CARTO_SPATIAL.md":
                raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] CARTO route '{rid}' violates category / title regex / GeoParquet / EULA invariant.")
    for (p_name, t_name), buckets in pricing_by_pair.items():
        for lo_key, hi_key in (("vertical_block", "pro_full"), ("pro_full", "enterprise"), ("vertical_block", "enterprise")):
            for lo_rid, lo_sku, lo_p in buckets[lo_key]:
                for hi_rid, hi_sku, hi_p in buckets[hi_key]:
                    if lo_p >= hi_p:
                        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Pricing hierarchy violation on ({p_name}, {t_name}): {lo_rid} ({lo_sku}=EUR {lo_p}) >= {hi_rid} ({hi_sku}=EUR {hi_p}).")
    if portals_seen != ACTIVE_COMMERCIAL_PORTALS:
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Expected active mono-portal {sorted(ACTIVE_COMMERCIAL_PORTALS)}, got {sorted(portals_seen)}.")
    if len(datarade_public_territories) != 3 or set(datarade_public_territories) != {"benelux_fr_de_corridor", "be_national", "lu_crossborder_basin"}:
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Datarade must expose exactly 3 PUBLIC_LISTING cap listings (got {datarade_public_territories}).")
    if len(datarade_private_verticals) != 8 or set(datarade_private_verticals) != VALID_COMMERCIAL_VERTICALS:
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Datarade PRIVATE_OFFER must expose 8 routes covering V1..V6 (got {len(datarade_private_verticals)}).")
    if len(datarade_free_samples) != 2 or set(datarade_free_samples) != {"sample_brussels_uccle", "sample_arlon_lux_border"}:
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Datarade FREE_SAMPLE must expose exactly 2 samples (got {datarade_free_samples}).")
    if len(active_routes) != 13:
        raise ValueError(f"[REG-EXP-01] [GLOBAL-ARC-30] Expected exactly 13 active Datarade routes, found {len(active_routes)}.")
    active_cols = [c for c in columns.values() if c["enabled"]]
    if {c["block_id"] for c in active_cols} != VALID_COMMERCIAL_BLOCKS or {c["tier_min"] for c in active_cols} != VALID_COMMERCIAL_TIERS or {v for c in active_cols for v in c["verticals"]} != VALID_COMMERCIAL_VERTICALS:
        raise ValueError("[REG-EXP-01] [GLOBAL-ARC-30] Incomplete columns catalog coverage across 5 blocks, 3 tiers, and 6 verticals.")
    return {
        "territories": territories, "routes": routes, "columns": columns,
        "territories_count": len(active_territories), "routes_count": len(active_routes),
        "columns_count": len(active_cols), "active_portals": sorted(portals_seen),
        "datarade_public_count": len(datarade_public_territories),
        "datarade_private_count": len(datarade_private_verticals),
        "datarade_free_samples_count": len(datarade_free_samples),
    }


__all__ = [
    "ACTIVE_COMMERCIAL_PORTALS", "ANNUAL_EUR_PRICE_RE", "CARTO_TITLE_RE", "COMMERCIAL_COLUMNS_CSV", "COMMERCIAL_PORTAL_ROUTING_CSV", "COMMERCIAL_TERRITORIES_CSV",
    "DATABRICKS_FORBIDDEN_RAW_SKUS", "DATABRICKS_TITLE_PREFIXES", "FORBIDDEN_INTERNAL_COL_PATTERNS",
    "VALID_CARTO_CATEGORIES", "VALID_COMMERCIAL_BLOCKS", "VALID_COMMERCIAL_DTYPES", "VALID_COMMERCIAL_LICENSES",
    "VALID_COMMERCIAL_PORTALS", "VALID_COMMERCIAL_TIERS", "VALID_COMMERCIAL_VERTICALS",
    "VALID_COVERAGE_COMPLETENESS", "VALID_EXPOSURE_MODES", "VALID_QA_POLICIES", "VALID_SOURCE_TABLES",
    "VALID_TERRITORY_CATEGORIES", "VALID_TERRITORY_ISO2",
    "load_commercial_columns_cfg", "load_commercial_portal_routing_cfg",
    "load_commercial_territories_cfg", "validate_commercial_exports_catalog",
]
