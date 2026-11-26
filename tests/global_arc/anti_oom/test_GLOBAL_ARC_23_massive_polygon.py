# tests/global_arc/anti_oom/test_GLOBAL_ARC_23_massive_polygon.py

from core.logic_build_entity_clipped_store import EntityClippedStoreProcessor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.mixins.build_entity_clipped_store.mixin_clip_worker import ClipWorkerMixin
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestGlobalArc23MassivePolygon(BaseGeoETLTest):
    """[GLOBAL-ARC-23] Validates TOI pre-clipping at Stage 10 and H3 Res 7 pyramid pre-clipping at Stage 11."""

    def test_GLOBAL_ARC_23_anti_oom_massive_polygon(self) -> None:
        contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="buildings", feature_type="building"
        )
        rows = [{
            "id": "'1'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((-70 -70, -70 70, 70 70, 70 -70, -70 -70))'))",
            "theme": "'buildings'", "type": "'building'", "version": "1", "misc": "{'class': 'residential'}"
        }]
        self.given_table("mock_ocean", contract, rows)

        processor = SpatialIndexingProcessor(
            self.db, [4.34, 50.80, 4.37, 50.81], [8], 5.0, config=self.config
        )
        processor.process_feature("mock_ocean", "out_ocean", "buildings", "building")
        self.assert_count("out_ocean", 1)

        lu_contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="base", feature_type="land_use"
        )
        lu_rows = [{
            "id": "'park_giant'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.32 50.79, 4.32 50.84, 4.39 50.84, 4.39 50.79, 4.32 50.79))'))",
            "theme": "'base'", "type": "'land_use'", "version": "1",
            "has_name": "TRUE", "misc": "{'subtype': 'park', 'class': 'national_park'}"
        }]
        self.given_table("mock_giant_park", lu_contract, lu_rows)

        idx_proc = SpatialIndexingProcessor(
            self.db, [4.30, 50.78, 4.41, 50.85], [8, 9, 10], 50.0, config=self.config
        )
        idx_proc.process_feature("mock_giant_park", "indexed_giant_park", "base", "land_use")

        parent_counts = self.db.execute(
            "SELECT len(h3_res9), len(h3_res10) FROM indexed_giant_park WHERE id = 'park_giant'"
        ).fetchone()
        assert parent_counts is not None
        parent_res9_len, parent_res10_len = int(parent_counts[0]), int(parent_counts[1])
        assert parent_res9_len > 20
        assert parent_res10_len > parent_res9_len

        cols = [
            "id", "geometry", "theme", "type", "version", "has_name", "misc",
            "h3_res8", "h3_res9", "h3_res10",
        ]
        sql = ClipWorkerMixin.build_clip_chunk_sql(
            batch_ids=[0],
            prepped_expr="prepped_mock",
            strategy="polygon",
            h3_resolutions=[8, 9, 10],
            active_h3_resolution=9,
            target_h3_col="h3_res9",
            cols=cols,
            p7_preclip_min_cells=4,
            metric_crs=str(self.config["global.metric_crs"]),
        )
        assert "entity_p7_clusters" in sql
        assert "p7_tiles AS MATERIALIZED" in sql
        assert "NULL::BIGINT[] AS h3_res10" in sql
        assert "generate_subscripts(parts_wkb, 1) AS part_idx" in sql
        assert "OVER (PARTITION BY" not in sql
        assert "WHERE parts_wkb IS NOT NULL" not in sql

        self.config["build_entity_clipped_store.p7_preclip_min_cells"] = 4
        self.config["build_entity_clipped_store.lpt_waves_per_worker"] = 4
        clip_proc = EntityClippedStoreProcessor(
            self.db, h3_resolutions=[8, 9, 10], active_h3_resolution=9, config=self.config
        )
        clip_proc.process_feature("indexed_giant_park", "clipped_giant_park", "base", "land_use")

        frag_stats = self.db.execute(
            """
            SELECT
                COUNT(*),
                MIN(CASE WHEN ST_GeometryType(geometry) = 'MULTIPOLYGON' AND ST_IsValid(geometry) THEN 1 ELSE 0 END),
                MIN(len(h3_res8)), MAX(len(h3_res8)),
                MIN(len(h3_res9)), MAX(len(h3_res9)),
                MIN(len(h3_res10)), MAX(len(h3_res10))
            FROM clipped_giant_park
            """
        ).fetchone()
        assert frag_stats is not None
        frag_cnt, all_valid_mp, min_r8, max_r8, min_r9, max_r9, min_r10, max_r10 = (
            int(frag_stats[0]), int(frag_stats[1]),
            int(frag_stats[2]), int(frag_stats[3]),
            int(frag_stats[4]), int(frag_stats[5]),
            int(frag_stats[6]), int(frag_stats[7]),
        )
        assert frag_cnt > 20
        assert all_valid_mp == 1
        assert min_r8 == 1 and max_r8 == 1
        assert min_r9 == 1 and max_r9 == 1
        assert 1 <= min_r10 and max_r10 < parent_res10_len