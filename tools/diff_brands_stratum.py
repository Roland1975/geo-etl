# tools/diff_brands_stratum.py

import argparse
import csv
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.engine import get_duckdb_connection
from core.utils.utils_dag_routing import get_stage_dir_name, resolve_overture_derived_root
from tools.base_tool import BaseCLITool
from tools.inspect_capsule import InspectCapsuleTool
from tools.mixins.impact_graph.mixin_ssot_impact_resolver import SsotImpactResolverMixin

_NON_COMMERCIAL_FAMILIES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("PARCEL_LOCKER", re.compile(r"locker|pakket|parcel|paketshop|pickup|mondial relay|vinted go|amazon|bpost|postnl|la poste|dhl|dpd|gls", re.IGNORECASE)),
    ("EV_CHARGING", re.compile(r"charging|vianeo|allego|chargy|ionity|fastned|supercharger|evbox|shell recharge|totalenergies", re.IGNORECASE)),
    ("ATM_KIOSK", re.compile(r"photomaton|wash me|revolution laundry|\batm\b|\bcash\b|bancontact|batopin|kiosk", re.IGNORECASE)),
    ("BETTING_GAMBLING", re.compile(r"lotto|loterie|betting|ladbrokes|circus|bingo|casino|pmu|fdj|westlotto|tipico", re.IGNORECASE)),
)
_NON_COMMERCIAL_KINDS = frozenset({"PARCEL_LOCKER", "EV_CHARGING", "ATM_KIOSK", "BETTING_GAMBLING"})


class DiffBrandsStratumTool(BaseCLITool):
    """[TOOL-DEVEX-11] Read-only Overture brand catalog & ISO stratum drift probe (<= 4096 B)."""

    def _load_active_brand_patterns(self) -> List[str]:
        csv_p = self.root_dir / "config/csv/brands_affluence_cfg.csv"
        if not csv_p.is_file():
            csv_p = Path(__file__).resolve().parent.parent / "config/csv/brands_affluence_cfg.csv"
        if not csv_p.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Missing brands_affluence_cfg.csv at '{csv_p.as_posix()}'.")
        lines = [ln for ln in csv_p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        pats: List[str] = []
        for row in csv.DictReader(lines):
            if row["enabled"].strip().lower() == "true":
                pat = row["brand_pattern"].strip().lower()
                if pat and pat != "*":
                    pats.append(pat)
        return pats

    def _resolve_brand_catalog(self, rel_or_path: str, dataset: str, runs_base_dir: Optional[Path] = None) -> Path:
        direct = Path(rel_or_path)
        if direct.is_file(): return direct
        if direct.is_dir() and (direct / "derived" / "profiles").is_dir():
            prof_dir = direct / "derived" / "profiles"
        else:
            try:
                prof_dir = resolve_overture_derived_root(self.config, release=rel_or_path, dataset=dataset, root_dir=self.root_dir, runs_base_dir=runs_base_dir, ds_entry=None if "global.overture_manifest_path" in self.config else {}) / "profiles"
            except FileNotFoundError as exc:
                raise FileNotFoundError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Brand catalog Parquet not found for '{rel_or_path}' dataset='{dataset}': {exc}") from exc
        for name in ("poi_brand_catalog_full.parquet", "poi_brand_chains.parquet"):
            if (prof_dir / name).is_file(): return prof_dir / name
        raise FileNotFoundError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Brand catalog Parquet not found for '{rel_or_path}' dataset='{dataset}' in '{prof_dir.as_posix()}'.")

    @staticmethod
    def _classify_non_commercial(brand_name: str, norm_name: str, explicit_kind: Optional[str]) -> Optional[str]:
        if explicit_kind and explicit_kind.strip().upper() in _NON_COMMERCIAL_KINDS:
            return explicit_kind.strip().upper()
        probe_txt = f"{brand_name} {norm_name}".strip()
        for fam, rx in _NON_COMMERCIAL_FAMILIES:
            if rx.search(probe_txt):
                return fam
        return None

    def _diff_overture_brands(self, conn: Any, rel_a: str, rel_b: str, dataset: str, runs_base_dir: Optional[Path] = None) -> Dict[str, Any]:
        pa_path = self._resolve_brand_catalog(rel_a, dataset, runs_base_dir=runs_base_dir)
        pb_path = self._resolve_brand_catalog(rel_b, dataset, runs_base_dir=runs_base_dir)
        patterns = self._load_active_brand_patterns()
        loaded: List[Dict[str, Tuple[str, str, int, Optional[str]]]] = []
        for pq_p in (pa_path, pb_path):
            p_sql = pq_p.as_posix().replace("'", "''")
            cols = {str(r[0]) for r in conn.execute(f"SELECT name FROM parquet_schema('{p_sql}')").fetchall()}
            kind_expr = "inferred_brand_kind" if "inferred_brand_kind" in cols else "CAST(NULL AS VARCHAR)"
            chain_where = "WHERE is_chain = TRUE" if "is_chain" in cols else ""
            rows = conn.execute(
                f"SELECT brand_key, COALESCE(brand_name_primary, ''), COALESCE(norm_name, ''), COALESCE(occurrence_count, 0), {kind_expr} FROM read_parquet('{p_sql}') {chain_where}"
            ).fetchall()
            loaded.append({str(r[0]): (str(r[1]), str(r[2]), int(r[3]), (str(r[4]) if r[4] is not None else None)) for r in rows})
        map_a, map_b = loaded[0], loaded[1]
        new_keys = sorted(set(map_b) - set(map_a), key=lambda k: (-map_b[k][2], k))
        dropped_keys = sorted(set(map_a) - set(map_b), key=lambda k: (-map_a[k][2], k))
        covered, non_comm_alerts = 0, []
        for k, (b_name, n_name, occ, kind) in sorted(map_b.items(), key=lambda kv: (-kv[1][2], kv[0])):
            if any(p in f"{b_name} {n_name}".lower() for p in patterns):
                covered += 1
            fam = self._classify_non_commercial(b_name, n_name, kind)
            if fam:
                non_comm_alerts.append(f"[NON_COMMERCIAL_NETWORK] {fam} | {b_name or n_name or k} | occ={occ}{' (NEW)' if k in new_keys else ''}")
        return {
            "path_a": pa_path.as_posix(), "path_b": pb_path.as_posix(), "chains_a": len(map_a), "chains_b": len(map_b),
            "new_chains": [(k, map_b[k][0], map_b[k][2]) for k in new_keys],
            "dropped_chains": [(k, map_a[k][0], map_a[k][2]) for k in dropped_keys],
            "csv_covered_b": covered, "csv_coverage_pct": round((covered / len(map_b) * 100.0), 2) if map_b else 0.0,
            "non_commercial_alerts": non_comm_alerts,
        }

    def _diff_iso_runs(self, conn: Any, run_a: str, run_b: str, runs_base_dir: Path, threshold_pct: float) -> Dict[str, Any]:
        insp = InspectCapsuleTool(root_dir=self.root_dir, config=self.config)
        dir_a = Path(run_a) if Path(run_a).is_dir() else insp.resolve_run_dir(run_override=run_a, runs_base_dir=runs_base_dir, dag_name="iso")
        dir_b = Path(run_b) if Path(run_b).is_dir() else insp.resolve_run_dir(run_override=run_b, runs_base_dir=runs_base_dir, dag_name="iso")
        stg_daas = get_stage_dir_name(self.config, "build_daas_index_res12", dag_name="iso")
        stg_pyr = get_stage_dir_name(self.config, "build_pyramid_poles_nms", dag_name="iso")
        smi_stats: List[Tuple[int, float, float, float]] = []
        pyr_stats: List[Tuple[float, float, float]] = []
        nms_maps: List[Dict[Tuple[str, str], int]] = []
        for rdir in (dir_a, dir_b):
            smi_p, pyr_p, nms_p = rdir / stg_daas / "super_magnet_index.parquet", rdir / stg_pyr / "magnet_pyramid_scores_res12.parquet", rdir / stg_pyr / "elected_nms_poles_res11.parquet"
            for req in (smi_p, pyr_p, nms_p):
                if not req.is_file():
                    raise FileNotFoundError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] Missing ISO artifact: '{req.as_posix()}'.")
            s_row = conn.execute(
                f"SELECT COUNT(*), COALESCE(AVG(affluence_brand_score), 0.0), COALESCE(QUANTILE_CONT(affluence_brand_score, 0.50), 0.0), COALESCE(AVG(independent_poi_ratio), 0.0) FROM read_parquet('{smi_p.as_posix().replace(chr(39), chr(39)*2)}')"
            ).fetchone()
            smi_stats.append((int(s_row[0]), float(s_row[1]), float(s_row[2]), float(s_row[3])))
            p_row = conn.execute(
                f"SELECT COALESCE(AVG(score_n1_retail_loco), 0.0), COALESCE(AVG(score_n2_commercial_loco), 0.0), COALESCE(AVG(score_n3_core_loco), 0.0) FROM read_parquet('{pyr_p.as_posix().replace(chr(39), chr(39)*2)}')"
            ).fetchone()
            pyr_stats.append((float(p_row[0]), float(p_row[1]), float(p_row[2])))
            n_rows = conn.execute(
                f"SELECT pole_stratum_slug, selection_regime, COUNT(*) FROM read_parquet('{nms_p.as_posix().replace(chr(39), chr(39)*2)}') GROUP BY 1, 2 ORDER BY 1, 2"
            ).fetchall()
            nms_maps.append({(str(r[0]), str(r[1])): int(r[2]) for r in n_rows})
        strata_rows: List[Dict[str, Any]] = []
        drift_alerts: List[str] = []
        all_keys: Set[Tuple[str, str]] = set(nms_maps[0]) | set(nms_maps[1])
        for slug, reg in sorted(all_keys):
            ca = nms_maps[0][(slug, reg)] if (slug, reg) in nms_maps[0] else 0
            cb = nms_maps[1][(slug, reg)] if (slug, reg) in nms_maps[1] else 0
            delta = cb - ca
            dpct = round((delta / ca * 100.0) if ca > 0 else (100.0 if cb > 0 else 0.0), 2)
            strata_rows.append({"slug": slug, "regime": reg, "cnt_a": ca, "cnt_b": cb, "delta": delta, "drift_pct": dpct})
            if abs(dpct) > threshold_pct:
                drift_alerts.append(f"[STRATUM_DRIFT_ALERT] {slug} | {reg} | A={ca} B={cb} delta={delta:+d} ({dpct:+.2f}% > {threshold_pct:.2f}%)")
        return {"run_a": dir_a.name, "run_b": dir_b.name, "smi_a": smi_stats[0], "smi_b": smi_stats[1], "pyr_a": pyr_stats[0], "pyr_b": pyr_stats[1], "strata": strata_rows, "drift_alerts": drift_alerts}

    def execute(
        self, rel_a: Optional[str] = None, rel_b: Optional[str] = None, dataset: str = "brussels",
        run_a: Optional[str] = None, run_b: Optional[str] = None, drift_threshold_pct: float = 2.0,
        fail_on_drift: bool = False, max_bytes: int = 4096, runs_base_dir: Path = Path("data/runs"),
    ) -> Dict[str, Any]:
        if max_bytes < 256:
            raise ValueError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] max_bytes must be >= 256, got {max_bytes}.")
        if drift_threshold_pct < 0.0:
            raise ValueError(f"[TOOL-DEVEX-11] [GLOBAL-ARC-27] drift_threshold_pct must be >= 0, got {drift_threshold_pct}.")
        has_rel, has_run = bool(rel_a or rel_b), bool(run_a or run_b)
        if (not has_rel and not has_run) or (has_rel and not (rel_a and rel_b)) or (has_run and not (run_a and run_b)):
            raise ValueError("[TOOL-DEVEX-11] [GLOBAL-ARC-27] Provide complete --rel-a/--rel-b and/or --run-a/--run-b pairs.")
        conn = get_duckdb_connection(self.config, context_id="diff_brands_stratum")
        ov_res: Optional[Dict[str, Any]] = None
        iso_res: Optional[Dict[str, Any]] = None
        try:
            if rel_a and rel_b:
                ov_res = self._diff_overture_brands(conn, rel_a, rel_b, dataset, runs_base_dir=runs_base_dir)
            if run_a and run_b:
                iso_res = self._diff_iso_runs(conn, run_a, run_b, runs_base_dir, drift_threshold_pct)
        finally:
            conn.close()
        non_comm = list(ov_res["non_commercial_alerts"]) if ov_res else []
        drift_al = list(iso_res["drift_alerts"]) if iso_res else []
        exit_code = 2 if (fail_on_drift and (non_comm or drift_al)) else 0
        sections: List[Tuple[str, List[str]]] = [("DIFF TARGET", [f"rel=({rel_a or '-'} -> {rel_b or '-'}) dataset={dataset} | runs=({run_a or '-'} -> {run_b or '-'}) | thr={drift_threshold_pct:.2f}%"])]
        if ov_res:
            ov_lines = [f"chains: A={ov_res['chains_a']} -> B={ov_res['chains_b']} (new={len(ov_res['new_chains'])}, dropped={len(ov_res['dropped_chains'])}) | csv_cov={ov_res['csv_covered_b']}/{ov_res['chains_b']} ({ov_res['csv_coverage_pct']:.2f}%)"]
            ov_lines.extend(f"NEW: {nm or k} (occ={occ})" for k, nm, occ in ov_res["new_chains"][:8])
            ov_lines.extend(f"DROPPED: {nm or k} (occ={occ})" for k, nm, occ in ov_res["dropped_chains"][:5])
            sections.extend([("OVERTURE BRANDS DIFF", ov_lines), ("NON_COMMERCIAL_NETWORK", non_comm)])
        if iso_res:
            sa, sb, pa, pb = iso_res["smi_a"], iso_res["smi_b"], iso_res["pyr_a"], iso_res["pyr_b"]
            iso_lines = [
                f"SMI rows: {sa[0]}->{sb[0]} ({sb[0]-sa[0]:+d}) | avg_aff: {sa[1]:.4f}->{sb[1]:.4f} ({sb[1]-sa[1]:+.4f}) | med_aff: {sa[2]:.4f}->{sb[2]:.4f} ({sb[2]-sa[2]:+.4f}) | indep_poi: {sa[3]:.4f}->{sb[3]:.4f} ({sb[3]-sa[3]:+.4f})",
                f"PYR loco avg: N1={pa[0]:.4f}->{pb[0]:.4f} ({pb[0]-pa[0]:+.4f}) | N2={pa[1]:.4f}->{pb[1]:.4f} ({pb[1]-pa[1]:+.4f}) | N3={pa[2]:.4f}->{pb[2]:.4f} ({pb[2]-pa[2]:+.4f})",
                *(f"NMS {r['slug']} [{r['regime']}]: {r['cnt_a']}->{r['cnt_b']} ({r['delta']:+d}, {r['drift_pct']:+.2f}%)" for r in iso_res["strata"]),
            ]
            sections.extend([("ISO STRATUM DIFF", iso_lines), ("STRATUM_DRIFT_ALERT", drift_al)])
        sections.append(("SUMMARY", [f"non_commercial_alerts={len(non_comm)} | drift_alerts={len(drift_al)} | exit={exit_code}"]))
        report, truncated = SsotImpactResolverMixin.format_bounded_impact_report(sections, max_bytes=max_bytes)
        print(report)
        return {
            "overture": ov_res, "iso": iso_res, "non_commercial_alerts": non_comm, "drift_alerts": drift_al,
            "exit_code": exit_code, "report": report, "bytes": len(report.encode("utf-8")), "truncated": truncated,
        }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-11] Overture brand catalog & ISO stratum drift probe.")
    parser.add_argument("--rel-a", type=str, default=None, help="Baseline Overture release or brand Parquet path.")
    parser.add_argument("--rel-b", type=str, default=None, help="Candidate Overture release or brand Parquet path.")
    parser.add_argument("--dataset", type=str, default="brussels", help="Overture dataset slug (default: brussels).")
    parser.add_argument("--run-a", type=str, default=None, help="Baseline ISO run ID or directory.")
    parser.add_argument("--run-b", type=str, default=None, help="Candidate ISO run ID or directory.")
    parser.add_argument("--drift-threshold-pct", type=float, default=2.0, help="NMS stratum drift alert threshold %% (default: 2.0).")
    parser.add_argument("--fail-on-drift", action="store_true", help="Exit 2 on stratum drift or non-commercial alerts.")
    parser.add_argument("--max-bytes", type=int, default=4096, help="Maximum UTF-8 output bytes (default: 4096).")
    parser.add_argument("--runs-dir", type=str, default="data/runs", help="Base runs directory.")
    args = parser.parse_args(argv)
    return int(DiffBrandsStratumTool(root_dir=Path(__file__).resolve().parent.parent).execute(
        rel_a=args.rel_a, rel_b=args.rel_b, dataset=args.dataset, run_a=args.run_a, run_b=args.run_b,
        drift_threshold_pct=args.drift_threshold_pct, fail_on_drift=args.fail_on_drift, max_bytes=args.max_bytes, runs_base_dir=Path(args.runs_dir),
    )["exit_code"])


__all__ = ["DiffBrandsStratumTool", "main"]

if __name__ == "__main__":
    sys.exit(main())
