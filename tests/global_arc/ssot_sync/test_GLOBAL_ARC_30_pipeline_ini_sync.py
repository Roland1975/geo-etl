# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_pipeline_ini_sync.py
# VERSION ID: 01

from pathlib import Path
from typing import List
import pytest
import yaml

from config.settings import load_config
from tests.base_test import BaseGeoETLTest
from tests.global_arc.ssot_sync.mixin_ssot_sync import SsotSyncSuiteMixin


class TestGlobalArc30PipelineIniSync(SsotSyncSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-35] Bidirectional Pipeline YAML <-> INI Synchronization."""

    def test_GLOBAL_ARC_30_pipeline_yaml_and_ini_sync(self) -> None:
        cfg = load_config(apply_override=False)
        pipeline_yaml_dir = self.latest_pipeline_dir()
        ini_dir = Path("config/ini")
        assert pipeline_yaml_dir.exists() and ini_dir.exists()

        missing_stage_files: List[str] = []
        for entry in cfg["dag.execution_order"]:
            dag_id = str(entry["id"]) if isinstance(entry, dict) else str(entry)
            if not (ini_dir / f"{dag_id}.ini").exists():
                missing_stage_files.append(f"{dag_id}.ini")
            if not (pipeline_yaml_dir / f"{dag_id}.yaml").exists():
                missing_stage_files.append(f"{dag_id}.yaml")

        missing_ini_keys: List[str] = []
        for yf in sorted(pipeline_yaml_dir.glob("*.yaml")):
            data = yaml.safe_load(yf.read_text(encoding="utf-8")) or {}
            for step in data.get("steps", []):
                step_id = str(step.get("id", yf.stem))
                for k_obj in step.get("ini_keys", []):
                    if not isinstance(k_obj, dict) or "key" not in k_obj:
                        continue
                    key_name = str(k_obj["key"]).strip()
                    if "[" in key_name or "]" in key_name:
                        continue
                    if key_name not in cfg and not any(k.startswith(f"{key_name}.") for k in cfg.keys()):
                        missing_ini_keys.append(f"{yf.name} [{step_id}] -> '{key_name}'")

        if missing_stage_files or missing_ini_keys:
            pytest.fail(
                f"[GLOBAL-ARC-30] Pipeline YAML <-> INI sync violation: files={missing_stage_files}, keys={missing_ini_keys}"
            )