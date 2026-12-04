# tests/global_arc/scale_up/test_GLOBAL_ARC_43_parquet_writer_throttling.py

import ast
import json
from pathlib import Path
import re
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import h3
import pyarrow.parquet as pq
import pytest

from config.settings import load_config
from core.logic_route_valhalla_sparse_res11 import RouteValhallaSparseRes11Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import list_h3_res6_partitions
from executors.base_executor import BaseExecutor
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc43ParquetWriterThrottling(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-43] Verifies ZSTD/ROW_GROUP_SIZE throttling, O(1) ParquetWriter merge & Stage 35 H3 Res 6 Wave Streaming."""

    def test_GLOBAL_ARC_43_parquet_writer_throttling(self) -> None:
        copy_format_re = re.compile(r"\(([^()]*\bFORMAT\s+PARQUET[^()]*)\)", re.IGNORECASE | re.DOTALL)
        bad_m = copy_format_re.search("COPY my_tbl TO 'x.parquet' (COMPRESSION 'ZSTD', FORMAT PARQUET)")
        assert bad_m is not None and "ROW_GROUP_SIZE" not in bad_m.group(1).upper()

        py_files = sorted(Path("core").rglob("*.py")) + sorted(Path("executors").rglob("*.py")) + sorted(Path("tools").rglob("*.py"))
        prod_files = py_files + sorted(Path("core/sql").rglob("*.sql"))
        violations: List[str] = []
        matched_copies = 0
        for src_file in prod_files:
            clean_code = read_code_without_comments(src_file, strip_sql_comments=True)
            for match in copy_format_re.finditer(clean_code):
                matched_copies += 1
                opts = match.group(1)
                if ("ROW_GROUP_SIZE" not in opts.upper() and "{rg_clause}" not in opts) or "ZSTD" not in opts.upper():
                    line_no = clean_code[:match.start()].count("\n") + 1
                    violations.append(f"{src_file.as_posix()}:{line_no}: Parquet COPY missing ROW_GROUP_SIZE or ZSTD")
        assert matched_copies >= 5

        pq_rg_required = {"core/utils/execution/exec_batch_runner.py", "tools/build_valhalla_isochrones.py"}
        pq_writes, pq_writers = 0, 0
        for py_file in py_files:
            rel = py_file.as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "pq":
                    kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                    comp_val = kw_map.get("compression")
                    is_zstd = isinstance(comp_val, ast.Constant) and isinstance(comp_val.value, str) and comp_val.value.upper() == "ZSTD"
                    if node.func.attr == "write_table":
                        pq_writes += 1
                        if not is_zstd:
                            violations.append(f"{rel}:{node.lineno}: pq.write_table() missing compression='ZSTD'")
                        if rel in pq_rg_required and "row_group_size" not in kw_map:
                            violations.append(f"{rel}:{node.lineno}: pq.write_table() missing row_group_size=")
                    elif node.func.attr == "ParquetWriter":
                        pq_writers += 1
                        if not is_zstd:
                            violations.append(f"{rel}:{node.lineno}: pq.ParquetWriter() missing compression='ZSTD'")
        assert pq_writes >= 6 and pq_writers >= 1

        iso_exp_path = Path("tools/mixins/build_valhalla_isochrones/mixin_iso_exporter.py")
        iso_exp_code = read_code_without_comments(iso_exp_path) if iso_exp_path.exists() else ""
        for stage_id in self.get_spec_perimeters("GLOBAL-ARC-43"):
            exec_file, logic_file = Path(f"executors/exec_{stage_id}.py"), Path(f"core/logic_{stage_id}.py")
            exec_code = read_code_without_comments(exec_file) if exec_file.exists() else ""
            logic_code = read_code_without_comments(logic_file, strip_sql_comments=True) if logic_file.exists() else ""
            delegated_ok = "ValhallaIsochronesTool" in logic_code and "ROW_GROUP_SIZE" in iso_exp_code
            if "strict_row_group=True" not in exec_code and "ROW_GROUP_SIZE" not in logic_code and not delegated_ok:
                violations.append(f"{stage_id}: missing strict_row_group=True or ROW_GROUP_SIZE")
        if violations:
            pytest.fail("[GLOBAL-ARC-43] Parquet Writer Throttling violation:\n  - " + "\n  - ".join(violations))

        # 1. Prod config checks: [GLOBAL-ARC-42] 72GB/3GB co-resident cap & Stage 35 h3_res6_wave_size=128
        prod_cfg = load_config("ini", override_dir_name=None)
        va_prof = json.loads(prod_cfg["engine.profiles.very_aggressive"]) if isinstance(prod_cfg["engine.profiles.very_aggressive"], str) else prod_cfg["engine.profiles.very_aggressive"]
        assert va_prof["max_memory_global"] == "72GB" and va_prof["max_memory_per_thread"] == "3GB"
        assert int(va_prof["io_max_workers"]) == 128 and int(va_prof["spatial_batch_size_io"]) == 500
        assert int(prod_cfg["route_valhalla_sparse_res11.h3_res6_wave_size"]) == 128

        # 2. Functional test: ExportAndAuditMixin.export_and_validate(..., presorted_chunks_dir=...)
        sparse_contract = ParquetContractValidator.get_sparse_edges_res11_contract()
        c_low, c_high = sorted([int(h3.latlng_to_cell(50.8503, 4.3517, 11), 16), int(h3.latlng_to_cell(50.9500, 4.5500, 11), 16)])
        ok_dir = self.tmp_path / "presorted_ok"
        self.given_parquet("t_ok0", sparse_contract, [{"origin_res11": c_low, "target_res11": c_low + 1, "mode": "'pedestrian'", "travel_time_sec": 60, "network_dist_m": 100, "is_short_circuit_d0": False}], filename="presorted_ok/chunk_0000.parquet")
        self.given_parquet("t_ok1", sparse_contract, [{"origin_res11": c_high, "target_res11": c_high + 1, "mode": "'auto'", "travel_time_sec": 120, "network_dist_m": 500, "is_short_circuit_d0": False}], filename="presorted_ok/chunk_0001.parquet")
        run_dir = self.tmp_path / "run_merge"
        exp_cfg = dict(self.config)
        exp_cfg["global.export_parquet"] = True
        ex = BaseExecutor(exp_cfg, run_dir, "route_valhalla_sparse_res11", {})
        out_ok = self.tmp_path / "merged_ok.parquet"
        cnt_ok = ex.export_and_validate(self.db, "unused_tbl", out_ok, sparse_contract, order_by="origin_res11, target_res11, mode", presorted_chunks_dir=ok_dir)
        assert cnt_ok == 2
        meta_ok = pq.read_metadata(out_ok)
        assert meta_ok.num_rows == 2 and meta_ok.row_group(0).column(0).compression.upper() == "ZSTD"

        bad_dir = self.tmp_path / "presorted_bad"
        self.given_parquet("t_bad0", sparse_contract, [{"origin_res11": c_high, "target_res11": c_high + 1, "mode": "'auto'", "travel_time_sec": 120, "network_dist_m": 500, "is_short_circuit_d0": False}], filename="presorted_bad/chunk_0000.parquet")
        self.given_parquet("t_bad1", sparse_contract, [{"origin_res11": c_low, "target_res11": c_low + 1, "mode": "'pedestrian'", "travel_time_sec": 60, "network_dist_m": 100, "is_short_circuit_d0": False}], filename="presorted_bad/chunk_0001.parquet")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
            ex.export_and_validate(self.db, "unused_tbl", self.tmp_path / "merged_bad.parquet", sparse_contract, order_by="origin_res11, target_res11, mode", presorted_chunks_dir=bad_dir)

        # 3. Functional test: Stage 35 Wave Streaming parity (h3_res6_wave_size=1 vs 128) + atomic cache upsert
        o1, o2 = int(h3.latlng_to_cell(50.8503, 4.3517, 11), 16), int(h3.latlng_to_cell(50.9500, 4.5500, 11), 16)
        t1, t2 = int(h3.latlng_to_cell(50.8515, 4.3530, 11), 16), int(h3.latlng_to_cell(50.9512, 4.5515, 11), 16)
        assert h3.cell_to_parent(f"{o1:x}", 6) != h3.cell_to_parent(f"{o2:x}", 6)
        orig_rows = [
            {"origin_res11": o1, "h3_res9": int(h3.cell_to_parent(f"{o1:x}", 9), 16), "h3_res8": int(h3.cell_to_parent(f"{o1:x}", 8), 16), "x_3812": 3920000.0, "y_3812": 3085000.0, "lon": 4.3517, "lat": 50.8503},
            {"origin_res11": o2, "h3_res9": int(h3.cell_to_parent(f"{o2:x}", 9), 16), "h3_res8": int(h3.cell_to_parent(f"{o2:x}", 8), 16), "x_3812": 3934000.0, "y_3812": 3096000.0, "lon": 4.5500, "lat": 50.9500},
        ]
        tgt_rows = [
            {"entity_id": "'e1'", "tuple_slug": "'stop_stib__stop_bus'", "target_res11": t1, "x_3812": 3920150.0, "y_3812": 3085150.0, "lon": 4.3530, "lat": 50.8515},
            {"entity_id": "'e2'", "tuple_slug": "'stop_stib__stop_bus'", "target_res11": t2, "x_3812": 3934150.0, "y_3812": 3096150.0, "lon": 4.5515, "lat": 50.9512},
        ]
        self.given_table("t35_orig", ParquetContractValidator.get_origins_res11_contract(), orig_rows)
        self.given_table("t35_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract(), tgt_rows)

        results: Dict[int, Any] = {}
        eff_rows: Dict[int, List[Any]] = {}
        for w_sz in (1, 128):
            self.db.execute("DROP VIEW IF EXISTS tmp_empty_35_t0d; DROP VIEW IF EXISTS tmp_empty_35_t1d; DROP VIEW IF EXISTS tmp_empty_35_t2d_s1; DROP VIEW IF EXISTS tmp_empty_35_t2d_sn")
            cfg = dict(self.config)
            cfg["route_valhalla_sparse_res11.h3_res6_wave_size"] = w_sz
            cfg["route_valhalla_sparse_res11.use_valhalla_cache"] = True
            cfg["route_valhalla_sparse_res11.use_isochrones_prefilter"] = False
            cfg["route_valhalla_sparse_res11.export_ascii_reports"] = True
            cfg["global.valhalla_cache_dir"] = str(self.tmp_path / f"vcache_w{w_sz}")
            rep_dir = self.tmp_path / f"rep_w{w_sz}"
            mock_sess = MagicMock()
            mock_sess.post.side_effect = lambda *_a, **kw: MagicMock(
                status_code=200,
                json=MagicMock(return_value={"sources_to_targets": [[{"from_index": i, "to_index": j, "time": 90, "distance": 0.2} for j in range(len(kw["json"]["targets"]))] for i in range(len(kw["json"]["sources"]))]}),
            )
            with patch("core.utils.execution.exec_batch_runner.get_thread_valhalla_session", return_value=mock_sess), \
                 patch("core.logic_route_valhalla_sparse_res11.get_thread_valhalla_session", return_value=mock_sess), \
                 patch("core.logic_route_valhalla_sparse_res11.resolve_valhalla_cache_paths", return_value={"fingerprint": "testfp1234", "tiles_hash": "testfp1234", "cache_layout": "h3_res6_v1", "cache_dir": self.tmp_path / f"vcache_w{w_sz}", "edges_res11_dir": self.tmp_path / f"vcache_w{w_sz}" / "edges_res11_cache", "manifest_path": self.tmp_path / f"vcache_w{w_sz}" / "cache_manifest.json", "manifest": {"gtfs_bundle_hash": "gtfs_test"}}):
                proc = RouteValhallaSparseRes11Processor(self.db, cfg)
                try:
                    proc.process_sparse_valhalla_res11("t35_orig", "t35_t0d", None, None, None, f"out_s35_w{w_sz}", reports_out_dir=rep_dir)
                    assert proc.presorted_chunks_dir is not None
                    results[w_sz] = self.db.execute(f"SELECT * FROM out_s35_w{w_sz} ORDER BY origin_res11, target_res11, mode").fetchall()
                finally:
                    proc.cleanup()
            parts = list_h3_res6_partitions(self.tmp_path / f"vcache_w{w_sz}" / "edges_res11_cache")
            assert len(parts) == 2
            eff_rows[w_sz] = self.db.execute(
                f"SELECT * FROM read_parquet('{(rep_dir / 'reports' / 'audit_valhalla_sparse_efficiency.parquet').as_posix()}') ORDER BY mode ASC"
            ).fetchall()
        assert len(results[1]) > 0 and results[1] == results[128]
        assert eff_rows[1] == eff_rows[128]
