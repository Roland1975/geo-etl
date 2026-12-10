# core/logic_overture_build_routing_targets.py

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from core.base_processor import BaseProcessor
from core.mixins.overture_build_routing_targets import OvertureTargetsAuditMixin
from core.udfs.udfs_polyfill_flat import expand_h3_grid_rings_to_flat_arrow_table
from core.utils.utils_execution import log_perf

logger = logging.getLogger(__name__)
_OV_ROUTING_SQL_DIR = Path("core/sql/overture_build_routing_targets")
_STAGE_ID = "overture_build_routing_targets"


class OvertureRoutingTargetsProcessor(OvertureTargetsAuditMixin, BaseProcessor):
    """
    [REG-DL-03], [REG-VAL-08], [GLOBAL-ARC-10], [GLOBAL-ARC-20], [GLOBAL-ARC-25], [GLOBAL-ARC-31],
    [GLOBAL-ARC-36], [GLOBAL-ARC-37], [GLOBAL-ARC-43], [GLOBAL-ARC-45], [GLOBAL-ARC-49], [GLOBAL-ARC-50],
    [GLOBAL-ARC-51] & [GLOBAL-ARC-52]
    OVERTURE Stage 60: Fresh-DuckDB Overture-only 0D/1D/2D targets (QGIS WKB on 2D), 4 pure Overture NMS strata
    and pre-aggregated N3 Res 9 cell masses (0 GTFS) consuming Stage 58 habitable origins Parquets.
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        routing_targets_memory_limit_gb: Optional[int] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        raw_mem = (
            int(routing_targets_memory_limit_gb)
            if routing_targets_memory_limit_gb is not None
            else int(self.config[f"{_STAGE_ID}.routing_targets_memory_limit_gb"])
        )
        self.routing_targets_memory_limit_gb: int = max(1, raw_mem)
        self.conn.execute(f"SET memory_limit = '{self.routing_targets_memory_limit_gb}GB'")

    def _prepare_raw_2d_views(
        self, raw_2d_exprs: Dict[str, str], flt_cfg: Dict[str, Dict[str, str]], magnet_features_expr: str
    ) -> int:
        """[REG-DL-03] [GLOBAL-ARC-10] [GLOBAL-ARC-37] Pre-filters active 2D_POLY ids (0 geometry read) then projects raw 2D sources into {metric_crs}."""
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_2d_active_slugs AS "
            "SELECT DISTINCT TRIM(tuple_slug)::VARCHAR AS tuple_slug FROM tmp_cfg_routing_tuples "
            "WHERE UPPER(TRIM(geom_family)) = '2D_POLY' AND LOWER(TRIM(enabled)) = 'true' "
            "AND TRIM(routing_stratum) = 'STRATUM_0_DISCRETE_POLE'"
        )
        raw_descs: Dict[str, Dict[str, str]] = {
            sk: {str(r[0]): str(r[1]) for r in self.conn.execute(f"DESCRIBE FROM {raw_2d_exprs[sk]}").fetchall()}
            for sk in ("buildings_building", "base_land_use", "addresses_address", "transportation_segment")
        }
        poly_meta: Dict[str, Tuple[str, str, str]] = {}
        cand_unions: List[str] = [
            f"SELECT entity_id::VARCHAR AS entity_id FROM {magnet_features_expr} "
            "WHERE entity_role IN ('BUILDING', 'LAND_USE') AND entity_id IS NOT NULL "
            "AND tuple_slug IN (SELECT tuple_slug FROM tmp_2d_active_slugs)"
        ]
        for sk, pfx in (("buildings_building", "bld_"), ("base_land_use", "lu_")):
            desc = raw_descs[sk]
            sub_e = "LOWER(TRIM(CAST(subtype AS VARCHAR)))" if "subtype" in desc else "NULL::VARCHAR"
            cls_e = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in desc else "NULL::VARCHAR"
            allow_in = self.parse_pipe_to_sql_in_list(flt_cfg[sk]["allowed_dim1_pipe"], lowercase=True)
            allow_null = flt_cfg[sk]["allow_null_dim1"].strip().lower() == "true"
            w_sql = f"({sub_e} IS NULL OR {sub_e} = '' OR {sub_e} IN ({allow_in}))" if allow_null else f"({sub_e} IN ({allow_in}))"
            poly_meta[sk] = (sub_e, cls_e, w_sql)
            raw_slug_e = (
                f"LOWER(REGEXP_REPLACE('{pfx}' || COALESCE(NULLIF({sub_e}, ''), 'unclassified') || '__' "
                f"|| COALESCE(NULLIF({cls_e}, ''), 'unclassified'), '[^a-zA-Z0-9_]+', '_', 'g'))"
            )
            cand_unions.append(
                f"SELECT id::VARCHAR AS entity_id FROM {raw_2d_exprs[sk]} "
                f"WHERE id IS NOT NULL AND {w_sql} AND {raw_slug_e} IN (SELECT tuple_slug FROM tmp_2d_active_slugs)"
            )
        self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_2d_cand_ids AS " + " UNION ".join(cand_unions))

        def_proj: Dict[str, str] = {}
        for sk in ("buildings_building", "base_land_use", "addresses_address", "transportation_segment"):
            expr, desc = raw_2d_exprs[sk], raw_descs[sk]
            geom_wgs = "ST_GeomFromWKB(geometry)" if desc["geometry"].upper() == "BLOB" else "geometry"
            geom_m = f"ST_Transform({geom_wgs}, 'OGC:CRS84', '{self.metric_crs}', true)"
            if sk in ("buildings_building", "base_land_use"):
                sub_e, cls_e, w_sql = poly_meta[sk]
                nm_e = "names.primary" if "names" in desc else "NULL::VARCHAR"
                if "names" in desc and "common" in desc["names"].lower():
                    n_fr = "COALESCE(NULLIF(TRIM(element_at(names.common, 'fr')[1]), ''), CASE WHEN strpos(COALESCE(names.primary, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(names.primary, ' - ', 1)), '') ELSE NULLIF(TRIM(names.primary), '') END)"
                elif "names" in desc:
                    n_fr = "CASE WHEN strpos(COALESCE(names.primary, ''), ' - ') > 0 THEN NULLIF(TRIM(split_part(names.primary, ' - ', 1)), '') ELSE NULLIF(TRIM(names.primary), '') END"
                else:
                    n_fr = "NULL::VARCHAR"
                v_name = "tmp_ov_2d_bld" if sk == "buildings_building" else "tmp_ov_2d_lu"
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW {v_name} AS "
                    f"SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, ST_Multi({geom_m})::GEOMETRY('{self.metric_crs}') AS geometry, "
                    f"{{ 'subtype': {sub_e}, 'class': {cls_e}, 'name': {nm_e}, 'name_fr': {n_fr} }} AS misc "
                    f"FROM {expr} WHERE geometry IS NOT NULL AND {w_sql} AND id::VARCHAR IN (SELECT entity_id FROM tmp_2d_cand_ids)"
                )
                def_proj[sk] = v_name
            elif sk == "addresses_address":
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW tmp_ov_2d_addr AS "
                    f"SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {geom_m}::GEOMETRY('{self.metric_crs}') AS geometry "
                    f"FROM {expr} WHERE geometry IS NOT NULL"
                )
                def_proj[sk] = "tmp_ov_2d_addr"
            else:
                r_cls = 'LOWER(TRIM(CAST("class" AS VARCHAR)))' if "class" in desc else "'unclassified'"
                r_allow = self.parse_pipe_to_sql_in_list(flt_cfg[sk]["allowed_dim1_pipe"], lowercase=True)
                self.conn.execute(
                    f"CREATE OR REPLACE TEMP VIEW tmp_ov_2d_seg AS "
                    f"SELECT id::VARCHAR AS id, id::VARCHAR AS entity_id, {geom_m}::GEOMETRY('{self.metric_crs}') AS geometry "
                    f"FROM {expr} WHERE geometry IS NOT NULL AND {r_cls} IN ({r_allow})"
                )
                def_proj[sk] = "tmp_ov_2d_seg"

        n_polys = int(
            self.prepare_2d_polygon_target_sources(
                ent_bld_expr=def_proj["buildings_building"],
                flt_tables={
                    "base_land_use": def_proj["base_land_use"],
                    "addresses_address": def_proj["addresses_address"],
                    "transportation_segment": def_proj["transportation_segment"],
                },
                magnet_features_expr=magnet_features_expr,
                cfg_table_name="tmp_cfg_routing_tuples",
                include_terminals=True,
                cand_ids_table="tmp_2d_cand_ids",
            )
        )
        self.conn.execute("DROP TABLE IF EXISTS tmp_2d_cand_ids; DROP TABLE IF EXISTS tmp_2d_active_slugs;")
        return n_polys

    def _expand_nms_rings(self, ring_k: int, nms_k: int) -> int:
        """[REG-DL-03] [GLOBAL-ARC-45] [GLOBAL-ARC-49] Zero-UNNEST PyArrow Ring-k & NMS k-ring expansion."""
        mass_cells = [
            int(r[0])
            for r in self.conn.execute(
                "SELECT DISTINCT cell_h3 FROM tmp_ov_cell_masses WHERE cell_h3 > 0 ORDER BY 1"
            ).fetchall()
        ]
        if not mass_cells:
            self.conn.execute(
                "CREATE OR REPLACE TEMP TABLE tmp_ring3_expansion_pairs AS "
                "SELECT 0::BIGINT AS center_cell, 0::BIGINT AS neighbor_cell, 0::INTEGER AS ring_dist WHERE 1=0"
            )
            self.conn.execute(
                "CREATE OR REPLACE TEMP VIEW tmp_nms_k3_pairs AS SELECT * FROM tmp_ring3_expansion_pairs WHERE ring_dist BETWEEN 1 AND 1"
            )
            return 0

        seed_arrow = expand_h3_grid_rings_to_flat_arrow_table(mass_cells, ring_k, include_center=True)
        cand_cells = sorted(set(seed_arrow.column("neighbor_cell").to_pylist()))
        del seed_arrow
        r3_arrow = expand_h3_grid_rings_to_flat_arrow_table(cand_cells, max(ring_k, nms_k), include_center=True)
        n_pairs = int(r3_arrow.num_rows)
        del mass_cells, cand_cells
        self.conn.register("tmp_ov_ring3_arrow", r3_arrow)
        try:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_ring3_expansion_pairs AS SELECT * FROM tmp_ov_ring3_arrow")
        finally:
            self.conn.unregister("tmp_ov_ring3_arrow")
        del r3_arrow
        self.conn.execute(
            f"CREATE OR REPLACE TEMP VIEW tmp_nms_k3_pairs AS SELECT * FROM tmp_ring3_expansion_pairs WHERE ring_dist BETWEEN 1 AND {nms_k}"
        )
        return n_pairs

    def process_overture_routing_targets(
        self,
        morph_exprs: Dict[str, str],
        origins_exprs: Dict[str, str],
        raw_2d_exprs: Dict[str, str],
        out_tables: Dict[str, str],
    ) -> Dict[str, int]:
        """[REG-DL-03] [REG-VAL-08] Builds all 6 Overture-only Stage 60 routing target & NMS/N3 tables (0 GTFS)."""
        t0 = time.time()
        cfg = self.load_overture_routing_cfgs()

        orig_cnt = int((self.conn.execute(f"SELECT COUNT(*) FROM {origins_exprs['ov_origins_res11']}").fetchone() or (0,))[0])
        if orig_cnt == 0:
            self.materialize_zero_row_outputs(out_tables)
            return {cid: 0 for cid in out_tables}

        topo_cnt = int((self.conn.execute(f"SELECT COUNT(*) FROM {morph_exprs['ov_road_topology_res12']}").fetchone() or (0,))[0])
        topo_expr = morph_exprs["ov_road_topology_res12"]
        if topo_cnt == 0:
            self.conn.execute(f"CREATE OR REPLACE TEMP VIEW tmp_ov_empty_topo AS SELECT * EXCLUDE (geometry), NULL::GEOMETRY('{self.metric_crs}') AS geometry FROM {topo_expr} WHERE 1=0")
            topo_expr = "tmp_ov_empty_topo"

        sql_01 = (_OV_ROUTING_SQL_DIR / "01_ov_origins_and_targets_0d_1d.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                sql_01,
                road_topo_expr=topo_expr,
                origins_res11_expr=origins_exprs["ov_origins_res11"],
                origin_map_expr=origins_exprs["ov_origin_res12_to_res11_map"],
                magnet_features_expr=morph_exprs["ov_super_magnet_features"],
                hw_targets_expr=morph_exprs["ov_highway_access_targets"],
                enable_hygiene_sql=cfg["enable_hygiene_sql"],
                onramp_junction_max_dist_m=cfg["onramp_junction_max_dist_m"],
                score_neutral=cfg["score_neutral"],
            )
        )
        log_perf("60.1 Overture 0D/1D Targets & N3 Res 9 Masses (Stage 58 Origins)", t0, _STAGE_ID, conn=self.conn)

        t1 = time.time()
        self._expand_nms_rings(cfg["ring_k"], cfg["nms_k"])
        self._prepare_raw_2d_views(raw_2d_exprs, cfg["flt_cfg"], morph_exprs["ov_super_magnet_features"])
        sql_02 = (_OV_ROUTING_SQL_DIR / "02_ov_targets_2d_and_nms_masses.sql").read_text(encoding="utf-8")
        self.conn.execute(
            self.render_sql(
                sql_02,
                road_topo_expr=topo_expr,
                facade_max_dist_m=cfg["facade_max_dist_m"],
                courtyard_fallback_max_dist_m=cfg["courtyard_fallback_max_dist_m"],
                bosa_door_max_dist_m=cfg["bosa_door_max_dist_m"],
                path_crossing_max_dist_m=cfg["path_crossing_max_dist_m"],
            )
        )
        for qgis_2d_cid in ("ov_targets_2d_single_street", "ov_targets_2d_multi_street"):
            enforce_strict_multipart_geometry(self.conn, out_tables[qgis_2d_cid], "geometry", "MULTIPOINT")
        log_perf("60.2 2D Polygon Targets (WKB QGIS) & 4 Pure Overture NMS Strata", t1, _STAGE_ID, conn=self.conn)
        return {
            cid: int((self.conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone() or (0,))[0])
            for cid, tbl in out_tables.items()
        }
