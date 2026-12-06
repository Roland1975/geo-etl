# tests/tool/continuous_audit/test_TOOL_AUDIT_00_dual_file_vertical_ascii.py

import pytest

from config.settings import StrictConfig
from core.audit.utils_audit_formatting import (
    _build_fast_schema_rows,
    _build_vertical_samples_table,
    _flatten_value,
)
from core.audit.utils_audit_txt import generate_txt_audit_step
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from tests.base_test import BaseGeoETLTest


class TestToolAudit00DualFileVerticalAscii(BaseGeoETLTest):
    """[TOOL-AUDIT-00] & [GLOBAL-ARC-25] Continuous Dual-File Pure-ASCII Vertical TXT Audit."""

    def test_TOOL_AUDIT_00_dual_file_vertical_ascii_audit(self) -> None:
        run_name = "test_audit_run"
        run_dir = self.tmp_path / "data" / "runs" / run_name
        run_dir.mkdir(parents=True, exist_ok=True)
        pq_path = run_dir / "entity_store_mock_data.parquet"

        contract = {
            "id": "VARCHAR", "h3_cell": "BIGINT", "geometry": "GEOMETRY('EPSG:3035')",
            "theme": "VARCHAR", "type": "VARCHAR", "version": "INTEGER", "has_name": "BOOLEAN",
            "h3_res8": "BIGINT[]", "misc": "STRUCT(cat VARCHAR, conf DOUBLE)",
        }
        poly_expr = "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"
        rows = [
            {"id": "'uuid_1'", "geometry": poly_expr, "theme": "'places'", "type": "'place'", "version": "1", "h3_res8": "[123, 456, 795, 101]::BIGINT[]", "misc": "{'cat': 'c1', 'conf': 0.95}"},
            {"id": "'uuid_2'", "geometry": poly_expr, "theme": "'places'", "type": "'place'", "version": "1", "h3_res8": "[223]::BIGINT[]", "misc": "{'cat': 'c2', 'conf': 0.85}"},
            {"id": "'uuid_3'", "geometry": poly_expr, "theme": "'places'", "type": "'place'", "version": "1", "h3_res8": "[323]::BIGINT[]", "misc": "{'cat': 'c3', 'conf': 0.75}"},
        ]

        self.given_table("mock_table", contract, rows)
        self.db.execute("ALTER TABLE mock_table ADD COLUMN blob_col BLOB")
        self.db.execute("UPDATE mock_table SET blob_col = '\\xAA\\xBB\\xCC'::BLOB")
        self.db.execute(f"COPY mock_table TO '{pq_path.as_posix()}' (FORMAT PARQUET)")

        self.config["global.audit_samples_limit"] = 3

        schema_path = generate_txt_audit_step(
            run_name, self.tmp_path, self.db, [pq_path], dag_id="build_daas_index_res12", config=self.config
        )
        samples_path = schema_path.parent / "audit_samples_build_daas_index_res12.txt"

        assert schema_path.exists() and schema_path.name == "audit_schema_build_daas_index_res12.txt"
        assert samples_path.exists() and samples_path.name == "audit_samples_build_daas_index_res12.txt"

        schema_content = schema_path.read_text(encoding="utf-8")
        assert "=== GEO ETL AUDIT REPORT (build_daas_index_res12) ===" in schema_content
        assert "TOTAL ROWS: 3" in schema_content
        assert "+-" in schema_content and "| Column Name" in schema_content

        samples_content = samples_path.read_text(encoding="utf-8")
        assert "=== GEO ETL SAMPLES REPORT (build_daas_index_res12) ===" in samples_content
        assert "Up to 3 Records" in samples_content
        assert "uuid_1" in samples_content and "uuid_2" in samples_content and "uuid_3" in samples_content
        assert "misc.cat" in samples_content and "c3" in samples_content
        assert "(4 items)" in samples_content and "<geom>" in samples_content
        assert "POLYGON" not in samples_content and "\\xAA" not in samples_content

        self.config["global.audit_fast_summarize_max_rows"] = 1
        meta_schema_path = generate_txt_audit_step(
            run_name, self.tmp_path, self.db, [pq_path], dag_id="build_daas_index_res12", config=self.config
        )
        assert "TOTAL ROWS: 3" in meta_schema_path.read_text(encoding="utf-8")

        with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-27\]"):
            generate_txt_audit_step(
                run_name,
                self.tmp_path,
                self.db,
                [run_dir / "missing_nonexistent.parquet"],
                dag_id="build_daas_index_res12",
                config=self.config,
            )

        fb_run_dir = self.tmp_path / "data" / "runs" / "ISO_20261001T000000_fb" / get_stage_dir_name(self.config, "enrich_gtfs_layer_res12")
        fb_run_dir.mkdir(parents=True, exist_ok=True)
        cfg_fb = StrictConfig(dict(self.config))
        cfg_fb["build_daas_index_res12.depends_on"] = ["enrich_gtfs_layer_res12"]
        cfg_fb["build_daas_index_res12.load_enrich_gtfs_layer_res12_current_run"] = False
        cfg_fb["build_daas_index_res12.fallback_enrich_gtfs_layer_res12_run_id"] = fb_run_dir.as_posix()
        fb_schema = generate_txt_audit_step(
            run_name, self.tmp_path, self.db, [pq_path], dag_id="build_daas_index_res12", config=cfg_fb
        )
        fb_txt = fb_schema.read_text(encoding="utf-8")
        assert "--- UPSTREAM DAG ROUTING ---" in fb_txt
        assert f"-> enrich_gtfs_layer_res12: FALLBACK ({fb_run_dir.as_posix()})" in fb_txt

        for k in (
            "build_daas_index_res12.fallback_enrich_gtfs_layer_res12_run_id",
            "build_daas_index_res12.fallback_enrich_gtfs_layer_res12_dir",
            "enrich_gtfs_layer_res12.fallback_dir",
        ):
            cfg_fb.pop(k, None)
        with pytest.raises(KeyError, match=r"\[REG-GEN-SRC-01\]"):
            generate_txt_audit_step(
                run_name, self.tmp_path, self.db, [pq_path], dag_id="build_daas_index_res12", config=cfg_fb
            )

        raw_dict_cfg = dict(self.config)
        raw_dict_cfg["build_daas_index_res12.depends_on"] = ["enrich_gtfs_layer_res12"]
        raw_dict_cfg.pop("build_daas_index_res12.load_enrich_gtfs_layer_res12_current_run", None)
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            generate_txt_audit_step(
                run_name, self.tmp_path, self.db, [pq_path], dag_id="build_daas_index_res12", config=raw_dict_cfg
            )

        cfg_bad_items = StrictConfig(dict(self.config))
        cfg_bad_items["global.audit_struct_array_max_items"] = 0
        with pytest.raises(ValueError, match=r"\[TOOL-AUDIT-00\]"):
            generate_txt_audit_step(
                run_name, self.tmp_path, self.db, [pq_path], dag_id="build_daas_index_res12", config=cfg_bad_items
            )

        cfg_bad_rows = StrictConfig(dict(self.config))
        cfg_bad_rows["global.audit_fast_summarize_max_rows"] = -1
        with pytest.raises(ValueError, match=r"\[TOOL-AUDIT-00\]"):
            generate_txt_audit_step(
                run_name, self.tmp_path, self.db, [pq_path], dag_id="build_daas_index_res12", config=cfg_bad_rows
            )

        cfg_bad_samples = StrictConfig(dict(self.config))
        cfg_bad_samples["global.audit_samples_limit"] = 0
        with pytest.raises(ValueError, match=r"\[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\].*global\.audit_samples_limit"):
            generate_txt_audit_step(
                run_name, self.tmp_path, self.db, [pq_path], dag_id="build_daas_index_res12", config=cfg_bad_samples
            )

        with pytest.raises(ValueError, match=r"\[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\].*global\.audit_fast_summarize_max_rows"):
            _build_fast_schema_rows(self.db, pq_path.as_posix(), max_summarize_rows=-1)

        with pytest.raises(ValueError, match=r"\[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\].*global\.audit_struct_array_max_items"):
            _flatten_value("misc.hierarchy", [{"a": 1}], "STRUCT(a INT)[]", max_items=0)

        with pytest.raises(ValueError, match=r"\[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\].*global\.audit_samples_limit"):
            _build_vertical_samples_table(self.db, pq_path.as_posix(), samples_limit=0)

        with pytest.raises(ValueError, match=r"\[TOOL-AUDIT-00\] \[GLOBAL-ARC-25\].*global\.audit_struct_array_max_items"):
            _build_vertical_samples_table(self.db, pq_path.as_posix(), samples_limit=1, max_struct_items=0)