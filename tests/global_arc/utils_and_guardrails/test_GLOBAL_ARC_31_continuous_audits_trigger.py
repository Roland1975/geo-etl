# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_continuous_audits_trigger.py

from pathlib import Path
from unittest.mock import MagicMock, patch

from config.settings import StrictConfig
from core.utils.utils_execution import trigger_continuous_audits
from tests.base_test import BaseGeoETLTest


class TestGlobalArc31ContinuousAuditsTrigger(BaseGeoETLTest):
    """[GLOBAL-ARC-31], [GLOBAL-ARC-34] & [TOOL-AUDIT-00] Validates continuous TXT audit connection lifecycle and invocation."""

    @patch("core.audit.utils_audit_txt.generate_txt_audit_step")
    @patch("core.engine.get_duckdb_connection")
    def test_GLOBAL_ARC_31_trigger_continuous_audits(
        self,
        mock_get_conn: MagicMock,
        mock_txt_audit: MagicMock,
    ) -> None:
        mock_conn = MagicMock()
        mock_get_conn.return_value = mock_conn
        mock_txt_audit.return_value = Path("dummy.txt")

        config = StrictConfig()
        run_dir = self.tmp_path / "runs" / "test_run"
        exported_files = [Path("file1.parquet")]

        trigger_continuous_audits(config, run_dir, "build_entity_store", exported_files)

        mock_get_conn.assert_called_once_with(config, context_id="audit_build_entity_store")
        mock_txt_audit.assert_called_once_with(
            "test_run", Path("."), mock_conn, exported_files, dag_id="build_entity_store", config=config
        )
        mock_conn.close.assert_called_once()