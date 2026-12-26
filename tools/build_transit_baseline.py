# tools/build_transit_baseline.py

import argparse, ast, configparser, logging, sys
from pathlib import Path
from typing import Any, Dict, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config.settings import CONFIG, StrictConfig, get_latest_override_file, load_config
from core.utils.execution.exec_infra_locks import infra_swap_lock, restart_valhalla_services
from core.utils.utils_execution import prune_valhalla_cache
from tools.base_tool import BaseCLITool
from tools.mixins.build_transit_baseline import (
    GtfsCatalogMixin, GtfsExporterMixin, GtfsPrunerMixin, GtfsQueriesMixin,
    InfraCacheAdminMixin, InfraCachePurgeMixin, InfraLifecycleMixin,
)

logger = logging.getLogger(__name__)


class TransitBaselineTool(
    InfraCachePurgeMixin, InfraCacheAdminMixin, InfraLifecycleMixin,
    GtfsCatalogMixin, GtfsExporterMixin, GtfsQueriesMixin, GtfsPrunerMixin, BaseCLITool,
):
    """[REG-GEN-DAT-01], [REG-GTFS-01], [REG-VAL-06], [REG-VAL-11], [GLOBAL-ARC-31], [GLOBAL-ARC-52] & [TOOL-DEVEX-13] GTFS Baseline Builder & Infra Lifecycle CLI."""

    @classmethod
    def load_infra_config(cls, ini_dir_name: str = "ini", override_dir_name: Optional[str] = None) -> StrictConfig:
        """[GLOBAL-ARC-52] [REG-VAL-06] Resolve INFRA DAG config identically to main.py --dag infra."""
        ov_dir = Path(override_dir_name) if override_dir_name is not None else ((Path(__file__).resolve().parent.parent / "override") if ini_dir_name == "ini" else (Path(ini_dir_name) / "override"))
        latest_ov = get_latest_override_file(ov_dir, dag_prefix="INFRA")
        cfg: Optional[StrictConfig] = None
        if ini_dir_name == "ini" and latest_ov is None:
            cfg = load_config(ini_dir_name=ini_dir_name, override_dir_name=override_dir_name, apply_override=False, dag_name="infra")
        elif ini_dir_name == "ini" and latest_ov is not None:
            ov_parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
            ov_parser.read(str(latest_ov), encoding="utf-8")
            has_csv_ov = any(ov_parser.has_option("global", k) for k in ("perimeters_toi_cfg_csv", "gtfs_profiles_cfg_csv", "gtfs_prune_polygons_cfg_csv"))
            if not ov_parser.has_option("engine", "active_profile") and not ov_parser.has_section("perimeters_toi") and not ov_parser.has_option("dags.infra", "engine_profile") and not has_csv_ov:
                base_cfg = load_config(ini_dir_name="ini", override_dir_name=override_dir_name, apply_override=False, dag_name="infra")
                for section in ov_parser.sections():
                    for key, value in ov_parser.items(section):
                        v_str = value.strip()
                        v_low = v_str.lower()
                        if v_low.startswith("true") and (len(v_low) == 4 or v_low[4] in (";", "#", " ")): parsed: Any = True
                        elif v_low.startswith("false") and (len(v_low) == 5 or v_low[5] in (";", "#", " ")): parsed = False
                        else:
                            try: parsed = ast.literal_eval(v_str)
                            except (ValueError, SyntaxError): parsed = v_str
                        base_cfg[f"{section}.{key}"] = parsed
                active_toi = str(base_cfg["global.active_toi"])
                base_cfg["global.toi_name"], toi_key = active_toi, f"global.toi_{active_toi}"
                if toi_key in base_cfg: base_cfg["global.toi"], cfg = base_cfg[toi_key], base_cfg
                elif toi_key in CONFIG and str(base_cfg["global.active_gtfs_profile"]) == str(CONFIG["global.active_gtfs_profile"]):
                    base_cfg[toi_key] = list(CONFIG[toi_key]); base_cfg["global.toi"], cfg = base_cfg[toi_key], base_cfg
        if cfg is None:
            cfg = load_config(ini_dir_name=ini_dir_name, override_dir_name=override_dir_name, apply_override=True, dag_name="infra")
        ov_label = latest_ov.as_posix() if latest_ov is not None else "BASE_INI_ONLY"
        logger.info(f"[GLOBAL-ARC-52] [REG-VAL-06] TransitBaselineTool config loaded (dag=infra, override={ov_label}).")
        return cfg

    def __init__(self, root_dir: Path = Path("."), config: Optional[Dict[str, Any]] = None) -> None:
        if config is None:
            if root_dir != Path("."):
                resolved_root = root_dir.resolve()
                ini_dir = (resolved_root / "config/ini").as_posix() if (resolved_root / "config/ini").is_dir() else "ini"
                ov_dir: Optional[str] = (resolved_root / "override").as_posix()
            else:
                ini_dir, ov_dir = "ini", None
            config = self.load_infra_config(ini_dir_name=ini_dir, override_dir_name=ov_dir)
        super().__init__(root_dir=root_dir, config=config)

    @classmethod
    def restart_valhalla_services(cls, config: Dict[str, Any], skip_docker_recreate: Optional[bool] = None, action: str = "recreate") -> Dict[str, Any]:
        """[REG-VAL-10] [REG-VAL-06] [TOOL-DEVEX-06] [GLOBAL-ARC-46] Recreate, start or stop Dual-Valhalla containers under infra_swap_lock with cgroup v2 RSS telemetry."""
        return restart_valhalla_services(
            config,
            skip_docker_recreate=skip_docker_recreate,
            action=action,
            lock_ctx_factory=infra_swap_lock,
            log=logger,
        )

    def execute(
        self, config_override: Optional[Dict[str, Any]] = None, check_valhalla: bool = False, check_prereqs_only: bool = False,
        prune_cache: bool = False, prune_all: bool = False, infra_status: bool = False, infra_check: bool = False,
        offline: bool = False, infra_promote: Optional[str] = None, infra_rollback: Optional[str] = None, infra_cache_status: bool = False,
        infra_cache_purge: bool = False, valhalla_restart: bool = False, valhalla_stop: bool = False, valhalla_start: bool = False,
        profile_id: Optional[str] = None, toi_name: Optional[str] = None, h3_res6: Optional[str] = None,
        table_name: Optional[str] = None, all_cache: bool = False, dry_run: bool = False, show_hashes: bool = False,
    ) -> None:
        active_cfg = config_override if config_override is not None else self.config
        if infra_promote is not None:
            from tools.reproduce_script import ReproduceScriptTool
            res = self.promote_infra_profile(active_cfg, infra_promote)
            logger.info(f"[REG-VAL-11] [GLOBAL-ARC-52] Infra promoted: profile={res['profile_id']} rev={res['revision_id']} docker_recreated={res['docker_recreated']}")
            try:
                ReproduceScriptTool.refresh_after_promote(active_cfg, self.root_dir, dag_name="infra", promote_result=res)
            except (OSError, ValueError, KeyError, RuntimeError) as repro_exc:
                logger.warning(f"[TOOL-DEVEX-13] Non-blocking post-promote reproduce_e2e.sh refresh failed: {repro_exc}")
        elif infra_rollback is not None:
            res = self.rollback_infra_revision(active_cfg, revision_id=(infra_rollback or None))
            logger.info(f"[REG-VAL-11] [GLOBAL-ARC-52] Infra rolled back to {res['rolled_back_to_revision']} (new_rev={res['revision_id']}, docker_recreated={res['docker_recreated']})")
        elif valhalla_restart:
            self.restart_valhalla_services(active_cfg, action="recreate")
        elif valhalla_stop:
            self.restart_valhalla_services(active_cfg, action="stop")
        elif valhalla_start:
            self.restart_valhalla_services(active_cfg, action="start")
        elif infra_cache_status:
            self.render_infra_cache_status(active_cfg, profile_id=profile_id, toi_name=toi_name, show_hashes=show_hashes)
        elif infra_cache_purge:
            h3_list = [t.strip() for t in h3_res6.split(",") if t.strip()] if h3_res6 else None
            res = self.purge_infra_cache_selective(active_cfg, h3_res6_list=h3_list, profile_id=profile_id, table_name=table_name, all_cache=all_cache, dry_run=dry_run)
            logger.info(f"[REG-VAL-11] [GLOBAL-ARC-52] Selective cache purge (dry_run={res['dry_run']}): removed={res['removed_count']} freed_mb={res['freed_mb']} manifests={len(res['manifests_updated'])}")
        elif infra_status:
            self.render_infra_status(active_cfg)
        elif infra_check:
            self.run_infra_check(active_cfg, offline=offline)
        elif prune_cache:
            res = prune_valhalla_cache(active_cfg, prune_all=prune_all)
            logger.info(f"[REG-VAL-11] Pruned Valhalla cache (active={res['active_fingerprint']}): kept={res['kept']} removed={res['removed']} freed_mb={res['freed_mb']}")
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
    "TransitBaselineTool", "_unzip_and_set_permissions", "_prune_and_patch_gtfs", "_extract_gtfs_parquets",
    "build_baseline", "check_valhalla_multimodal_health", "load_gtfs_sources_cfg", "load_gtfs_route_types_cfg", "prune_valhalla_cache",
]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Build GTFS transit baseline, check/promote/rollback Infra, or prune cache.")
    parser.add_argument("--check-valhalla", action="store_true", help="Verify OSM/GTFS prerequisites and live Valhalla multimodal probes.")
    parser.add_argument("--check-prereqs", action="store_true", help="Verify OSM PBF and GTFS folder prerequisites only.")
    parser.add_argument("--prune-valhalla-cache", action="store_true", help="Remove obsolete fingerprinted Valhalla Parquet cache directories.")
    parser.add_argument("--prune-all", action="store_true", help="Remove all Valhalla Parquet cache directories including the active fingerprint.")
    parser.add_argument("--infra-status", action="store_true", help="Display infra_v3 manifest, symlink, revisions, Parquet volumes and Valhalla health.")
    parser.add_argument("--infra-check", action="store_true", help="Fail-Fast verification of infra_v3 manifests, active symlink and live Valhalla probes (use --offline to skip live HTTP probes).")
    parser.add_argument("--infra-promote", type=str, default=None, help="Promote a compiled infra_v3 profile_id or REV_* revision atomically.")
    parser.add_argument("--infra-rollback", nargs="?", const="", default=None, help="Rollback active INFRA pointer to previous_revision_id or explicit REV_*.")
    parser.add_argument("--infra-cache-status", action="store_true", help="Display H3 Res 6 Valhalla cache partition status and TOI coverage.")
    parser.add_argument("--infra-cache-purge", action="store_true", help="Selectively purge H3 Res 6 Valhalla cache partitions, tables or profiles.")
    parser.add_argument("--valhalla-restart", action="store_true", help="Recreate Dual-Valhalla containers under infra_swap_lock and verify multimodal health.")
    parser.add_argument("--valhalla-stop", action="store_true", help="Stop Dual-Valhalla containers under infra_swap_lock and log cgroup v2 RSS delta.")
    parser.add_argument("--valhalla-start", action="store_true", help="Start Dual-Valhalla containers under infra_swap_lock and verify multimodal health.")
    parser.add_argument("--profile", type=str, default=None, help="Target GTFS profile_id for cache status or selective purge.")
    parser.add_argument("--toi", type=str, default=None, help="Target TOI name for cache coverage inspection.")
    parser.add_argument("--h3-res6", type=str, default=None, help="Comma-separated H3 Res 6 cell hex IDs to purge selectively.")
    parser.add_argument("--table", type=str, default=None, help="Target Valhalla cache table name for selective purge.")
    parser.add_argument("--all", action="store_true", help="Explicitly allow purging all 4 tables in the active tiles_hash cache.")
    parser.add_argument("--dry-run", action="store_true", help="Preview selective cache purge without deleting files or mutating manifests.")
    parser.add_argument("--offline", action="store_true", help="Skip live Valhalla HTTP probes during --infra-check (validates disk infra_v3/h3_res6_v3 socle with Dual-Valhalla stopped).")
    parser.add_argument("--hashes", action="store_true", help="Display detailed graph/bundle hashes and full missing H3 Res 6 tile list during --infra-cache-status.")
    cli_args = parser.parse_args()
    TransitBaselineTool().execute(
        check_valhalla=bool(cli_args.check_valhalla), check_prereqs_only=bool(cli_args.check_prereqs),
        prune_cache=bool(cli_args.prune_valhalla_cache), prune_all=bool(cli_args.prune_all),
        infra_status=bool(cli_args.infra_status), infra_check=bool(cli_args.infra_check), offline=bool(cli_args.offline),
        infra_promote=cli_args.infra_promote, infra_rollback=cli_args.infra_rollback,
        infra_cache_status=bool(cli_args.infra_cache_status), infra_cache_purge=bool(cli_args.infra_cache_purge),
        valhalla_restart=bool(cli_args.valhalla_restart), valhalla_stop=bool(cli_args.valhalla_stop),
        valhalla_start=bool(cli_args.valhalla_start), profile_id=cli_args.profile, toi_name=cli_args.toi,
        h3_res6=cli_args.h3_res6, table_name=cli_args.table, all_cache=bool(cli_args.all), dry_run=bool(cli_args.dry_run),
        show_hashes=bool(cli_args.hashes),
    )
