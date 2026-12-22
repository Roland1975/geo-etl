# tools/toi_country_selector.py

import argparse
import csv
import io
import os
from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.engine import get_duckdb_connection
from core.utils.utils_config import (
    load_infra_prepared_manifest,
    load_ssot_csv_rows,
    resolve_active_csv_footprint,
    resolve_active_infra_prepared_dir,
    resolve_toi_context,
)
from core.utils.utils_dag_routing import resolve_overture_derived_root
from core.utils.utils_execution import resolve_active_overture_release
from core.utils.utils_geometry import detect_bbox_intersecting_countries
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool


class ToiCountrySelectorTool(BaseCLITool):
    """[GLOBAL-ARC-30] [GLOBAL-DEF-TOI] Deterministic n->k country Q&R arbitration and SSOT footprint bijection CLI."""

    def check_footprint(self, toi_slug: Optional[str] = None) -> int:
        csv_rows = load_ssot_csv_rows(self.root_dir)
        fp = resolve_active_csv_footprint(csv_rows, toi_slug=toi_slug)
        issues: List[str] = list(fp["issues"])
        k_cnt = len(fp["active_countries"])
        rows: List[Tuple[str, ...]] = [
            ("Scope", toi_slug if toi_slug else "ALL_ENABLED_PERIMETERS"),
            ("Perimeters", f"{len(fp['active_perimeters'])} ({', '.join(sorted(fp['active_perimeters']))})"),
            ("Countries", f"{k_cnt} ({', '.join(sorted(fp['active_countries']))})"),
            ("OSM Bundles", f"{len(fp['active_bundles'])} ({', '.join(sorted(fp['active_bundles']))})"),
            ("GTFS Profiles", f"{len(fp['active_gtfs_profiles'])} ({', '.join(sorted(fp['active_gtfs_profiles']))})"),
            ("GTFS Operators", f"{len(fp['active_operators'])} ({', '.join(sorted(fp['active_operators']))})"),
            ("TRANSIT_STOP", str(len(fp["active_transit_tuples"]))),
            ("Bijection k<->k", f"{'OK' if not issues else 'FAIL'} (k={k_cnt})"),
            ("Status", "OK (0 violations)" if not issues else f"FAIL ({len(issues)} violations)"),
        ]
        print(format_ascii_table(("Footprint Axis", "Value"), rows))
        for err in issues:
            print(f"  ❌ {err}")
        return 0 if not issues else 1

    def _resolve_area_parquet(self, toi_slug: str, dataset_override: Optional[str]) -> Path:
        ov_raw = Path(str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        base_dir = ov_raw if ov_raw.is_absolute() else (self.root_dir / ov_raw)
        rel = resolve_active_overture_release(self.config)
        ds_entry: Optional[Dict[str, Any]] = None if "global.overture_manifest_path" in self.config else {}
        for ds in (c for c in (dataset_override, toi_slug, "datalake", "regional_datalake", "belgium", "brussels") if c and str(c).strip()):
            ds_s = str(ds).strip()
            try:
                derived_root: Optional[Path] = resolve_overture_derived_root(self.config, release=rel, dataset=ds_s, root_dir=self.root_dir, ds_entry=ds_entry)
            except FileNotFoundError:
                derived_root = None
            if derived_root is not None and (env_pq := derived_root / "divisions" / "country_envelopes.parquet").is_file(): return env_pq
            if (raw_pq := base_dir / rel / ds_s / f"raw_divisions_division_area_{ds_s}.parquet").is_file(): return raw_pq
        raise FileNotFoundError(f"[GLOBAL-DEF-TOI] [REG-DL-03] Missing divisions_division_area Parquet under '{(base_dir / rel).as_posix()}' for TOI '{toi_slug}'.")

    def _rewrite_csv_atomic(self, csv_path: Path, mutate_fn: Callable[[List[Dict[str, str]]], Any]) -> None:
        raw_lines = csv_path.read_text(encoding="utf-8").splitlines()
        comments = [ln for ln in raw_lines if ln.lstrip().startswith("#")]
        data_lines = [ln for ln in raw_lines if ln.strip() and not ln.lstrip().startswith("#")]
        reader = csv.DictReader(data_lines)
        fieldnames = list(reader.fieldnames or [])
        rows = [dict(r) for r in reader]
        mutate_fn(rows)
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        tmp_p = csv_path.parent / f".{csv_path.name}.tmp.{os.getpid()}"
        tmp_p.write_text("\n".join(comments) + "\n" + buf.getvalue(), encoding="utf-8")
        os.replace(tmp_p, csv_path)

    def select_countries(
        self,
        toi_slug: str,
        countries_arg: Optional[str] = None,
        dataset_override: Optional[str] = None,
        apply_changes: bool = False,
        area_parquet_override: Optional[Path] = None,
        input_fn: Optional[Callable[[str], str]] = None,
    ) -> Dict[str, Any]:
        spec = resolve_toi_context(self.config, toi_slug=toi_slug, require_enabled=False)
        if spec is None:
            raise ValueError(f"[GLOBAL-DEF-TOI] [GLOBAL-ARC-30] Unknown toi_slug '{toi_slug}' in perimeters_toi_cfg.csv.")
        area_pq = area_parquet_override if area_parquet_override is not None else self._resolve_area_parquet(toi_slug, dataset_override)
        with get_duckdb_connection(self.config, "toi_country_selector") as conn:
            conn.execute("LOAD spatial;")
            detected = detect_bbox_intersecting_countries(conn, f"read_parquet('{area_pq.as_posix()}')", spec["bbox"])
        if not detected:
            raise ValueError(f"[GLOBAL-DEF-TOI] [GLOBAL-ARC-30] Zero countries detected intersecting TOI '{toi_slug}' BBOX {spec['bbox']}.")
        print(format_ascii_table(("Country", "Area_km2", "Share_%"), [(d["country_iso2"], f"{d['area_km2']:.2f}", f"{d['share_pct']:.2f}%") for d in detected]))
        det_set = {str(d["country_iso2"]) for d in detected}
        raw_choice = countries_arg
        if raw_choice is None:
            prompt_fn = input_fn if input_fn is not None else input
            raw_choice = prompt_fn(f"Select k countries in {sorted(det_set)} (comma-separated): ")
        sel = sorted({tok.strip().upper() for tok in str(raw_choice).replace("|", ",").split(",") if tok.strip()})
        if not sel or len(sel) > len(detected) or not set(sel).issubset(det_set):
            raise ValueError(f"[GLOBAL-DEF-TOI] [GLOBAL-ARC-30] Invalid country selection {sel}; must be non-empty subset of detected {sorted(det_set)}.")

        csv_rows = load_ssot_csv_rows(self.root_dir)
        sel_set = set(sel)
        osm_by_bundle: Dict[str, Set[str]] = {}
        for r in csv_rows["osm_sources_cfg.csv"]:
            osm_by_bundle.setdefault(r["osm_bundle_id"].strip(), set()).add(r["country_iso2"].strip())
        exact_bundles = sorted(b for b, cs in osm_by_bundle.items() if cs == sel_set)
        if not exact_bundles:
            raise ValueError(f"[GLOBAL-ARC-30] [GLOBAL-DEF-TOI] No OSM bundle in osm_sources_cfg.csv matches exact country set {sel}.")
        bundle_id = exact_bundles[0]

        prof_cands = [r["profile_id"].strip() for r in csv_rows["gtfs_profiles_cfg.csv"] if r["osm_bundle_id"].strip() == bundle_id]
        if not prof_cands:
            raise ValueError(f"[GLOBAL-ARC-30] [GLOBAL-DEF-TOI] No GTFS profile in gtfs_profiles_cfg.csv bound to osm_bundle_id '{bundle_id}'.")
        profile_id = "weekday_peak_0800" if "weekday_peak_0800" in prof_cands else prof_cands[0]

        ops_by_c: Dict[str, List[str]] = {c: [] for c in sel}
        for r in csv_rows["gtfs_sources_cfg.csv"]:
            c_iso = r["country_iso2"].strip()
            if c_iso in ops_by_c:
                ops_by_c[c_iso].append(r["operator_name"].strip())
        missing_gtfs = [c for c in sel if not ops_by_c[c]]
        if missing_gtfs:
            raise ValueError(f"[GLOBAL-ARC-30] [GLOBAL-DEF-TOI] Bijection k<->k failure: countries {missing_gtfs} have no operator in gtfs_sources_cfg.csv.")
        ops: Set[str] = {op for op_list in ops_by_c.values() for op in op_list}
        tuples = sorted(
            r["tuple_slug"].strip()
            for r in csv_rows["routing_tuples_cfg.csv"]
            if r["entity_role"].strip() == "TRANSIT_STOP" and r["primary_cat"].strip() in ops
        )

        if apply_changes:
            prep_dir = resolve_active_infra_prepared_dir(self.config)
            has_prep = load_infra_prepared_manifest(self.config) is not None and prep_dir is not None
            if bundle_id == "benelux_fr_de__osm" or (has_prep and bool(sel_set & {"FR", "NL", "DE"})):
                if prep_dir is None or not (prep_dir / "gtfs_normalized").is_dir():
                    raise FileNotFoundError(f"[GLOBAL-ARC-32] Missing prepared infra gtfs_normalized/ for bundle '{bundle_id}'.")
                op_folders = {r["operator_name"].strip(): r["folder_name"].strip().lower() for r in csv_rows["gtfs_sources_cfg.csv"] if r["operator_name"].strip() in ops and (bundle_id == "benelux_fr_de__osm" or r["country_iso2"].strip() in {"FR", "NL", "DE"})}
                missing_norm = sorted(fn for fn in op_folders.values() if not (prep_dir / "gtfs_normalized" / fn).is_dir())
                if missing_norm:
                    raise FileNotFoundError(f"[GLOBAL-ARC-32] Missing prepared normalized GTFS folders in '{(prep_dir / 'gtfs_normalized').as_posix()}': {missing_norm}")
            csv_dir = self.root_dir / "config/csv"
            pipe_val = "*|" + "|".join(sel)
            self._rewrite_csv_atomic(csv_dir / "perimeters_toi_cfg.csv", lambda rs: [r.update({"active_countries_pipe": pipe_val, "osm_bundle_id": bundle_id, "default_gtfs_profile": profile_id, "enabled": "true"}) for r in rs if r["toi_slug"].strip() == toi_slug])
            fp_now = resolve_active_csv_footprint(load_ssot_csv_rows(self.root_dir))
            act_b, act_c = set(fp_now["active_bundles"]), set(fp_now["active_countries"])
            self._rewrite_csv_atomic(csv_dir / "osm_sources_cfg.csv", lambda rs: [r.update({"enabled": "true" if (r["osm_bundle_id"].strip() in act_b and r["country_iso2"].strip() in act_c) else "false"}) for r in rs])
            self._rewrite_csv_atomic(csv_dir / "gtfs_profiles_cfg.csv", lambda rs: [r.update({"enabled": "true" if r["osm_bundle_id"].strip() in act_b else "false"}) for r in rs])
            self._rewrite_csv_atomic(csv_dir / "gtfs_sources_cfg.csv", lambda rs: [r.update({"enabled": "true" if r["country_iso2"].strip() in (act_c | {"*"}) else "false"}) for r in rs])
            act_ops = {r["operator_name"].strip() for r in load_ssot_csv_rows(self.root_dir)["gtfs_sources_cfg.csv"] if r["enabled"].strip().lower() == "true"}
            for tname in ("routing_tuples_cfg.csv", "wide_isochrone_tuples_cfg.csv"):
                self._rewrite_csv_atomic(csv_dir / tname, lambda rs: [r.update({"enabled": "true" if r["primary_cat"].strip() in act_ops else "false"}) for r in rs if r["entity_role"].strip() == "TRANSIT_STOP"])
            post = resolve_active_csv_footprint(load_ssot_csv_rows(self.root_dir))
            if post["issues"]:
                raise ValueError(f"[GLOBAL-ARC-30] [GLOBAL-DEF-TOI] Post-apply I1..I9 validation failed: {post['issues']}")

        print(format_ascii_table(("Resolved Field", "Value"), [
            ("toi_slug", toi_slug), ("selected_countries", ",".join(sel)), ("osm_bundle_id", bundle_id),
            ("gtfs_profile_id", profile_id), ("operators", ",".join(sorted(ops))),
            ("transit_tuples", str(len(tuples))), ("applied", str(apply_changes)),
        ]))
        return {
            "toi_slug": toi_slug, "detected": detected, "selected_countries": sel,
            "osm_bundle_id": bundle_id, "gtfs_profile_id": profile_id,
            "operators": sorted(ops), "transit_tuples": tuples, "applied": apply_changes,
        }

    def execute(
        self,
        check_footprint: bool = False,
        toi: Optional[str] = None,
        countries: Optional[str] = None,
        dataset: Optional[str] = None,
        apply_changes: bool = False,
    ) -> int:
        if check_footprint:
            return self.check_footprint(toi_slug=toi)
        if not toi:
            raise ValueError("[GLOBAL-DEF-TOI] Either --check-footprint or --toi <slug> is required.")
        self.select_countries(toi_slug=toi, countries_arg=countries, dataset_override=dataset, apply_changes=apply_changes)
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="GEO-ETL SSOT Footprint Checker & n->k Country Selector")
    parser.add_argument("--check-footprint", action="store_true", help="Audit I1..I9 CSV footprint bijection")
    parser.add_argument("--toi", type=str, default=None, help="Target TOI slug")
    parser.add_argument("--countries", type=str, default=None, help="Comma-separated ISO2 countries (deterministic mode)")
    parser.add_argument("--dataset", type=str, default=None, help="Optional Overture dataset override")
    parser.add_argument("--apply", action="store_true", help="Atomically persist resolved cascade to config/csv/*.csv")
    args = parser.parse_args(argv)
    return ToiCountrySelectorTool().execute(
        check_footprint=bool(args.check_footprint),
        toi=args.toi,
        countries=args.countries,
        dataset=args.dataset,
        apply_changes=bool(args.apply),
    )


if __name__ == "__main__":
    sys.exit(main())
