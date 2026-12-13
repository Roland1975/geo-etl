# tests/tool/devex_cli/test_TOOL_DEVEX_15_exports_stage40_cli_and_meta.py

import ast, contextlib, io, json, os, subprocess, types
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import geopandas as gpd
import pyarrow as pa
import pyarrow.parquet as pq
import pyproj
import pytest
from shapely.geometry import Polygon

from config.settings import load_config
from core.logic_exp_validate_sandbox_and_publish import ExpValidateSandboxAndPublishProcessor
from core.mixins.exp_validate_sandbox_and_publish import ExpSandboxDockerMixin
from core.utils.dag.dag_registry import get_dag_spec
from tests.base_test import BaseGeoETLTest
from tools.audit_parquet_meta import AuditParquetMetaTool
from tools.make_help import MakeHelpTool


class TestToolDevex15ExportsStage40CliAndMeta(BaseGeoETLTest):
    """[TOOL-DEVEX-15] [TOOL-DEVEX-11] [REG-EXP-04] Stage 40 DooD sandbox, atomic active swap, 04_dag_exports.mk & WKB meta."""

    def test_TOOL_DEVEX_15_exports_stage40_cli_and_meta(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        cfg = load_config(apply_override=False)

        # 1) Stage 40 INI registration, AST mixin budget (4 defs, 0 nested) & HOST_PWD DooD mapping
        exp_order = get_dag_spec(cfg, "exports")["execution_order"]
        assert exp_order[-1] == {"idx": 40, "id": "exp_validate_sandbox_and_publish"}
        assert cfg["exp_validate_sandbox_and_publish.sandbox_image"] == "geo-etl-sandbox:latest"
        assert cfg["exp_validate_sandbox_and_publish.sandbox_memory_limit"] == "8g"
        assert cfg["exp_validate_sandbox_and_publish.sandbox_user"] == "1000:1000"
        assert cfg["exp_validate_sandbox_and_publish.active_exports_symlink"] == "data/exports/active"

        mx_path = repo_root / "core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_docker.py"
        mx_tree = ast.parse(mx_path.read_text(encoding="utf-8"))
        mx_cls = [n for n in mx_tree.body if isinstance(n, ast.ClassDef)]
        assert len(mx_cls) == 1 and mx_cls[0].name == "ExpSandboxDockerMixin"
        cls_defs = [n for n in mx_cls[0].body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        all_defs = [n for n in ast.walk(mx_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        assert len(cls_defs) == 4 and len(all_defs) == 4
        with patch.dict(os.environ, {"HOST_PWD": "/host/geo-etl"}):
            assert ExpSandboxDockerMixin.resolve_dood_host_path(Path.cwd() / "config/ini") == "/host/geo-etl/config/ini"

        # 2) run_sandbox_docker: DooD flags, :ro/:rw mounts & Fail-Fast guards (missing image, rc!=0, non-PASS)
        ws = self.tmp_path / "ws"
        rel_dir = ws / "data/runs/exports/EXP_20261213T100000_2026-11-18.0_benelux_fr_de_v1.0/release_v1.0"
        exp_run_dir = rel_dir.parent
        val_out = exp_run_dir / "40_exp_validate_sandbox_and_publish/validation_out"
        (rel_dir / "manifests").mkdir(parents=True, exist_ok=True)
        (rel_dir / "manifests/release_manifest.json").write_text('{"catalog_version":"v1.0","crs":"OGC:CRS84","files_count":1,"files":[]}\n', encoding="utf-8")
        captured_cmds: List[List[str]] = []
        mock_state: Dict[str, Any] = {"inspect_rc": 0, "digest": "sha256:abc123def456", "popen_rc": 0, "verdict": "PASS"}

        def _fake_inspect(cmd: List[str], **_kw: Any) -> Any:
            return types.SimpleNamespace(returncode=mock_state["inspect_rc"], stdout=mock_state["digest"], stderr="missing img")

        def _fake_popen(cmd: List[str], **_kw: Any) -> Any:
            captured_cmds.append(list(cmd))
            if mock_state["popen_rc"] == 0:
                (val_out / "assets").mkdir(parents=True, exist_ok=True)
                (val_out / "assets/01_architecture_h3_res12.png").write_bytes(b"PNGDATA")
                rep = {"status": mock_state["verdict"], "exit_code": 0 if mock_state["verdict"] == "PASS" else 1, "gates": {"1a": {"status": "PASS", "elapsed_s": 0.1}, "5": {"status": "PASS", "elapsed_s": 0.2}}}
                (val_out / "sandbox_validation_report.json").write_text(json.dumps(rep), encoding="utf-8")
            return types.SimpleNamespace(stdout=iter(["[REG-EXP-04] PASS\n"]), wait=lambda: mock_state["popen_rc"])

        mod_p = "core.mixins.exp_validate_sandbox_and_publish.mixin_exp_sandbox_docker"
        with patch(f"{mod_p}.subprocess.run", side_effect=_fake_inspect), patch(f"{mod_p}.subprocess.Popen", side_effect=_fake_popen), patch(f"{mod_p}.heartbeat_monitor", side_effect=lambda *_a, **_kw: contextlib.nullcontext()):
            sb_res = ExpSandboxDockerMixin.run_sandbox_docker("geo-etl-sandbox:latest", "1000:1000", "8g", 8, rel_dir, val_out, exp_run_dir, ws, gates="all", sample_only=True, notebook_timeout_sec=180)
            assert sb_res["image_digest"] == "sha256:abc123def456" and sb_res["report"]["status"] == "PASS"
            cmd0 = captured_cmds[-1]
            assert "--rm" in cmd0 and "--network" in cmd0 and cmd0[cmd0.index("--network") + 1] == "none"
            assert cmd0[cmd0.index("--user") + 1] == "1000:1000" and cmd0[cmd0.index("--memory") + 1] == "8g" and "--sample-only" in cmd0
            vol_args = [cmd0[i + 1] for i, tok in enumerate(cmd0) if tok == "-v"]
            assert any(v.endswith(":/app:ro") for v in vol_args) and any(v.endswith(":/app/data/runs:ro") for v in vol_args)
            assert any(v.endswith(":/app/data/pins:ro") for v in vol_args) and any(v.endswith(":/sandbox_out:rw") for v in vol_args)
            assert all(":rw" not in v or v.endswith(":/sandbox_out:rw") for v in vol_args)

            mock_state["inspect_rc"] = 1
            with pytest.raises(RuntimeError, match=r"\[REG-EXP-04\] \[TOOL-DEVEX-15\]"):
                ExpSandboxDockerMixin.run_sandbox_docker("missing:latest", "1000:1000", "8g", 8, rel_dir, val_out, exp_run_dir, ws)
            mock_state.update({"inspect_rc": 0, "popen_rc": 2})
            with pytest.raises(RuntimeError, match=r"\[REG-EXP-04\] \[GLOBAL-ARC-27\]"):
                ExpSandboxDockerMixin.run_sandbox_docker("geo-etl-sandbox:latest", "1000:1000", "8g", 8, rel_dir, val_out, exp_run_dir, ws)
            mock_state.update({"popen_rc": 0, "verdict": "FAIL"})
            with pytest.raises(RuntimeError, match=r"\[REG-EXP-04\] \[GLOBAL-ARC-27\]"):
                ExpSandboxDockerMixin.run_sandbox_docker("geo-etl-sandbox:latest", "1000:1000", "8g", 8, rel_dir, val_out, exp_run_dir, ws)
            mock_state["verdict"] = "PASS"

            # 3) Processor E2E: COMMERCIAL benelux_fr_de -> atomic relative symlink + PNG/report/lineage/audit sync
            iso_ok = ws / "data/runs/iso/ISO_20261212T125842_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
            ov_ok = ws / "data/in/overture/2026-11-18.0/benelux_border_corridor"
            iso_ok.mkdir(parents=True, exist_ok=True); ov_ok.mkdir(parents=True, exist_ok=True)
            (iso_ok / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "iso", "active_toi": "benelux_fr_de", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "res6_scope": ["861fa4047ffffff"]}), encoding="utf-8")
            (exp_run_dir / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "exports", "sandbox_image_digest": ""}), encoding="utf-8")
            stage40_out = exp_run_dir / "40_exp_validate_sandbox_and_publish"
            p_cfg = {**cfg, "global.output_base_dir": (ws / "data/runs").as_posix(), "global.overture_base_dir": (ws / "data/in/overture").as_posix(), "exp_build_canonical_packs.parent_iso_run": iso_ok.name, "exp_build_canonical_packs.release_mode": "COMMERCIAL"}
            proc = ExpValidateSandboxAndPublishProcessor(self.db, p_cfg)
            res_ok = proc.process_validate_sandbox_and_publish(exp_run_dir, stage40_out, rel_dir, root_dir=ws)
            active_lnk = ws / "data/exports/active"
            assert res_ok["summary"]["promotion_status"] == "PROMOTED" and active_lnk.is_symlink()
            lnk_target = os.readlink(active_lnk)
            assert not Path(lnk_target).is_absolute() and lnk_target.startswith("../runs/exports/") and active_lnk.resolve() == rel_dir.resolve()
            assert (rel_dir / "assets/01_architecture_h3_res12.png").is_file() and (rel_dir / "manifests/sandbox_validation_report.json").is_file()
            assert json.loads((exp_run_dir / "lineage_manifest.json").read_text(encoding="utf-8"))["sandbox_image_digest"] == "sha256:abc123def456"
            assert res_ok["audit_parquet"].is_file() and res_ok["report_txt"].is_file()
            assert pq.ParquetFile(res_ok["audit_parquet"]).metadata.row_group(0).column(0).compression == "ZSTD"

            # 3b) TEST_ONLY & reduced footprint (brussels / uccle_churchill) strictly BLOCKED from promotion
            iso_red = ws / "data/runs/iso/ISO_20261212T130000_2026-11-18.0_brussels_brussels"
            ov_red = ws / "data/in/overture/2026-11-18.0/brussels"
            iso_red.mkdir(parents=True, exist_ok=True); ov_red.mkdir(parents=True, exist_ok=True)
            (iso_red / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "iso", "active_toi": "brussels", "overture_release": "2026-11-18.0", "overture_dataset": "brussels", "res6_scope": ["861fa4047ffffff"]}), encoding="utf-8")
            for mode_bad, iso_bad in (("TEST_ONLY", iso_ok.name), ("COMMERCIAL", iso_red.name)):
                ws_bad = self.tmp_path / f"ws_bad_{mode_bad}_{iso_bad[:10]}"
                (ws_bad / "data/runs/exports").mkdir(parents=True, exist_ok=True)
                p_bad = {**p_cfg, "exp_build_canonical_packs.parent_iso_run": iso_bad, "exp_build_canonical_packs.release_mode": mode_bad, "exp_validate_sandbox_and_publish.active_exports_symlink": (ws_bad / "data/exports/active").as_posix(), "exp_validate_sandbox_and_publish.exports_swap_lock_path": (ws_bad / "data/exports/.lock").as_posix()}
                res_bad = ExpValidateSandboxAndPublishProcessor(self.db, p_bad).process_validate_sandbox_and_publish(exp_run_dir, stage40_out, rel_dir, root_dir=ws)
                assert res_bad["summary"]["promotion_status"] == "BLOCKED_TEST_ONLY" and not (ws_bad / "data/exports/active").exists()
            for args_bad in (("TEST_ONLY", "benelux_fr_de", "benelux_border_corridor"), ("COMMERCIAL", "brussels", "brussels"), ("COMMERCIAL", "benelux_fr_de", "uccle_churchill")):
                with pytest.raises(ValueError, match=r"\[REG-EXP-04\] \[TOOL-DEVEX-15\]"):
                    ExpSandboxDockerMixin.atomic_promote_exports_active(ws / "data/exports/active", rel_dir, ws / "data/exports/.lock", *args_bad)

        # 4) makefiles/04_dag_exports.mk dry-runs & MakeHelpTool [DAG: EXPORTS]
        assert MakeHelpTool(root_dir=repo_root).validate_makefile_docs() == []
        help_out = subprocess.run(["make", "help"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "[DAG: EXPORTS]" in help_out and "make sandbox-validate" in help_out
        for mk_cmd, needle in (
            (["make", "-n", "exports"], "main.py --dag exports"),
            (["make", "-n", "exp-activate", "stages=10-40", "parent_run=ISO_DEMO"], "tools/toggle_aliases.py --dag exports"),
            (["make", "-n", "sandbox-build"], "--profile sandbox build geo-sandbox"),
            (["make", "-n", "sandbox-validate", "run=EXP_DEMO"], "ExpSandboxDockerMixin.run_sandbox_docker"),
        ):
            out = subprocess.run(mk_cmd, cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
            assert needle in out

        # 5) AuditParquetMetaTool EXPORTS double WKB guard, GeoParquet 1.1 OGC:CRS84, validation_out skip & --dag exports
        exp_runs_root = self.tmp_path / "exp_meta_runs"
        exp_cap = exp_runs_root / "exports/EXP_20261213T110000_2026-11-18.0_benelux_fr_de_v1.0"
        d_root = exp_cap / "release_v1.0/data"
        p_spine = d_root / "canonical/pack_spine_res12/territory=be_national/part-00000.parquet"
        p_poles = d_root / "canonical/poles_hierarchy_ref/territory=be_national/poles_hierarchy_ref.parquet"
        p_r9 = d_root / "rollups/parquet/rollup_res9/territory=be_national/rollup_res9.parquet"
        p_r8 = d_root / "rollups/parquet/rollup_res8/territory=be_national/rollup_res8.parquet"
        p_g9 = d_root / "rollups/geoparquet/rollup_geo_res9/territory=be_national/rollup_geo_res9.geoparquet"
        p_g8 = d_root / "rollups/geoparquet/rollup_geo_res8/territory=be_national/rollup_geo_res8.geoparquet"
        p_skip = exp_cap / "40_exp_validate_sandbox_and_publish/validation_out/delta/part-00000.parquet"
        for pf in (p_spine, p_poles, p_r9, p_r8, p_g9, p_g8, p_skip):
            pf.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({"h3_res12": pa.array([10, 20], type=pa.int64()), "n_buildings": pa.array([1, 2], type=pa.int32())}), p_spine, compression="zstd")
        pq.write_table(pa.table({"pole_id": ["p1", "p2"], "pole_lat": [50.8, 50.9]}), p_poles, compression="zstd")
        pq.write_table(pa.table({"h3_res9": pa.array([100, 200], type=pa.int64())}), p_r9, compression="zstd")
        pq.write_table(pa.table({"h3_res8": pa.array([1000, 2000], type=pa.int64())}), p_r8, compression="zstd")
        pq.write_table(pa.table({"bad": [1], "geometry": [b"\x01"]}), p_skip, compression="snappy")
        crs84 = pyproj.CRS.from_user_input("OGC:CRS84")
        poly = [Polygon([(4.35, 50.81), (4.36, 50.81), (4.36, 50.82), (4.35, 50.82)])]
        for g_col, g_path in (("h3_res9", p_g9), ("h3_res8", p_g8)):
            gpd.GeoDataFrame({g_col: [100]}, geometry=poly, crs=crs84).to_parquet(g_path.as_posix(), schema_version="1.1.0", compression="zstd")
            gt = pq.read_table(g_path.as_posix())
            gmd = dict(gt.schema.metadata or {})
            gobj = json.loads(gmd[b"geo"].decode("utf-8"))
            gobj["columns"]["geometry"]["crs"] = crs84.to_json_dict()
            gmd[b"geo"] = json.dumps(gobj).encode("utf-8")
            pq.write_table(gt.replace_schema_metadata(gmd), g_path.as_posix(), compression="zstd")

        meta_tool = AuditParquetMetaTool(root_dir=self.tmp_path, config=cfg)
        with contextlib.redirect_stdout(io.StringIO()):
            m_ok = meta_tool.execute(dag_name="exports", fail_on_error=True, runs_base_dir=exp_runs_root)
        assert m_ok["exit_code"] == 0 and m_ok["total_files"] == 6 and not m_ok["violations"]
        by_lbl = {f["file"]: f for f in m_ok["files"]}
        assert by_lbl["pack_spine_res12/territory=be_national/part-00000.parquet"]["class"] == "SCALAR_WKB_FORBIDDEN" and by_lbl["pack_spine_res12/territory=be_national/part-00000.parquet"]["z_key"] == "h3_res12"
        assert by_lbl["poles_hierarchy_ref/territory=be_national/poles_hierarchy_ref.parquet"]["z_key"] == "pole_id"
        assert by_lbl["rollup_res8/territory=be_national/rollup_res8.parquet"]["z_key"] == "h3_res8"
        assert by_lbl["rollup_geo_res9/territory=be_national/rollup_geo_res9.geoparquet"]["class"] == "QGIS_WKB_REQUIRED"
        assert by_lbl["rollup_geo_res8/territory=be_national/rollup_geo_res8.geoparquet"]["class"] == "QGIS_WKB_REQUIRED"

        pq.write_table(pa.table({"h3_res12": [10], "geometry": [b"\x01"]}), p_spine, compression="zstd")
        bad_gt = pq.read_table(p_g9.as_posix())
        bad_md = dict(bad_gt.schema.metadata or {})
        bad_gobj = json.loads(bad_md[b"geo"].decode("utf-8"))
        bad_gobj["version"] = "1.0.0"
        bad_md[b"geo"] = json.dumps(bad_gobj).encode("utf-8")
        pq.write_table(bad_gt.replace_schema_metadata(bad_md), p_g9.as_posix(), compression="zstd")
        with contextlib.redirect_stdout(io.StringIO()):
            m_bad = meta_tool.execute(dag_name="exports", fail_on_error=True, runs_base_dir=exp_runs_root)
        bad_str = "\n".join(m_bad["violations"])
        assert m_bad["exit_code"] == 2 and "WKB_FORBIDDEN_SCALAR" in bad_str and "GEOPARQUET_11_INVALID" in bad_str
