# core/logic_build_road_magnets_res12.py
# VERSION ID: 01

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseProcessor
from core.mixins.build_road_magnets_res12 import RoadMagnetsAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_ROAD_MAG_SQL_DIR = Path("core/sql/build_road_magnets_res12")

__all__ = ["RoadMagnetsRes12Processor"]


class RoadMagnetsRes12Processor(RoadMagnetsAuditMixin, BaseProcessor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-37], [GLOBAL-ARC-43], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Data-Driven 1:N H3 Res 12 Road Topology, Overture Flow Direction, True Intersections,
    1:1 Road Magnets, Strict L5 0D Point-in-Polygon Divisions & Res 11 Highway Targets Engine.
    """

    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self._road_magnets_cfg_cache: Optional[Dict[str, Dict[str, str]]] = None

    @staticmethod
    def _register_road_lexical_macro_on(
        target_conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]
    ) -> None:
        """1. Compiles FR/NL street prefixes and suffixes into DuckDB norm_lex(s) macro on target_conn."""
        pfx_key = (
            "build_road_magnets_res12.street_prefixes_fr_nl"
            if "build_road_magnets_res12.street_prefixes_fr_nl" in config
            else "build_super_magnet_store.street_prefixes_fr_nl"
        )
        sfx_key = (
            "build_road_magnets_res12.street_suffixes_nl"
            if "build_road_magnets_res12.street_suffixes_nl" in config
            else "build_super_magnet_store.street_suffixes_nl"
        )
        prefixes = [str(p).strip().lower() for p in config[pfx_key] if str(p).strip()]
        suffixes = [str(s).strip().lower() for s in config[sfx_key] if str(s).strip()]
        pref_re = "^(" + "|".join(sorted(prefixes, key=len, reverse=True)) + ")\\b\\s*" if prefixes else "^$"
        suff_re = "\\s*(" + "|".join(sorted(suffixes, key=len, reverse=True)) + ")\\b$" if suffixes else "^$"
        macro_sql = (
            f"CREATE OR REPLACE MACRO norm_lex(s) AS ("
            f"TRIM(regexp_replace(regexp_replace(regexp_replace(regexp_replace("
            f"strip_accents(LOWER(COALESCE(s, ''))), "
            f"'\\b(de|du|des|la|le|les|l|d|van|den|der|het|ter|ten)\\b', ' ', 'g'), "
            f"'[^a-z0-9]+', ' ', 'g'), '{pref_re}', ''), '{suff_re}', '')));"
        )
        target_conn.execute(macro_sql)

    def _create_all_empty_outputs(
        self,
        out_road_topo_table: str,
        out_road_magnets_table: str,
        out_div_lookup_table: str,
        out_highway_targets_table: str,
    ) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        self.create_empty_contract_relation(
            out_road_topo_table, ParquetContractValidator.get_road_topology_res12_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_road_magnets_table, ParquetContractValidator.get_road_magnets_res12_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_div_lookup_table, ParquetContractValidator.get_division_lookup_contract(), is_view=False
        )
        self.create_empty_contract_relation(
            out_highway_targets_table, ParquetContractValidator.get_highway_access_targets_contract(), is_view=False
        )

    def _build_road_topo_and_magnets(
        self,
        road_src_expr: str,
        div_bridge_expr: Optional[str],
        div_contour_exprs: Dict[int, str],
        out_road_topo_table: str,
        out_road_magnets_table: str,
        out_div_lookup_table: str,
        out_highway_targets_table: str,
    ) -> int:
        """1. Executes 01_road_topo_and_magnets.sql and 02_divisions_and_hw_targets.sql."""
        self.get_road_magnets_cfg()
        self._register_road_lexical_macro_on(self.conn, self.config)
        r_cols = self.get_relation_columns(road_src_expr)
        if not r_cols or "geometry" not in r_cols:
            return 0
        road_id_expr = self.resolve_entity_id_expr(road_src_expr, cols=r_cols)
        res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {road_src_expr}").fetchone() if "misc" in r_cols else None
        m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()

        st_fr = (
            "NULLIF(TRIM(COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))), '')"
            if "name_fr" in m_keys
            else ("NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')" if "name" in m_keys else "NULL::VARCHAR")
        )
        st_nl = (
            "NULLIF(TRIM(COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))), '')"
            if "name_nl" in m_keys
            else ("NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')" if "name" in m_keys else "NULL::VARCHAR")
        )
        speed_e = 'TRY_CAST(misc.speed_limits[1].max_speed."value" AS SMALLINT)' if "speed_limits" in m_keys else "NULL::SMALLINT"
        cobble_e = (
            'COALESCE(LOWER(CAST(misc.road_surface[1]."value" AS VARCHAR)) IN '
            "('cobblestone', 'sett', 'unhewn_cobblestone', 'paving_stones'), FALSE)"
            if "road_surface" in m_keys
            else "FALSE"
        )
        if "access_restrictions" in m_keys:
            flow_e = (
                "CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) = 'pedestrian' THEN 'PEDESTRIAN_ONLY' "
                "WHEN len(list_filter(COALESCE(misc.access_restrictions, []), lambda x: LOWER(COALESCE(x.access_type, '')) = 'denied' "
                'AND LOWER(COALESCE(x."when".heading, \'\')) = \'forward\')) > 0 THEN \'ONEWAY_REV\' '
                "WHEN len(list_filter(COALESCE(misc.access_restrictions, []), lambda x: LOWER(COALESCE(x.access_type, '')) = 'denied' "
                'AND LOWER(COALESCE(x."when".heading, \'\')) = \'backward\')) > 0 THEN \'ONEWAY_FWD\' '
                "ELSE 'TWOWAY' END"
            )
        else:
            flow_e = "CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) = 'pedestrian' THEN 'PEDESTRIAN_ONLY' ELSE 'TWOWAY' END"

        conn_e = (
            "list_transform(COALESCE(misc.connectors, []), lambda x: CAST(x.connector_id AS VARCHAR))"
            if "connectors" in m_keys
            else "[]::VARCHAR[]"
        )

        c_unions = [
            f"SELECT {lvl}::INTEGER AS hierarchy_level, division_id, name, name_fr, name_nl, geometry FROM {c_expr}"
            for lvl, c_expr in div_contour_exprs.items()
            if self.get_relation_columns(c_expr)
        ]
        c_sql = (
            " UNION ALL ".join(c_unions)
            if c_unions
            else "SELECT 0::INTEGER AS hierarchy_level, ''::VARCHAR AS division_id, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, NULL::GEOMETRY('EPSG:3812') AS geometry WHERE 1=0"
        )
        self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_div_contours_all AS {c_sql}")
        br_expr = (
            div_bridge_expr
            if (div_bridge_expr and self.get_relation_columns(div_bridge_expr))
            else "(SELECT 0::BIGINT AS h3_cell, 0::INTEGER AS hierarchy_level, ''::VARCHAR AS division_id, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl WHERE 1=0)"
        )

        step_key = (
            "build_road_magnets_res12.road_densify_step_m"
            if "build_road_magnets_res12.road_densify_step_m" in self.config
            else "build_super_magnet_store.road_densify_step_m"
        )
        dist_m = (
            float(self.config["build_road_magnets_res12.true_intersection_max_dist_m"])
            if "build_road_magnets_res12.true_intersection_max_dist_m" in self.config
            else 3.0
        )

        s1 = (_ROAD_MAG_SQL_DIR / "01_road_topo_and_magnets.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s1,
                road_id_expr=road_id_expr,
                flow_dir_expr=flow_e,
                conn_ids_expr=conn_e,
                st_fr_expr=st_fr,
                st_nl_expr=st_nl,
                speed_expr=speed_e,
                cobble_expr=cobble_e,
                road_src_expr=road_src_expr,
                road_densify_step_m=float(self.config[step_key]),
                true_intersection_max_dist_m=dist_m,
                out_road_topo_table=out_road_topo_table,
            )
        )
        res_mags = self.conn.execute("SELECT COUNT(*) FROM tmp_road_magnets").fetchone()
        n_mags = int(res_mags[0]) if res_mags else 0
        if n_mags == 0:
            return 0

        s2 = (_ROAD_MAG_SQL_DIR / "02_divisions_and_hw_targets.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                s2,
                div_bridge_expr=br_expr,
                out_div_lookup_table=out_div_lookup_table,
                out_road_magnets_table=out_road_magnets_table,
                out_highway_targets_table=out_highway_targets_table,
                hw_id_expr=road_id_expr,
                hw_road_expr=road_src_expr,
            )
        )
        enforce_strict_multipart_geometry(self.conn, out_road_topo_table, "geometry", "MULTIPOINT")
        enforce_strict_multipart_geometry(self.conn, out_road_magnets_table, "geometry", "MULTIPOINT")
        return n_mags

    def process_road_magnets_res12(
        self,
        road_src_expr: Optional[str],
        div_bridge_expr: Optional[str],
        div_contour_exprs: Dict[int, str],
        out_road_topo_table: str,
        out_road_magnets_table: str,
        out_div_lookup_table: str,
        out_highway_targets_table: str,
        reports_out_dir: Optional[Path] = None,
    ) -> List[Path]:
        """1. Executes 1:N road topology, 1:1 H3 Res 12 road magnets, 0D divisions, and highway targets."""
        t0 = time.time()
        with heartbeat_monitor("18.1 1:N Road Topology, 1:1 Magnets, 0D Divisions & Highway Targets", "build_road_magnets_res12"):
            if not road_src_expr or self._build_road_topo_and_magnets(
                road_src_expr,
                div_bridge_expr,
                div_contour_exprs,
                out_road_topo_table,
                out_road_magnets_table,
                out_div_lookup_table,
                out_highway_targets_table,
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in build_road_magnets_res12.")
                self._create_all_empty_outputs(
                    out_road_topo_table, out_road_magnets_table, out_div_lookup_table, out_highway_targets_table
                )
                return []
        log_perf(
            "18.1 1:N Road Topology, 1:1 Magnets, 0D Divisions & Highway Targets",
            t0,
            "build_road_magnets_res12",
            conn=self.conn,
        )

        export_key = (
            "build_road_magnets_res12.export_ascii_reports"
            if "build_road_magnets_res12.export_ascii_reports" in self.config
            else "global.export_parquet"
        )
        if bool(self.config[export_key]) and reports_out_dir is not None:
            _, rep_txt = self.generate_road_magnets_audit_report(
                reports_out_dir,
                out_road_topo_table,
                out_road_magnets_table,
                out_div_lookup_table,
                out_highway_targets_table,
            )
            return [rep_txt]
        return []
