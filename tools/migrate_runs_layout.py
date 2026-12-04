# tools/migrate_runs_layout.py

import argparse
import json
import logging
import os
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Optional, Union

sys.path.append(str(Path(__file__).resolve().parent.parent))

from core.utils.utils_dag_routing import get_dag_run_dir, infer_run_dag, list_registered_dags
from tools.base_tool import BaseCLITool

logger = logging.getLogger(__name__)


class MigrateRunsLayoutTool(BaseCLITool):
    """
    [TOOL-DEVEX-06], [GLOBAL-ARC-52] & [GLOBAL-ARC-27] Idempotent N-DAG disk migration tool
    moving flat Time Capsule runs ('data/runs/<RUN_ID>') into canonical partitioned directories
    ('data/runs/<dag>/<RUN_ID>') via atomic os.replace with Fail-Fast collision protection.
    """

    def _resolve_runs_base(self, runs_base_dir: Optional[Union[str, Path]]) -> Path:
        if runs_base_dir is not None and str(runs_base_dir).strip():
            raw_path = Path(str(runs_base_dir).strip())
        else:
            raw_path = Path(str(self.config["global.output_base_dir"]).strip().strip('"').strip("'"))
        return raw_path if raw_path.is_absolute() else (self.root_dir / raw_path)

    def _scan_layout(self, base: Path) -> Dict[str, Any]:
        if not base.is_dir():
            raise FileNotFoundError(
                f"[TOOL-DEVEX-06] [GLOBAL-ARC-52] [GLOBAL-ARC-27] Runs base directory not found: '{base.as_posix()}'."
            )
        registered_dags = list_registered_dags(self.config)
        registered_set = set(registered_dags)
        already_partitioned: Dict[str, int] = {d: 0 for d in registered_dags}
        counts_by_dag: Dict[str, int] = {d: 0 for d in registered_dags}
        planned_moves: List[Dict[str, str]] = []
        collisions: List[Dict[str, str]] = []
        stray_paths: List[Path] = []
        ignored: List[str] = []

        for d_name in registered_dags:
            dag_dir = base / d_name
            if dag_dir.is_dir():
                for sub in sorted(dag_dir.iterdir(), key=lambda p: p.name):
                    if sub.is_dir() and infer_run_dag(self.config, sub.name) == d_name:
                        already_partitioned[d_name] += 1

        for entry in sorted(base.iterdir(), key=lambda p: p.name):
            if entry.name in registered_set and entry.is_dir() and not entry.is_symlink():
                continue
            if entry.is_dir():
                dag_name = infer_run_dag(self.config, entry.name)
                if dag_name is not None:
                    dst = get_dag_run_dir(self.config, dag_name, entry.name, runs_base_dir=base)
                    rec = {"dag": dag_name, "run_id": entry.name, "src": entry.as_posix(), "dst": dst.as_posix()}
                    if dst.exists() or dst.is_symlink():
                        collisions.append(rec)
                    else:
                        planned_moves.append(rec)
                        counts_by_dag[dag_name] += 1
                elif entry.name.startswith("run_") and not entry.is_symlink():
                    stray_paths.append(entry)
                else:
                    ignored.append(entry.as_posix())
            else:
                ignored.append(entry.as_posix())

        return {
            "already_partitioned": already_partitioned,
            "counts_by_dag": counts_by_dag,
            "planned_moves": planned_moves,
            "collisions": collisions,
            "stray_paths": stray_paths,
            "ignored": ignored,
        }

    def execute(
        self,
        runs_base_dir: Optional[Union[str, Path]] = None,
        dry_run: bool = False,
        clean_strays: bool = False,
    ) -> Dict[str, Any]:
        base = self._resolve_runs_base(runs_base_dir)
        scan = self._scan_layout(base)
        collisions: List[Dict[str, str]] = scan["collisions"]
        if collisions:
            summary = ", ".join(f"{c['src']} -> {c['dst']}" for c in collisions)
            raise FileExistsError(
                f"[TOOL-DEVEX-06] [GLOBAL-ARC-52] [GLOBAL-ARC-27] Runs layout migration collision(s) detected "
                f"(no overwrite performed): {summary}"
            )

        planned_moves: List[Dict[str, str]] = scan["planned_moves"]
        stray_paths: List[Path] = scan["stray_paths"]
        report: Dict[str, Any] = {
            "mode": "dry_run" if dry_run else "apply",
            "runs_base_dir": base.as_posix(),
            "planned_moves": planned_moves,
            "moved": [],
            "strays": [p.as_posix() for p in stray_paths],
            "purged_strays": [],
            "ignored": scan["ignored"],
            "already_partitioned": scan["already_partitioned"],
            "counts_by_dag": scan["counts_by_dag"],
        }
        if dry_run:
            return report

        moved: List[Dict[str, str]] = []
        for item in planned_moves:
            src, dst = Path(item["src"]), Path(item["dst"])
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists() or dst.is_symlink():
                raise FileExistsError(
                    f"[TOOL-DEVEX-06] [GLOBAL-ARC-52] [GLOBAL-ARC-27] Runs layout migration collision detected "
                    f"before os.replace (no overwrite performed): '{src.as_posix()}' -> '{dst.as_posix()}'."
                )
            try:
                os.replace(src, dst)
            except OSError as exc:
                logger.error("[TOOL-DEVEX-06] [GLOBAL-ARC-27] Failed atomic move '%s' -> '%s': %s", src.as_posix(), dst.as_posix(), exc)
                raise RuntimeError(
                    f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Atomic os.replace failed for '{src.as_posix()}' -> '{dst.as_posix()}': {exc}"
                ) from exc
            moved.append(item)
        report["moved"] = moved

        purged_strays: List[str] = []
        if clean_strays:
            base_resolved = base.resolve()
            for stray in stray_paths:
                if stray.parent.resolve() == base_resolved and stray.name.startswith("run_") and stray.is_dir() and not stray.is_symlink():
                    try:
                        shutil.rmtree(stray)
                    except OSError as exc:
                        logger.error("[TOOL-DEVEX-06] [GLOBAL-ARC-27] Failed to purge stray '%s': %s", stray.as_posix(), exc)
                        raise RuntimeError(
                            f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Failed to purge stray directory '{stray.as_posix()}': {exc}"
                        ) from exc
                    purged_strays.append(stray.as_posix())
        report["purged_strays"] = purged_strays
        return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Idempotent N-DAG migration of flat data/runs/<RUN_ID> capsules into data/runs/<dag>/<RUN_ID>."
    )
    parser.add_argument("--runs-dir", default=None, help="Target runs base directory (defaults to global.output_base_dir)")
    parser.add_argument("--dry-run", action="store_true", help="Preview planned moves and stray directories without disk mutation")
    parser.add_argument("--clean-strays", action="store_true", help="Purge top-level non-DAG 'run_*' stray directories")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit full structured JSON report")
    args = parser.parse_args(argv)

    report = MigrateRunsLayoutTool().execute(
        runs_base_dir=args.runs_dir,
        dry_run=args.dry_run,
        clean_strays=args.clean_strays,
    )
    if args.as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"=== [TOOL-DEVEX-06] RUNS LAYOUT MIGRATION ({report['mode'].upper()}) ===")
        print(f"Base dir            : {report['runs_base_dir']}")
        print(f"Already partitioned : {report['already_partitioned']}")
        print(f"Planned moves       : {len(report['planned_moves'])} ({report['counts_by_dag']})")
        print(f"Moved               : {len(report['moved'])}")
        print(f"Strays detected     : {len(report['strays'])} | Purged: {len(report['purged_strays'])}")
        print(f"Ignored entries     : {len(report['ignored'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
