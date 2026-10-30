# tools/export_validate.py
# VERSION ID: 03

import argparse
from pathlib import Path
import sys
from typing import Any, Dict, Optional

sys.path.append(str(Path(__file__).parent.parent))
from config.settings import load_config
from tools.utils_export_validate import (
    _parse_incl_tokens,
    collect_validation_files,
    is_subreport_file,
    resolve_validation_run_dir,
    stream_file_into_bundle,
)

__all__ = [
    "resolve_validation_run_dir",
    "_parse_incl_tokens",
    "collect_validation_files",
    "is_subreport_file",
    "stream_file_into_bundle",
    "export_validate",
]


def export_validate(
    run_override: Optional[str] = None,
    incl_str: str = "",
    runs_base_dir: Path = Path("data/runs"),
    out_dir: Path = Path("tmp"),
    config: Optional[Dict[str, Any]] = None,
) -> Path:
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-25] Consolidates run validation logs, schema/sample TXT audits,
    and Stage 99 root + 2d/3d/4d reports into tmp/validation_<run_id>.txt in pure O(1) RAM streaming.
    """
    active_cfg = config if config is not None else load_config()
    max_subreport_lines = int(active_cfg["global.export_validation_max_lines_subreports"])
    run_dir = resolve_validation_run_dir(run_override, runs_base_dir=runs_base_dir)
    files = collect_validation_files(run_dir, active_cfg, incl_str=incl_str)

    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"validation_{run_dir.name}.txt"
    filter_label = (
        incl_str.strip()
        if incl_str.strip()
        else (
            f"DEFAULT (All Schemas/Samples + Root Reports + 2d/3d/4d "
            f"[max_lines={max_subreport_lines}])"
        )
    )

    with open(out_file, "w", encoding="utf-8", buffering=1024 * 1024) as out_f:
        out_f.write("=" * 80 + "\n")
        out_f.write(f"GEO ETL VALIDATION BUNDLE — RUN: {run_dir.name}\n")
        out_f.write(f"FILTER (incl): {filter_label}\n")
        out_f.write(f"EMBEDDED FILES: {len(files)}\n")
        out_f.write("=" * 80 + "\n")

        for fpath in files:
            rel_label = (
                fpath.relative_to(run_dir).as_posix()
                if fpath.is_relative_to(run_dir)
                else fpath.name
            )
            out_f.write("\n" + "=" * 80 + "\n")
            out_f.write(f"FILE: {rel_label}\n")
            out_f.write("=" * 80 + "\n")
            stream_file_into_bundle(fpath, out_f, max_subreport_lines)

    size_bytes = out_file.stat().st_size
    size_kb = size_bytes / 1024.0
    size_str = (
        f"{size_kb / 1024.0:.2f} MB ({size_kb:.1f} KB)"
        if size_kb >= 1024.0
        else f"{size_kb:.1f} KB"
    )

    print(f"📦 Validation Run : {run_dir.as_posix()}")
    print(f"📑 Embedded Files : {len(files)}")
    for idx, fpath in enumerate(files, start=1):
        rel = (
            fpath.relative_to(run_dir).as_posix()
            if fpath.is_relative_to(run_dir)
            else fpath.name
        )
        print(f"   [{idx:03d}] {rel}")
    print(f"✅ Validation bundle exported to: {out_file.as_posix()} [{size_str}]")
    return out_file


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Export run validation artifacts into tmp/validation_<run_id>.txt"
    )
    parser.add_argument(
        "--run",
        type=str,
        default=None,
        help="Target run ID or path (defaults to latest ISO_*).",
    )
    parser.add_argument(
        "--incl",
        type=str,
        default="",
        help="Optional comma-separated stage idx/id or glob filters.",
    )
    args = parser.parse_args()
    export_validate(run_override=args.run, incl_str=args.incl)