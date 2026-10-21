# core/logic_build_context_store_res10.py
# VERSION ID: 06

import time
import logging
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)

BUILDING_SUBTYPES: Tuple[str, ...] = (
    "residential", "commercial", "industrial", "education", "civic",
    "medical", "religious", "transportation", "entertainment"
)
ROAD_CLASSES: Tuple[str, ...] = ("primary", "secondary", "tertiary", "residential")
TRANSIT_MODES: Tuple[str, ...] = ("tram", "metro", "rail", "bus")


def get_target_match_sql(target: str, alias: str = "fs") -> str:
    p, s, th, ty = f"{alias}.primary_cat", f"{alias}.secondary_cat", f"{alias}.theme", f"{alias}.type"
    mapping = {
        "park": f"({th} = 'base' AND {ty} = 'land_use' AND ({p} IN ('park', 'recreation') OR {s} IN ('park', 'recreation', 'garden', 'nature_reserve')))",
        "college_university": f"({th} = 'places' AND {ty} = 'place' AND ({p} = 'college_university' OR {s} = 'college_university'))",
        "school": f"({th} = 'places' AND {ty} = 'place' AND ({p} IN ('elementary_school', 'middle_school', 'high_school', 'preschool', 'place_of_learning', 'school') OR {s} IN ('elementary_school', 'middle_school', 'high_school', 'preschool', 'place_of_learning', 'school')))",
        "hospital": f"({th} = 'places' AND {ty} = 'place' AND ({p} = 'hospital' OR {s} = 'hospital'))",
        "pharmacy": f"({th} = 'places' AND {ty} = 'place' AND ({p} = 'pharmacy' OR {s} = 'pharmacy'))",
        "supermarket": f"({th} = 'places' AND {ty} = 'place' AND ({p} IN ('food_and_beverage_store', 'convenience_store', 'supermarket') OR {s} IN ('supermarket', 'grocery_store', 'food_and_beverage_store', 'convenience_store')))",
        "restaurant": f"({th} = 'places' AND {ty} = 'place' AND ({p} IN ('restaurant', 'casual_eatery', 'fast_food_restaurant', 'cafe') OR {s} IN ('restaurant', 'casual_eatery', 'fast_food_restaurant', 'cafe')))",
        "stop_tram": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_tram', '0', 'tram'))",
        "stop_metro": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_metro', '1', 'metro'))",
        "stop_rail": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_rail', '2', 'rail'))",
        "stop_bus": f"({th} = 'transit' AND {ty} = 'stop' AND {s} IN ('stop_bus', '3', 'bus'))",
    }
    return mapping[target] if target in mapping else f"({p} = '{target}' OR {s} = '{target}')"


class BaseWideContextProcessor(BaseProcessor):
    """
    [REG-WIDE-01] & [GLOBAL-ARC-31] Shared OOP Base Processor for build_context_store_res10 and build_wide_feature_table_res11.
    Centralizes Road <-> Transit <-> Building topological inheritance and SQL aggregation expressions.
    """
    BUILDING_SUBTYPES = BUILDING_SUBTYPES
    ROAD_CLASSES = ROAD_CLASSES
    TRANSIT_MODES = TRANSIT_MODES

    @staticmethod
    def bld_agg_sql(alias: str = "b") -> str:
        known_in = ", ".join(f"'{s}'" for s in BUILDING_SUBTYPES)
        sub_cols = [f"COALESCE(BOOL_OR({alias}.subtype = '{s}'), FALSE) AS has_bld_{s}" for s in BUILDING_SUBTYPES]
        sub_cols.append(
            f"COALESCE(BOOL_OR({alias}.subtype = '' OR {alias}.subtype NOT IN ({known_in})), FALSE) AS has_bld_unclassified"
        )
        return ", ".join(sub_cols)

    @staticmethod
    def topo_agg_sql(alias: str = "t") -> str:
        cols = [f"is_face_to_{rc}" for rc in ROAD_CLASSES] + ["is_facing_road_with_tram", "is_facing_road_with_bus"] + [f"has_pass_{i}" for i in range(1, 5)]
        return ", ".join([f"COALESCE(BOOL_OR({alias}.{c}), FALSE) AS {c}" for c in cols])

    @staticmethod
    def trans_agg_sql() -> str:
        return ", ".join(
            [f"COALESCE(BOOL_OR(tok = 'road_{rc}'), FALSE) AS has_road_{rc}" for rc in ROAD_CLASSES]
            + [f"COALESCE(BOOL_OR(tok IN ('route_{m}', '{i}')), FALSE) AS has_route_{m}" for i, m in enumerate(TRANSIT_MODES)]
            + [f"COALESCE(BOOL_OR(tok IN ('stop_{m}', '{i}')), FALSE) AS has_stop_{m}" for i, m in enumerate(TRANSIT_MODES)]
        )

    def build_transport_token_unions(self, flt_tables: Dict[str, str], include_geom: bool = False) -> List[str]:
        geom_col = ", geometry" if include_geom else ""
        geom_flt = "geometry IS NOT NULL AND " if include_geom else ""
        parts: List[str] = []
        if "transportation_segment" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transportation_segment"]):
            parts.append(f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, 'road_' || COALESCE(CAST(misc.class AS VARCHAR), '') AS tok FROM {flt_tables['transportation_segment']} WHERE {geom_flt}h3_res10 IS NOT NULL")
        if "transit_route" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transit_route"]):
            parts.append(f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, CASE COALESCE(CAST(misc.route_type AS VARCHAR), '') WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro' WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus' ELSE COALESCE(CAST(misc.route_type AS VARCHAR), 'route_bus') END AS tok FROM {flt_tables['transit_route']} WHERE {geom_flt}h3_res10 IS NOT NULL")
        if "transit_stop" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transit_stop"]):
            parts.append(f"SELECT unnest(h3_res10)::BIGINT AS h3_res10{geom_col}, unnest(CASE WHEN misc.route_types IS NOT NULL AND len(misc.route_types) > 0 THEN misc.route_types ELSE [COALESCE(CAST(misc.route_type AS VARCHAR), 'stop_bus')]::VARCHAR[] END) AS tok FROM {flt_tables['transit_stop']} WHERE {geom_flt}h3_res10 IS NOT NULL")
        return parts

    def build_building_topology_lookup(self, flt_tables: Dict[str, str], topo_store_expr: Optional[str], out_temp_table: str = "tmp_bld_topo_lookup") -> None:
        self.conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {out_temp_table} (building_id VARCHAR, is_face_to_primary BOOLEAN, is_face_to_secondary BOOLEAN, "
            f"is_face_to_tertiary BOOLEAN, is_face_to_residential BOOLEAN, is_facing_road_with_tram BOOLEAN, is_facing_road_with_bus BOOLEAN, "
            f"has_pass_1 BOOLEAN, has_pass_2 BOOLEAN, has_pass_3 BOOLEAN, has_pass_4 BOOLEAN)"
        )
        if not topo_store_expr:
            return
        road_cte = "SELECT ''::VARCHAR AS segment_id, 0::BIGINT AS h3_res10 WHERE 1=0"
        if "transportation_segment" in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables["transportation_segment"]):
            r_tbl = flt_tables["transportation_segment"]
            road_cte = f"SELECT {self.resolve_entity_id_expr(r_tbl)}::VARCHAR AS segment_id, unnest(h3_res10)::BIGINT AS h3_res10 FROM {r_tbl} WHERE h3_res10 IS NOT NULL"
        t_unions = [
            f"SELECT unnest(h3_res10)::BIGINT AS h3_res10, CASE WHEN COALESCE(CAST(misc.route_type AS VARCHAR), '') IN {tv} THEN 'tram' WHEN COALESCE(CAST(misc.route_type AS VARCHAR), '') IN {bv} THEN 'bus' ELSE 'other' END AS t_mode FROM {flt_tables[k]} WHERE h3_res10 IS NOT NULL"
            for k, tv, bv in (("transit_route", "('0', 'route_tram', 'tram')", "('3', 'route_bus', 'bus')"), ("transit_stop", "('0', 'stop_tram', 'tram')", "('3', 'stop_bus', 'bus')"))
            if k in flt_tables and "h3_res10" in self.get_relation_columns(flt_tables[k])
        ]
        t_cte = " UNION ALL ".join(t_unions) if t_unions else "SELECT 0::BIGINT AS h3_res10, ''::VARCHAR AS t_mode WHERE 1=0"
        self.conn.execute(
            f"INSERT INTO {out_temp_table} WITH road_cells AS ({road_cte}), "
            f"qualified_segments AS (SELECT r.segment_id, COALESCE(BOOL_OR(t.t_mode = 'tram'), FALSE) AS seg_has_tram, COALESCE(BOOL_OR(t.t_mode = 'bus'), FALSE) AS seg_has_bus FROM road_cells r LEFT JOIN ({t_cte}) t ON r.h3_res10 = t.h3_res10 GROUP BY r.segment_id), "
            f"unnested_topo AS (SELECT regexp_replace(building_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') AS building_id, unnest(facing_segments) AS seg FROM {topo_store_expr} WHERE facing_segments IS NOT NULL AND len(facing_segments) > 0) "
            f"SELECT u.building_id, COALESCE(BOOL_OR(u.seg.class = 'primary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'secondary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'tertiary'), FALSE), COALESCE(BOOL_OR(u.seg.class = 'residential'), FALSE), "
            f"COALESCE(BOOL_OR(COALESCE(q.seg_has_tram, FALSE)), FALSE), COALESCE(BOOL_OR(COALESCE(q.seg_has_bus, FALSE)), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 1), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 2), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 3), FALSE), COALESCE(BOOL_OR(u.seg.distance_pass = 4), FALSE) "
            f"FROM unnested_topo u LEFT JOIN qualified_segments q ON regexp_replace(u.seg.segment_id::VARCHAR, '_[0-9a-f]+_[0-9]+$', '') = q.segment_id GROUP BY u.building_id"
        )


class ContextStoreRes10Processor(BaseWideContextProcessor):
    """
    [REG-WIDE-01] & [GLOBAL-ARC-31] Structured Context Store Processor at H3 Resolution 10.
    """
    def process_context_store(
        self,
        flt_tables: Dict[str, str],
        topo_store_expr: Optional[str],
        fs_res9_expr: Optional[str],
        polyfill_exprs: Dict[Tuple[str, int], str],
        output_table_name: str
    ) -> None:
        t0 = time.time()
        targets = [str(t) for t in self.config["build_context_store_res10.accessibility_targets"]]
        profiles = self.config["global.routing_profiles"]
        active_res = int(self.config["global.active_h3_resolution"])
        contract = ParquetContractValidator.get_context_store_res10_contract()

        cell_unions = [
            f"SELECT unnest(h3_res10)::BIGINT AS h3_res10 FROM {tbl} WHERE h3_res10 IS NOT NULL"
            for tbl in flt_tables.values() if "h3_res10" in self.get_relation_columns(tbl)
        ]
        if not cell_unions:
            logger.warning("[GLOBAL-ARC-14] Empty state detected for build_context_store_res10.")
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return

        self.conn.execute(f"""
            CREATE OR REPLACE TEMP TABLE tmp_active_res10 AS
            SELECT DISTINCT h3_res10, h3_to_parent_udf(h3_res10, 9)::BIGINT AS h3_res9, h3_to_parent_udf(h3_res10, 8)::BIGINT AS h3_res8
            FROM ({" UNION ALL ".join(cell_unions)}) WHERE h3_res10 IS NOT NULL AND h3_res10 > 0
        """)
        cnt_row = self.conn.execute("SELECT COUNT(*) FROM tmp_active_res10").fetchone()
        if not cnt_row or int(cnt_row[0]) == 0:
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return

        self.build_building_topology_lookup(flt_tables, topo_store_expr, "tmp_bld_topo_lookup")
        if "buildings_building" in flt_tables:
            b_tbl = flt_tables["buildings_building"]
            b_id = self.resolve_entity_id_expr(b_tbl)
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_res10_bld_topo AS
                WITH bld_unnested AS (SELECT unnest(h3_res10)::BIGINT AS h3_res10, {b_id}::VARCHAR AS building_id, COALESCE(CAST(misc.subtype AS VARCHAR), '') AS subtype FROM {b_tbl} WHERE h3_res10 IS NOT NULL)
                SELECT b.h3_res10, TRUE AS any_bld, {self.bld_agg_sql('b')}, {self.topo_agg_sql('t')}
                FROM bld_unnested b LEFT JOIN tmp_bld_topo_lookup t ON b.building_id = t.building_id GROUP BY b.h3_res10
            """)
        else:
            empty_bld = ", ".join([f"FALSE AS has_bld_{s}" for s in (*BUILDING_SUBTYPES, "unclassified")])
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_res10_bld_topo AS SELECT 0::BIGINT AS h3_res10, FALSE AS any_bld, {empty_bld}, FALSE AS is_face_to_primary, FALSE AS is_face_to_secondary, FALSE AS is_face_to_tertiary, FALSE AS is_face_to_residential, FALSE AS is_facing_road_with_tram, FALSE AS is_facing_road_with_bus, FALSE AS has_pass_1, FALSE AS has_pass_2, FALSE AS has_pass_3, FALSE AS has_pass_4 WHERE 1=0")

        tr_parts = self.build_transport_token_unions(flt_tables, include_geom=False)
        tr_union = " UNION ALL ".join(tr_parts) if tr_parts else "SELECT 0::BIGINT AS h3_res10, ''::VARCHAR AS tok WHERE 1=0"
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_res10_trans AS SELECT h3_res10, TRUE AS any_trans, {self.trans_agg_sql()} FROM ({tr_union}) GROUP BY h3_res10")

        acc_cols, acc_joins, map_keys, map_vals = [], [], [], []
        if fs_res9_expr:
            target_cases = ", ".join([f"BOOL_OR({get_target_match_sql(t, 'fs')}) AS tgt_{t}" for t in targets])
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_fs_targets AS SELECT fs.h3_index, {target_cases} FROM {fs_res9_expr} fs GROUP BY fs.h3_index")

        for idx, p in enumerate(profiles):
            mode, contour = str(p["mode"]), int(p["contour"])
            orig_res = int(p["origin_res"]) if "origin_res" in p else active_res
            orig_res = orig_res if orig_res in (8, 9, 10) else 9
            tbl_alias = f"acc_{idx}"
            has_poly = bool(fs_res9_expr and (mode, contour) in polyfill_exprs)
            if has_poly:
                t_aggs = ", ".join([f"COALESCE(BOOL_OR(ft.tgt_{t}), FALSE) AS is_{t}_{contour}_{mode}" for t in targets])
                self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_prof_{idx} AS SELECT p.origin_h3_cell, {t_aggs} FROM {polyfill_exprs[(mode, contour)]} p JOIN tmp_fs_targets ft ON p.isochrone_h3_cell = ft.h3_index GROUP BY p.origin_h3_cell")
                acc_joins.append(f"LEFT JOIN tmp_prof_{idx} {tbl_alias} ON {tbl_alias}.origin_h3_cell = c.h3_res{orig_res}")
            for t in targets:
                col = f"is_{t}_{contour}_{mode}"
                if col not in acc_cols:
                    acc_cols.append(col)
                    map_keys.append(f"'{col}'")
                    map_vals.append(f"COALESCE({tbl_alias}.{col}, FALSE)" if has_poly else "FALSE")

        bld_struct = ", ".join([f"'has_bld_{s}': COALESCE(bt.has_bld_{s}, FALSE)" for s in (*BUILDING_SUBTYPES, "unclassified")])
        topo_struct = ", ".join([f"'{c}': COALESCE(bt.{c}, FALSE)" for c in ([f"is_face_to_{rc}" for rc in ROAD_CLASSES] + ["is_facing_road_with_tram", "is_facing_road_with_bus"] + [f"has_pass_{i}" for i in range(1, 5)])])
        trans_struct = ", ".join([f"'has_road_{rc}': COALESCE(tr.has_road_{rc}, FALSE)" for rc in ROAD_CLASSES] + [f"'has_route_{m}': COALESCE(tr.has_route_{m}, FALSE)" for m in TRANSIT_MODES] + [f"'has_stop_{m}': COALESCE(tr.has_stop_{m}, FALSE)" for m in TRANSIT_MODES])
        map_expr = f"MAP([{', '.join(map_keys)}]::VARCHAR[], [{', '.join(map_vals)}]::BOOLEAN[])::MAP(VARCHAR, BOOLEAN)" if map_keys else "MAP([]::VARCHAR[], []::BOOLEAN[])::MAP(VARCHAR, BOOLEAN)"
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT c.h3_res10::BIGINT AS h3_res10, c.h3_res9::BIGINT AS h3_res9, c.h3_res8::BIGINT AS h3_res8,
                   (COALESCE(bt.any_bld, FALSE) OR COALESCE(tr.any_trans, FALSE))::BOOLEAN AS is_eligible_for_res11,
                   {{{bld_struct}}} AS building_type, {{{topo_struct}}} AS topology_type, {{{trans_struct}}} AS transportation_type, {map_expr} AS accessibility_flags
            FROM tmp_active_res10 c LEFT JOIN tmp_res10_bld_topo bt ON c.h3_res10 = bt.h3_res10 LEFT JOIN tmp_res10_trans tr ON c.h3_res10 = tr.h3_res10 {" ".join(acc_joins)}
            ORDER BY c.h3_res10, c.h3_res9, c.h3_res8
        """)
        log_perf("1. Context Store Res 10 STRUCT & MAP Consolidation", t0, "build_context_store_res10", conn=self.conn)