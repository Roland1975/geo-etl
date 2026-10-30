# tools/utils_export_validate.py
# VERSION ID: 03

import fnmatch
import itertools
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, TextIO, Tuple

from core.utils.utils_execution import get_stage_dir_name
from tools.utils_toggle_aliases import _normalize_execution_order, parse_aliases

SUBREPORT_DIRS: Tuple[str, ...] = ("2d", "3d", "4d")


def is_subreport_file(fpath: Path) -> bool:
    """[TOOL-DEVEX-01] Returns True if the file resides in a 2d/, 3d/, or 4d/ subreport directory."""
    return fpath.parent.name in SUBREPORT_DIRS


def stream_file_into_bundle(src_file: Path, out_f: TextIO, max_subreport_lines: int) -> None:
    """[TOOL-DEVEX-01] Streams src_file into out_f in pure O(1) RAM using itertools.islice for subreports."""
    with open(src_file, "r", encoding="utf-8", errors="replace") as in_f:
        if is_subreport_file(src_file) and max_subreport_lines > 0:
            lines_written = 0
            last_line = "\n"
            for line in itertools.islice(in_f, max_subreport_lines):
                out_f.write(line)
                last_line = line
                lines_written += 1
            if lines_written > 0 and not last_line.endswith("\n"):
                out_f.write("\n")
            if next(in_f, None) is not None:
                out_f.write(
                    f"\n... [TRUNCATED AT {lines_written} LINES "
                    f"(config: export_validation_max_lines_subreports={max_subreport_lines})] ...\n"
                )
        else:
            last_line = "\n"
            for line in in_f:
                out_f.write(line)
                last_line = line
            if not last_line.endswith("\n"):
                out_f.write("\n")


def resolve_validation_run_dir(
    run_override: Optional[str] = None,
    runs_base_dir: Path = Path("data/runs"),
) -> Path:
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Resolves target ISO_* run directory for validation export."""
    if run_override and run_override.strip():
        raw = run_override.strip()
        cand_direct = Path(raw)
        if cand_direct.exists() and cand_direct.is_dir():
            return cand_direct
        cand_in_runs = runs_base_dir / raw
        if cand_in_runs.exists() and cand_in_runs.is_dir():
            return cand_in_runs
        raise FileNotFoundError(
            f"[GLOBAL-ARC-27] Specified run directory '{raw}' not found in '{runs_base_dir.as_posix()}'."
        )

    if not runs_base_dir.exists() or not runs_base_dir.is_dir():
        raise FileNotFoundError(
            f"[GLOBAL-ARC-27] Runs directory does not exist: '{runs_base_dir.as_posix()}'."
        )

    candidates = sorted(
        [d for d in runs_base_dir.glob("ISO_*") if d.is_dir()],
        key=lambda p: (p.name, p.stat().st_mtime),
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError(
            f"[GLOBAL-ARC-27] No 'ISO_*' run directories found in '{runs_base_dir.as_posix()}'."
        )
    return candidates[0]


def _parse_incl_tokens(
    incl_str: str,
    execution_order: List[Any],
) -> Tuple[Set[str], List[str]]:
    normalized = _normalize_execution_order(execution_order)
    valid_ids = {dag_id for _, dag_id in normalized}
    idx_set = {str(idx) for idx, _ in normalized}
    stage_ids: Set[str] = set()
    glob_patterns: List[str] = []

    for raw_tok in incl_str.split(","):
        tok = raw_tok.strip()
        if not tok:
            continue
        is_range = "-" in tok and all(p.strip().isdigit() for p in tok.split("-", 1))
        if tok in idx_set or tok in valid_ids or is_range:
            stage_ids.update(parse_aliases(tok, execution_order))
        else:
            glob_patterns.append(tok)
    return stage_ids, glob_patterns


def collect_validation_files(
    run_dir: Path,
    config: Dict[str, Any],
    incl_str: str = "",
) -> List[Path]:
    """[TOOL-DEVEX-01] Collects validation text, log, root report, and 2d/3d/4d subreport files."""
    collected: List[Path] = []
    seen: Set[Path] = set()

    def _add(p: Path) -> None:
        resolved = p.resolve()
        if p.exists() and p.is_file() and resolved not in seen:
            seen.add(resolved)
            collected.append(p)

    _add(run_dir / "dag_routing_audit.txt")
    for log_f in sorted(run_dir.glob("execution*.log")):
        _add(log_f)

    exec_order = config["dag.execution_order"] if "dag.execution_order" in config else []
    reduce_dir = run_dir / get_stage_dir_name(config, "reduce_res8_reports")
    if not reduce_dir.exists():
        reduce_dir = next(run_dir.glob("*_reduce_res8_reports"), run_dir / "reduce_res8_reports")

    if not incl_str or not incl_str.strip():
        for pat in ("*/audit_schema_*.txt", "*/audit_samples_*.txt"):
            for f in sorted(run_dir.glob(pat)):
                _add(f)
        if reduce_dir.exists():
            for f in sorted(reduce_dir.glob("00_datamart_res8_cube_summary_res*.txt")) + sorted(reduce_dir.glob("report_*.txt")):
                _add(f)
            for sub in SUBREPORT_DIRS:
                for f in sorted((reduce_dir / sub).glob("*.txt")):
                    _add(f)
        return collected

    stage_ids, glob_patterns = _parse_incl_tokens(incl_str, exec_order)
    for stg_id in sorted(stage_ids):
        stg_dir = run_dir / get_stage_dir_name(config, stg_id)
        if not stg_dir.exists():
            stg_dir = next(run_dir.glob(f"*_{stg_id}"), run_dir / stg_id)
        if stg_dir.exists():
            for f in sorted(stg_dir.glob("audit_schema_*.txt")) + sorted(stg_dir.glob("audit_samples_*.txt")):
                _add(f)
        if reduce_dir.exists():
            if stg_id in ("reduce_res8_reports", "map_res8_cube"):
                for f in sorted(reduce_dir.glob("00_datamart_res8_cube_summary_res*.txt")) + sorted(reduce_dir.glob("report_*.txt")):
                    _add(f)
                for sub in SUBREPORT_DIRS:
                    for f in sorted((reduce_dir / sub).glob("*.txt")):
                        _add(f)
            elif stg_id in ("build_isochrones", "polyfill_isochrones", "smooth_isochrones"):
                for f in sorted(reduce_dir.glob("report_isochrones_res*.txt")):
                    _add(f)
            else:
                for f in sorted(reduce_dir.glob(f"report_{stg_id}*.txt")):
                    _add(f)

    for cand in (sorted(run_dir.rglob("*.txt")) + sorted(run_dir.rglob("*.log"))) if glob_patterns else []:
        rel_run = cand.relative_to(run_dir).as_posix()
        rel_red = cand.relative_to(reduce_dir).as_posix() if (reduce_dir.exists() and cand.is_relative_to(reduce_dir)) else ""
        if any(fnmatch.fnmatch(rel_run, pat) or fnmatch.fnmatch(cand.name, pat) or (rel_red and fnmatch.fnmatch(rel_red, pat)) for pat in glob_patterns):
            _add(cand)
    return collected