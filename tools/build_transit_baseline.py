# tools/build_transit_baseline.py

import argparse
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

sys.path.append(str(Path(__file__).parent.parent))
from config.settings import CONFIG
from core.engine import get_duckdb_connection
from core.utils.stats.stats_ascii_formatter import format_ascii_table
from core.utils.utils_execution import (
    compute_valhalla_graph_fingerprint,
    prune_valhalla_cache,
    resolve_valhalla_cache_paths,
)
from tools.base_tool import BaseCLITool
from tools.mixins.build_transit_baseline import GtfsCatalogMixin, GtfsExporterMixin, GtfsPrunerMixin, GtfsQueriesMixin

logger = logging.getLogger(__name__)


class TransitBaselineTool(GtfsCatalogMixin, GtfsExporterMixin, GtfsQueriesMixin, GtfsPrunerMixin, BaseCLITool):
    """[REG-GEN-DAT-01], [REG-GTFS-01], [REG-VAL-06], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] GTFS Baseline Builder, Infra Status & Health Guard."""

    @classmethod
    def render_infra_status(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        live_hash, _ = compute_valhalla_graph_fingerprint(config)
        cache_info = resolve_valhalla_cache_paths(config)
        manifest_p = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
        tiles_base = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
        gtfs_rel = str(config["global.gtfs_release"]).strip().strip('"').strip("'")
        tb_dir = Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'")) / gtfs_rel
        active_link = tiles_base / "active"
        active_target = os.readlink(active_link) if active_link.is_symlink() else "MISSING"

        manifest_doc: Dict[str, Any] = {}
        manifest_status = "MISSING"
        if manifest_p.is_file():
            manifest_doc = json.loads(manifest_p.read_text(encoding="utf-8"))
            manifest_status = "OK" if manifest_doc.get("graph_hash") == live_hash else "HASH_MISMATCH"

        try:
            hc = cls.check_valhalla_multimodal_health(config, check_http=True)
            health_status = "OK (" + ", ".join(
                f"{u}: {v['multimodal_time_s']:.0f}s" for u, v in sorted(hc["endpoints"].items())
            ) + ")"
        except Exception as exc:
            health_status = f"UNHEALTHY ({exc})"

        summary_rows: List[Tuple[str, ...]] = [
            ("live_graph_hash", live_hash),
            ("manifest_path", f"{manifest_p.as_posix()} [{manifest_status}]"),
            ("manifest_graph_hash", str(manifest_doc.get("graph_hash", "NONE"))),
            ("manifest_producer_run", str(manifest_doc.get("producer_run_id", "NONE"))),
            ("isochrones_tois", ", ".join(manifest_doc.get("isochrones_coverage_tois", [])) or "NONE"),
            ("active_symlink", f"{active_link.as_posix()} -> {active_target}"),
            ("valhalla_http_health", health_status),
        ]
        pq_rows: List[Tuple[str, ...]] = []
        pq_files = sorted(tb_dir.glob("*.parquet")) if tb_dir.is_dir() else []
        c_dir: Path = cache_info["cache_dir"]
        if c_dir.is_dir():
            pq_files.extend(sorted(c_dir.glob("*.parquet")))
        if pq_files:
            conn = get_duckdb_connection(config, context_id="infra_status_meta")
            try:
                for pf in pq_files:
                    esc = pf.as_posix().replace("'", "''")
                    row = conn.execute(f"SELECT num_rows FROM parquet_file_metadata('{esc}')").fetchone()
                    n_rows = int(row[0]) if row and row[0] is not None else 0
                    mb = pf.stat().st_size / (1024.0 * 1024.0)
                    pq_rows.append((pf.as_posix(), f"{n_rows:,}", f"{mb:.3f}"))
            finally:
                conn.close()

        print("=== 🏗️ GEO-ETL INFRA STATUS (infra_v2) ===")
        print(format_ascii_table(("Component", "State"), summary_rows))
        if pq_rows:
            print("\n--- Compiled Infra Parquets (parquet_file_metadata) ---")
            print(format_ascii_table(("Parquet Path", "Rows", "Size_MB"), pq_rows))
        return {
            "live_graph_hash": live_hash,
            "manifest_status": manifest_status,
            "active_target": active_target,
            "health_status": health_status,
            "parquets": len(pq_rows),
        }

    @classmethod
    def run_infra_check(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        live_hash, _ = compute_valhalla_graph_fingerprint(config)
        manifest_p = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
        tiles_base = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
        gtfs_rel = str(config["global.gtfs_release"]).strip().strip('"').strip("'")
        tb_dir = Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'")) / gtfs_rel
        tb_manifest_p = tb_dir / "transit_baseline_manifest.json"
        tiles_manifest_p = tiles_base / live_hash / "valhalla_tiles_manifest.json"
        cache_manifest_p = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'")) / live_hash / "cache_manifest.json"
        active_link = tiles_base / "active"

        errors: List[str] = []
        if not manifest_p.is_file():
            errors.append(f"Missing infra_manifest.json: {manifest_p}")
        elif json.loads(manifest_p.read_text(encoding="utf-8")).get("graph_hash") != live_hash:
            errors.append(f"infra_manifest graph_hash != live={live_hash}")
        if not active_link.is_symlink() or os.readlink(active_link) != live_hash:
            cur_t = os.readlink(active_link) if active_link.is_symlink() else "MISSING"
            errors.append(f"active symlink mismatch: {cur_t} != {live_hash}")
        if not tiles_manifest_p.is_file():
            errors.append(f"Missing valhalla_tiles_manifest.json: {tiles_manifest_p}")
        elif json.loads(tiles_manifest_p.read_text(encoding="utf-8")).get("graph_hash") != live_hash:
            errors.append(f"valhalla_tiles_manifest graph_hash != live={live_hash}")
        if not tb_manifest_p.is_file():
            errors.append(f"Missing transit_baseline_manifest.json: {tb_manifest_p}")
        if tb_dir.is_dir():
            for pf in sorted(tb_dir.glob("*.parquet")):
                meta = pq.read_metadata(pf.as_posix())
                codec = str(meta.row_group(0).column(0).compression).upper() if int(meta.num_row_groups) > 0 and int(meta.num_columns) > 0 else "UNKNOWN"
                if codec != "ZSTD":
                    errors.append(f"Non-ZSTD compression on {pf.name}: {codec}")
        if not cache_manifest_p.is_file():
            errors.append(f"Missing cache_manifest.json: {cache_manifest_p}")
        elif json.loads(cache_manifest_p.read_text(encoding="utf-8")).get("graph_fingerprint") != live_hash:
            errors.append(f"cache_manifest graph_fingerprint != live={live_hash}")
        if errors:
            tagged_msg = "[REG-VAL-06] [GLOBAL-ARC-52] Infra check failed: " + " ; ".join(errors)
            logger.error(tagged_msg)
            raise RuntimeError(tagged_msg)

        hc = cls.check_valhalla_multimodal_health(config, check_http=True)
        logger.info(f"[REG-VAL-06] [GLOBAL-ARC-52] Infra check OK (graph_hash={live_hash}, active->{live_hash}).")
        return {"graph_hash": live_hash, "health": hc}

    def execute(
        self,
        config_override: Optional[Dict[str, Any]] = None,
        check_valhalla: bool = False,
        check_prereqs_only: bool = False,
        prune_cache: bool = False,
        prune_all: bool = False,
        infra_status: bool = False,
        infra_check: bool = False,
    ) -> None:
        active_cfg = config_override if config_override is not None else self.config
        if infra_status:
            self.render_infra_status(active_cfg)
        elif infra_check:
            self.run_infra_check(active_cfg)
        elif prune_cache:
            res = prune_valhalla_cache(active_cfg, prune_all=prune_all)
            logger.info(
                f"[REG-VAL-11] Pruned Valhalla cache (active={res['active_fingerprint']}): "
                f"kept={res['kept']} removed={res['removed']} freed_mb={res['freed_mb']}"
            )
        elif check_valhalla or check_prereqs_only:
            self.check_valhalla_multimodal_health(active_cfg, check_http=not check_prereqs_only)
        else:
            self.build_baseline(active_cfg)


_unzip_and_set_permissions = TransitBaselineTool._unzip_and_set_permissions
_prune_and_patch_gtfs = TransitBaselineTool._prune_and_patch_gtfs
_extract_gtfs_parquets = TransitBaselineTool._extract_gtfs_parquets
build_baseline = TransitBaselineTool.build_baseline
check_valhalla_multimodal_health = TransitBaselineTool.check_valhalla_multimodal_health
load_gtfs_sources_cfg = TransitBaselineTool.load_gtfs_sources_cfg
load_gtfs_route_types_cfg = TransitBaselineTool.load_gtfs_route_types_cfg

__all__ = [
    "TransitBaselineTool",
    "_unzip_and_set_permissions",
    "_prune_and_patch_gtfs",
    "_extract_gtfs_parquets",
    "build_baseline",
    "check_valhalla_multimodal_health",
    "load_gtfs_sources_cfg",
    "load_gtfs_route_types_cfg",
    "prune_valhalla_cache",
]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Build GTFS transit baseline, check Valhalla/Infra health, or prune cache.")
    parser.add_argument("--check-valhalla", action="store_true", help="Verify OSM/GTFS prerequisites and live Valhalla multimodal probes.")
    parser.add_argument("--check-prereqs", action="store_true", help="Verify OSM PBF and GTFS folder prerequisites only.")
    parser.add_argument("--prune-valhalla-cache", action="store_true", help="Remove obsolete fingerprinted Valhalla Parquet cache directories.")
    parser.add_argument("--prune-all", action="store_true", help="Remove all Valhalla Parquet cache directories including the active fingerprint.")
    parser.add_argument("--infra-status", action="store_true", help="Display infra_v2 manifest, symlink, Parquet volumes and Valhalla health.")
    parser.add_argument("--infra-check", action="store_true", help="Fail-Fast verification of infra_v2 manifests, active symlink and live Valhalla probes.")
    cli_args = parser.parse_args()
    TransitBaselineTool(config=CONFIG).execute(
        check_valhalla=bool(cli_args.check_valhalla),
        check_prereqs_only=bool(cli_args.check_prereqs),
        prune_cache=bool(cli_args.prune_valhalla_cache),
        prune_all=bool(cli_args.prune_all),
        infra_status=bool(cli_args.infra_status),
        infra_check=bool(cli_args.infra_check),
    )
