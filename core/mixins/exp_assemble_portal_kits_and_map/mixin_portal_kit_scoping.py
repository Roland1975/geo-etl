# core/mixins/exp_assemble_portal_kits_and_map/mixin_portal_kit_scoping.py

import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import pyarrow.parquet as pq

from core.mixins.exp_assemble_portal_kits_and_map.mixin_datarade_flat_catalog import DATARADE_PACK_THEME_MAP
from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS

PORTAL_ORDER: Tuple[str, ...] = ("snowflake", "datarade", "databricks", "carto")
PORTAL_SQL_FILES: Dict[str, Tuple[str, ...]] = {
    "snowflake": ("snowflake_ddl_and_views.sql", "snowflake_usage_examples.sql"),
    "datarade": (),
    "databricks": ("databricks_views_v1_v6.sql",),
    "carto": ("carto_workflows_join.sql",),
}
PORTAL_NOTEBOOK_KEYS: Dict[str, Tuple[str, ...]] = {
    "snowflake": ("quickstart_snowflake",), "datarade": (),
    "databricks": ("quickstart_databricks",), "carto": (),
}
SKU_CANONICAL_PACKS_MAP: Dict[str, Tuple[str, ...]] = {
    "FREE_SAMPLE": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_bool", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_bool", "pack_gtfs_tt_res12_mob"),
    "PRO_FULL": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_bool", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_bool", "pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full"),
    "ENTERPRISE": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_bool", "pack_magnets_res12_pro", "pack_magnets_res12_ent", "pack_poles_hierarchy_res12", "poles_hierarchy_ref", "pack_gtfs_tt_res12_bool", "pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full"),
    "B4_N1_N2_N3": ("pack_spine_res12", "pack_poles_hierarchy_res12", "poles_hierarchy_ref"),
    "B5_GTFS_PEAK_TT": ("pack_spine_res12", "pack_gtfs_tt_res12_bool", "pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full"),
    "V1_PROPTECH_RESIDENTIAL": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_bool", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_bool", "pack_gtfs_tt_res12_mob", "pack_gtfs_tt_res12_full"),
    "V2_RETAIL_FRANCHISE": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_bool", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "poles_hierarchy_ref"),
    "V3_MOBILITY_GTFS": ("pack_spine_res12", "pack_local_res12", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_bool", "pack_gtfs_tt_res12_mob"),
    "V4_INSURANCE_CLIMATE_ENV": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_bool", "pack_magnets_res12_pro"),
    "V5_INDUSTRY_LOGISTICS": ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_bool", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_mob"),
    "V6_CROSSBORDER_BENELUX": ("pack_spine_res12", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_bool", "pack_gtfs_tt_res12_mob"),
}
_PACK_SKU_TO_CANONICAL: Dict[str, Tuple[str, ...]] = {
    "pack_magnets_res12": ("pack_magnets_res12_pro", "pack_magnets_res12_ent"),
    "pack_magnets_res12:bool": ("pack_magnets_res12_bool",),
    "pack_magnets_res12:pro": ("pack_magnets_res12_pro",),
    "pack_magnets_res12:ent": ("pack_magnets_res12_ent",),
    "pack_poles_hierarchy_res12:bool": ("pack_poles_hierarchy_res12",),
    "pack_poles_hierarchy_res12:ent": ("pack_poles_hierarchy_res12",),
    "pack_gtfs_tt_res12:bool": ("pack_gtfs_tt_res12_bool",),
    "pack_gtfs_tt_res12:mob": ("pack_gtfs_tt_res12_mob",),
    "pack_gtfs_tt_res12:full": ("pack_gtfs_tt_res12_full",),
}
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_ROLLUP_RES9_DICT_COLS: Tuple[Tuple[str, str, str, str, str, str, str], ...] = (
    ("h3_res9", "BIGINT", "GROUP_KEY", "CDLA_2_0", "rollup_bi_res9_res8", "id", "Signed 64-bit H3 Resolution 9 parent hexagon index (~175 m edge)"),
    ("h3_res9_hex", "VARCHAR", "GROUP_KEY", "CDLA_2_0", "rollup_bi_res9_res8", "hex", "Lowercase hexadecimal H3 Resolution 9 parent hexagon identifier"),
    ("lat", "FLOAT", "CELL_CENTROID", "CDLA_2_0", "rollup_bi_res9_res8", "deg", "H3 Resolution 9 hexagon centroid latitude in OGC:CRS84 decimal degrees"),
    ("lon", "FLOAT", "CELL_CENTROID", "CDLA_2_0", "rollup_bi_res9_res8", "deg", "H3 Resolution 9 hexagon centroid longitude in OGC:CRS84 decimal degrees"),
    ("country_iso2_dominant", "VARCHAR", "MODE", "CDLA_2_0", "rollup_bi_res9_res8", "iso2", "Dominant ISO-3166 alpha-2 country code across active Res 12 cells (tiebreak ASC)"),
    ("is_border_hex", "BOOLEAN", "ROLLUP_DERIVED", "CDLA_2_0", "rollup_bi_res9_res8", "bool", "True when the H3 Resolution 9 hexagon spans two or more countries in the corridor"),
    ("active_cells_res12_cnt", "INTEGER", "COUNT", "CDLA_2_0", "rollup_bi_res9_res8", "count", "Count of QA-valid active H3 Resolution 12 cells (OK or ENCLAVE_BARRIER) in hexagon"),
    ("excluded_orphan_cells_cnt", "INTEGER", "COUNT", "CDLA_2_0", "rollup_bi_res9_res8", "count", "Count of routing-orphan or missing-admin H3 Resolution 12 cells excluded from rollup"),
    ("enclave_barrier_cells_cnt", "INTEGER", "COUNT", "ODBL_1_0", "rollup_bi_res9_res8", "count", "Count of H3 Resolution 12 cells flagged ENCLAVE_BARRIER inside the hexagon"),
    ("cell_coverage_ratio", "FLOAT", "ROLLUP_DERIVED", "CDLA_2_0", "rollup_bi_res9_res8", "ratio [0-1]", "Share of corridor Res 12 cells in the hexagon retained as QA-valid active cells"),
    ("is_partial_border_hex", "BOOLEAN", "ROLLUP_DERIVED", "CDLA_2_0", "rollup_bi_res9_res8", "bool", "True when hexagon coverage is partial on a territory or national border"),
    ("n_buildings_sum", "INTEGER", "SUM", "CDLA_2_0", "rollup_bi_res9_res8", "count", "Total building footprints summed over QA-valid H3 Resolution 12 cells"),
    ("n_addresses_sum", "INTEGER", "SUM", "CDLA_2_0", "rollup_bi_res9_res8", "count", "Total civic addresses summed over QA-valid H3 Resolution 12 cells"),
    ("n_bosa_units_sum", "INTEGER", "SUM", "CDLA_2_0", "rollup_bi_res9_res8", "count", "Total estimated housing and building units summed over QA-valid Res 12 cells"),
    ("local_poi_cnt_sum", "INTEGER", "SUM", "CDLA_2_0", "rollup_bi_res9_res8", "count", "Total local commercial and civic POIs summed over QA-valid Res 12 cells"),
    ("local_transit_stop_cnt_sum", "INTEGER", "SUM", "GTFS", "rollup_bi_res9_res8", "count", "Total public transit stops summed over QA-valid Res 12 cells"),
    ("data_confidence_score_avg", "FLOAT", "AVG", "CDLA_2_0", "rollup_bi_res9_res8", "score [0-1]", "Mean composite data confidence score across QA-valid Res 12 cells"),
    ("built_coverage_2d_avg", "FLOAT", "AVG", "CDLA_2_0", "rollup_bi_res9_res8", "ratio [0-1]", "Mean 2D ground building footprint coverage ratio across QA-valid Res 12 cells"),
    ("floor_area_ratio_3d_avg", "FLOAT", "AVG", "CDLA_2_0", "rollup_bi_res9_res8", "ratio", "Mean 3D floor-area ratio (building volume density) across QA-valid Res 12 cells"),
    ("calm_street_ratio_avg", "FLOAT", "AVG", "CDLA_2_0", "rollup_bi_res9_res8", "ratio [0-1]", "Mean share of calm low-speed street segments across QA-valid Res 12 cells"),
    ("true_canopy_ratio_avg", "FLOAT", "AVG", "CDLA_2_0", "rollup_bi_res9_res8", "ratio [0-1]", "Mean green canopy coverage ratio across QA-valid Res 12 cells"),
    ("brand_affluence_score_avg", "FLOAT", "AVG", "CDLA_2_0", "rollup_bi_res9_res8", "score", "Mean retail brand affluence index across QA-valid Res 12 cells"),
    ("gravity_n3_urban_core_score_avg", "FLOAT", "AVG", "CDLA_2_0", "rollup_bi_res9_res8", "score", "Mean N3 metropolitan urban core gravity score across QA-valid Res 12 cells"),
    ("tt1_rail_station_walk_s_med", "INTEGER", "MEDIAN", "ODBL_1_0", "rollup_bi_res9_res8", "s", "Median walking travel time to nearest railway station across QA-valid Res 12 cells"),
    ("tt1_rail_station_transit_s_med", "INTEGER", "MEDIAN", "GTFS", "rollup_bi_res9_res8", "s", "Median peak public transit travel time to nearest railway station across QA-valid cells"),
    ("tt1_n3_urban_core_transit_s_med", "INTEGER", "MEDIAN", "GTFS", "rollup_bi_res9_res8", "s", "Median peak public transit travel time to nearest N3 urban core across QA-valid cells"),
    ("tt1_n3_urban_core_auto_s_med", "INTEGER", "MEDIAN", "ODBL_1_0", "rollup_bi_res9_res8", "s", "Median car travel time to nearest N3 urban core across QA-valid Res 12 cells"),
    ("dist_park_perim_m_med", "INTEGER", "MEDIAN", "CDLA_2_0", "rollup_bi_res9_res8", "m", "Median distance to nearest park perimeter across QA-valid Res 12 cells"),
    ("xborder_local_share_pct", "FLOAT", "SHARE_PCT", "GTFS", "rollup_bi_res9_res8", "pct", "Percentage of QA-valid Res 12 cells with local cross-border neighborhood or transit reach"),
    ("xborder_rail_hub_share_pct", "FLOAT", "SHARE_PCT", "GTFS", "rollup_bi_res9_res8", "pct", "Percentage of QA-valid Res 12 cells with cross-border rail hub reach only"),
    ("geometry", "GEOMETRY(OGC:CRS84)", "ROLLUP_POLYGON", "CDLA_2_0", "rollup_bi_res9_res8", "wkb_polygon", "H3 Resolution 9 hexagon polygon in OGC:CRS84 WKB (GeoParquet 1.1 and GeoPackage)"),
)


class PortalKitScopingMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] Declarative per-portal scope resolution, column filtering, autonomous data materialization and scoped manifests."""

    def resolve_portal_scope(self: Any, portal: str, catalog: Mapping[str, Any]) -> Dict[str, Any]:
        """1. Resolves declarative routes, territories, SKUs, formats, EULA, packs, SQL and notebooks for a single target portal."""
        if portal not in PORTAL_ORDER:
            raise ValueError(f"[REG-EXP-03] Unknown target portal '{portal}' (expected one of {PORTAL_ORDER}).")
        p_routes = [r for r in catalog["routes"].values() if bool(r["enabled"]) and str(r["target_portal"]) == portal]
        if not p_routes:
            raise ValueError(f"[REG-EXP-03] No enabled commercial routes found for portal '{portal}'.")
        routed = list(dict.fromkeys(str(r["territory_slug"]) for r in p_routes))
        samples = list(dict.fromkeys(str(r["sample_territory_slug"]) for r in p_routes))
        skus = list(dict.fromkeys(str(r["sku_id"]) for r in p_routes))
        formats = list(dict.fromkeys(str(fmt) for r in p_routes for fmt in r["required_formats"]))
        eulas = list(dict.fromkeys(str(r["eula_template"]) for r in p_routes))
        if len(eulas) != 1:
            raise ValueError(f"[REG-EXP-03] Portal '{portal}' must map to exactly 1 EULA template, got {eulas}.")
        canonical_packs: List[str] = []
        for sku_id in skus:
            if sku_id not in SKU_CANONICAL_PACKS_MAP:
                raise ValueError(f"[REG-EXP-03] Unknown commercial SKU '{sku_id}' for portal '{portal}'.")
            for pack_id in SKU_CANONICAL_PACKS_MAP[sku_id]:
                if portal == "datarade" and pack_id in ("pack_magnets_res12_bool", "pack_gtfs_tt_res12_bool"):
                    continue
                if pack_id not in canonical_packs:
                    canonical_packs.append(pack_id)
        rollup_res = {res for res in ("res9", "res8") if any(f.endswith(f"_{res}") for f in formats)}
        return {
            "portal": portal, "routes": p_routes, "routed_territories": routed, "sample_territories": samples,
            "all_territories": list(dict.fromkeys([*routed, *samples])), "skus": skus, "formats": formats,
            "eula_templates": eulas, "canonical_packs": canonical_packs, "has_rollups": bool(rollup_res),
            "rollup_resolutions": rollup_res, "sql_files": PORTAL_SQL_FILES[portal],
            "notebook_keys": PORTAL_NOTEBOOK_KEYS[portal], "has_delta_sharing": portal == "databricks",
        }

    def filter_columns_for_portal(
        self: Any, columns_cfg: Mapping[str, Mapping[str, Any]], scope: Mapping[str, Any],
        rollup_extra_cols: Optional[Sequence[Tuple[str, ...]]] = None,
    ) -> List[List[str]]:
        """2. Filters commercial_columns_cfg rows strictly to a portal's routed canonical packs, tiers and rollup resolutions."""
        portal = str(scope["portal"])
        allowed_packs, has_enterprise = set(scope["canonical_packs"]), "ENTERPRISE" in set(scope["skus"])
        rows_out: List[List[str]] = []
        for col_name, meta in columns_cfg.items():
            if not bool(meta["enabled"]):
                continue
            if any(pat.search(col_name) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                raise ValueError(f"[REG-EXP-03] Forbidden internal column detected for DATA_DICTIONARY.csv: '{col_name}'.")
            if str(meta["tier_min"]) == "ENTERPRISE" and not has_enterprise:
                continue
            raw_pack = str(meta["pack_sku"])
            mapped = _PACK_SKU_TO_CANONICAL[raw_pack] if raw_pack in _PACK_SKU_TO_CANONICAL else (raw_pack,)
            if not any(pk in allowed_packs for pk in mapped):
                continue
            out_pack = raw_pack
            if portal == "datarade":
                matched_pk = next((pk for pk in mapped if pk in allowed_packs and pk in DATARADE_PACK_THEME_MAP), None)
                if matched_pk is None or DATARADE_PACK_THEME_MAP[matched_pk].startswith("pack_"):
                    raise ValueError(f"[REG-EXP-03] Unmapped Datarade pack_sku '{raw_pack}' for column '{col_name}'.")
                out_pack = DATARADE_PACK_THEME_MAP[matched_pk]
            verts = "|".join(meta["verticals"]) if meta["verticals"] else "NONE"
            rows_out.append([
                col_name, str(meta["block_id"]), out_pack, str(meta["tier_min"]), verts, str(meta["public_dtype"]),
                str(meta["rollup_agg_rule"]), str(meta["license_tag"]), str(meta["qa_policy"]), str(meta["unit"]), str(meta["description"]),
            ])
        if bool(scope["has_rollups"]):
            rollup_res = set(scope["rollup_resolutions"])
            rollup_sku = "06_neighborhood_res9" if portal == "datarade" else "|".join(f"rollup_{r}" for r in ("res9", "res8") if r in rollup_res)
            src_rollup = rollup_extra_cols if rollup_extra_cols is not None else _ROLLUP_RES9_DICT_COLS
            for item in src_rollup:
                col_name, dtype, agg_rule, lic, qa_pol, unit, desc = (item if len(item) == 7 else (item[0], item[1], "ROLLUP_DERIVED", item[2], item[3], "value", f"Rollup BI attribute {item[0]}"))
                if (col_name in ("h3_res9", "h3_res9_hex") and "res9" not in rollup_res) or (col_name in ("h3_res8", "h3_res8_hex") and "res8" not in rollup_res):
                    continue
                rows_out.append([col_name, "ROLLUP_BI", rollup_sku, "DISCOVERY", "ALL", dtype, agg_rule, lic, qa_pol, unit, desc])
            if portal != "datarade" and "res8" in rollup_res and rollup_extra_cols is None:
                rows_out.append(["h3_res8", "ROLLUP_BI", rollup_sku, "DISCOVERY", "ALL", "BIGINT", "GROUP_KEY", "CDLA_2_0", "rollup_bi_res9_res8", "id", "Signed 64-bit H3 Resolution 8 parent hexagon index"])
                rows_out.append(["h3_res8_hex", "ROLLUP_BI", rollup_sku, "DISCOVERY", "ALL", "VARCHAR", "GROUP_KEY", "CDLA_2_0", "rollup_bi_res9_res8", "hex", "Lowercase hexadecimal H3 Resolution 8 parent hexagon identifier"])
        return rows_out

    def materialize_portal_data_tree(
        self: Any, canonical_root: Path, rollups_root: Path, portal_dir: Path, scope: Mapping[str, Any],
    ) -> List[Path]:
        """3. Materializes autonomous {portal}/data/ tree via zero-copy hardlinks (shutil.copy2 on EXDEV, 0 symlinks, 0 unrouted files)."""
        c_root, r_root = Path(canonical_root), Path(rollups_root)
        portal_data_dir = Path(portal_dir) / "data"
        if portal_data_dir.exists():
            p_res = portal_data_dir.resolve()
            c_res, r_res = c_root.resolve(), r_root.resolve()
            if p_res != c_res and p_res != r_res and p_res not in c_res.parents and p_res not in r_res.parents:
                shutil.rmtree(portal_data_dir)
        formats, territories = set(scope["formats"]), list(scope["all_territories"])
        pairs: List[Tuple[Path, Path]] = []
        if "parquet_res12" in formats or "delta_res12" in formats:
            for pack_id in scope["canonical_packs"]:
                for slug in territories:
                    src_d = c_root / pack_id / f"territory={slug}"
                    if src_d.is_dir():
                        dst_d = portal_data_dir / "canonical" / pack_id / f"territory={slug}"
                        pairs.extend((p, dst_d / p.name) for p in sorted(src_d.glob("*.parquet")) if p.is_file())
        for res_key in ("res9", "res8"):
            if f"geoparquet_{res_key}" in formats:
                for slug in territories:
                    for sub, pat, ext in (("geoparquet", f"rollup_geo_{res_key}", "*.geoparquet"), ("parquet", f"rollup_{res_key}", "*.parquet")):
                        src_d = r_root / sub / pat / f"territory={slug}"
                        if src_d.is_dir():
                            dst_d = portal_data_dir / "rollups" / sub / pat / f"territory={slug}"
                            pairs.extend((p, dst_d / p.name) for p in sorted(src_d.glob(ext)) if p.is_file())
            if f"gpkg_{res_key}" in formats:
                for slug in territories:
                    src_d = r_root / "gpkg" / f"territory={slug}"
                    if src_d.is_dir():
                        dst_d = portal_data_dir / "rollups" / "gpkg" / f"territory={slug}"
                        pairs.extend((p, dst_d / p.name) for p in sorted(src_d.glob(f"rollup_{res_key}.gpkg")) if p.is_file())
            if f"csv_{res_key}" in formats:
                for slug in territories:
                    src_d = r_root / "csv_gz" / f"territory={slug}"
                    if src_d.is_dir():
                        dst_d = portal_data_dir / "rollups" / "csv_gz" / f"territory={slug}"
                        pairs.extend((p, dst_d / p.name) for p in sorted(src_d.glob(f"rollup_{res_key}.csv.gz")) if p.is_file())
        materialized: List[Path] = []
        for src_file, dst_file in pairs:
            real_src = src_file.resolve()
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            if dst_file.exists() or dst_file.is_symlink():
                if not dst_file.is_symlink() and dst_file.exists() and os.path.samefile(real_src, dst_file):
                    materialized.append(dst_file)
                    continue
                dst_file.unlink()
            try:
                os.link(real_src, dst_file)
            except OSError as exc:
                if exc.errno == errno.EXDEV:
                    shutil.copy2(real_src, dst_file)
                else:
                    raise OSError(f"[REG-EXP-03] [GLOBAL-ARC-27] Failed to link '{real_src.as_posix()}' -> '{dst_file.as_posix()}': {exc}") from exc
            materialized.append(dst_file)
        return sorted(dict.fromkeys(materialized))

    def write_portal_scoped_manifests_and_geojson(
        self: Any, release_dir: Path, portal: str, scope: Mapping[str, Any], features_by_slug: Mapping[str, Dict[str, Any]],
        lineage_meta: Mapping[str, Any], catalog_version: str, release_mode: str, file_hash_cache: Dict[Tuple[int, int], Dict[str, Any]],
    ) -> Dict[str, Any]:
        """4. Writes portal-scoped manifests/territory_boundaries.geojson and manifests/release_manifest.json (0 ../data/, inode SHA-256 cache)."""
        rel_root = Path(release_dir)
        portal_dir = rel_root / portal
        manifests_dir = portal_dir / "manifests"
        manifests_dir.mkdir(parents=True, exist_ok=True)
        scoped_features = [features_by_slug[s] for s in scope["all_territories"] if s in features_by_slug]
        gj_txt = json.dumps({"type": "FeatureCollection", "name": f"{portal}_territory_boundaries", "portal": portal, "crs_name": "OGC:CRS84", "features": scoped_features}, indent=2) + "\n"
        if _BANNED_CRS_RE.search(gj_txt):
            raise ValueError(f"[REG-EXP-03] [GLOBAL-ARC-10] Banned legacy CRS found in {portal}/manifests/territory_boundaries.geojson.")
        gj_path = manifests_dir / "territory_boundaries.geojson"
        tmp_gj = gj_path.with_suffix(f".tmp.{os.getpid()}.geojson")
        tmp_gj.write_text(gj_txt, encoding="utf-8")
        os.replace(tmp_gj, gj_path)

        manifest_path = manifests_dir / "release_manifest.json"
        all_paths = [p for p in sorted(portal_dir.rglob("*")) if p.is_file() and p != manifest_path and ".tmp." not in p.name]
        entries: List[Dict[str, Any]] = []
        total_bytes = 0
        for fpath in all_paths:
            rel_p = fpath.relative_to(portal_dir).as_posix()
            st = fpath.stat()
            inode_key = (int(st.st_dev), int(st.st_ino))
            if inode_key not in file_hash_cache:
                h = hashlib.sha256()
                with fpath.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                cached: Dict[str, Any] = {"size_bytes": int(st.st_size), "sha256": h.hexdigest()}
                if fpath.suffix in (".parquet", ".geoparquet"):
                    cached["num_rows"] = int(pq.read_metadata(fpath.as_posix()).num_rows)
                file_hash_cache[inode_key] = cached
            meta = file_hash_cache[inode_key]
            total_bytes += int(meta["size_bytes"])
            role = "qa_companion_txt" if (rel_p.startswith("data/") and rel_p.endswith(".txt")) else ("deliverable" if rel_p.startswith("data/") else "portal_kit_doc")
            entries.append({"path": rel_p, "artifact_role": role, **meta})

        data_files_count = sum(1 for e in entries if str(e["path"]).startswith("data/"))
        deliverable_files_count = sum(1 for e in entries if str(e["artifact_role"]) == "deliverable")
        qa_companion_txt_count = sum(1 for e in entries if str(e["artifact_role"]) == "qa_companion_txt")
        kit_files_count = len(entries) - data_files_count
        mf_doc = {
            "schema_version": "1.0.0", "catalog_version": catalog_version, "release_mode": release_mode, "portal": portal, "crs": "OGC:CRS84",
            "parent_iso_run_id": str(lineage_meta["parent_iso_run_id"]) if "parent_iso_run_id" in lineage_meta else "UNKNOWN",
            "overture_release": str(lineage_meta["overture_release"]) if "overture_release" in lineage_meta else "UNKNOWN",
            "overture_dataset": str(lineage_meta["overture_dataset"]) if "overture_dataset" in lineage_meta else "UNKNOWN",
            "drop_date": str(lineage_meta["drop_date"]) if "drop_date" in lineage_meta else "UNKNOWN",
            "routed_territories": list(scope["routed_territories"]), "sample_territories": list(scope["sample_territories"]),
            "skus": list(scope["skus"]), "required_formats": list(scope["formats"]), "eula_template": str(scope["eula_templates"][0]),
            "files_count": len(entries), "kit_files_count": kit_files_count, "data_files_count": data_files_count,
            "deliverable_files_count": deliverable_files_count, "qa_companion_txt_count": qa_companion_txt_count,
            "total_size_bytes": total_bytes, "files": entries,
        }
        tmp_mf = manifest_path.with_suffix(f".tmp.{os.getpid()}.json")
        tmp_mf.write_text(json.dumps(mf_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_mf, manifest_path)
        return {
            "territory_boundaries": gj_path, "release_manifest": manifest_path, "files_count": len(entries),
            "kit_files_count": kit_files_count, "data_files_count": data_files_count, "total_size_bytes": total_bytes,
        }
