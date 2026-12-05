# core/logic_overture_profile_territory_rules.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.overture_profile_territory_rules import TerritoryProfileReportMixin
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_OV_PROF_SQL_DIR = Path("core/sql/overture_profile_territory_rules")


class OvertureTerritoryProfilerProcessor(TerritoryProfileReportMixin, BaseProcessor):
    """
    [REG-DL-03], [GLOBAL-ARC-10], [GLOBAL-ARC-20], [GLOBAL-ARC-31], [GLOBAL-ARC-45],
    [GLOBAL-ARC-49], [GLOBAL-ARC-50] & [GLOBAL-ARC-52]
    OVERTURE Stage 40 Territory Rules Profiler (addresses, building_part 3D calibration,
    POI brand chains & places quality under streaming 4GB RAM ceiling).
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        active_h3_resolution: Optional[int] = None,
        profiler_memory_limit_gb: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self.active_h3_resolution: int = (
            int(active_h3_resolution)
            if active_h3_resolution is not None
            else int(self.config["global.active_h3_resolution"])
        )
        raw_mem = (
            int(profiler_memory_limit_gb)
            if profiler_memory_limit_gb is not None
            else int(self.config["overture_profile_territory_rules.profiler_memory_limit_gb"])
        )
        self.profiler_memory_limit_gb: int = min(4, max(1, raw_mem))
        self.conn.execute(f"SET memory_limit = '{self.profiler_memory_limit_gb}GB'")

    def _coord_exprs(self, relation_expr: str, alias: str) -> Tuple[str, str]:
        cols = self.get_relation_columns(relation_expr)
        if "bbox" in cols:
            lat = f"COALESCE(({alias}.bbox.ymin + {alias}.bbox.ymax) * 0.5, ST_Y(ST_Centroid({alias}.geometry)))"
            lon = f"COALESCE(({alias}.bbox.xmin + {alias}.bbox.xmax) * 0.5, ST_X(ST_Centroid({alias}.geometry)))"
            return lat, lon
        return f"ST_Y(ST_Centroid({alias}.geometry))", f"ST_X(ST_Centroid({alias}.geometry))"

    def process_territory_profiles(
        self,
        div_bridge_expr: str,
        addr_expr: str,
        bld_expr: str,
        places_expr: str,
        bld_part_expr: Optional[str],
        out_addr_profile_table: str,
        out_addr_residuals_table: str,
        out_bld_cal_table: str,
        out_poi_chains_table: str,
        out_places_quality_table: str,
        out_poi_catalog_table: str = "out_ov_poi_brand_catalog_full",
    ) -> Dict[str, int]:
        t0 = time.time()
        rules_sql = self.load_all_profile_rules_cfg()
        unit_3d_min = float(self.config["overture_profile_territory_rules.unit_3d_signal_min_pct"])
        residuals_top_k = int(self.config["overture_profile_territory_rules.residuals_top_k"])
        min_chain_occ = int(self.config["overture_profile_territory_rules.min_chain_occurrences"])

        addr_lat, addr_lon = self._coord_exprs(addr_expr, "a")
        sql_01 = (_OV_PROF_SQL_DIR / "01_address_and_residuals.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                sql_01,
                div_bridge_expr=div_bridge_expr,
                addr_expr=addr_expr,
                addr_lat_expr=addr_lat,
                addr_lon_expr=addr_lon,
                active_res=self.active_h3_resolution,
                unit_exclude_case_sql=rules_sql["unit_exclude_case_sql"],
                unit_hundred_case_sql=rules_sql["unit_hundred_case_sql"],
                unit_prefix_case_sql=rules_sql["unit_prefix_case_sql"],
                known_street_prefixes_in_sql=rules_sql["known_street_prefixes_in_sql"],
                unit_3d_signal_min_pct=unit_3d_min,
                residuals_top_k=residuals_top_k,
                out_addr_profile_table=out_addr_profile_table,
                out_addr_residuals_table=out_addr_residuals_table,
            )
        )
        log_perf("1. Address Profiles & Top-K Unmatched Residuals", t0, "overture_profile_territory_rules", conn=self.conn)

        t1 = time.time()
        bld_lat, bld_lon = self._coord_exprs(bld_expr, "b")
        if bld_part_expr is not None:
            bp_lat, bp_lon = self._coord_exprs(bld_part_expr, "bp_raw")
            bld_part_src_sql = (
                f"SELECT bp_raw.building_id::VARCHAR AS building_id, "
                f"CAST(bp_raw.height AS DOUBLE) AS height, CAST(bp_raw.num_floors AS INTEGER) AS num_floors, "
                f"{bp_lat} AS lat, {bp_lon} AS lon FROM {bld_part_expr} AS bp_raw"
            )
        else:
            bld_part_src_sql = (
                "SELECT NULL::VARCHAR AS building_id, NULL::DOUBLE AS height, "
                "NULL::INTEGER AS num_floors, NULL::DOUBLE AS lat, NULL::DOUBLE AS lon WHERE FALSE"
            )
        sql_02 = (_OV_PROF_SQL_DIR / "02_building_3d_and_part_calibration.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                sql_02,
                bld_expr=bld_expr,
                bld_lat_expr=bld_lat,
                bld_lon_expr=bld_lon,
                bld_part_src_sql=bld_part_src_sql,
                active_res=self.active_h3_resolution,
                out_bld_cal_table=out_bld_cal_table,
            )
        )
        log_perf("2. Building 3D & building_part Calibration (Arbitrage 4A)", t1, "overture_profile_territory_rules", conn=self.conn)

        t2 = time.time()
        plc_lat, plc_lon = self._coord_exprs(places_expr, "p")
        sql_03 = (_OV_PROF_SQL_DIR / "03_poi_chains_and_quality.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                sql_03,
                places_expr=places_expr,
                places_lat_expr=plc_lat,
                places_lon_expr=plc_lon,
                active_res=self.active_h3_resolution,
                min_chain_occurrences=min_chain_occ,
                out_poi_catalog_table=out_poi_catalog_table,
                out_poi_chains_table=out_poi_chains_table,
                out_places_quality_table=out_places_quality_table,
            )
        )
        log_perf("3. POI Brand Catalog, Chains & Places Quality Calibration", t2, "overture_profile_territory_rules", conn=self.conn)

        counts: Dict[str, int] = {}
        for key, tbl in (
            ("address_profile_by_cell", out_addr_profile_table),
            ("address_unmatched_residuals", out_addr_residuals_table),
            ("building_3d_calibration", out_bld_cal_table),
            ("poi_brand_catalog_full", out_poi_catalog_table),
            ("poi_brand_chains", out_poi_chains_table),
            ("places_quality_calibration", out_places_quality_table),
        ):
            r = self.conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()
            counts[key] = int(r[0]) if r else 0
        return counts
