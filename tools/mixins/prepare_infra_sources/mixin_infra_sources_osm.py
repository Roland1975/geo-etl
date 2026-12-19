# tools/mixins/prepare_infra_sources/mixin_infra_sources_osm.py

import hashlib
import logging
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from core.logic_infra_audit_drop import InfraAuditDropProcessor
from core.mixins.infra_build_valhalla_graph.mixin_infra_valhalla_docker import InfraValhallaDockerMixin

logger = logging.getLogger(__name__)


class InfraSourcesOsmMixin:
    """[GLOBAL-ARC-32] [TOOL-DEVEX-03] Drop naming validation, OSMHeader BBOX parsing & atomic PBF compilation."""

    @staticmethod
    def validate_drop_naming(drop_dir: Path) -> Dict[str, List[Tuple[str, Path]]]:
        return InfraAuditDropProcessor.validate_drop_naming(drop_dir)

    @staticmethod
    def read_osm_pbf_bbox(pbf_path: Path) -> Optional[Tuple[float, float, float, float]]:
        return InfraAuditDropProcessor.read_osm_pbf_bbox(pbf_path)

    @staticmethod
    def compute_bbox_overlap_ratio(pbf_bbox: Optional[Tuple[float, float, float, float]], target_bbox: Sequence[float]) -> float:
        return InfraAuditDropProcessor.compute_bbox_overlap_ratio(pbf_bbox, target_bbox)

    @classmethod
    def compile_infra_osm_pbf(
        cls: Any, config: Mapping[str, Any], osm_files: Sequence[Tuple[str, Path]], out_dir: Path,
        target_bbox: Sequence[float], prev_manifest: Optional[Dict[str, Any]] = None, force: bool = False,
    ) -> Dict[str, Any]:
        included: List[Tuple[str, Path, float]] = []
        excluded: List[Dict[str, Any]] = []
        pbf_inputs_sha256: Dict[str, str] = {}
        for src_key, fpath in osm_files:
            ratio = cls.compute_bbox_overlap_ratio(cls.read_osm_pbf_bbox(fpath), target_bbox)
            if ratio <= 0.0:
                excluded.append({"kind": "osm", "source_key": src_key, "filename": fpath.name, "reason": "EXCLUDED_OUT_OF_BBOX", "overlap_ratio": 0.0})
                continue
            h = hashlib.sha256()
            with fpath.open("rb") as fh:
                for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
                    h.update(chunk)
            pbf_inputs_sha256[src_key] = h.hexdigest()
            included.append((src_key, fpath, ratio))
        if not included:
            raise ValueError("[GLOBAL-ARC-32] Zero OSM PBF files overlap global.overture_datalake_bbox.")
        out_pbf, out_sha = out_dir / "benelux_fr_de__osm.osm.pbf", out_dir / "benelux_fr_de__osm.osm.pbf.sha256"
        if not force and out_pbf.is_file() and out_sha.is_file() and prev_manifest is not None and "pbf_inputs_sha256" in prev_manifest and prev_manifest["pbf_inputs_sha256"] == pbf_inputs_sha256:
            return {"status": "skipped_idempotent", "output_pbf": out_pbf.as_posix(), "pbf_output_sha256": out_sha.read_text(encoding="utf-8").strip().split()[0], "pbf_size_bytes": out_pbf.stat().st_size, "pbf_inputs_sha256": pbf_inputs_sha256, "included_osm": [k for k, _, _ in included], "excluded_osm": excluded}
        work_dir = Path(str(config["engine.temp_dir"]).strip().strip('"').strip("'")) / f"infra_prep_osm_{os.getpid()}"
        shutil.rmtree(work_dir, ignore_errors=True)
        work_dir.mkdir(parents=True, exist_ok=True)
        bbox_str = f"{target_bbox[0]},{target_bbox[1]},{target_bbox[2]},{target_bbox[3]}"
        osmium_bin = shutil.which("osmium")
        try:
            merged_tmp = work_dir / "benelux_fr_de__osm.osm.pbf"
            if osmium_bin:
                clips: List[str] = []
                for src_key, fpath, _ in included:
                    clip_p = work_dir / f"clip_{src_key}.osm.pbf"
                    res = subprocess.run([osmium_bin, "extract", "--bbox", bbox_str, "--strategy=complete_ways", "-O", "-o", clip_p.as_posix(), fpath.as_posix()], capture_output=True, text=True, check=False)
                    if res.returncode != 0:
                        raise RuntimeError(f"[GLOBAL-ARC-32] osmium extract failed on '{fpath.name}': {res.stderr.strip()}")
                    clips.append(clip_p.as_posix())
                m_res = subprocess.run([osmium_bin, "merge", "--overwrite", "-o", merged_tmp.as_posix(), *clips], capture_output=True, text=True, check=False)
                if m_res.returncode != 0:
                    raise RuntimeError(f"[GLOBAL-ARC-32] osmium merge failed: {m_res.stderr.strip()}")
            else:
                if not shutil.which("docker"):
                    raise RuntimeError("[GLOBAL-ARC-32] Neither 'osmium' nor 'docker' is available to compile prepared OSM PBF.")
                uid_gid = str(config["infra_build_valhalla_graph.valhalla_docker_uid_gid"]).strip().strip('"').strip("'")
                osm_host, work_host = InfraValhallaDockerMixin.resolve_dood_host_path(included[0][1].parent), InfraValhallaDockerMixin.resolve_dood_host_path(work_dir)
                extract_cmds = [f"osmium extract --bbox {bbox_str} --strategy=complete_ways -O -o /work/clip_{k}.osm.pbf /in_osm/{fp.name}" for k, fp, _ in included]
                clip_args = " ".join(f"/work/clip_{k}.osm.pbf" for k, _, _ in included)
                bash_script = "set -euo pipefail; apt-get update -qq && apt-get install -y -qq --no-install-recommends osmium-tool >/dev/null; " + "; ".join(extract_cmds) + f"; osmium merge --overwrite -o /work/benelux_fr_de__osm.osm.pbf {clip_args}; chown {uid_gid} /work/benelux_fr_de__osm.osm.pbf"
                d_res = subprocess.run(["docker", "run", "--rm", "-v", f"{osm_host}:/in_osm:ro", "-v", f"{work_host}:/work:rw", "debian:bookworm-slim", "bash", "-c", bash_script], capture_output=True, text=True, check=False)
                if d_res.returncode != 0:
                    raise RuntimeError(f"[GLOBAL-ARC-32] DooD osmium compile failed (rc={d_res.returncode}): {d_res.stderr.strip()[-500:]}")
            out_dir.mkdir(parents=True, exist_ok=True)
            stage_pbf = out_dir / f".benelux_fr_de__osm.osm.pbf.tmp.{os.getpid()}"
            shutil.move(merged_tmp.as_posix(), stage_pbf.as_posix())
            os.replace(stage_pbf, out_pbf)
            out_h = hashlib.sha256()
            with out_pbf.open("rb") as fh:
                for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
                    out_h.update(chunk)
            out_digest = out_h.hexdigest()
            sha_tmp = out_dir / f".benelux_fr_de__osm.osm.pbf.sha256.tmp.{os.getpid()}"
            sha_tmp.write_text(f"{out_digest}  {out_pbf.name}\n", encoding="utf-8")
            os.replace(sha_tmp, out_sha)
            return {"status": "rebuilt", "output_pbf": out_pbf.as_posix(), "pbf_output_sha256": out_digest, "pbf_size_bytes": out_pbf.stat().st_size, "pbf_inputs_sha256": pbf_inputs_sha256, "included_osm": [k for k, _, _ in included], "excluded_osm": excluded}
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
