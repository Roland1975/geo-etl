# tools/audit_parquet_meta.py

import argparse, json, re, sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.engine import get_duckdb_connection
from core.utils.utils_dag_routing import resolve_overture_derived_root
from core.utils.utils_execution import resolve_active_overture_release
from tools.base_tool import BaseCLITool
from tools.inspect_capsule import InspectCapsuleTool
from tools.mixins.impact_graph.mixin_ssot_impact_resolver import SsotImpactResolverMixin

_QGIS_WKB_STEMS = frozenset({"ov_road_topology_res12", "ov_road_magnets_res12", "ov_building_3d_bosa_res12", "super_magnet_index", "country_envelopes", "overture_division_level_contour", "rollup_geo_res8", "rollup_geo_res9"})
_SCALAR_FORBIDDEN_STEMS = frozenset({
    "ov_origins_res11", "ov_origin_res12_to_res11_map", "ov_super_magnet_features", "gtfs_magnet_features", "ov_magnet_bosa_stats_res12",
    "ov_magnet_nuisances_res12", "gtfs_magnet_nuisances_res12", "magnet_pyramid_scores_res12", "elected_nms_poles_res11",
    "ov_elected_nms_poles_res11", "elected_nms_poles_infra_res11", "res12_tt_edges", "res12_tt_matrix", "wide_feature_bool_res12",
    "wide_feature_count_res12", "ov_division_lookup", "ov_highway_access_targets", "targets_0d_point_res11", "targets_0d_overture_res11",
    "targets_0d_transit_res11", "ov_targets_1d_line_res11", "overture_n3_cell_masses_res9", "ov_road_canopy_res9", "poi_brand_chains",
    "poi_brand_catalog_full", "address_profile_by_cell", "address_unmatched_residuals", "building_3d_calibration", "places_quality_calibration",
    "infra_audit_drop_report", "run_metrics", "stage_metrics", "crescendo_matrix", "telemetry_heartbeats", "telemetry_events",
    "poles_hierarchy_ref", "rollup_res8", "rollup_res9",
})
_SKIP_PARTS = frozenset({"logs", "reports", "validation_out", "_delta_log", "iceberg"})
_BANNED_CRS_RE = re.compile(r"\bEPSG" + r":(?:4326|3812)\b", re.IGNORECASE)
_DIVISION_BRIDGE_RE = re.compile(r"^(?:overture_)?division_h3_res\d+_bridge$")
_SCALAR_PREFIXES = ("valhalla_isochrones", "valhalla_edges_", "valhalla_macro_", "valhalla_transit_")
_SCALAR_V3_TOKENS: Tuple[str, ...] = ("__isochrones_res9__", "__isochrones_shared__", "__isochrones_transit__", "__edges_res11__", "__macro_edges_res9__", "__transit_probes_res9__")
_ZORDER_PRIORITY: Tuple[Tuple[Tuple[str, ...], Tuple[str, ...], str, bool], ...] = (
    (("isochrone_h3_cell",), (), "origin_h3_cell", False), (("origin_res12",), (), "origin_res12", False),
    (("h3_cell", "hierarchy_level"), (), "h3_cell", False), (("origin_h3", "target_res9"), (), "mode", False),
    (("origin_h3", "origin_res", "target_h3", "target_res"), (), "mode", False),
    (("origin_res11", "target_res11", "mode"), (), "origin_res11", False), (("parent_res9", "target_res11", "mode"), (), "parent_res9", False),
    (("parent_res9", "hub_res11"), (), "parent_res9", False), (("h3_res12", "class_prio", "segment_id"), (), "h3_res12", False),
    (("target_res11", "pole_stratum_slug", "pole_id"), (), "target_res11", False), (("target_node_id", "tuple_slug", "entity_id"), (), "target_node_id", False),
    (("target_res11", "tuple_slug", "entity_id"), ("target_node_id", "parent_res9"), "target_res11", False), (("h3_res12", "h3_res9", "entity_id"), ("entity_role",), "h3_res12", False),
    (("target_slug", "target_res12"), (), "target_slug", False), (("h3_cell", "siblings_ids"), ("hierarchy_level",), "h3_cell", False),
    (("div_hash_id",), ("h3_res12",), "div_hash_id", False), (("division_id", "hierarchy_level"), ("h3_cell",), "division_id", False),
    (("country_iso2", "division_id", "area_km2"), (), "country_iso2", False), (("country_iso2", "region_scope", "language_zone", "source_dataset"), (), "country_iso2", False),
    (("country_iso2", "language_zone", "field_name", "row_count"), (), "country_iso2", False), (("country_iso2", "region_scope", "med_floor_height_m"), (), "country_iso2", False),
    (("brand_key", "occurrence_count"), (), "brand_key", False), (("country_iso2", "basic_category", "conf_p50"), (), "country_iso2", False),
    (("h3_res11",), ("h3_res12",), "h3_res11", False), (("h3_res12",), ("entity_role",), "h3_res12", False),
    (("parent_res9",), (), "parent_res9", False), (("origin_res11",), ("h3_res12",), "origin_res11", False),
    (("target_node_id",), (), "target_node_id", False), (("target_res11",), ("target_node_id",), "target_res11", False),
    (("h3_res9",), ("h3_res12",), "h3_res9", False), (("h3_res8",), ("h3_res9", "h3_res12"), "h3_res8", False),
    (("pole_id",), ("target_res11", "h3_res12"), "pole_id", False), (("ts_utc", "run_id", "dag_name"), (), "ts_utc", False),
    (("run_id", "stage_id", "cost_bucket"), (), "run_id", False), (("cell_id", "palier", "axe"), (), "palier", False),
    (("h3_res12", "entity_role", "entity_id"), (), "h3_res12", True),
)


class AuditParquetMetaTool(BaseCLITool):
    """[TOOL-DEVEX-11] O(1) Parquet metadata auditor: WKB double-guard, GeoParquet 1.1 OGC:CRS84, ZSTD, RG size & Z-Order."""

    @staticmethod
    def _classify_stem(stem: str) -> str:
        if stem in _QGIS_WKB_STEMS or stem.startswith("division_L") or stem.endswith("_06_neighborhood_res9"): return "QGIS_WKB_REQUIRED"
        if stem in _SCALAR_FORBIDDEN_STEMS or stem.startswith(_SCALAR_PREFIXES) or (stem.startswith("pack_") and "_res12" in stem) or stem.endswith("_04_urban_poles_ref") or ("_res12" in stem and stem != "road_topology_res12") or any(t in stem for t in _SCALAR_V3_TOKENS) or bool(_DIVISION_BRIDGE_RE.match(stem)): return "SCALAR_WKB_FORBIDDEN"
        return "OPT_WKB" if stem.startswith(("targets_2d_", "ov_targets_2d_")) else "RAW_SPATIAL"

    @staticmethod
    def _infer_zorder_key(cols: Set[str]) -> Tuple[Optional[str], bool]:
        for req, exc, key_col, allow_null in _ZORDER_PRIORITY:
            if all(r in cols for r in req) and not any(e in cols for e in exc): return key_col, allow_null
        return None, False

    def _resolve_targets(
        self, run_override: Optional[str], dag_name: Optional[str], overture: Optional[str], dataset: Optional[str], target_path: Optional[str], runs_base_dir: Path
    ) -> Tuple[str, List[Path]]:
        if target_path:
            p = Path(target_path)
            if p.is_file(): return p.name, [p]
            if p.is_dir(): return p.as_posix(), sorted(f for ext in ("*.parquet", "*.geoparquet") for f in p.rglob(ext) if not (_SKIP_PARTS & set(f.relative_to(p).parts)))
            raise FileNotFoundError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Target path not found: '{target_path}'.")
        if overture:
            rel = resolve_active_overture_release(self.config) if overture.strip().lower() == "active" else overture.strip()
            ov_base = Path(self.config["global.overture_base_dir"])
            rel_dir = (ov_base if ov_base.is_absolute() else (self.root_dir / ov_base)) / rel
            has_man = "global.overture_manifest_path" in self.config
            ds_set: Set[str] = {dataset.strip()} if dataset else ({d.name for d in rel_dir.iterdir() if d.is_dir()} if rel_dir.is_dir() else set())
            if not dataset and has_man:
                man_raw = Path(str(self.config["global.overture_manifest_path"]).strip().strip('"').strip("'"))
                man_p = man_raw if man_raw.is_absolute() else (self.root_dir / man_raw)
                if man_p.is_file():
                    try:
                        mdoc = json.loads(man_p.read_text(encoding="utf-8"))
                        if isinstance(mdoc, dict) and str(mdoc.get("active_release") or "").strip() == rel and isinstance(mdoc.get("datasets"), dict):
                            ds_set.update(str(k).strip() for k in mdoc["datasets"] if str(k).strip())
                    except (OSError, ValueError):
                        mdoc = {}
            files: List[Path] = []
            for ds_name in sorted(ds_set):
                try: files.extend(sorted(resolve_overture_derived_root(self.config, release=rel, dataset=ds_name, root_dir=self.root_dir, runs_base_dir=runs_base_dir, ds_entry=None if has_man else {}).rglob("*.parquet")))
                except FileNotFoundError: continue
            if not files: raise FileNotFoundError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] No Overture derived Parquets for release='{rel}' dataset='{dataset or '*'}'.")
            return f"overture:{rel}/{dataset or '*'}", files
        run_dir = InspectCapsuleTool(root_dir=self.root_dir, config=self.config).resolve_run_dir(run_override=run_override, runs_base_dir=runs_base_dir, dag_name=dag_name)
        return run_dir.name, sorted(f for ext in ("*.parquet", "*.geoparquet") for f in run_dir.rglob(ext) if not (_SKIP_PARTS & set(f.relative_to(run_dir).parts)))

    def _inspect_parquet_o1(self, conn: Any, pq_path: Path, label: str) -> Tuple[Dict[str, Any], List[str]]:
        p_sql = pq_path.as_posix().replace("'", "''")
        fm = conn.execute(f"SELECT num_rows, num_row_groups, file_size_bytes FROM parquet_file_metadata('{p_sql}')").fetchone()
        num_rows, num_rgs, file_bytes = (int(fm[0] or 0), int(fm[1] or 0), int(fm[2] or 0)) if fm else (0, 0, pq_path.stat().st_size)
        s_rows = conn.execute(f"SELECT name, num_children FROM parquet_schema('{p_sql}')").fetchall()
        top_cols: List[str] = []
        if s_rows:
            idx, n_s = 1, len(s_rows)
            for _ in range(int(s_rows[0][1] or 0)):
                if idx >= n_s: break
                top_cols.append(str(s_rows[idx][0]))
                rem, idx = int(s_rows[idx][1] or 0), idx + 1
                while rem > 0 and idx < n_s: rem, idx = rem + int(s_rows[idx][1] or 0) - 1, idx + 1
        kv_rows = conn.execute(f"SELECT key, value FROM parquet_kv_metadata('{p_sql}')").fetchall()
        kv_map = {(k.decode("utf-8", errors="ignore") if isinstance(k, (bytes, bytearray)) else str(k)): (v.decode("utf-8", errors="ignore") if isinstance(v, (bytes, bytearray)) else str(v or "")) for k, v in kv_rows}
        has_geo_kv, meta_rows = "geo" in kv_map, conn.execute(f"SELECT row_group_id, row_group_num_rows, path_in_schema, type, stats_null_count, stats_min_value, stats_max_value, compression, total_compressed_size FROM parquet_metadata('{p_sql}') ORDER BY row_group_id ASC").fetchall()
        eff_stem = pq_path.parents[1].name if (pq_path.stem.startswith("part-") and pq_path.parent.name.startswith("territory=") and len(pq_path.parents) > 1) else pq_path.stem
        wkb_cls = self._classify_stem(eff_stem)
        geom_cols = [c for c in top_cols if c.lower() in ("geometry", "wkb_geometry")]
        forb_cols = [c for c in top_cols if c.lower() in ("geometry", "geom", "bbox") or c.lower().startswith("wkb")]
        codecs: Set[str] = set(); max_rg_rows, wkb_bytes, geom_nulls = 0, 0, 0
        z_col, z_allow_null = self._infer_zorder_key(set(top_cols)); z_stats: Dict[int, Tuple[Any, Any, int, str]] = {}
        for rg_id, rg_rows, path_col, pq_t, nulls, s_min, s_max, comp, comp_sz in meta_rows:
            max_rg_rows = max(max_rg_rows, int(rg_rows or 0))
            if comp: codecs.add(str(comp).upper())
            root_c = str(path_col).split(",")[0].strip()
            if root_c.lower() in ("geometry", "wkb_geometry", "geom") or root_c.lower().startswith("wkb"): wkb_bytes += int(comp_sz or 0)
            if geom_cols and root_c == geom_cols[0]: geom_nulls += int(nulls or 0)
            if z_col and root_c == z_col: z_stats[int(rg_id)] = (s_min, s_max, int(nulls or 0), str(pq_t or ""))
        viols: List[str] = []
        if wkb_cls == "QGIS_WKB_REQUIRED":
            if not geom_cols: viols.append(f"{label}: [WKB_MISSING_QGIS] missing geometry column")
            elif num_rows > 0:
                if not has_geo_kv: viols.append(f"{label}: [WKB_MISSING_QGIS] missing 'geo' kv_metadata")
                if geom_nulls > 0: viols.append(f"{label}: [WKB_NULL_QGIS] {geom_nulls} NULL geometry values")
        elif wkb_cls == "SCALAR_WKB_FORBIDDEN" and (forb_cols or has_geo_kv): viols.append(f"{label}: [WKB_FORBIDDEN_SCALAR] cols={forb_cols} geo_kv={has_geo_kv}")
        if eff_stem in ("rollup_geo_res8", "rollup_geo_res9") or eff_stem.endswith("_06_neighborhood_res9") or pq_path.suffix == ".geoparquet":
            geo_raw, gpq_ok = kv_map.get("geo", ""), False
            if geo_raw and not _BANNED_CRS_RE.search(geo_raw):
                try:
                    gdoc = json.loads(geo_raw)
                    cid = gdoc.get("columns", {}).get("geometry", {}).get("crs", {}).get("id") if isinstance(gdoc, dict) else None
                    gpq_ok = isinstance(gdoc, dict) and gdoc.get("version") == "1.1.0" and cid == {"authority": "OGC", "code": "CRS84"}
                except ValueError: gpq_ok = False
            if not gpq_ok: viols.append(f"{label}: [GEOPARQUET_11_INVALID] expected GeoParquet 1.1.0 + OGC:CRS84")
        if num_rows > 0 and codecs and any(c != "ZSTD" for c in codecs): viols.append(f"{label}: [CODEC_NOT_ZSTD] codecs={sorted(codecs)}")
        if max_rg_rows > 250_000: viols.append(f"{label}: [RG_SIZE_EXCEEDED] max_rg_rows={max_rg_rows} > 250000")
        if z_col and num_rows > 0 and z_stats:
            prev_max: Any = None
            for rg_id in sorted(z_stats):
                s_min, s_max, n_null, pq_t = z_stats[rg_id]
                if not z_allow_null and n_null > 0: viols.append(f"{label}: [ZORDER_RG_VIOLATION] {z_col} has {n_null} NULLs in rg={rg_id}"); break
                t_up = pq_t.upper()
                cur_min = None if s_min is None else (int(s_min) if t_up in ("INT32", "INT64") else (float(s_min) if t_up in ("FLOAT", "DOUBLE") else str(s_min)))
                cur_max = None if s_max is None else (int(s_max) if t_up in ("INT32", "INT64") else (float(s_max) if t_up in ("FLOAT", "DOUBLE") else str(s_max)))
                if prev_max is not None and cur_min is not None and prev_max > cur_min: viols.append(f"{label}: [ZORDER_RG_VIOLATION] {z_col} rg={rg_id} prev_max={prev_max} > cur_min={cur_min}"); break
                if cur_max is not None: prev_max = cur_max
        return {
            "file": label, "class": wkb_cls, "rows": num_rows, "row_groups": num_rgs, "max_rg_rows": max_rg_rows,
            "size_mb": round(file_bytes / 1048576.0, 3), "wkb_mb": round(wkb_bytes / 1048576.0, 3),
            "codecs": sorted(codecs), "z_key": z_col, "has_geo_kv": has_geo_kv, "violations": viols,
        }, viols

    def execute(
        self, run_override: Optional[str] = None, dag_name: Optional[str] = None, overture: Optional[str] = None,
        dataset: Optional[str] = None, target_path: Optional[str] = None, fail_on_error: bool = False,
        max_bytes: int = 4096, runs_base_dir: Path = Path("data/runs"),
    ) -> Dict[str, Any]:
        if max_bytes < 256: raise ValueError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] max_bytes must be >= 256, got {max_bytes}.")
        target_lbl, pq_files = self._resolve_targets(run_override, dag_name, overture, dataset, target_path, runs_base_dir)
        conn = get_duckdb_connection(self.config, context_id="audit_parquet_meta")
        records: List[Dict[str, Any]] = []; violations: List[str] = []
        try:
            for pq_f in pq_files:
                lbl = f"{pq_f.parents[1].name}/{pq_f.parent.name}/{pq_f.name}" if ((pq_f.parent.name.startswith("territory=") and len(pq_f.parents) > 1) or (len(pq_f.parents) > 2 and pq_f.parents[2].name in ("public", "private", "free_sample"))) else (f"{pq_f.parent.name}/{pq_f.name}" if pq_f.parent.name else pq_f.name)
                rec, viols = self._inspect_parquet_o1(conn, pq_f, lbl); records.append(rec); violations.extend(viols)
        finally:
            conn.close()
        tot_rows, tot_mb, tot_wkb = sum(int(r["rows"]) for r in records), round(sum(float(r["size_mb"]) for r in records), 3), round(sum(float(r["wkb_mb"]) for r in records), 3)
        exit_code = 2 if (fail_on_error and violations) else 0
        file_lines = [f"{r['file']} | {r['class']} | rows={r['rows']} rg={r['row_groups']} mb={r['size_mb']:.3f} wkb={r['wkb_mb']:.3f} codec={','.join(r['codecs']) or 'NONE'} z={r['z_key'] or '-'} | {'FAIL' if r['violations'] else 'OK'}" for r in records]
        sections: List[Tuple[str, List[str]]] = [
            ("AUDIT TARGET", [f"target={target_lbl} | fail_on_error={fail_on_error}"]), ("VIOLATIONS", violations), ("FILES", file_lines),
            ("SUMMARY", [f"Files={len(records)} | Rows={tot_rows} | Size_MB={tot_mb:.3f} | WKB_MB={tot_wkb:.3f} | Violations={len(violations)} | exit={exit_code}"]),
        ]
        report, truncated = SsotImpactResolverMixin.format_bounded_impact_report(sections, max_bytes=max_bytes)
        print(report)
        return {"target": target_lbl, "files": records, "total_files": len(records), "total_rows": tot_rows, "total_size_mb": tot_mb, "total_wkb_mb": tot_wkb, "violations": violations, "exit_code": exit_code, "report": report, "bytes": len(report.encode("utf-8")), "truncated": truncated}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-11] O(1) Parquet metadata & WKB double-guard auditor.")
    for flg, hlp in (("--run", "Time Capsule run directory or ID."), ("--dag", "DAG name override (iso|infra|overture|exports)."), ("--overture", "Overture release or 'active' to audit derived Parquets."), ("--dataset", "Optional Overture dataset filter (e.g. brussels)."), ("--path", "Direct Parquet file or directory path.")):
        parser.add_argument(flg, type=str, default=None, help=hlp)
    parser.add_argument("--fail-on-error", action="store_true", help="Exit 2 on any metadata/WKB/Z-Order violation.")
    parser.add_argument("--max-bytes", type=int, default=4096, help="Maximum UTF-8 output bytes (default: 4096).")
    parser.add_argument("--runs-dir", type=str, default="data/runs", help="Base runs directory.")
    args = parser.parse_args(argv)
    return int(AuditParquetMetaTool(root_dir=Path(__file__).resolve().parent.parent).execute(
        run_override=args.run, dag_name=args.dag, overture=args.overture, dataset=args.dataset,
        target_path=args.path, fail_on_error=args.fail_on_error, max_bytes=args.max_bytes, runs_base_dir=Path(args.runs_dir),
    )["exit_code"])


__all__ = ["AuditParquetMetaTool", "main"]

if __name__ == "__main__":
    sys.exit(main())
