# tests/global_arc/scale_up/test_GLOBAL_ARC_43_parquet_writer_throttling.py

import ast
import json
from pathlib import Path
import re
from typing import Any, Dict, List
import h3
import pyarrow.parquet as pq
import pytest

from config.settings import load_config
from core.logic_backprop_tt_edges_res12 import BackpropTtEdgesRes12Processor
from core.parquet_contracts import ParquetContractValidator
from executors.base_executor import BaseExecutor
from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc43ParquetWriterThrottling(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-43] Verifies ZSTD/ROW_GROUP_SIZE throttling, O(1) ParquetWriter merge & Stage 37 H3 Res 6 Wave Streaming."""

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

        pq_rg_required = {"core/utils/execution/exec_batch_runner.py", "core/logic_infra_build_isochrones_res9.py"}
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

        iso_exp_path = Path("core/mixins/infra_build_isochrones_res9/mixin_iso_exporter.py")
        iso_exp_code = read_code_without_comments(iso_exp_path) if iso_exp_path.exists() else ""
        for stage_id in self.get_spec_perimeters("GLOBAL-ARC-43"):
            exec_file, logic_file = Path(f"executors/exec_{stage_id}.py"), Path(f"core/logic_{stage_id}.py")
            exec_code = read_code_without_comments(exec_file) if exec_file.exists() else ""
            logic_code = read_code_without_comments(logic_file, strip_sql_comments=True) if logic_file.exists() else ""
            delegated_ok = ("ValhallaIsochronesTool" in logic_code or "execute_valhalla_isochrones" in logic_code) and "ROW_GROUP_SIZE" in iso_exp_code
            if "strict_row_group=True" not in exec_code and "ROW_GROUP_SIZE" not in logic_code and not delegated_ok:
                violations.append(f"{stage_id}: missing strict_row_group=True or ROW_GROUP_SIZE")
        if violations:
            pytest.fail("[GLOBAL-ARC-43] Parquet Writer Throttling violation:\n  - " + "\n  - ".join(violations))

        # 1. Prod config checks: [GLOBAL-ARC-42] 72GB/3GB co-resident cap & Stage 37 h3_res6_wave_size=256
        prod_cfg = load_config("ini", override_dir_name=None)
        va_prof = json.loads(prod_cfg["engine.profiles.very_aggressive"]) if isinstance(prod_cfg["engine.profiles.very_aggressive"], str) else prod_cfg["engine.profiles.very_aggressive"]
        assert va_prof["max_memory_global"] == "72GB" and va_prof["max_memory_per_thread"] == "3GB"
        assert int(va_prof["io_max_workers"]) == 128 and int(va_prof["spatial_batch_size_io"]) == 500
        assert int(prod_cfg["backprop_tt_edges_res12.h3_res6_wave_size"]) == 256

        # 2. Functional test: ExportAndAuditMixin.export_and_validate(..., presorted_chunks_dir=...)
        sparse_contract = ParquetContractValidator.get_valhalla_edges_res11_cache_contract()
        c_low, c_high = sorted([int(h3.latlng_to_cell(50.8503, 4.3517, 11), 16), int(h3.latlng_to_cell(50.9500, 4.5500, 11), 16)])
        ok_dir = self.tmp_path / "presorted_ok"
        self.given_parquet("t_ok0", sparse_contract, [{"origin_res11": c_low, "target_res11": c_low + 1, "mode": "'pedestrian'", "travel_time_sec": 60, "network_dist_m": 100}], filename="presorted_ok/chunk_0000.parquet")
        self.given_parquet("t_ok1", sparse_contract, [{"origin_res11": c_high, "target_res11": c_high + 1, "mode": "'auto'", "travel_time_sec": 120, "network_dist_m": 500}], filename="presorted_ok/chunk_0001.parquet")
        run_dir = self.tmp_path / "run_merge"
        exp_cfg = dict(self.config)
        exp_cfg["global.export_parquet"] = True
        ex = BaseExecutor(exp_cfg, run_dir, "backprop_tt_edges_res12", {})
        out_ok = self.tmp_path / "merged_ok.parquet"
        cnt_ok = ex.export_and_validate(self.db, "unused_tbl", out_ok, sparse_contract, order_by="origin_res11, target_res11, mode", presorted_chunks_dir=ok_dir)
        assert cnt_ok == 2
        meta_ok = pq.read_metadata(out_ok)
        assert meta_ok.num_rows == 2 and meta_ok.row_group(0).column(0).compression.upper() == "ZSTD"

        prev_cfg_row = self.db.execute("SELECT current_setting('preserve_insertion_order'), current_setting('threads')").fetchone()
        prev_pio = str(prev_cfg_row[0]).lower() == "true" if prev_cfg_row else True
        prev_thr = int(prev_cfg_row[1]) if prev_cfg_row else 1
        try:
            self.db.execute("PRAGMA preserve_insertion_order=false")
            self.db.execute("PRAGMA threads=4")
            multi_chunks = [
                self.given_parquet(
                    f"t_mrg_{ci}",
                    sparse_contract,
                    [
                        {
                            "origin_res11": c_low + ci * 10 + ri,
                            "target_res11": c_low + ci * 10 + ri + 1,
                            "mode": "'pedestrian'" if ri % 2 == 0 else "'auto'",
                            "travel_time_sec": 30 + ci * 10 + ri,
                            "network_dist_m": 100 + ci * 50 + ri,
                        }
                        for ri in range(3)
                    ],
                    filename=f"presorted_multi/chunk_{ci:04d}.parquet",
                )
                for ci in range(3)
            ]
            out_ddb, out_pa = self.tmp_path / "merged_multi_ddb.parquet", self.tmp_path / "merged_multi_pa.parquet"
            assert ex._stream_merge_presorted_chunks(multi_chunks, out_ddb, 2, conn=self.db) == 9
            pio_after_ok = self.db.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
            assert pio_after_ok is not None and str(pio_after_ok[0]).lower() == "false"
            assert ex._stream_merge_presorted_chunks(multi_chunks, out_pa, 2, conn=None) == 9
            meta_ddb = pq.read_metadata(out_ddb)
            assert meta_ddb.num_rows == 9 and meta_ddb.num_row_groups > 1
            assert all(meta_ddb.row_group(i).column(0).compression.upper() == "ZSTD" for i in range(meta_ddb.num_row_groups))
            assert ParquetContractValidator.validate_file(self.db, out_ddb, sparse_contract, require_misc=False)
            assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT * FROM read_parquet('{out_ddb.as_posix()}') EXCEPT SELECT * FROM read_parquet('{out_pa.as_posix()}'))").fetchone() == (0,)
            assert self.db.execute(f"SELECT COUNT(*) FROM (SELECT * FROM read_parquet('{out_pa.as_posix()}') EXCEPT SELECT * FROM read_parquet('{out_ddb.as_posix()}'))").fetchone() == (0,)
            assert pq.read_table(out_ddb).to_pylist() == pq.read_table(out_pa).to_pylist()

            # Error path: preserve_insertion_order=false must still be restored and tmp file cleaned up
            missing_out = self.tmp_path / "no_such_dir" / "merged_err.parquet"
            with pytest.raises(RuntimeError, match=r"\[GLOBAL-ARC-43\]"):
                ex._stream_merge_presorted_chunks(multi_chunks, missing_out, 2, conn=self.db)
            pio_after_err = self.db.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
            assert pio_after_err is not None and str(pio_after_err[0]).lower() == "false"
            assert not missing_out.with_suffix(".tmp.parquet").exists()

            # Heterogeneous schema fallback (SMALLINT vs INTEGER) & empty total_rows == 0 fallback
            alt_tt = "INTEGER" if sparse_contract["travel_time_sec"].upper() == "SMALLINT" else "SMALLINT"
            het_c0 = self.given_parquet("t_het0", sparse_contract, [{"origin_res11": c_low, "target_res11": c_low + 1, "mode": "'pedestrian'", "travel_time_sec": 60, "network_dist_m": 100}], filename="presorted_het/chunk_0000.parquet")
            het_c1 = self.given_parquet("t_het1", {**sparse_contract, "travel_time_sec": alt_tt}, [{"origin_res11": c_high, "target_res11": c_high + 1, "mode": "'auto'", "travel_time_sec": f"120::{alt_tt}", "network_dist_m": 500}], filename="presorted_het/chunk_0001.parquet")
            assert not pq.read_schema(het_c0).equals(pq.read_schema(het_c1), check_metadata=False)
            out_het = self.tmp_path / "merged_het.parquet"
            assert ex._stream_merge_presorted_chunks([het_c0, het_c1], out_het, 2, conn=self.db) == 2
            assert ParquetContractValidator.validate_file(self.db, out_het, sparse_contract, require_misc=False)
            assert pq.read_metadata(out_het).row_group(0).column(0).compression.upper() == "ZSTD"

            emp_c0 = self.given_parquet("t_emp0", sparse_contract, [], filename="presorted_emp/chunk_0000.parquet")
            out_emp = self.tmp_path / "merged_emp.parquet"
            assert ex._stream_merge_presorted_chunks([emp_c0], out_emp, 2, conn=self.db) == 0
            assert pq.read_metadata(out_emp).num_rows == 0 and ParquetContractValidator.validate_file(self.db, out_emp, sparse_contract, require_misc=False)

            bad_dir = self.tmp_path / "presorted_bad"
            self.given_parquet("t_bad0", sparse_contract, [{"origin_res11": c_high, "target_res11": c_high + 1, "mode": "'auto'", "travel_time_sec": 120, "network_dist_m": 500}], filename="presorted_bad/chunk_0000.parquet")
            self.given_parquet("t_bad1", sparse_contract, [{"origin_res11": c_low, "target_res11": c_low + 1, "mode": "'pedestrian'", "travel_time_sec": 60, "network_dist_m": 100}], filename="presorted_bad/chunk_0001.parquet")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
                ex.export_and_validate(self.db, "unused_tbl", self.tmp_path / "merged_bad.parquet", sparse_contract, order_by="origin_res11, target_res11, mode", presorted_chunks_dir=bad_dir)
            pio_after_bad = self.db.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
            assert pio_after_bad is not None and str(pio_after_bad[0]).lower() == "false"
        finally:
            self.db.execute(f"PRAGMA preserve_insertion_order={'true' if prev_pio else 'false'}")
            self.db.execute(f"PRAGMA threads={prev_thr}")

        # 3. Functional test: Stage 37 Wave Streaming parity (h3_res6_wave_size=1 vs 256) + ZSTD chunks
        o1, o2 = int(h3.latlng_to_cell(50.8503, 4.3517, 11), 16), int(h3.latlng_to_cell(50.9500, 4.5500, 11), 16)
        t1, t2 = int(h3.latlng_to_cell(50.8515, 4.3530, 11), 16), int(h3.latlng_to_cell(50.9512, 4.5515, 11), 16)
        c12_1 = int(h3.cell_to_children(f"{o1:x}", 12)[0], 16)
        c12_2 = int(h3.cell_to_children(f"{o2:x}", 12)[0], 16)
        assert h3.cell_to_parent(f"{o1:x}", 6) != h3.cell_to_parent(f"{o2:x}", 6)
        orig_rows = [
            {"origin_res11": o1, "h3_res9": int(h3.cell_to_parent(f"{o1:x}", 9), 16), "h3_res8": int(h3.cell_to_parent(f"{o1:x}", 8), 16), "x_3812": 3920000.0, "y_3812": 3085000.0, "lon": 4.3517, "lat": 50.8503},
            {"origin_res11": o2, "h3_res9": int(h3.cell_to_parent(f"{o2:x}", 9), 16), "h3_res8": int(h3.cell_to_parent(f"{o2:x}", 8), 16), "x_3812": 3934000.0, "y_3812": 3096000.0, "lon": 4.5500, "lat": 50.9500},
        ]
        omap_rows = [
            {"h3_res12": c12_1, "origin_res11": o1, "h3_res9": int(h3.cell_to_parent(f"{o1:x}", 9), 16), "h3_res8": int(h3.cell_to_parent(f"{o1:x}", 8), 16)},
            {"h3_res12": c12_2, "origin_res11": o2, "h3_res9": int(h3.cell_to_parent(f"{o2:x}", 9), 16), "h3_res8": int(h3.cell_to_parent(f"{o2:x}", 8), 16)},
        ]
        tgt_rows = [
            {"entity_id": "'e1'", "tuple_slug": "'stop_stib__stop_bus'", "target_res11": t1, "target_res12": int(h3.cell_to_children(f"{t1:x}", 12)[0], 16), "x_3812": 3920150.0, "y_3812": 3085150.0, "lon": 4.3530, "lat": 50.8515},
            {"entity_id": "'e2'", "tuple_slug": "'stop_stib__stop_bus'", "target_res11": t2, "target_res12": int(h3.cell_to_children(f"{t2:x}", 12)[0], 16), "x_3812": 3934150.0, "y_3812": 3096150.0, "lon": 4.5515, "lat": 50.9512},
        ]
        sp_rows = [
            {"origin_res11": o1, "target_res11": t1, "mode": "'pedestrian'", "travel_time_sec": 90, "network_dist_m": 200},
            {"origin_res11": o2, "target_res11": t2, "mode": "'pedestrian'", "travel_time_sec": 90, "network_dist_m": 200},
        ]
        v3 = ParquetContractValidator()
        self.given_table("t37_orig", v3.get_contract("ov_origins_res11"), orig_rows)
        self.given_table("t37_omap", v3.get_contract("ov_origin_res12_to_res11_map"), omap_rows)
        self.given_table("t37_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract(), tgt_rows)
        self.given_table("t37_sp", sparse_contract, sp_rows)

        results: Dict[int, Any] = {}
        for w_sz in (1, 256):
            cfg = dict(self.config, **{"backprop_tt_edges_res12.h3_res6_wave_size": w_sz, "backprop_tt_edges_res12.export_ascii_reports": True})
            rep_dir = self.tmp_path / f"rep_w{w_sz}"
            proc = BackpropTtEdgesRes12Processor(self.db, cfg)
            try:
                proc.process_backprop_edges_res12("t37_orig", "t37_omap", "t37_t0d", None, None, None, "t37_sp", None, f"out_s37_w{w_sz}", reports_out_dir=rep_dir)
                assert proc.presorted_chunks_dir is not None
                chunks = sorted(proc.presorted_chunks_dir.glob("*.parquet"))
                assert len(chunks) == (2 if w_sz == 1 else 1)
                assert all(pq.read_metadata(p).row_group(0).column(0).compression.upper() == "ZSTD" for p in chunks)
                results[w_sz] = self.db.execute(f"SELECT * FROM out_s37_w{w_sz} ORDER BY origin_res12, target_res12, mode").fetchall()
            finally:
                proc.cleanup()
                for vn in ("tmp_empty_37_t1d", "tmp_empty_37_t2d_s1", "tmp_empty_37_t2d_sn", "tmp_empty_37_macro"):
                    self.db.execute(f"DROP VIEW IF EXISTS {vn}")
        assert len(results[1]) > 0 and results[1] == results[256]
