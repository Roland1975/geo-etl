# tests/reg/wide_tables/mixin_wide_tables.py
# VERSION ID: 03

from pathlib import Path
from typing import Dict, Tuple
import h3

from core.logic_build_context_store_res10 import ContextStoreRes10Processor
from core.logic_build_wide_feature_table_res11 import WideFeatureTableRes11Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest


class WideTablesSuiteMixin(BaseGeoETLTest):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-28] Shared SSOT mock fixture for Stage 51, 52, 98 & 99 tests."""

    def build_wide_res10_res11_fixture(self) -> Tuple[int, int, int, Path, Dict[str, Path]]:
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")

        raw_c10 = lat_fn(50.812, 4.355, 10)
        c10_int = raw_c10 if isinstance(raw_c10, int) else int(raw_c10, 16)
        raw_c9 = parent_fn(hex(c10_int)[2:], 9)
        c9_int = raw_c9 if isinstance(raw_c9, int) else int(raw_c9, 16)
        raw_c8 = parent_fn(hex(c10_int)[2:], 8)
        c8_int = raw_c8 if isinstance(raw_c8, int) else int(raw_c8, 16)
        c9_hex = hex(c9_int)[2:]

        bld_parent_id = "88e58876-84c3-4062-a479-e3b834307f7c"
        bld_isolated_id = "99f69987-84c3-4062-a479-e3b834307f7c"
        bld_unclassified_id = "77d47765-84c3-4062-a479-e3b834307f7c"
        road_parent_id = "08b12ae0-635e-49bc-a2d9-cf3b1dc97424"

        poly_wkt_wgs84 = "POLYGON((4.353 50.811, 4.353 50.813, 4.357 50.813, 4.357 50.811, 4.353 50.811))"
        geom_3812_expr = f"ST_Multi(ST_Transform(ST_GeomFromText('{poly_wkt_wgs84}'), 'OGC:CRS84', 'EPSG:3812', true))::GEOMETRY('EPSG:3812')"
        h3_cols = {"h3_res8": f"[{c8_int}]::BIGINT[]", "h3_res9": f"[{c9_int}]::BIGINT[]", "h3_res10": f"[{c10_int}]::BIGINT[]"}

        self.given_master_table(
            "mock_flt_bld",
            rows=[
                {"id": f"'{bld_parent_id}_{c9_hex}_1'", "entity_id": f"'{bld_parent_id}_{c9_hex}_1'", "h3_cell": f"{c9_int}::BIGINT", "geometry": geom_3812_expr, "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': 'residential', 'class': 'house'}", **h3_cols},
                {"id": f"'{bld_isolated_id}_{c9_hex}_1'", "entity_id": f"'{bld_isolated_id}_{c9_hex}_1'", "h3_cell": f"{c9_int}::BIGINT", "geometry": geom_3812_expr, "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': 'commercial', 'class': 'retail'}", **h3_cols},
                {"id": f"'{bld_unclassified_id}_{c9_hex}_1'", "entity_id": f"'{bld_unclassified_id}_{c9_hex}_1'", "h3_cell": f"{c9_int}::BIGINT", "geometry": geom_3812_expr, "theme": "'buildings'", "type": "'building'", "misc": "{'subtype': NULL, 'class': NULL}", **h3_cols},
            ],
            resolutions=[8, 9, 10], include_siblings=True,
        )
        self.given_master_table(
            "mock_flt_road",
            rows=[{"id": f"'{road_parent_id}_{c9_hex}_1'", "entity_id": f"'{road_parent_id}_{c9_hex}_1'", "h3_cell": f"{c9_int}::BIGINT", "geometry": geom_3812_expr, "theme": "'transportation'", "type": "'segment'", "misc": "{'class': 'secondary', 'subclass': 'street'}", **h3_cols}],
            resolutions=[8, 9, 10], include_siblings=True,
        )
        self.given_master_table(
            "mock_flt_route",
            rows=[{"id": f"'route_1_{c9_hex}_1'", "entity_id": "'route_1'", "h3_cell": f"{c9_int}::BIGINT", "geometry": geom_3812_expr, "theme": "'transit'", "type": "'route'", "misc": "{'operator': 'STIB', 'route_type': 'route_tram'}", **h3_cols}],
            resolutions=[8, 9, 10], include_siblings=True,
        )
        self.given_master_table(
            "mock_flt_stop",
            rows=[{"id": f"'stop_1_{c9_hex}_1'", "entity_id": "'stop_1'", "h3_cell": f"{c9_int}::BIGINT", "geometry": geom_3812_expr, "theme": "'transit'", "type": "'stop'", "misc": "{'operator': 'STIB', 'route_type': 'stop_bus', 'route_types': ['stop_bus']}", **h3_cols}],
            resolutions=[8, 9, 10], include_siblings=True,
        )

        self.given_table(
            "mock_super_atomic", ParquetContractValidator.get_super_entities_atomic_contract(),
            rows=[
                {"entity_id": "'addr_orphan_1'", "entity_role": "'ADDRESS'", "theme": "'addresses'", "type": "'address'", "primary_cat": "'1180'", "secondary_cat": "'Rue Test'", "host_target_type": "'NONE'", "match_pass": "'PASS_4_ORPHAN'", "is_h3_fused": "FALSE", "h3_cell": f"{c9_int}::BIGINT", **h3_cols},
                {"entity_id": "'poi_orphan_1'", "entity_role": "'POI'", "theme": "'places'", "type": "'place'", "primary_cat": "'cafe'", "secondary_cat": "'cafe'", "host_target_type": "'NONE'", "match_pass": "'PASS_4_ORPHAN'", "is_h3_fused": "FALSE", "h3_cell": f"{c9_int}::BIGINT", **h3_cols},
                {"entity_id": "'poi_fused_1'", "entity_role": "'POI'", "theme": "'places'", "type": "'place'", "primary_cat": "'school'", "secondary_cat": "'high_school'", "host_target_type": "'BUILDING'", "match_pass": "'PASS_1_CONTAINS'", "is_h3_fused": "TRUE", "h3_cell": f"{c9_int}::BIGINT", **h3_cols},
            ],
        )
        self.given_table(
            "mock_topo_store", ParquetContractValidator._get_contract("exec_topology_face_to_face", feature_type="store"),
            rows=[{"building_id": f"'{bld_parent_id}'", "facing_segments": f"[{{'segment_id': '{road_parent_id}', 'class': 'secondary', 'street_fr': 'Rue Test', 'street_nl': 'Teststraat', 'distance_pass': 2, 'distance_m': 11.0, 'anchor_h3_res14': 123::BIGINT}}]"}],
        )
        self.given_table(
            "mock_fs_res9", ParquetContractValidator.get_node_schema_contract(),
            rows=[{"h3_index": f"{c9_int}::BIGINT", "id": "'park_1_frag'", "entity_id": "'park_1'", "theme": "'base'", "type": "'land_use'", "primary_cat": "'park'", "secondary_cat": "'park'"}],
        )
        self.given_table(
            "mock_poly_ped_5", ParquetContractValidator.get_flat_h3_schema_contract(),
            rows=[{"origin_h3_cell": f"{c9_int}::BIGINT", "costing": "'pedestrian'", "contour": "5", "isochrone_h3_cell": f"{c9_int}::BIGINT", "parent_h3_cell": f"{c8_int}::BIGINT"}],
        )

        flt_tables = {
            "buildings_building": "mock_flt_bld", "transportation_segment": "mock_flt_road",
            "transit_route": "mock_flt_route", "transit_stop": "mock_flt_stop",
        }
        ContextStoreRes10Processor(self.db, config=self.config).process_context_store(
            flt_tables=flt_tables, topo_store_expr="mock_topo_store", fs_res9_expr="mock_fs_res9",
            polyfill_exprs={("pedestrian", 5): "mock_poly_ped_5"}, output_table_name="out_ctx_res10", super_atomic_expr="mock_super_atomic",
        )
        WideFeatureTableRes11Processor(self.db, config=self.config).process_wide_table(
            context_res10_expr="out_ctx_res10", flt_tables=flt_tables, topo_store_expr="mock_topo_store",
            output_table_name="out_wide_res11", only_eligible_res10_cells=True, super_atomic_expr="mock_super_atomic",
        )

        run_dir = self.tmp_path / "data" / "runs" / "ISO_WIDE_TEST"
        stage_dirs: Dict[str, Path] = {}
        for stg in ("filter_entity_store", "topology_face_to_face", "build_super_entity_store", "build_context_store_res10", "build_wide_feature_table_res11"):
            s_dir = get_stage_run_dir(self.config, run_dir, stg)
            s_dir.mkdir(parents=True, exist_ok=True)
            stage_dirs[stg] = s_dir

        self.db.execute(f"COPY mock_flt_bld TO '{(stage_dirs['filter_entity_store'] / 'buildings_building.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_topo_store TO '{(stage_dirs['topology_face_to_face'] / 'face_to_face_store.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_super_atomic TO '{(stage_dirs['build_super_entity_store'] / 'super_entities_atomic.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY out_ctx_res10 TO '{(stage_dirs['build_context_store_res10'] / 'context_store_res10.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY out_wide_res11 TO '{(stage_dirs['build_wide_feature_table_res11'] / 'wide_feature_table_res11.parquet').as_posix()}' (FORMAT PARQUET)")

        return c8_int, c9_int, c10_int, run_dir, stage_dirs