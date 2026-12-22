# core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_docker.py

import json
import logging
import os
from pathlib import Path
import subprocess
import threading
import time
from typing import Any, Dict, List, Mapping, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

from core.base_processor import BaseProcessor
from core.utils.dag.exports_preflight_guard import COMMERCIAL_BASELINE_TOI, _TEST_ONLY_DATASETS
from core.utils.execution.exec_perf_logger import heartbeat_monitor
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)


class ExpSandboxDockerMixin:
    """[REG-EXP-04] [TOOL-DEVEX-15] [GLOBAL-ARC-23] [GLOBAL-ARC-27] [GLOBAL-ARC-52] [TOOL-AUDIT-00] DooD geo-sandbox runner & commercial certification guard."""

    @staticmethod
    def resolve_dood_host_path(path: Path) -> str:
        """Resolves a container path under cwd into its host filesystem path via HOST_PWD for DooD mounts."""
        return BaseProcessor.resolve_dood_host_path(path)

    @staticmethod
    def run_sandbox_docker(
        image: str, uid_gid: str, memory_limit: str, cpus: Any, release_dir: Path, validation_out_dir: Path,
        run_dir: Path, repo_root: Path, gates: str = "all", sample_only: bool = True,
        notebook_timeout_sec: int = 180, portals: str = "all",
    ) -> Dict[str, Any]:
        """Executes the ephemeral offline geo-sandbox container via DooD and validates its JSON report."""
        img_name = str(image).strip()
        insp = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", img_name], capture_output=True, text=True, check=False)
        image_digest = (insp.stdout or "").strip()
        if insp.returncode != 0 or not image_digest:
            tagged_msg = f"[REG-EXP-04] [TOOL-DEVEX-15] Sandbox Docker image '{img_name}' not found locally (run 'make sandbox-build' first). Detail: {(insp.stderr or '').strip()}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg)

        repo_res, rel_res, out_res = Path(repo_root).resolve(), Path(release_dir).resolve(), Path(validation_out_dir).resolve()
        out_res.mkdir(parents=True, exist_ok=True)
        default_runs_base = (repo_res / "data" / "runs").resolve()
        if rel_res.is_relative_to(default_runs_base):
            runs_base, c_rel_dir = default_runs_base, f"/app/data/runs/{rel_res.relative_to(default_runs_base).as_posix()}"
        elif rel_res.is_relative_to(repo_res):
            runs_base, c_rel_dir = default_runs_base, f"/app/{rel_res.relative_to(repo_res).as_posix()}"
            runs_base.mkdir(parents=True, exist_ok=True)
        else:
            run_res = Path(run_dir).resolve()
            cand_runs = run_res.parent.parent if run_res.parent.name == "exports" else run_res.parent
            if rel_res.is_relative_to(cand_runs):
                runs_base, c_rel_dir = cand_runs, f"/app/data/runs/{rel_res.relative_to(cand_runs).as_posix()}"
            else:
                runs_base, c_rel_dir = rel_res.parent, f"/app/data/runs/{rel_res.name}"

        pins_dir = runs_base.parent / "pins"
        pins_dir.mkdir(parents=True, exist_ok=True)
        host_repo = ExpSandboxDockerMixin.resolve_dood_host_path(repo_res)
        host_runs = ExpSandboxDockerMixin.resolve_dood_host_path(runs_base)
        host_pins = ExpSandboxDockerMixin.resolve_dood_host_path(pins_dir)
        host_out = ExpSandboxDockerMixin.resolve_dood_host_path(out_res)

        container_name = f"geo_sandbox_{os.getpid()}_{int(time.time() * 1000)}"
        cmd: List[str] = [
            "docker", "run", "--rm", "--name", container_name, "--network", "none", "--hostname", "localhost",
            "--user", str(uid_gid), "--memory", str(memory_limit), "--cpus", str(cpus),
            "-e", "HOME=/tmp", "-e", "PYTHONPATH=/app", "-e", "SPARK_LOCAL_IP=127.0.0.1", "-e", "SPARK_DRIVER_MEMORY=4g",
            "-v", f"{host_repo}:/app:ro", "-v", f"{host_runs}:/app/data/runs:ro",
            "-v", f"{host_pins}:/app/data/pins:ro", "-v", f"{host_out}:/sandbox_out:rw",
            img_name, "--release-dir", c_rel_dir, "--out-dir", "/sandbox_out",
            "--report-path", "/sandbox_out/sandbox_validation_report.json",
            "--portals", str(portals), "--gates", str(gates),
            *(["--sample-only"] if sample_only else []),
            "--notebook-timeout-sec", str(int(notebook_timeout_sec)),
        ]
        container_timeout_sec = max(300, int(notebook_timeout_sec) * 4)
        logger.info("[REG-EXP-04] [TOOL-DEVEX-15] Launching ephemeral geo-sandbox (%s, name=%s, digest=%s, portals=%s, gates=%s, sample_only=%s, timeout=%ds)...", img_name, container_name, image_digest[:24], portals, gates, sample_only, container_timeout_sec)
        t0, deadline = time.perf_counter(), time.monotonic() + container_timeout_sec
        tail_lines: List[str] = []
        proc: Any = None
        completed = False
        timer = threading.Timer(float(container_timeout_sec), subprocess.run, args=(["docker", "rm", "-f", container_name],), kwargs={"capture_output": True, "text": True, "check": False, "timeout": 15})
        timer.daemon = True
        timer.start()
        try:
            with heartbeat_monitor("40.1_sandbox_docker", "exp_validate_sandbox_and_publish", run_dir=run_dir):
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
                if proc.stdout is not None:
                    for raw_line in proc.stdout:
                        line = raw_line.rstrip()
                        if line:
                            logger.info("[40.1_sandbox_docker] %s", line)
                            tail_lines.append(line)
                            if len(tail_lines) > 25:
                                tail_lines.pop(0)
                rc = proc.wait(timeout=max(1.0, deadline - time.monotonic()))
                if time.monotonic() >= deadline and rc != 0:
                    tagged_msg = f"[REG-EXP-04] [GLOBAL-ARC-27] geo-sandbox container '{container_name}' timed out after {container_timeout_sec}s: {' | '.join(tail_lines[-5:])}"
                    logger.error(tagged_msg)
                    raise RuntimeError(tagged_msg)
                completed = True
        except subprocess.TimeoutExpired as exc:
            tagged_msg = f"[REG-EXP-04] [GLOBAL-ARC-27] geo-sandbox container '{container_name}' timed out after {container_timeout_sec}s: {' | '.join(tail_lines[-5:])}"
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg) from exc
        finally:
            timer.cancel()
            if not completed:
                if proc is not None and proc.poll() is None:
                    proc.kill()
                try:
                    subprocess.run(["docker", "rm", "-f", container_name], capture_output=True, text=True, check=False, timeout=15)
                except (OSError, subprocess.SubprocessError) as rm_exc:
                    logger.warning("[REG-EXP-04] [GLOBAL-ARC-23] Failed docker rm -f %s: %s", container_name, rm_exc)
        elapsed = round(time.perf_counter() - t0, 2)
        if rc != 0:
            tagged_msg = f"[REG-EXP-04] [GLOBAL-ARC-27] geo-sandbox container failed (rc={rc}, {elapsed:.2f}s): {' | '.join(tail_lines[-5:])}"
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
        return {"report": doc, "report_path": report_p, "image_digest": image_digest, "elapsed_s": elapsed, "docker_cmd": cmd}

    @staticmethod
    def verify_commercial_certification_guard(
        release_dir: Path, run_dir: Path, release_mode: str, parent_active_toi: str, parent_overture_dataset: str,
    ) -> Dict[str, Any]:
        """Verifies COMMERCIAL benelux_fr_de certification without creating any data/exports/active symlink."""
        mode_up, toi_clean, ds_clean = str(release_mode).strip().upper(), str(parent_active_toi).strip(), str(parent_overture_dataset).strip()
        if mode_up != "COMMERCIAL" or toi_clean != COMMERCIAL_BASELINE_TOI or ds_clean in _TEST_ONLY_DATASETS:
            tagged_msg = f"[REG-EXP-04] [TOOL-DEVEX-15] Commercial certification is forbidden outside COMMERCIAL {COMMERCIAL_BASELINE_TOI} baseline (release_mode={mode_up!r}, parent_active_toi={toi_clean!r}, parent_overture_dataset={ds_clean!r})."
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)
        rel_p = Path(release_dir)
        if not rel_p.is_dir() or not (rel_p / "manifests" / "release_manifest.json").is_file():
            tagged_msg = f"[REG-EXP-04] [TOOL-DEVEX-15] Cannot certify incomplete release directory '{rel_p.as_posix()}' (missing manifests/release_manifest.json)."
            logger.error(tagged_msg)
            raise FileNotFoundError(tagged_msg)
        run_id = Path(run_dir).name
        recommended_pin_cmd = f"make pin release=<vX.XX> overture=<OVERTURE_*> infra=<REV_*> iso=<ISO_*> exports={run_id} verdict=<go_report.md>"
        logger.info("[REG-EXP-04] [TOOL-DEVEX-15] Commercial certification PASSED for %s (mode=%s, parent_toi=%s). Pin with: %s", run_id, mode_up, toi_clean, recommended_pin_cmd)
        return {"certified": True, "promotion_status": "CERTIFIED_COMMERCIAL", "run_id": run_id, "release_dir": rel_p.as_posix(), "recommended_pin_cmd": recommended_pin_cmd}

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
            ("status", str(summary["status"])), ("sandbox_image_digest", str(summary["sandbox_image_digest"])),
            ("sandbox_portals", str(summary.get("sandbox_portals", "all"))), ("release_mode", str(summary["release_mode"])),
            ("parent_active_toi", str(summary["parent_active_toi"])), ("parent_overture_dataset", str(summary["parent_overture_dataset"])),
            ("promotion_status", str(summary["promotion_status"])), ("certified", str(summary["certified"])),
            ("recommended_pin_cmd", str(summary["recommended_pin_cmd"])), ("pngs_synced", str(summary["pngs_synced"])),
            ("manifests_refreshed", str(summary.get("manifests_refreshed", 0))), ("test_guide_ref", str(summary.get("test_guide_ref", ""))),
            ("elapsed_s", f"{float(summary['elapsed_s']):.2f}"),
        ]
        t_meta = format_ascii_table(("Metric", "Value"), meta_rows)
        t_gates = format_ascii_table(("Gate", "Status", "Elapsed_s", "Detail"), gate_ascii_rows or [("none", "NONE", "0.000", "-")])
        txt_body = f"=== EXPORTS STAGE 40: DOOD GEO-SANDBOX VALIDATION & COMMERCIAL CERTIFICATION ===\n\n[1] VALIDATION & CERTIFICATION SUMMARY\n{t_meta}\n\n[2] SANDBOX GATES VERDICT\n{t_gates}\n"
        cmd_block = str(summary.get("commands_guide_block", "")).strip()
        if cmd_block:
            txt_body = f"{txt_body}\n{cmd_block}\n"
        tmp_txt = report_txt.with_suffix(f".tmp.{os.getpid()}.txt")
        tmp_txt.write_text(txt_body, encoding="ascii", errors="replace")
        os.replace(tmp_txt, report_txt)
        return {"audit_parquet": audit_pq, "report_txt": report_txt}
