# tools/manage_pins.py

import argparse
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple, Union

sys.path.append(str(Path(__file__).resolve().parent.parent))

from core.utils.dag.pin_resolver import VALID_PIN_DAGS, list_all_pins, validate_pin_alias
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.mixins.manage_pins import PinBackfillMixin, PinOriginIndexMixin, PinProvenanceMixin

logger = logging.getLogger(__name__)
PINS_ASCII_MAX_BYTES: int = 4096
PINS_COMPACT_SOURCE_MAX_CHARS: int = 32


class ManagePinsTool(PinBackfillMixin, PinOriginIndexMixin, PinProvenanceMixin, BaseCLITool):
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] CLI manager for relative symlink pins under data/pins/{overture,infra,iso,exports}."""

    def _resolve_data_dir(self, data_dir: Optional[Union[str, Path]] = None) -> Path:
        if data_dir is not None and str(data_dir).strip():
            cand = Path(str(data_dir).strip())
            return cand if cand.is_absolute() else (self.root_dir / cand)
        raw_out = str(self.config["global.output_base_dir"]).strip().strip('"').strip("'")
        if not raw_out:
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Empty 'global.output_base_dir' in config.")
            raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Empty 'global.output_base_dir' in config.")
        out_p = Path(raw_out)
        return (out_p if out_p.is_absolute() else (self.root_dir / out_p)).parent

    def _resolve_pin_target(self, dag: str, target: str, data_dir: Path) -> Path:
        clean_dag = str(dag).strip().lower()
        if clean_dag not in VALID_PIN_DAGS:
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG %r.", dag)
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {dag!r} (expected one of {list(VALID_PIN_DAGS)}).")
        raw_t = str(target).strip().strip('"').strip("'")
        if not raw_t:
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Empty pin target.")
            raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Empty pin target.")
        data_root, cand_raw = data_dir.resolve(), Path(raw_t)
        if cand_raw.is_absolute():
            candidates = [cand_raw]
        elif "/" in raw_t or "\\" in raw_t or raw_t.startswith("."):
            candidates = [self.root_dir / cand_raw, data_dir / cand_raw]
        elif clean_dag == "overture":
            candidates = [data_dir / "in" / "overture" / raw_t, data_dir / "runs" / "overture" / raw_t]
        elif clean_dag == "infra":
            candidates = [data_dir / "infra" / "manifests" / "revisions" / f"{raw_t.removesuffix('.json')}.json", data_dir / "runs" / "infra" / raw_t]
        elif clean_dag == "iso":
            candidates = [data_dir / "runs" / "iso" / raw_t, data_dir / "runs" / raw_t]
        else:
            candidates = [data_dir / "runs" / "exports" / raw_t, data_dir / "exports" / raw_t]

        matched: Optional[Path] = next((c for c in candidates if c.exists() or c.is_symlink()), None)
        if matched is None:
            if cand_raw.is_absolute() and not cand_raw.resolve().is_relative_to(data_root):
                logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Target escapes data_dir confinement: '%s'.", raw_t)
                raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin target escapes data_dir confinement: '{raw_t}'.")
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin target not found for dag='%s': %r.", clean_dag, target)
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin target not found for dag='{clean_dag}': {target!r}.")
        resolved = matched.resolve()
        if not resolved.exists():
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Broken target symlink '%s'.", matched.as_posix())
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin target symlink is broken: '{matched.as_posix()}'.")
        if not resolved.is_relative_to(data_root) or resolved == data_root:
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Target escapes data_dir confinement: '%s'.", resolved.as_posix())
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin target escapes data_dir confinement: '{resolved.as_posix()}'.")
        return resolved

    def pin(self, dag: str, alias: str, target: str, force: bool = False, data_dir: Optional[Union[str, Path]] = None, build_id: Optional[str] = None, git_commit: Optional[str] = None) -> Dict[str, Any]:
        clean_dag = str(dag).strip().lower()
        clean_alias = validate_pin_alias(alias, dag_name=clean_dag)
        eff_data = self._resolve_data_dir(data_dir)
        resolved_target = self._resolve_pin_target(clean_dag, target, eff_data)
        pin_dir = eff_data / "pins" / clean_dag
        pin_path = pin_dir / clean_alias
        if (pin_path.is_symlink() or pin_path.exists()) and not force:
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin '%s/%s' already exists.", clean_dag, clean_alias)
            raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin '{clean_dag}/{clean_alias}' already exists (pass force=1 / --force).")
        if pin_path.exists() and not pin_path.is_symlink():
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Non-symlink path at '%s'.", pin_path.as_posix())
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Refusing to overwrite non-symlink path '{pin_path.as_posix()}'.")
        origin = self.resolve_pin_origin_context(clean_dag, clean_alias, resolved_target, eff_data, build_id=build_id, git_commit=git_commit)
        pin_dir.mkdir(parents=True, exist_ok=True)
        had_existing, prev_target = pin_path.is_symlink(), "-"
        if had_existing:
            prev_raw, prev_res = os.readlink(pin_path), pin_path.resolve()
            prev_target = prev_res.relative_to(eff_data.resolve()).as_posix() if prev_res.is_relative_to(eff_data.resolve()) else prev_raw
        rel_target = Path(os.path.relpath(resolved_target, pin_dir.resolve())).as_posix()
        tmp_link = pin_dir / f".{clean_alias}.tmp.{os.getpid()}"
        try:
            tmp_link.unlink(missing_ok=True)
            os.symlink(rel_target, tmp_link)
            os.replace(tmp_link, pin_path)
        except OSError as exc:
            tmp_link.unlink(missing_ok=True)
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Atomic pin failed '%s': %s", pin_path.as_posix(), exc)
            raise RuntimeError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Atomic pin creation failed '{pin_path.as_posix()}': {exc}") from exc
        origin_path, index_path = self.sync_pin_origin_and_index(eff_data, "re-pin" if had_existing else "pin", clean_dag, clean_alias, origin=origin, prev_target=prev_target)
        return {
            "action": "pin", "dag": clean_dag, "alias": clean_alias, "pin_path": pin_path.as_posix(), "raw_target": rel_target,
            "resolved_path": resolved_target.as_posix(), "target_rel": resolved_target.relative_to(eff_data.resolve()).as_posix(),
            "origin_path": origin_path.as_posix() if origin_path is not None else None, "index_path": index_path.as_posix(), "origin": origin,
        }

    def unpin(self, dag: str, alias: str, data_dir: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
        clean_dag = str(dag).strip().lower()
        clean_alias = validate_pin_alias(alias, dag_name=clean_dag)
        eff_data = self._resolve_data_dir(data_dir)
        pin_path = eff_data / "pins" / clean_dag / clean_alias
        if not pin_path.is_symlink():
            if pin_path.exists():
                logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Refusing to unpin non-symlink '%s'.", pin_path.as_posix())
                raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Refusing to unpin non-symlink path '{pin_path.as_posix()}'.")
            logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin not found '%s/%s'.", clean_dag, clean_alias)
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin not found: '{clean_dag}/{clean_alias}'.")
        prev_origin = self.read_pin_origin_metadata(eff_data, clean_dag, clean_alias)
        removed_target, prev_res = os.readlink(pin_path), pin_path.resolve()
        prev_target = prev_res.relative_to(eff_data.resolve()).as_posix() if prev_res.is_relative_to(eff_data.resolve()) else removed_target
        pin_path.unlink()
        _, index_path = self.sync_pin_origin_and_index(eff_data, "unpin", clean_dag, clean_alias, origin=prev_origin, prev_target=prev_target)
        return {"action": "unpin", "dag": clean_dag, "alias": clean_alias, "pin_path": pin_path.as_posix(), "removed_target": removed_target, "index_path": index_path.as_posix()}

    @staticmethod
    def format_pins_ascii_table(rows_data: List[Dict[str, Any]], full: bool = False, max_bytes: int = PINS_ASCII_MAX_BYTES) -> str:
        """Format pin inventory into compact Stop-Loss (<=4096 B) or full 10-column ASCII table."""
        if not rows_data:
            return "=== [TOOL-DEVEX-14] PINS ===\n(no pins registered)"
        if full:
            headers: Tuple[str, ...] = ("DAG", "Alias", "Target", "Status", "Source Run", "Build ID", "Git Commit", "Pinned At", "Lineage Chain", "Size GiB")
            rows: List[Tuple[str, ...]] = [(str(r["dag"]), str(r["alias"]), str(r["target_rel"]), str(r["status"]), str(r["source_run_id"] or "-"), str(r["build_id"] or "-"), str(r["git_commit"] or "-"), str(r["pinned_at"] or "-"), str(r["lineage_chain"]), f"{float(r['size_gib']):.4f}") for r in rows_data]
            return format_ascii_table(headers, rows)
        headers = ("DAG", "Alias", "Status", "Source Run", "Build ID", "Git Commit", "Pinned At", "Size GiB")
        c_rows: List[Tuple[str, ...]] = []
        for r in rows_data:
            src, pat = str(r["source_run_id"] or "-"), str(r["pinned_at"] or "-")
            src_c = f"{src[:18]}..{src[-12:]}" if len(src) > PINS_COMPACT_SOURCE_MAX_CHARS else src
            c_rows.append((str(r["dag"]), str(r["alias"]), str(r["status"]), src_c, str(r["build_id"] or "-"), str(r["git_commit"] or "-"), pat[:10] if pat != "-" else "-", f"{float(r['size_gib']):.4f}"))
        footer = f"💡 [TOOL-DEVEX-14] Compact view ({len(rows_data)} pins <= {max_bytes} B); pass --full (make pins full=1) or --json for Target & Lineage Chain."
        rendered, keep_n = f"{format_ascii_table(headers, c_rows)}\n{footer}", len(c_rows)
        while len(rendered.encode("utf-8")) > max_bytes and keep_n > 1:
            keep_n -= 1
            t_foot = f"💡 [TOOL-DEVEX-14] Truncated +{len(rows_data) - keep_n} pin(s) to stay <= {max_bytes} B; pass --full (make pins full=1), --dag, or --json."
            rendered = f"{format_ascii_table(headers, c_rows[:keep_n])}\n{t_foot}"
        return rendered.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore") if len(rendered.encode("utf-8")) > max_bytes else rendered

    def execute(self, action: str = "list", dag: Optional[str] = None, alias: Optional[str] = None, target: Optional[str] = None, force: bool = False, data_dir: Optional[Union[str, Path]] = None, build_id: Optional[str] = None, git_commit: Optional[str] = None, dry_run: bool = False) -> Any:
        act = str(action).strip().lower()
        if act == "pin":
            if not dag or not alias or not target:
                logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Action 'pin' requires dag, alias, and target.")
                raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Action 'pin' requires dag, alias, and target.")
            return self.pin(dag=dag, alias=alias, target=target, force=force, data_dir=data_dir, build_id=build_id, git_commit=git_commit)
        if act == "unpin":
            if not dag or not alias:
                logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Action 'unpin' requires dag and alias.")
                raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Action 'unpin' requires dag and alias.")
            return self.unpin(dag=dag, alias=alias, data_dir=data_dir)
        if act == "list":
            eff_data = self._resolve_data_dir(data_dir)
            return self.enrich_pin_rows_with_origin(eff_data, list_all_pins(eff_data, dag_name=dag))
        if act == "backfill":
            return self.backfill_pins_metadata(data_dir=data_dir, dag=dag, dry_run=dry_run)
        logger.error("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unknown manage_pins action %r.", action)
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unknown manage_pins action {action!r}.")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-14] Manage relative symlink pins under data/pins/.")
    sub = parser.add_subparsers(dest="action", required=True)
    p_pin = sub.add_parser("pin", help="Create or update a relative symlink pin.")
    p_pin.add_argument("--dag", required=True, choices=list(VALID_PIN_DAGS)); p_pin.add_argument("--alias", required=True)
    p_pin.add_argument("--target", required=True); p_pin.add_argument("--force", action="store_true")
    p_pin.add_argument("--build-id", default=None); p_pin.add_argument("--git-commit", default=None)
    p_unpin = sub.add_parser("unpin", help="Remove an existing pin symlink.")
    p_unpin.add_argument("--dag", required=True, choices=list(VALID_PIN_DAGS)); p_unpin.add_argument("--alias", required=True)
    p_list = sub.add_parser("list", help="List active and broken pins.")
    p_list.add_argument("--dag", default=None, choices=list(VALID_PIN_DAGS)); p_list.add_argument("--full", action="store_true")
    p_bf = sub.add_parser("backfill", help="Backfill missing pin_origin.json and INDEX.md from disk.")
    p_bf.add_argument("--dag", default=None, choices=list(VALID_PIN_DAGS)); p_bf.add_argument("--dry-run", action="store_true")
    for sp in (p_pin, p_unpin, p_list, p_bf):
        sp.add_argument("--data-dir", default=None)
        sp.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)
    res = ManagePinsTool().execute(
        action=args.action, dag=getattr(args, "dag", None), alias=getattr(args, "alias", None), target=getattr(args, "target", None),
        force=bool(getattr(args, "force", False)), data_dir=getattr(args, "data_dir", None), build_id=getattr(args, "build_id", None),
        git_commit=getattr(args, "git_commit", None), dry_run=bool(getattr(args, "dry_run", False)),
    )
    if args.as_json:
        print(json.dumps(res, indent=2, sort_keys=True))
    elif args.action == "list":
        print(ManagePinsTool.format_pins_ascii_table(res, full=bool(getattr(args, "full", False))))
    elif args.action == "backfill":
        mode = "DRY-RUN" if res["dry_run"] else "APPLIED"
        print(f"[TOOL-DEVEX-14] BACKFILL ({mode}) written={res['written_count']} skipped_existing={res['skipped_existing']} skipped_broken={res['skipped_broken']} index_updated={res['index_updated']}")
    else:
        print(f"[TOOL-DEVEX-14] {res['action'].upper()} {res['dag']}/{res['alias']} -> {res.get('target_rel') or res.get('removed_target')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
