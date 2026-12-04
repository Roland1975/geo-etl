# core/mixins/infra_build_valhalla_graph/mixin_infra_valhalla_docker.py

import json
import logging
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Dict, List, Tuple

from core.utils.execution.exec_perf_logger import heartbeat_monitor
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)


class InfraValhallaDockerMixin:
    """[REG-VAL-10], [REG-VAL-11], [GLOBAL-ARC-27] & [GLOBAL-ARC-52] Isolated DooD Docker runner & manifest writer."""

    @staticmethod
    def resolve_dood_host_path(path: Path) -> str:
        resolved = path.resolve()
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
    def run_valhalla_docker_substep(
        image: str,
        uid_gid: str,
        mounts: List[Tuple[str, str, str]],
        bash_cmd: str,
        substep_label: str,
        run_dir: Path,
    ) -> float:
        cmd: List[str] = ["docker", "run", "--rm", "--user", uid_gid, "--entrypoint", "bash"]
        for host_src, container_dst, mode in mounts:
            cmd.extend(["-v", f"{host_src}:{container_dst}:{mode}"])
        cmd.extend([image, "-c", bash_cmd])
        logger.info(f"[REG-VAL-10] [{substep_label}] Starting ephemeral Docker build container (uid={uid_gid})...")
        t0 = time.perf_counter()
        with heartbeat_monitor(substep_label, "infra_build_valhalla_graph", run_dir=run_dir):
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            tail_lines: List[str] = []
            if proc.stdout is not None:
                for raw_line in proc.stdout:
                    line = raw_line.rstrip()
                    if line:
                        logger.info(f"[{substep_label}] {line}")
                        tail_lines.append(line)
                        if len(tail_lines) > 25:
                            tail_lines.pop(0)
            rc = proc.wait()
        elapsed = round(time.perf_counter() - t0, 2)
        if rc != 0:
            tail_preview = " | ".join(tail_lines[-5:])
            logger.error(
                f"[REG-VAL-10] [GLOBAL-ARC-27] Substep '{substep_label}' failed (rc={rc}, {elapsed:.2f}s): {tail_preview}"
            )
            raise RuntimeError(
                f"[REG-VAL-10] [GLOBAL-ARC-27] Substep '{substep_label}' failed (rc={rc}): {tail_preview}"
            )
        logger.info(f"[REG-VAL-10] [{substep_label}] Completed in {elapsed:.2f}s.")
        return elapsed

    @staticmethod
    def write_valhalla_tiles_manifest_atomic(tiles_dir: Path, payload: Dict[str, Any]) -> Path:
        manifest_path = tiles_dir / "valhalla_tiles_manifest.json"
        tmp_path = tiles_dir / f".valhalla_tiles_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_path, manifest_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}")
            raise RuntimeError(
                f"[REG-VAL-11] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}"
            ) from exc
        return manifest_path

    @staticmethod
    def generate_infra_valhalla_graph_report(out_dir: Path, summary: Dict[str, Any]) -> Path:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        report_path = reports_dir / "01_report_infra_build_valhalla_graph.txt"
        rows: List[Tuple[str, ...]] = [
            ("status", str(summary["status"])),
            ("graph_hash", str(summary["graph_hash"])),
            ("tiles_dir", str(summary["tiles_dir"])),
            ("tar_size_bytes", f"{int(summary['valhalla_tiles_tar_size_bytes']):,}"),
            ("valhalla_json_sha256", str(summary["valhalla_json_sha256"])),
            ("workarounds", ", ".join(summary["workarounds_applied"])),
            ("manifest_path", str(summary["manifest_path"])),
        ]
        tbl = format_ascii_table(("Metric", "Value"), rows)
        report_path.write_text(
            f"=== INFRA STAGE 20: VALHALLA 3.5.1 MULTIMODAL GRAPH BUILD ===\n\n{tbl}\n",
            encoding="utf-8",
        )
        return report_path
