# tests/reg/ingest_and_divisions/mixin_divisions.py

from pathlib import Path
import pytest

from core.logic_build_division_store import DivisionStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_division_store import run as run_build_division_store
from tests.base_test import BaseGeoETLTest


class DivisionStoreSuiteMixin(BaseGeoETLTest):
    """[REG-DL-01] & [GLOBAL-ARC-28] Shared fixtures for bilingual administrative division tests."""

    def populate_mock_divisions_and_areas(self, ingest_dir: Path) -> None:
        div_contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="divisions", feature_type="division"
        )
        area_contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="divisions", feature_type="division_area"
        )

        poly_be = "POLYGON((4.340 50.805, 4.340 50.820, 4.370 50.820, 4.370 50.805, 4.340 50.805))"
        poly_ixelles = "POLYGON((4.362 50.816, 4.362 50.819, 4.368 50.819, 4.368 50.816, 4.362 50.816))"
        poly_uccle = "POLYGON((4.345 50.809, 4.345 50.815, 4.360 50.815, 4.360 50.809, 4.345 50.809))"

        div_rows = [
            {
                "id": "'div_be'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.81)'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division'", "version": "1",
                "misc": "{'name': 'België / Belgique', 'name_fr': 'Belgique', 'name_nl': 'België', 'subtype': 'country', 'admin_level': 1, 'class': NULL, 'country': 'BE', 'region': NULL, 'parent_division_id': NULL, 'hierarchy': [{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}]}",
            },
            {
                "id": "'div_ixelles'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.365 50.817)'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division'", "version": "1",
                "misc": "{'name': 'Ixelles - Elsene', 'name_fr': 'Ixelles', 'name_nl': 'Elsene', 'subtype': 'localadmin', 'admin_level': 4, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': 'div_be', 'hierarchy': [{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_ixelles', 'subtype': 'localadmin', 'name': 'Ixelles'}]}",
            },
            {
                "id": "'div_uccle'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.81)'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division'", "version": "1",
                "misc": "{'name': 'Uccle - Ukkel', 'name_fr': 'Uccle', 'name_nl': 'Ukkel', 'subtype': 'localadmin', 'admin_level': 4, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': 'div_be', 'hierarchy': [{'division_id': 'div_be', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_uccle', 'subtype': 'localadmin', 'name': 'Uccle'}]}",
            },
            {
                "id": "'div_churchill'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(4.352 50.812)'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division'", "version": "1",
                "misc": "{'name': 'Churchill', 'name_fr': 'Quartier Churchill', 'name_nl': 'Churchillwijk', 'subtype': 'neighborhood', 'admin_level': 10, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': NULL, 'hierarchy': NULL}",
            },
        ]
        area_rows = [
            {
                "id": "'area_be'",
                "geometry": f"ST_Multi(ST_GeomFromText('{poly_be}'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "misc": "{'division_id': 'div_be', 'name': 'België / Belgique', 'name_fr': 'Belgique', 'name_nl': 'België', 'subtype': 'country', 'admin_level': 1, 'class': 'land', 'country': 'BE', 'region': NULL, 'is_land': TRUE, 'is_territorial': TRUE}",
            },
            {
                "id": "'area_ixelles'",
                "geometry": f"ST_Multi(ST_GeomFromText('{poly_ixelles}'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "misc": "{'division_id': 'div_ixelles', 'name': 'Ixelles - Elsene', 'name_fr': 'Ixelles', 'name_nl': 'Elsene', 'subtype': 'localadmin', 'admin_level': 4, 'class': 'land', 'country': 'BE', 'region': 'BE-BRU', 'is_land': TRUE, 'is_territorial': TRUE}",
            },
            {
                "id": "'area_uccle'",
                "geometry": f"ST_Multi(ST_GeomFromText('{poly_uccle}'))::GEOMETRY('OGC:CRS84')",
                "theme": "'divisions'", "type": "'division_area'", "version": "1",
                "misc": "{'division_id': 'div_uccle', 'name': 'Uccle - Ukkel', 'name_fr': 'Uccle', 'name_nl': 'Ukkel', 'subtype': 'localadmin', 'admin_level': 4, 'class': 'land', 'country': 'BE', 'region': 'BE-BRU', 'is_land': TRUE, 'is_territorial': TRUE}",
            },
        ]

        self.given_table("mock_divs", div_contract, div_rows)
        self.given_table("mock_areas", area_contract, area_rows)
        self.db.execute(f"COPY mock_divs TO '{(ingest_dir / 'divisions_division.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_areas TO '{(ingest_dir / 'divisions_division_area.parquet').as_posix()}' (FORMAT PARQUET)")

    def verify_halo_bbox_tightness_and_fail_fast(self) -> None:
        """[REG-DL-01] & [REG-DL-02] Verifies strict elimination of out-of-halo BE-BRU/BE-VLG nodes and Fail-Fast probe."""
        div_c = ParquetContractValidator._get_contract("exec_ingest_overture_transit", theme="divisions", feature_type="division")
        area_c = ParquetContractValidator._get_contract("exec_ingest_overture_transit", theme="divisions", feature_type="division_area")
        arlon_cfg = dict(self.config)
        arlon_cfg["global.export_parquet"] = True
        arlon_cfg["global.toi"] = [5.75, 49.55, 6.22, 49.75]
        arlon_cfg["global.halo_buffer_km"] = 0.0
        arlon_cfg["global.metric_crs"] = "EPSG:3035"
        arlon_cfg["global.default_country_iso2"] = "BE"
        arlon_cfg["global.default_region_scope"] = "BE-WAL"
        arlon_run = self.tmp_path / "data" / "runs" / "ISO_DIV_ARLON_TIGHT"
        arlon_in = get_stage_run_dir(arlon_cfg, arlon_run, "ingest_overture_transit")
        arlon_in.mkdir(parents=True, exist_ok=True)
        poly_arlon = "POLYGON((5.78 49.65, 5.78 49.72, 5.85 49.72, 5.85 49.65, 5.78 49.65))"
        self.given_table("mock_tight_divs", div_c, [
            {"id": "'div_arlon_in'", "geometry": "ST_Multi(ST_GeomFromText('POINT(5.8167 49.6836)'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division'", "version": "1", "misc": "{'name': 'Arlon', 'name_fr': 'Arlon', 'name_nl': 'Aarlen', 'subtype': 'locality', 'admin_level': NULL, 'class': NULL, 'country': 'BE', 'region': 'BE-WAL', 'parent_division_id': 'div_wal_in', 'hierarchy': [{'division_id': 'div_be_in', 'subtype': 'country', 'name': 'Belgique'}, {'division_id': 'div_wal_in', 'subtype': 'region', 'name': 'Wallonie'}, {'division_id': 'div_arlon_in', 'subtype': 'locality', 'name': 'Arlon'}]}"},
            {"id": "'div_bru_leak'", "geometry": "ST_Multi(ST_GeomFromText('POINT(4.35 50.84)'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division'", "version": "1", "misc": "{'name': 'Bruxelles', 'name_fr': 'Bruxelles', 'name_nl': 'Brussel', 'subtype': 'neighborhood', 'admin_level': NULL, 'class': NULL, 'country': 'BE', 'region': 'BE-BRU', 'parent_division_id': 'div_be_in', 'hierarchy': NULL}"},
            {"id": "'div_vlg_leak'", "geometry": "ST_Multi(ST_GeomFromText('POINT(4.70 50.88)'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division'", "version": "1", "misc": "{'name': 'Leuven', 'name_fr': 'Louvain', 'name_nl': 'Leuven', 'subtype': 'neighborhood', 'admin_level': NULL, 'class': NULL, 'country': 'BE', 'region': 'BE-VLG', 'parent_division_id': 'div_be_in', 'hierarchy': NULL}"},
        ])
        self.given_table("mock_tight_areas", area_c, [
            {"id": "'a_be_in'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_arlon}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_be_in', 'name': 'Belgique', 'name_fr': 'Belgique', 'name_nl': 'België', 'subtype': 'country', 'admin_level': 1, 'class': 'land', 'country': 'BE', 'region': NULL, 'is_land': TRUE, 'is_territorial': TRUE}"},
            {"id": "'a_wal_in'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_arlon}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_wal_in', 'name': 'Wallonie', 'name_fr': 'Wallonie', 'name_nl': 'Wallonië', 'subtype': 'region', 'admin_level': 2, 'class': 'land', 'country': 'BE', 'region': 'BE-WAL', 'is_land': TRUE, 'is_territorial': TRUE}"},
            {"id": "'a_arlon_in'", "geometry": f"ST_Multi(ST_GeomFromText('{poly_arlon}'))::GEOMETRY('OGC:CRS84')", "theme": "'divisions'", "type": "'division_area'", "version": "1", "misc": "{'division_id': 'div_arlon_in', 'name': 'Arlon', 'name_fr': 'Arlon', 'name_nl': 'Aarlen', 'subtype': 'locality', 'admin_level': 8, 'class': 'land', 'country': 'BE', 'region': 'BE-WAL', 'is_land': TRUE, 'is_territorial': TRUE}"},
        ])
        self.db.execute(f"COPY mock_tight_divs TO '{(arlon_in / 'divisions_division.parquet').as_posix()}' (FORMAT PARQUET)")
        self.db.execute(f"COPY mock_tight_areas TO '{(arlon_in / 'divisions_division_area.parquet').as_posix()}' (FORMAT PARQUET)")
        run_build_division_store(arlon_cfg, arlon_run, "build_division_store", {"ingest_overture_transit": arlon_in})
        arlon_out = get_stage_run_dir(arlon_cfg, arlon_run, "build_division_store")
        l5_ids = {str(r[0]) for r in self.db.execute(f"SELECT division_id FROM read_parquet('{(arlon_out / 'division_L5_neighborhood.parquet').as_posix()}')").fetchall()}
        br_ids = {str(r[0]) for r in self.db.execute(f"SELECT DISTINCT division_id FROM read_parquet('{(arlon_out / 'division_h3_res9_bridge.parquet').as_posix()}')").fetchall()}
        assert not ({"div_bru_leak", "div_vlg_leak"} & l5_ids) and not ({"div_bru_leak", "div_vlg_leak"} & br_ids)
        rep = (arlon_out / "reports" / "01_report_division_hierarchy_and_blindspots.txt").read_text(encoding="utf-8")
        assert "PROBE_HALO_BBOX_TIGHTNESS" in rep and "out_of_halo_bridge_divs=0 | out_of_halo_leaf_contours=0" in rep
        proc = DivisionStoreProcessor(self.db, config=arlon_cfg)
        proc.process_divisions(
            div_expr=f"read_parquet('{(arlon_in / 'divisions_division.parquet').as_posix()}')",
            area_expr=f"read_parquet('{(arlon_in / 'divisions_division_area.parquet').as_posix()}')",
            level_tables={lvl: f"out_t_L{lvl}" for lvl in range(1, 6)}, bridge_table_name="out_t_bridge",
        )
        self.db.execute(
            "INSERT INTO tmp_reconciled_divisions SELECT 'div_disjoint_leaf', 'div_wal_in', 5, 'neighborhood', NULL, 'BE', 'BE-BRU', "
            "'Leak', 'Leak', 'Leak', FALSE, 'region', 'L5_BRU', 120.0, geometry, ST_AsWKB(ST_GeomFromText('POLYGON EMPTY')) FROM tmp_reconciled_divisions LIMIT 1"
        )
        with pytest.raises(ValueError, match=r"\[REG-DL-01\].*\[REG-DL-02\].*Halo BBOX leak"):
            proc.generate_division_audit_report(arlon_out)