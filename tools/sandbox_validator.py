# tools/sandbox_validator.py

import argparse
import json
import logging
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Sequence

from tools.base_tool import BaseCLITool
from tools.mixins.sandbox_validator import (
    ALL_SANDBOX_GATES,
    SandboxGisAssetsMixin,
    SandboxLakehouseSqlMixin,
)

logger = logging.getLogger(__name__)


class SandboxValidatorTool(SandboxGisAssetsMixin, SandboxLakehouseSqlMixin, BaseCLITool):
    """[REG-EXP-04] [GLOBAL-ARC-10] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Ephemeral offline 5-gate Fail-Fast commercial release validator."""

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
                        raise ValueError(
                            f"[REG-EXP-04] Unknown sandbox gate '{g}'. Allowed: {', '.join(ALL_SANDBOX_GATES)}, 1, all."
                        )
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
    ) -> Dict[str, Any]:
        if gate_id == "1a":
            return self.validate_arrow_types_zorder_and_metadata(release_dir, manifest)
        if gate_id == "1b":
            return self.validate_pyspark_delta_and_iceberg(release_dir, out_dir, manifest, sample_only=sample_only)
        if gate_id == "2":
            return self.validate_sql_dialects_and_h3_ast(release_dir)
        if gate_id == "3":
            return self.validate_notebooks_headless(release_dir, out_dir, timeout_sec=notebook_timeout_sec)
        if gate_id == "4":
            r4a = self.validate_geoparquet_11(release_dir)
            r4b = self.validate_gpkg_and_csv_gz(release_dir)
            return {"status": "PASS", "geoparquet": r4a, "gpkg_and_csv": r4b}
        if gate_id == "5":
            return self.rasterize_and_validate_svg_assets(release_dir, out_dir)
        raise ValueError(f"[REG-EXP-04] Unsupported sandbox gate '{gate_id}'.")

    def execute(  # type: ignore[override]
        self,
        release_dir: Path,
        out_dir: Path,
        report_path: Optional[Path] = None,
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
        active_gates = self._resolve_gates(gates, skip_spark=skip_spark)
        verdicts: Dict[str, Any] = {}
        if skip_spark:
            verdicts["1b"] = {"status": "SKIPPED", "reason": "--skip-spark"}

        report: Dict[str, Any] = {
            "spec_id": "REG-EXP-04",
            "release_dir": rel_dir.as_posix(),
            "out_dir": work_out.as_posix(),
            "gates_requested": active_gates,
            "sample_only": bool(sample_only),
            "skip_spark": bool(skip_spark),
            "status": "FAIL",
            "exit_code": 1,
            "gates": verdicts,
            "elapsed_s": 0.0,
        }
        current_gate = "manifest"
        try:
            manifest = self.load_release_manifest(rel_dir)
            report["catalog_version"] = str(manifest["catalog_version"])
            report["crs"] = str(manifest["crs"])
            report["manifest_files_count"] = int(manifest["files_count"])
            for gate_id in active_gates:
                current_gate = gate_id
                gt0 = time.monotonic()
                res = self._run_gate(gate_id, rel_dir, work_out, manifest, sample_only, notebook_timeout_sec)
                res["elapsed_s"] = round(time.monotonic() - gt0, 3)
                verdicts[gate_id] = res
            report["status"] = "PASS"
            report["exit_code"] = 0
            report["elapsed_s"] = round(time.monotonic() - t0, 3)
            self.atomic_write_json(final_report, report, rule_tag="[REG-EXP-04]")
        except Exception as exc:
            verdicts[current_gate] = {"status": "FAIL", "error": str(exc)}
            report["failed_gate"] = current_gate
            report["error"] = str(exc)
            report["elapsed_s"] = round(time.monotonic() - t0, 3)
            self.atomic_write_json(final_report, report, rule_tag="[REG-EXP-04]")
            logger.error("[REG-EXP-04] [GLOBAL-ARC-27] Sandbox validation failed at gate '%s': %s", current_gate, exc)
            raise RuntimeError(f"[REG-EXP-04] [GLOBAL-ARC-27] Sandbox validation failed at gate '{current_gate}': {exc}") from exc

        if json_output:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print(
                f"[REG-EXP-04] SANDBOX VALIDATION PASS | gates={','.join(active_gates)} | "
                f"elapsed={report['elapsed_s']}s | report={final_report.as_posix()}"
            )
        return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[REG-EXP-04] Offline 5-gate Fail-Fast geo-sandbox release validator.")
    parser.add_argument("--release-dir", required=True, help="Path to release_vX.Y directory to validate (read-only).")
    parser.add_argument("--out-dir", required=True, help="Writable output directory for Delta/Iceberg/PNG/report artifacts.")
    parser.add_argument("--report-path", default=None, help="Optional explicit path for sandbox_validation_report.json.")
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
        gates=args.gates,
        sample_only=bool(args.sample_only),
        skip_spark=bool(args.skip_spark),
        notebook_timeout_sec=int(args.notebook_timeout_sec),
        json_output=bool(args.json_output),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
