# tools/mixins/manage_pins/mixin_pin_backfill.py

from datetime import datetime
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from core.utils.dag.pin_resolver import list_all_pins

logger = logging.getLogger(__name__)

_PIN_META_DIRNAME = "_meta"
_PIN_ORIGIN_FILENAME = "pin_origin.json"
_PIN_INDEX_FILENAME = "INDEX.md"
_PIN_HISTORY_START = "<!-- >>> [PIN_HISTORY_START] -->"
_PIN_HISTORY_END = "<!-- <<< [PIN_HISTORY_END] -->"
_PIN_INDEX_TZ = ZoneInfo("Europe/Brussels")


class PinBackfillMixin:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Idempotently backfills pin_origin.json and INDEX.md from disk."""

    def extract_disk_provenance(
        self: Any, dag: str, alias: str, pin_path: Path, resolved_target: Path, data_dir: Path,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] Extracts strict historical provenance from on-disk manifests and symlink lstat."""
        raw_source_run_id, manifest_bid, manifest_git = self.extract_target_manifest_provenance(dag, resolved_target, data_dir)
        ctx = f"backfill {dag}/{alias} -> {resolved_target.name}"
        source_run_id = self.validate_provenance_field("source_run_id", raw_source_run_id, context=ctx)
        build_id = self.validate_provenance_field("build_id", manifest_bid, context=ctx)
        git_commit = self.validate_provenance_field("git_commit", manifest_git, context=ctx)
        pinned_at = datetime.fromtimestamp(os.lstat(pin_path).st_mtime, _PIN_INDEX_TZ).isoformat(timespec="seconds")
        target_rel = resolved_target.relative_to(data_dir.resolve()).as_posix()
        return {
            "alias": alias, "dag": dag, "source_run_id": source_run_id,
            "build_id": build_id, "git_commit": git_commit,
            "pinned_at": pinned_at, "target_rel": target_rel,
        }

    def rebuild_pin_index_for_backfill(
        self: Any, data_dir: Path, backfilled_origins: List[Dict[str, Any]],
    ) -> Path:
        """[TOOL-DEVEX-14] Rebuilds data/pins/INDEX.md with idempotent backfill history rows and in-place legacy repair."""
        eff_data = Path(data_dir)
        index_path = eff_data / "pins" / _PIN_INDEX_FILENAME
        history_rows: List[str] = []
        existing_backfill_idx: Dict[Tuple[str, str, str], int] = {}
        if index_path.is_file():
            try:
                existing_text = index_path.read_text(encoding="utf-8")
                if _PIN_HISTORY_START in existing_text and _PIN_HISTORY_END in existing_text:
                    block = existing_text.split(_PIN_HISTORY_START, 1)[1].split(_PIN_HISTORY_END, 1)[0]
                    for line in block.splitlines():
                        stripped = line.strip()
                        if not stripped.startswith("|") or stripped.startswith("| Timestamp ") or stripped.startswith("| :---"):
                            continue
                        row_idx = len(history_rows)
                        history_rows.append(stripped)
                        cells = [c.strip() for c in stripped.strip("|").split("|")]
                        if len(cells) >= 8 and cells[1] == "backfill":
                            existing_backfill_idx[(cells[2], cells[3], cells[4])] = row_idx
            except OSError as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable INDEX.md '%s': %s", index_path.as_posix(), exc)

        for origin in backfilled_origins:
            key = (str(origin["dag"]), str(origin["alias"]), str(origin["source_run_id"]))
            new_line = (
                f"| {origin['pinned_at']} | backfill | {origin['dag']} | {origin['alias']} | "
                f"{origin['source_run_id']} | {origin['build_id']} | {origin['git_commit']} | - |"
            )
            if key in existing_backfill_idx:
                prev_idx = existing_backfill_idx[key]
                prev_cells = [c.strip() for c in history_rows[prev_idx].strip("|").split("|")]
                if len(prev_cells) >= 8 and (
                    not self.is_valid_provenance_value(prev_cells[5])
                    or not self.is_valid_provenance_value(prev_cells[6])
                ):
                    history_rows[prev_idx] = new_line
                continue
            existing_backfill_idx[key] = len(history_rows)
            history_rows.append(new_line)

        current_rows = self.enrich_pin_rows_with_origin(eff_data, list_all_pins(eff_data))
        lines: List[str] = [
            "# Data Lake Pins Index", "", "## Current Pins", "",
            "| DAG | Alias | Status | Source Run | Build ID | Git Commit | Pinned At | Target |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for r in current_rows:
            lines.append(
                f"| {r['dag']} | {r['alias']} | {r['status']} | {r['source_run_id'] or '-'} | "
                f"{r['build_id'] or '-'} | {r['git_commit'] or '-'} | {r['pinned_at'] or '-'} | {r['target_rel']} |"
            )
        lines.extend([
            "", "## History", "", _PIN_HISTORY_START,
            "| Timestamp | Action | DAG | Alias | Source Run | Build ID | Git Commit | Previous Target |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            *history_rows, _PIN_HISTORY_END, "",
        ])
        self.atomic_write_text(index_path, "\n".join(lines), rule_tag="[TOOL-DEVEX-14]")
        return index_path

    def backfill_pins_metadata(
        self: Any, data_dir: Optional[Union[str, Path]] = None, dag: Optional[str] = None, dry_run: bool = False,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] Backfills missing pin_origin.json files and INDEX.md without modifying any symlink."""
        eff_data = self._resolve_data_dir(data_dir)
        pins_root = eff_data / "pins"
        index_path = pins_root / _PIN_INDEX_FILENAME
        written_origins: List[Dict[str, Any]] = []
        items: List[Dict[str, Any]] = []
        skipped_existing, skipped_broken = 0, 0

        for row in list_all_pins(eff_data, dag_name=dag):
            row_dag, row_alias = str(row["dag"]), str(row["alias"])
            if row["status"] != "OK":
                skipped_broken += 1
                logger.warning("WARN [TOOL-DEVEX-14] Skipping BROKEN pin '%s/%s' -> '%s'.", row_dag, row_alias, row["raw_target"])
                items.append({"dag": row_dag, "alias": row_alias, "status": "skipped_broken", "raw_target": row["raw_target"]})
                continue
            existing_meta = self.read_pin_origin_metadata(eff_data, row_dag, row_alias)
            if (
                existing_meta is not None
                and self.is_valid_provenance_value(existing_meta["source_run_id"] if "source_run_id" in existing_meta else None)
                and self.is_valid_provenance_value(existing_meta["build_id"] if "build_id" in existing_meta else None)
                and self.is_valid_provenance_value(existing_meta["git_commit"] if "git_commit" in existing_meta else None)
            ):
                skipped_existing += 1
                items.append({"dag": row_dag, "alias": row_alias, "status": "skipped_existing"})
                continue
            origin = self.extract_disk_provenance(row_dag, row_alias, Path(row["pin_path"]), Path(row["resolved_path"]), eff_data)
            origin_path = pins_root / _PIN_META_DIRNAME / row_dag / row_alias / _PIN_ORIGIN_FILENAME
            if not dry_run:
                self.atomic_write_json(origin_path, origin, rule_tag="[TOOL-DEVEX-14]")
            written_origins.append(origin)
            items.append({
                "dag": row_dag, "alias": row_alias, "status": "would_write" if dry_run else "written",
                "origin_path": origin_path.as_posix(), "source_run_id": origin["source_run_id"],
                "build_id": origin["build_id"], "git_commit": origin["git_commit"],
                "pinned_at": origin["pinned_at"], "target_rel": origin["target_rel"],
            })

        index_updated = False
        if not dry_run and (written_origins or not index_path.is_file()):
            self.rebuild_pin_index_for_backfill(eff_data, written_origins)
            index_updated = True
        return {
            "action": "backfill", "dry_run": bool(dry_run), "written_count": len(written_origins),
            "skipped_existing": skipped_existing, "skipped_broken": skipped_broken,
            "index_updated": index_updated, "index_path": index_path.as_posix(), "items": items,
        }
