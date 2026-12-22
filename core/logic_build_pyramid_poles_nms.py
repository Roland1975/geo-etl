# core/logic_build_pyramid_poles_nms.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.build_pyramid_poles_nms import PyramidNmsAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_polyfill_flat import expand_h3_grid_rings_to_flat_arrow_table
from core.utils.dag.dag_overture_derived import resolve_overture_derived_root
from core.utils.execution.exec_overture_locks import (
    ELIGIBLE_COMMERCIAL_LOCO_CATS,
    UTILITY_BRAND_EXCL_RX,
    VALID_BRAND_KINDS,
    resolve_active_overture_release,
    resolve_overture_manifest_path,
)
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_PYRAMID_NMS_SQL_DIR = Path("core/sql/build_pyramid_poles_nms")

__all__ = ["BuildPyramidPolesNmsProcessor"]


class BuildPyramidPolesNmsProcessor(PyramidNmsAuditMixin, BaseProcessor):
    """
    [REG-VAL-08], [REG-SUPER-02], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Multi-Scale Ring-3 Pyramid Aggregation (raw, aff, loco) & Adaptive BE NMS (k=3) Pole Election.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(
        self, out_pyramid_scores_table: str, out_elected_poles_table: str
    ) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.conn.execute(f"DROP TABLE IF EXISTS {out_pyramid_scores_table}")
        self.conn.execute(f"DROP TABLE IF EXISTS {out_elected_poles_table}")
        self.create_empty_contract_relation(
            out_pyramid_scores_table,
            ParquetContractValidator.get_magnet_pyramid_scores_res12_contract(),
            is_view=False,
        )
        self.create_empty_contract_relation(
            out_elected_poles_table,
            ParquetContractValidator.get_elected_nms_poles_res11_contract(),
            is_view=False,
        )

    def _build_pyramid_poles_nms(
        self,
        magnet_features_expr: Optional[str],
        magnet_index_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_pyramid_scores_table: str,
        out_elected_poles_table: str,
    ) -> int:
        """1. Executes 01_local_masses_and_ring3_scores.sql, Zero-UNNEST PyArrow ring-3 expansion, and 02_nms_election_and_origin_attach.sql."""
        pyramid_cfg = self.get_pyramid_strata_nms_cfg()
        active_strata = [r for r in pyramid_cfg.values() if r["enabled"].strip().lower() == "true"]
        if not active_strata:
            raise ValueError("[REG-VAL-08] [GLOBAL-ARC-25] No enabled strata in pyramid_strata_nms_cfg.csv.")
        ring_k = max(int(r["ring_k"].strip()) for r in active_strata)
        nms_k = max(int(r["nms_k"].strip()) for r in active_strata)
        if ring_k <= 0 or nms_k <= 0:
            raise ValueError(f"[REG-VAL-08] [GLOBAL-ARC-25] Invalid ring_k={ring_k} or nms_k={nms_k} in pyramid_strata_nms_cfg.csv.")
        f_cols = self.get_relation_columns(magnet_features_expr) if magnet_features_expr else []
        i_cols = self.get_relation_columns(magnet_index_expr) if magnet_index_expr else []
        if not f_cols and not i_cols:
            return 0

        v = ParquetContractValidator(metric_crs=self.metric_crs)
        feat_src = self.ensure_relation_or_empty(
            magnet_features_expr if "entity_id" in f_cols else None,
            "tmp_empty_25_feat",
            v.get_contract("ov_super_magnet_features"),
        )
        idx_src = self.ensure_relation_or_empty(
            magnet_index_expr if "h3_res12" in i_cols else None,
            "tmp_empty_25_idx",
            ParquetContractValidator.get_super_magnet_index_contract(metric_crs=self.metric_crs),
        )
        orig_src = self.ensure_relation_or_empty(
            origins_res11_expr,
            "tmp_empty_25_orig",
            v.get_contract("ov_origins_res11"),
        )

        bad_kinds = [
            (str(r[0]), str(r[1]))
            for r in self.conn.execute("SELECT brand_pattern, brand_kind FROM tmp_cfg_brands_affluence_25").fetchall()
            if r[1] is None or str(r[1]).strip().upper() not in VALID_BRAND_KINDS
        ]
        if bad_kinds:
            raise ValueError(f"[REG-SUPER-02] [GLOBAL-ARC-25] Invalid brand_kind in brands_affluence_cfg.csv: {bad_kinds[:5]}.")

        n_row = self.conn.execute(
            "SELECT CAST(TRIM(affluence_score) AS DOUBLE) "
            "FROM tmp_cfg_brands_affluence_25 WHERE TRIM(brand_pattern) = '*' LIMIT 1"
        ).fetchone()
        if not n_row or n_row[0] is None:
            raise ValueError("[REG-SUPER-02] [GLOBAL-ARC-25] Missing '*' row in brands_affluence_cfg.csv.")
        score_neutral = float(n_row[0])

        ov_base = Path(str(self.config["global.overture_base_dir"]).strip())
        ov_rel_raw = str(self.config["global.overture_release"]).strip()
        has_man = "global.overture_manifest_path" in self.config
        prof_dir: Optional[Path] = None
        if ov_rel_raw.lower() != "active" or (has_man and resolve_overture_manifest_path(self.config).is_file()) or (ov_base / "active").is_symlink():
            try:
                derived_root = resolve_overture_derived_root(
                    self.config,
                    release=resolve_active_overture_release(self.config),
                    dataset=str(self.config["global.overture_source_dataset"]).strip(),
                    ds_entry=None if has_man else {},
                )
                prof_dir = derived_root / "profiles"
            except FileNotFoundError:
                prof_dir = None
        cat_pq = (prof_dir / "poi_brand_catalog_full.parquet") if prof_dir is not None else None
        ch_pq = (prof_dir / "poi_brand_chains.parquet") if prof_dir is not None else None
        if cat_pq is not None and cat_pq.is_file():
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_ov_poi_brand_catalog_25 AS SELECT brand_key::VARCHAR AS brand_key, "
                f"COALESCE(is_chain, FALSE)::BOOLEAN AS is_chain, COALESCE(occurrence_count, 0)::BIGINT AS occurrence_count, "
                f"COALESCE(n_countries, 0)::INTEGER AS n_countries, COALESCE(norm_name, '')::VARCHAR AS norm_name, "
                f"COALESCE(UPPER(TRIM(inferred_brand_kind)), 'SERVICE_UTILITY')::VARCHAR AS inferred_brand_kind FROM read_parquet('{cat_pq.as_posix()}')"
            )
        elif ch_pq is not None and ch_pq.is_file():
            self.conn.execute(
                f"CREATE OR REPLACE TEMP VIEW tmp_ov_poi_brand_catalog_25 AS SELECT brand_key::VARCHAR AS brand_key, "
                f"COALESCE(is_chain, FALSE)::BOOLEAN AS is_chain, COALESCE(occurrence_count, 0)::BIGINT AS occurrence_count, "
                f"COALESCE(n_countries, 0)::INTEGER AS n_countries, COALESCE(norm_name, '')::VARCHAR AS norm_name, "
                f"'SERVICE_UTILITY'::VARCHAR AS inferred_brand_kind FROM read_parquet('{ch_pq.as_posix()}')"
            )
        else:
            self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_ov_poi_brand_catalog_25 AS SELECT ''::VARCHAR AS brand_key, FALSE::BOOLEAN AS is_chain, 0::BIGINT AS occurrence_count, 0::INTEGER AS n_countries, ''::VARCHAR AS norm_name, 'SERVICE_UTILITY'::VARCHAR AS inferred_brand_kind WHERE 1=0")

        s1 = (_PYRAMID_NMS_SQL_DIR / "01_local_masses_and_ring3_scores.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                magnet_features_expr=feat_src,
                magnet_index_expr=idx_src,
                score_neutral=score_neutral,
                eligible_loco_cats_in=", ".join(f"'{c}'" for c in ELIGIBLE_COMMERCIAL_LOCO_CATS),
                util_excl_rx=UTILITY_BRAND_EXCL_RX.replace("'", "''"),
            )
        )
        mag_cnt_row = self.conn.execute("SELECT COUNT(*) FROM tmp_pyramid_active_magnets").fetchone()
        if not mag_cnt_row or int(mag_cnt_row[0]) == 0:
            return 0

        mass_cells = [
            int(r[0])
            for r in self.conn.execute(
                "SELECT DISTINCT cell_h3 FROM tmp_pyramid_cell_masses WHERE cell_h3 > 0 ORDER BY 1"
            ).fetchall()
        ]
        seed_arrow = expand_h3_grid_rings_to_flat_arrow_table(mass_cells, ring_k, include_center=True)
        cand_cells = sorted(set(seed_arrow.column("neighbor_cell").to_pylist()))
        del seed_arrow
        r3_arrow = expand_h3_grid_rings_to_flat_arrow_table(cand_cells, max(ring_k, nms_k), include_center=True)
        del mass_cells, cand_cells
        self.conn.register("tmp_ring3_expansion_arrow", r3_arrow)
        try:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_ring3_expansion_pairs AS SELECT * FROM tmp_ring3_expansion_arrow")
        finally:
            self.conn.unregister("tmp_ring3_expansion_arrow")
        del r3_arrow
        self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_nms_k3_pairs AS SELECT * FROM tmp_ring3_expansion_pairs WHERE ring_dist BETWEEN 1 AND {nms_k}")

        s2 = (_PYRAMID_NMS_SQL_DIR / "02_nms_election_and_origin_attach.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s2,
                origins_res11_expr=orig_src,
                out_pyramid_scores_table=out_pyramid_scores_table,
                out_elected_poles_table=out_elected_poles_table,
            )
        )
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {out_pyramid_scores_table}").fetchone()
        return int(res_cnt[0]) if res_cnt else 0

    def process_pyramid_poles_nms(
        self,
        magnet_features_expr: Optional[str],
        magnet_index_expr: Optional[str],
        origins_res11_expr: Optional[str],
        out_pyramid_scores_table: str,
        out_elected_poles_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes Multi-Scale Ring-3 Pyramid scoring, NMS (k=3) pole election, and origin_res11 attachment."""
        t0 = time.time()
        with heartbeat_monitor("25.1 Multi-Scale Ring-3 Pyramid Scores & Adaptive NMS (k=3) Poles", "build_pyramid_poles_nms"):
            if self._build_pyramid_poles_nms(
                magnet_features_expr,
                magnet_index_expr,
                origins_res11_expr,
                out_pyramid_scores_table,
                out_elected_poles_table,
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in build_pyramid_poles_nms.")
                self._create_all_empty_outputs(out_pyramid_scores_table, out_elected_poles_table)
                return []
        log_perf(
            "25.1 Multi-Scale Ring-3 Pyramid Scores & Adaptive NMS (k=3) Poles",
            t0,
            "build_pyramid_poles_nms",
            conn=self.conn,
        )

        if reports_out_dir is not None and bool(self.config["build_pyramid_poles_nms.export_ascii_reports"]):
            _, rep_txt = self.generate_pyramid_nms_audit_report(
                reports_out_dir, out_pyramid_scores_table, out_elected_poles_table
            )
            return [rep_txt]
        return []
