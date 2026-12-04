# tools/mixins/prepare_infra_sources/mixin_infra_sources_status.py

from datetime import datetime
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core.utils.config.infra_prepared_resolver import load_infra_prepared_manifest, resolve_active_infra_prepared_dir
from core.utils.stats.stats_ascii_formatter import format_ascii_table

_RAW_DROP_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class InfraSourcesStatusMixin:
    """[GLOBAL-ARC-32] [TOOL-DEVEX-03] Atomic infra_prepared_manifest.json persistence, active symlink & ASCII status."""

    @staticmethod
    def resolve_latest_raw_drop_id(
        drops_dir: Path,
        drop_override: Optional[str] = None,
        rule_tag: str = "[GLOBAL-ARC-32]",
    ) -> str:
        if drop_override is not None and str(drop_override).strip():
            return str(drop_override).strip()
        if not drops_dir.is_dir():
            raise FileNotFoundError(f"{rule_tag} Raw drops directory not found: '{drops_dir.as_posix()}'.")
        valid_names: List[str] = []
        for entry in drops_dir.iterdir():
            if not entry.is_dir() or not _RAW_DROP_DATE_RE.fullmatch(entry.name):
                continue
            try:
                datetime.strptime(entry.name, "%Y-%m-%d")
            except ValueError:
                continue
            valid_names.append(entry.name)
        if not valid_names:
            raise FileNotFoundError(f"{rule_tag} No valid YYYY-MM-DD raw drop found under '{drops_dir.as_posix()}'.")
        return max(valid_names)

    @staticmethod
    def write_infra_prepared_manifest_and_symlink(out_dir: Path, base_dir: Path, payload: Dict[str, Any]) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = out_dir / "infra_prepared_manifest.json"
        tmp_manifest = out_dir / f".infra_prepared_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_manifest.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_manifest, manifest_path)
        except Exception as exc:
            tmp_manifest.unlink(missing_ok=True)
            raise RuntimeError(f"[GLOBAL-ARC-32] Failed writing infra prepared manifest '{manifest_path.as_posix()}': {exc}") from exc

        active_link = base_dir / "active"
        tmp_link = base_dir / f".active.tmp.{os.getpid()}"
        tmp_link.unlink(missing_ok=True)
        try:
            os.symlink(out_dir.name, tmp_link)
            os.replace(tmp_link, active_link)
        except Exception as exc:
            tmp_link.unlink(missing_ok=True)
            raise RuntimeError(f"[GLOBAL-ARC-32] Failed updating active infra prepared symlink '{active_link.as_posix()}': {exc}") from exc
        return manifest_path

    @staticmethod
    def render_infra_prepared_status(config: Mapping[str, Any], drop_override: Optional[str] = None) -> str:
        prep_dir = resolve_active_infra_prepared_dir(config, drop_override=drop_override)
        manifest = load_infra_prepared_manifest(config, drop_override=drop_override)
        if prep_dir is None or manifest is None:
            raise FileNotFoundError(
                f"[GLOBAL-ARC-32] [TOOL-DEVEX-03] No compiled infra prepared manifest found (drop_override={drop_override})."
            )
        base_dir = Path(str(config["global.infra_prepared_dir"]).strip().strip('"').strip("'"))
        active_link = base_dir / "active"
        symlink_target = os.readlink(active_link) if active_link.is_symlink() else "NONE"
        norm_sources = manifest["normalized_gtfs_sources"]
        excl_sources = manifest["excluded_sources"]
        stats = manifest["stats"]
        pbf_mb = round(float(stats["pbf_size_bytes"]) / (1024 * 1024), 2)
        rows: List[Tuple[str, ...]] = [
            ("schema_version", str(manifest["schema_version"])),
            ("drop_id", str(manifest["drop_id"])),
            ("active_symlink", f"active -> {symlink_target}"),
            ("bbox", ", ".join(str(x) for x in manifest["bbox"])),
            ("elected_reference_date", str(manifest["elected_reference_date"])),
            ("elected_slots", ", ".join(str(s) for s in manifest["elected_slots"])),
            ("osm_pbf_size_mb", f"{pbf_mb:.2f} MiB"),
            ("pbf_output_sha256", str(manifest["pbf_output_sha256"])[:16] + "..."),
            ("osm_included_count", str(len(manifest["pbf_inputs_sha256"]))),
            ("gtfs_normalized_sources", f"{len(norm_sources)} ({', '.join(sorted(norm_sources.keys()))})"),
            ("excluded_sources", f"{len(excl_sources)} ({', '.join(e['source_key'] + ':' + e['reason'] for e in excl_sources)})"),
        ]
        header = f"=== INFRA PREPARED SOURCES STATUS ({manifest['drop_id']}) [GLOBAL-ARC-32] ==="
        return f"{header}\n{format_ascii_table(('Metric', 'Value'), rows)}"
