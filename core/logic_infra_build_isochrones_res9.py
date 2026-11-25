# core/logic_infra_build_isochrones_res9.py

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.infra_build_isochrones_res9 import InfraManifestPublisherMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_valhalla_cache import (
    prune_valhalla_cache,
    resolve_valhalla_cache_paths,
)
from tools.build_valhalla_isochrones import ValhallaIsochronesTool
from tools.mixins.build_valhalla_isochrones.mixin_iso_exporter import IsoExporterMixin

logger = logging.getLogger(__name__)


class InfraBuildIsochronesRes9Processor(InfraManifestPublisherMixin, BaseProcessor):
    """[REG-VAL-10], [REG-VAL-11], [REG-VAL-12] & [GLOBAL-ARC-52] Offline H3 Res 9 isochrones & infra_manifest publisher."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def _try_reuse_existing_isochrones(
        self,
        cache_info: Dict[str, Any],
        toi_name: str,
        min_tr_ratio: float,
    ) -> Optional[float]:
        out_path: Path = cache_info["isochrones_res9_path"]
        profile_manifest_path: Path = cache_info["profile_manifest_path"]
        if not (out_path.is_file() and profile_manifest_path.is_file()):
            return None
        doc = json.loads(profile_manifest_path.read_text(encoding="utf-8"))
        expected_hash = str(cache_info["tiles_hash"])
        if not isinstance(doc, dict) or doc.get("profile_id") != cache_info["profile_id"]:
            return None
        if doc.get("tiles_hash") != expected_hash and doc.get("graph_hash") != expected_hash:
            return None
        iso_meta = doc.get("tables", {}).get("valhalla_isochrones_res9")
        if not isinstance(iso_meta, dict) or iso_meta.get("toi") != toi_name:
            return None
        raw_ratio = iso_meta.get("transit_vs_pedestrian_ratio")
        if raw_ratio is None or float(raw_ratio) <= min_tr_ratio:
            return None
        contract = ParquetContractValidator.get_valhalla_isochrones_res9_contract()
        ParquetContractValidator.validate_file(
            self.conn, out_path, contract, require_misc=False, rule_tag="[REG-VAL-12]"
        )
        modes = iso_meta.get("modes")
        if isinstance(modes, dict) and modes:
            return IsoExporterMixin.verify_multimodal_gtfs_coverage(modes, min_ratio=min_tr_ratio)
        return float(raw_ratio)

    def process_build_isochrones_res9(
        self,
        run_dir: Path,
        out_dir: Path,
        skip_health_check: bool = True,
    ) -> Dict[str, Any]:
        cache_info = resolve_valhalla_cache_paths(self.config)
        tiles_hash = str(cache_info["tiles_hash"])
        profile_id = str(cache_info["profile_id"])
        out_path: Path = cache_info["isochrones_res9_path"]
        profile_manifest_path: Path = cache_info["profile_manifest_path"]
        toi_name = str(self.config["global.active_toi"]).strip().strip('"').strip("'")
        min_tr_ratio = float(self.config["global.valhalla_isochrone_min_transit_vs_ped_ratio"])
        force_rebuild = bool(self.config["infra_build_isochrones_res9.force_rebuild_isochrones"])

        reused_ratio = (
            None
            if force_rebuild
            else self._try_reuse_existing_isochrones(cache_info, toi_name, min_tr_ratio)
        )
        if reused_ratio is not None:
            status = "skipped_idempotent"
            ratio: Optional[float] = reused_ratio
            logger.info(
                f"[REG-VAL-12] Skipping offline isochrones rebuild (idempotent hit: TOI={toi_name}, "
                f"profile={profile_id}, ratio={ratio:.2f}x, file={out_path.as_posix()})."
            )
        else:
            res_iso = ValhallaIsochronesTool(config=self.config).execute(
                toi_override=toi_name,
                skip_health_check=skip_health_check,
                config_override=self.config,
            )
            ratio = res_iso["transit_vs_pedestrian_ratio"]
            status = "rebuilt"

        infra_manifest_path = self.publish_infra_manifest_atomic(
            config=self.config,
            graph_hash=tiles_hash,
            toi_name=toi_name,
            run_id=run_dir.name,
        )
        pruned_res: Optional[Dict[str, Any]] = None
        if bool(self.config["infra_build_isochrones_res9.prune_obsolete_cache"]):
            pruned_res = prune_valhalla_cache(self.config, prune_all=False)

        summary: Dict[str, Any] = {
            "status": status,
            "toi": toi_name,
            "tiles_hash": tiles_hash,
            "graph_hash": tiles_hash,
            "profile_id": profile_id,
            "output_path": out_path,
            "profile_manifest_path": profile_manifest_path.as_posix(),
            "transit_vs_pedestrian_ratio": ratio,
            "infra_manifest_path": infra_manifest_path.as_posix(),
            "pruned_cache": pruned_res if pruned_res is not None else "skipped",
        }
        if bool(self.config["infra_build_isochrones_res9.export_ascii_reports"]):
            self.generate_infra_isochrones_report(out_dir, summary)
        return summary
