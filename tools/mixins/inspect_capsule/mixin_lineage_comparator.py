# tools/mixins/inspect_capsule/mixin_lineage_comparator.py

import configparser
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from core.engine import get_duckdb_connection

LINEAGE_COMPARE_FIELDS: Tuple[str, ...] = (
    "overture_release",
    "drop_date",
    "osm_pbf_hash",
    "gtfs_bundle_hash",
    "valhalla_graph_hash",
    "cache_res6_hash",
    "profile",
    "res6_scope",
)
PARQUET_DISCOVERY_EXTS: Tuple[str, ...] = ("*.parquet", "*.geoparquet")
PARQUET_SKIP_PARTS = frozenset({"logs", "reports", "validation_out", "_delta_log", "iceberg"})
RELEASE_DIR_RE = re.compile(r"^release_v\d+(?:\.\d+)*$")
_NON_STAGE_DIRS = frozenset({"logs", "csv", "yaml", "html", "md", "reports"})


class LineageComparatorMixin:
    """[TOOL-DEVEX-06] & [GLOBAL-ARC-4] Inter-run lineage comparator, O(1) Delta_Tables probe, and stage-level capsule diff."""

    @staticmethod
    def load_capsule_lineage(run_dir: Path) -> Dict[str, Any]:
        manifest_path = run_dir / "lineage_manifest.json"
        if manifest_path.is_file():
            try:
                doc = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(
                    f"[TOOL-DEVEX-06] [GLOBAL-ARC-4] Unreadable lineage_manifest.json at {manifest_path.as_posix()}: {exc}"
                ) from exc
            if not isinstance(doc, dict):
                raise ValueError(
                    f"[TOOL-DEVEX-06] [GLOBAL-ARC-4] Invalid lineage_manifest.json at {manifest_path.as_posix()}: expected JSON object."
                )
            out: Dict[str, Any] = {"lineage_source": "lineage_manifest"}
            for field in LINEAGE_COMPARE_FIELDS:
                if field == "res6_scope":
                    raw_scope = doc[field] if field in doc else []
                    out[field] = sorted({str(t).strip().lower() for t in raw_scope if str(t).strip()}) if isinstance(raw_scope, list) else []
                else:
                    out[field] = str(doc[field]).strip() if (field in doc and doc[field] is not None) else ""
            return out

        ini_path = run_dir / "settings.ini"
        if ini_path.is_file():
            cp = configparser.ConfigParser(interpolation=None)
            try:
                cp.read(ini_path.as_posix(), encoding="utf-8")
            except (OSError, configparser.Error) as exc:
                raise ValueError(
                    f"[TOOL-DEVEX-06] [GLOBAL-ARC-4] Unreadable settings.ini at {ini_path.as_posix()}: {exc}"
                ) from exc
            ov_rel = (
                cp["global"]["overture_release"]
                if cp.has_option("global", "overture_release")
                else (
                    cp["ingest_overture_transit"]["overture_release"]
                    if cp.has_option("ingest_overture_transit", "overture_release")
                    else (cp["overture_fetch_raw"]["candidate_release"] if cp.has_option("overture_fetch_raw", "candidate_release") else "")
                )
            )
            drop_val = (
                cp["global"]["active_infra_drop"]
                if cp.has_option("global", "active_infra_drop")
                else (cp["global"]["osm_release"] if cp.has_option("global", "osm_release") else "")
            )
            prof_val = cp["global"]["active_gtfs_profile"] if cp.has_option("global", "active_gtfs_profile") else ""
            graph_val = cp["global"]["pinned_graph_hash"] if cp.has_option("global", "pinned_graph_hash") else ""
            scope_raw = cp["global"]["pinned_res6_scope"] if cp.has_option("global", "pinned_res6_scope") else ""
            scope_clean = scope_raw.strip().strip('"').strip("'")
            scope_list = sorted({tok.strip().lower() for tok in scope_clean.split(",") if tok.strip()}) if scope_clean else []
            return {
                "lineage_source": "legacy_settings_ini",
                "overture_release": ov_rel.strip().strip('"').strip("'"),
                "drop_date": drop_val.strip().strip('"').strip("'"),
                "osm_pbf_hash": "",
                "gtfs_bundle_hash": "",
                "valhalla_graph_hash": graph_val.strip().strip('"').strip("'"),
                "cache_res6_hash": "",
                "profile": prof_val.strip().strip('"').strip("'"),
                "res6_scope": scope_list,
            }

        return {
            "lineage_source": "missing",
            "overture_release": "",
            "drop_date": "",
            "osm_pbf_hash": "",
            "gtfs_bundle_hash": "",
            "valhalla_graph_hash": "",
            "cache_res6_hash": "",
            "profile": "",
            "res6_scope": [],
        }

    @classmethod
    def compare_capsule_lineages(cls: Any, run_dir: Path, ref_dir: Path) -> Tuple[List[Tuple[str, ...]], List[str]]:
        new_lin = cls.load_capsule_lineage(run_dir)
        ref_lin = cls.load_capsule_lineage(ref_dir)
        rows: List[Tuple[str, ...]] = [
            ("lineage_source", str(new_lin["lineage_source"]), str(ref_lin["lineage_source"]), "INFO")
        ]
        drifts: List[str] = []
        for field in LINEAGE_COMPARE_FIELDS:
            if field == "res6_scope":
                v_new_l = sorted({str(t).strip().lower() for t in (new_lin[field] if isinstance(new_lin[field], list) else []) if str(t).strip()})
                v_ref_l = sorted({str(t).strip().lower() for t in (ref_lin[field] if isinstance(ref_lin[field], list) else []) if str(t).strip()})
                v_new_s = f"{len(v_new_l)} tiles ({','.join(v_new_l[:2])}{'...' if len(v_new_l) > 2 else ''})" if v_new_l else "<empty>"
                v_ref_s = f"{len(v_ref_l)} tiles ({','.join(v_ref_l[:2])}{'...' if len(v_ref_l) > 2 else ''})" if v_ref_l else "<empty>"
                is_match = v_new_l == v_ref_l
            else:
                v_new_raw = str(new_lin[field]).strip()
                v_ref_raw = str(ref_lin[field]).strip()
                v_new_s = v_new_raw if v_new_raw else "<empty>"
                v_ref_s = v_ref_raw if v_ref_raw else "<empty>"
                is_match = v_new_raw == v_ref_raw
            status = "MATCH" if is_match else "DRIFT"
            rows.append((field, v_new_s, v_ref_s, status))
            if not is_match:
                drifts.append(f"[WARN-LINEAGE-DRIFT] {field}: new={v_new_s} != ref={v_ref_s}")
        return rows, drifts

    def compare_stage_tables(
        self: Any, run_dir: Path, ref_dir: Path, stage_filter: Optional[str] = None
    ) -> Tuple[List[Tuple[str, ...]], Dict[str, Tuple[Path, Path]]]:
        new_map: Dict[str, Path] = {}
        ref_map: Dict[str, Path] = {}
        for base_dir, target_map in ((run_dir, new_map), (ref_dir, ref_map)):
            if not base_dir.is_dir():
                continue
            for d in sorted(base_dir.iterdir()):
                if not d.is_dir() or d.name in _NON_STAGE_DIRS or d.name in PARQUET_SKIP_PARTS:
                    continue
                stage_id = "release" if RELEASE_DIR_RE.match(d.name) else (d.name.split("_", 1)[1] if ("_" in d.name and d.name.split("_", 1)[0].isdigit()) else d.name)
                if stage_filter and stage_filter not in d.name and stage_filter != stage_id:
                    continue
                pq_files = sorted(
                    pq_f for ext in PARQUET_DISCOVERY_EXTS for pq_f in d.rglob(ext)
                    if pq_f.is_file() and not (PARQUET_SKIP_PARTS & set(pq_f.relative_to(d).parts))
                )
                for pq_f in pq_files:
                    target_map[f"{stage_id}/{pq_f.relative_to(d).as_posix()}"] = pq_f

        all_paths = list(new_map.values()) + list(ref_map.values())
        row_counts: Dict[str, int] = {}
        if all_paths:
            conn = get_duckdb_connection(self.config, context_id="inspect_capsule_delta_tables")
            try:
                paths_sql = ", ".join(f"'{p.as_posix().replace(chr(39), chr(39) * 2)}'" for p in all_paths)
                q_meta = (
                    "SELECT file_name, COALESCE(SUM(rg_rows), 0) FROM ("
                    "SELECT file_name, row_group_id, MAX(row_group_num_rows) AS rg_rows "
                    f"FROM parquet_metadata([{paths_sql}]) GROUP BY 1, 2) GROUP BY 1"
                )
                for fname, cnt in conn.execute(q_meta).fetchall():
                    row_counts[str(fname)] = int(cnt or 0)
            finally:
                conn.close()

        delta_rows: List[Tuple[str, ...]] = []
        common_tables: Dict[str, Tuple[Path, Path]] = {}
        for rel_key in sorted(set(new_map.keys()) | set(ref_map.keys())):
            in_new, in_ref = rel_key in new_map, rel_key in ref_map
            if not in_new:
                rr = row_counts.get(ref_map[rel_key].as_posix(), 0)
                delta_rows.append((rel_key, "0", str(rr), f"{-rr:+d}", "MISSING_IN_NEW"))
            elif not in_ref:
                rn = row_counts.get(new_map[rel_key].as_posix(), 0)
                delta_rows.append((rel_key, str(rn), "0", f"{rn:+d}", "ADDED_IN_NEW"))
            else:
                new_p, ref_p = new_map[rel_key], ref_map[rel_key]
                common_tables[rel_key] = (new_p, ref_p)
                rn = row_counts.get(new_p.as_posix(), 0)
                rr = row_counts.get(ref_p.as_posix(), 0)
                status = "MATCH" if rn == rr else "ROW_DRIFT"
                delta_rows.append((rel_key, str(rn), str(rr), f"{rn - rr:+d}", status))
        return delta_rows, common_tables

    def compare_capsules(self: Any, run_dir: Path, ref_dir: Path, stage_filter: Optional[str] = None) -> List[Tuple[str, ...]]:
        r1_new, _, _, _ = self.inspect_telemetry_parquets(run_dir, stage_filter=stage_filter)
        r1_ref, _, _, _ = self.inspect_telemetry_parquets(ref_dir, stage_filter=stage_filter)
        r4_new, _ = self.inspect_parquets_and_reports(run_dir, stage_filter=stage_filter)
        r4_ref, _ = self.inspect_parquets_and_reports(ref_dir, stage_filter=stage_filter)

        t_new = {str(r[1]): (float(r[3] or 0.0), float(r[8] or 0.0), float(r[10] or 0.0), float(r[12] or 0.0), float(r[20] or 0.0), float(r[14] or 0.0), float(r[25] or 0.0)) for r in r1_new}
        t_ref = {str(r[1]): (float(r[3] or 0.0), float(r[8] or 0.0), float(r[10] or 0.0), float(r[12] or 0.0), float(r[20] or 0.0), float(r[14] or 0.0), float(r[25] or 0.0)) for r in r1_ref}
        p_new = {("release" if RELEASE_DIR_RE.match(r[0]) else (r[0].split("_", 1)[1] if "_" in r[0] and r[0].split("_", 1)[0].isdigit() else r[0])): int(r[2]) for r in r4_new}
        p_ref = {("release" if RELEASE_DIR_RE.match(r[0]) else (r[0].split("_", 1)[1] if "_" in r[0] and r[0].split("_", 1)[0].isdigit() else r[0])): int(r[2]) for r in r4_ref}
        all_stages = list(dict.fromkeys([str(r[1]) for r in r1_new] + [str(r[1]) for r in r1_ref] + list(p_new.keys()) + list(p_ref.keys())))
        comp_rows: List[Tuple[str, ...]] = []
        _z7 = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        for stg in all_stages:
            dn, mn, v1n, v2n, c3n, spn, tmn = t_new.get(stg, _z7)
            dr, mr, v1r, v2r, c3r, spr, tmr = t_ref.get(stg, _z7)
            rn, rr = p_new.get(stg, 0), p_ref.get(stg, 0)
            comp_rows.append((
                stg, f"{dn:.2f}s", f"{dr:.2f}s", f"{dn - dr:+.2f}s", f"{mn:.1f}", f"{mr:.1f}", f"{mn - mr:+.1f}",
                str(rn), str(rr), f"{rn - rr:+d}", f"{v1n - v1r:+.1f}", f"{v2n - v2r:+.1f}", f"{c3n - c3r:+.1f}", f"{spn - spr:+.2f}", f"{tmn - tmr:+.2f}",
            ))
        return comp_rows
