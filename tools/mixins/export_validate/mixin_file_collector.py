# tools/mixins/export_validate/mixin_file_collector.py
# VERSION ID: 04

import fnmatch
from pathlib import Path
from typing import Any, Dict, List, Set

from core.utils.utils_execution import get_stage_dir_name


class ValidationFileCollectorMixin:
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-31] Collects validation text, log, and direct stage ASCII report files."""

    @staticmethod
    def _add_unique_file(p: Path, collected: List[Path], seen: Set[Path]) -> None:
        if p.exists() and p.is_file():
            resolved = p.resolve()
            if resolved not in seen:
                seen.add(resolved)
                collected.append(p)

    @classmethod
    def collect_validation_files(
        cls: Any,
        run_dir: Path,
        config: Dict[str, Any],
        incl_str: str = "",
    ) -> List[Path]:
        collected: List[Path] = []
        seen: Set[Path] = set()

        cls._add_unique_file(run_dir / "dag_routing_audit.txt", collected, seen)
        for log_f in sorted(run_dir.glob("execution*.log")):
            cls._add_unique_file(log_f, collected, seen)

        exec_order = config["dag.execution_order"] if "dag.execution_order" in config else []

        if not incl_str or not incl_str.strip():
            for pat in ("*/audit_schema_*.txt", "*/audit_samples_*.txt", "*/reports/*.txt"):
                for f in sorted(run_dir.glob(pat)):
                    cls._add_unique_file(f, collected, seen)
            return collected

        stage_ids, glob_patterns = cls._parse_incl_tokens(incl_str, exec_order)
        for stg_id in sorted(stage_ids):
            stg_dir = run_dir / get_stage_dir_name(config, stg_id)
            if not stg_dir.exists():
                stg_dir = next(run_dir.glob(f"*_{stg_id}"), run_dir / stg_id)
            if stg_dir.exists():
                for f in (
                    sorted(stg_dir.glob("audit_schema_*.txt"))
                    + sorted(stg_dir.glob("audit_samples_*.txt"))
                    + sorted((stg_dir / "reports").glob("*.txt"))
                ):
                    cls._add_unique_file(f, collected, seen)

        for cand in (sorted(run_dir.rglob("*.txt")) + sorted(run_dir.rglob("*.log"))) if glob_patterns else []:
            rel_run = cand.relative_to(run_dir).as_posix()
            if any(fnmatch.fnmatch(rel_run, pat) or fnmatch.fnmatch(cand.name, pat) for pat in glob_patterns):
                cls._add_unique_file(cand, collected, seen)
        return collected
