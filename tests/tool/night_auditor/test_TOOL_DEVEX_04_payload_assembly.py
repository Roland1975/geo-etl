# tests/tool/night_auditor/test_TOOL_DEVEX_04_payload_assembly.py
# VERSION ID: 01

from tests.base_test import BaseGeoETLTest
from tests.tool.night_auditor.mixin_night_auditor import NightAuditorSuiteMixin
from tools.night_auditor import build_mission_payload, resolve_target_run_dir


class TestToolDevex04PayloadAssembly(NightAuditorSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-04] Validates latest ISO_* run resolution and Mission 1 / Mission 2 payload assembly."""

    def test_TOOL_DEVEX_04_resolve_latest_run_and_payload_assembly(self) -> None:
        runs_dir, latest_run = self.setup_mock_run_for_night_audit("ISO_20261016T220000")
        old_run = runs_dir / "ISO_20261015T120000"
        old_run.mkdir(parents=True, exist_ok=True)

        assert resolve_target_run_dir(None, runs_base_dir=runs_dir) == latest_run

        p1 = build_mission_payload("mission_1", latest_run, root_dir=self.tmp_path)
        assert "ACTIVE DAG AUDIT" in p1 and "places_place:" in p1 and "MAP-REDUCE CUBE SUMMARY" in p1

        p2 = build_mission_payload("mission_2", latest_run, root_dir=self.tmp_path)
        assert "=== GEO ETL AUDIT REPORT ===" in p2 and "STAGE : topology_face_to_face" in p2