# tests/global_arc/time_capsule/mixin_time_capsule.py

from pathlib import Path
from typing import Any, Dict, Tuple

from tests.base_test import BaseGeoETLTest


class TimeCapsuleSuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-4] & [GLOBAL-ARC-28] Shared fixtures for Time Capsule tests."""

    EXPECTED_MD_FILES = (
        "README.md",
        *tuple(g.relative_to(Path("docs/guides")).as_posix() for g in sorted(Path("docs/guides").rglob("*.md"))),
    )

    def make_run_dir(self, name: str = "ISO_TEST") -> Path:
        run_dir = self.tmp_path / "runs" / name
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir

    @staticmethod
    def mock_yaml_payloads() -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
        return (
            {"document": {"title": "Test Pipeline"}, "steps": []},
            {"document": {"title": "Test Specs"}, "specifications": []},
            {"document": {"title": "Test Contracts"}, "contracts": []},
        )

    def setup_mixed_dag_runs_fixture(
        self, cfg: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], Path, Path, Path, Path, Path, Path, Path, Dict[str, Any]]:
        """Build synthetic 4-DAG config, mixed partitioned+legacy runs layout & lineage payload."""
        cfg_4dag: Dict[str, Any] = {
            **cfg, "dags.registry": [*list(cfg["dags.registry"]), "custom"],
            "dags.custom.prefix": "CUSTOM", "dags.custom.order_key": "custom_dag.execution_order",
            "dags.custom.run_id_fields": ["global.active_toi"], "custom_dag.execution_order": [{"idx": 0, "id": "custom_stage"}],
            "dags.custom.requires_infra_preflight": False, "dags.custom.requires_overture_preflight": False,
            "dags.custom.requires_footprint_preflight": False, "dags.custom.requires_iso_parent_preflight": False,
        }
        sim_root = self.tmp_path / "sim_root"
        runs_base = sim_root / "data" / "runs"
        iso_part = runs_base / "iso" / "ISO_20261203T120000_2026-10-21.0_brussels_brussels"
        iso_flat = runs_base / "ISO_20261201T080000_2026-10-21.0_brussels_brussels"
        infra_part = runs_base / "infra" / "INFRA_20261202T090000_2026-11_be_brussels"
        ov_flat = runs_base / "OVERTURE_20261130T070000_2026-10-21.0_brussels"
        noise_dir = runs_base / "run_disk"
        for d in (iso_part, iso_flat, infra_part, ov_flat, noise_dir):
            d.mkdir(parents=True, exist_ok=True)
        mf_payload: Dict[str, Any] = {
            "active_toi": "brussels", "overture_dataset": "brussels", "overture_release": "2026-10-21.0",
            "profile": "be_v1", "drop_date": "2026-11", "tiles_hash": "a1b2c3d4e5f6",
            "valhalla_graph_hash": "a1b2c3d4e5f6", "cache_res6_hash": "112233445566", "res6_scope": ["861fa4047ffffff"],
        }
        return cfg_4dag, sim_root, runs_base, iso_part, iso_flat, infra_part, ov_flat, noise_dir, mf_payload
