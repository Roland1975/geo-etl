# tests/tool/continuous_audit/test_TOOL_AUDIT_00_struct_array_hydration.py
# VERSION ID: 04

from core.audit.utils_audit_txt import generate_txt_audit_step
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestToolAudit00StructArrayHydration(BaseGeoETLTest):
    """[TOOL-AUDIT-00] & [GLOBAL-ARC-28] Validates STRUCT[] 5-item cap with summary line and sparse hydration."""

    def test_TOOL_AUDIT_00_struct_array_iteration_and_sparse_hydration(self) -> None:
        run_name = "test_struct_array_audit"
        run_dir = self.tmp_path / "data" / "runs" / run_name
        run_dir.mkdir(parents=True, exist_ok=True)

        topo_contract = ParquetContractValidator._get_contract(
            "exec_topology_face_to_face", theme="topology", feature_type="store"
        )
        six_segments = ", ".join(
            f"{{'segment_id': 'seg_{i}', 'class': 'primary', 'street_fr': 'Rue {i}', "
            f"'street_nl': 'Straat {i}', 'distance_pass': {i}, 'distance_m': {float(i * 3)}, "
            f"'anchor_h3_res14': {100 + i}::BIGINT}}"
            for i in range(1, 7)
        )
        topo_rows = [
            {"building_id": "'bld_empty'", "facing_segments": "NULL"},
            {"building_id": "'bld_corner_6'", "facing_segments": f"[{six_segments}]"},
        ]
        self.given_table("mock_topo_store", topo_contract, topo_rows)
        pq_topo = run_dir / "face_to_face_store_test.parquet"
        self.db.execute(f"COPY mock_topo_store TO '{pq_topo.as_posix()}' (FORMAT PARQUET)")

        self.config["global.audit_samples_limit"] = 2

        schema_path = generate_txt_audit_step(
            run_name, self.tmp_path, self.db, [pq_topo], dag_id="topology_face_to_face", config=self.config
        )
        samples_txt = (schema_path.parent / "audit_samples_topology_face_to_face.txt").read_text(encoding="utf-8")

        for idx in range(5):
            assert f"facing_segments[{idx}].segment_id" in samples_txt
            assert f"seg_{idx + 1}" in samples_txt
        assert "facing_segments[5].segment_id" not in samples_txt
        assert "facing_segments[...]" in samples_txt and "... (6 items total)" in samples_txt