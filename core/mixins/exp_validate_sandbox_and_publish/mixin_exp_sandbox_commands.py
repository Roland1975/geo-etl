# core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_commands.py

import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import shlex
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from config.settings import load_config
from core.utils.dag.dag_run_paths import resolve_run_dir
from core.utils.dag.dag_stage_paths import get_stage_dir_name

logger = logging.getLogger(__name__)

PORTAL_ORDER: Tuple[str, ...] = ("snowflake", "datarade", "databricks", "carto")
TEST_GUIDE_REF: str = "docs/guides/qa_and_exports/geo_sandbox_test_guide.md"


class ExpSandboxCommandsMixin:
    """[REG-EXP-04] [TOOL-DEVEX-15] [GLOBAL-ARC-25] [GLOBAL-ARC-27] [GLOBAL-ARC-35] [TOOL-AUDIT-00] Stage 40 command inventory, manifest PNG refresh & CLI wrapper."""

    @staticmethod
    def build_stage40_command_inventory(
        release_dir: Path, validation_out_dir: Path, docker_cmd: Sequence[str],
        portals: str = "datarade", gates: str = "all", sample_only: bool = True, notebook_timeout_sec: int = 180,
    ) -> Dict[str, str]:
        """Builds the canonical 5-command reproducible inventory for Stage 40 geo-sandbox validation."""
        rel_p, out_p = Path(release_dir), Path(validation_out_dir)
        portals_s, gates_s = str(portals).strip() or "datarade", str(gates).strip() or "all"
        cmd_tokens = [str(tok) for tok in docker_cmd]
        c_rel_dir = next((cmd_tokens[i + 1] for i, t in enumerate(cmd_tokens) if t == "--release-dir" and i + 1 < len(cmd_tokens)), rel_p.as_posix())
        flag_str = " " + " ".join((["--sample-only"] if sample_only else []) + ["--notebook-timeout-sec", str(int(notebook_timeout_sec))])
        mk_ref = f"run={rel_p.parent.name}" if rel_p.name.startswith("release_") else f"release_dir={rel_p.as_posix()}"
        return {
            "make_sandbox_build": "make sandbox-build",
            "make_sandbox_validate": f"make sandbox-validate {mk_ref} portals={portals_s} gates={gates_s} sample_only={1 if sample_only else 0} timeout={int(notebook_timeout_sec)}",
            "docker_compose_cmd": f"docker compose --profile sandbox run --rm --network none --user 1000:1000 geo-sandbox --release-dir {c_rel_dir} --out-dir /sandbox_out --report-path /sandbox_out/sandbox_validation_report.json --portals {portals_s} --gates {gates_s}{flag_str}",
            "docker_run_cmd": shlex.join(cmd_tokens),
            "validator_cli_cmd": f"python3 -m tools.sandbox_validator --release-dir {rel_p.as_posix()} --out-dir {out_p.as_posix()} --portals {portals_s} --gates {gates_s}{flag_str}",
        }

    @staticmethod
    def format_command_inventory_and_guide_block(
        command_inventory: Mapping[str, str], test_guide_ref: str = TEST_GUIDE_REF,
    ) -> str:
        """Formats pure-ASCII sections [3] Command Inventory and [4] Geo-Sandbox Test Guide Summary."""
        ordered_keys = ("make_sandbox_build", "make_sandbox_validate", "docker_compose_cmd", "docker_run_cmd", "validator_cli_cmd")
        lines: List[str] = ["[3] REPRODUCIBLE COMMAND INVENTORY"]
        lines.extend(f"  - {key}: {command_inventory[key]}" for key in ordered_keys if key in command_inventory)
        lines.extend([
            "",
            "[4] GEO-SANDBOX TEST GUIDE SUMMARY",
            f"  - Guide Reference : {test_guide_ref}",
            "  - Report Verdict  : Inspect sandbox_validation_report.json (global_status, portals.{portal}.gates, internal_qa, exit_code).",
            "  - Isolated Debug  : make sandbox-validate run=<EXP_*> portals=datarade gates=1a,4,5 sample_only=1",
            "  - Output Layout   : Inspect validation_out/{portal}/ (assets, reports, delta, iceberg, executed_notebooks) and validation_out/_internal_qa/.",
            "  - Visual PNG QA   : Verify 56 rasterized PNGs (14 x 1600x900 + 42 x 1200x560, < 500 KB, text pixel-diff) across {portal}/assets/{01..04,05_map_*,06}_*.png, {portal}/docs/portal/assets/*.png, {portal}/reports/coverage_map_{portal}.png and reports/commercial_lots_map.png.",
        ])
        return "\n".join(lines)

    @staticmethod
    def refresh_release_manifests_png_entries(
        release_dir: Path, synced_release_pngs: Sequence[Path], portals: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Atomically and idempotently upserts synced PNG SHA-256 entries into portal and root release_manifest.json files."""
        rel_root = Path(release_dir).resolve()
        target_portals = list(portals) if portals is not None else list(PORTAL_ORDER)
        valid_pngs: List[Path] = []
        hash_cache: Dict[Path, Tuple[int, str]] = {}
        for raw_p in synced_release_pngs:
            cand = Path(raw_p).resolve()
            if not cand.is_file() or cand in hash_cache:
                continue
            h = hashlib.sha256()
            with cand.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            hash_cache[cand] = (int(cand.stat().st_size), h.hexdigest())
            valid_pngs.append(cand)

        portal_manifests_updated: List[str] = []
        updated_portal_mfs: Dict[str, Path] = {}
        portal_summaries: Dict[str, Dict[str, int]] = {}
        for portal in target_portals:
            portal_dir = rel_root / portal
            mf_p = portal_dir / "manifests" / "release_manifest.json"
            p_pngs = [p for p in valid_pngs if p.is_relative_to(portal_dir)]
            if not mf_p.is_file() or not p_pngs:
                continue
            tmp_mf = mf_p.with_suffix(f".tmp.{os.getpid()}.json")
            try:
                doc = json.loads(mf_p.read_text(encoding="utf-8"))
                by_path: Dict[str, Dict[str, Any]] = {str(e["path"]): dict(e) for e in doc.get("files", []) if isinstance(e, Mapping) and "path" in e}
                for png_p in p_pngs:
                    sz, digest = hash_cache[png_p]
                    rel_p = png_p.relative_to(portal_dir).as_posix()
                    prev = by_path[rel_p] if rel_p in by_path else {}
                    by_path[rel_p] = {**prev, "path": rel_p, "artifact_role": str(prev["artifact_role"]) if "artifact_role" in prev else "portal_kit_doc", "size_bytes": sz, "sha256": digest}
                files_sorted = [by_path[k] for k in sorted(by_path.keys())]
                tot_bytes = sum(int(e["size_bytes"]) for e in files_sorted)
                data_cnt = sum(1 for e in files_sorted if str(e["path"]).startswith("data/"))
                kit_cnt = len(files_sorted) - data_cnt
                doc.update({"files": files_sorted, "files_count": len(files_sorted), "total_size_bytes": tot_bytes})
                if "kit_files_count" in doc:
                    doc["kit_files_count"] = kit_cnt
                if "data_files_count" in doc:
                    doc["data_files_count"] = data_cnt
                tmp_mf.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                os.replace(tmp_mf, mf_p)
            except Exception as exc:
                tmp_mf.unlink(missing_ok=True)
                logger.error("[REG-EXP-04] [GLOBAL-ARC-27] Failed refreshing portal manifest '%s': %s", mf_p.as_posix(), exc)
                raise RuntimeError(f"[REG-EXP-04] [GLOBAL-ARC-27] Failed refreshing portal manifest '{mf_p.as_posix()}': {exc}") from exc
            portal_manifests_updated.append(portal)
            updated_portal_mfs[portal] = mf_p
            portal_summaries[portal] = {"files_count": len(files_sorted), "kit_files_count": kit_cnt, "data_files_count": data_cnt, "total_size_bytes": tot_bytes}

        root_mf = rel_root / "manifests" / "release_manifest.json"
        root_updated, root_files_count = False, 0
        root_pngs = [p for p in valid_pngs if p.is_relative_to(rel_root)]
        if root_mf.is_file():
            tmp_root = root_mf.with_suffix(f".tmp.{os.getpid()}.json")
            try:
                root_doc = json.loads(root_mf.read_text(encoding="utf-8"))
                r_by_path: Dict[str, Dict[str, Any]] = {str(e["path"]): dict(e) for e in root_doc.get("files", []) if isinstance(e, Mapping) and "path" in e}
                for png_p in root_pngs:
                    sz, digest = hash_cache[png_p]
                    rel_p = png_p.relative_to(rel_root).as_posix()
                    prev_r = r_by_path[rel_p] if rel_p in r_by_path else {}
                    r_by_path[rel_p] = {**prev_r, "path": rel_p, "artifact_role": str(prev_r["artifact_role"]) if "artifact_role" in prev_r else "portal_kit_doc", "size_bytes": sz, "sha256": digest}
                for portal, p_mf in updated_portal_mfs.items():
                    h_mf = hashlib.sha256()
                    with p_mf.open("rb") as fh:
                        for chunk in iter(lambda: fh.read(65536), b""):
                            h_mf.update(chunk)
                    rel_mf = p_mf.relative_to(rel_root).as_posix()
                    prev_m = r_by_path[rel_mf] if rel_mf in r_by_path else {}
                    r_by_path[rel_mf] = {**prev_m, "path": rel_mf, "artifact_role": str(prev_m["artifact_role"]) if "artifact_role" in prev_m else "portal_kit_doc", "size_bytes": int(p_mf.stat().st_size), "sha256": h_mf.hexdigest()}
                    if isinstance(root_doc.get("portals"), dict):
                        root_doc["portals"][portal] = dict(portal_summaries[portal])
                root_files = [r_by_path[k] for k in sorted(r_by_path.keys())]
                root_doc.update({"files": root_files, "files_count": len(root_files), "total_size_bytes": sum(int(e["size_bytes"]) for e in root_files)})
                tmp_root.write_text(json.dumps(root_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                os.replace(tmp_root, root_mf)
                root_updated, root_files_count = True, len(root_files)
            except Exception as exc:
                tmp_root.unlink(missing_ok=True)
                logger.error("[REG-EXP-04] [GLOBAL-ARC-27] Failed refreshing root manifest '%s': %s", root_mf.as_posix(), exc)
                raise RuntimeError(f"[REG-EXP-04] [GLOBAL-ARC-27] Failed refreshing root manifest '{root_mf.as_posix()}': {exc}") from exc
        return {"portal_manifests_updated": portal_manifests_updated, "root_manifest_updated": root_updated, "png_entries_indexed": len(root_pngs), "root_files_count": root_files_count}

    @staticmethod
    def run_sandbox_validate_cli(argv: Optional[Sequence[str]] = None) -> int:
        """CLI entrypoint for 'make sandbox-validate' printing command inventory before DooD execution."""
        parser = argparse.ArgumentParser(description="[REG-EXP-04] [TOOL-DEVEX-15] Offline DooD geo-sandbox validation CLI.")
        for flag in ("--run", "--release-dir", "--portals", "--gates", "--sample-only", "--out-dir", "--timeout"):
            parser.add_argument(flag, default="")
        args = parser.parse_args(argv)
        run_arg, rel_arg = str(args.run or "").strip(), str(args.release_dir or "").strip()
        if not run_arg and not rel_arg:
            raise ValueError("[REG-EXP-04] [TOOL-DEVEX-15] Either --run or --release-dir must be provided.")
        cfg = load_config(dag_name="exports")
        cat_ver = str(cfg["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")
        rel_dir = Path(rel_arg).resolve() if rel_arg else (resolve_run_dir(cfg, run_override=run_arg, dag_name="exports") / f"release_{cat_ver}").resolve()
        run_dir = rel_dir.parent
        stage40_dir = get_stage_dir_name(cfg, "exp_validate_sandbox_and_publish", dag_name="exports")
        val_out = Path(str(args.out_dir).strip()).resolve() if str(args.out_dir or "").strip() else (run_dir / stage40_dir / "validation_out")
        portals = str(args.portals or "").strip() or str(cfg["exp_validate_sandbox_and_publish.sandbox_portals"]).strip().strip('"').strip("'")
        gates = str(args.gates or "").strip() or str(cfg["exp_validate_sandbox_and_publish.sandbox_gates"]).strip().strip('"').strip("'")
        s_arg = str(args.sample_only or "").strip().lower()
        sample_only = (s_arg in ("1", "true", "yes")) if s_arg else bool(cfg["exp_validate_sandbox_and_publish.sandbox_sample_only"])
        timeout_sec = int(args.timeout) if str(args.timeout or "").strip() else int(cfg["exp_validate_sandbox_and_publish.sandbox_notebook_timeout_sec"])
        image = str(cfg["exp_validate_sandbox_and_publish.sandbox_image"]).strip().strip('"').strip("'")
        uid_gid = str(cfg["exp_validate_sandbox_and_publish.sandbox_user"]).strip().strip('"').strip("'")
        memory_limit = str(cfg["exp_validate_sandbox_and_publish.sandbox_memory_limit"]).strip().strip('"').strip("'")
        cpus = cfg["exp_validate_sandbox_and_publish.sandbox_cpus"]
        from core.mixins.exp_validate_sandbox_and_publish.mixin_exp_sandbox_docker import ExpSandboxDockerMixin

        repo_root, runs_base = Path.cwd().resolve(), (Path.cwd().resolve() / "data" / "runs").resolve()
        c_rel_dir = f"/app/data/runs/{rel_dir.relative_to(runs_base).as_posix()}" if rel_dir.is_relative_to(runs_base) else rel_dir.as_posix()
        preview_cmd: List[str] = [
            "docker", "run", "--rm", "--network", "none", "--hostname", "localhost", "--user", uid_gid, "--memory", memory_limit, "--cpus", str(cpus),
            "-e", "HOME=/tmp", "-e", "PYTHONPATH=/app", "-e", "SPARK_LOCAL_IP=127.0.0.1", "-e", "SPARK_DRIVER_MEMORY=4g",
            "-v", f"{ExpSandboxDockerMixin.resolve_dood_host_path(repo_root)}:/app:ro", "-v", f"{ExpSandboxDockerMixin.resolve_dood_host_path(val_out)}:/sandbox_out:rw",
            image, "--release-dir", c_rel_dir, "--out-dir", "/sandbox_out", "--report-path", "/sandbox_out/sandbox_validation_report.json",
            "--portals", portals, "--gates", gates, *(["--sample-only"] if sample_only else []), "--notebook-timeout-sec", str(timeout_sec),
        ]
        inv = ExpSandboxCommandsMixin.build_stage40_command_inventory(rel_dir, val_out, preview_cmd, portals=portals, gates=gates, sample_only=sample_only, notebook_timeout_sec=timeout_sec)
        print(ExpSandboxCommandsMixin.format_command_inventory_and_guide_block(inv, TEST_GUIDE_REF))
        ExpSandboxDockerMixin.run_sandbox_docker(image=image, uid_gid=uid_gid, memory_limit=memory_limit, cpus=cpus, release_dir=rel_dir, validation_out_dir=val_out, run_dir=run_dir, repo_root=repo_root, gates=gates, sample_only=sample_only, notebook_timeout_sec=timeout_sec, portals=portals)
        return 0


if __name__ == "__main__":
    sys.exit(ExpSandboxCommandsMixin.run_sandbox_validate_cli())
