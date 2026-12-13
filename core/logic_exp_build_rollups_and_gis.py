# core/logic_exp_build_rollups_and_gis.py

import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.exp_build_rollups_and_gis import ExpGisExportersMixin, ExpRollupsAuditMixin
from core.utils.config.exports_catalog_loader import validate_commercial_exports_catalog

logger = logging.getLogger(__name__)


class ExpBuildRollupsAndGisProcessor(ExpRollupsAuditMixin, ExpGisExportersMixin, BaseProcessor):
    """
    [REG-EXP-02], [GLOBAL-ARC-10], [GLOBAL-ARC-11], [GLOBAL-ARC-20], [GLOBAL-ARC-25],
    [GLOBAL-ARC-27], [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-38], [GLOBAL-ARC-43],
    [GLOBAL-ARC-45], [GLOBAL-ARC-49], [GLOBAL-ARC-50], [GLOBAL-ARC-51] & [TOOL-AUDIT-00]
    EXPORTS Stage 20 processor: H3 res9/res8 BI roll-ups and multi-format GIS exporters.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _resolve_cfg_path(self, raw_rel: str, root_dir: Path) -> Path:
        p = Path(str(raw_rel).strip().strip('"').strip("'"))
        return p if p.is_absolute() else (root_dir / p)

    def process_rollups_and_gis(
        self,
        canonical_root: Path,
        release_dir: Path,
        reports_out_dir: Optional[Path] = None,
        root_dir: Optional[Path] = None,
        export_res9_fn: Optional[Callable[..., int]] = None,
        export_res8_fn: Optional[Callable[..., int]] = None,
    ) -> Dict[str, Any]:
        """Builds QA-filtered H3 res9/res8 rollups across territories in 4 formats and enforces Fail-Fast parity."""
        base_root = Path(root_dir) if root_dir is not None else Path(".")
        partial_threshold = float(self.config["exp_build_rollups_and_gis.partial_border_coverage_threshold"])
        export_ascii = bool(self.config["exp_build_rollups_and_gis.export_ascii_reports"])
        catalog_version = str(self.config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")

        if not (0.0 < partial_threshold <= 1.0):
            tagged_msg = (
                f"[REG-EXP-02] [GLOBAL-ARC-25] Invalid partial_border_coverage_threshold={partial_threshold} (must be in (0, 1])."
            )
            logger.error(tagged_msg)
            raise ValueError(tagged_msg)

        for cfg_key in (
            "exp_build_rollups_and_gis.commercial_territories_cfg_csv",
            "exp_build_rollups_and_gis.commercial_columns_cfg_csv",
        ):
            cfg_p = self._resolve_cfg_path(str(self.config[cfg_key]), base_root)
            if not cfg_p.is_file():
                tagged_msg = f"[REG-EXP-02] [GLOBAL-ARC-25] Missing configured SSOT CSV '{cfg_key}': {cfg_p.as_posix()}"
                logger.error(tagged_msg)
                raise FileNotFoundError(tagged_msg)

        if not Path(canonical_root).is_dir():
            tagged_msg = f"[REG-EXP-02] Missing Stage 10 canonical packs root directory: {Path(canonical_root).as_posix()}"
            logger.error(tagged_msg)
            raise FileNotFoundError(tagged_msg)

        catalog = validate_commercial_exports_catalog(root_dir=base_root)
        logger.info(
            "[REG-EXP-02] Stage 20 start: canonical_root=%s catalog=%s partial_border_threshold=%.2f",
            Path(canonical_root).as_posix(),
            catalog_version,
            partial_threshold,
        )

        try:
            exported_records = self.export_all_territory_rollups_and_gis(
                canonical_root=Path(canonical_root),
                release_dir=Path(release_dir),
                territories_cfg=catalog["territories"],
                columns_cfg=catalog["columns"],
                catalog_version=catalog_version,
                partial_border_threshold=partial_threshold,
                export_res9_fn=export_res9_fn,
                export_res8_fn=export_res8_fn,
            )
            rollup_stats = self.assert_rollups_and_gis_invariants(
                exported_records=exported_records,
                catalog_version=catalog_version,
            )
            reports: List[Path] = []
            if export_ascii and reports_out_dir is not None:
                reports = self.generate_rollups_audit_report(
                    Path(reports_out_dir) / "reports", rollup_stats, exported_records
                )
        finally:
            self.conn.execute(
                "DROP TABLE IF EXISTS tmp_exp_corridor_ref_r9; "
                "DROP TABLE IF EXISTS tmp_exp_corridor_ref_r8;"
            )

        parquet_audit_files: List[Path] = []
        all_exported_files: List[Path] = []
        for rec in exported_records:
            pq_p, gp_p = Path(rec["parquet_path"]), Path(rec["geoparquet_path"])
            gpkg_p, csv_p = Path(rec["gpkg_path"]), Path(rec["csv_gz_path"])
            parquet_audit_files.extend([pq_p, gp_p])
            all_exported_files.extend([pq_p, gp_p, gpkg_p, csv_p])

        return {
            "exported_records": exported_records,
            "parquet_audit_files": parquet_audit_files,
            "all_exported_files": all_exported_files,
            "rollup_stats": rollup_stats,
            "reports": reports,
        }
