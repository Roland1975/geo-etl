#!/usr/bin/env python3
# tools/export_common_release.py

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Union

sys.path.append(str(Path(__file__).resolve().parent.parent))

from tools.base_tool import BaseCLITool
from tools.mixins.export_common_release import CommonReleaseGuardsMixin, CommonReleaseWriterMixin


class ExportCommonReleaseTool(CommonReleaseGuardsMixin, CommonReleaseWriterMixin, BaseCLITool):
    """[TOOL-DEVEX-14] [TOOL-DEVEX-17] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Exports immutable Option A common release bundle and seals release.json."""

    def _resolve_data_dir(self, data_dir: Optional[Union[str, Path]] = None) -> Path:
        if data_dir is not None and str(data_dir).strip():
            cand = Path(str(data_dir).strip())
            return cand if cand.is_absolute() else (self.root_dir / cand)
        raw_out = str(self.config["global.output_base_dir"]).strip().strip('"').strip("'")
        if not raw_out:
            raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Empty 'global.output_base_dir' in config.")
        out_p = Path(raw_out)
        return (out_p if out_p.is_absolute() else (self.root_dir / out_p)).parent

    def export_release(
        self,
        release_id: str,
        build_id: Optional[str] = None,
        data_dir: Optional[Union[str, Path]] = None,
        dry_run: bool = False,
        allow_dirty: bool = False,
    ) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] [TOOL-DEVEX-17] [GLOBAL-ARC-27] Validates RELEASE pin, ensures SSOT snapshot, writes Option A bundle, and seals release.json."""
        eff_data = self._resolve_data_dir(data_dir)
        clean_id, _rel_dir, manifest_path, release_doc, resolved_targets = self.validate_release_pin_and_targets(release_id, eff_data)
        git_state = self.resolve_git_and_build_state(build_id=build_id, dry_run=dry_run, allow_dirty=allow_dirty)
        resolved_bid = str(git_state["build_id"])
        exports_dir = resolved_targets["exports"]
        _release_dir, collected = self.collect_option_a_sources(clean_id, exports_dir, self.root_dir)
        summary = self.compute_catalog_and_exports_summary(collected, exports_dir)
        ssot_info = self.ensure_ssot_snapshot(
            build_id=resolved_bid,
            git_commit=str(git_state["git_commit"]),
            is_dirty=bool(git_state["git_dirty"]),
            data_dir=eff_data,
            dry_run=dry_run,
            allow_dirty=allow_dirty,
        )
        manifest = self.build_common_manifest(
            release_id=clean_id,
            build_id=resolved_bid,
            git_state=git_state,
            release_doc=release_doc,
            ssot_info=ssot_info,
            collected=collected,
            summary=summary,
        )
        seal_fields: Dict[str, str] = {
            "ssot_build_id": resolved_bid,
            "ssot_snapshot_rel": str(ssot_info["snapshot_rel"]),
            "ssot_bundle_sha256": str(ssot_info["bundle_sha256"]),
            "common_export_rel": f"common/{clean_id}_{resolved_bid}",
            "common_bundle_sha256": str(manifest["bundle_sha256"]),
        }
        # Pre-check release.json seal compatibility BEFORE materializing data/common/ to prevent orphan bundles.
        self.seal_release_manifest_atomic(manifest_path, release_doc, seal_fields, dry_run=True)
        bundle_res = self.materialize_common_bundle_atomic(
            data_dir=eff_data,
            release_id=clean_id,
            build_id=resolved_bid,
            collected=collected,
            manifest=manifest,
            dry_run=dry_run,
        )
        seal_res = self.seal_release_manifest_atomic(manifest_path, release_doc, seal_fields, dry_run=dry_run)
        return {
            "status": bundle_res["status"],
            "release_id": clean_id,
            "build_id": resolved_bid,
            "dry_run": bool(dry_run),
            "common_export_rel": bundle_res["common_export_rel"],
            "target_dir": bundle_res["target_dir"],
            "bundle_sha256": bundle_res["bundle_sha256"],
            "ssot_status": ssot_info["status"],
            "ssot_snapshot_rel": ssot_info["snapshot_rel"],
            "ssot_bundle_sha256": ssot_info["bundle_sha256"],
            "seal_status": seal_res["status"],
            "release_manifest_path": seal_res["manifest_path"],
            "seal_fields": seal_fields,
            "origin_dag": manifest.get("origin_dag"),
            "change_reason": manifest.get("change_reason"),
            "manifest": bundle_res["manifest"],
        }

    def execute(
        self,
        release_id: str,
        build_id: Optional[str] = None,
        data_dir: Optional[Union[str, Path]] = None,
        dry_run: bool = False,
        allow_dirty: bool = False,
        as_json: bool = False,
    ) -> int:
        """[TOOL-DEVEX-14] Runs export_release and prints concise human summary or deterministic JSON."""
        res = self.export_release(
            release_id=release_id,
            build_id=build_id,
            data_dir=data_dir,
            dry_run=dry_run,
            allow_dirty=allow_dirty,
        )
        if as_json:
            print(json.dumps(res, indent=2, sort_keys=True))
            return 0
        m = res["manifest"]
        tag = {
            "exported": "✅ [COMMON EXPORTED]",
            "already_exported": "⏭️ [COMMON ALREADY EXPORTED]",
            "dry_run": "🧪 [COMMON DRY-RUN]",
        }[res["status"]]
        orig_s = f", origin={m['origin_dag']}" if m.get("origin_dag") else ""
        print(
            f"{tag} {res['release_id']}_{res['build_id']} "
            f"({m['file_count']} files, {m['total_bytes']} B, sha256={res['bundle_sha256'][:12]}, "
            f"ssot={res['ssot_status']}:{res['ssot_bundle_sha256'][:12]}, seal={res['seal_status']}{orig_s}) "
            f"-> {res['target_dir']}"
        )
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="[TOOL-DEVEX-14] Export immutable Option A common release bundle under data/common/ and seal data/pins/{release}/release.json."
    )
    parser.add_argument("--release", required=True, type=str, help="Official RELEASE pin id (e.g., v1.03 or v1.03.01).")
    parser.add_argument("--build-id", type=str, default=None, help="Explicit build_id (overrides HEAD subject and GEO_ETL_BUILD_ID).")
    parser.add_argument("--data-dir", type=str, default=None, help="Base data directory (default: parent of global.output_base_dir).")
    parser.add_argument("--root-dir", type=str, default=None, help="Repository root directory (default: geo-etl repo root).")
    parser.add_argument("--dry-run", action="store_true", help="Validate pin, Option A payload, SSOT, and seal without writing to disk.")
    parser.add_argument("--allow-dirty", action="store_true", help="Allow running on a dirty Git tree (never writes SSOT snapshot on dirty tree).")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Emit deterministic sorted-key JSON output.")
    args = parser.parse_args(argv)
    try:
        root_p = Path(args.root_dir) if args.root_dir else Path(__file__).resolve().parent.parent
        return ExportCommonReleaseTool(root_dir=root_p).execute(
            release_id=args.release,
            build_id=args.build_id,
            data_dir=args.data_dir,
            dry_run=bool(args.dry_run),
            allow_dirty=bool(args.allow_dirty),
            as_json=bool(args.as_json),
        )
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
