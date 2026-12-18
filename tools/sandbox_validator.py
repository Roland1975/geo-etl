# tools/sandbox_validator.py

import argparse
import json
import logging
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Sequence

sys.path.append(str(Path(__file__).resolve().parent.parent))

from tools.base_tool import BaseCLITool
from tools.mixins.sandbox_validator import (
    ALL_SANDBOX_GATES,
    TEST_GUIDE_REF,
    SandboxBusinessSqlMixin,
    SandboxFlatPortalMixin,
    SandboxGisAssetsMixin,
    SandboxLakehouseSqlMixin,
    SandboxPortalOrchestratorMixin,
)

logger = logging.getLogger(__name__)


class SandboxValidatorTool(SandboxBusinessSqlMixin, SandboxFlatPortalMixin, SandboxPortalOrchestratorMixin, SandboxGisAssetsMixin, SandboxLakehouseSqlMixin, BaseCLITool):
    """[REG-EXP-04] [TOOL-DEVEX-15] [GLOBAL-ARC-10] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Ephemeral offline per-portal 5-gate Fail-Fast commercial release validator."""

    @staticmethod
    def _resolve_gates(gates_arg: Optional[str], skip_spark: bool) -> List[str]:
        if not gates_arg or gates_arg.strip().lower() == "all":
            selected = list(ALL_SANDBOX_GATES)
        else:
            selected = []
            for raw_tok in gates_arg.split(","):
                tok = raw_tok.strip().lower()
                if not tok:
                    continue
                expanded = ["1a", "1b"] if tok == "1" else [tok]
                for g in expanded:
                    if g not in ALL_SANDBOX_GATES:
                        raise ValueError(f"[REG-EXP-04] Unknown sandbox gate '{g}'. Allowed: {', '.join(ALL_SANDBOX_GATES)}, 1, all.")
                    if g not in selected:
                        selected.append(g)
        if not selected:
            raise ValueError("[REG-EXP-04] Empty sandbox gates selection.")
        if skip_spark and "1b" in selected:
            selected = [g for g in selected if g != "1b"]
        return selected

    def _run_gate(
        self,
        gate_id: str,
        release_dir: Path,
        out_dir: Path,
        manifest: Dict[str, Any],
        sample_only: bool,
        notebook_timeout_sec: int,
        portal: Optional[str] = None,
    ) -> Dict[str, Any]:
        if gate_id == "1a":
            return self.validate_arrow_types_zorder_and_metadata(release_dir, manifest, portal=portal)
        if gate_id == "1b":
            return self.validate_pyspark_delta_and_iceberg(release_dir, out_dir, manifest, sample_only=sample_only, portal=portal)
        if gate_id == "2":
            return self.validate_sql_dialects_and_h3_ast(release_dir, portal=portal)
        if gate_id == "3":
            return self.validate_notebooks_headless(release_dir, out_dir, timeout_sec=notebook_timeout_sec, portal=portal)
        if gate_id == "4":
            r4a = self.validate_geoparquet_11(release_dir, portal=portal, portal_manifest=manifest if portal else None)
            r4b = self.validate_gpkg_and_csv_gz(release_dir, portal=portal, portal_manifest=manifest if portal else None)
            if r4a.get("status") == "SKIPPED" and r4b.get("status") == "SKIPPED":
                return {"status": "SKIPPED", "reason": f"Portal '{portal}' has no GeoParquet/GPKG/CSV rollup formats", "geoparquet": r4a, "gpkg_and_csv": r4b}
            return {"status": "PASS", "geoparquet": r4a, "gpkg_and_csv": r4b}
        if gate_id == "5":
            return self.rasterize_and_validate_svg_assets(release_dir, out_dir, portal=portal, portal_manifest=manifest if portal else None)
        raise ValueError(f"[REG-EXP-04] Unsupported sandbox gate '{gate_id}'.")

    def execute(  # type: ignore[override]
        self,
        release_dir: Path,
        out_dir: Path,
        report_path: Optional[Path] = None,
        portals: Optional[str] = None,
        gates: Optional[str] = None,
        sample_only: bool = False,
        skip_spark: bool = False,
        notebook_timeout_sec: int = 180,
        json_output: bool = False,
    ) -> Dict[str, Any]:
        t0 = time.monotonic()
        rel_dir = Path(release_dir).resolve()
        work_out = Path(out_dir).resolve()
        work_out.mkdir(parents=True, exist_ok=True)
        final_report = Path(report_path).resolve() if report_path is not None else (work_out / "sandbox_validation_report.json")
        active_portals = self.resolve_portals(portals)
        active_gates = self._resolve_gates(gates, skip_spark=skip_spark)
        cmd_inv = self.build_command_inventory(rel_dir, work_out, active_portals, active_gates, sample_only, skip_spark, notebook_timeout_sec)

        report: Dict[str, Any] = {
            "spec_id": "REG-EXP-04",
            "release_dir": rel_dir.as_posix(),
            "out_dir": work_out.as_posix(),
            "portals_requested": active_portals,
            "gates_requested": active_gates,
            "sample_only": bool(sample_only),
            "skip_spark": bool(skip_spark),
            "status": "FAIL",
            "global_status": "FAIL",
            "exit_code": 1,
            "portals": {},
            "internal_qa": {},
            "gates": {},
            "command_inventory": cmd_inv,
            "test_guide_ref": TEST_GUIDE_REF,
            "elapsed_s": 0.0,
        }
        current_portal, current_gate = "root", "manifest"
        try:
            root_manifest = self.load_release_manifest(rel_dir)
            report["catalog_version"] = str(root_manifest["catalog_version"])
            report["crs"] = str(root_manifest["crs"])
            report["manifest_files_count"] = int(root_manifest["files_count"])
            for portal in active_portals:
                current_portal, current_gate = portal, "manifest"
                p_out = work_out / portal
                p_out.mkdir(parents=True, exist_ok=True)
                p_gates: Dict[str, Any] = {"1b": {"status": "SKIPPED", "reason": "--skip-spark"}} if skip_spark else {}
                report["portals"][portal] = {"status": "FAIL", "out_dir": p_out.as_posix(), "gates": p_gates}
                p_manifest = self.load_release_manifest(rel_dir, portal=portal)
                current_gate = "hygiene"
                ht0 = time.monotonic()
                hyg = self.validate_portal_hygiene_and_sealing(rel_dir, portal, root_manifest, p_manifest)
                hyg["elapsed_s"] = round(time.monotonic() - ht0, 3)
                p_gates["hygiene"] = hyg
                if portal == "datarade":
                    current_gate = "flat_portal"
                    ft0 = time.monotonic()
                    fp_res = self.validate_flat_portal_suite(rel_dir, portal, p_manifest, active_portals=active_portals)
                    fp_res["elapsed_s"] = round(time.monotonic() - ft0, 3)
                    p_gates["flat_portal"] = fp_res
                for gate_id in active_gates:
                    current_gate = gate_id
                    gt0 = time.monotonic()
                    res = self._run_gate(gate_id, rel_dir, p_out, p_manifest, sample_only, notebook_timeout_sec, portal=portal)
                    res["elapsed_s"] = round(time.monotonic() - gt0, 3)
                    p_gates[gate_id] = res
                report["portals"][portal]["status"] = "PASS"
            current_portal, current_gate = "_internal_qa", "internal_qa"
            report["internal_qa"] = self.run_internal_qa_suite(rel_dir, work_out, root_manifest, active_gates, notebook_timeout_sec)
            for gid in ("hygiene", "flat_portal", *ALL_SANDBOX_GATES):
                by_p = {p: report["portals"][p]["gates"][gid]["status"] for p in active_portals if gid in report["portals"][p]["gates"]}
                if by_p:
                    tot_el = round(sum(float(report["portals"][p]["gates"][gid].get("elapsed_s", 0.0)) for p in by_p), 3)
                    report["gates"][gid] = {"status": "SKIPPED" if all(s == "SKIPPED" for s in by_p.values()) else "PASS", "elapsed_s": tot_el, "by_portal": by_p}
            report["status"], report["global_status"], report["exit_code"] = "PASS", "PASS", 0
            report["elapsed_s"] = round(time.monotonic() - t0, 3)
            self.atomic_write_json(final_report, report, rule_tag="[REG-EXP-04]")
        except Exception as exc:
            if current_portal in report["portals"]:
                report["portals"][current_portal]["gates"][current_gate] = {"status": "FAIL", "error": str(exc)}
            report["gates"][current_gate] = {"status": "FAIL", "portal": current_portal, "error": str(exc)}
            report["failed_portal"], report["failed_gate"], report["error"] = current_portal, current_gate, str(exc)
            report["elapsed_s"] = round(time.monotonic() - t0, 3)
            self.atomic_write_json(final_report, report, rule_tag="[REG-EXP-04]")
            logger.error("[REG-EXP-04] [GLOBAL-ARC-27] Sandbox validation failed at portal '%s' gate '%s': %s", current_portal, current_gate, exc)
            raise RuntimeError(f"[REG-EXP-04] [GLOBAL-ARC-27] Sandbox validation failed at portal '{current_portal}' gate '{current_gate}': {exc}") from exc

        if json_output:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print(f"[REG-EXP-04] SANDBOX VALIDATION PASS | portals={','.join(active_portals)} | gates={','.join(active_gates)} | elapsed={report['elapsed_s']}s | report={final_report.as_posix()} | test_guide_ref={TEST_GUIDE_REF}")
            for ck, cv in cmd_inv.items():
                print(f"  [CMD] {ck}: {cv}")
        return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[REG-EXP-04] [TOOL-DEVEX-15] Offline per-portal 5-gate Fail-Fast geo-sandbox release validator.")
    parser.add_argument("--release-dir", required=True, help="Path to release_vX.Y directory to validate (read-only).")
    parser.add_argument("--out-dir", required=True, help="Writable output directory for per-portal Delta/Iceberg/PNG/report artifacts.")
    parser.add_argument("--report-path", default=None, help="Optional explicit path for sandbox_validation_report.json.")
    parser.add_argument("--portals", default="datarade", help="Comma-separated portals: datarade (default), all, snowflake, databricks, carto.")
    parser.add_argument("--gates", default="all", help="Comma-separated gates: all, 1, 1a, 1b, 2, 3, 4, 5.")
    parser.add_argument("--sample-only", action="store_true", help="Restrict Delta/PySpark round-trip to sample territories.")
    parser.add_argument("--skip-spark", action="store_true", help="Skip Gate 1b (PySpark/Delta/PyIceberg) for host smoke checks.")
    parser.add_argument("--notebook-timeout-sec", type=int, default=180, help="Per-notebook nbconvert execution timeout in seconds.")
    parser.add_argument("--json", action="store_true", dest="json_output", help="Emit full JSON report to stdout.")
    args = parser.parse_args(argv)
    SandboxValidatorTool().execute(
        release_dir=Path(args.release_dir),
        out_dir=Path(args.out_dir),
        report_path=Path(args.report_path) if args.report_path else None,
        portals=args.portals,
        gates=args.gates,
        sample_only=bool(args.sample_only),
        skip_spark=bool(args.skip_spark),
        notebook_timeout_sec=int(args.notebook_timeout_sec),
        json_output=bool(args.json_output),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
