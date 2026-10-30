# tests/reg/super_entity/test_REG_SUPER_01_consolidation.py
# VERSION ID: 10

from core.utils.utils_execution import get_stage_run_dir
from executors.exec_build_feature_store import run as run_build_feature_store
from executors.exec_build_super_entity_store import run as run_build_super_entity_store
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from tests.base_test import BaseGeoETLTest
from tests.reg.super_entity.mixin_super_entity import SuperEntitySuiteMixin


class TestRegSuper01Consolidation(SuperEntitySuiteMixin, BaseGeoETLTest):
    """[REG-SUPER-01] & [TOOL-STATS-01] End-to-end validation of Stage 18, Stage 20, and Stage 99 Zero-WARN report."""

    def test_REG_SUPER_01_dual_table_superpoi_and_anti_empty_shell_reports(self) -> None:
        run_dir, stage_dirs = self.setup_super_entity_run_inputs()

        run_build_super_entity_store(self.config, run_dir, "build_super_entity_store", stage_dirs)
        super_dir = get_stage_run_dir(self.config, run_dir, "build_super_entity_store")
        stage_dirs["build_super_entity_store"] = super_dir
        atomic_pq = super_dir / "super_entities_atomic.parquet"
        sites_pq = super_dir / "super_sites_consolidated.parquet"
        assert atomic_pq.exists() and sites_pq.exists()

        bld_comm_row = self.db.execute(
            f"SELECT primary_cat, secondary_cat, topo_match_status, topo_flags.is_face_to_secondary, "
            f"topo_flags.is_facing_road_with_tram, topo_flags.has_pass_1 "
            f"FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'bld_comm'"
        ).fetchone()
        assert bld_comm_row == ("commercial", "commercial", "ADEQUATE_DIRECT", True, True, True)

        addr_prox3_row = self.db.execute(
            f"SELECT host_building_id, match_pass, match_score, divisions.locality_fr "
            f"FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'addr_prox3'"
        ).fetchone()
        assert addr_prox3_row == ("bld_edu", "PASS_3_PROX_3M", 0.78, "Uccle")

        road_row = self.db.execute(
            f"SELECT entity_role, host_target_type, match_pass, topo_match_status "
            f"FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'seg_stalle'"
        ).fetchone()
        assert road_row == ("ROAD_SEGMENT", "HAS_BUILDINGS", "SELF", "ADEQUATE_DIRECT")

        route_row = self.db.execute(
            f"SELECT entity_role, primary_cat, secondary_cat FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'route_tram_4'"
        ).fetchone()
        assert route_row == ("TRANSIT_ROUTE", "STIB", "route_tram")

        pharma_row = self.db.execute(
            f"SELECT host_building_id, match_pass, house_number, postcode, is_h3_fused, len(h3_res10), divisions.locality_fr "
            f"FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'poi_pharma'"
        ).fetchone()
        assert pharma_row == ("bld_comm", "PASS_2_META_10M", "40", "1180", False, 1, "Uccle")

        school_row = self.db.execute(
            f"SELECT host_building_id, match_pass, is_h3_fused, len(h3_res10) FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'poi_school'"
        ).fetchone()
        assert school_row == ("bld_edu", "PASS_1_CONTAINS", True, 2)

        lu_role = self.db.execute(
            f"SELECT entity_role, is_h3_fused FROM read_parquet('{atomic_pq.as_posix()}') WHERE entity_id = 'lu_park'"
        ).fetchone()
        assert lu_role == ("LAND_USE_ABSORBED", True)

        comm_site = self.db.execute(
            f"SELECT primary_cat, imputed_cat, topo_match_status, len(addresses), len(pois), topo_flags.is_facing_road_with_tram "
            f"FROM read_parquet('{sites_pq.as_posix()}') WHERE site_id = 'bld_comm'"
        ).fetchone()
        assert comm_site == ("commercial", "commercial", "ADEQUATE_DIRECT", 1, 1, True)

        null_sites_cnt = self.db.execute(
            f"SELECT COUNT(*) FROM read_parquet('{sites_pq.as_posix()}') WHERE primary_cat = '<NULL>'"
        ).fetchone()
        assert null_sites_cnt is not None and int(null_sites_cnt[0]) == 0

        run_build_feature_store(
            self.config, run_dir, "build_feature_store",
            {"build_super_entity_store": super_dir, "filter_entity_store": stage_dirs["filter_entity_store"]},
        )
        fs_dir = get_stage_run_dir(self.config, run_dir, "build_feature_store")
        stage_dirs["build_feature_store"] = fs_dir
        fs_res10_pq = (fs_dir / "feature_store_res10.parquet").as_posix()
        absorbed_in_fs = self.db.execute(f"SELECT COUNT(*) FROM read_parquet('{fs_res10_pq}') WHERE entity_id = 'lu_park'").fetchone()
        assert absorbed_in_fs is not None and int(absorbed_in_fs[0]) == 0

        run_map_res8_cube(self.config, run_dir, "map_res8_cube", stage_dirs)
        cube_dir = get_stage_run_dir(self.config, run_dir, "map_res8_cube")
        run_reduce_res8_reports(self.config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})
        rep_txt = (get_stage_run_dir(self.config, run_dir, "reduce_res8_reports") / "report_build_super_entity_store.txt").read_text(encoding="utf-8")
        assert "TABLE 1: 5D MATCHING & ORPHAN MATRIX" in rep_txt
        assert "TABLE 2: SEMANTIC SCORE & SPATIAL DISTANCE DISTRIBUTION" in rep_txt
        assert "PASS_4_ORPHAN" in rep_txt and "| -           | -           | -           | -           |" in rep_txt
        assert "TABLE 3: ANTI-EMPTY-SHELL HEALTH CHECK" in rep_txt
        assert "WARN" not in rep_txt
        assert "TABLE 4: BUILDING TOPOLOGY & ADDRESS RECONCILIATION" in rep_txt and "ADEQUATE_DIRECT" in rep_txt