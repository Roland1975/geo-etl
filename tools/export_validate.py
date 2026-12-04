# tools/export_validate.py

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config.settings import load_config
from tools.base_tool import BaseCLITool
from tools.mixins.export_validate import (
    ValidationBundleWriterMixin,
    ValidationFileCollectorMixin,
    ValidationRunResolverMixin,
)


class ExportValidateTool(
    ValidationBundleWriterMixin,
    ValidationFileCollectorMixin,
    ValidationRunResolverMixin,
    BaseCLITool,
):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-25] OOP Streaming validation bundle exporter."""

    def execute(
        self,
        run_override: Optional[str] = None,
        incl_str: str = "",
        runs_base_dir: Path = Path("data/runs"),
        out_dir: Path = Path("tmp"),
        dag_name: Optional[str] = None,
    ) -> Path:
        max_sub_lines = int(self.config["global.export_validation_max_lines_subreports"])
        if max_sub_lines < 0:
            raise ValueError(
                f"[TOOL-DEVEX-01] [GLOBAL-ARC-27] global.export_validation_max_lines_subreports must be >= 0, got {max_sub_lines}."
            )
        run_dir = self.resolve_validation_run_dir(
            run_override, runs_base_dir=runs_base_dir, dag_name=dag_name, config=self.config
        )
        files = self.collect_validation_files(run_dir, self.config, incl_str=incl_str, dag_name=dag_name)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"validation_{run_dir.name}.txt"
        flt_label = (
            incl_str.strip()
            if incl_str.strip()
            else f"DEFAULT (All Schemas/Samples + Root Reports + 2d/3d/4d [max_lines={max_sub_lines}])"
        )
        with open(out_file, "w", encoding="utf-8", buffering=1024 * 1024) as out_f:
            out_f.write("=" * 80 + f"\nGEO ETL VALIDATION BUNDLE — RUN: {run_dir.name}\n")
            out_f.write(f"FILTER (incl): {flt_label}\nEMBEDDED FILES: {len(files)}\n" + "=" * 80 + "\n")
            for fpath in files:
                rel = fpath.relative_to(run_dir).as_posix() if fpath.is_relative_to(run_dir) else fpath.name
                out_f.write("\n" + "=" * 80 + f"\nFILE: {rel}\n" + "=" * 80 + "\n")
                self.stream_file_into_bundle(fpath, out_f, max_sub_lines)

        size_kb = out_file.stat().st_size / 1024.0
        size_str = f"{size_kb / 1024.0:.2f} MB ({size_kb:.1f} KB)" if size_kb >= 1024.0 else f"{size_kb:.1f} KB"
        print(f"📦 Validation Run : {run_dir.as_posix()}\n📑 Embedded Files : {len(files)}")
        print(f"✅ Validation bundle exported to: {out_file.as_posix()} [{size_str}]")
        return out_file


resolve_validation_run_dir = ExportValidateTool.resolve_validation_run_dir
_parse_incl_tokens = ExportValidateTool._parse_incl_tokens
collect_validation_files = ExportValidateTool.collect_validation_files
is_subreport_file = ExportValidateTool.is_subreport_file
stream_file_into_bundle = ExportValidateTool.stream_file_into_bundle


def export_validate(
    run_override: Optional[str] = None,
    incl_str: str = "",
    runs_base_dir: Path = Path("data/runs"),
    out_dir: Path = Path("tmp"),
    config: Optional[Dict[str, Any]] = None,
    dag_name: Optional[str] = None,
) -> Path:
    active_cfg = config if config is not None else load_config(dag_name=dag_name)
    return ExportValidateTool(config=active_cfg).execute(
        run_override=run_override,
        incl_str=incl_str,
        runs_base_dir=runs_base_dir,
        out_dir=out_dir,
        dag_name=dag_name,
    )


__all__ = [
    "ExportValidateTool",
    "resolve_validation_run_dir",
    "_parse_incl_tokens",
    "collect_validation_files",
    "is_subreport_file",
    "stream_file_into_bundle",
    "export_validate",
]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export run validation artifacts into tmp/validation_<run_id>.txt")
    parser.add_argument("--run", type=str, default=None)
    parser.add_argument("--dag", type=str, default=None)
    parser.add_argument("--incl", type=str, default="")
    args = parser.parse_args()
    export_validate(run_override=args.run, incl_str=args.incl, dag_name=args.dag)