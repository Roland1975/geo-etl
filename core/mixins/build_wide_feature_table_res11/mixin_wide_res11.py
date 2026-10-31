# core/mixins/build_wide_feature_table_res11/mixin_wide_res11.py
# VERSION ID: 03

from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from core.mixins.base_wide_context import WideTopologyLookupMixin

_RES11_SQL_DIR = Path("core/sql/wide_feature_table_res11")


class WideFeatureTableRes11Mixin(WideTopologyLookupMixin):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Helper mixin for Stage 52."""
    BUILDING_SUBTYPES: Tuple[str, ...]
    ROAD_CLASSES: Tuple[str, ...]
    TRANSIT_MODES: Tuple[str, ...]
    bld_agg_sql: Callable[..., str]
    topo_agg_sql: Callable[..., str]
    trans_agg_sql: Callable[..., str]

    def _build_res11_orphan_diag_table(
        self, flt_tables: Dict[str, str], super_atomic_expr: Optional[str]
    ) -> None:
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_res11_orphan_diag ("
            "h3_res11 BIGINT, has_orphan_address BOOLEAN, has_orphan_poi BOOLEAN, has_fused_superpoi BOOLEAN)"
        )
        if not super_atomic_expr or "entity_role" not in self.get_relation_columns(super_atomic_expr):
            return
        pt_unions: List[str] = []
        for schema_k in ("addresses_address", "places_place", "transit_stop"):
            if schema_k in flt_tables:
                tbl = flt_tables[schema_k]
                cols = self.get_relation_columns(tbl)
                if "geometry" in cols and "h3_res10" in cols:
                    eid = self.resolve_entity_id_expr(tbl, cols=cols)
                    pt_unions.append(
                        f"SELECT {eid}::VARCHAR AS entity_id, unnest(h3_res10)::BIGINT AS h3_res10, geometry, "
                        f"ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax, ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax "
                        f"FROM {tbl} WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL"
                    )
        pt_sql = (
            " UNION ALL ".join(pt_unions)
            if pt_unions
            else "SELECT ''::VARCHAR AS entity_id, 0::BIGINT AS h3_res10, NULL::GEOMETRY('EPSG:3812') AS geometry, 0.0::DOUBLE AS xmin, 0.0::DOUBLE AS xmax, 0.0::DOUBLE AS ymin, 0.0::DOUBLE AS ymax WHERE 1=0"
        )
        sql_orphan = (_RES11_SQL_DIR / "01_orphan_diag.sql").read_text(encoding="utf-8")
        self.conn.execute(sql_orphan.format(super_atomic_expr=super_atomic_expr, pt_sql=pt_sql))

    def _build_res11_bld_and_trans_tables(self, flt_tables: Dict[str, str]) -> None:
        if "buildings_building" in flt_tables:
            b_tbl = flt_tables["buildings_building"]
            b_id = self.resolve_entity_id_expr(b_tbl)
            known_in = ", ".join(f"'{s}'" for s in self.BUILDING_SUBTYPES)
            sql_bld = (_RES11_SQL_DIR / "02_bld_topo.sql").read_text(encoding="utf-8").format(
                b_id=b_id,
                b_tbl=b_tbl,
                bld_agg_sql=self.bld_agg_sql("b"),
                topo_agg_sql=self.topo_agg_sql("t"),
                known_in=known_in,
            )
            self.conn.execute(sql_bld)
        else:
            empty_bld = ", ".join(
                f"FALSE AS has_bld_{s}" for s in (*self.BUILDING_SUBTYPES, "unclassified")
            )
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_res11_bld_topo AS SELECT 0::BIGINT AS h3_res11, {empty_bld}, "
                f"FALSE AS is_face_to_primary, FALSE AS is_face_to_secondary, FALSE AS is_face_to_tertiary, "
                f"FALSE AS is_face_to_residential, FALSE AS is_facing_road_with_tram, FALSE AS is_facing_road_with_bus, "
                f"FALSE AS has_pass_1, FALSE AS has_pass_2, FALSE AS has_pass_3, FALSE AS has_pass_4, FALSE AS is_isolated_habited_bld WHERE 1=0"
            )
        tr_parts = self.build_transport_token_unions(flt_tables, include_geom=True)
        if tr_parts:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_res11_trans AS WITH raw_trans AS ({' UNION ALL '.join(tr_parts)}), "
                f"clipped_trans AS (SELECT c.h3_res11, r.tok FROM raw_trans r JOIN tmp_target_res11 c ON r.h3_res10 = c.h3_res10 "
                f"WHERE ST_XMax(r.geometry) >= c.xmin AND ST_XMin(r.geometry) <= c.xmax AND ST_YMax(r.geometry) >= c.ymin AND ST_YMin(r.geometry) <= c.ymax "
                f"AND ST_IsEmpty(ST_Intersection(r.geometry, c.cell11_geom)) = FALSE) SELECT h3_res11, {self.trans_agg_sql()} FROM clipped_trans GROUP BY h3_res11"
            )
        else:
            empty_tr = ", ".join(
                [f"FALSE AS has_road_{rc}" for rc in self.ROAD_CLASSES]
                + [f"FALSE AS has_route_{m}" for m in self.TRANSIT_MODES]
                + [f"FALSE AS has_stop_{m}" for m in self.TRANSIT_MODES]
            )
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_res11_trans AS SELECT 0::BIGINT AS h3_res11, {empty_tr} WHERE 1=0"
            )