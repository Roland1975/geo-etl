# tools/mixins/discover_sources/mixin_drop_diff_manifest.py

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

_MD5_LINE_RE = re.compile(r"^\s*([a-fA-F0-9]{32})\s+\*?(\S+)")


class DropDiffManifestMixin:
    """[TOOL-DEVEX-10] [GLOBAL-ARC-32] Reference drop inventory, 6-status diff computation & atomic JSON/MD writers."""

    @staticmethod
    def scan_reference_drop_inventory(
        ref_drop_dir: Path,
        compute_md5: bool = False,
    ) -> Dict[str, Dict[str, Dict[str, Any]]]:
        inventory: Dict[str, Dict[str, Dict[str, Any]]] = {"osm": {}, "gtfs": {}}
        if not ref_drop_dir.is_dir():
            return inventory
        osm_md5_map: Dict[str, str] = {}
        checksums_path = ref_drop_dir / "osm" / "checksums.md5"
        if checksums_path.is_file():
            for ln in checksums_path.read_text(encoding="utf-8", errors="replace").splitlines():
                m = _MD5_LINE_RE.match(ln)
                if m:
                    osm_md5_map[Path(m.group(2).strip()).name] = m.group(1).lower()
        for kind, search_dir, files in (
            ("osm", ref_drop_dir / "osm", sorted(p for p in (ref_drop_dir / "osm").glob("*.osm.pbf") if p.is_file()) if (ref_drop_dir / "osm").is_dir() else []),
            ("gtfs", ref_drop_dir / "gtfs", sorted(p for p in (ref_drop_dir / "gtfs").rglob("*.zip") if p.is_file()) if (ref_drop_dir / "gtfs").is_dir() else []),
        ):
            if not search_dir.is_dir():
                continue
            for fpath in files:
                fname = fpath.name
                if "__" not in fname:
                    continue
                src_key, upstream_name = fname.split("__", 1)
                stat = fpath.stat()
                local_md5 = osm_md5_map[fname] if (kind == "osm" and fname in osm_md5_map) else None
                if local_md5 is None and compute_md5:
                    h = hashlib.md5()
                    with fpath.open("rb") as fh:
                        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
                            h.update(chunk)
                    local_md5 = h.hexdigest().lower()
                inventory[kind][src_key] = {
                    "source_key": src_key,
                    "upstream_filename": upstream_name,
                    "rel_path": fpath.relative_to(ref_drop_dir).as_posix(),
                    "size_bytes": int(stat.st_size),
                    "mtime_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "local_md5": local_md5,
                }
        return inventory

    @staticmethod
    def compute_source_diff_status(
        discovered_sources: Sequence[Mapping[str, Any]],
        local_inventory: Mapping[str, Mapping[str, Any]],
        kind: str,
        offline: bool = False,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        enriched: List[Dict[str, Any]] = []
        seen_keys: set[str] = set()
        for src in discovered_sources:
            rec = dict(src)
            src_key = str(rec["source_key"])
            seen_keys.add(src_key)
            local = local_inventory[src_key] if src_key in local_inventory else None
            rec["local_ref_file"] = local["rel_path"] if local is not None else None
            rec["local_ref_size_bytes"] = local["size_bytes"] if local is not None else None
            rec["local_ref_md5"] = local["local_md5"] if local is not None else None
            disc_status = str(rec["discovery_status"]) if "discovery_status" in rec else "OK"
            if offline or disc_status == "OFFLINE_SKIPPED":
                rec["diff_status"] = "OFFLINE_SKIPPED"
                rec["reason"] = "offline_mode_local_present" if local is not None else "offline_mode_missing_locally"
            elif disc_status == "UNREACHABLE_SOURCE":
                rec["diff_status"] = "UNREACHABLE_SOURCE"
            elif local is None:
                rec["diff_status"] = "NEW"
                rec["reason"] = "absent_in_reference_drop"
            else:
                r_md5 = rec["remote_md5"] if "remote_md5" in rec else None
                l_md5 = local["local_md5"]
                r_size = rec["remote_size_bytes"] if "remote_size_bytes" in rec else None
                l_size = local["size_bytes"]
                r_fname = rec["upstream_filename"] if "upstream_filename" in rec else None
                l_fname = local["upstream_filename"]
                if r_md5 and l_md5:
                    if str(r_md5).lower() == str(l_md5).lower():
                        rec["diff_status"], rec["reason"] = "UNCHANGED", "md5_match"
                    else:
                        rec["diff_status"], rec["reason"] = "UPDATE_AVAILABLE", "md5_changed"
                elif r_fname and l_fname and r_fname != l_fname:
                    rec["diff_status"], rec["reason"] = "UPDATE_AVAILABLE", "upstream_filename_changed"
                elif r_size is not None and l_size is not None and int(r_size) != int(l_size):
                    rec["diff_status"], rec["reason"] = "UPDATE_AVAILABLE", "size_bytes_changed"
                else:
                    rec["diff_status"], rec["reason"] = "UNCHANGED", "filename_and_size_match"
            enriched.append(rec)
        missing_in_catalog: List[Dict[str, Any]] = []
        for src_key, local in sorted(local_inventory.items()):
            if src_key not in seen_keys:
                missing_in_catalog.append({
                    "kind": kind,
                    "source_key": src_key,
                    "rel_path": local["rel_path"],
                    "size_bytes": local["size_bytes"],
                    "diff_status": "MISSING_IN_CATALOG",
                })
        return enriched, missing_in_catalog

    @staticmethod
    def write_discovery_manifest_atomic(target_drop_dir: Path, payload: Mapping[str, Any]) -> Path:
        manifests_dir = target_drop_dir / "manifests"
        manifests_dir.mkdir(parents=True, exist_ok=True)
        out_path = manifests_dir / "discovery_manifest.json"
        tmp_path = manifests_dir / f".discovery_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")
            os.replace(tmp_path, out_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise RuntimeError(f"[TOOL-DEVEX-10] Atomic write failed for '{out_path.as_posix()}': {exc}") from exc
        return out_path

    @staticmethod
    def render_discovery_checklist_md(target_drop_dir: Path, payload: Mapping[str, Any]) -> Path:
        manifests_dir = target_drop_dir / "manifests"
        manifests_dir.mkdir(parents=True, exist_ok=True)
        out_path = manifests_dir / "discovery_checklist.md"
        tmp_path = manifests_dir / f".discovery_checklist.md.tmp.{os.getpid()}"
        summary = payload["summary"]
        osm_rows = payload["osm_sources"]
        gtfs_rows = payload["gtfs_sources"]
        missing_rows = payload["missing_in_catalog_local_files"]
        ov = payload["overture_preflight"]
        lines: List[str] = [
            f"# Sources Discovery Checklist — Drop `{payload['target_drop_id']}`",
            "",
            f"- **Generated (UTC)**: `{payload['generated_at_utc']}` | **Mode**: `{payload['mode']}` | **TOI**: `{payload['toi_slug']}`",
            f"- **Reference Drop**: `{payload['reference_drop_id']}` | **Active Countries**: `{', '.join(payload['active_countries'])}`",
            f"- **Target BBOX**: `{payload['target_bbox']}` | **Catalog**: `{payload['catalog_path']}`",
            f"- **Summary**: OSM=`{summary['osm_total']}`, GTFS=`{summary['gtfs_total']}`, UNCHANGED=`{summary['unchanged']}`, UPDATE=`{summary['update_available']}`, NEW=`{summary['new']}`, FETCHED=`{summary['fetched'] if 'fetched' in summary else 0}`, ALREADY_FETCHED=`{summary['already_fetched'] if 'already_fetched' in summary else 0}`, MISSING_IN_CATALOG=`{summary['missing_in_catalog']}`, UNREACHABLE=`{summary['unreachable_source']}`, OFFLINE=`{summary['offline_skipped']}`",
            "",
            f"## 1. OSM PBF Sources ({len(osm_rows)})",
            "",
            "| Done | source_key | country | diff_status | size_MB | target_rel_path | upstream_url |",
            "| :---: | :--- | :---: | :--- | ---: | :--- | :--- |",
        ]
        for r in osm_rows:
            box_mark = "[x]" if r["diff_status"] in ("UNCHANGED", "FETCHED", "ALREADY_FETCHED") else "[ ]"
            sz = f"{r['remote_size_bytes'] / (1024 * 1024):.1f}" if r["remote_size_bytes"] is not None else "-"
            lines.append(f"| {box_mark} | `{r['source_key']}` | `{r['country_iso2']}` | `{r['diff_status']}` | {sz} | `{r['target_rel_path']}` | {r['upstream_url'] or '-'} |")
        lines.extend([
            "",
            f"## 2. GTFS Sources ({len(gtfs_rows)})",
            "",
            "| Done | source_key | country | diff_status | size_MB | target_rel_path | upstream_url |",
            "| :---: | :--- | :---: | :--- | ---: | :--- | :--- |",
        ])
        for r in gtfs_rows:
            box_mark = "[x]" if r["diff_status"] in ("UNCHANGED", "FETCHED", "ALREADY_FETCHED") else "[ ]"
            sz = f"{r['remote_size_bytes'] / (1024 * 1024):.1f}" if r["remote_size_bytes"] is not None else "-"
            lines.append(f"| {box_mark} | `{r['source_key']}` | `{r['country_iso2']}` | `{r['diff_status']}` | {sz} | `{r['target_rel_path']}` | {r['upstream_url'] or '-'} |")
        alerts = [r for r in (*osm_rows, *gtfs_rows) if r["diff_status"] == "UNREACHABLE_SOURCE"]
        if missing_rows or alerts:
            lines.extend(["", "## 3. Alerts (`MISSING_IN_CATALOG` / `UNREACHABLE_SOURCE`)", ""])
            for m in missing_rows:
                lines.append(f"- `MISSING_IN_CATALOG` [{m['kind']}] `{m['source_key']}` -> `{m['rel_path']}`")
            for a in alerts:
                lines.append(f"- `UNREACHABLE_SOURCE` `{a['source_key']}` -> `{a['reason']}`")
        lines.extend([
            "",
            "## 4. Overture Pre-Flight",
            "",
            f"- **Target Release**: `{ov['target_release']}` | **Verdict**: `{ov['verdict']}` | **Note**: `{ov['note']}`",
            "",
            "## 5. Recommended Next Commands",
            "",
            "```bash",
            f"make sources-fetch target_drop={payload['target_drop_id']}",
            f"make infra-audit drop={payload['target_drop_id']}",
            f"make infra-prepare drop={payload['target_drop_id']}",
            "```",
            "",
        ])
        try:
            tmp_path.write_text("\n".join(lines), encoding="utf-8")
            os.replace(tmp_path, out_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise RuntimeError(f"[TOOL-DEVEX-10] Atomic write failed for '{out_path.as_posix()}': {exc}") from exc
        return out_path
