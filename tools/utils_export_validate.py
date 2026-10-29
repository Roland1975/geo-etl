# tools/utils_export_validate.py
# VERSION ID: 02

import fnmatch
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from core.utils.utils_execution import get_stage_dir_name
from tools.utils_toggle_aliases import _normalize_execution_order, parse_aliases


def resolve_validation_run_dir(
    run_override: Optional[str] = None,
    runs_base_dir: Path = Path("data/runs")
) -> Path:
    """
    [TOOL-DEVEX-01] & [GLOBAL-ARC-27] Resolves target ISO_* run directory for validation export.
    """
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
        reverse=True
    )
    if not candidates:
        raise FileNotFoundError(
            f"[GLOBAL-ARC-27] No 'ISO_*' run directories found in '{runs_base_dir.as_posix()}'."
        )
    return candidates[0]


def _parse_incl_tokens(
    incl_str: str,
    execution_order: List[Any]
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
    incl_str: str = ""
) -> List[Path]:
    """
    [TOOL-DEVEX-01] Collects validation text and log files from run_dir according to incl_str.
    Always places dag_routing_audit.txt and execution_*.log at the top.
    """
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
    reduce_dir_name = get_stage_dir_name(config, "reduce_res8_reports")
    reduce_dir = run_dir / reduce_dir_name
    if not reduce_dir.exists():
        reduce_dir = next(run_dir.glob("*_reduce_res8_reports"), run_dir / "reduce_res8_reports")

    if not incl_str or not incl_str.strip():
        for pat in ("*/audit_schema_*.txt", "*/audit_samples_*.txt"):
            for f in sorted(run_dir.glob(pat)):
                _add(f)
        if reduce_dir.exists():
            for f in sorted(reduce_dir.glob("00_datamart_res8_cube_summary_res*.txt")):
                _add(f)
            for f in sorted(reduce_dir.glob("report_*.txt")):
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
            elif stg_id in ("build_isochrones", "polyfill_isochrones", "smooth_isochrones"):
                for f in sorted(reduce_dir.glob("report_isochrones_res*.txt")):
                    _add(f)
            else:
                for f in sorted(reduce_dir.glob(f"report_{stg_id}*.txt")):
                    _add(f)

    if glob_patterns:
        all_candidates = sorted(run_dir.rglob("*.txt")) + sorted(run_dir.rglob("*.log"))
        for cand in all_candidates:
            rel_run = cand.relative_to(run_dir).as_posix()
            rel_red = cand.relative_to(reduce_dir).as_posix() if (reduce_dir.exists() and cand.is_relative_to(reduce_dir)) else ""
            if any(
                fnmatch.fnmatch(rel_run, pat)
                or fnmatch.fnmatch(cand.name, pat)
                or (rel_red and fnmatch.fnmatch(rel_red, pat))
                for pat in glob_patterns
            ):
                _add(cand)

    return collected