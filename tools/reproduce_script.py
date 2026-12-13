#!/usr/bin/env python3
# tools/reproduce_script.py

import argparse
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Mapping, Optional, Set, Union

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.base_tool import BaseCLITool
from tools.mixins.reproduce_script import ReproduceExportsMixin, ReproduceLineageMixin, ReproduceRendererMixin

logger = logging.getLogger(__name__)


def _parse_bool_arg(raw: Optional[str], default: bool) -> bool:
    if raw is None:
        return default
    clean = str(raw).strip().lower()
    if clean in ("1", "true", "yes", "y", "on"):
        return True
    if clean in ("0", "false", "no", "n", "off"):
        return False
    logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Invalid boolean flag value '%s'.", raw)
    raise ValueError(f"[TOOL-DEVEX-13] [GLOBAL-ARC-27] Invalid boolean value '{raw}' (expected 0|1|true|false).")


class ReproduceScriptTool(ReproduceExportsMixin, ReproduceRendererMixin, ReproduceLineageMixin, BaseCLITool):
    """[TOOL-DEVEX-13] [GLOBAL-ARC-27] Generates executable E2E Bash reproduction scripts (Forward & Reverse lineage)."""

    def render_script(self, ctx: Mapping[str, Any]) -> str:
        sections = [
            self.render_bash_header_and_helpers(ctx),
            self.render_overture_section(ctx),
            self.render_infra_section(ctx),
            self.render_iso_and_cockpit_section(ctx),
        ]
        return "\n\n".join(s for s in sections if s.strip()) + "\n"

    def write_script_atomic(self, out_path: Path, script_text: str) -> Path:
        target = out_path if out_path.is_absolute() else (self.root_dir / out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = target.parent / f".{target.name}.tmp.{os.getpid()}"
        try:
            tmp_p.write_text(script_text, encoding="utf-8")
            os.chmod(tmp_p, 0o755)
            os.replace(tmp_p, target)
            return target
        except OSError as exc:
            tmp_p.unlink(missing_ok=True)
            logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Atomic write failed for '%s': %s", target.as_posix(), exc)
            raise OSError(f"[TOOL-DEVEX-13] [GLOBAL-ARC-27] Failed to write reproduce script '{target.as_posix()}': {exc}") from exc

    def execute(
        self,
        run_id: Optional[str] = None,
        dag_name: Optional[str] = None,
        toi: Optional[str] = None,
        dataset: Optional[str] = None,
        profile: Optional[str] = None,
        release: str = "auto",
        drop_date: str = "auto",
        fetch_overture: bool = True,
        fetch_osm: bool = False,
        fetch_gtfs: bool = False,
        out_path: Optional[Union[str, Path]] = None,
        resolve_release: bool = False,
        resolve_drop: bool = False,
        json_summary: bool = False,
        stac_releases_fn: Optional[Any] = None,
        utc_now_fn: Optional[Any] = None,
    ) -> Dict[str, Any]:
        if resolve_release:
            return {"resolved_release": self.resolve_runtime_auto_release(self.config, self.root_dir, fetch_overture=fetch_overture, stac_releases_fn=stac_releases_fn)}
        if resolve_drop:
            return {"resolved_drop": self.resolve_runtime_auto_drop(self.config, self.root_dir, fetch_osm=fetch_osm, fetch_gtfs=fetch_gtfs, utc_now_fn=utc_now_fn)}
        has_toi = toi is not None and bool(str(toi).strip())
        has_run = run_id is not None and bool(str(run_id).strip())
        if has_toi and not has_run:
            ctx = self.resolve_forward_context(
                self.config, self.root_dir, toi=str(toi), dataset=dataset, profile=profile,
                release=release, drop_date=drop_date, fetch_overture=fetch_overture,
                fetch_osm=fetch_osm, fetch_gtfs=fetch_gtfs,
            )
        else:
            ctx = self.resolve_capsule_lineage_chain(self.config, self.root_dir, run_override=run_id, dag_name=dag_name)
            if ctx["target_dag"] == "exports":
                ctx = self.resolve_exports_capsule_chain(self.config, self.root_dir, exp_ctx=ctx)
        raw_out = Path(out_path) if (out_path is not None and str(out_path).strip()) else None
        abs_root = Path(os.path.abspath(self.root_dir))
        abs_out = Path(os.path.abspath(raw_out if raw_out.is_absolute() else (self.root_dir / raw_out))) if raw_out is not None else None
        ctx["out_path"] = (abs_out.relative_to(abs_root).as_posix() if abs_out.is_relative_to(abs_root) else (abs_out.resolve().relative_to(abs_root.resolve()).as_posix() if abs_out.resolve().is_relative_to(abs_root.resolve()) else raw_out.as_posix())) if (raw_out is not None and abs_out is not None) else ""
        script_text = self.render_script(ctx)
        written: Optional[str] = self.write_script_atomic(raw_out, script_text).as_posix() if raw_out is not None else None
        _ = json_summary
        return {
            "mode": ctx["mode"], "target_dag": ctx["target_dag"], "run_id": ctx["run_id"],
            "capsule_rel_path": ctx["capsule_rel_path"], "toi": ctx["toi"], "dataset": ctx["dataset"],
            "profile": ctx["profile"], "osm_bundle_id": ctx["osm_bundle_id"],
            "release": ctx["release"], "drop_date": ctx["drop_date"],
            "provenance": ctx["provenance"], "out_path": written, "script": script_text,
        }

    @classmethod
    def refresh_after_promote(cls, config: Mapping[str, Any], root_dir: Path, dag_name: str, promote_result: Mapping[str, Any]) -> List[str]:
        clean_dag = str(dag_name).strip().lower()
        if clean_dag not in ("overture", "infra"):
            logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Unsupported promote dag_name '%s' (expected 'overture' or 'infra').", dag_name)
            raise ValueError(f"[TOOL-DEVEX-13] [GLOBAL-ARC-27] Unsupported promote dag_name '{dag_name}' (expected 'overture' or 'infra').")
        runs_base, ov_base, ov_man_p, inf_man_p = [
            Path(r) if Path(r).is_absolute() else (root_dir / r)
            for r in (str(config[k]).strip().strip('"').strip("'") for k in ("global.output_base_dir", "global.overture_base_dir", "global.overture_manifest_path", "global.infra_manifest_path"))
        ]
        target_caps: List[Path] = []
        seen_caps: Set[Path] = set()
        if clean_dag == "overture":
            rel = str(promote_result.get("release") or "").strip()
            datasets = [str(d).strip() for d in (promote_result.get("datasets") or []) if str(d).strip()]
            ov_doc: Dict[str, Any] = json.loads(ov_man_p.read_text(encoding="utf-8")) if ov_man_p.is_file() else {}
            raw_ov_ds = ov_doc.get("datasets")
            ov_ds_map: Dict[str, Any] = raw_ov_ds if isinstance(raw_ov_ds, dict) else {}
            for ds in datasets:
                ds_man_p = (ov_base / rel / ds / "dataset_manifest.json") if rel else Path("")
                ds_doc: Dict[str, Any] = json.loads(ds_man_p.read_text(encoding="utf-8")) if (rel and ds_man_p.is_file()) else {}
                raw_ds_ent = ov_ds_map.get(ds)
                ds_entry: Dict[str, Any] = raw_ds_ent if isinstance(raw_ds_ent, dict) else {}
                prod_id = str(ds_doc.get("producer_run_id") or ds_entry.get("producer_run_id") or "").strip()
                cap = next((p for p in (runs_base / "overture" / prod_id, runs_base / "overture" / "_archive" / prod_id, runs_base / prod_id) if prod_id and p.is_dir()), None)
                if cap is None and rel and ds:
                    cands = sorted((p for ad in (runs_base / "overture", runs_base / "overture" / "_archive") if ad.is_dir() for p in ad.iterdir() if p.is_dir() and p.name.startswith("OVERTURE_") and f"_{rel}_{ds}" in p.name), key=lambda p: p.name, reverse=True)
                    cap = cands[0] if cands else None
                if cap is not None and cap.resolve() not in seen_caps:
                    seen_caps.add(cap.resolve())
                    target_caps.append(cap)
        else:
            prof_id, rev_id = str(promote_result.get("profile_id") or "").strip(), str(promote_result.get("revision_id") or "").strip()
            rev_p = (inf_man_p.parent / "revisions" / f"{rev_id}.json") if rev_id else Path("")
            rev_doc: Dict[str, Any] = json.loads(rev_p.read_text(encoding="utf-8")) if (rev_id and rev_p.is_file()) else {}
            inf_doc: Dict[str, Any] = json.loads(inf_man_p.read_text(encoding="utf-8")) if inf_man_p.is_file() else {}
            prod_id = str(rev_doc.get("producer_run_id") or inf_doc.get("producer_run_id") or "").strip()
            cap = next((p for p in (runs_base / "infra" / prod_id, runs_base / "infra" / "_archive" / prod_id, runs_base / prod_id) if prod_id and p.is_dir()), None)
            if cap is None and prof_id:
                cands = sorted((p for ad in (runs_base / "infra", runs_base / "infra" / "_archive") if ad.is_dir() for p in ad.iterdir() if p.is_dir() and p.name.startswith("INFRA_") and prof_id in p.name), key=lambda p: p.name, reverse=True)
                cap = cands[0] if cands else None
            if cap is not None and cap.resolve() not in seen_caps:
                seen_caps.add(cap.resolve())
                target_caps.append(cap)
        if not target_caps:
            return []
        tool = cls(root_dir=root_dir, config=dict(config))
        refreshed: List[str] = []
        for cap_dir in target_caps:
            res = tool.execute(run_id=cap_dir.as_posix(), dag_name=clean_dag, out_path=cap_dir / "reproduce_e2e.sh")
            if res.get("out_path"):
                refreshed.append(str(res["out_path"]))
        logger.info("[TOOL-DEVEX-13] Post-promote refreshed %d reproduce_e2e.sh script(s) for dag=%s.", len(refreshed), clean_dag)
        return refreshed


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-13] Generate executable E2E Bash reproduction scripts (Forward or Reverse lineage).")
    parser.add_argument("--run", dest="run_id", default=None, help="Target Time Capsule run_id or path for Reverse mode.")
    parser.add_argument("--dag", dest="dag_name", default=None, help="Target DAG name (iso|infra|overture|exports) for Reverse mode.")
    parser.add_argument("--toi", default=None, help="Target TOI slug for Forward greenfield mode.")
    parser.add_argument("--dataset", default=None, help="Optional Overture dataset override for Forward mode.")
    parser.add_argument("--profile", default=None, help="Optional GTFS profile override for Forward mode.")
    parser.add_argument("--release", default="auto", help="Overture release tag or 'auto' (default: auto).")
    parser.add_argument("--drop", dest="drop_date", default="auto", help="INFRA drop date YYYY-MM-DD or 'auto' (default: auto).")
    parser.add_argument("--fetch-overture", nargs="?", const="1", default=None, help="Fetch remote Overture raw Bronze (0|1|true|false).")
    parser.add_argument("--fetch-osm", nargs="?", const="1", default=None, help="Discover/fetch remote OSM Geofabrik sources (0|1|true|false).")
    parser.add_argument("--fetch-gtfs", nargs="?", const="1", default=None, help="Discover/fetch remote GTFS sources (0|1|true|false).")
    parser.add_argument("--out", dest="out_path", default=None, help="Optional output file path written atomically with chmod 0o755.")
    parser.add_argument("--root-dir", default=None, help="Optional workspace root directory override.")
    parser.add_argument("--resolve-release", action="store_true", help="Resolve dynamic runtime RELEASE='auto' and print to stdout.")
    parser.add_argument("--resolve-drop", action="store_true", help="Resolve dynamic runtime DROP_DATE='auto' and print to stdout.")
    parser.add_argument("--json", dest="json_summary", action="store_true", help="Emit structured JSON summary to stdout.")
    args = parser.parse_args(argv)

    root = Path(args.root_dir) if args.root_dir else Path(__file__).resolve().parent.parent
    f_ov = _parse_bool_arg(args.fetch_overture, default=False if args.resolve_release else True)
    f_osm = _parse_bool_arg(args.fetch_osm, default=False)
    f_gtfs = _parse_bool_arg(args.fetch_gtfs, default=False)
    tool = ReproduceScriptTool(root_dir=root)
    res = tool.execute(
        run_id=args.run_id, dag_name=args.dag_name, toi=args.toi, dataset=args.dataset,
        profile=args.profile, release=args.release, drop_date=args.drop_date,
        fetch_overture=f_ov, fetch_osm=f_osm, fetch_gtfs=f_gtfs,
        out_path=args.out_path, resolve_release=args.resolve_release,
        resolve_drop=args.resolve_drop, json_summary=args.json_summary,
    )
    if args.resolve_release:
        print(res["resolved_release"])
    elif args.resolve_drop:
        print(res["resolved_drop"])
    elif args.json_summary:
        print(json.dumps({k: v for k, v in res.items() if k != "script"}, indent=2, sort_keys=True))
    elif args.out_path:
        print(f"✅ [TOOL-DEVEX-13] Generated E2E reproduce script: {res['out_path']} (mode={res['mode']}, dag={res['target_dag']})")
    else:
        print(res["script"], end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
