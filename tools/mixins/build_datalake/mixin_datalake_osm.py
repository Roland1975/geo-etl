# tools/mixins/build_datalake/mixin_datalake_osm.py

import hashlib
import logging
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple
import zlib

from core.mixins.infra_build_valhalla_graph.mixin_infra_valhalla_docker import InfraValhallaDockerMixin

logger = logging.getLogger(__name__)

_DROP_NAME_RE = re.compile(r"^[a-z0-9_]+__[A-Za-z0-9._-]+$")


class DatalakeOsmMixin:
    """[GLOBAL-ARC-32] [TOOL-DEVEX-03] Drop naming validation, OSMHeader BBOX parsing & atomic PBF compilation."""

    @staticmethod
    def validate_drop_naming(drop_dir: Path) -> Dict[str, List[Tuple[str, Path]]]:
        if not drop_dir.is_dir():
            raise FileNotFoundError(f"[GLOBAL-ARC-32] Missing Bronze drop directory: '{drop_dir.as_posix()}'.")
        osm_dir, gtfs_dir = drop_dir / "osm", drop_dir / "gtfs"
        if not osm_dir.is_dir() or not gtfs_dir.is_dir():
            raise FileNotFoundError(f"[GLOBAL-ARC-32] Drop '{drop_dir.as_posix()}' must contain both 'osm/' and 'gtfs/' directories.")
        result: Dict[str, List[Tuple[str, Path]]] = {"osm": [], "gtfs": []}
        for kind, files in (
            ("osm", sorted(p for p in osm_dir.glob("*.osm.pbf") if p.is_file())),
            ("gtfs", sorted(p for p in gtfs_dir.rglob("*.zip") if p.is_file())),
        ):
            if not files:
                raise ValueError(f"[GLOBAL-ARC-32] No '{kind}' archives found under '{drop_dir.as_posix()}'.")
            seen_keys: Set[str] = set()
            for fpath in files:
                fname = fpath.name
                if not fname.isascii() or not _DROP_NAME_RE.fullmatch(fname):
                    raise ValueError(f"[GLOBAL-ARC-32] Invalid Bronze filename '{fname}' under '{kind}/' (expected ^[a-z0-9_]+__[A-Za-z0-9._-]+$).")
                src_key = fname.split("__", 1)[0]
                if src_key in seen_keys:
                    raise ValueError(f"[GLOBAL-ARC-32] Duplicate source key '{src_key}' in '{kind}/' of drop '{drop_dir.name}'.")
                seen_keys.add(src_key)
                result[kind].append((src_key, fpath))
        return result

    @staticmethod
    def read_osm_pbf_bbox(pbf_path: Path) -> Optional[Tuple[float, float, float, float]]:
        with pbf_path.open("rb") as fh:
            raw_len = fh.read(4)
            if len(raw_len) < 4:
                return None
            hdr_bytes = fh.read(struct.unpack(">I", raw_len)[0])
            blob_type, data_size, pos = "", 0, 0
            while pos < len(hdr_bytes):
                fn, wt = hdr_bytes[pos] >> 3, hdr_bytes[pos] & 7
                pos, val, shift = pos + 1, 0, 0
                while pos < len(hdr_bytes):
                    b = hdr_bytes[pos]
                    pos, val, shift = pos + 1, val | ((b & 0x7F) << shift), shift + 7
                    if not (b & 0x80):
                        break
                if wt == 2:
                    if fn == 1:
                        blob_type = hdr_bytes[pos : pos + val].decode("utf-8", errors="replace")
                    pos += val
                elif wt == 0 and fn == 3:
                    data_size = val
            if blob_type != "OSMHeader" or data_size <= 0:
                return None
            blob_bytes = fh.read(data_size)
        raw_data, z_data, pos = b"", b"", 0
        while pos < len(blob_bytes):
            fn, wt = blob_bytes[pos] >> 3, blob_bytes[pos] & 7
            pos, val, shift = pos + 1, 0, 0
            while pos < len(blob_bytes):
                b = blob_bytes[pos]
                pos, val, shift = pos + 1, val | ((b & 0x7F) << shift), shift + 7
                if not (b & 0x80):
                    break
            if wt == 2:
                if fn == 1:
                    raw_data = blob_bytes[pos : pos + val]
                elif fn == 3:
                    z_data = blob_bytes[pos : pos + val]
                pos += val
        payload = zlib.decompress(z_data) if z_data else raw_data
        bbox_msg, pos = b"", 0
        while pos < len(payload):
            fn, wt = payload[pos] >> 3, payload[pos] & 7
            pos, val, shift = pos + 1, 0, 0
            while pos < len(payload):
                b = payload[pos]
                pos, val, shift = pos + 1, val | ((b & 0x7F) << shift), shift + 7
                if not (b & 0x80):
                    break
            if wt == 2:
                if fn == 1:
                    bbox_msg = payload[pos : pos + val]
                    break
                pos += val
        if not bbox_msg:
            return None
        coords: Dict[int, float] = {}
        pos = 0
        while pos < len(bbox_msg):
            fn, wt = bbox_msg[pos] >> 3, bbox_msg[pos] & 7
            pos, val, shift = pos + 1, 0, 0
            while pos < len(bbox_msg):
                b = bbox_msg[pos]
                pos, val, shift = pos + 1, val | ((b & 0x7F) << shift), shift + 7
                if not (b & 0x80):
                    break
            if wt == 0 and fn in (1, 2, 3, 4):
                coords[fn] = ((val >> 1) ^ -(val & 1)) / 1e9
            elif wt == 2:
                pos += val
        return (coords[1], coords[4], coords[2], coords[3]) if all(k in coords for k in (1, 2, 3, 4)) else None

    @staticmethod
    def compute_bbox_overlap_ratio(pbf_bbox: Optional[Tuple[float, float, float, float]], target_bbox: Sequence[float]) -> float:
        if pbf_bbox is None:
            return 1.0
        p_min_lon, p_min_lat, p_max_lon, p_max_lat = pbf_bbox
        t_min_lon, t_min_lat, t_max_lon, t_max_lat = (float(target_bbox[i]) for i in range(4))
        iw = max(0.0, min(p_max_lon, t_max_lon) - max(p_min_lon, t_min_lon))
        ih = max(0.0, min(p_max_lat, t_max_lat) - max(p_min_lat, t_min_lat))
        p_area = max(0.0, (p_max_lon - p_min_lon) * (p_max_lat - p_min_lat))
        return 0.0 if (iw <= 0.0 or ih <= 0.0 or p_area <= 0.0) else round((iw * ih) / p_area, 6)

    @classmethod
    def compile_datalake_osm_pbf(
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
        out_pbf, out_sha = out_dir / "datalake_benelux_fr_de.osm.pbf", out_dir / "datalake_benelux_fr_de.osm.pbf.sha256"
        if not force and out_pbf.is_file() and out_sha.is_file() and prev_manifest is not None and "pbf_inputs_sha256" in prev_manifest and prev_manifest["pbf_inputs_sha256"] == pbf_inputs_sha256:
            return {"status": "skipped_idempotent", "output_pbf": out_pbf.as_posix(), "pbf_output_sha256": out_sha.read_text(encoding="utf-8").strip().split()[0], "pbf_size_bytes": out_pbf.stat().st_size, "pbf_inputs_sha256": pbf_inputs_sha256, "included_osm": [k for k, _, _ in included], "excluded_osm": excluded}
        work_dir = Path(str(config["engine.temp_dir"]).strip().strip('"').strip("'")) / f"datalake_osm_{os.getpid()}"
        shutil.rmtree(work_dir, ignore_errors=True)
        work_dir.mkdir(parents=True, exist_ok=True)
        bbox_str = f"{target_bbox[0]},{target_bbox[1]},{target_bbox[2]},{target_bbox[3]}"
        osmium_bin = shutil.which("osmium")
        try:
            merged_tmp = work_dir / "datalake_benelux_fr_de.osm.pbf"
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
                    raise RuntimeError("[GLOBAL-ARC-32] Neither 'osmium' nor 'docker' is available to compile Silver OSM PBF.")
                uid_gid = str(config["infra_build_valhalla_graph.valhalla_docker_uid_gid"]).strip().strip('"').strip("'") if "infra_build_valhalla_graph.valhalla_docker_uid_gid" in config else f"{os.getuid()}:{os.getgid()}"
                osm_host, work_host = InfraValhallaDockerMixin.resolve_dood_host_path(included[0][1].parent), InfraValhallaDockerMixin.resolve_dood_host_path(work_dir)
                extract_cmds = [f"osmium extract --bbox {bbox_str} --strategy=complete_ways -O -o /work/clip_{k}.osm.pbf /in_osm/{fp.name}" for k, fp, _ in included]
                clip_args = " ".join(f"/work/clip_{k}.osm.pbf" for k, _, _ in included)
                bash_script = "set -euo pipefail; apt-get update -qq && apt-get install -y -qq --no-install-recommends osmium-tool >/dev/null; " + "; ".join(extract_cmds) + f"; osmium merge --overwrite -o /work/datalake_benelux_fr_de.osm.pbf {clip_args}; chown {uid_gid} /work/datalake_benelux_fr_de.osm.pbf"
                d_res = subprocess.run(["docker", "run", "--rm", "-v", f"{osm_host}:/in_osm:ro", "-v", f"{work_host}:/work:rw", "debian:bookworm-slim", "bash", "-c", bash_script], capture_output=True, text=True, check=False)
                if d_res.returncode != 0:
                    raise RuntimeError(f"[GLOBAL-ARC-32] DooD osmium compile failed (rc={d_res.returncode}): {d_res.stderr.strip()[-500:]}")
            out_dir.mkdir(parents=True, exist_ok=True)
            stage_pbf = out_dir / f".datalake_benelux_fr_de.osm.pbf.tmp.{os.getpid()}"
            shutil.move(merged_tmp.as_posix(), stage_pbf.as_posix())
            os.replace(stage_pbf, out_pbf)
            out_h = hashlib.sha256()
            with out_pbf.open("rb") as fh:
                for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
                    out_h.update(chunk)
            out_digest = out_h.hexdigest()
            sha_tmp = out_dir / f".datalake_benelux_fr_de.osm.pbf.sha256.tmp.{os.getpid()}"
            sha_tmp.write_text(f"{out_digest}  {out_pbf.name}\n", encoding="utf-8")
            os.replace(sha_tmp, out_sha)
            return {"status": "rebuilt", "output_pbf": out_pbf.as_posix(), "pbf_output_sha256": out_digest, "pbf_size_bytes": out_pbf.stat().st_size, "pbf_inputs_sha256": pbf_inputs_sha256, "included_osm": [k for k, _, _ in included], "excluded_osm": excluded}
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
