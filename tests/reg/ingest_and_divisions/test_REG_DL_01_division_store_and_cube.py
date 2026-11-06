# tests/reg/ingest_and_divisions/test_REG_DL_01_division_store_and_cube.py
# VERSION ID: 03

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_division_store import run as run_build_division_store
from tests.base_test import BaseGeoETLTest
from tests.reg.ingest_and_divisions.mixin_divisions import DivisionStoreSuiteMixin


class TestRegDl01DivisionStoreAndCube(DivisionStoreSuiteMixin, BaseGeoETLTest):
    """[REG-DL-01] & [GLOBAL-ARC-45] End-to-end validation of build_division_store (5 contours + flat H3 Res 9 bridge)."""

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

        assert ParquetContractValidator.validate_file(
            self.db, bridge_pq, ParquetContractValidator.get_division_bridge_contract(), require_misc=False
        )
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
