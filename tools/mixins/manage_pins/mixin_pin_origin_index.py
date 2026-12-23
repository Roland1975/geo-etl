# tools/mixins/manage_pins/mixin_pin_origin_index.py

from datetime import datetime
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from core.utils.dag.pin_resolver import (
    BETA_ID_RE,
    LATEST_LINK_NAME,
    PIN_DAG_KEYS,
    RELEASE_ID_RE,
    RELEASE_MANIFEST_FILENAME,
    list_all_pins,
)
from core.utils.utils_stats import format_ascii_table

logger = logging.getLogger(__name__)

PIN_INDEX_FILENAME = "INDEX.md"
PIN_HISTORY_START = "<!-- >>> [PIN_HISTORY_START] -->"
PIN_HISTORY_END = "<!-- <<< [PIN_HISTORY_END] -->"
PIN_INDEX_TZ = ZoneInfo("Europe/Brussels")
PINS_ASCII_MAX_BYTES: int = 4096
PINS_COMPACT_SOURCE_MAX_CHARS: int = 32


class PinOriginIndexMixin:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Manages release.json reads, latest symlink, INDEX.md, and ASCII tables."""

    @staticmethod
    def read_release_manifest(data_dir: Path, release_id: str) -> Optional[Dict[str, Any]]:
        """[TOOL-DEVEX-14] Reads data/pins/<release_id>/release.json if present and valid."""
        manifest_path = Path(data_dir) / "pins" / release_id / RELEASE_MANIFEST_FILENAME
        if not manifest_path.is_file():
            return None
        try:
            doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("WARN [TOOL-DEVEX-14] Unreadable release.json '%s': %s", manifest_path.as_posix(), exc)
            return None
        if not isinstance(doc, dict):
            logger.warning("WARN [TOOL-DEVEX-14] Invalid non-dict release.json '%s'.", manifest_path.as_posix())
            return None
        return doc

    def sync_latest_symlink(self: Any, data_dir: Path) -> Optional[str]:
        """[TOOL-DEVEX-14] Atomically points data/pins/latest to the highest official RELEASE (never to a BETA)."""
        pins_root = Path(data_dir) / "pins"
        latest_link = pins_root / LATEST_LINK_NAME
        latest_id: Optional[str] = self.resolve_latest_release_id(data_dir)
        if latest_id is None:
            if latest_link.is_symlink():
                latest_link.unlink()
            return None
        pins_root.mkdir(parents=True, exist_ok=True)
        tmp_link = pins_root / f".{LATEST_LINK_NAME}.tmp.{os.getpid()}"
        try:
            tmp_link.unlink(missing_ok=True)
            os.symlink(latest_id, tmp_link)
            os.replace(tmp_link, latest_link)
        except OSError as exc:
            tmp_link.unlink(missing_ok=True)
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Atomic latest symlink failed: %s", exc)
            raise RuntimeError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Atomic latest symlink failed: {exc}") from exc
        return latest_id

    def rebuild_pins_index(self: Any, data_dir: Path, event: Optional[Dict[str, Any]] = None) -> Path:
        """[TOOL-DEVEX-14] Atomically rebuilds 4-section data/pins/INDEX.md with idempotent PIN_HISTORY_START/END log."""
        eff_data = Path(data_dir)
        pins_root = eff_data / "pins"
        pins_root.mkdir(parents=True, exist_ok=True)
        index_path = pins_root / PIN_INDEX_FILENAME
        history_rows: List[str] = []
        if index_path.is_file():
            try:
                existing_text = index_path.read_text(encoding="utf-8")
                if PIN_HISTORY_START in existing_text and PIN_HISTORY_END in existing_text:
                    block = existing_text.split(PIN_HISTORY_START, 1)[1].split(PIN_HISTORY_END, 1)[0]
                    for line in block.splitlines():
                        stripped = line.strip()
                        if not stripped.startswith("|") or stripped.startswith("| Timestamp ") or stripped.startswith("| :---"):
                            continue
                        history_rows.append(stripped)
            except OSError as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable INDEX.md '%s': %s", index_path.as_posix(), exc)

        if event is not None:
            ev_ts = str(event.get("timestamp") or datetime.now(PIN_INDEX_TZ).isoformat(timespec="seconds")).strip()
            ev_act = str(event.get("action") or "pin").strip()
            ev_scope = str(event.get("scope") or "-").strip()
            ev_tgt = str(event.get("target_id") or "-").strip()
            ev_st = str(event.get("status") or "-").strip()
            ev_bld = str(event.get("build_id") or "-").strip()
            ev_git = str(event.get("git_commit") or "-").strip()
            ev_det = str(event.get("details") or "-").strip()
            skip_dup = False
            if ev_act == "re-pin":
                for prev_line in reversed(history_rows):
                    cells = [c.strip() for c in prev_line.strip("|").split("|")]
                    if len(cells) >= 8 and cells[2] == ev_scope and cells[3] == ev_tgt:
                        if cells[1] == ev_act and cells[4] == ev_st and cells[5] == ev_bld and cells[6] == ev_git and cells[7] == ev_det:
                            skip_dup = True
                        break
            if not skip_dup:
                history_rows.append(f"| {ev_ts} | {ev_act} | {ev_scope} | {ev_tgt} | {ev_st} | {ev_bld} | {ev_git} | {ev_det} |")

        latest_id = self.resolve_latest_release_id(eff_data)
        rel_entries: List[Tuple[Tuple[int, int, int], str]] = []
        beta_rows: List[str] = []
        for entry in sorted(pins_root.iterdir(), key=lambda p: p.name, reverse=True):
            if entry.is_symlink() or not entry.is_dir():
                continue
            if RELEASE_ID_RE.match(entry.name):
                doc = self.read_release_manifest(eff_data, entry.name) or {}
                ptrs = ",".join(d for d in PIN_DAG_KEYS if (entry / d).is_symlink()) or "-"
                parts = entry.name[1:].split(".")
                ver_key = (int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) > 2 else 0)
                rel_entries.append((
                    ver_key,
                    f"| {entry.name} | {'YES' if entry.name == latest_id else 'NO'} | {doc.get('parent') or '-'} | "
                    f"{doc.get('promotion_mode') or '-'} | {doc.get('origin_dag') or '-'} | {doc.get('build_id') or '-'} | "
                    f"{doc.get('git_commit') or '-'} | {doc.get('created_at') or '-'} | {ptrs} |",
                ))
            elif BETA_ID_RE.match(entry.name):
                doc = self.read_release_manifest(eff_data, entry.name) or {}
                own_s = ",".join(doc.get("own") or []) or "-"
                raw_inh = doc.get("inherited")
                inh_d: Dict[str, Any] = raw_inh if isinstance(raw_inh, dict) else {}
                inh_s = ",".join(f"{k}<-{v}" for k, v in inh_d.items()) or "-"
                beta_rows.append(
                    f"| {entry.name} | {doc.get('parent') or '-'} | {own_s} | {inh_s} | "
                    f"{doc.get('build_id') or '-'} | {doc.get('git_commit') or '-'} | {doc.get('created_at') or '-'} |"
                )
        rel_entries.sort(key=lambda item: item[0], reverse=True)
        rel_rows = [row for _, row in rel_entries]

        sent_rows = [
            f"| {r['alias']} | {r['status']} | {r['source_run_id'] or '-'} | {r['build_id'] or '-'} | {r['git_commit'] or '-'} | {r['target_rel']} |"
            for r in list_all_pins(eff_data, include_betas=False)
            if r["kind"] == "sentinel"
        ]
        lines: List[str] = [
            "# Data Lake Pins Index", "",
            "## Official Releases", "",
            "| Release | Latest | Parent | Mode | Origin | Build ID | Git Commit | Created At | Pointers |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            *(rel_rows or ["| (none) | - | - | - | - | - | - | - | - |"]), "",
            "## Active Betas", "",
            "| Beta | Parent | Own | Inherited | Build ID | Git Commit | Created At |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            *(beta_rows or ["| (none) | - | - | - | - | - | - |"]), "",
            "## Sentinels", "",
            "| Sentinel | Status | Source Run | Build ID | Git Commit | Target |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
            *(sent_rows or ["| (none) | - | - | - | - | - |"]), "",
            "## History", "",
            PIN_HISTORY_START,
            "| Timestamp | Action | Scope | Target | Status | Build ID | Git Commit | Details |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            *history_rows,
            PIN_HISTORY_END, "",
        ]
        self.atomic_write_text(index_path, "\n".join(lines), rule_tag="[TOOL-DEVEX-14]")
        return index_path

    @staticmethod
    def format_pins_ascii_table(
        rows_data: List[Dict[str, Any]],
        full: bool = False,
        max_bytes: int = PINS_ASCII_MAX_BYTES,
    ) -> str:
        """[TOOL-DEVEX-14] Formats pin inventory into compact Stop-Loss (<=4096 B) or full ASCII table."""
        if not rows_data:
            return "=== [TOOL-DEVEX-14] PINS ===\n(no pins registered)"
        if full:
            headers: Tuple[str, ...] = ("Release", "DAG", "Alias", "Status", "Own", "Origin", "Target", "Source Run", "Build ID", "Git Commit", "Pinned At", "Lineage Chain", "Size GiB")
            f_rows: List[Tuple[str, ...]] = []
            for r in rows_data:
                rel_lbl = f"{r['release_id']}*" if r.get("is_latest") else str(r.get("release_id") or "-")
                f_rows.append((
                    rel_lbl, str(r["dag"]), str(r["alias"]), str(r["status"]), str(r.get("ownership") or "-"),
                    str(r.get("origin_dag") or "-"), str(r["target_rel"]), str(r.get("source_run_id") or "-"), str(r.get("build_id") or "-"),
                    str(r.get("git_commit") or "-"), str(r.get("pinned_at") or "-"), str(r["lineage_chain"]), f"{float(r['size_gib']):.4f}",
                ))
            return format_ascii_table(headers, f_rows)
        headers = ("Release", "DAG", "Alias", "Status", "Origin", "Source Run", "Build ID", "Git Commit", "Size GiB")
        c_rows: List[Tuple[str, ...]] = []
        for r in rows_data:
            rel_lbl = f"{r['release_id']}*" if r.get("is_latest") else str(r.get("release_id") or "-")
            src = str(r.get("source_run_id") or "-")
            src_c = f"{src[:18]}..{src[-12:]}" if len(src) > PINS_COMPACT_SOURCE_MAX_CHARS else src
            c_rows.append((
                rel_lbl, str(r["dag"]), str(r["alias"]), str(r["status"]), str(r.get("origin_dag") or "-"), src_c,
                str(r.get("build_id") or "-"), str(r.get("git_commit") or "-"), f"{float(r['size_gib']):.4f}",
            ))
        footer = f"💡 [TOOL-DEVEX-14] Compact view ({len(rows_data)} pins <= {max_bytes} B); pass --full (make pins full=1) or --json for Target & Lineage Chain."
        rendered, keep_n = f"{format_ascii_table(headers, c_rows)}\n{footer}", len(c_rows)
        while len(rendered.encode("utf-8")) > max_bytes and keep_n > 1:
            keep_n -= 1
            t_foot = f"💡 [TOOL-DEVEX-14] Truncated +{len(rows_data) - keep_n} pin(s) to stay <= {max_bytes} B; pass --full (make pins full=1), --release, --dag, or --json."
            rendered = f"{format_ascii_table(headers, c_rows[:keep_n])}\n{t_foot}"
        return rendered.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore") if len(rendered.encode("utf-8")) > max_bytes else rendered
