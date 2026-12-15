# tests/reg/exports/test_REG_EXP_02_rollups_and_gis_formats.py

import csv
import gzip
import json
from pathlib import Path
from typing import Any, Dict, List
import geopandas as gpd
import h3
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.logic_exp_build_rollups_and_gis import ExpBuildRollupsAndGisProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.config.exports_catalog_loader import load_commercial_territories_cfg
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from executors.exec_exp_build_rollups_and_gis import ExpBuildRollupsAndGisExecutor
from tests.base_test import BaseGeoETLTest

_BANNED_CRS_STR = "EPSG" + ":4326"


class TestRegExp02RollupsAndGisFormats(BaseGeoETLTest):
    """[REG-EXP-02] [GLOBAL-ARC-10] [GLOBAL-ARC-36] [GLOBAL-ARC-38] [GLOBAL-ARC-43] [GLOBAL-ARC-50] H3 res9/res8 BI rollups, QA exclusion, border coverage & 4-format GIS parity."""

    def test_REG_EXP_02_rollups_and_gis_formats(self) -> None:
        v3 = ParquetContractValidator()
        # 3 well-separated H3 res8/res9 hexagons: border (BE+LU), mixed QA (OK+ENCLAVE+ORPHAN+MISSING), 100% orphan
        r9_border = h3.str_to_int(h3.latlng_to_cell(49.683, 5.880, 9))
        r9_mixed = h3.str_to_int(h3.latlng_to_cell(50.815, 4.355, 9))
        r9_orphan = h3.str_to_int(h3.latlng_to_cell(51.220, 4.410, 9))
        r8_border = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(r9_border), 8))
        r8_mixed = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(r9_mixed), 8))
        r8_orphan = h3.str_to_int(h3.cell_to_parent(h3.int_to_str(r9_orphan), 8))
        assert len({r8_border, r8_mixed, r8_orphan}) == 3

        b_kids = sorted(h3.str_to_int(c) for c in h3.cell_to_children(h3.int_to_str(r9_border), 12))[:2]
        m_kids = sorted(h3.str_to_int(c) for c in h3.cell_to_children(h3.int_to_str(r9_mixed), 12))[:4]
        o_kids = sorted(h3.str_to_int(c) for c in h3.cell_to_children(h3.int_to_str(r9_orphan), 12))[:2]

        # Canonical synthetic cell definitions: (h3_res12, h3_res9, h3_res8, country, qa, xb_loc, xb_rail, bld, addr, bosa, poi, stops, conf, cov2d, far3d, calm, canopy, aff, n3_grav, rw_s, rt_s, n3t_s, n3a_s, park_m)
        all_cells = sorted([
            (b_kids[0], r9_border, r8_border, "BE", "OK", True, False, 10, 12, 8, 4, 2, 0.80, 0.40, 1.20, 0.60, 0.30, 3.0, 40.0, 300, 600, 1200, 900, 150),
            (b_kids[1], r9_border, r8_border, "LU", "OK", True, False, 20, 24, 16, 6, 4, 1.00, 0.60, 1.80, 0.80, 0.50, 5.0, 60.0, 500, 800, 1400, 1100, 250),
            (m_kids[0], r9_mixed, r8_mixed, "BE", "OK", False, True, 5, 10, 6, 4, 2, 0.80, 0.50, 2.00, 0.70, 0.20, 4.0, 80.0, 200, 400, 900, 600, 100),
            (m_kids[1], r9_mixed, r8_mixed, "BE", "ENCLAVE_BARRIER", False, False, 3, 4, 2, 2, 0, 0.60, 0.30, 1.00, 0.50, 0.40, 2.0, 40.0, 400, 600, 1100, 800, 300),
            (m_kids[2], r9_mixed, r8_mixed, "BE", "QA_ROUTING_ORPHAN_PED", True, False, 999, 999, 999, 999, 999, 0.01, 0.99, 9.99, 0.01, 0.99, 99.0, 999.0, 9999, 9999, 9999, 9999, 9999),
            (m_kids[3], r9_mixed, r8_mixed, "UNKNOWN", "QA_MISSING_ADMIN", False, True, 888, 888, 888, 888, 888, 0.02, 0.99, 8.88, 0.02, 0.99, 88.0, 888.0, 8888, 8888, 8888, 8888, 8888),
            (o_kids[0], r9_orphan, r8_orphan, "BE", "QA_ROUTING_ORPHAN_DUAL", False, False, 777, 777, 777, 777, 777, 0.05, 0.50, 1.00, 0.50, 0.50, 1.0, 10.0, 7777, 7777, 7777, 7777, 7777),
            (o_kids[1], r9_orphan, r8_orphan, "BE", "QA_ROUTING_ORPHAN_DUAL", False, False, 777, 777, 777, 777, 777, 0.05, 0.50, 1.00, 0.50, 0.50, 1.0, 10.0, 7777, 7777, 7777, 7777, 7777),
        ], key=lambda t: t[0])

        territories = load_commercial_territories_cfg(Path("."))
        rel_dir = self.tmp_path / "release_v1.0"
        canonical_root = rel_dir / "data" / "canonical"
        pack_contracts = {
            pid: v3.get_contract(pid)
            for pid in ("pack_spine_res12", "pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_mob")
        }

        for slug in territories:
            if slug == "benelux_fr_de_corridor":
                subset = all_cells
            elif slug == "be_national":
                subset = [c for c in all_cells if c[3] == "BE" and c[4] != "QA_MISSING_ADMIN"]
            elif slug == "lu_national":
                subset = [c for c in all_cells if c[3] == "LU" and c[4] != "QA_MISSING_ADMIN"]
            else:
                subset = []
            pack_rows: Dict[str, List[Dict[str, Any]]] = {
                "pack_spine_res12": [
                    {"h3_res12": c[0], "h3_res12_hex": f"'{c[0]:x}'", "h3_res9": c[1], "h3_res8": c[2], "lat": 50.5, "lon": 5.0, "country_iso2": f"'{c[3]}'", "municipality_name": "'Uccle'", "street_name": "'Rue Rollup'", "is_xborder_local": c[5], "is_xborder_rail_hub": c[6], "data_confidence_score": c[12], "qa_status_code": f"'{c[4]}'"}
                    for c in subset
                ],
                "pack_local_res12": [
                    {"h3_res12": c[0], "country_iso2": f"'{c[3]}'", "municipality_name": "'Uccle'", "street_name": "'Rue Rollup'", "n_buildings": c[7], "n_addresses": c[8], "n_bosa_units": c[9], "built_coverage_2d": c[13], "floor_area_ratio_3d": c[14], "calm_street_ratio": c[15], "true_canopy_ratio": c[16], "dist_park_perim_m": c[23]}
                    for c in subset
                ],
                "pack_magnets_res12_pro": [{"h3_res12": c[0], "country_iso2": f"'{c[3]}'", "municipality_name": "'Uccle'", "street_name": "'Rue Rollup'", "local_poi_cnt": c[10], "brand_affluence_score": c[17]} for c in subset],
                "pack_poles_hierarchy_res12": [{"h3_res12": c[0], "country_iso2": f"'{c[3]}'", "municipality_name": "'Uccle'", "street_name": "'Rue Rollup'", "gravity_n3_urban_core_score": c[18], "tt1_n3_urban_core_transit_s": c[21], "tt1_n3_urban_core_auto_s": c[22]} for c in subset],
                "pack_gtfs_tt_res12_mob": [{"h3_res12": c[0], "country_iso2": f"'{c[3]}'", "municipality_name": "'Uccle'", "street_name": "'Rue Rollup'", "local_transit_stop_cnt": c[11], "tt1_rail_station_walk_s": c[19], "tt1_rail_station_transit_s": c[20]} for c in subset],
            }
            for pid, rows in pack_rows.items():
                dst_dir = canonical_root / pid / f"territory={slug}"
                dst_dir.mkdir(parents=True, exist_ok=True)
                pq_src = self.given_parquet(f"t_{slug}_{pid}", pack_contracts[pid], rows, filename=f"src_{slug}_{pid}.parquet")
                (dst_dir / "part-00000.parquet").write_bytes(pq_src.read_bytes())

        for pid in ("pack_local_res12", "pack_magnets_res12_pro", "pack_poles_hierarchy_res12", "pack_gtfs_tt_res12_mob"):
            assert pq.read_schema(canonical_root / pid / "territory=benelux_fr_de_corridor/part-00000.parquet").names[:4] == ["h3_res12", "country_iso2", "municipality_name", "street_name"]

        # 1) Execute Stage 20 processor across all 10 territories (including empty-state territories)
        cfg_s20 = dict(self.config, **{
            "exp_build_canonical_packs.catalog_version": "v1.0",
            "exp_build_rollups_and_gis.partial_border_coverage_threshold": 0.85,
            "exp_build_rollups_and_gis.export_ascii_reports": True,
            "global.export_parquet": True,
        })
        rep_out = self.tmp_path / "stage20_out"
        proc = ExpBuildRollupsAndGisProcessor(self.db, config=cfg_s20)
        res = proc.process_rollups_and_gis(canonical_root, rel_dir, reports_out_dir=rep_out, root_dir=Path("."))

        assert res["rollup_stats"]["bundles_verified"] == 20 and res["rollup_stats"]["files_exported"] == 80
        assert (rep_out / "reports/audit_exp_rollups_and_gis.parquet").is_file()
        assert (rep_out / "reports/01_report_exp_rollups_and_gis.txt").is_file()

        # 2) Verify QA filtering, 0-collision rollup schemas (30c scalar / 31c geo), border hex detection & partial coverage
        r9_pq = rel_dir / "data/rollups/parquet/rollup_res9/territory=benelux_fr_de_corridor/rollup_res9.parquet"
        r8_pq = rel_dir / "data/rollups/parquet/rollup_res8/territory=benelux_fr_de_corridor/rollup_res8.parquet"
        assert len(pq.read_schema(r9_pq).names) == 30 and len(pq.read_schema(r8_pq).names) == 30
        corr_r9 = {r["h3_res9"]: r for r in pq.read_table(r9_pq).to_pylist()}
        corr_r8 = {r["h3_res8"]: r for r in pq.read_table(r8_pq).to_pylist()}
        assert set(corr_r9.keys()) == {r9_border, r9_mixed} and r9_orphan not in corr_r9
        assert set(corr_r8.keys()) == {r8_border, r8_mixed} and r8_orphan not in corr_r8

        # Border hex on corridor: 2 active cells (BE+LU), coverage=1.0, is_border_hex=True, is_partial_border_hex=False
        b_corr = corr_r9[r9_border]
        assert b_corr["country_iso2_dominant"] == "BE" and b_corr["is_border_hex"] is True and b_corr["is_partial_border_hex"] is False
        assert b_corr["cell_coverage_ratio"] == pytest.approx(1.0) and b_corr["active_cells_res12_cnt"] == 2
        assert b_corr["n_buildings_sum"] == 30 and b_corr["xborder_local_share_pct"] == pytest.approx(100.0)

        # Border hex on be_national: 1 BE cell out of 2 corridor cells -> is_border_hex=True, coverage=0.5, is_partial_border_hex=True!
        be_r9 = {r["h3_res9"]: r for r in pq.read_table(rel_dir / "data/rollups/parquet/rollup_res9/territory=be_national/rollup_res9.parquet").to_pylist()}
        b_be = be_r9[r9_border]
        assert b_be["country_iso2_dominant"] == "BE" and b_be["is_border_hex"] is True and b_be["is_partial_border_hex"] is True
        assert b_be["cell_coverage_ratio"] == pytest.approx(0.5) and b_be["active_cells_res12_cnt"] == 1 and b_be["n_buildings_sum"] == 10

        # Mixed hex on corridor: OK + ENCLAVE_BARRIER retained; ORPHAN_PED + QA_MISSING_ADMIN strictly excluded from KPIs
        m_corr = corr_r9[r9_mixed]
        assert m_corr["active_cells_res12_cnt"] == 2 and m_corr["excluded_orphan_cells_cnt"] == 2 and m_corr["enclave_barrier_cells_cnt"] == 1
        assert m_corr["is_border_hex"] is False and m_corr["cell_coverage_ratio"] == pytest.approx(0.5) and m_corr["is_partial_border_hex"] is True
        assert (m_corr["n_buildings_sum"], m_corr["n_addresses_sum"], m_corr["n_bosa_units_sum"], m_corr["local_poi_cnt_sum"], m_corr["local_transit_stop_cnt_sum"]) == (8, 14, 8, 6, 2)
        assert m_corr["data_confidence_score_avg"] == pytest.approx(0.7, abs=1e-4)
        assert m_corr["tt1_rail_station_walk_s_med"] == 300 and m_corr["dist_park_perim_m_med"] == 200
        assert m_corr["xborder_local_share_pct"] == pytest.approx(0.0) and m_corr["xborder_rail_hub_share_pct"] == pytest.approx(50.0)

        # 3) Verify GeoParquet 1.1.0 (geopandas + pyarrow footer + covering + OGC:CRS84 + 0 banned CRS + KV_METADATA), GPKG, CSV.gz & empty-state
        gp_corr = rel_dir / "data/rollups/geoparquet/rollup_geo_res9/territory=benelux_fr_de_corridor/rollup_geo_res9.geoparquet"
        gpkg_corr = rel_dir / "data/rollups/gpkg/territory=benelux_fr_de_corridor/rollup_res9.gpkg"
        csv_corr = rel_dir / "data/rollups/csv_gz/territory=benelux_fr_de_corridor/rollup_res9.csv.gz"
        gdf = gpd.read_parquet(gp_corr)
        assert len(gdf) == 2 and gdf.geometry.is_valid.all() and gdf.crs is not None and gdf.crs.to_authority() == ("OGC", "CRS84")

        gp_sch = pq.read_schema(gp_corr)
        gp_r8_sch = pq.read_schema(rel_dir / "data/rollups/geoparquet/rollup_geo_res8/territory=benelux_fr_de_corridor/rollup_geo_res8.geoparquet")
        assert len([n for n in gp_sch.names if n != "bbox"]) == 31 and len([n for n in gp_r8_sch.names if n != "bbox"]) == 31
        gp_meta = {k.decode(): v.decode() for k, v in (gp_sch.metadata or {}).items()}
        assert _BANNED_CRS_STR not in gp_meta["geo"].upper()
        geo_doc = json.loads(gp_meta["geo"])
        assert geo_doc["version"] == "1.1.0" and geo_doc["primary_column"] == "geometry"
        assert geo_doc["columns"]["geometry"]["crs"]["id"] == {"authority": "OGC", "code": "CRS84"}
        assert set(geo_doc["columns"]["geometry"]["covering"]["bbox"].keys()) == {"xmin", "ymin", "xmax", "ymax"}
        assert all(gp_meta.get(k) for k in ("attribution", "license", "schema_version", "catalog_version"))
        for f in gp_sch:
            assert not (pa.types.is_unsigned_integer(f.type) or pa.types.is_int8(f.type) or pa.types.is_int16(f.type))

        gpkg_meta = self.db.execute(f"SELECT layers[1].geometry_fields[1].crs.auth_name, layers[1].geometry_fields[1].crs.auth_code FROM ST_Read_Meta('{gpkg_corr.as_posix()}')").fetchone()
        assert gpkg_meta == ("OGC", "CRS84")
        assert self.db.execute(f"SELECT COUNT(*) FROM ST_Read('{gpkg_corr.as_posix()}')").fetchone() == (2,)

        with gzip.open(csv_corr, "rt", encoding="utf-8", newline="") as f_gz:
            csv_rows = list(csv.reader(f_gz))
        assert len(csv_rows) == 3 and len(csv_rows[0]) == 30

        # Empty territory resilience (0-row Parquet, GeoParquet 1.1, GPKG, CSV.gz)
        emp_gp = rel_dir / "data/rollups/geoparquet/rollup_geo_res9/territory=euregio_meuse_rhin/rollup_geo_res9.geoparquet"
        assert pq.read_metadata(emp_gp).num_rows == 0
        assert json.loads(pq.read_schema(emp_gp).metadata[b"geo"].decode())["columns"]["geometry"]["bbox"] == [0.0, 0.0, 0.0, 0.0]

        # 4) E2E ExpBuildRollupsAndGisExecutor
        exp_run_dir = self.tmp_path / "EXP_20261213T120000_2026-11-18.0_brussels_v1.0"
        s10_dir = exp_run_dir / get_stage_dir_name(self.config, "exp_build_canonical_packs", dag_name="exports")
        s10_dir.mkdir(parents=True, exist_ok=True)
        e2e_rel = exp_run_dir / "release_v1.0"
        (e2e_rel / "data").mkdir(parents=True, exist_ok=True)
        (e2e_rel / "data" / "canonical").symlink_to(canonical_root)
        ExpBuildRollupsAndGisExecutor(cfg_s20, exp_run_dir, "exp_build_rollups_and_gis", {"exp_build_canonical_packs": s10_dir}).execute()
        s20_dir = exp_run_dir / get_stage_dir_name(self.config, "exp_build_rollups_and_gis", dag_name="exports")
        assert (e2e_rel / "data/rollups/parquet/rollup_res9/territory=be_national/rollup_res9.parquet").is_file()
        assert (e2e_rel / "data/rollups/geoparquet/rollup_geo_res8/territory=be_national/rollup_geo_res8.geoparquet").is_file()
        assert (s20_dir / "reports/audit_exp_rollups_and_gis.parquet").is_file()
        assert (s20_dir / "reports/01_report_exp_rollups_and_gis.txt").is_file()
