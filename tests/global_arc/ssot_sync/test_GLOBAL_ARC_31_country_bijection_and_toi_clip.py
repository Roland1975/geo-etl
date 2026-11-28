# tests/global_arc/ssot_sync/test_GLOBAL_ARC_31_country_bijection_and_toi_clip.py

from pathlib import Path
import shutil
import pytest

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_geometry import build_effective_toi_polygon_wkt, detect_bbox_intersecting_countries
from tests.base_test import BaseGeoETLTest
from tools.toi_country_selector import ToiCountrySelectorTool


class TestGlobalArc31CountryBijectionAndToiClip(BaseGeoETLTest):
    """[GLOBAL-ARC-31] [GLOBAL-DEF-TOI] Validates n->k country Q&R arbitration, k<->k bijection and BBOX ∩ Country clipping."""

    def test_GLOBAL_ARC_31_country_bijection_and_toi_clip(self) -> None:
        # 1) Build synthetic 4-country Overture divisions_division_area Parquet around arlon_luxembourg [5.75, 49.55, 6.22, 49.75]
        area_contract = {
            "id": "VARCHAR", "theme": "VARCHAR", "type": "VARCHAR", "version": "INTEGER",
            "geometry": "GEOMETRY",
            "misc": "STRUCT(division_id VARCHAR, subtype VARCHAR, admin_level INTEGER, country VARCHAR, region VARCHAR, name VARCHAR, name_fr VARCHAR, name_nl VARCHAR)",
        }
        area_rows = [
            {
                "id": "'div_be'", "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "geometry": "ST_GeomFromText('POLYGON((4.00 49.65, 4.00 51.20, 5.95 51.20, 5.95 49.65, 4.00 49.65))')",
                "misc": "{'division_id': 'div_be', 'subtype': 'country', 'admin_level': 2, 'country': 'BE', 'region': NULL, 'name': 'Belgium', 'name_fr': 'Belgique', 'name_nl': 'Belgie'}",
            },
            {
                "id": "'div_lu'", "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "geometry": "ST_GeomFromText('POLYGON((5.95 49.65, 5.95 49.85, 6.20 49.85, 6.20 49.65, 5.95 49.65))')",
                "misc": "{'division_id': 'div_lu', 'subtype': 'country', 'admin_level': 2, 'country': 'LU', 'region': NULL, 'name': 'Luxembourg', 'name_fr': 'Luxembourg', 'name_nl': 'Luxemburg'}",
            },
            {
                "id": "'div_fr'", "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "geometry": "ST_GeomFromText('POLYGON((5.70 49.50, 5.70 49.65, 6.20 49.65, 6.20 49.50, 5.70 49.50))')",
                "misc": "{'division_id': 'div_fr', 'subtype': 'country', 'admin_level': 2, 'country': 'FR', 'region': NULL, 'name': 'France', 'name_fr': 'France', 'name_nl': 'Frankrijk'}",
            },
            {
                "id": "'div_de'", "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "geometry": "ST_GeomFromText('POLYGON((6.20 49.50, 6.20 49.85, 6.40 49.85, 6.40 49.50, 6.20 49.50))')",
                "misc": "{'division_id': 'div_de', 'subtype': 'country', 'admin_level': 2, 'country': 'DE', 'region': NULL, 'name': 'Germany', 'name_fr': 'Allemagne', 'name_nl': 'Duitsland'}",
            },
        ]
        area_pq = self.given_parquet("mock_4c_areas", area_contract, area_rows, (self.tmp_path / "areas_4c.parquet").as_posix())
        arlon_bbox = [5.75, 49.55, 6.22, 49.75]

        detected = detect_bbox_intersecting_countries(self.db, f"read_parquet('{area_pq.as_posix()}')", arlon_bbox)
        assert len(detected) == 4 and {d["country_iso2"] for d in detected} == {"BE", "LU", "FR", "DE"}
        assert abs(sum(float(d["share_pct"]) for d in detected) - 100.0) < 0.05

        # 2) ToiCountrySelectorTool: --check-footprint OK/FAIL & k=1 (BE) vs k=2 (BE,LU) arbitration + bijection failure
        sim_root = self.tmp_path / "sim_repo"
        shutil.copytree(Path("config/csv"), sim_root / "config/csv")
        sim_cfg = dict(self.config, **{"global.perimeters_toi_cfg_csv": (sim_root / "config/csv/perimeters_toi_cfg.csv").as_posix()})
        tool = ToiCountrySelectorTool(root_dir=sim_root, config=sim_cfg)
        assert tool.check_footprint() == 0 and tool.check_footprint(toi_slug="arlon_luxembourg") == 0

        res_k1 = tool.select_countries("arlon_luxembourg", countries_arg="BE", area_parquet_override=area_pq)
        assert res_k1["osm_bundle_id"] == "be_national" and res_k1["gtfs_profile_id"] == "weekday_peak_0800"
        assert set(res_k1["operators"]) == {"STIB", "TEC", "De Lijn", "SNCB"}

        res_k2 = tool.select_countries("arlon_luxembourg", countries_arg="BE,LU", area_parquet_override=area_pq)
        assert res_k2["osm_bundle_id"] == "be_lu_crossborder" and res_k2["gtfs_profile_id"] == "be_crossborder_peak_0800"
        assert set(res_k2["operators"]) == {"STIB", "TEC", "De Lijn", "SNCB", "Mobiliteit_LU"}

        with pytest.raises(ValueError, match=r"\[GLOBAL-DEF-TOI\]"):
            tool.select_countries("arlon_luxembourg", countries_arg="BE,NL", area_parquet_override=area_pq)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-30\]"):
            tool.select_countries("arlon_luxembourg", countries_arg="LU,FR", area_parquet_override=area_pq)

        # Break GTFS bijection for LU -> check_footprint returns 1
        gtfs_p = sim_root / "config/csv/gtfs_sources_cfg.csv"
        gtfs_p.write_text(gtfs_p.read_text(encoding="utf-8").replace("Mobiliteit_LU,LU,Mobiliteit_LU,MOBILITEIT_LU_,true", "Mobiliteit_LU,LU,Mobiliteit_LU,MOBILITEIT_LU_,false"), encoding="utf-8")
        assert tool.check_footprint() == 1

        # 3) Effective TOI polygon clipping: exact rectangle preserved on Brussels (fully covered by BE, halo=0)
        bru_bbox = [4.22, 50.70, 4.52, 50.93]
        _, _, bru_out_bbox, bru_is_rect = build_effective_toi_polygon_wkt(
            self.db, f"read_parquet('{area_pq.as_posix()}')", bru_bbox, ["*", "BE"], halo_buffer_km=0.0, metric_crs="EPSG:3035"
        )
        assert bru_is_rect is True and bru_out_bbox == bru_bbox
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
            build_effective_toi_polygon_wkt(self.db, f"read_parquet('{area_pq.as_posix()}')", bru_bbox, ["*", "BE"], halo_buffer_km=0.0, metric_crs="EPSG:3812")

        # Cross-border arlon_luxembourg clipped to BE+LU excludes FR & DE corners in Stage 10 & Stage 15
        _, halo_wkt, halo_bbox, is_rect = build_effective_toi_polygon_wkt(
            self.db, f"read_parquet('{area_pq.as_posix()}')", arlon_bbox, ["*", "BE", "LU"], halo_buffer_km=0.0, metric_crs="EPSG:3035"
        )
        assert is_rect is False

        poi_contract = {"id": "VARCHAR", "theme": "VARCHAR", "type": "VARCHAR", "version": "INTEGER", "has_name": "BOOLEAN", "geometry": "GEOMETRY", "misc": "STRUCT(name VARCHAR)"}
        self.given_table(
            "mock_pois_4c",
            poi_contract,
            [
                {"id": "'p_be'", "theme": "'places'", "type": "'place'", "version": "1", "has_name": "TRUE", "geometry": "ST_GeomFromText('POINT(5.82 49.70)')", "misc": "{'name': 'Arlon'}"},
                {"id": "'p_lu'", "theme": "'places'", "type": "'place'", "version": "1", "has_name": "TRUE", "geometry": "ST_GeomFromText('POINT(6.10 49.70)')", "misc": "{'name': 'Lux'}"},
                {"id": "'p_fr'", "theme": "'places'", "type": "'place'", "version": "1", "has_name": "TRUE", "geometry": "ST_GeomFromText('POINT(5.85 49.58)')", "misc": "{'name': 'Longwy'}"},
                {"id": "'p_de'", "theme": "'places'", "type": "'place'", "version": "1", "has_name": "TRUE", "geometry": "ST_GeomFromText('POINT(6.21 49.70)')", "misc": "{'name': 'Trier'}"},
            ],
        )
        cfg_cb = dict(self.config, **{"global.metric_crs": "EPSG:3035", "global.halo_buffer_km": 0.0, "global.active_countries": ["*", "BE", "LU"], "global.default_country_iso2": "BE", "global.default_region_scope": "BE-WAL"})
        idx_proc = SpatialIndexingProcessor(
            self.db, toi_bbox=arlon_bbox, h3_resolutions=[9, 10], config=cfg_cb,
            clip_poly_wkt=halo_wkt, clip_poly_bbox=halo_bbox, clip_poly_is_rect=is_rect,
        )
        idx_proc.process_feature("mock_pois_4c", "out_pois_clipped", "places", "place")
        kept_pois = {str(r[0]) for r in self.db.execute("SELECT id FROM out_pois_clipped").fetchall()}
        assert kept_pois == {"p_be", "p_lu"}

        # Direct O(1) country_envelopes.parquet (EPSG:3035) detection & clipping parity
        env_pq = self.given_parquet(
            "mock_4c_env", ParquetContractValidator.get_country_envelopes_contract(),
            [
                {"country_iso2": "'BE'", "division_id": "'div_be'", "area_km2": 30000.0, "geometry": "ST_Multi(ST_Transform(ST_GeomFromText('POLYGON((4.00 49.65, 4.00 51.20, 5.95 51.20, 5.95 49.65, 4.00 49.65))'), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')"},
                {"country_iso2": "'LU'", "division_id": "'div_lu'", "area_km2": 2500.0, "geometry": "ST_Multi(ST_Transform(ST_GeomFromText('POLYGON((5.95 49.65, 5.95 49.85, 6.20 49.85, 6.20 49.65, 5.95 49.65))'), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')"},
            ],
            (self.tmp_path / "country_envelopes.parquet").as_posix(),
        )
        env_hits = detect_bbox_intersecting_countries(self.db, f"read_parquet('{env_pq.as_posix()}')", arlon_bbox)
        assert {d["country_iso2"] for d in env_hits} == {"BE", "LU"}
        _, _, env_bru_bbox, env_bru_rect = build_effective_toi_polygon_wkt(
            self.db, f"read_parquet('{env_pq.as_posix()}')", bru_bbox, ["BE"], halo_buffer_km=0.0, metric_crs="EPSG:3035"
        )
        assert env_bru_rect is True and env_bru_bbox == bru_bbox
