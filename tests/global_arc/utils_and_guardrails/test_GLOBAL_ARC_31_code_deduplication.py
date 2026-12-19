# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_code_deduplication.py

import ast
import hashlib
import os
from pathlib import Path
import h3

from core.base_processor import BaseProcessor
from core.mixins.exp_validate_sandbox_and_publish.mixin_exp_sandbox_docker import ExpSandboxDockerMixin
from core.mixins.infra_build_valhalla_graph.mixin_infra_valhalla_docker import InfraValhallaDockerMixin
from core.parquet_contracts import ParquetContractValidator
from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.utils_logging_cli import (
    get_latest_doc_version as core_get_latest_doc_version,
    now_brussels as core_now_brussels,
    resolve_current_build_id as core_resolve_current_build_id,
    resolve_ssot_dir as core_resolve_ssot_dir,
)
from core.utils.utils_stats import format_ascii_table as core_format_ascii_table
from executors.base_executor import BaseExecutor
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tools.base_tool import (
    BaseCLITool,
    format_ascii_table,
    get_latest_doc_version,
    now_brussels,
    resolve_current_build_id,
    resolve_ssot_dir,
)


class TestGlobalArc31CodeDeduplication(BaseGeoETLTest):
    """[GLOBAL-ARC-31], [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Static Guardrails for UDFs, OOP bases, and subpackages."""

    def test_GLOBAL_ARC_31_code_deduplication_guardrails(self) -> None:
        assert not list(Path("core").glob("udfs_*.py")), "Root core/udfs_*.py must be moved into core/udfs/."
        assert not list(Path("core").glob("utils_*.py")), "Root core/utils_*.py must be moved into core/audit/ or core/utils/."

        mappings = ParquetContractValidator.get_semantic_filter_mappings()
        assert mappings.get("places_place") == "basic_category"
        assert mappings.get("buildings_building") == "subtype"

        udfs_tree = ast.parse(Path("core/udfs/udfs_spatial.py").read_text(encoding="utf-8"))
        for node in ast.walk(udfs_tree):
            if isinstance(node, ast.FunctionDef) and node.name == "register_core_spatial_udfs":
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "safe_register_udf":
                        has_arrow = any(
                            kw.arg == "type" and isinstance(kw.value, ast.Constant) and kw.value.value == "arrow"
                            for kw in sub.keywords
                        )
                        assert has_arrow, f"[GLOBAL-ARC-20] Non-arrow UDF at line {sub.lineno} in core/udfs/udfs_spatial.py"

        for folder in (Path("core"), Path("executors"), Path("tools")):
            for py_file in sorted(folder.rglob("*.py")):
                clean_code = read_code_without_comments(py_file)
                if py_file.name != "udfs_spatial.py":
                    assert ".create_function(" not in clean_code
                for dead_udf in (
                    "_h3_polygon_to_cells_udf",
                    "_h3_cells_to_multipolygon_wkb_udf",
                    "_h3_cell_to_res15_centroid_udf",
                    "_h3_cell_to_res15_centroid_arrow_udf",
                ):
                    assert dead_udf not in clean_code

        for logic_file in sorted(Path("core").glob("logic_*.py")):
            clean_code = read_code_without_comments(logic_file)
            assert "def process_resolutions_concurrently" not in clean_code
            assert "def _create_empty_relation_on" not in clean_code
            assert "def _describe_raw" not in clean_code
            assert "def _expand_nms_rings" not in clean_code
            assert "def _resolve_cfg_path" not in clean_code
            assert "DESCRIBE SELECT *" not in clean_code
            tree = ast.parse(logic_file.read_text(encoding="utf-8"), filename=logic_file.as_posix())
            bases = {b.id for n in ast.walk(tree) if isinstance(n, ast.ClassDef) for b in n.bases if isinstance(b, ast.Name)}
            assert bases & {"BaseProcessor", "BaseMapReduceProcessor"}

        for mixin_file in sorted(Path("core/mixins").rglob("*.py")):
            if mixin_file.name not in ("__init__.py", "mixin_relation_introspection.py"):
                assert "DESCRIBE SELECT *" not in read_code_without_comments(mixin_file)

        for exec_file in sorted(Path("executors").glob("exec_*.py")):
            clean_exec = read_code_without_comments(exec_file)
            assert "get_duckdb_connection(" not in clean_exec
            assert "self.managed_processor(" in clean_exec
            tree = ast.parse(exec_file.read_text(encoding="utf-8"), filename=exec_file.as_posix())
            bases = {b.id for n in ast.walk(tree) if isinstance(n, ast.ClassDef) for b in n.bases if isinstance(b, ast.Name)}
            assert "BaseExecutor" in bases

        register_core_spatial_udfs(self.db)
        sample_h3 = int(h3.latlng_to_cell(50.8123, 4.3512, 12), 16)
        for r in range(0, 13):
            expected = int(h3.cell_to_parent(hex(sample_h3)[2:], r), 16)
            got = self.db.execute(f"SELECT h3_to_parent_macro({sample_h3}::BIGINT, {r})").fetchone()
            assert got is not None and got[0] == expected
        for edge_sql in ("NULL::BIGINT", "0::BIGINT", "-1::BIGINT"):
            edge_got = self.db.execute(f"SELECT h3_to_parent_macro({edge_sql}, 8)").fetchone()
            assert edge_got is not None and edge_got[0] == 0

        for src_p in sorted(Path("core/sql").rglob("*.sql")) + sorted(Path("core").glob("logic_*.py")) + sorted(Path("core/mixins").rglob("*.py")):
            src_txt = read_code_without_comments(src_p, strip_sql_comments=(src_p.suffix == ".sql"))
            assert "h3_to_parent_udf(" not in src_txt, f"[GLOBAL-ARC-49] Forbidden h3_to_parent_udf() in {src_p.as_posix()}"

        daas_code = read_code_without_comments(Path("core/logic_build_daas_index_res12.py"))
        assert "h3_latlng_to_cell_udf(" in daas_code and "h3_to_parent_udf(" not in daas_code

        for iso_exec in (
            Path("executors/exec_infra_build_isochrones_res9.py"),
            Path("executors/exec_infra_build_transit_isochrones.py"),
        ):
            iso_code = read_code_without_comments(iso_exec)
            assert "self.resolve_optional_overture_v3_routing_path(" in iso_code
            assert "resolve_active_overture_release(" not in iso_code

        for tool_path in (
            Path("tools/migrate_infra_layout.py"),
            Path("tools/mixins/build_transit_baseline/mixin_infra_cache_purge.py"),
        ):
            t_code = read_code_without_comments(tool_path)
            assert "def _atomic_write_json" not in t_code
            assert "def _sha256_file" not in t_code
        for mig_mixin in sorted(Path("tools/mixins/migrate_infra_layout").glob("mixin_*.py")):
            assert "._atomic_write_json(" not in read_code_without_comments(mig_mixin)

        for docker_mixin in (Path("core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_docker.py"), Path("core/mixins/infra_build_valhalla_graph/mixin_infra_valhalla_docker.py")):
            dm_code = read_code_without_comments(docker_mixin)
            assert "BaseProcessor.resolve_dood_host_path(" in dm_code and 'os.environ.get("HOST_PWD"' not in dm_code

        proc = BaseProcessor(self.db, config=self.config)
        self.given_table("raw_wkb_sample", {"id": "VARCHAR", "geometry": "BLOB"}, [])
        desc, geom_wgs, geom_m, h3_r9 = proc.describe_raw_geom_expr("raw_wkb_sample")
        assert desc["geometry"].upper() == "BLOB"
        assert geom_wgs == "ST_GeomFromWKB(geometry)"
        assert f"ST_Transform(ST_GeomFromWKB(geometry), 'OGC:CRS84', '{proc.metric_crs}', true)" == geom_m
        assert "h3_latlng_to_cell_udf(" in h3_r9 and ", 9)" in h3_r9

        self.given_table("tmp_empty_masses", {"cell_h3": "BIGINT"}, [])
        assert proc.expand_nms_ring_pairs("tmp_empty_masses", 1, 1) == 0
        self.assert_count("tmp_ring3_expansion_pairs", 0)
        self.assert_count("tmp_nms_k3_pairs", 0)

        sample_r9 = int(h3.latlng_to_cell(50.8123, 4.3512, 9), 16)
        self.given_table("tmp_nonempty_masses", {"cell_h3": "BIGINT"}, [{"cell_h3": sample_r9}])
        n_pairs = proc.expand_nms_ring_pairs("tmp_nonempty_masses", 1, 1, arrow_reg_name="tmp_test_ring_arrow")
        assert n_pairs > 0
        self.assert_count("tmp_ring3_expansion_pairs", n_pairs)
        nms_cnt = int((self.db.execute("SELECT COUNT(*) FROM tmp_nms_k3_pairs").fetchone() or (0,))[0])
        assert nms_cnt > 0

        ov_base = self.tmp_path / "ov_base"
        ov_cfg = dict(self.config)
        ov_cfg["global.overture_base_dir"] = ov_base.as_posix()
        ov_cfg["global.overture_manifest_path"] = (ov_base / "overture_manifest.json").as_posix()
        ov_cfg["global.overture_release"] = "active"
        ov_cfg["global.overture_source_dataset"] = "belgium"
        ov_cfg["global.active_toi"] = "brussels"
        exec_inst = BaseExecutor(ov_cfg, self.tmp_path / "run_exec", "infra_build_isochrones_res9", {})
        assert exec_inst.resolve_optional_overture_v3_routing_path() is None

        ov_cfg["global.overture_release"] = "2026-11-18.0"
        orig_pq = ov_base / "2026-11-18.0" / "belgium" / "derived" / "routing" / "ov_origins_res11.parquet"
        orig_pq.parent.mkdir(parents=True, exist_ok=True)
        orig_pq.write_bytes(b"PAR1")
        assert exec_inst.resolve_optional_overture_v3_routing_path() == orig_pq

        json_target = self.tmp_path / "sub" / "doc.json"
        BaseCLITool.atomic_write_json(json_target, {"b": 2, "a": 1})
        assert json_target.read_text(encoding="utf-8") == '{\n  "a": 1,\n  "b": 2\n}\n'
        assert BaseCLITool.sha256_file(json_target) == hashlib.sha256(json_target.read_bytes()).hexdigest()
        assert not list(json_target.parent.glob("*.tmp.*"))
        txt_target = self.tmp_path / "sub" / "note.txt"
        BaseCLITool.atomic_write_text(txt_target, "ok\n")
        assert txt_target.read_text(encoding="utf-8") == "ok\n"

        root_d = self.tmp_path / "cfg_root"
        assert BaseProcessor.resolve_cfg_path("config/a.csv", root_d) == root_d / "config/a.csv"
        assert BaseProcessor.resolve_cfg_path(" '/abs/b.csv' ", root_d) == Path("/abs/b.csv")
        assert proc._resolve_cfg_path('"rel/c.yaml"', root_d) == root_d / "rel/c.yaml"
        in_cwd = Path.cwd().resolve() / "config" / "ini" / "global_dags.ini"
        out_cwd = self.tmp_path.resolve() / "outside.dat"
        prev_host_pwd = os.environ.get("HOST_PWD")
        try:
            os.environ.pop("HOST_PWD", None)
            assert BaseProcessor.resolve_dood_host_path(in_cwd) == in_cwd.as_posix()
            assert ExpSandboxDockerMixin.resolve_dood_host_path(in_cwd) == in_cwd.as_posix()
            assert InfraValhallaDockerMixin.resolve_dood_host_path(in_cwd) == in_cwd.as_posix()
            os.environ["HOST_PWD"] = "/host/workspace"
            expected_host = "/host/workspace/config/ini/global_dags.ini"
            assert BaseProcessor.resolve_dood_host_path(in_cwd) == expected_host
            assert ExpSandboxDockerMixin.resolve_dood_host_path(in_cwd) == expected_host
            assert InfraValhallaDockerMixin.resolve_dood_host_path(in_cwd) == expected_host
            assert BaseProcessor.resolve_dood_host_path(out_cwd) == out_cwd.as_posix()
        finally:
            if prev_host_pwd is None: os.environ.pop("HOST_PWD", None)
            else: os.environ["HOST_PWD"] = prev_host_pwd

        bt_tree = ast.parse(Path("tools/base_tool.py").read_text(encoding="utf-8"), filename="tools/base_tool.py")
        bt_core_imps = [
            (n.module if isinstance(n, ast.ImportFrom) else a.name)
            for n in ast.walk(bt_tree)
            for a in (n.names if isinstance(n, ast.Import) else ([ast.alias(name=n.module or "")] if isinstance(n, ast.ImportFrom) else []))
            if (n.module or "" if isinstance(n, ast.ImportFrom) else a.name).split(".", 1)[0] == "core"
        ]
        assert not bt_core_imps, f"[GLOBAL-ARC-31] tools/base_tool.py must not import core.*: {bt_core_imps}"
        assert now_brussels(1700000000.0) == core_now_brussels(1700000000.0)
        assert format_ascii_table(("A", "B"), [("1", "xy")]) == core_format_ascii_table(("A", "B"), [("1", "xy")])
        assert get_latest_doc_version(self.tmp_path / "missing_docs") == core_get_latest_doc_version(self.tmp_path / "missing_docs") == "v0.00"
        assert get_latest_doc_version(Path("docs")) == core_get_latest_doc_version(Path("docs"))
        assert resolve_ssot_dir(Path(".")) == core_resolve_ssot_dir(Path("."))
        b_dir = self.tmp_path / "batch_plan_test"
        b_dir.mkdir(parents=True, exist_ok=True)
        (b_dir / "batch_plan.yaml").write_text("build_id: b999-lot99.1\n", encoding="utf-8")
        prev_bid = os.environ.get("GEO_ETL_BUILD_ID")
        try:
            os.environ.pop("GEO_ETL_BUILD_ID", None)
            assert resolve_current_build_id(self.tmp_path, batch_dir=b_dir) == core_resolve_current_build_id(self.tmp_path, batch_dir=b_dir) == "b999-lot99.1"
            os.environ["GEO_ETL_BUILD_ID"] = "b777-lot77.0"
            assert resolve_current_build_id(self.tmp_path, batch_dir=b_dir) == core_resolve_current_build_id(self.tmp_path, batch_dir=b_dir) == "b777-lot77.0"
        finally:
            if prev_bid is None: os.environ.pop("GEO_ETL_BUILD_ID", None)
            else: os.environ["GEO_ETL_BUILD_ID"] = prev_bid
