# tools/mixins/manage_pins/mixin_pin_origin_index.py

from datetime import datetime
import json
import logging
from pathlib import Path
import subprocess
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from core.utils.dag.pin_resolver import list_all_pins

logger = logging.getLogger(__name__)

PIN_META_DIRNAME = "_meta"
PIN_ORIGIN_FILENAME = "pin_origin.json"
PIN_INDEX_FILENAME = "INDEX.md"
PIN_HISTORY_START = "<!-- >>> [PIN_HISTORY_START] -->"
PIN_HISTORY_END = "<!-- <<< [PIN_HISTORY_END] -->"
PIN_INDEX_TZ = ZoneInfo("Europe/Brussels")
_ORIGIN_FIELDS: Tuple[str, ...] = ("source_run_id", "build_id", "git_commit", "pinned_at")


class PinOriginIndexMixin:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Manages per-pin origin metadata under data/pins/_meta/ and data/pins/INDEX.md."""

    def resolve_pin_origin_context(
        self: Any,
        dag: str,
        alias: str,
        resolved_target: Path,
        data_dir: Path,
        build_id: Optional[str] = None,
        git_commit: Optional[str] = None,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] Resolves provenance metadata for a pinned target without mutating the target itself."""
        source_run_id = resolved_target.name
        if resolved_target.is_file() and resolved_target.suffix == ".json":
            source_run_id = resolved_target.stem
            try:
                doc = json.loads(resolved_target.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and "producer_run_id" in doc:
                    prod_id = str(doc["producer_run_id"] or "").strip()
                    if prod_id:
                        source_run_id = prod_id
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable JSON pin target '%s': %s", resolved_target.as_posix(), exc)

        eff_build_id = str(build_id).strip() if (build_id is not None and str(build_id).strip()) else ""
        if not eff_build_id:
            try:
                eff_build_id = str(self.get_current_build_id()).strip()
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unable to resolve current build_id: %s", exc)
                eff_build_id = ""
        if not eff_build_id:
            eff_build_id = "unknown"

        eff_git_commit = str(git_commit).strip() if (git_commit is not None and str(git_commit).strip()) else ""
        if not eff_git_commit:
            try:
                proc = subprocess.run(
                    ["git", "rev-parse", "--short", "HEAD"],
                    cwd=str(self.root_dir),
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    eff_git_commit = proc.stdout.strip()
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unable to resolve git commit: %s", exc)
        if not eff_git_commit:
            eff_git_commit = "unknown"

        pinned_at = datetime.now(PIN_INDEX_TZ).isoformat(timespec="seconds")
        target_rel = resolved_target.relative_to(data_dir.resolve()).as_posix()
        return {
            "alias": alias,
            "dag": dag,
            "source_run_id": source_run_id,
            "build_id": eff_build_id,
            "git_commit": eff_git_commit,
            "pinned_at": pinned_at,
            "target_rel": target_rel,
        }

    @staticmethod
    def read_pin_origin_metadata(data_dir: Path, dag: str, alias: str) -> Optional[Dict[str, Any]]:
        """[TOOL-DEVEX-14] Reads data/pins/_meta/<dag>/<alias>/pin_origin.json if present and valid."""
        origin_path = Path(data_dir) / "pins" / PIN_META_DIRNAME / dag / alias / PIN_ORIGIN_FILENAME
        if not origin_path.is_file():
            return None
        try:
            doc = json.loads(origin_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("WARN [TOOL-DEVEX-14] Unreadable pin_origin.json '%s': %s", origin_path.as_posix(), exc)
            return None
        if not isinstance(doc, dict):
            logger.warning("WARN [TOOL-DEVEX-14] Invalid non-dict pin_origin.json '%s'.", origin_path.as_posix())
            return None
        return doc

    def enrich_pin_rows_with_origin(self: Any, data_dir: Path, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """[TOOL-DEVEX-14] Enriches list_all_pins rows with origin metadata without mutating input dicts."""
        enriched_rows: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            meta = self.read_pin_origin_metadata(data_dir, str(row["dag"]), str(row["alias"]))
            for field in _ORIGIN_FIELDS:
                raw_val = meta[field] if (isinstance(meta, dict) and field in meta) else None
                item[field] = str(raw_val).strip() if (raw_val is not None and str(raw_val).strip()) else None
            enriched_rows.append(item)
        return enriched_rows

    def sync_pin_origin_and_index(
        self: Any,
        data_dir: Path,
        action: str,
        dag: str,
        alias: str,
        origin: Optional[Dict[str, Any]] = None,
        prev_target: str = "-",
    ) -> Tuple[Optional[Path], Path]:
        """[TOOL-DEVEX-14] Atomically updates pin_origin.json and rebuilds data/pins/INDEX.md with idempotent history."""
        eff_data = Path(data_dir)
        pins_root = eff_data / "pins"
        origin_dir = pins_root / PIN_META_DIRNAME / dag / alias
        origin_path = origin_dir / PIN_ORIGIN_FILENAME
        written_origin: Optional[Path] = None

        if action in ("pin", "re-pin") and origin is not None:
            self.atomic_write_json(origin_path, origin, rule_tag="[TOOL-DEVEX-14]")
            written_origin = origin_path
        elif action == "unpin":
            origin_path.unlink(missing_ok=True)
            if origin_dir.is_dir() and not any(origin_dir.iterdir()):
                origin_dir.rmdir()

        index_path = pins_root / PIN_INDEX_FILENAME
        history_rows: List[str] = []
        if index_path.is_file():
            try:
                existing_text = index_path.read_text(encoding="utf-8")
                if PIN_HISTORY_START in existing_text and PIN_HISTORY_END in existing_text:
                    block = existing_text.split(PIN_HISTORY_START, 1)[1].split(PIN_HISTORY_END, 1)[0]
                    for line in block.splitlines():
                        stripped = line.strip()
                        if not stripped.startswith("|"):
                            continue
                        if stripped.startswith("| Timestamp ") or stripped.startswith("| :---"):
                            continue
                        history_rows.append(stripped)
            except OSError as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable INDEX.md '%s': %s", index_path.as_posix(), exc)

        now_ts = datetime.now(PIN_INDEX_TZ).isoformat(timespec="seconds")
        ev_ts = now_ts if action == "unpin" else (str(origin["pinned_at"]).strip() if (origin and "pinned_at" in origin and origin["pinned_at"]) else now_ts)
        ev_src = str(origin["source_run_id"]).strip() if (origin and "source_run_id" in origin and origin["source_run_id"]) else "-"
        ev_bld = str(origin["build_id"]).strip() if (origin and "build_id" in origin and origin["build_id"]) else "-"
        ev_git = str(origin["git_commit"]).strip() if (origin and "git_commit" in origin and origin["git_commit"]) else "-"
        ev_prev = str(prev_target).strip() or "-"
        ev_target_rel = str(origin["target_rel"]).strip() if (origin and "target_rel" in origin and origin["target_rel"]) else ""

        skip_dup = False
        if action == "re-pin" and ev_target_rel and ev_prev == ev_target_rel:
            for prev_line in reversed(history_rows):
                cells = [c.strip() for c in prev_line.strip("|").split("|")]
                if len(cells) >= 8 and cells[2] == dag and cells[3] == alias:
                    if cells[1] == action and cells[4] == ev_src and cells[5] == ev_bld and cells[6] == ev_git:
                        skip_dup = True
                    break
        if not skip_dup:
            history_rows.append(f"| {ev_ts} | {action} | {dag} | {alias} | {ev_src} | {ev_bld} | {ev_git} | {ev_prev} |")

        current_rows = self.enrich_pin_rows_with_origin(eff_data, list_all_pins(eff_data))
        lines: List[str] = [
            "# Data Lake Pins Index",
            "",
            "## Current Pins",
            "",
            "| DAG | Alias | Status | Source Run | Build ID | Git Commit | Pinned At | Target |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for r in current_rows:
            lines.append(
                f"| {r['dag']} | {r['alias']} | {r['status']} | {r['source_run_id'] or '-'} | "
                f"{r['build_id'] or '-'} | {r['git_commit'] or '-'} | {r['pinned_at'] or '-'} | {r['target_rel']} |"
            )
        lines.extend([
            "",
            "## History",
            "",
            PIN_HISTORY_START,
            "| Timestamp | Action | DAG | Alias | Source Run | Build ID | Git Commit | Previous Target |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            *history_rows,
            PIN_HISTORY_END,
            "",
        ])
        self.atomic_write_text(index_path, "\n".join(lines), rule_tag="[TOOL-DEVEX-14]")
        return written_origin, index_path
