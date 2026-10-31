# core/mixins/base_wide_context/mixin_wide_building_topo.py
# VERSION ID: 02

from pathlib import Path
from typing import Dict, Optional

from core.mixins.base_processor import SchemaIntrospectionMixin
from core.utils.utils_super_entity import build_road_transit_co_presence_sql

_WIDE_SQL_DIR = Path("core/sql/wide_context")


class WideBuildingTopologyMixin(SchemaIntrospectionMixin):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Building-to-road/transit topological lookup builder."""

    def build_building_topology_lookup(
        self,
        flt_tables: Dict[str, str],
        topo_store_expr: Optional[str],
        out_temp_table: str = "tmp_bld_topo_lookup",
        super_atomic_expr: Optional[str] = None,
    ) -> None:
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {out_temp_table} ("
            f"building_id VARCHAR, is_face_to_primary BOOLEAN, is_face_to_secondary BOOLEAN, "
            f"is_face_to_tertiary BOOLEAN, is_face_to_residential BOOLEAN, "
            f"is_facing_road_with_tram BOOLEAN, is_facing_road_with_bus BOOLEAN, "
            f"has_pass_1 BOOLEAN, has_pass_2 BOOLEAN, has_pass_3 BOOLEAN, has_pass_4 BOOLEAN)"
        )
        if super_atomic_expr and "topo_flags" in self.get_relation_columns(super_atomic_expr):
            cnt_row = self.conn.execute(
                f"SELECT COUNT(*) FROM {super_atomic_expr} "
                f"WHERE entity_role = 'BUILDING' AND topo_flags IS NOT NULL"
            ).fetchone()
            if cnt_row and int(cnt_row[0]) > 0:
                sql_super = (_WIDE_SQL_DIR / "01_building_topo_from_super.sql").read_text(encoding="utf-8")
                self.conn.execute(
                    sql_super.format(out_temp_table=out_temp_table, super_atomic_expr=super_atomic_expr)
                )
                return
        if not topo_store_expr:
            return
        road_cte, t_cte = build_road_transit_co_presence_sql(self, flt_tables)  # type: ignore[arg-type]
        sql_raw = (_WIDE_SQL_DIR / "02_building_topo_from_raw.sql").read_text(encoding="utf-8")
        self.conn.execute(
            sql_raw.format(
                out_temp_table=out_temp_table,
                road_cte=road_cte,
                t_cte=t_cte,
                topo_store_expr=topo_store_expr,
            )
        )