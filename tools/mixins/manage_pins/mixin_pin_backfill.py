# tools/mixins/manage_pins/mixin_pin_backfill.py

from datetime import datetime
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union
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
        """[TOOL-DEVEX-14] Extracts historical provenance solely from on-disk manifests and symlink lstat."""
        source_run_id, build_id, git_commit = resolved_target.name, "unknown", "unknown"
        if resolved_target.is_file() and resolved_target.suffix == ".json":
            source_run_id = resolved_target.stem
            try:
                doc = json.loads(resolved_target.read_text(encoding="utf-8"))
                if isinstance(doc, dict):
                    prod = str(doc["producer_run_id"] or "").strip() if "producer_run_id" in doc else ""
                    source_run_id = prod or source_run_id
                    build_id = (str(doc["build_id"] or "").strip() if "build_id" in doc else "") or "unknown"
                    git_commit = (str(doc["git_commit"] or "").strip() if "git_commit" in doc else "") or "unknown"
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable JSON pin target '%s': %s", resolved_target.as_posix(), exc)
        elif resolved_target.is_dir() and (resolved_target / "lineage_manifest.json").is_file():
            manifest_path = resolved_target / "lineage_manifest.json"
            try:
                doc = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(doc, dict):
                    run_id = str(doc["run_id"] or "").strip() if "run_id" in doc else ""
                    source_run_id = run_id or source_run_id
                    build_id = (str(doc["build_id"] or "").strip() if "build_id" in doc else "") or "unknown"
                    git_commit = (str(doc["git_commit"] or "").strip() if "git_commit" in doc else "") or "unknown"
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable lineage_manifest '%s': %s", manifest_path.as_posix(), exc)
        elif resolved_target.is_dir() and dag == "overture":
            b_vals: List[str] = []
            g_vals: List[str] = []
            for mp in sorted(resolved_target.glob("*/dataset_manifest.json")):
                try:
                    doc = json.loads(mp.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    logger.warning("WARN [TOOL-DEVEX-14] Unreadable dataset_manifest '%s': %s", mp.as_posix(), exc)
                    b_vals.append("")
                    g_vals.append("")
                    continue
                b_vals.append(str(doc["build_id"] or "").strip() if (isinstance(doc, dict) and "build_id" in doc) else "")
                g_vals.append(str(doc["git_commit"] or "").strip() if (isinstance(doc, dict) and "git_commit" in doc) else "")
            if b_vals and all(b_vals) and len(set(b_vals)) == 1:
                build_id = b_vals[0]
            if g_vals and all(g_vals) and len(set(g_vals)) == 1:
                git_commit = g_vals[0]

        pinned_at = datetime.fromtimestamp(os.lstat(pin_path).st_mtime, _PIN_INDEX_TZ).isoformat(timespec="seconds")
        target_rel = resolved_target.relative_to(data_dir.resolve()).as_posix()
        return {
            "alias": alias, "dag": dag, "source_run_id": source_run_id,
            "build_id": build_id or "unknown", "git_commit": git_commit or "unknown",
            "pinned_at": pinned_at, "target_rel": target_rel,
        }

    def rebuild_pin_index_for_backfill(
        self: Any, data_dir: Path, backfilled_origins: List[Dict[str, Any]],
    ) -> Path:
        """[TOOL-DEVEX-14] Rebuilds data/pins/INDEX.md with idempotent backfill history rows."""
        eff_data = Path(data_dir)
        index_path = eff_data / "pins" / _PIN_INDEX_FILENAME
        history_rows: List[str] = []
        existing_keys: Set[Tuple[str, str, str]] = set()
        if index_path.is_file():
            try:
                existing_text = index_path.read_text(encoding="utf-8")
                if _PIN_HISTORY_START in existing_text and _PIN_HISTORY_END in existing_text:
                    block = existing_text.split(_PIN_HISTORY_START, 1)[1].split(_PIN_HISTORY_END, 1)[0]
                    for line in block.splitlines():
                        stripped = line.strip()
                        if not stripped.startswith("|") or stripped.startswith("| Timestamp ") or stripped.startswith("| :---"):
                            continue
                        history_rows.append(stripped)
                        cells = [c.strip() for c in stripped.strip("|").split("|")]
                        if len(cells) >= 8 and cells[1] == "backfill":
                            existing_keys.add((cells[2], cells[3], cells[4]))
            except OSError as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable INDEX.md '%s': %s", index_path.as_posix(), exc)

        for origin in backfilled_origins:
            key = (str(origin["dag"]), str(origin["alias"]), str(origin["source_run_id"]))
            if key in existing_keys:
                continue
            existing_keys.add(key)
            history_rows.append(
                f"| {origin['pinned_at']} | backfill | {origin['dag']} | {origin['alias']} | "
                f"{origin['source_run_id']} | {origin['build_id']} | {origin['git_commit']} | - |"
            )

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
            if self.read_pin_origin_metadata(eff_data, row_dag, row_alias) is not None:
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
