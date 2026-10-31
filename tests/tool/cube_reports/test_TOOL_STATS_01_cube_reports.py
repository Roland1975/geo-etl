# tests/tool/cube_reports/test_TOOL_STATS_01_cube_reports.py
# VERSION ID: 14

import logging
import pytest

from core.logic_reduce_res8_reports import hydrate_cartesian_cube_query
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from tests.base_test import BaseGeoETLTest
from tools.audit_tripartite import audit_tripartite


class TestToolStats01CubeReports(BaseGeoETLTest):
    """
    [TOOL-STATS-01], [GLOBAL-DEF-TOI], [GLOBAL-ARC-15], [GLOBAL-ARC-25] & [GLOBAL-ARC-36]
    Validates 4D thematic enrichment, TOI macro_cell_res8 locking, olap_contract SSOT, and tripartite tollgate.
    """

    def test_TOOL_STATS_01_dag_stages_cube_and_4d_late_cartesian_hydration(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        self.config["global.export_parquet"] = True
        assert self.config["global.cube_division_level"] == 4
        olap_contracts = ParquetContractValidator._load_yaml().get("olap_contracts", {})
        assert len(olap_contracts) == 15
        assert olap_contracts["build_entity_store"]["olap_contract"]["h3_scalar_col"] == "h3_cell"
        assert olap_contracts["build_entity_store"]["olap_contract"]["toi_bounded"] is True
        assert olap_contracts["build_entity_store"]["olap_contract"]["allow_array_unnest"] is False

        run_dir = self.tmp_path / "data" / "runs" / "ISO_CUBE_TEST"
        ent_dir = get_stage_run_dir(self.config, run_dir, "build_entity_store")
        div_dir = get_stage_run_dir(self.config, run_dir, "build_division_store")
        orig_dir = get_stage_run_dir(self.config, run_dir, "build_isochrone_origins")
        for d in (ent_dir, div_dir, orig_dir):
            d.mkdir(parents=True, exist_ok=True)

        c8_a, c9_uccle, c10_a = 613046197090779135, 617549796718149631, 622053393961615359
        c8_b, c9_ixelles, c10_b = 613046197090779135, 617549796718411775, 622053393961877503
        c9_out_of_toi = 617549800000000001

        bridge_contract = ParquetContractValidator.get_division_bridge_contract()
        bridge_rows = [
            {"h3_cell": f"{c9_uccle}::BIGINT", "parent_h3_cell": f"{c8_a}::BIGINT", "hierarchy_level": "4", "division_id": "'div_uccle'", "parent_division_id": "'div_bxl_arr'", "subtype": "'locality'", "name": "'Uccle - Ukkel'", "name_fr": "'Uccle'", "name_nl": "'Ukkel'"},
            {"h3_cell": f"{c9_uccle}::BIGINT", "parent_h3_cell": f"{c8_a}::BIGINT", "hierarchy_level": "4", "division_id": "'div_z_border'", "parent_division_id": "'div_bxl_arr'", "subtype": "'locality'", "name": "'Forest - Vorst'", "name_fr": "'Forest'", "name_nl": "'Vorst'"},
            {"h3_cell": f"{c9_ixelles}::BIGINT", "parent_h3_cell": f"{c8_b}::BIGINT", "hierarchy_level": "4", "division_id": "'div_ixelles'", "parent_division_id": "'div_bxl_arr'", "subtype": "'locality'", "name": "'Ixelles - Elsene'", "name_fr": "'Ixelles'", "name_nl": "'Elsene'"},
        ]
        self.given_table("mock_div_bridge", bridge_contract, bridge_rows)
        self.db.execute(f"COPY mock_div_bridge TO '{(div_dir / 'division_h3_res9_bridge.parquet').as_posix()}' (FORMAT PARQUET)")

        places_rows = [
            {"id": "'p1'", "has_name": "TRUE", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'restaurant', 'category': 'italian', 'name': 'Chez Mario'}", "h3_res8": f"[{c8_a}]::BIGINT[]", "h3_res9": f"[{c9_uccle}]::BIGINT[]", "h3_res10": f"[{c10_a}]::BIGINT[]"},
            {"id": "'p2'", "has_name": "FALSE", "theme": "'places'", "type": "'place'", "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'name': ''}", "h3_res8": f"[{c8_b}]::BIGINT[]", "h3_res9": f"[{c9_ixelles}]::BIGINT[]", "h3_res10": f"[{c10_b}]::BIGINT[]"},
        ]
        self.given_master_table("mock_places_cube", rows=places_rows, resolutions=[8, 9, 10], include_siblings=False)
        self.db.execute(f"COPY mock_places_cube TO '{(ent_dir / 'places_place.parquet').as_posix()}' (FORMAT PARQUET)")

        addr_rows = [{"id": "'a1'", "theme": "'addresses'", "type": "'address'", "misc": "{'postcode': '1180', 'street': 'Avenue Winston Churchill'}", "h3_res8": f"[{c8_a}]::BIGINT[]", "h3_res9": f"[{c9_uccle}]::BIGINT[]", "h3_res10": f"[{c10_a}]::BIGINT[]"}]
        self.given_master_table("mock_addr_cube", rows=addr_rows, resolutions=[8, 9, 10], include_siblings=False)
        self.db.execute(f"COPY mock_addr_cube TO '{(ent_dir / 'addresses_address.parquet').as_posix()}' (FORMAT PARQUET)")

        orig_contract = ParquetContractValidator._get_contract("exec_build_isochrone_origins")
        self.given_table(
            "mock_orig_r9", orig_contract,
            [
                {"origin_h3_cell": f"{c9_uccle}::BIGINT", "origin_anchor_h3_cell": f"{c9_uccle}::BIGINT", "infra_types": "['residential', 'route_bus']::VARCHAR[]"},
                {"origin_h3_cell": f"{c9_out_of_toi}::BIGINT", "origin_anchor_h3_cell": f"{c9_out_of_toi}::BIGINT", "infra_types": "['residential']::VARCHAR[]"},
            ],
        )
        self.db.execute(f"COPY mock_orig_r9 TO '{(orig_dir / 'routing_origins_res9.parquet').as_posix()}' (FORMAT PARQUET)")

        run_map_res8_cube(self.config, run_dir, "map_res8_cube", {"build_entity_store": ent_dir, "build_division_store": div_dir, "build_isochrone_origins": orig_dir})
        cube_dir = get_stage_run_dir(self.config, run_dir, "map_res8_cube")
        cube_path = cube_dir / "datamart_res8_cube_res9.parquet"
        assert cube_path.exists()

        self.db.execute(f"CREATE OR REPLACE TEMP VIEW v_cube AS SELECT * FROM read_parquet('{cube_path.as_posix()}')")
        orig_cells = [int(r[0]) for r in self.db.execute("SELECT DISTINCT h3_cell FROM v_cube WHERE report_id = 'build_isochrone_origins'").fetchall()]
        assert orig_cells == [c9_uccle]
        addr_cube_row = self.db.execute("SELECT dim_1, dim_2, dim_3, dim_4, SUM(n_obs) FROM v_cube WHERE report_id = 'addresses_address' AND h3_res = 10 GROUP BY 1, 2, 3, 4").fetchone()
        assert addr_cube_row == ("1180", "Avenue Winston Churchill", "false", "Uccle", 1)

        orig_hydrated = hydrate_cartesian_cube_query(self.db, "build_isochrone_origins", "build_isochrone_origins", num_dims=3)
        assert len(orig_hydrated) == 2 and {(r[1], r[2]) for r in orig_hydrated} == {("road", "residential"), ("transit", "route_bus")}
        assert len(hydrate_cartesian_cube_query(self.db, "places_place", "build_entity_store", num_dims=4, h3_res=10)) == 8

        with caplog.at_level(logging.INFO):
            run_reduce_res8_reports(self.config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})

        reports_dir = get_stage_run_dir(self.config, run_dir, "reduce_res8_reports")
        for sub in ("2d", "3d", "4d"):
            assert (reports_dir / sub / "places_place_build_entity_store.txt").exists()

        reduced_pq = reports_dir / "datamart_reduced_reports_res9.parquet"
        assert ParquetContractValidator.validate_file(self.db, reduced_pq, ParquetContractValidator.get_reduced_reports_contract(), require_misc=False, rule_tag="[TOOL-STATS-01]")

        tri_report = reports_dir / "report_tripartite_reconciliation.txt"
        assert tri_report.exists() and "TRIPARTITE SIGNATURE MATRIX" in tri_report.read_text(encoding="utf-8")

        self.db.execute("UPDATE mock_addr_cube SET has_name = TRUE")
        self.db.execute(f"COPY mock_addr_cube TO '{(ent_dir / 'addresses_address.parquet').as_posix()}' (FORMAT PARQUET)")
        with pytest.raises(ValueError, match=r"\[TOOL-STATS-01\] Tripartite Reconciliation Tollgate Failed"):
            audit_tripartite(run_override=run_dir.name, runs_base_dir=run_dir.parent, config=self.config, enforce_ok=True)