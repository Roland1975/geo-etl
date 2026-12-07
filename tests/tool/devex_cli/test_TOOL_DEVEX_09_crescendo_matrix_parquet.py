# tests/tool/devex_cli/test_TOOL_DEVEX_09_crescendo_matrix_parquet.py

import json
from pathlib import Path
import subprocess
import sys
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from core.parquet_contracts import ParquetContractValidator
from core.utils.logging.crescendo_matrix_store import (
    _CRESCENDO_MATRIX_SCHEMA,
    build_default_crescendo_cells,
    reconcile_crescendo_matrix_from_runs,
    render_crescendo_markdown_report,
    upsert_crescendo_matrix_atomic,
)
from core.utils.logging.metrics_registry_sink import _RUN_METRICS_SCHEMA
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.metrics_forecast import MetricsForecastTool, main as metrics_main
from tools.mixins.metrics_forecast import MetricsMatrixMixin


class TestToolDevex09CrescendoMatrixParquet(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-09] [GLOBAL-ARC-45] [GLOBAL-ARC-46] [GLOBAL-ARC-50] Crescendo 3x4 Parquet matrix, report & HTML."""

    def test_TOOL_DEVEX_09_crescendo_matrix_parquet(self) -> None:
        # 1. MRO & 1-to-1 SSOT parity: YAML <-> ParquetContractValidator (22c) <-> PyArrow schema
        assert issubclass(MetricsForecastTool, MetricsMatrixMixin)
        yaml_data = yaml.safe_load(Path("config/contracts/contract_metrics_registry.yaml").read_text(encoding="utf-8"))
        by_cid = {c["contract_id"]: c for c in yaml_data["contracts"]}
        mat_c = ParquetContractValidator.get_crescendo_matrix_contract()
        assert len(mat_c) == 22
        assert {c["name"]: c["type"] for c in by_cid["crescendo_matrix"]["columns"]} == mat_c
        tmap = {"VARCHAR": "string", "INTEGER": "int32", "BIGINT": "int64", "DOUBLE": "double"}
        assert {f.name: str(f.type) for f in _CRESCENDO_MATRIX_SCHEMA} == {k: tmap[v] for k, v in mat_c.items()}

        # 2. Canonical 12-cell initialization P1_A1..P3_A4
        defaults = build_default_crescendo_cells()
        assert len(defaults) == 12
        assert [c["cell_id"] for c in defaults] == [
            f"{p}_{a}" for p in ("P1", "P2", "P3") for a in ("A1", "A2", "A3", "A4")
        ]
        assert all(c["status"] == "TODO" for c in defaults)
        assert all("make iso-activate" in c["commands_block"] and "make etl-activate" not in c["commands_block"] for c in defaults)

        # 3. Auto-reconciliation from synthetic run_metrics.parquet + lineage_manifest.json
        runs_root, metrics_dir = self.tmp_path / "runs", self.tmp_path / "metrics"
        metrics_dir.mkdir(parents=True, exist_ok=True)
        synth_specs = [
            ("ISO_20261128T100000_2026-10-21.0_brussels_brussels", "2026-11-28T10:00:00Z", "brussels", "2026-10-21.0", "2026-11-26", "hash_h1", "vg1", "cr1", 28, 266707, 155.0, ""),
            ("ISO_20261128T110000_2026-10-21.0_benelux_brussels_ring1_res6", "2026-11-28T11:00:00Z", "brussels_ring1_res6", "2026-10-21.0", "2026-11-26", "hash_h1", "vg1", "cr2", 52, 410000, 290.0, ""),
            ("ISO_20261129T100000_2026-10-21.0_benelux_brussels_ring1_res6", "2026-11-29T10:00:00Z", "brussels_ring1_res6", "2026-10-21.0", "2026-12-01", "hash_h2", "vg2", "cr3", 52, 410000, 295.0, ""),
            ("ISO_20261130T100000_2026-11-18.0_benelux_brussels_ring1_res6", "2026-11-30T10:00:00Z", "brussels_ring1_res6", "2026-11-18.0", "2026-12-01", "hash_h2", "vg2", "cr3", 52, 412000, 300.0, ""),
            ("ISO_20261128T120000_2026-10-21.0_benelux_antwerp_port", "2026-11-28T12:00:00Z", "antwerp_port", "2026-10-21.0", "2026-11-26", "hash_h1", "vg1", "cr4", 36, 180000, 190.0, ""),
            ("ISO_20261128T140000_2026-10-21.0_benelux_benelux_fr_de", "2026-11-28T14:00:00Z", "benelux_fr_de", "2026-10-21.0", "2026-11-26", "hash_h1", "vg1", "cr5", 2682, 9500000, 14200.0, ""),
        ]
        run_rows = []
        for rid, ts, toi, ov, drp, th, vgh, crh, r6, r12, wall_s, pinned in synth_specs:
            rdir = runs_root / rid
            rdir.mkdir(parents=True, exist_ok=True)
            (rdir / "lineage_manifest.json").write_text(
                json.dumps({
                    "schema_version": "lineage_v1", "run_id": rid, "dag_name": "iso", "created_at_utc": ts,
                    "active_toi": toi, "overture_release": ov, "drop_date": drp, "tiles_hash": th,
                    "valhalla_graph_hash": vgh, "cache_res6_hash": crh, "pinned_baseline_run": pinned,
                }),
                encoding="utf-8",
            )
            run_rows.append({
                "run_id": rid, "dag_name": "iso", "ts_utc": ts, "status": "SUCCESS",
                "profile_id": "benelux_fr_de__gtfs_peak", "active_toi": toi, "dataset": "benelux_border_corridor",
                "overture_release": ov, "drop_date": drp, "osm_pbf_hash": "o1", "gtfs_bundle_hash": "g1",
                "valhalla_graph_hash": vgh, "cache_res6_hash": crh, "build_id": "", "lot_id": "", "batch_id": "", "git_commit": "", "res6_tiles_count": r6,
                "res6_tiles_computed": 0, "res12_cells_count": r12, "osm_pbf_size_mb": 100.0,
                "wall_duration_s": wall_s, "cpu_time_s": wall_s * 2.0, "max_rss_mb": 4096.0,
                "valhalla_max_rss_mb": 8192.0, "disk_output_mb": 500.0, "temp_spill_peak_mb": 10.0,
                "cost_gtfs_compile_s": 0.0, "cost_valhalla_build_s": 0.0, "cost_valhalla_build_s_per_gb_pbf": 0.0,
                "cost_valhalla_build_s_per_res6": 0.0, "cost_cache_res6_s": 0.0, "cost_cache_res6_s_per_tile": 0.0,
                "cost_overture_s": 0.0, "cost_iso_s": wall_s, "cost_iso_s_per_res6": round(wall_s / r6, 4),
                "cost_iso_s_per_10k_res12": round(wall_s / (r12 / 10000.0), 4),
            })
        pq.write_table(pa.Table.from_pylist(run_rows, schema=_RUN_METRICS_SCHEMA), metrics_dir / "run_metrics.parquet", compression="zstd")

        legacy_cells = [dict(c, commands_block=c["commands_block"].replace("make iso-activate", "make etl-activate")) for c in defaults]
        reconciled = reconcile_crescendo_matrix_from_runs(metrics_dir, runs_root, existing_cells=legacy_cells)
        assert all("make iso-activate" in c["commands_block"] and "make etl-activate" not in c["commands_block"] for c in reconciled)
        by_cid_rec = {c["cell_id"]: c for c in reconciled}
        assert by_cid_rec["P1_A1"]["status"] == "DONE" and by_cid_rec["P1_A1"]["res6_tiles_count"] == 52
        assert by_cid_rec["P1_A2"]["status"] == "DONE" and by_cid_rec["P1_A2"]["drop_date"] == "2026-12-01"
        assert by_cid_rec["P1_A3"]["status"] == "DONE" and by_cid_rec["P1_A3"]["overture_release"] == "2026-11-18.0"
        assert by_cid_rec["P1_A4"]["status"] == "TODO"
        assert by_cid_rec["P2_A1"]["status"] == "DONE" and by_cid_rec["P2_A1"]["active_toi"] == "antwerp_port"
        assert by_cid_rec["P3_A1"]["status"] == "DONE" and by_cid_rec["P3_A1"]["res6_tiles_count"] == 2682

        # 4. Manual override apply_cell_override (DONE/TODO) + Fail-Fast [TOOL-DEVEX-09]
        overridden = MetricsMatrixMixin.apply_cell_override(
            reconciled, f"P1_A1:DONE:{synth_specs[0][0]};P1_A2:TODO", metrics_dir=metrics_dir, runs_dir=runs_root
        )
        ov_map = {c["cell_id"]: c for c in overridden}
        assert ov_map["P1_A1"]["run_id"] == synth_specs[0][0] and ov_map["P1_A1"]["res6_tiles_count"] == 28
        assert ov_map["P1_A2"]["status"] == "TODO" and ov_map["P1_A2"]["run_id"] == ""
        for bad_spec in ("", "MALFORMED", "P9_A1:DONE", "P1_A1:INVALID"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-09\]"):
                MetricsMatrixMixin.apply_cell_override(reconciled, bad_spec)

        # 5. Atomic upsert ZSTD + flock + 0 .tmp.* + Z-Order [GLOBAL-ARC-50] & 1NF [GLOBAL-ARC-45]
        pq_path = upsert_crescendo_matrix_atomic(metrics_dir, reconciled)
        assert pq_path.is_file() and (metrics_dir / ".metrics.lock").is_file()
        assert not list(metrics_dir.glob(".*.tmp.*"))
        assert pq.ParquetFile(pq_path).metadata.row_group(0).column(0).compression == "ZSTD"
        self.db.execute("PRAGMA preserve_insertion_order=false")
        assert ParquetContractValidator.validate_file(self.db, pq_path, mat_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        bad_order_p = self.tmp_path / "bad_order_crescendo.parquet"
        pq.write_table(pa.Table.from_pylist(list(reversed(reconciled)), schema=_CRESCENDO_MATRIX_SCHEMA), bad_order_p, compression="zstd")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-50\]"):
            ParquetContractValidator.validate_file(self.db, bad_order_p, mat_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")
        nested_p = self.tmp_path / "nested_crescendo.parquet"
        pq.write_table(pa.table({"cell_id": ["P1_A1"], "palier": ["P1"], "axe": ["A1"], "tags": [["x"]]}), nested_p, compression="zstd")
        with pytest.raises(TypeError, match=r"\[GLOBAL-ARC-45\]"):
            ParquetContractValidator.validate_file(self.db, nested_p, mat_c, require_misc=False, rule_tag="[GLOBAL-ARC-46]")

        # 6. Frozen Markdown report & HTML matrix injection via --chart (zero external URLs)
        md_out = self.tmp_path / "crescendo_matrix_report.md"
        render_crescendo_markdown_report(reconciled, md_out)
        md_txt = md_out.read_text(encoding="utf-8")
        assert "5 / 12" in md_txt and "## 1. Synthetic 3x4 Campaign Matrix" in md_txt and "## 3. Chronological Command Journal" in md_txt
        assert "make iso-activate" in md_txt and "make etl-activate" not in md_txt
        cfg = dict(self.config)
        cfg["global.metrics_dir"], cfg["global.output_base_dir"] = metrics_dir.as_posix(), runs_root.as_posix()
        tool = MetricsForecastTool(root_dir=Path("."), config=cfg)
        html_out = self.tmp_path / "charts_with_matrix.html"
        tool.execute(mode="chart", tiles_override=28, out_path=html_out)
        html_txt = html_out.read_text(encoding="utf-8")
        assert '<section class="matrix-section" id="crescendo-matrix">' in html_txt
        assert "badge-done" in html_txt and "badge-todo" in html_txt
        assert "http://" not in html_txt and "https://" not in html_txt

        # 7. CLI main(--matrix), Makefile dry-run, make help & tools/make_help.py --check
        cli_md = self.tmp_path / "cli_matrix.md"
        assert metrics_main(["--matrix", "--metrics-dir", metrics_dir.as_posix(), "--runs-dir", runs_root.as_posix(), "--out-md", cli_md.as_posix()]) == 0
        assert cli_md.is_file()
        mk_dry = subprocess.run(
            ["make", "-n", "metrics-matrix", f"set=P1_A1:DONE:{synth_specs[0][0]}", f"out_md={cli_md.as_posix()}"],
            capture_output=True, text=True, check=True,
        )
        assert "--matrix" in mk_dry.stdout and "--set-cell" in mk_dry.stdout and "--out-md" in mk_dry.stdout
        mk_help = subprocess.run(["make", "help"], capture_output=True, text=True, check=True)
        assert "make metrics-matrix" in mk_help.stdout
        subprocess.run([sys.executable, "tools/make_help.py", "--check"], capture_output=True, text=True, check=True)
