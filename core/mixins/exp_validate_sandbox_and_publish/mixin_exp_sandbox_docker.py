# core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_docker.py

import fcntl
import json
import logging
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Dict, List, Mapping, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.dag.exports_preflight_guard import COMMERCIAL_BASELINE_TOI, _TEST_ONLY_DATASETS
from core.utils.execution.exec_perf_logger import heartbeat_monitor
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)


class ExpSandboxDockerMixin:
    """[REG-EXP-04] [TOOL-DEVEX-15] [GLOBAL-ARC-27] [GLOBAL-ARC-52] [TOOL-AUDIT-00] DooD geo-sandbox runner & atomic active promoter."""

    @staticmethod
    def resolve_dood_host_path(path: Path) -> str:
        """Resolves a container path under cwd into its host filesystem path via HOST_PWD for DooD mounts."""
        resolved = Path(path).resolve()
        host_pwd_raw = os.environ.get("HOST_PWD", "").strip()
        if host_pwd_raw:
            cwd = Path.cwd().resolve()
            try:
                rel = resolved.relative_to(cwd)
                return (Path(host_pwd_raw) / rel).as_posix()
            except ValueError:
                return resolved.as_posix()
        return resolved.as_posix()

    @staticmethod
    def run_sandbox_docker(
        image: str,
        uid_gid: str,
        memory_limit: str,
        cpus: Any,
        release_dir: Path,
        validation_out_dir: Path,
        run_dir: Path,
        repo_root: Path,
        gates: str = "all",
        sample_only: bool = True,
        notebook_timeout_sec: int = 180,
    ) -> Dict[str, Any]:
        """Executes the ephemeral offline geo-sandbox container via DooD and validates its JSON report."""
        img_name = str(image).strip()
        insp = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", img_name],
            capture_output=True,
            text=True,
            check=False,
        )
        image_digest = (insp.stdout or "").strip()
        if insp.returncode != 0 or not image_digest:
            err_detail = (insp.stderr or "").strip()
            tagged_msg = (
                f"[REG-EXP-04] [TOOL-DEVEX-15] Sandbox Docker image '{img_name}' not found locally "
                f"(run 'make sandbox-build' first). Detail: {err_detail}"
            )
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg)

        repo_res = Path(repo_root).resolve()
        rel_res = Path(release_dir).resolve()
        out_res = Path(validation_out_dir).resolve()
        out_res.mkdir(parents=True, exist_ok=True)

        default_runs_base = (repo_res / "data" / "runs").resolve()
        if rel_res.is_relative_to(default_runs_base):
            runs_base = default_runs_base
            c_rel_dir = f"/app/data/runs/{rel_res.relative_to(runs_base).as_posix()}"
        elif rel_res.is_relative_to(repo_res):
            runs_base = default_runs_base
            runs_base.mkdir(parents=True, exist_ok=True)
            c_rel_dir = f"/app/{rel_res.relative_to(repo_res).as_posix()}"
        else:
            run_res = Path(run_dir).resolve()
            cand_runs = run_res.parent.parent if run_res.parent.name == "exports" else run_res.parent
            if rel_res.is_relative_to(cand_runs):
                runs_base = cand_runs
                c_rel_dir = f"/app/data/runs/{rel_res.relative_to(runs_base).as_posix()}"
            else:
                runs_base = rel_res.parent
                c_rel_dir = f"/app/data/runs/{rel_res.name}"

        pins_dir = runs_base.parent / "pins"
        pins_dir.mkdir(parents=True, exist_ok=True)

        host_repo = ExpSandboxDockerMixin.resolve_dood_host_path(repo_res)
        host_runs = ExpSandboxDockerMixin.resolve_dood_host_path(runs_base)
        host_pins = ExpSandboxDockerMixin.resolve_dood_host_path(pins_dir)
        host_out = ExpSandboxDockerMixin.resolve_dood_host_path(out_res)

        cmd: List[str] = [
            "docker", "run", "--rm",
            "--network", "none",
            "--hostname", "localhost",
            "--user", str(uid_gid),
            "--memory", str(memory_limit),
            "--cpus", str(cpus),
            "-e", "HOME=/tmp",
            "-e", "PYTHONPATH=/app",
            "-e", "SPARK_LOCAL_IP=127.0.0.1",
            "-e", "SPARK_DRIVER_MEMORY=4g",
            "-v", f"{host_repo}:/app:ro",
            "-v", f"{host_runs}:/app/data/runs:ro",
            "-v", f"{host_pins}:/app/data/pins:ro",
            "-v", f"{host_out}:/sandbox_out:rw",
            img_name,
            "--release-dir", c_rel_dir,
            "--out-dir", "/sandbox_out",
            "--report-path", "/sandbox_out/sandbox_validation_report.json",
            "--gates", str(gates),
        ]
        if sample_only:
            cmd.append("--sample-only")
        cmd.extend(["--notebook-timeout-sec", str(int(notebook_timeout_sec))])

        logger.info(
            "[REG-EXP-04] [TOOL-DEVEX-15] Launching ephemeral geo-sandbox (%s, digest=%s, gates=%s, sample_only=%s)...",
            img_name, image_digest[:24], gates, sample_only,
        )
        t0 = time.perf_counter()
        tail_lines: List[str] = []
        with heartbeat_monitor("40.1_sandbox_docker", "exp_validate_sandbox_and_publish", run_dir=run_dir):
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if proc.stdout is not None:
                for raw_line in proc.stdout:
                    line = raw_line.rstrip()
                    if line:
                        logger.info("[40.1_sandbox_docker] %s", line)
                        tail_lines.append(line)
                        if len(tail_lines) > 25:
                            tail_lines.pop(0)
            rc = proc.wait()
        elapsed = round(time.perf_counter() - t0, 2)
        if rc != 0:
            preview = " | ".join(tail_lines[-5:])
            tagged_msg = f"[REG-EXP-04] [GLOBAL-ARC-27] geo-sandbox container failed (rc={rc}, {elapsed:.2f}s): {preview}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg)

        report_p = out_res / "sandbox_validation_report.json"
        if not report_p.is_file():
            tagged_msg = f"[REG-EXP-04] [GLOBAL-ARC-27] Missing sandbox validation report at '{report_p.as_posix()}' after container exit 0."
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg)
        try:
            doc = json.loads(report_p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            tagged_msg = f"[REG-EXP-04] [GLOBAL-ARC-27] Unreadable sandbox validation report '{report_p.as_posix()}': {exc}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg) from exc
        if not isinstance(doc, dict) or str(doc.get("status", "")).upper() != "PASS" or int(doc.get("exit_code", 1)) != 0:
            tagged_msg = f"[REG-EXP-04] [GLOBAL-ARC-27] Sandbox report verdict is not PASS at '{report_p.as_posix()}': status={doc.get('status')!r}, exit_code={doc.get('exit_code')!r}."
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg)

        logger.info("[REG-EXP-04] [TOOL-DEVEX-15] geo-sandbox PASS in %.2fs (report=%s).", elapsed, report_p.as_posix())
        return {
            "report": doc,
            "report_path": report_p,
            "image_digest": image_digest,
            "elapsed_s": elapsed,
            "docker_cmd": cmd,
        }

    @staticmethod
    def atomic_promote_exports_active(
        active_link: Path,
        release_dir: Path,
        lock_path: Path,
        release_mode: str,
        parent_active_toi: str,
        parent_overture_dataset: str,
    ) -> Dict[str, Any]:
        """Atomically swaps relative data/exports/active symlink under flock strictly for COMMERCIAL benelux_fr_de baseline."""
        mode_up = str(release_mode).strip().upper()
        toi_clean = str(parent_active_toi).strip()
        ds_clean = str(parent_overture_dataset).strip()
        if mode_up != "COMMERCIAL" or toi_clean != COMMERCIAL_BASELINE_TOI or ds_clean in _TEST_ONLY_DATASETS:
            tagged_msg = (
                f"[REG-EXP-04] [TOOL-DEVEX-15] Commercial promotion to data/exports/active is forbidden outside "
                f"COMMERCIAL {COMMERCIAL_BASELINE_TOI} baseline (release_mode={mode_up!r}, "
                f"parent_active_toi={toi_clean!r}, parent_overture_dataset={ds_clean!r})."
            )
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)

        rel_p = Path(release_dir)
        manifest_p = rel_p / "manifests" / "release_manifest.json"
        if not rel_p.is_dir() or not manifest_p.is_file():
            tagged_msg = f"[REG-EXP-04] [TOOL-DEVEX-15] Cannot promote incomplete release directory '{rel_p.as_posix()}' (missing manifests/release_manifest.json)."
            logger.error(tagged_msg)
            raise FileNotFoundError(tagged_msg)

        link_p = Path(active_link)
        lock_p = Path(lock_path)
        link_p.parent.mkdir(parents=True, exist_ok=True)
        lock_p.parent.mkdir(parents=True, exist_ok=True)

        fd = os.open(lock_p.as_posix(), os.O_CREAT | os.O_RDWR, 0o644)
        tmp_link: Optional[Path] = None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            prev_target = os.readlink(link_p) if link_p.is_symlink() else None
            target_rel = os.path.relpath(rel_p.resolve(), link_p.parent.resolve())
            if Path(target_rel).is_absolute():
                raise ValueError(f"[REG-EXP-04] [TOOL-DEVEX-15] Computed non-relative symlink target '{target_rel}'.")
            tmp_link = link_p.parent / f".{link_p.name}.tmp.{os.getpid()}.{time.time_ns()}"
            try:
                os.symlink(target_rel, tmp_link)
                os.replace(tmp_link, link_p)
                tmp_link = None
            except OSError as exc:
                if tmp_link is not None and (tmp_link.is_symlink() or tmp_link.exists()):
                    tmp_link.unlink(missing_ok=True)
                tagged_msg = f"[REG-EXP-04] [GLOBAL-ARC-27] Atomic active exports symlink promotion failed for '{link_p.as_posix()}': {exc}"
                logger.error(tagged_msg)
                raise RuntimeError(tagged_msg) from exc
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

        logger.info("[REG-EXP-04] [TOOL-DEVEX-15] Promoted %s -> %s (previous=%s).", link_p.as_posix(), target_rel, prev_target)
        return {
            "promoted": True,
            "active_link": link_p.as_posix(),
            "target_rel": target_rel,
            "previous_target": prev_target,
        }

    @staticmethod
    def generate_stage40_audit_report(out_dir: Path, summary: Mapping[str, Any]) -> Dict[str, Path]:
        """Writes ZSTD audit Parquet (sorted by gate_id ASC) and pure-ASCII report for Stage 40."""
        rep_dir = Path(out_dir) / "reports"
        rep_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = rep_dir / "audit_exp_validate_sandbox_and_publish.parquet"
        report_txt = rep_dir / "01_report_exp_validate_sandbox_and_publish.txt"

        gates_map = summary["gates"] if isinstance(summary["gates"], Mapping) else {}
        pq_rows: List[Dict[str, Any]] = []
        gate_ascii_rows: List[Tuple[str, ...]] = []
        for gate_id in sorted(gates_map.keys()):
            g_obj = gates_map[gate_id] if isinstance(gates_map[gate_id], Mapping) else {}
            g_status = str(g_obj.get("status", "UNKNOWN"))
            g_elapsed = float(g_obj.get("elapsed_s", 0.0))
            g_detail = json.dumps({k: v for k, v in g_obj.items() if k not in ("status", "elapsed_s")}, sort_keys=True)
            pq_rows.append({"gate_id": str(gate_id), "status": g_status, "elapsed_s": g_elapsed, "detail": g_detail[:240]})
            gate_ascii_rows.append((str(gate_id), g_status, f"{g_elapsed:.3f}", g_detail[:80]))
        if not pq_rows:
            pq_rows.append({"gate_id": "summary", "status": str(summary["status"]), "elapsed_s": float(summary["elapsed_s"]), "detail": str(summary["promotion_status"])})

        schema = pa.schema([("gate_id", pa.string()), ("status", pa.string()), ("elapsed_s", pa.float64()), ("detail", pa.string())])
        tmp_pq = audit_pq.with_suffix(f".tmp.{os.getpid()}.parquet")
        pq.write_table(pa.Table.from_pylist(pq_rows, schema=schema), tmp_pq.as_posix(), compression="ZSTD", row_group_size=100000)
        os.replace(tmp_pq, audit_pq)

        meta_rows: List[Tuple[str, ...]] = [
            ("status", str(summary["status"])),
            ("sandbox_image_digest", str(summary["sandbox_image_digest"])),
            ("release_mode", str(summary["release_mode"])),
            ("parent_active_toi", str(summary["parent_active_toi"])),
            ("parent_overture_dataset", str(summary["parent_overture_dataset"])),
            ("promotion_status", str(summary["promotion_status"])),
            ("active_symlink", str(summary["active_symlink"])),
            ("target_rel", str(summary["target_rel"])),
            ("pngs_synced", str(summary["pngs_synced"])),
            ("elapsed_s", f"{float(summary['elapsed_s']):.2f}"),
        ]
        t_meta = format_ascii_table(("Metric", "Value"), meta_rows)
        t_gates = format_ascii_table(("Gate", "Status", "Elapsed_s", "Detail"), gate_ascii_rows or [("none", "NONE", "0.000", "-")])
        txt_body = (
            "=== EXPORTS STAGE 40: DOOD GEO-SANDBOX VALIDATION & ATOMIC ACTIVE PROMOTION ===\n\n"
            f"[1] VALIDATION & PROMOTION SUMMARY\n{t_meta}\n\n"
            f"[2] SANDBOX GATES VERDICT\n{t_gates}\n"
        )
        tmp_txt = report_txt.with_suffix(f".tmp.{os.getpid()}.txt")
        tmp_txt.write_text(txt_body, encoding="ascii", errors="replace")
        os.replace(tmp_txt, report_txt)
        return {"audit_parquet": audit_pq, "report_txt": report_txt}
