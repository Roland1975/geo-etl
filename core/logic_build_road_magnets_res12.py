# core/logic_build_road_magnets_res12.py

import logging
from pathlib import Path
import time
from typing import Any, Callable, Dict, List, Optional
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.base_processor import BaseProcessor
from core.mixins.build_road_magnets_res12 import RoadMagnetsAuditMixin
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import heartbeat_monitor, log_perf

logger = logging.getLogger(__name__)
_ROAD_MAG_SQL_DIR = Path("core/sql/build_road_magnets_res12")
_DIV_RES9_WINDOW_SIZE = 25_000

__all__ = ["RoadMagnetsRes12Processor"]


class RoadMagnetsRes12Processor(RoadMagnetsAuditMixin, BaseProcessor):
    """
    [REG-SUPER-01], [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-37], [GLOBAL-ARC-43], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Data-Driven 1:N H3 Res 12 Road Topology, Overture Flow Direction, True Intersections,
    1:1 Road Magnets, Strict L5 0D Point-in-Polygon Divisions & Res 11 Highway Targets Engine.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _create_all_empty_outputs(
        self, out_road_topo_table: str, out_road_magnets_table: str,
        out_div_lookup_table: str, out_highway_targets_table: str,
    ) -> None:
        """1. Generates 0-row SSOT-typed tables when upstream inputs are empty [GLOBAL-ARC-14]."""
        for tbl_name, contract in (
            (out_road_topo_table, ParquetContractValidator.get_road_topology_res12_contract(metric_crs=self.metric_crs)),
            (out_road_magnets_table, ParquetContractValidator.get_road_magnets_res12_contract(metric_crs=self.metric_crs)),
            (out_div_lookup_table, ParquetContractValidator.get_division_lookup_contract()),
            (out_highway_targets_table, ParquetContractValidator.get_highway_access_targets_contract()),
        ):
            self.create_empty_contract_relation(tbl_name, contract, is_view=False)

    def _build_road_topo_and_magnets(
        self, road_src_expr: str, div_bridge_expr: Optional[str], div_contour_exprs: Dict[int, str],
        out_road_topo_table: str, out_road_magnets_table: str, out_div_lookup_table: str,
        out_highway_targets_table: str, on_topo_ready: Optional[Callable[[str], Optional[Path]]] = None,
    ) -> int:
        """1. Executes 01_road_topo_and_magnets.sql, early topo export, highway targets & h3_res9-windowed 0D divisions."""
        rm_cfg = self.get_road_magnets_cfg()
        spd_vals: List[str] = []
        for rc_key, r_row in rm_cfg.items():
            raw_pipe = str(r_row["country_default_speeds_pipe"]).strip()
            if not raw_pipe or raw_pipe.upper() == "NONE":
                continue
            for tok in raw_pipe.split("|"):
                parts = tok.strip().split(":")
                if len(parts) != 2 or len(parts[0].strip()) != 2 or not parts[1].strip().isdigit() or int(parts[1].strip()) <= 0:
                    raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid country_default_speeds_pipe token '{tok}' for road_class='{rc_key}'.")
                spd_vals.append(f"('{rc_key.strip().lower()}', '{parts[0].strip().upper()}', {int(parts[1].strip())}::SMALLINT)")
        if spd_vals:
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_road_country_speeds AS SELECT * FROM (VALUES {', '.join(spd_vals)}) AS t(road_class, country_iso2, speed_kmh)")
        else:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_road_country_speeds AS SELECT ''::VARCHAR AS road_class, ''::VARCHAR AS country_iso2, 0::SMALLINT AS speed_kmh WHERE 1=0")
        b_cols_pre = self.get_relation_columns(div_bridge_expr) if div_bridge_expr else []
        if div_bridge_expr and "country_iso2" in b_cols_pre:
            div_tb = ", division_id ASC" if "division_id" in b_cols_pre else ""
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_road_cell_country AS SELECT h3_cell::BIGINT AS cell_r9, UPPER(TRIM(country_iso2))::VARCHAR AS country_iso2 "
                f"FROM {div_bridge_expr} WHERE h3_cell > 0 AND country_iso2 IS NOT NULL "
                f"QUALIFY row_number() OVER (PARTITION BY h3_cell ORDER BY CASE hierarchy_level WHEN 4 THEN 1 WHEN 3 THEN 2 WHEN 2 THEN 3 ELSE 4 END ASC{div_tb}) = 1"
            )
        else:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_road_cell_country AS SELECT 0::BIGINT AS cell_r9, ''::VARCHAR AS country_iso2 WHERE 1=0")
        daas_cfg = self.load_cfg_csv_to_temp_table("build_road_magnets_res12.daas_variables_cfg_csv", "tmp_cfg_daas_variables_18")
        flt_cfg = self.load_cfg_csv_to_temp_table("build_road_magnets_res12.filter_entity_store_cfg_csv", "tmp_cfg_filter_entity_store_18")
        cobble_vals = [v.strip() for v in daas_cfg["cobblestone_ratio"]["param_1"].split("|") if v.strip()]
        if not cobble_vals:
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Empty cobblestone_ratio param_1 in daas_variables_cfg.csv.")
        cobble_in = ", ".join(f"'{v}'" for v in cobble_vals)
        excl_sub_in = self.parse_pipe_to_sql_in_list(flt_cfg["transportation_segment"]["exclude_dim2_pipe"])
        self.register_street_lexical_macro(self.conn, self.config, "build_road_magnets_res12")
        r_cols = self.get_relation_columns(road_src_expr)
        if not r_cols or "geometry" not in r_cols:
            return 0
        road_id_expr = self.resolve_entity_id_expr(road_src_expr, cols=r_cols)
        res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM {road_src_expr}").fetchone() if "misc" in r_cols else None
        m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()

        st_fr = "NULLIF(TRIM(COALESCE(CAST(misc.name_fr AS VARCHAR), CAST(misc.name AS VARCHAR))), '')" if "name_fr" in m_keys else ("NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')" if "name" in m_keys else "NULL::VARCHAR")
        st_nl = "NULLIF(TRIM(COALESCE(CAST(misc.name_nl AS VARCHAR), CAST(misc.name AS VARCHAR))), '')" if "name_nl" in m_keys else ("NULLIF(TRIM(CAST(misc.name AS VARCHAR)), '')" if "name" in m_keys else "NULL::VARCHAR")
        has_spd_unit = "speed_limits" in m_keys and res_m is not None and "unit" in str(res_m[1]).lower()
        raw_spd_e = (
            "CASE WHEN LOWER(TRIM(COALESCE(CAST(misc.speed_limits[1].max_speed.unit AS VARCHAR), ''))) = 'mph' "
            'THEN CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE) * 1.60934) AS SMALLINT) '
            'ELSE CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE)) AS SMALLINT) END'
            if has_spd_unit else ('CAST(ROUND(TRY_CAST(misc.speed_limits[1].max_speed."value" AS DOUBLE)) AS SMALLINT)' if "speed_limits" in m_keys else "NULL::SMALLINT")
        )
        def_c = str(self.config["global.default_country_iso2"]).strip().upper().replace("'", "''")
        h3_r9_e = "h3_cell::BIGINT" if "h3_cell" in r_cols else "0::BIGINT"
        axis_cls = [rc.strip().lower().replace("'", "''") for rc, r in rm_cfg.items() if r["enabled"].strip().lower() == "true" and r["highway_entry_rule_enum"].strip() == "AXIS_SAMPLE_RES11"]
        axis_in = ", ".join(f"'{v}'" for v in axis_cls) if axis_cls else "'__NONE__'"
        sub_cls_e = "LOWER(COALESCE(CAST(misc.subclass AS VARCHAR), ''))" if "subclass" in m_keys else "''::VARCHAR"
        eff_rc_e = f"(CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ({axis_in}) AND {sub_cls_e} = 'link' THEN LOWER(CAST(misc.class AS VARCHAR)) || '_link' ELSE LOWER(COALESCE(CAST(misc.class AS VARCHAR), 'unclassified')) END)"
        speed_e = (
            f"COALESCE({raw_spd_e}, (SELECT cs.speed_kmh FROM tmp_road_country_speeds cs "
            f"WHERE cs.road_class = {eff_rc_e} "
            f"AND cs.country_iso2 = COALESCE((SELECT cc.country_iso2 FROM tmp_road_cell_country cc WHERE cc.cell_r9 = {h3_r9_e} LIMIT 1), '{def_c}') LIMIT 1))"
        )
        cobble_e = f'COALESCE(LOWER(CAST(misc.road_surface[1]."value" AS VARCHAR)) IN ({cobble_in}), FALSE)' if "road_surface" in m_keys else "FALSE"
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
        conn_e = "list_transform(COALESCE(misc.connectors, []), lambda x: CAST(x.connector_id AS VARCHAR))" if "connectors" in m_keys else "[]::VARCHAR[]"

        s1 = (_ROAD_MAG_SQL_DIR / "01_road_topo_and_magnets.sql").read_text(encoding="utf-8")
        self.conn.execute(self.render_sql(
            s1, road_id_expr=road_id_expr, flow_dir_expr=flow_e, conn_ids_expr=conn_e, st_fr_expr=st_fr, st_nl_expr=st_nl,
            speed_expr=speed_e, cobble_expr=cobble_e, road_src_expr=road_src_expr, exclude_road_subclasses_in=excl_sub_in,
            road_densify_step_m=float(self.config["build_road_magnets_res12.road_densify_step_m"]),
            true_intersection_max_dist_m=float(self.config["build_road_magnets_res12.true_intersection_max_dist_m"]),
            out_road_topo_table=out_road_topo_table,
        ))
        res_mags = self.conn.execute("SELECT COUNT(*) FROM tmp_road_magnets").fetchone()
        n_mags = int(res_mags[0]) if res_mags else 0
        if n_mags == 0:
            self.conn.execute("DROP TABLE IF EXISTS tmp_road_topo; DROP TABLE IF EXISTS tmp_road_magnets;")
            return 0
        enforce_strict_multipart_geometry(self.conn, out_road_topo_table, "geometry", "MULTIPOINT")
        if on_topo_ready is not None:
            exported_topo = on_topo_ready(out_road_topo_table)
            if exported_topo is not None and exported_topo.is_file():
                self.conn.execute(f"DROP TABLE IF EXISTS {out_road_topo_table}")
                self.conn.execute(f"CREATE OR REPLACE TEMP VIEW {out_road_topo_table} AS SELECT * FROM read_parquet('{exported_topo.as_posix()}')")

        s2 = (_ROAD_MAG_SQL_DIR / "02_divisions_and_hw_targets.sql").read_text(encoding="utf-8")
        s2_rendered = self.render_sql(
            s2, div_bridge_expr="tmp_toi_div_bridge", out_div_lookup_table=out_div_lookup_table,
            out_road_magnets_table=out_road_magnets_table, out_highway_targets_table=out_highway_targets_table,
            hw_id_expr=road_id_expr, hw_road_expr=road_src_expr,
        )
        stmt_hw, stmt_drop_topo, stmt_pip, stmt_div, stmt_mag = [st.strip() for st in s2_rendered.split(";") if st.strip()][:5]
        self.conn.execute(stmt_hw)
        self.conn.execute(stmt_drop_topo)

        b_cols = self.get_relation_columns(div_bridge_expr) if div_bridge_expr else []
        if div_bridge_expr and b_cols:
            b_sel = ", ".join(c if c in b_cols else f"NULL::VARCHAR AS {c}" for c in ("country_iso2", "region_scope", "language_zone"))
            b_nm = ", ".join(c if c in b_cols else f"NULL::VARCHAR AS {c}" for c in ("name_de", "name_lb", "name_local"))
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_toi_div_bridge AS SELECT h3_cell, hierarchy_level, division_id, {b_sel}, name, name_fr, name_nl, {b_nm} "
                f"FROM {div_bridge_expr} WHERE h3_cell IN (SELECT DISTINCT h3_res9 FROM tmp_road_magnets WHERE h3_res9 > 0)"
            )
        else:
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_toi_div_bridge AS SELECT 0::BIGINT AS h3_cell, 0::INTEGER AS hierarchy_level, ''::VARCHAR AS division_id, "
                "NULL::VARCHAR AS country_iso2, NULL::VARCHAR AS region_scope, NULL::VARCHAR AS language_zone, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, "
                "NULL::VARCHAR AS name_de, NULL::VARCHAR AS name_lb, NULL::VARCHAR AS name_local WHERE 1=0"
            )
        toi_env_sub = "(SELECT ST_MakeEnvelope(MIN(ST_X(pt_0d_3812)) - 500.0, MIN(ST_Y(pt_0d_3812)) - 500.0, MAX(ST_X(pt_0d_3812)) + 500.0, MAX(ST_Y(pt_0d_3812)) + 500.0) FROM tmp_road_magnets)"
        c_unions: List[str] = []
        for lvl, c_expr in div_contour_exprs.items():
            c_cols = self.get_relation_columns(c_expr)
            if not c_cols or "geometry" not in c_cols:
                continue
            g_row = self.conn.execute(f"DESCRIBE SELECT geometry FROM {c_expr}").fetchone()
            if not g_row or not str(g_row[1]).startswith("GEOMETRY"):
                continue
            c_iso = "country AS country_iso2" if "country" in c_cols else ("country_iso2" if "country_iso2" in c_cols else "NULL::VARCHAR AS country_iso2")
            c_reg = "region AS region_scope" if "region" in c_cols else ("region_scope" if "region_scope" in c_cols else "NULL::VARCHAR AS region_scope")
            c_opt = ", ".join(c if c in c_cols else f"NULL::VARCHAR AS {c}" for c in ("name_de", "name_lb", "name_local"))
            c_lz = "language_zone" if "language_zone" in c_cols else "NULL::VARCHAR AS language_zone"
            c_unions.append(f"SELECT {lvl}::INTEGER AS hierarchy_level, division_id, {c_iso}, {c_reg}, {c_lz}, name, name_fr, name_nl, {c_opt}, geometry FROM {c_expr} WHERE geometry IS NOT NULL AND ST_Intersects(geometry, {toi_env_sub})")
        c_sql = (
            " UNION ALL ".join(c_unions) if c_unions else
            f"SELECT 0::INTEGER AS hierarchy_level, ''::VARCHAR AS division_id, NULL::VARCHAR AS country_iso2, NULL::VARCHAR AS region_scope, NULL::VARCHAR AS language_zone, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, NULL::VARCHAR AS name_de, NULL::VARCHAR AS name_lb, NULL::VARCHAR AS name_local, NULL::GEOMETRY('{self.metric_crs}') AS geometry WHERE 1=0"
        )
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_div_contours_all AS {c_sql}")

        win_bounds = self.conn.execute(
            f"WITH u AS (SELECT h3_res9::BIGINT AS h3_res9, ((row_number() OVER (ORDER BY h3_res9 ASC) - 1) // {_DIV_RES9_WINDOW_SIZE})::BIGINT AS wid "
            "FROM (SELECT DISTINCT h3_res9::BIGINT AS h3_res9 FROM tmp_road_magnets WHERE h3_res9 IS NOT NULL)) "
            "SELECT MIN(h3_res9), MAX(h3_res9) FROM u GROUP BY wid ORDER BY wid ASC"
        ).fetchall()
        if win_bounds:
            self.conn.execute("ALTER TABLE tmp_road_magnets RENAME TO tmp_road_magnets_all")
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_pt_div_hash (pt_key BIGINT, div_hash_id BIGINT)")
            try:
                for idx_w, (r9_lo, r9_hi) in enumerate(win_bounds):
                    self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_road_magnets AS SELECT * FROM tmp_road_magnets_all WHERE h3_res9 BETWEEN {int(r9_lo)} AND {int(r9_hi)}")
                    self.conn.execute(stmt_pip)
                    self.conn.execute("INSERT INTO tmp_pt_div_hash SELECT pt_key::BIGINT, div_hash_id::BIGINT FROM tmp_point_divisions WHERE div_hash_id IS NOT NULL")
                    self.conn.execute(stmt_div)
                    if idx_w == 0:
                        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_div_lookup_parts AS SELECT * FROM {out_div_lookup_table}")
                    else:
                        self.conn.execute(f"INSERT INTO tmp_div_lookup_parts SELECT * FROM {out_div_lookup_table}")
                    self.conn.execute("DROP TABLE IF EXISTS tmp_point_divisions")
            finally:
                self.conn.execute("DROP VIEW IF EXISTS tmp_road_magnets")
                self.conn.execute("ALTER TABLE tmp_road_magnets_all RENAME TO tmp_road_magnets")
            meta_cols = [c for c in self.get_relation_columns("tmp_div_lookup_parts") if c not in ("div_hash_id", "magnets_and_cells_cnt")]
            first_exprs = ", ".join(f"FIRST({c} ORDER BY {c} ASC NULLS LAST) AS {c}" for c in meta_cols)
            self.conn.execute(
                f"CREATE OR REPLACE TABLE {out_div_lookup_table} AS "
                f"SELECT div_hash_id::BIGINT AS div_hash_id, {first_exprs}, SUM(magnets_and_cells_cnt)::INTEGER AS magnets_and_cells_cnt "
                f"FROM tmp_div_lookup_parts GROUP BY div_hash_id ORDER BY div_hash_id"
            )
            self.conn.execute("CREATE OR REPLACE TEMP VIEW tmp_point_divisions AS SELECT * FROM tmp_pt_div_hash")
            self.conn.execute(stmt_mag)
            self.conn.execute("DROP VIEW IF EXISTS tmp_point_divisions")
        else:
            self.conn.execute(stmt_pip)
            self.conn.execute(stmt_div)
            self.conn.execute(stmt_mag)
            self.conn.execute("DROP TABLE IF EXISTS tmp_point_divisions")
        self.conn.execute(
            "DROP TABLE IF EXISTS tmp_pt_div_hash; DROP TABLE IF EXISTS tmp_div_lookup_parts; "
            "DROP TABLE IF EXISTS tmp_road_magnets; DROP TABLE IF EXISTS tmp_toi_div_bridge; DROP TABLE IF EXISTS tmp_div_contours_all;"
        )
        enforce_strict_multipart_geometry(self.conn, out_road_magnets_table, "geometry", "MULTIPOINT")
        return n_mags

    def process_road_magnets_res12(
        self, road_src_expr: Optional[str], div_bridge_expr: Optional[str], div_contour_exprs: Dict[int, str],
        out_road_topo_table: str, out_road_magnets_table: str, out_div_lookup_table: str,
        out_highway_targets_table: str, reports_out_dir: Optional[Path] = None,
        on_topo_ready: Optional[Callable[[str], Optional[Path]]] = None,
    ) -> List[Path]:
        """1. Executes 1:N road topology, 1:1 H3 Res 12 road magnets, 0D divisions, and highway targets."""
        t0 = time.time()
        with heartbeat_monitor("18.1 1:N Road Topology, 1:1 Magnets, 0D Divisions & Highway Targets", "build_road_magnets_res12"):
            if not road_src_expr or self._build_road_topo_and_magnets(
                road_src_expr, div_bridge_expr, div_contour_exprs, out_road_topo_table,
                out_road_magnets_table, out_div_lookup_table, out_highway_targets_table,
                on_topo_ready=on_topo_ready,
            ) == 0:
                logger.warning("[GLOBAL-ARC-14] Empty state detected in build_road_magnets_res12.")
                self._create_all_empty_outputs(out_road_topo_table, out_road_magnets_table, out_div_lookup_table, out_highway_targets_table)
                return []
        log_perf("18.1 1:N Road Topology, 1:1 Magnets, 0D Divisions & Highway Targets", t0, "build_road_magnets_res12", conn=self.conn)

        if reports_out_dir is not None and bool(self.config["build_road_magnets_res12.export_ascii_reports"]):
            _, rep_txt = self.generate_road_magnets_audit_report(
                reports_out_dir, out_road_topo_table, out_road_magnets_table, out_div_lookup_table, out_highway_targets_table,
            )
            return [rep_txt]
        return []
