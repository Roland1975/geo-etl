# core/logic_overture_fetch_raw.py

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple

from core.base_processor import BaseProcessor
from core.mixins.overture_fetch_raw import OvertureDownloaderMixin
from core.utils.utils_execution import overture_swap_lock
from core.utils.utils_geometry import compute_halo_bbox, load_perimeter_spec
from core.utils.utils_time_capsule import resolve_run_traceability

logger = logging.getLogger(__name__)


class OvertureFetchRawLogic(OvertureDownloaderMixin, BaseProcessor):
    """[REG-DL-02], [REG-DL-03], [GLOBAL-ARC-11] & [GLOBAL-ARC-52] Atomic staging download & idempotent Overture Bronze fetcher."""

    def __init__(self, conn: Any = None, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def _resolve_fetch_params(self) -> Dict[str, Any]:
        candidate_release = str(self.config["overture_fetch_raw.candidate_release"]).strip().strip('"').strip("'")
        candidate_dataset = str(self.config["overture_fetch_raw.candidate_dataset"]).strip().strip('"').strip("'")
        overture_base_dir = Path(str(self.config["global.overture_base_dir"]).strip().strip('"').strip("'"))
        if candidate_dataset in ("datalake", "regional_datalake") and "global.overture_datalake_bbox" in self.config:
            fetch_bbox = [float(v) for v in self.config["global.overture_datalake_bbox"]]
        else:
            toi_key = f"global.toi_{candidate_dataset}"
            if toi_key not in self.config:
                logger.error(
                    f"[GLOBAL-CFG-2] [REG-DL-03] Unknown dataset '{candidate_dataset}': missing INI key '{toi_key}'."
                )
                raise KeyError(
                    f"[GLOBAL-CFG-2] [REG-DL-03] Unknown dataset '{candidate_dataset}': missing INI key '{toi_key}'."
                )
            dataset_bbox = [float(v) for v in self.config[toi_key]]
            cfg_halo_km = float(self.config["global.halo_buffer_km"])
            ds_spec = load_perimeter_spec(self.config, candidate_dataset, require_enabled=False)
            ds_halo_km = float(ds_spec["halo_buffer_km"]) if ds_spec is not None else 0.0
            active_toi = str(self.config["global.active_toi"]).strip() if "global.active_toi" in self.config else ""
            if active_toi == candidate_dataset or ds_spec is None:
                fetch_bbox = compute_halo_bbox(dataset_bbox, max(cfg_halo_km, ds_halo_km))
            else:
                ds_bbox_exp = compute_halo_bbox(dataset_bbox, ds_halo_km)
                active_toi_key = f"global.toi_{active_toi}"
                if active_toi and active_toi_key in self.config:
                    toi_halo = compute_halo_bbox(self.config[active_toi_key], cfg_halo_km)
                    fetch_bbox = [
                        min(ds_bbox_exp[0], toi_halo[0]),
                        min(ds_bbox_exp[1], toi_halo[1]),
                        max(ds_bbox_exp[2], toi_halo[2]),
                        max(ds_bbox_exp[3], toi_halo[3]),
                    ]
                else:
                    fetch_bbox = ds_bbox_exp
        min_lon, min_lat, max_lon, max_lat = fetch_bbox
        return {
            "candidate_release": candidate_release,
            "candidate_dataset": candidate_dataset,
            "overture_base_dir": overture_base_dir,
            "bbox": fetch_bbox,
            "bbox_str": f"{min_lon},{min_lat},{max_lon},{max_lat}",
            "lean_mode": bool(self.config["overture_fetch_raw.lean_mode"]),
            "force_refetch": bool(self.config["overture_fetch_raw.force_refetch"]),
            "connect_timeout_sec": int(self.config["overture_fetch_raw.connect_timeout_sec"]),
            "request_timeout_sec": int(self.config["overture_fetch_raw.request_timeout_sec"]),
            "use_stac": bool(self.config["overture_fetch_raw.use_stac"]),
            "export_ascii_reports": bool(self.config["overture_fetch_raw.export_ascii_reports"]),
        }

    def process_fetch_raw(
        self,
        run_dir: Optional[Path] = None,
        out_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        params = self._resolve_fetch_params()
        trace = resolve_run_traceability()
        for trace_key in ("build_id", "git_commit"):
            trace_val = str(trace[trace_key]).strip() if trace_key in trace and trace[trace_key] is not None else ""
            if not trace_val or trace_val.lower() == "unknown":
                logger.error(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability field '{trace_key}'='{trace_val}' in overture_fetch_raw."
                )
                raise ValueError(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability field '{trace_key}'='{trace_val}' in overture_fetch_raw."
                )
        release = str(params["candidate_release"])
        dataset = str(params["candidate_dataset"])
        base_dir: Path = params["overture_base_dir"]
        lean_mode = bool(params["lean_mode"])
        force_refetch = bool(params["force_refetch"])
        export_reports = bool(params["export_ascii_reports"])
        schemas = self.select_overture_schemas(self.config, lean_mode=lean_mode)
        target_dir = base_dir / release / dataset

        files_meta: Dict[str, Dict[str, Any]] = {}
        to_download: List[str] = []
        skipped_schemas: List[str] = []
        for schema in schemas:
            raw_name = f"raw_{schema}_{dataset}.parquet"
            target_file = target_dir / raw_name
            if not force_refetch and target_file.is_file():
                try:
                    meta = self.inspect_parquet_artifact(target_file)
                    files_meta[schema] = {"filename": raw_name, "action": "skipped", **meta}
                    skipped_schemas.append(schema)
                    continue
                except (OSError, ValueError) as exc:
                    logger.warning(
                        f"[REG-DL-03] Existing artifact {target_file} invalid ({exc}); scheduling re-download."
                    )
            to_download.append(schema)

        producer_run_id = run_dir.name if run_dir is not None else "standalone_cli"
        manifest_path = target_dir / "dataset_manifest.json"
        release_manifest_path = target_dir.parent / "release_manifest.json"
        report_path: Optional[Path] = None

        if to_download:
            staging_dir = base_dir / ".staging" / release / f"{dataset}_{os.getpid()}"
            shutil.rmtree(staging_dir, ignore_errors=True)
            staged_entries: List[Tuple[str, Path, Dict[str, Any]]] = []
            try:
                for schema in to_download:
                    staged_file = self.download_schema_to_staging(
                        schema=schema,
                        bbox_str=str(params["bbox_str"]),
                        release_version=release,
                        dataset_name=dataset,
                        staging_dir=staging_dir,
                        connect_timeout_sec=int(params["connect_timeout_sec"]),
                        request_timeout_sec=int(params["request_timeout_sec"]),
                        use_stac=bool(params["use_stac"]),
                    )
                    meta = self.inspect_parquet_artifact(staged_file)
                    staged_entries.append((schema, staged_file, meta))

                with overture_swap_lock(self.config, exclusive=True):
                    target_dir.mkdir(parents=True, exist_ok=True)
                    for schema, staged_file, meta in staged_entries:
                        dest_file = target_dir / staged_file.name
                        os.replace(staged_file, dest_file)
                        staged_state = Path(f"{staged_file}.state")
                        if staged_state.is_file():
                            os.replace(staged_state, Path(f"{dest_file}.state"))
                        files_meta[schema] = {
                            "filename": staged_file.name,
                            "action": "downloaded",
                            **meta,
                        }
                    manifest_payload: Dict[str, Any] = {
                        "schema_version": "overture_v1",
                        "release": release,
                        "dataset": dataset,
                        "bbox": params["bbox"],
                        "lean_mode": lean_mode,
                        "producer_run_id": producer_run_id,
                        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
                        **trace,
                        "schemas_present": sorted(files_meta.keys()),
                        "files": files_meta,
                    }
                    manifest_path, report_path = self.write_dataset_manifest_and_report(
                        out_dir=out_dir,
                        target_dir=target_dir,
                        manifest_payload=manifest_payload,
                        export_ascii_reports=export_reports,
                    )
            finally:
                shutil.rmtree(staging_dir, ignore_errors=True)
            status = "downloaded"
        else:
            status = "skipped_idempotent"
            manifest_payload = {
                "schema_version": "overture_v1",
                "release": release,
                "dataset": dataset,
                "bbox": params["bbox"],
                "lean_mode": lean_mode,
                "producer_run_id": producer_run_id,
                "updated_at_utc": datetime.now(timezone.utc).isoformat(),
                **trace,
                "schemas_present": sorted(files_meta.keys()),
                "files": files_meta,
            }
            if not manifest_path.is_file() or not release_manifest_path.is_file() or (export_reports and out_dir is not None):
                with overture_swap_lock(self.config, exclusive=True):
                    manifest_path, report_path = self.write_dataset_manifest_and_report(
                        out_dir=out_dir,
                        target_dir=target_dir,
                        manifest_payload=manifest_payload,
                        export_ascii_reports=export_reports,
                    )

        total_rows = sum(int(info["rows"]) for info in files_meta.values())
        total_size_bytes = sum(int(info["size_bytes"]) for info in files_meta.values())
        return {
            "status": status,
            "candidate_release": release,
            "candidate_dataset": dataset,
            "lean_mode": lean_mode,
            "force_refetch": force_refetch,
            "schemas_total": len(schemas),
            "schemas_downloaded": len(to_download),
            "schemas_skipped": len(skipped_schemas),
            "total_rows": total_rows,
            "total_size_bytes": total_size_bytes,
            "target_dir": target_dir.as_posix(),
            "manifest_path": manifest_path.as_posix(),
            "release_manifest_path": release_manifest_path.as_posix(),
            "report_path": report_path.as_posix() if report_path is not None else None,
            "files": files_meta,
        }
