# tests/reg/ingest_and_divisions/test_REG_DL_01_division_store_and_cube.py
# VERSION ID: 02

from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_division_store import run as run_build_division_store
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from tests.base_test import BaseGeoETLTest
from tests.reg.ingest_and_divisions.mixin_divisions import DivisionStoreSuiteMixin


class TestRegDl01DivisionStoreAndCube(DivisionStoreSuiteMixin, BaseGeoETLTest):
    """[REG-DL-01], [GLOBAL-ARC-45] & [TOOL-STATS-01] End-to-end validation of build_division_store and OLAP cube."""

    def test_REG_DL_01_bilingual_divisions_and_build_division_store(self) -> None:
        self.config["global.export_parquet"] = True
        run_dir = self.tmp_path / "data" / "runs" / "ISO_DIV_TEST"
        ingest_dir = get_stage_run_dir(self.config, run_dir, "ingest_overture_transit")
        ingest_dir.mkdir(parents=True, exist_ok=True)
        self.populate_mock_divisions_and_areas(ingest_dir)

        run_build_division_store(self.config, run_dir, "build_division_store", {"ingest_overture_transit": ingest_dir})

        div_out_dir = get_stage_run_dir(self.config, run_dir, "build_division_store")
        l1_pq, l3_pq = div_out_dir / "division_L1_country.parquet", div_out_dir / "division_L3_admin.parquet"
        l5_pq, bridge_pq = div_out_dir / "division_L5_neighborhood.parquet", div_out_dir / "division_h3_res9_bridge.parquet"
        assert l1_pq.exists() and l3_pq.exists() and l5_pq.exists() and bridge_pq.exists()

        l3_row = self.db.execute(
            f"SELECT division_id, parent_division_id, name_fr, name_nl FROM read_parquet('{l3_pq.as_posix()}') WHERE division_id = 'div_uccle'"
        ).fetchone()
        assert l3_row == ("div_uccle", "div_be", "Uccle", "Ukkel")

        l5_row = self.db.execute(
            f"SELECT division_id, parent_division_id FROM read_parquet('{l5_pq.as_posix()}') WHERE division_id = 'div_churchill'"
        ).fetchone()
        assert l5_row == ("div_churchill", "div_uccle")

        bridge_levels = [
            r[0] for r in self.db.execute(
                f"SELECT DISTINCT hierarchy_level FROM read_parquet('{bridge_pq.as_posix()}') ORDER BY hierarchy_level"
            ).fetchall()
        ]
        assert bridge_levels == [1, 3, 5]

        run_map_res8_cube(self.config, run_dir, "map_res8_cube", {"build_division_store": div_out_dir})
        cube_dir = get_stage_run_dir(self.config, run_dir, "map_res8_cube")
        run_reduce_res8_reports(self.config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})
        reports_dir = get_stage_run_dir(self.config, run_dir, "reduce_res8_reports")
        assert (reports_dir / "report_build_division_store.txt").exists()
        reduced_pq = reports_dir / "datamart_reduced_reports_res9.parquet"
        be_stats = self.db.execute(
            f"SELECT n_obs, n_active FROM read_parquet('{reduced_pq.as_posix()}') WHERE report_id = 'build_division_store' AND h3_res = 9 AND dim_3 = 'Belgique'"
        ).fetchone()
        assert be_stats is not None and int(be_stats[0]) > 1 and int(be_stats[1]) == 1