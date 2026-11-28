# tests/reg/ingest_and_divisions/test_REG_DL_01_overture_stage30_divisions.py

import json
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_stage_run_dir
from executors.exec_overture_build_division_store import run as run_ov_div_store
from tests.base_test import BaseGeoETLTest


class TestRegDl01OvertureStage30Divisions(BaseGeoETLTest):
    """[REG-DL-01], [REG-DL-02], [REG-DL-03], [GLOBAL-ARC-45] & [GLOBAL-ARC-50] OVERTURE Stage 30 division store, 5-code language_zone & country_envelopes."""

    def test_REG_DL_01_overture_stage30_divisions_and_envelopes(self) -> None:
        release, dataset = "2026-10-21.0", "crossborder_mock"
        base_dir = self.tmp_path / "data" / "in" / "overture"
        target_dir = base_dir / release / dataset
        target_dir.mkdir(parents=True, exist_ok=True)
        run_dir = self.tmp_path / "data" / "runs" / "OVERTURE_STAGE30_TEST"
        run_dir.mkdir(parents=True, exist_ok=True)

        cfg = dict(self.config)
        cfg["global.overture_base_dir"] = base_dir.as_posix()
        cfg["global.overture_swap_lock_path"] = (base_dir / ".overture_swap.lock").as_posix()
        cfg[f"global.toi_{dataset}"] = [4.30, 50.75, 4.45, 50.90]
        cfg["overture_fetch_raw.candidate_release"] = release
        cfg["overture_fetch_raw.candidate_dataset"] = dataset
        cfg["overture_build_division_store.division_levels_cfg_csv"] = "config/csv/division_levels_cfg.csv"
        cfg["overture_build_division_store.point_fallback_buffer_m"] = 25.0
        cfg["overture_build_division_store.export_ascii_reports"] = True
        cfg["overture_build_division_store.persistent_fallback_dir"] = (target_dir / "derived" / "divisions").as_posix()
        cfg["global.export_parquet"] = True

        pg_in = "ST_GeomFromText('POLYGON((4.34 50.80, 4.38 50.80, 4.38 50.84, 4.34 50.84, 4.34 50.80))')::GEOMETRY('OGC:CRS84')"
        pg_us = "ST_GeomFromText('POLYGON((-74.0 40.7, -73.9 40.7, -73.9 40.8, -74.0 40.8, -74.0 40.7))')::GEOMETRY('OGC:CRS84')"
        pt_in = "ST_GeomFromText('POINT(4.36 50.82)')::GEOMETRY('OGC:CRS84')"

        raw_div_contract = {
            "id": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')", "country": "VARCHAR", "region": "VARCHAR",
            "subtype": "VARCHAR", "admin_level": "INTEGER", "class": "VARCHAR",
            "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))",
            "local_type": "MAP(VARCHAR, VARCHAR)",
            "hierarchies": "STRUCT(division_id VARCHAR, subtype VARCHAR, name VARCHAR)[][]",
            "parent_division_id": "VARCHAR",
        }
        raw_area_contract = {
            "id": "VARCHAR", "division_id": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')", "country": "VARCHAR",
            "region": "VARCHAR", "subtype": "VARCHAR", "admin_level": "INTEGER", "class": "VARCHAR",
            "is_land": "BOOLEAN", "is_territorial": "BOOLEAN",
            "names": "STRUCT(primary VARCHAR, common MAP(VARCHAR, VARCHAR))",
        }

        h_bru = "[[{'division_id': 'c_be', 'subtype': 'country', 'name': 'Belgium'}, {'division_id': 'r_bru', 'subtype': 'region', 'name': 'Brussels'}, {'division_id': 'loc_ixelles', 'subtype': 'locality', 'name': 'Ixelles - Elsene'}]]"
        h_eupen = "[[{'division_id': 'c_be', 'subtype': 'country', 'name': 'Belgium'}, {'division_id': 'r_wal', 'subtype': 'region', 'name': 'Wallonie'}, {'division_id': 'loc_eupen', 'subtype': 'locality', 'name': 'Eupen'}, {'division_id': 'nb_kettenis', 'subtype': 'neighborhood', 'name': 'Kettenis'}]]"
        h_kelmis = "[[{'division_id': 'c_be', 'subtype': 'country', 'name': 'Belgium'}, {'division_id': 'r_wal', 'subtype': 'region', 'name': 'Wallonie'}, {'division_id': 'loc_kelmis', 'subtype': 'locality', 'name': 'Kelmis - La Calamine'}]]"
        h_fr = "[[{'division_id': 'c_fr', 'subtype': 'country', 'name': 'France'}, {'division_id': 'loc_fr_dash', 'subtype': 'locality', 'name': 'Saint-Nicolas - La Croix'}]]"
        h_lu_p = "[[{'division_id': 'c_lu', 'subtype': 'country', 'name': 'Luxembourg'}, {'division_id': 'r_capellen', 'subtype': 'region', 'name': 'Capellen'}, {'division_id': 'cnt_steinfort', 'subtype': 'county', 'name': 'Steinfort'}, {'division_id': 'loc_klein_poly', 'subtype': 'locality', 'name': 'Kleinbettingen'}]]"
        h_lu_pt = "[[{'division_id': 'c_lu', 'subtype': 'country', 'name': 'Luxembourg'}, {'division_id': 'r_capellen', 'subtype': 'region', 'name': 'Capellen'}, {'division_id': 'cnt_steinfort', 'subtype': 'county', 'name': 'Steinfort'}, {'division_id': 'loc_klein_pt', 'subtype': 'locality', 'name': 'Hagen'}]]"
        h_nl = "[[{'division_id': 'c_nl', 'subtype': 'country', 'name': 'Nederland'}, {'division_id': 'loc_maastricht', 'subtype': 'locality', 'name': 'Maastricht'}]]"
        h_de = "[[{'division_id': 'c_de', 'subtype': 'country', 'name': 'Deutschland'}, {'division_id': 'loc_aachen', 'subtype': 'locality', 'name': 'Aachen'}]]"

        def_nm = lambda p, c_map="NULL": f"{{'primary': '{p}', 'common': {c_map}}}"
        _nm = def_nm

        div_rows = [
            {"id": "'loc_ixelles'", "geometry": pt_in, "country": "'BE'", "region": "'BE-BRU'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "names": _nm("Ixelles - Elsene"), "local_type": "MAP {'fr': 'commune'}", "hierarchies": h_bru, "parent_division_id": "'r_bru'"},
            {"id": "'loc_eupen'", "geometry": pt_in, "country": "'BE'", "region": "'BE-WAL'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "names": _nm("Eupen", "MAP {'de': 'Eupen', 'fr': 'Eupen'}"), "local_type": "MAP {'de': 'Gemeinde'}", "hierarchies": h_eupen, "parent_division_id": "'r_wal'"},
            {"id": "'nb_kettenis'", "geometry": pt_in, "country": "'BE'", "region": "'BE-WAL'", "subtype": "'neighborhood'", "admin_level": "10", "class": "'land'", "names": _nm("Kettenis"), "local_type": "MAP {'de': 'Ortsteil'}", "hierarchies": h_eupen, "parent_division_id": "'loc_eupen'"},
            {"id": "'loc_kelmis'", "geometry": pt_in, "country": "'BE'", "region": "'BE-WAL'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "names": _nm("Kelmis - La Calamine", "MAP {'de': 'Kelmis', 'fr': 'La Calamine'}"), "local_type": "MAP {'de': 'Gemeinde'}", "hierarchies": h_kelmis, "parent_division_id": "'r_wal'"},
            {"id": "'loc_fr_dash'", "geometry": pt_in, "country": "'FR'", "region": "'FR-HDF'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "names": _nm("Saint-Nicolas - La Croix"), "local_type": "MAP {'fr': 'commune'}", "hierarchies": h_fr, "parent_division_id": "'c_fr'"},
            {"id": "'cnt_steinfort'", "geometry": pt_in, "country": "'LU'", "region": "NULL", "subtype": "'county'", "admin_level": "8", "class": "'land'", "names": _nm("Steinfort", "MAP {'fr': 'Steinfort', 'de': 'Steinfort', 'lb': 'Stengefort'}"), "local_type": "MAP {'en': 'commune'}", "hierarchies": h_lu_p, "parent_division_id": "'r_capellen'"},
            {"id": "'loc_klein_poly'", "geometry": pt_in, "country": "'LU'", "region": "NULL", "subtype": "'locality'", "admin_level": "9", "class": "'land'", "names": _nm("Kleinbettingen", "MAP {'lb': 'Klengbetten'}"), "local_type": "MAP {'en': 'village'}", "hierarchies": h_lu_p, "parent_division_id": "'cnt_steinfort'"},
            {"id": "'loc_klein_pt'", "geometry": pt_in, "country": "'LU'", "region": "NULL", "subtype": "'locality'", "admin_level": "9", "class": "'land'", "names": _nm("Hagen"), "local_type": "MAP {'en': 'village'}", "hierarchies": h_lu_pt, "parent_division_id": "'cnt_steinfort'"},
            {"id": "'loc_maastricht'", "geometry": pt_in, "country": "'NL'", "region": "'NL-LI'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "names": _nm("Maastricht"), "local_type": "MAP {'nl': 'gemeente'}", "hierarchies": h_nl, "parent_division_id": "'c_nl'"},
            {"id": "'loc_aachen'", "geometry": pt_in, "country": "'DE'", "region": "'DE-NW'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "names": _nm("Aachen", "MAP {'de': 'Aachen', 'fr': 'Aix-la-Chapelle'}"), "local_type": "MAP {'de': 'Stadt'}", "hierarchies": h_de, "parent_division_id": "'c_de'"},
        ]
        area_rows = [
            {"id": "'a_be'", "division_id": "'c_be'", "geometry": pg_in, "country": "'BE'", "region": "NULL", "subtype": "'country'", "admin_level": "2", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Belgium")},
            {"id": "'a_be_mar'", "division_id": "'c_be_mar'", "geometry": pg_in, "country": "'BE'", "region": "NULL", "subtype": "'country'", "admin_level": "2", "class": "'maritime'", "is_land": "FALSE", "is_territorial": "TRUE", "names": _nm("Belgium Maritime")},
            {"id": "'a_us'", "division_id": "'c_us'", "geometry": pg_us, "country": "'US'", "region": "NULL", "subtype": "'country'", "admin_level": "2", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("United States")},
            {"id": "'a_fr'", "division_id": "'c_fr'", "geometry": pg_in, "country": "'FR'", "region": "NULL", "subtype": "'country'", "admin_level": "2", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("France")},
            {"id": "'a_lu'", "division_id": "'c_lu'", "geometry": pg_in, "country": "'LU'", "region": "NULL", "subtype": "'country'", "admin_level": "2", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Luxembourg")},
            {"id": "'a_nl'", "division_id": "'c_nl'", "geometry": pg_in, "country": "'NL'", "region": "NULL", "subtype": "'country'", "admin_level": "2", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Nederland")},
            {"id": "'a_de'", "division_id": "'c_de'", "geometry": pg_in, "country": "'DE'", "region": "NULL", "subtype": "'country'", "admin_level": "2", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Deutschland")},
            {"id": "'a_ixelles'", "division_id": "'loc_ixelles'", "geometry": pg_in, "country": "'BE'", "region": "'BE-BRU'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Ixelles - Elsene")},
            {"id": "'a_eupen'", "division_id": "'loc_eupen'", "geometry": pg_in, "country": "'BE'", "region": "'BE-WAL'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Eupen", "MAP {'de': 'Eupen'}")},
            {"id": "'a_kelmis'", "division_id": "'loc_kelmis'", "geometry": pg_in, "country": "'BE'", "region": "'BE-WAL'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Kelmis - La Calamine", "MAP {'de': 'Kelmis', 'fr': 'La Calamine'}")},
            {"id": "'a_fr_dash'", "division_id": "'loc_fr_dash'", "geometry": pg_in, "country": "'FR'", "region": "'FR-HDF'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Saint-Nicolas - La Croix")},
            {"id": "'a_steinfort'", "division_id": "'cnt_steinfort'", "geometry": pg_in, "country": "'LU'", "region": "NULL", "subtype": "'county'", "admin_level": "8", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Steinfort", "MAP {'lb': 'Stengefort'}")},
            {"id": "'a_klein_poly'", "division_id": "'loc_klein_poly'", "geometry": pg_in, "country": "'LU'", "region": "NULL", "subtype": "'locality'", "admin_level": "9", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Kleinbettingen", "MAP {'lb': 'Klengbetten'}")},
            {"id": "'a_maastricht'", "division_id": "'loc_maastricht'", "geometry": pg_in, "country": "'NL'", "region": "'NL-LI'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Maastricht")},
            {"id": "'a_aachen'", "division_id": "'loc_aachen'", "geometry": pg_in, "country": "'DE'", "region": "'DE-NW'", "subtype": "'locality'", "admin_level": "8", "class": "'land'", "is_land": "TRUE", "is_territorial": "TRUE", "names": _nm("Aachen")},
        ]

        self.given_parquet("mock_ov_raw_div", raw_div_contract, div_rows, filename=f"data/in/overture/{release}/{dataset}/raw_divisions_division_{dataset}.parquet")
        self.given_parquet("mock_ov_raw_area", raw_area_contract, area_rows, filename=f"data/in/overture/{release}/{dataset}/raw_divisions_division_area_{dataset}.parquet")

        run_ov_div_store(cfg, run_dir, "overture_build_division_store", {})

        derived_dir = target_dir / "derived" / "divisions"
        l4_pq = derived_dir / "division_L4_locality.parquet"
        l5_pq = derived_dir / "division_L5_neighborhood.parquet"
        bridge_pq = derived_dir / "division_h3_res9_bridge.parquet"
        env_pq = derived_dir / "country_envelopes.parquet"
        manifest_pq = derived_dir / "divisions_manifest.json"
        for p in (l4_pq, l5_pq, bridge_pq, env_pq, manifest_pq):
            assert p.is_file(), f"Missing Stage 30 output: {p}"

        l4 = {r[0]: r[1:] for r in self.db.execute(f"SELECT division_id, subtype, country, region, language_zone, name, name_fr, name_nl, name_de, name_lb, name_local, local_type FROM read_parquet('{l4_pq.as_posix()}')").fetchall()}
        assert l4["loc_ixelles"][3:7] == ("FR_NL", "Ixelles - Elsene", "Ixelles", "Elsene")
        assert l4["loc_eupen"][3] == "DE" and l4["loc_eupen"][10] == "Gemeinde"
        assert l4["loc_kelmis"][3] == "DE" and l4["loc_kelmis"][7] == "Kelmis"
        assert l4["loc_fr_dash"][3:6] == ("FR", "Saint-Nicolas - La Croix", "Saint-Nicolas - La Croix")
        assert l4["cnt_steinfort"][0] == "county" and l4["cnt_steinfort"][3] == "FR_DE_LB" and l4["cnt_steinfort"][8] == "Stengefort" and l4["cnt_steinfort"][9] == "Stengefort"
        assert l4["loc_maastricht"][3] == "NL" and l4["loc_aachen"][3] == "DE"

        l5 = {r[0]: r[1:] for r in self.db.execute(f"SELECT division_id, subtype, country, language_zone, name_local FROM read_parquet('{l5_pq.as_posix()}')").fetchall()}
        assert l5["nb_kettenis"] == ("neighborhood", "BE", "DE", "Kettenis")
        assert l5["loc_klein_poly"] == ("locality", "LU", "FR_DE_LB", "Klengbetten")
        assert l5["loc_klein_pt"] == ("locality", "LU", "FR_DE_LB", "Hagen")

        env_countries = [r[0] for r in self.db.execute(f"SELECT country_iso2 FROM read_parquet('{env_pq.as_posix()}')").fetchall()]
        assert env_countries == ["BE", "DE", "FR", "LU", "NL"] and "US" not in env_countries

        bridge_cols = {r[0]: r[1] for r in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{bridge_pq.as_posix()}')").fetchall()}
        assert len(bridge_cols) == 15 and not any(t in v.upper() for v in bridge_cols.values() for t in ("LIST", "STRUCT", "MAP", "["))

        manifest = json.loads(manifest_pq.read_text(encoding="utf-8"))
        assert manifest["manifest_schema"] == "overture_divisions_v1" and len(manifest["artifacts"]) == 7

        stage_out = get_stage_run_dir(cfg, run_dir, "overture_build_division_store")
        rep_txt = (stage_out / "reports" / "01_report_overture_division_store.txt").read_text(encoding="utf-8")
        assert "PROBE_L4_LU_COUNTIES" in rep_txt and "PROBE_OSTBELGIEN_DE" in rep_txt and "PROBE_NO_FR_DASH_SPLIT" in rep_txt

        # Negative Z-Order test on country_envelopes [GLOBAL-ARC-50]
        bad_env = self.given_parquet(
            "mock_bad_env",
            ParquetContractValidator.get_country_envelopes_contract(metric_crs="EPSG:3035"),
            [
                {"country_iso2": "'NL'", "division_id": "'c_nl'", "area_km2": "10.0", "geometry": "ST_Multi(ST_Transform(ST_GeomFromText('POLYGON((4.34 50.80, 4.38 50.80, 4.38 50.84, 4.34 50.84, 4.34 50.80))'), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')"},
                {"country_iso2": "'BE'", "division_id": "'c_be'", "area_km2": "10.0", "geometry": "ST_Multi(ST_Transform(ST_GeomFromText('POLYGON((4.34 50.80, 4.38 50.80, 4.38 50.84, 4.34 50.84, 4.34 50.80))'), 'OGC:CRS84', 'EPSG:3035', true))::GEOMETRY('EPSG:3035')"},
            ],
            filename="bad_country_envelopes.parquet",
        )
        with pytest.raises(ValueError, match="GLOBAL-ARC-50"):
            ParquetContractValidator.validate_file(
                self.db, bad_env, ParquetContractValidator.get_country_envelopes_contract(metric_crs="EPSG:3035"), require_misc=False, metric_crs="EPSG:3035"
            )
