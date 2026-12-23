# tools/manage_pins.py

import argparse, json, logging, os, shutil, sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from zoneinfo import ZoneInfo

sys.path.append(str(Path(__file__).resolve().parent.parent))

from core.utils.dag.pin_resolver import (
    BETA_ID_RE, PATCH_RELEASE_ID_RE, PIN_DAG_KEYS, RELEASE_ID_RE, RELEASE_MANIFEST_FILENAME,
    RELEASE_SCHEMA_VERSION, SENTINELS_DIRNAME, VALID_PIN_DAGS, list_all_pins, validate_pin_alias,
)
from tools.base_tool import BaseCLITool
from tools.mixins.manage_pins import (
    ORIGIN_TO_PATCH_MODE, PATCH_CASCADE_OWN_DAGS, PATCH_ORIGIN_DAGS, PROMOTION_MODES,
    PinOriginIndexMixin, PinProvenanceMixin, PinReleaseGuardMixin,
)

logger = logging.getLogger(__name__)
_PIN_TZ = ZoneInfo("Europe/Brussels")


class ManagePinsTool(PinReleaseGuardMixin, PinOriginIndexMixin, PinProvenanceMixin, BaseCLITool):
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Git-like CLI manager for data/pins/{release}/release.json, latest, and sentinels/."""

    def _resolve_data_dir(self, data_dir: Optional[Union[str, Path]] = None) -> Path:
        if data_dir is not None and str(data_dir).strip():
            cand = Path(str(data_dir).strip())
            return cand if cand.is_absolute() else (self.root_dir / cand)
        raw_out = str(self.config["global.output_base_dir"]).strip().strip('"').strip("'")
        if not raw_out: raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Empty 'global.output_base_dir' in config.")
        out_p = Path(raw_out)
        return (out_p if out_p.is_absolute() else (self.root_dir / out_p)).parent

    def _resolve_pin_target(self, dag: str, target: str, data_dir: Path) -> Path:
        clean_dag = str(dag).strip().lower()
        if clean_dag not in VALID_PIN_DAGS: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid pin DAG {dag!r} (expected one of {list(VALID_PIN_DAGS)}).")
        raw_t = str(target).strip().strip('"').strip("'")
        if not raw_t: raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Empty pin target.")
        data_root, cand_raw = data_dir.resolve(), Path(raw_t)
        dag_cands: Dict[str, List[Path]] = {
            "overture_raw": [data_dir / "in" / "overture" / raw_t],
            "overture": [data_dir / "runs" / "overture" / raw_t, data_dir / "in" / "overture" / raw_t],
            "infra": [data_dir / "infra" / "manifests" / "revisions" / f"{raw_t.removesuffix('.json')}.json", data_dir / "runs" / "infra" / raw_t],
            "iso": [data_dir / "runs" / "iso" / raw_t, data_dir / "runs" / raw_t],
            "exports": [data_dir / "runs" / "exports" / raw_t, data_dir / "exports" / raw_t],
        }
        candidates = [cand_raw] if cand_raw.is_absolute() else ([self.root_dir / cand_raw, data_dir / cand_raw] if ("/" in raw_t or "\\" in raw_t or raw_t.startswith(".")) else dag_cands[clean_dag])
        matched = next((c for c in candidates if c.exists() or c.is_symlink()), None)
        if matched is None:
            if cand_raw.is_absolute() and not cand_raw.resolve().is_relative_to(data_root): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin target escapes data_dir confinement: '{raw_t}'.")
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin target not found for dag='{clean_dag}': {target!r}.")
        resolved = matched.resolve()
        if not resolved.exists(): raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin target symlink is broken: '{matched.as_posix()}'.")
        if not resolved.is_relative_to(data_root) or resolved == data_root: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin target escapes data_dir confinement: '{resolved.as_posix()}'.")
        return resolved

    @staticmethod
    def _atomic_symlink(pin_path: Path, resolved_target: Path) -> str:
        rel_target = Path(os.path.relpath(resolved_target, pin_path.parent.resolve())).as_posix()
        tmp_link = pin_path.parent / f".{pin_path.name}.tmp.{os.getpid()}"
        try:
            tmp_link.unlink(missing_ok=True); os.symlink(rel_target, tmp_link); os.replace(tmp_link, pin_path)
        except OSError as exc:
            tmp_link.unlink(missing_ok=True)
            raise RuntimeError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Atomic pin creation failed '{pin_path.as_posix()}': {exc}") from exc
        return rel_target

    def pin_release(
        self, release_id: str, targets: Dict[str, str], parent: Optional[str] = None, mode: Optional[str] = None, promotion_mode: Optional[str] = None,
        origin_dag: Optional[str] = None, change_reason: Optional[str] = None, verdict: Optional[str] = None, lot_id: Optional[str] = None,
        batch_id: Optional[str] = None, build_id: Optional[str] = None, git_commit: Optional[str] = None, force: bool = False, data_dir: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        clean_id = str(release_id).strip()
        status = str(mode).strip().upper() if (mode and str(mode).strip()) else ("RELEASE" if RELEASE_ID_RE.match(clean_id) else ("BETA" if BETA_ID_RE.match(clean_id) else ""))
        if not status: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid release_id {release_id!r} (expected vX.XX, vX.XX.YY, or vX.XX[.YY]_betaNNN).")
        eff_data = self._resolve_data_dir(data_dir)
        rel_dir = eff_data / "pins" / clean_id
        had_existing = rel_dir.exists() or rel_dir.is_symlink()
        if had_existing and not force: raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Release pin '{clean_id}' already exists (pass force=1 / --force).")
        if rel_dir.is_symlink(): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Refusing to overwrite symlink '{rel_dir.as_posix()}'.")
        resolved_provided = {dk: self._resolve_pin_target(dk, tv, eff_data) for dk, tv in targets.items() if tv is not None and str(tv).strip()}
        raw_promo = str(promotion_mode).strip().upper() if (promotion_mode and str(promotion_mode).strip()) else None
        clean_origin = str(origin_dag).strip().lower() if (origin_dag and str(origin_dag).strip()) else None
        clean_reason = str(change_reason).strip() if (change_reason and str(change_reason).strip()) else None
        eff_promo, eff_origin = None, None
        if status == "RELEASE":
            if raw_promo is None and clean_origin is not None:
                if clean_origin not in ORIGIN_TO_PATCH_MODE: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid origin_dag {origin_dag!r} (expected one of {list(PATCH_ORIGIN_DAGS)}).")
                eff_promo = ORIGIN_TO_PATCH_MODE[clean_origin]
            elif raw_promo is None and PATCH_RELEASE_ID_RE.match(clean_id): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Patch RELEASE '{clean_id}' requires explicit origin_dag or PATCH_* promotion_mode.")
            else: eff_promo = raw_promo if raw_promo is not None else ("QUASI_E2E_COLD" if ("overture_raw" not in resolved_provided and parent) else "E2E_FULL")
            eff_origin = (clean_origin if clean_origin is not None else eff_promo.removeprefix("PATCH_").lower()) if eff_promo in PATCH_CASCADE_OWN_DAGS else clean_origin
        verdict_rel = self.validate_go_verdict_report(verdict, self.root_dir) if status == "RELEASE" else None
        own, inherited, final_targets = self.resolve_release_inheritance(clean_id, status, resolved_provided, eff_data, parent=parent, promotion_mode=eff_promo, origin_dag=eff_origin)
        if status == "RELEASE": self.validate_exports_certification_and_coherence(final_targets)
        pointer_entries = {dk: self.resolve_pointer_entry(dk, final_targets[dk], eff_data, context=f"{clean_id}/{dk}", build_id=build_id if dk in own else None, git_commit=git_commit if dk in own else None) for dk in PIN_DAG_KEYS if dk in final_targets}
        top_src = next((pointer_entries[d] for d in ("exports", "iso", "infra", "overture", "overture_raw") if d in own and d in pointer_entries), next(iter(pointer_entries.values())))
        eff_bid = self.validate_provenance_field("build_id", build_id if build_id is not None else top_src["build_id"], context=clean_id)
        eff_git = self.validate_provenance_field("git_commit", git_commit if git_commit is not None else top_src["git_commit"], context=clean_id)
        created_at = datetime.now(_PIN_TZ).isoformat(timespec="seconds")
        rel_dir.mkdir(parents=True, exist_ok=True)
        for dk in PIN_DAG_KEYS:
            if dk in final_targets: self._atomic_symlink(rel_dir / dk, final_targets[dk])
            elif (rel_dir / dk).is_symlink(): (rel_dir / dk).unlink()
        manifest: Dict[str, Any] = {
            "schema_version": RELEASE_SCHEMA_VERSION, "release_id": clean_id, "status": status, "promotion_mode": eff_promo, "origin_dag": eff_origin, "change_reason": clean_reason,
            "parent": str(parent).strip() if (parent and str(parent).strip()) else None, "created_at": created_at, "git_commit": eff_git, "build_id": eff_bid,
            "lot_id": lot_id, "batch_id": batch_id, "go_verdict_report": verdict_rel, "own": own, "inherited": inherited, **pointer_entries,
        }
        manifest_path = rel_dir / RELEASE_MANIFEST_FILENAME
        self.atomic_write_json(manifest_path, manifest, rule_tag="[TOOL-DEVEX-14]")
        latest_id = self.sync_latest_symlink(eff_data) if status == "RELEASE" else self.resolve_latest_release_id(eff_data)
        index_path = self.rebuild_pins_index(eff_data, event={"timestamp": created_at, "action": "re-pin" if had_existing else "pin", "scope": status.lower(), "target_id": clean_id, "status": status, "build_id": eff_bid, "git_commit": eff_git, "details": f"own={','.join(own)} parent={manifest['parent'] or '-'}"})
        return {"action": "pin", "release_id": clean_id, "status": status, "pin_dir": rel_dir.as_posix(), "manifest_path": manifest_path.as_posix(), "manifest": manifest, "latest": latest_id, "index_path": index_path.as_posix()}

    def pin(
        self, dag: Optional[str] = None, alias: Optional[str] = None, target: Optional[str] = None, force: bool = False, data_dir: Optional[Union[str, Path]] = None,
        build_id: Optional[str] = None, git_commit: Optional[str] = None, release: Optional[str] = None, sentinel: Optional[str] = None, targets: Optional[Dict[str, str]] = None,
        parent: Optional[str] = None, mode: Optional[str] = None, promotion_mode: Optional[str] = None, origin_dag: Optional[str] = None,
        change_reason: Optional[str] = None, verdict: Optional[str] = None, lot_id: Optional[str] = None, batch_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if release is not None and str(release).strip():
            return self.pin_release(release_id=release, targets=targets or {}, parent=parent, mode=mode, promotion_mode=promotion_mode, origin_dag=origin_dag, change_reason=change_reason, verdict=verdict, lot_id=lot_id, batch_id=batch_id, build_id=build_id, git_commit=git_commit, force=force, data_dir=data_dir)
        eff_data = self._resolve_data_dir(data_dir)
        is_sent = sentinel is not None and str(sentinel).strip()
        if is_sent:
            if not target: raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Sentinel pin requires target.")
            clean_dag, clean_name, scope_lbl = "iso", validate_pin_alias(str(sentinel)), "sentinel"
            pin_path = eff_data / "pins" / SENTINELS_DIRNAME / clean_name
        elif dag and alias and target:
            clean_dag = str(dag).strip().lower()
            clean_name, scope_lbl = validate_pin_alias(alias, dag_name=clean_dag), clean_dag
            pin_path = eff_data / "pins" / clean_dag / clean_name
        else:
            raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin requires release=, sentinel=+target=, or temporary legacy (dag, alias, target).")
        resolved = self._resolve_pin_target(clean_dag, str(target), eff_data)
        if (pin_path.is_symlink() or pin_path.exists()) and not force: raise FileExistsError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin '{scope_lbl}/{clean_name}' already exists (pass force=1 / --force).")
        ptr = self.resolve_pointer_entry(clean_dag, resolved, eff_data, context=f"{scope_lbl}/{clean_name}", build_id=build_id, git_commit=git_commit)
        had = pin_path.is_symlink(); pin_path.parent.mkdir(parents=True, exist_ok=True)
        raw_rel = self._atomic_symlink(pin_path, resolved)
        index_path = self.rebuild_pins_index(eff_data, event={"action": "re-pin" if had else "pin", "scope": scope_lbl, "target_id": clean_name, "status": "OK", "build_id": ptr["build_id"], "git_commit": ptr["git_commit"], "details": ptr["target_rel"]})
        return {"action": "pin", "dag": clean_dag, "pin_path": pin_path.as_posix(), "raw_target": raw_rel, "resolved_path": resolved.as_posix(), "target_rel": ptr["target_rel"], "pointer": ptr, "index_path": index_path.as_posix(), ("sentinel" if is_sent else "alias"): clean_name}

    def unpin(self, dag: Optional[str] = None, alias: Optional[str] = None, data_dir: Optional[Union[str, Path]] = None, release: Optional[str] = None, sentinel: Optional[str] = None) -> Dict[str, Any]:
        eff_data = self._resolve_data_dir(data_dir); pins_root = eff_data / "pins"
        if release is not None and str(release).strip():
            clean_id = str(release).strip()
            if not (RELEASE_ID_RE.match(clean_id) or BETA_ID_RE.match(clean_id)): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid release_id {release!r} for unpin.")
            rel_dir = pins_root / clean_id
            if not rel_dir.is_dir() or rel_dir.is_symlink(): raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Release pin directory not found: '{clean_id}'.")
            prev = self.read_release_manifest(eff_data, clean_id) or {}
            shutil.rmtree(rel_dir); latest_id = self.sync_latest_symlink(eff_data)
            index_path = self.rebuild_pins_index(eff_data, event={"action": "unpin", "scope": str(prev.get("status") or "release").lower(), "target_id": clean_id, "status": "REMOVED", "build_id": prev.get("build_id") or "-", "git_commit": prev.get("git_commit") or "-", "details": f"latest={latest_id or '-'}"})
            return {"action": "unpin", "release_id": clean_id, "latest": latest_id, "index_path": index_path.as_posix()}
        is_sent = sentinel is not None and str(sentinel).strip()
        if is_sent:
            clean_name, scope_lbl = validate_pin_alias(str(sentinel)), "sentinel"; pin_path = pins_root / SENTINELS_DIRNAME / clean_name
        elif dag and alias:
            clean_dag = str(dag).strip().lower(); clean_name, scope_lbl = validate_pin_alias(alias, dag_name=clean_dag), clean_dag; pin_path = pins_root / clean_dag / clean_name
        else:
            raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unpin requires release=, sentinel=, or temporary legacy (dag, alias).")
        if not pin_path.is_symlink(): raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Pin not found: '{scope_lbl}/{clean_name}'.")
        removed = os.readlink(pin_path); pin_path.unlink()
        index_path = self.rebuild_pins_index(eff_data, event={"action": "unpin", "scope": scope_lbl, "target_id": clean_name, "status": "REMOVED", "build_id": "-", "git_commit": "-", "details": removed})
        return {"action": "unpin", "pin_path": pin_path.as_posix(), "removed_target": removed, "index_path": index_path.as_posix(), **({"sentinel": clean_name} if is_sent else {"dag": scope_lbl, "alias": clean_name})}

    def execute(self, action: str = "list", dag: Optional[str] = None, alias: Optional[str] = None, target: Optional[str] = None, force: bool = False, data_dir: Optional[Union[str, Path]] = None, build_id: Optional[str] = None, git_commit: Optional[str] = None, release: Optional[str] = None, sentinel: Optional[str] = None, targets: Optional[Dict[str, str]] = None, parent: Optional[str] = None, mode: Optional[str] = None, promotion_mode: Optional[str] = None, origin_dag: Optional[str] = None, change_reason: Optional[str] = None, verdict: Optional[str] = None, lot_id: Optional[str] = None, batch_id: Optional[str] = None, include_betas: bool = True) -> Any:
        act = str(action).strip().lower()
        if act == "pin": return self.pin(dag=dag, alias=alias, target=target, force=force, data_dir=data_dir, build_id=build_id, git_commit=git_commit, release=release, sentinel=sentinel, targets=targets, parent=parent, mode=mode, promotion_mode=promotion_mode, origin_dag=origin_dag, change_reason=change_reason, verdict=verdict, lot_id=lot_id, batch_id=batch_id)
        if act == "unpin": return self.unpin(dag=dag, alias=alias, data_dir=data_dir, release=release, sentinel=sentinel)
        if act == "list": return list_all_pins(self._resolve_data_dir(data_dir), dag_name=dag, release_filter=release, include_betas=include_betas)
        raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unknown manage_pins action {action!r} (allowed: pin, unpin, list).")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-14] Manage Git-like release/beta and sentinel pins under data/pins/.")
    sub = parser.add_subparsers(dest="action", required=True)
    p_pin = sub.add_parser("pin", help="Pin a release/beta directory or sentinel symlink.")
    for opt in ("--release", "--parent", "--verdict", "--lot-id", "--batch-id", "--sentinel", "--target", "--alias", "--build-id", "--git-commit", *(f"--{dk.replace('_', '-')}" for dk in PIN_DAG_KEYS)): p_pin.add_argument(opt, default=None)
    p_pin.add_argument("--mode", default=None, choices=["release", "beta"]); p_pin.add_argument("--promotion-mode", default=None, choices=list(PROMOTION_MODES)); p_pin.add_argument("--origin", dest="origin_dag", default=None, choices=list(PATCH_ORIGIN_DAGS)); p_pin.add_argument("--reason", dest="change_reason", default=None); p_pin.add_argument("--dag", default=None, choices=list(VALID_PIN_DAGS)); p_pin.add_argument("--force", action="store_true")
    p_unpin = sub.add_parser("unpin", help="Remove a release/beta directory or sentinel symlink.")
    for opt in ("--release", "--sentinel", "--alias"): p_unpin.add_argument(opt, default=None)
    p_unpin.add_argument("--dag", default=None, choices=list(VALID_PIN_DAGS))
    p_list = sub.add_parser("list", help="List active and broken pins.")
    p_list.add_argument("--release", default=None); p_list.add_argument("--dag", default=None, choices=list(VALID_PIN_DAGS)); p_list.add_argument("--no-betas", action="store_true"); p_list.add_argument("--include-betas", action="store_true"); p_list.add_argument("--full", action="store_true")
    for sp in (p_pin, p_unpin, p_list): sp.add_argument("--data-dir", default=None); sp.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)
    res = ManagePinsTool().execute(
        action=args.action, dag=getattr(args, "dag", None), alias=getattr(args, "alias", None), target=getattr(args, "target", None), force=bool(getattr(args, "force", False)),
        data_dir=getattr(args, "data_dir", None), build_id=getattr(args, "build_id", None), git_commit=getattr(args, "git_commit", None), release=getattr(args, "release", None),
        sentinel=getattr(args, "sentinel", None), targets={dk: getattr(args, dk) for dk in PIN_DAG_KEYS if getattr(args, dk, None)} or None, parent=getattr(args, "parent", None),
        mode=getattr(args, "mode", None), promotion_mode=getattr(args, "promotion_mode", None), origin_dag=getattr(args, "origin_dag", None), change_reason=getattr(args, "change_reason", None),
        verdict=getattr(args, "verdict", None), lot_id=getattr(args, "lot_id", None), batch_id=getattr(args, "batch_id", None), include_betas=not bool(getattr(args, "no_betas", False)),
    )
    if args.as_json: print(json.dumps(res, indent=2, sort_keys=True))
    elif args.action == "list": print(ManagePinsTool.format_pins_ascii_table(res, full=bool(getattr(args, "full", False))))
    elif "release_id" in res: print(f"[TOOL-DEVEX-14] {res['action'].upper()} release={res['release_id']} status={res.get('status', 'REMOVED')} latest={res.get('latest') or '-'}")
    elif "sentinel" in res: print(f"[TOOL-DEVEX-14] {res['action'].upper()} sentinel={res['sentinel']} -> {res.get('target_rel') or res.get('removed_target')}")
    else: print(f"[TOOL-DEVEX-14] {res['action'].upper()} {res['dag']}/{res['alias']} -> {res.get('target_rel') or res.get('removed_target')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
