# tests/reg/datalake/test_REG_DL_02_crossborder_halo_envelope.py

import csv
from pathlib import Path
import h3

from core.logic_overture_fetch_raw import OvertureFetchRawLogic
from core.logic_prep_targets_0d_point import PrepTargets0dPointProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_geometry import build_effective_toi_polygon_wkt, compute_halo_bbox, load_perimeter_spec
from tests.base_test import BaseGeoETLTest


class TestRegDl02CrossborderHaloEnvelope(BaseGeoETLTest):
    """[REG-DL-02] Validates TOI + halo_buffer_km double envelope (fetch & Stage 31), dynamic central_hub, and facade_snapping neutralization."""

    def test_REG_DL_02_crossborder_halo_envelope(self) -> None:
        # 1. overture_fetch_raw BBOX resolution: halo expansion (+15 km), exact 0 km, and wider dataset preservation
        cfg_arlon = dict(self.config)
        cfg_arlon["global.active_toi"] = "arlon_luxembourg"
        cfg_arlon["global.halo_buffer_km"] = 15.0
        cfg_arlon["overture_fetch_raw.candidate_dataset"] = "arlon_luxembourg"
        p_arlon = OvertureFetchRawLogic(self.db, config=cfg_arlon)._resolve_fetch_params()
        assert p_arlon["bbox"] == compute_halo_bbox(cfg_arlon["global.toi_arlon_luxembourg"], 15.0)

        cfg_uccle = dict(self.config)
        cfg_uccle["global.active_toi"] = "uccle_churchill"
        cfg_uccle["global.halo_buffer_km"] = 0.0
        cfg_uccle["overture_fetch_raw.candidate_dataset"] = "uccle_churchill"
        p_uccle = OvertureFetchRawLogic(self.db, config=cfg_uccle)._resolve_fetch_params()
        assert p_uccle["bbox"] == [float(v) for v in cfg_uccle["global.toi_uccle_churchill"]]

        cfg_wide = dict(self.config)
        cfg_wide["global.active_toi"] = "arlon_luxembourg"
        cfg_wide["global.halo_buffer_km"] = 15.0
        cfg_wide["overture_fetch_raw.candidate_dataset"] = "belgium"
        p_wide = OvertureFetchRawLogic(self.db, config=cfg_wide)._resolve_fetch_params()
        assert p_wide["bbox"] == [float(v) for v in cfg_wide["global.toi_belgium"]]

        # 2. Double envelope TOI + 10.0 km across country_envelopes & Stage 31
        toi_strict = [5.75, 49.60, 5.90, 49.72]
        lon_in, lat_in = 5.82, 49.66
        lon_halo, lat_halo = 5.97, 49.66
        cfg_halo = dict(self.config)
        cfg_halo["global.toi"] = toi_strict
        cfg_halo["global.halo_buffer_km"] = 10.0
        cfg_halo["global.metric_crs"] = "EPSG:3035"
        cfg_halo["global.default_country_iso2"] = "BE"
        cfg_halo["global.default_region_scope"] = "BE-WAL"
        cfg_halo["global.active_countries"] = ["*", "BE", "LU"]

        validator = ParquetContractValidator(metric_crs="EPSG:3035")
        env_pq = self.given_parquet(
            "in_country_env_halo", validator.get_country_envelopes_contract(),
            [{
                "country_iso2": "'BE'", "division_id": "'div_be'", "area_km2": 30000.0,
                "geometry": "ST_Multi(ST_Transform(ST_GeomFromText('POLYGON((5.50 49.40, 5.50 50.00, 6.20 50.00, 6.20 49.40, 5.50 49.40))'), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')",
            }],
        )
        _, halo_wkt, halo_bbox, is_rect = build_effective_toi_polygon_wkt(
            self.db, f"read_parquet('{env_pq.as_posix()}')", toi_strict, ["BE"], halo_buffer_km=10.0, metric_crs="EPSG:3035"
        )
        assert not is_rect and halo_bbox[2] > lon_halo and "POLYGON" in halo_wkt

        c12_in = h3.str_to_int(h3.latlng_to_cell(lat_in, lon_in, 12))
        c11_in = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 11))
        c12_halo = h3.str_to_int(h3.latlng_to_cell(lat_halo, lon_halo, 12))
        c11_halo = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_halo), 11))
        self.given_table("out_orig_halo", validator.get_contract("ov_origins_res11"), [
            {"origin_res11": c11_in, "anchor_res12": c12_in, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 8)), "h3_res6": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 6)), "lon": lon_in, "lat": lat_in},
        ])
        self.given_table("out_map_halo", validator.get_contract("ov_origin_res12_to_res11_map"), [
            {"h3_res12": c12_in, "origin_res11": c11_in, "anchor_res12": c12_in, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 8)), "h3_res6": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 6))},
        ])
        self.given_table("in_feat_halo", validator.get_contract("ov_super_magnet_features"), [
            {"entity_id": "'poi_in'", "entity_role": "'TRANSIT_STOP'", "tuple_slug": "'stop_sncb__stop_rail'", "primary_cat": "'SNCB'", "secondary_cat": "'stop_rail'", "h3_res12": c12_in, "h3_res11": c11_in, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_in), 9)), "dist_facade_m": 2.0, "name_fr": "'Gare In'", "name_nl": "'Station In'"},
            {"entity_id": "'poi_halo'", "entity_role": "'TRANSIT_STOP'", "tuple_slug": "'stop_sncb__stop_rail'", "primary_cat": "'SNCB'", "secondary_cat": "'stop_rail'", "h3_res12": c12_halo, "h3_res11": c11_halo, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c12_halo), 9)), "dist_facade_m": 2.0, "name_fr": "'Gare Halo'", "name_nl": "'Station Halo'"},
        ])
        PrepTargets0dPointProcessor(self.db, config=cfg_halo).process_targets_0d_point("in_feat_halo", "out_orig_halo", "out_map_halo", "out_t0d_halo")
        t0d_rows = dict(self.db.execute("SELECT entity_id, is_colocated_origin_res11 FROM out_t0d_halo").fetchall())
        assert t0d_rows == {"poi_in": True, "poi_halo": False}

        # 3. Dynamic central_hub_lat/lon resolution via perimeters_toi_cfg.csv SSOT
        for toi_slug, exp_lat, exp_lon in (("arlon_luxembourg", 49.6116, 6.1319), ("brussels", 50.8456, 4.3571)):
            spec = load_perimeter_spec(self.config, toi_slug)
            assert spec is not None and (float(spec["central_hub_lat"]), float(spec["central_hub_lon"])) == (exp_lat, exp_lon)

        csv_lines = [ln for ln in Path("config/csv/facade_snapping_cfg.csv").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        stop_rows = [r for r in csv.DictReader(csv_lines) if r["entity_role"] == "TRANSIT_STOP" and r["country_iso2"] == "*"]
        assert len(stop_rows) == 1 and stop_rows[0]["default_operator_fallback"] == "UNKNOWN"
