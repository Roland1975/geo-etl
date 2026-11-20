# tests/tool/continuous_audit/test_TOOL_AUDIT_00_struct_array_hydration.py
# VERSION ID: 06

import pytest

from config.settings import StrictConfig
from core.audit.utils_audit_txt import generate_txt_audit_step
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestToolAudit00StructArrayHydration(BaseGeoETLTest):
    """[TOOL-AUDIT-00] & [GLOBAL-ARC-28] Validates STRUCT[] 5-item cap with summary line and sparse hydration."""

    def test_TOOL_AUDIT_00_struct_array_iteration_and_sparse_hydration(self) -> None:
        run_name = "test_struct_array_audit"
        run_dir = self.tmp_path / "data" / "runs" / run_name
        run_dir.mkdir(parents=True, exist_ok=True)

        div_contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="divisions", feature_type="division"
        )
        six_hier = ", ".join(
            f"{{'division_id': 'div_{i}', 'subtype': 'localadmin', 'name': 'Level {i}'}}"
            for i in range(1, 7)
        )
        div_rows = [
            {
                "id": f"'div_empty_{idx}'",
                "misc": "{'name': 'Empty', 'name_fr': 'Empty', 'name_nl': 'Empty', 'subtype': 'neighborhood', 'admin_level': 10, 'class': NULL, 'country': 'BE', 'region': 'BRU', 'parent_division_id': NULL, 'hierarchy': NULL}",
            }
            for idx in range(15)
        ] + [
            {
                "id": "'div_deep_6'",
                "misc": f"{{'name': 'Deep', 'name_fr': 'Deep', 'name_nl': 'Deep', 'subtype': 'neighborhood', 'admin_level': 10, 'class': NULL, 'country': 'BE', 'region': 'BRU', 'parent_division_id': 'div_5', 'hierarchy': [{six_hier}]}}",
            }
        ]
        self.given_table("mock_div_struct_arr", div_contract, div_rows)
        pq_div = run_dir / "divisions_division_test.parquet"
        self.db.execute(f"COPY mock_div_struct_arr TO '{pq_div.as_posix()}' (FORMAT PARQUET)")

        self.config["global.audit_samples_limit"] = 2

        schema_path = generate_txt_audit_step(
            run_name, self.tmp_path, self.db, [pq_div], dag_id="ingest_overture_transit", config=self.config
        )
        samples_txt = (schema_path.parent / "audit_samples_ingest_overture_transit.txt").read_text(encoding="utf-8")

        for idx in range(5):
            assert f"misc.hierarchy[{idx}].division_id" in samples_txt
            assert f"div_{idx + 1}" in samples_txt
        assert "misc.hierarchy[5].division_id" not in samples_txt
        assert "misc.hierarchy[...]" in samples_txt and "... (6 items total)" in samples_txt

        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            generate_txt_audit_step(
                run_name,
                self.tmp_path,
                self.db,
                [pq_div],
                dag_id="ingest_overture_transit",
                config=StrictConfig(),
            )
