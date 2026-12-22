# tests/reg/wide_tables/mixin_wide_tables.py

import json
from pathlib import Path
from typing import Dict, List, Sequence, Tuple
import h3

from core.parquet_contracts import ParquetContractValidator
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest


class WideTablesSuiteMixin(BaseGeoETLTest):
    """[REG-WIDE-01] & [GLOBAL-ARC-28] Shared base mixin for Dual Wide H3 Resolution 12 tests."""

    WIDE_BOOL_SCHEMA: Dict[str, str] = {
        "h3_res12": "BIGINT", "h3_res11": "BIGINT", "h3_res9": "BIGINT", "h3_res8": "BIGINT", "div_hash_id": "BIGINT",
        "has_route_tram": "BOOLEAN", "has_route_bus": "BOOLEAN", "has_macro_cat_healthcare": "BOOLEAN",
        "is_macro_cat_healthcare_5m_pedestrian": "BOOLEAN", "is_macro_cat_healthcare_10m_pedestrian": "BOOLEAN",
        "is_macro_cat_healthcare_15m_transit": "BOOLEAN", "is_macro_cat_healthcare_30m_transit": "BOOLEAN",
    }
    WIDE_CNT_SCHEMA: Dict[str, str] = {
        "h3_res12": "BIGINT", "h3_res11": "BIGINT", "h3_res9": "BIGINT", "h3_res8": "BIGINT", "div_hash_id": "BIGINT",
        "total_local_buildings_count": "INTEGER", "total_local_house_numbers_count": "INTEGER",
        "total_local_bosa_units_count": "INTEGER", "total_local_addresses_count": "INTEGER", "total_local_pois_count": "INTEGER",
        "macro_cat_healthcare_local_count": "INTEGER", "macro_cat_healthcare_5m_pedestrian_count": "INTEGER",
        "macro_cat_healthcare_10m_pedestrian_count": "INTEGER", "macro_cat_healthcare_15m_transit_count": "INTEGER",
        "macro_cat_healthcare_30m_transit_count": "INTEGER",
    }

    def resolve_h3_hierarchy(self, lat: float, lon: float) -> Tuple[int, int, int, int, str]:
        """Resolves (h3_res12, h3_res11, h3_res9, h3_res8, mag_hex) for a WGS84 coordinate."""
        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        parent_fn = h3.cell_to_parent if hasattr(h3, "cell_to_parent") else getattr(h3, "h3_to_parent")
        raw_c12 = lat_fn(lat, lon, 12)
        c12 = raw_c12 if isinstance(raw_c12, int) else int(raw_c12, 16)
        mag_hex = hex(c12)[2:]
        c11 = parent_fn(mag_hex, 11)
        c9 = parent_fn(mag_hex, 9)
        c8 = parent_fn(mag_hex, 8)
        return (
            c12,
            c11 if isinstance(c11, int) else int(c11, 16),
            c9 if isinstance(c9, int) else int(c9, 16),
            c8 if isinstance(c8, int) else int(c8, 16),
            mag_hex,
        )

    def create_wide_stage_dirs(self, run_name: str, stage_ids: Sequence[str]) -> Tuple[Path, Dict[str, Path]]:
        """Creates an isolated run directory and requested upstream stage subdirectories."""
        run_dir = self.tmp_path / "data" / "runs" / run_name
        dirs: Dict[str, Path] = {}
        for sid in stage_ids:
            sdir = get_stage_run_dir(self.config, run_dir, sid)
            sdir.mkdir(parents=True, exist_ok=True)
            dirs[sid] = sdir
        return run_dir, dirs

    def write_contract_parquet(
        self, table_name: str, contract: Dict[str, str], rows: List[Dict[str, str]], out_path: Path
    ) -> None:
        """Creates a contract-typed DuckDB table and exports it to Parquet."""
        self.given_table(table_name, contract, rows)
        self.db.execute(f"COPY {table_name} TO '{out_path.as_posix()}' (FORMAT PARQUET)")

    def init_overture_v3_dirs(self, sub_name: str = "ov_v3") -> Tuple[Path, Path]:
        """Configures isolated OVERTURE v3 capsule derived/{morphology,routing} directories inside tmp_path."""
        ov_base = self.tmp_path / sub_name
        runs_base = self.tmp_path / f"{sub_name}_runs"
        rel = resolve_active_overture_release(self.config)
        self.config["global.overture_release"] = rel
        ds = str(self.config["global.overture_source_dataset"]).strip().strip('"').strip("'")
        ov_run_id = f"OVERTURE_20261222T120000_{rel}_{ds}"
        ov_cap = runs_base / "overture" / ov_run_id
        morph_dir = ov_cap / "derived" / "morphology"
        rout_dir = ov_cap / "derived" / "routing"
        morph_dir.mkdir(parents=True, exist_ok=True)
        rout_dir.mkdir(parents=True, exist_ok=True)
        man_path = ov_base / "manifests" / "overture_manifest.json"
        man_path.parent.mkdir(parents=True, exist_ok=True)
        man_path.write_text(json.dumps({"schema_version": "overture_v3", "active_release": rel, "datasets": {ds: {"schema_version": "overture_v3", "derived_run_id": ov_run_id}}}), encoding="utf-8")
        self.config["global.overture_base_dir"] = ov_base.as_posix()
        self.config["global.output_base_dir"] = runs_base.as_posix()
        self.config["global.overture_manifest_path"] = man_path.as_posix()
        return morph_dir, rout_dir

    @staticmethod
    def make_wide_bool_row(h12: int, h11: int, h9: int, h8: int, div_id: int, *, active: bool = False, **overrides: str) -> Dict[str, str]:
        flag = "TRUE" if active else "FALSE"
        row = {"h3_res12": f"{h12}::BIGINT", "h3_res11": f"{h11}::BIGINT", "h3_res9": f"{h9}::BIGINT", "h3_res8": f"{h8}::BIGINT", "div_hash_id": f"{div_id}::BIGINT", "has_route_tram": flag, "has_route_bus": flag, "has_macro_cat_healthcare": flag, "is_macro_cat_healthcare_5m_pedestrian": flag, "is_macro_cat_healthcare_10m_pedestrian": flag, "is_macro_cat_healthcare_15m_transit": flag, "is_macro_cat_healthcare_30m_transit": flag}
        row.update(overrides)
        return row

    @staticmethod
    def make_wide_cnt_row(h12: int, h11: int, h9: int, h8: int, div_id: int, **overrides: str) -> Dict[str, str]:
        row = {"h3_res12": f"{h12}::BIGINT", "h3_res11": f"{h11}::BIGINT", "h3_res9": f"{h9}::BIGINT", "h3_res8": f"{h8}::BIGINT", "div_hash_id": f"{div_id}::BIGINT", "total_local_buildings_count": "0", "total_local_house_numbers_count": "0", "total_local_bosa_units_count": "0", "total_local_addresses_count": "0", "total_local_pois_count": "0", "macro_cat_healthcare_local_count": "0", "macro_cat_healthcare_5m_pedestrian_count": "0", "macro_cat_healthcare_10m_pedestrian_count": "0", "macro_cat_healthcare_15m_transit_count": "0", "macro_cat_healthcare_30m_transit_count": "0"}
        row.update(overrides)
        return row

    def seed_blind_spots_baseline_parquets(
        self, dirs: Dict[str, Path], morph_dir: Path, rout_dir: Path, v3: ParquetContractValidator,
        cell_a: Tuple[int, int, int, int, str], cell_b: Tuple[int, int, int, int, str],
        cell_c: Tuple[int, int, int, int, str], ant_cells: Tuple[int, int, int],
    ) -> Tuple[Dict[str, str], Dict[str, str], List[Dict[str, str]], Dict[str, str]]:
        """Seed the 6 upstream Parquets for Stage 52 blind-spot probes & return key target rows."""
        c12_a, c11_a, c9_a, c8_a, hex_a = cell_a
        c12_b, c11_b, c9_b, c8_b, hex_b = cell_b
        c12_c, c11_c, c9_c, c8_c, hex_c = cell_c
        c11_ant, c9_ant, c8_ant = ant_cells
        pt_a = "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')"
        pt_b = "ST_Multi(ST_GeomFromText('POINT(3924250 3093200)'))::GEOMETRY('EPSG:3035')"
        pt_c = "ST_Multi(ST_GeomFromText('POINT(3928000 3098000)'))::GEOMETRY('EPSG:3035')"
        self.write_contract_parquet(
            "mock_bs_idx", ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035"),
            [
                {"magnet_id": f"'{hex_a}'", "h3_res12": f"{c12_a}::BIGINT", "h3_res11": f"{c11_a}::BIGINT", "h3_res10": "0::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "anchor_res11_h3_res12": f"{c12_a}::BIGINT", "anchor_res9_h3_res12": f"{c12_a}::BIGINT", "div_hash_id": "101::BIGINT", "segment_id": "'s1'", "road_class": "'residential'", "road_subclass": "'street'", "n_buildings": "3::SMALLINT", "n_bosa_units": "5::SMALLINT", "geometry": pt_a},
                {"magnet_id": f"'{hex_b}'", "h3_res12": f"{c12_b}::BIGINT", "h3_res11": f"{c11_b}::BIGINT", "h3_res10": "0::BIGINT", "h3_res9": f"{c9_b}::BIGINT", "h3_res8": f"{c8_b}::BIGINT", "anchor_res11_h3_res12": f"{c12_b}::BIGINT", "anchor_res9_h3_res12": f"{c12_b}::BIGINT", "div_hash_id": "202::BIGINT", "segment_id": "'s2'", "road_class": "'residential'", "road_subclass": "'street'", "n_buildings": "2::SMALLINT", "n_bosa_units": "4::SMALLINT", "geometry": pt_b},
                {"magnet_id": f"'{hex_c}'", "h3_res12": f"{c12_c}::BIGINT", "h3_res11": f"{c11_c}::BIGINT", "h3_res10": "0::BIGINT", "h3_res9": f"{c9_c}::BIGINT", "h3_res8": f"{c8_c}::BIGINT", "anchor_res11_h3_res12": f"{c12_c}::BIGINT", "anchor_res9_h3_res12": f"{c12_c}::BIGINT", "div_hash_id": "202::BIGINT", "segment_id": "'s3'", "road_class": "'residential'", "road_subclass": "'street'", "n_buildings": "2::SMALLINT", "n_bosa_units": "3::SMALLINT", "geometry": pt_c},
            ], dirs["build_daas_index_res12"] / "super_magnet_index.parquet",
        )
        self.write_contract_parquet("mock_bs_div", ParquetContractValidator().get_contract("ov_division_lookup"), [{"div_hash_id": "101::BIGINT", "country_iso2": "'BE'", "language_zone": "'FR'"}, {"div_hash_id": "202::BIGINT", "country_iso2": "'BE'", "language_zone": "'NL'"}, {"div_hash_id": "303::BIGINT", "country_iso2": "'DE'", "language_zone": "'FR_DE_LB'"}], morph_dir / "ov_division_lookup.parquet")
        self.write_contract_parquet("mock_bs_orig", v3.get_contract("ov_origins_res11"), [{"origin_res11": f"{c11_a}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "anchor_res12": f"{c12_a}::BIGINT", "lon": "4.355", "lat": "50.812"}, {"origin_res11": f"{c11_b}::BIGINT", "h3_res9": f"{c9_b}::BIGINT", "h3_res8": f"{c8_b}::BIGINT", "anchor_res12": f"{c12_b}::BIGINT", "lon": "4.362", "lat": "50.816"}] + [{"origin_res11": f"{900001 + i}::BIGINT", "h3_res9": f"{c9_a}::BIGINT", "h3_res8": f"{c8_a}::BIGINT", "anchor_res12": f"{800001 + i}::BIGINT", "lon": "4.355", "lat": "50.812"} for i in range(20)], rout_dir / "ov_origins_res11.parquet")
        t0d_routed = {"entity_id": "'e_routed'", "entity_role": "'POI'", "tuple_slug": "'poi_hospital__hospital'", "target_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9_a}::BIGINT", "target_res8": f"{c8_a}::BIGINT", "x_3812": "3924100.0", "y_3812": "3093100.0", "lon": "4.355", "lat": "50.812"}
        t0d_dead = {"entity_id": "'e_dead'", "entity_role": "'POI'", "tuple_slug": "'poi_cafe__cafe'", "target_res11": f"{c11_b}::BIGINT", "target_res9": f"{c9_b}::BIGINT", "target_res8": f"{c8_b}::BIGINT", "x_3812": "3924260.0", "y_3812": "3093210.0", "lon": "4.362", "lat": "50.816"}
        self.write_contract_parquet("mock_bs_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract(), [t0d_routed, t0d_dead], dirs["prep_targets_0d_point"] / "targets_0d_point_res11.parquet")
        t1d_sec = {"entity_id": "'e_sec'", "entity_role": "'ROAD_NODE'", "tuple_slug": "'highway_secondary_road'", "target_res11": f"{c11_a}::BIGINT", "target_res9": f"{c9_c}::BIGINT", "target_res8": f"{c8_c}::BIGINT", "x_3812": "3928050.0", "y_3812": "3098050.0", "lon": "4.410", "lat": "50.850", "walk_s_m": "'0:0'", "tc_s_m": "'0:0'", "is_colocated_origin_res11": "TRUE"}
        t1d_mw_routed = [{"entity_id": f"'mw_ok_{i}'", "entity_role": "'ROAD_NODE'", "tuple_slug": "'highway_motorway_onramp'", "target_res11": f"{900001 + i}::BIGINT", "target_res9": f"{c9_a}::BIGINT", "target_res8": f"{c8_a}::BIGINT", "x_3812": "3924120.0", "y_3812": "3093120.0", "lon": "4.355", "lat": "50.812", "walk_s_m": "'0:0'", "tc_s_m": "'0:0'", "is_colocated_origin_res11": "TRUE"} for i in range(20)]
        t1d_mw_dead_nc = {"entity_id": "'mw_dead_nc'", "entity_role": "'ROAD_NODE'", "tuple_slug": "'highway_motorway_onramp'", "target_res11": f"{c11_b}::BIGINT", "target_res9": f"{c9_b}::BIGINT", "target_res8": f"{c8_b}::BIGINT", "x_3812": "3924270.0", "y_3812": "3093220.0", "lon": "4.362", "lat": "50.816", "walk_s_m": "'0:0'", "tc_s_m": "'0:0'", "is_colocated_origin_res11": "FALSE"}
        t1d_ant_out = {"entity_id": "'e_ant_out'", "entity_role": "'ROAD_NODE'", "tuple_slug": "'highway_primary_road'", "target_res11": f"{c11_ant}::BIGINT", "target_res9": f"{c9_ant}::BIGINT", "target_res8": f"{c8_ant}::BIGINT", "x_3812": "3930000.0", "y_3812": "3135000.0", "lon": "4.4025", "lat": "51.2194", "walk_s_m": "'0:0'", "tc_s_m": "'0:0'", "is_colocated_origin_res11": "TRUE"}
        self.write_contract_parquet("mock_bs_t1d", v3.get_contract("ov_targets_1d_line_res11"), [t1d_sec, t1d_mw_dead_nc, t1d_ant_out] + t1d_mw_routed, rout_dir / "ov_targets_1d_line_res11.parquet")
        self.write_contract_parquet("mock_bs_edges", ParquetContractValidator.get_tt_edges_res12_contract(), [{"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{c12_a}::BIGINT", "mode": "'pedestrian'", "travel_time_sec": "60::SMALLINT", "network_dist_m": "80"}] + [{"origin_res12": f"{c12_a}::BIGINT", "target_res12": f"{800001 + i}::BIGINT", "mode": "'auto'", "travel_time_sec": "90::SMALLINT", "network_dist_m": "500"} for i in range(20)], dirs["backprop_tt_edges_res12"] / "res12_tt_edges.parquet")
        return t0d_routed, t1d_mw_dead_nc, t1d_mw_routed, t1d_ant_out
