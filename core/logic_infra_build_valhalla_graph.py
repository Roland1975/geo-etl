# core/logic_infra_build_valhalla_graph.py

import csv
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.infra_build_valhalla_graph import InfraValhallaDockerMixin
from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint

logger = logging.getLogger(__name__)

_VBT_PATCH_CMD = (
    'python3 -c "import struct,os,sys;b=bytearray(open(sys.argv[1],sys.argv[2]).read());'
    'b[2705487:2705491]=struct.pack(sys.argv[3],-4789);open(sys.argv[4],sys.argv[5]).write(b);'
    'os.chmod(sys.argv[4],0o755)" /usr/local/bin/valhalla_build_tiles rb "<i" /tmp/vbt wb'
)
_CLEAR_BIKE_BIT_CMD = (
    'python3 -c "import glob,struct,sys;g,rb,wb,fq,fi,m=sys.argv[1:7];'
    '[open(p,wb).write(b) for p in glob.glob(g) for b in [bytearray(open(p,rb).read())] '
    'for q5 in [struct.unpack(fq,b[40:48])[0]] '
    'for nc,ec,tc in [(q5&0x1fffff,(q5>>21)&0x1fffff,struct.unpack(fi,b[48:52])[0]&0x3fffff)] '
    'for eo in [272+nc*32+tc*8] '
    'if [b.__setitem__(slice(eo+i*48+24,eo+i*48+32),'
    'struct.pack(fq,struct.unpack(fq,b[eo+i*48+24:eo+i*48+32])[0]&~0x4004)) '
    'for i in range(ec) if (m in p or (struct.unpack(fq,b[eo+i*48:eo+i*48+8])[0]&7)==3) '
    'and (struct.unpack(fq,b[eo+i*48+24:eo+i*48+32])[0]&0x4004)]]" '
    '"/custom_files/valhalla_tiles/[0123]/000/*/*.gph" rb wb "<Q" "<I" "/3/"'
)


class InfraBuildValhallaGraphProcessor(InfraValhallaDockerMixin, BaseProcessor):
    """[REG-VAL-10], [REG-VAL-11] & [GLOBAL-ARC-52] Isolated UID 1000:1000 Valhalla 3.5.1 multimodal graph builder."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def _is_graph_idempotent(self, tiles_dir: Path, graph_hash: str) -> Optional[Dict[str, Any]]:
        manifest_path = tiles_dir / "valhalla_tiles_manifest.json"
        tar_path = tiles_dir / "valhalla_tiles.tar"
        vjson_path = tiles_dir / "valhalla.json"
        if not (manifest_path.is_file() and tar_path.is_file() and vjson_path.is_file()):
            return None
        try:
            doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if isinstance(doc, dict) and (doc.get("tiles_hash") == graph_hash or doc.get("graph_hash") == graph_hash):
            return doc
        return None

    def _resolve_osm_bundle_pbfs(self, osm_pbf_path: Path) -> Tuple[str, List[Path]]:
        bundle_id = (
            str(self.config["global.active_osm_bundle"]).strip().strip('"').strip("'")
            if "global.active_osm_bundle" in self.config
            else "be_national"
        )
        if "global.osm_sources_cfg_csv" not in self.config:
            return bundle_id, [osm_pbf_path]
        cfg_p = Path(str(self.config["global.osm_sources_cfg_csv"]).strip().strip('"').strip("'"))
        if not cfg_p.is_file():
            raise FileNotFoundError(f"[REG-VAL-11] [GLOBAL-ARC-25] Missing osm_sources_cfg CSV: {cfg_p}")
        reader = csv.DictReader(
            [ln for ln in cfg_p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        )
        rows = [
            r for r in reader
            if r["osm_bundle_id"].strip() == bundle_id and r["enabled"].strip().lower() == "true"
        ]
        if not rows:
            raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-25] Unknown or empty active_osm_bundle '{bundle_id}' in {cfg_p}")
        rows.sort(key=lambda r: (int(r["merge_order"].strip()), r["osm_source_id"].strip()))
        if len(rows) == 1:
            return bundle_id, [osm_pbf_path]
        return bundle_id, [osm_pbf_path.parent / r["pbf_filename"].strip() for r in rows]

    def _prepare_input_pbf(
        self,
        bundle_id: str,
        pbf_paths: List[Path],
        osm_rel: str,
        tiles_base: Path,
        fp_manifest: Dict[str, Any],
    ) -> Path:
        if len(pbf_paths) == 1:
            return pbf_paths[0]
        for p in pbf_paths:
            if not p.is_file():
                raise FileNotFoundError(
                    f"[REG-VAL-10] [GLOBAL-ARC-27] Missing multi-PBF source for bundle '{bundle_id}': {p}"
                )
        expected_sha = hashlib.sha256(
            json.dumps(fp_manifest["osm_pbfs"], sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        merged_dir = tiles_base.parent / "osm_merged" / osm_rel
        merged_pbf = merged_dir / f"{bundle_id}.osm.pbf"
        sidecar = Path(f"{merged_pbf.as_posix()}.sha256")
        if merged_pbf.is_file() and sidecar.is_file() and sidecar.read_text(encoding="utf-8").strip() == expected_sha:
            logger.info(
                f"[REG-VAL-10] [REG-VAL-11] Reusing cached merged PBF for bundle '{bundle_id}': {merged_pbf.as_posix()}."
            )
            return merged_pbf
        osmium_bin = shutil.which("osmium")
        docker_bin = None if osmium_bin is not None else shutil.which("docker")
        if osmium_bin is None and docker_bin is None:
            raise FileNotFoundError(
                f"[REG-VAL-10] [GLOBAL-ARC-27] Required 'osmium' binary not found in PATH for multi-PBF bundle '{bundle_id}'."
            )
        merged_dir.mkdir(parents=True, exist_ok=True)
        tmp_pbf = merged_dir / f".tmp.{os.getpid()}.{bundle_id}.osm.pbf"
        tmp_sha = merged_dir / f".{bundle_id}.osm.pbf.sha256.tmp.{os.getpid()}"
        if osmium_bin is not None:
            cmd = [osmium_bin, "merge", "--overwrite", "-o", tmp_pbf.as_posix(), *[p.as_posix() for p in pbf_paths]]
        else:
            logger.warning(
                f"[REG-VAL-10] Local 'osmium' binary absent from PATH; falling back to ephemeral DooD debian:bookworm-slim "
                f"osmium-tool container for multi-PBF bundle '{bundle_id}'."
            )
            uid_gid = str(self.config["infra_build_valhalla_graph.valhalla_docker_uid_gid"]).strip().strip('"').strip("'")
            in_args = " ".join(f"/osm/{p.name}" for p in pbf_paths)
            dood_bash = (
                f"apt-get update -qq && apt-get install -y -qq --no-install-recommends osmium-tool && "
                f"osmium merge --overwrite -o /out/{tmp_pbf.name} {in_args} && chown {uid_gid} /out/{tmp_pbf.name}"
            )
            cmd = [
                str(docker_bin), "run", "--rm",
                "-v", f"{self.resolve_dood_host_path(pbf_paths[0].parent)}:/osm:ro",
                "-v", f"{self.resolve_dood_host_path(merged_dir)}:/out:rw",
                "debian:bookworm-slim", "bash", "-c", dood_bash,
            ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            os.replace(tmp_pbf, merged_pbf)
            tmp_sha.write_text(f"{expected_sha}\n", encoding="utf-8")
            os.replace(tmp_sha, sidecar)
        except Exception as exc:
            tmp_pbf.unlink(missing_ok=True)
            tmp_sha.unlink(missing_ok=True)
            stderr_msg = (getattr(exc, "stderr", "") or "").strip()
            logger.error(f"[REG-VAL-10] [GLOBAL-ARC-27] osmium merge failed for bundle '{bundle_id}': {exc} | stderr={stderr_msg}")
            raise RuntimeError(
                f"[REG-VAL-10] [GLOBAL-ARC-27] osmium merge failed for bundle '{bundle_id}': {exc} | stderr={stderr_msg}"
            ) from exc
        logger.info(
            f"[REG-VAL-10] [REG-VAL-11] Merged {len(pbf_paths)} PBFs into {merged_pbf.as_posix()} (sha256={expected_sha[:16]})."
        )
        return merged_pbf

    def process_build_valhalla_graph(self, run_dir: Path, out_dir: Path) -> Dict[str, Any]:
        tiles_hash, fp_manifest = compute_valhalla_graph_fingerprint(self.config)
        gtfs_bundle_hash = str(fp_manifest["gtfs_bundle_hash"])
        active_profile = resolve_active_gtfs_profile(self.config)
        tiles_base = Path(str(self.config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
        tiles_dir = tiles_base / tiles_hash
        manifest_path = tiles_dir / "valhalla_tiles_manifest.json"
        force_rebuild = bool(self.config["infra_build_valhalla_graph.force_rebuild"])
        workarounds = ["vbt_sigsegv_-4789", "clear_kBicycleAccess_0x4004"]
        osm_bundle_id = (
            str(self.config["global.active_osm_bundle"]).strip().strip('"').strip("'")
            if "global.active_osm_bundle" in self.config
            else "be_national"
        )

        existing_manifest = None if force_rebuild else self._is_graph_idempotent(tiles_dir, tiles_hash)
        if existing_manifest is not None:
            logger.info(
                f"[REG-VAL-10] [REG-VAL-11] Skipping Valhalla Docker build (idempotent hit: tiles_hash={tiles_hash})."
            )
            status = "skipped_idempotent"
            tar_size = int((tiles_dir / "valhalla_tiles.tar").stat().st_size)
            vjson_sha = str(existing_manifest.get("valhalla_json_sha256", ""))
        else:
            osm_pbf_path = Path(str(self.config["global.valhalla_osm_pbf_path"]).strip().strip('"').strip("'"))
            ref_date = str(active_profile["transit_reference_date"])
            st_win = str(active_profile["stop_times_window"])
            osm_rel = str(self.config["global.osm_release"]).strip().strip('"').strip("'")
            gtfs_patched_dir = (
                Path(str(self.config["global.gtfs_patched_base_dir"]).strip().strip('"').strip("'"))
                / gtfs_bundle_hash
            )
            osm_bundle_id, pbf_paths = self._resolve_osm_bundle_pbfs(osm_pbf_path)
            if not gtfs_patched_dir.is_dir() or (len(pbf_paths) == 1 and not pbf_paths[0].is_file()):
                raise FileNotFoundError(
                    f"[REG-VAL-10] [GLOBAL-ARC-27] Missing Valhalla build inputs: "
                    f"pbf={pbf_paths[0]}, gtfs_patched={gtfs_patched_dir}"
                )
            effective_pbf = self._prepare_input_pbf(osm_bundle_id, pbf_paths, osm_rel, tiles_base, fp_manifest)
            for sub in ("admin_data", "transit_tiles", "timezone_data", "valhalla_tiles"):
                (tiles_dir / sub).mkdir(parents=True, exist_ok=True)

            image = str(self.config["infra_build_valhalla_graph.valhalla_docker_image"]).strip().strip('"').strip("'")
            uid_gid = str(self.config["infra_build_valhalla_graph.valhalla_docker_uid_gid"]).strip().strip('"').strip("'")
            max_cache = int(self.config["infra_build_valhalla_graph.mjolnir_max_cache_size"])
            mounts: List[Tuple[str, str, str]] = [
                (self.resolve_dood_host_path(tiles_dir), "/custom_files", "rw"),
                (self.resolve_dood_host_path(effective_pbf.parent), "/osm", "ro"),
                (self.resolve_dood_host_path(gtfs_patched_dir), "/gtfs_feeds", "ro"),
            ]
            pbf_name = effective_pbf.name
            substeps = [
                (
                    "20.1_config_support",
                    f"valhalla_build_config --mjolnir-max-cache-size {max_cache} "
                    "--mjolnir-tile-dir /custom_files/valhalla_tiles "
                    "--mjolnir-tile-extract /custom_files/valhalla_tiles.tar "
                    "--mjolnir-timezone /custom_files/timezone_data/timezones.sqlite "
                    "--mjolnir-admin /custom_files/admin_data/admins.sqlite "
                    "--mjolnir-transit-dir /custom_files/transit_tiles "
                    "--mjolnir-transit-feeds-dir /gtfs_feeds > /custom_files/valhalla.json && "
                    f"valhalla_build_admins -c /custom_files/valhalla.json /osm/{pbf_name} && "
                    "valhalla_build_timezones /custom_files/valhalla.json > /custom_files/timezone_data/timezones.sqlite",
                ),
                (
                    "20.2_ingest_convert_transit",
                    "valhalla_ingest_transit -c /custom_files/valhalla.json && "
                    "valhalla_convert_transit -c /custom_files/valhalla.json",
                ),
                (
                    "20.3_build_tiles",
                    f"rm -rf /custom_files/valhalla_tiles/* /custom_files/valhalla_tiles.tar && "
                    f"{_VBT_PATCH_CMD} && /tmp/vbt -c /custom_files/valhalla.json /osm/{pbf_name} && "
                    f"{_CLEAR_BIKE_BIT_CMD}",
                ),
                (
                    "20.4_build_tar",
                    "valhalla_build_extract -c /custom_files/valhalla.json -v",
                ),
            ]
            for label, bash_cmd in substeps:
                self.run_valhalla_docker_substep(image, uid_gid, mounts, bash_cmd, label, run_dir)

            tar_path = tiles_dir / "valhalla_tiles.tar"
            vjson_path = tiles_dir / "valhalla.json"
            if not tar_path.is_file() or not vjson_path.is_file():
                raise FileNotFoundError(
                    f"[REG-VAL-10] [GLOBAL-ARC-27] Expected Valhalla build artifacts missing in {tiles_dir}"
                )
            tar_size = int(tar_path.stat().st_size)
            vjson_sha = hashlib.sha256(vjson_path.read_bytes()).hexdigest()
            self.write_valhalla_tiles_manifest_atomic(
                tiles_dir,
                {
                    "schema_version": "infra_v3",
                    "tiles_hash": tiles_hash,
                    "graph_hash": tiles_hash,
                    "gtfs_bundle_hash": gtfs_bundle_hash,
                    "osm_bundle_id": osm_bundle_id,
                    "osm_release": osm_rel,
                    "transit_reference_date": ref_date,
                    "stop_times_window": st_win,
                    "producer_run_id": run_dir.name,
                    "valhalla_tiles_tar_size_bytes": tar_size,
                    "valhalla_json_sha256": vjson_sha,
                    "workarounds_applied": workarounds,
                },
            )
            status = "rebuilt"

        summary: Dict[str, Any] = {
            "status": status,
            "tiles_hash": tiles_hash,
            "graph_hash": tiles_hash,
            "gtfs_bundle_hash": gtfs_bundle_hash,
            "osm_bundle_id": osm_bundle_id,
            "tiles_dir": tiles_dir.as_posix(),
            "valhalla_tiles_tar_size_bytes": tar_size,
            "valhalla_json_sha256": vjson_sha,
            "workarounds_applied": workarounds,
            "manifest_path": manifest_path.as_posix(),
        }
        if bool(self.config["infra_build_valhalla_graph.export_ascii_reports"]):
            self.generate_infra_valhalla_graph_report(out_dir, summary)
        return summary
