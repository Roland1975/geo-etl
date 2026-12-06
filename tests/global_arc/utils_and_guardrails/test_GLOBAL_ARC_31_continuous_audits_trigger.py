# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_continuous_audits_trigger.py

from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock, patch

from config.settings import StrictConfig
from core.audit.utils_audit_txt import generate_txt_audit_step
from core.utils.utils_dag_routing import get_stage_dir_name
from core.utils.utils_execution import trigger_continuous_audits
from tests.base_test import BaseGeoETLTest


class TestGlobalArc31ContinuousAuditsTrigger(BaseGeoETLTest):
    """[GLOBAL-ARC-31], [GLOBAL-ARC-34] & [TOOL-AUDIT-00] Validates continuous TXT audit connection lifecycle and dual-layout routing."""

    def test_GLOBAL_ARC_31_trigger_continuous_audits(self) -> None:
        # 1. Existing contract: non-data/runs path + StrictConfig() -> base_dir == Path(".")
        with patch("core.engine.get_duckdb_connection") as mock_get_conn, patch(
            "core.audit.utils_audit_txt.generate_txt_audit_step"
        ) as mock_txt_audit:
            mock_conn = MagicMock()
            mock_get_conn.return_value = mock_conn
            mock_txt_audit.return_value = Path("dummy.txt")

            config = StrictConfig()
            run_dir = self.tmp_path / "runs" / "test_run"
            exported_files = [Path("file1.parquet")]

            trigger_continuous_audits(config, run_dir, "build_daas_index_res12", exported_files)

            mock_get_conn.assert_called_once_with(config, context_id="audit_build_daas_index_res12")
            mock_txt_audit.assert_called_once_with(
                "test_run", Path("."), mock_conn, exported_files, dag_id="build_daas_index_res12", config=config
            )
            mock_conn.close.assert_called_once()

        # 2. Partitioned (iso / infra -> parents[3]) and legacy flat (data/runs/ISO_* -> parents[2]) base_dir resolution
        cfg: Dict[str, Any] = dict(self.config)
        for rel_run, expected_base in (
            (self.tmp_path / "data" / "runs" / "iso" / "ISO_20261203T100000_brussels", self.tmp_path),
            (self.tmp_path / "data" / "runs" / "infra" / "INFRA_20261203T100000_be", self.tmp_path),
            (self.tmp_path / "data" / "runs" / "ISO_20261201T080000_legacy", self.tmp_path),
        ):
            with patch("core.engine.get_duckdb_connection") as mock_get_conn, patch(
                "core.audit.utils_audit_txt.generate_txt_audit_step"
            ) as mock_txt_audit:
                mock_conn = MagicMock()
                mock_get_conn.return_value = mock_conn
                mock_txt_audit.return_value = Path("dummy.txt")
                trigger_continuous_audits(cfg, rel_run, "build_daas_index_res12", [Path("sample.parquet")])
                mock_txt_audit.assert_called_once_with(
                    rel_run.name, expected_base, mock_conn, [Path("sample.parquet")], dag_id="build_daas_index_res12", config=cfg
                )
                mock_conn.close.assert_called_once()

        # 3. Real generate_txt_audit_step on partitioned run, legacy flat run, and unprefixed test run
        runs_root = self.tmp_path / "data" / "runs"
        cfg["global.output_base_dir"] = runs_root.as_posix()
        gtfs_dir_name = get_stage_dir_name(cfg, "enrich_gtfs_layer_res12")
        daas_dir_name = get_stage_dir_name(cfg, "build_daas_index_res12")

        pq_file = self.given_parquet(
            "places_place",
            {"id": "VARCHAR", "name": "VARCHAR"},
            rows=[{"id": "'p1'", "name": "'Grand-Place'"}],
            filename="sample_places.parquet",
        )

        # 3a. Partitioned ISO run: writes under data/runs/iso/ISO_*/<stage_dir>, no flat stray dir, CURRENT RUN + FALLBACK routing
        part_name = "ISO_20261203T110000_2026-10-21.0_brussels_brussels"
        part_run = runs_root / "iso" / part_name
        part_run.mkdir(parents=True, exist_ok=True)
        cfg_cur = {**cfg, "build_daas_index_res12.load_enrich_gtfs_layer_res12_current_run": True}
        schema_part = generate_txt_audit_step(
            part_name, self.tmp_path, self.db, [pq_file], dag_id="build_daas_index_res12", config=cfg_cur
        )
        assert schema_part == part_run / daas_dir_name / "audit_schema_build_daas_index_res12.txt"
        assert schema_part.is_file()
        assert not (runs_root / part_name).exists()
        txt_cur = schema_part.read_text(encoding="utf-8")
        assert f"-> enrich_gtfs_layer_res12: CURRENT RUN (data/runs/iso/{part_name}/{gtfs_dir_name})" in txt_cur

        # Fallback routing on partitioned upstream run
        up_name = "ISO_20261202T090000_2026-10-21.0_brussels_brussels"
        up_stg = runs_root / "iso" / up_name / gtfs_dir_name
        up_stg.mkdir(parents=True, exist_ok=True)
        cfg_fb = {
            **cfg,
            "build_daas_index_res12.load_enrich_gtfs_layer_res12_current_run": False,
            "build_daas_index_res12.fallback_enrich_gtfs_layer_res12_run_id": up_name,
        }
        schema_fb = generate_txt_audit_step(
            part_name, self.tmp_path, self.db, [pq_file], dag_id="build_daas_index_res12", config=cfg_fb
        )
        assert f"-> enrich_gtfs_layer_res12: FALLBACK ({up_stg.as_posix()})" in schema_fb.read_text(encoding="utf-8")

        # 3b. Existing legacy flat ISO run: writes in existing flat dir without creating partitioned duplicate
        flat_name = "ISO_20261201T070000_2026-10-21.0_brussels_brussels"
        flat_run = runs_root / flat_name
        flat_run.mkdir(parents=True, exist_ok=True)
        schema_flat = generate_txt_audit_step(
            flat_name, self.tmp_path, self.db, [pq_file], dag_id="build_daas_index_res12", config=cfg_cur
        )
        assert schema_flat == flat_run / daas_dir_name / "audit_schema_build_daas_index_res12.txt"
        assert not (runs_root / "iso" / flat_name).exists()

        # 3c. Unprefixed test run name: flat fallback data/runs/test_unprefixed_run/<stage_dir>
        schema_unpfx = generate_txt_audit_step(
            "test_unprefixed_run", self.tmp_path, self.db, [pq_file], dag_id="build_daas_index_res12", config=cfg_cur
        )
        assert schema_unpfx == runs_root / "test_unprefixed_run" / daas_dir_name / "audit_schema_build_daas_index_res12.txt"