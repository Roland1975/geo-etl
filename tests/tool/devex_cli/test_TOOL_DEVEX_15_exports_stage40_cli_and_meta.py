# tests/tool/devex_cli/test_TOOL_DEVEX_15_exports_stage40_cli_and_meta.py

import ast, contextlib, hashlib, io, json, os, subprocess, types
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
import geopandas as gpd, pyarrow as pa, pyarrow.parquet as pq, pyproj, pytest
from shapely.geometry import Polygon

from config.settings import load_config
from core.logic_exp_validate_sandbox_and_publish import ExpValidateSandboxAndPublishProcessor
from core.mixins.exp_validate_sandbox_and_publish import PORTAL_ORDER, TEST_GUIDE_REF, ExpSandboxCommandsMixin, ExpSandboxDockerMixin
from core.utils.dag.dag_registry import get_dag_spec
from tests.base_test import BaseGeoETLTest
from tools.audit_parquet_meta import AuditParquetMetaTool
from tools.make_help import MakeHelpTool


class TestToolDevex15ExportsStage40CliAndMeta(BaseGeoETLTest):
    """[TOOL-DEVEX-15] [TOOL-DEVEX-11] [REG-EXP-04] Stage 40 DooD per-portal sync, manifest PNG refresh, CLI, 04_dag_exports.mk & WKB meta."""

    def test_TOOL_DEVEX_15_exports_stage40_cli_and_meta(self) -> None:
        repo_root, cfg = Path(__file__).resolve().parents[3], load_config(apply_override=False)

        # 1) Stage 40 INI keys, AST mixin budgets (docker <=220L, commands <=200L) & HOST_PWD DooD mapping
        assert get_dag_spec(cfg, "exports")["execution_order"][-1] == {"idx": 40, "id": "exp_validate_sandbox_and_publish"}
        assert cfg["exp_validate_sandbox_and_publish.sandbox_image"] == "geo-etl-sandbox:latest"
        assert cfg["exp_validate_sandbox_and_publish.sandbox_portals"] == "all"
        assert cfg["exp_validate_sandbox_and_publish.sandbox_memory_limit"] == "8g" and cfg["exp_validate_sandbox_and_publish.sandbox_user"] == "1000:1000"
        assert "exp_validate_sandbox_and_publish.active_exports_symlink" not in cfg and "exp_validate_sandbox_and_publish.exports_swap_lock_path" not in cfg

        for rel_mx, cls_name, max_l in (
            ("core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_docker.py", "ExpSandboxDockerMixin", 220),
            ("core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_commands.py", "ExpSandboxCommandsMixin", 200),
        ):
            mx_txt = (repo_root / rel_mx).read_text(encoding="utf-8")
            assert len(mx_txt.splitlines()) <= max_l
            mx_tree = ast.parse(mx_txt)
            mx_cls = [n for n in mx_tree.body if isinstance(n, ast.ClassDef)]
            top_fn = [n for n in mx_tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            assert len(mx_cls) == 1 and mx_cls[0].name == cls_name and not mx_cls[0].bases and not top_fn
            cls_defs = [n for n in mx_cls[0].body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            all_defs = [n for n in ast.walk(mx_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            assert len(cls_defs) == 4 and len(all_defs) == 4
        with patch.dict(os.environ, {"HOST_PWD": "/host/geo-etl"}):
            assert ExpSandboxDockerMixin.resolve_dood_host_path(Path.cwd() / "config/ini") == "/host/geo-etl/config/ini"

        # 2) run_sandbox_docker: --portals propagation, DooD flags, :ro/:rw mounts & Fail-Fast guards
        ws = self.tmp_path / "ws"
        rel_dir = ws / "data/runs/exports/EXP_20261213T100000_2026-11-18.0_benelux_fr_de_v1.0/release_v1.0"
        exp_run_dir, val_out = rel_dir.parent, rel_dir.parent / "40_exp_validate_sandbox_and_publish/validation_out"
        (rel_dir / "manifests").mkdir(parents=True, exist_ok=True)
        root_files_init: List[Dict[str, Any]] = []
        portals_init: Dict[str, Dict[str, int]] = {}
        for p in PORTAL_ORDER:
            (rel_dir / p / "manifests").mkdir(parents=True, exist_ok=True)
            pmf = rel_dir / p / "manifests/release_manifest.json"
            pmf.write_text(json.dumps({"portal": p, "files_count": 2, "kit_files_count": 1, "data_files_count": 1, "total_size_bytes": 30, "files": [{"path": "data/canonical/pack_spine_res12/territory=sample_brussels_uccle/part-00000.parquet", "size_bytes": 20, "sha256": "1" * 64}, {"path": "docs/CHANGELOG.md", "size_bytes": 10, "sha256": "0" * 64}]}), encoding="utf-8")
            root_files_init.append({"path": f"{p}/manifests/release_manifest.json", "size_bytes": pmf.stat().st_size, "sha256": "stale"})
            portals_init[p] = {"files_count": 2, "kit_files_count": 1, "data_files_count": 1, "total_size_bytes": 30}
        (rel_dir / "manifests/release_manifest.json").write_text(json.dumps({"catalog_version": "v1.0", "crs": "OGC:CRS84", "files_count": len(root_files_init), "total_size_bytes": sum(e["size_bytes"] for e in root_files_init), "portals": portals_init, "files": root_files_init}), encoding="utf-8")
        captured_cmds: List[List[str]] = []
        mock_state: Dict[str, Any] = {"inspect_rc": 0, "digest": "sha256:abc123def456", "popen_rc": 0, "verdict": "PASS"}

        def _fake_inspect(cmd: List[str], **_kw: Any) -> Any:
            return types.SimpleNamespace(returncode=mock_state["inspect_rc"], stdout=mock_state["digest"], stderr="missing img")

        def _fake_popen(cmd: List[str], **_kw: Any) -> Any:
            captured_cmds.append(list(cmd))
            if mock_state["popen_rc"] == 0:
                for p in PORTAL_ORDER:
                    (val_out / p / "assets").mkdir(parents=True, exist_ok=True); (val_out / p / "reports").mkdir(parents=True, exist_ok=True)
                    (val_out / p / "assets/01_layers_res12.png").write_bytes(f"PNG_ASSET_{p}".encode())
                    (val_out / p / f"reports/coverage_map_{p}.png").write_bytes(f"PNG_MAP_{p}".encode())
                (val_out / "_internal_qa/reports").mkdir(parents=True, exist_ok=True)
                (val_out / "_internal_qa/reports/commercial_lots_map.png").write_bytes(b"PNG_LOTS_ROOT")
                rep = {"status": mock_state["verdict"], "global_status": mock_state["verdict"], "exit_code": 0 if mock_state["verdict"] == "PASS" else 1, "gates": {"hygiene": {"status": "PASS", "elapsed_s": 0.1}, "1a": {"status": "PASS", "elapsed_s": 0.1}, "5": {"status": "PASS", "elapsed_s": 0.2}}}
                (val_out / "sandbox_validation_report.json").write_text(json.dumps(rep), encoding="utf-8")
            return types.SimpleNamespace(stdout=iter(["[REG-EXP-04] PASS\n"]), wait=lambda: mock_state["popen_rc"])

        mod_p = "core.mixins.exp_validate_sandbox_and_publish.mixin_exp_sandbox_docker"
        with patch(f"{mod_p}.subprocess.run", side_effect=_fake_inspect), patch(f"{mod_p}.subprocess.Popen", side_effect=_fake_popen), patch(f"{mod_p}.heartbeat_monitor", side_effect=lambda *_a, **_kw: contextlib.nullcontext()):
            sb_res = ExpSandboxDockerMixin.run_sandbox_docker("geo-etl-sandbox:latest", "1000:1000", "8g", 8, rel_dir, val_out, exp_run_dir, ws, gates="all", sample_only=True, notebook_timeout_sec=180, portals="snowflake,carto")
            assert sb_res["image_digest"] == "sha256:abc123def456" and sb_res["report"]["status"] == "PASS"
            cmd0 = captured_cmds[-1]
            assert "--rm" in cmd0 and cmd0[cmd0.index("--network") + 1] == "none" and cmd0[cmd0.index("--user") + 1] == "1000:1000"
            assert cmd0[cmd0.index("--memory") + 1] == "8g" and cmd0[cmd0.index("--portals") + 1] == "snowflake,carto" and "--sample-only" in cmd0
            vol_args = [cmd0[i + 1] for i, tok in enumerate(cmd0) if tok == "-v"]
            assert any(v.endswith(":/app:ro") for v in vol_args) and any(v.endswith(":/app/data/runs:ro") for v in vol_args) and any(v.endswith(":/app/data/pins:ro") for v in vol_args) and any(v.endswith(":/sandbox_out:rw") for v in vol_args)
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

            # 3) Processor E2E: 4-portal PNG sync, atomic idempotent manifest SHA-256 refresh, command_inventory & promotion guards
            iso_ok = ws / "data/runs/iso/ISO_20261212T125842_2026-11-18.0_benelux_border_corridor_benelux_fr_de"
            iso_ok.mkdir(parents=True, exist_ok=True); (ws / "data/in/overture/2026-11-18.0/benelux_border_corridor").mkdir(parents=True, exist_ok=True)
            (iso_ok / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "iso", "active_toi": "benelux_fr_de", "overture_release": "2026-11-18.0", "overture_dataset": "benelux_border_corridor", "res6_scope": ["861fa4047ffffff"]}), encoding="utf-8")
            (exp_run_dir / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "exports", "sandbox_image_digest": ""}), encoding="utf-8")
            stage40_out = exp_run_dir / "40_exp_validate_sandbox_and_publish"
            p_cfg = {**cfg, "global.output_base_dir": (ws / "data/runs").as_posix(), "global.overture_base_dir": (ws / "data/in/overture").as_posix(), "exp_build_canonical_packs.parent_iso_run": iso_ok.name, "exp_build_canonical_packs.release_mode": "COMMERCIAL"}
            res_ok = ExpValidateSandboxAndPublishProcessor(self.db, p_cfg).process_validate_sandbox_and_publish(exp_run_dir, stage40_out, rel_dir, root_dir=ws)
            assert res_ok["summary"]["promotion_status"] == "CERTIFIED_COMMERCIAL" and res_ok["summary"]["certified"] is True and res_ok["summary"]["pngs_synced"] == 9 and res_ok["summary"]["manifests_refreshed"] == 5
            assert res_ok["summary"]["recommended_pin_cmd"] == f"make pin dag=exports alias=commercial_v1_0 target={exp_run_dir.name} force=1"
            assert not (ws / "data/exports/active").exists() and not (ws / "data/exports/.exports_swap.lock").exists()
            assert (rel_dir / "reports/commercial_lots_map.png").is_file() and (exp_run_dir / "reports/commercial_lots_map.png").is_file()
            for p in PORTAL_ORDER:
                assert (rel_dir / p / "assets/01_layers_res12.png").is_file() and (rel_dir / p / f"reports/coverage_map_{p}.png").is_file()
                p_doc = json.loads((rel_dir / p / "manifests/release_manifest.json").read_text(encoding="utf-8"))
                p_map = {e["path"]: e for e in p_doc["files"]}
                assert p_doc["files_count"] == len(p_doc["files"]) == 4 and p_doc["kit_files_count"] == 3 and p_doc["data_files_count"] == 1 and "shared_data_files_count" not in p_doc
                assert p_map["assets/01_layers_res12.png"]["sha256"] == hashlib.sha256(f"PNG_ASSET_{p}".encode()).hexdigest()
                assert p_map[f"reports/coverage_map_{p}.png"]["sha256"] == hashlib.sha256(f"PNG_MAP_{p}".encode()).hexdigest()
            r_doc = json.loads((rel_dir / "manifests/release_manifest.json").read_text(encoding="utf-8"))
            r_map = {e["path"]: e for e in r_doc["files"]}
            assert r_doc["files_count"] == len(r_doc["files"]) == 13 and all(r_doc["portals"][p]["data_files_count"] == 1 for p in PORTAL_ORDER) and r_map["reports/commercial_lots_map.png"]["sha256"] == hashlib.sha256(b"PNG_LOTS_ROOT").hexdigest()
            assert r_map["snowflake/manifests/release_manifest.json"]["sha256"] == hashlib.sha256((rel_dir / "snowflake/manifests/release_manifest.json").read_bytes()).hexdigest()
            ExpSandboxCommandsMixin.refresh_release_manifests_png_entries(rel_dir, [Path(s) for s in res_ok["sync"]["synced_release_pngs"]])
            assert json.loads((rel_dir / "manifests/release_manifest.json").read_text(encoding="utf-8"))["files_count"] == 13
            rep_txt = res_ok["report_txt"].read_text(encoding="ascii")
            for k in ("make_sandbox_build", "make_sandbox_validate", "docker_compose_cmd", "docker_run_cmd", "validator_cli_cmd", TEST_GUIDE_REF, "44 rasterized PNGs", "05_map_*", "CERTIFIED_COMMERCIAL", "make pin dag=exports alias=commercial_v1_0"):
                assert k in rep_txt
            assert json.loads((exp_run_dir / "lineage_manifest.json").read_text(encoding="utf-8"))["sandbox_image_digest"] == "sha256:abc123def456"
            assert pq.ParquetFile(res_ok["audit_parquet"]).metadata.row_group(0).column(0).compression == "ZSTD"

            # 3b) TEST_ONLY & reduced footprint strictly BLOCKED from commercial certification
            iso_red = ws / "data/runs/iso/ISO_20261212T130000_2026-11-18.0_brussels_brussels"
            (ws / "data/in/overture/2026-11-18.0/brussels").mkdir(parents=True, exist_ok=True); iso_red.mkdir(parents=True, exist_ok=True)
            (iso_red / "lineage_manifest.json").write_text(json.dumps({"schema_version": "lineage_v1", "dag_name": "iso", "active_toi": "brussels", "overture_release": "2026-11-18.0", "overture_dataset": "brussels", "res6_scope": ["861fa4047ffffff"]}), encoding="utf-8")
            for mode_bad, iso_bad in (("TEST_ONLY", iso_ok.name), ("COMMERCIAL", iso_red.name)):
                p_bad = {**p_cfg, "exp_build_canonical_packs.parent_iso_run": iso_bad, "exp_build_canonical_packs.release_mode": mode_bad}
                s_bad = ExpValidateSandboxAndPublishProcessor(self.db, p_bad).process_validate_sandbox_and_publish(exp_run_dir, stage40_out, rel_dir, root_dir=ws)["summary"]
                assert s_bad["promotion_status"] == "BLOCKED_TEST_ONLY" and s_bad["certified"] is False and s_bad["recommended_pin_cmd"] == "" and not (ws / "data/exports/active").exists()
            for args_bad in (("TEST_ONLY", "benelux_fr_de", "benelux_border_corridor"), ("COMMERCIAL", "brussels", "brussels"), ("COMMERCIAL", "benelux_fr_de", "uccle_churchill")):
                with pytest.raises(ValueError, match=r"\[REG-EXP-04\] \[TOOL-DEVEX-15\]"):
                    ExpSandboxDockerMixin.verify_commercial_certification_guard(rel_dir, exp_run_dir, *args_bad)

        # 4) run_sandbox_validate_cli stdout inventory + makefiles/04_dag_exports.mk dry-runs & MakeHelpTool
        cli_buf = io.StringIO()
        with patch(f"{mod_p}.ExpSandboxDockerMixin.run_sandbox_docker", return_value={"status": "PASS"}) as m_run, contextlib.redirect_stdout(cli_buf):
            assert ExpSandboxCommandsMixin.run_sandbox_validate_cli(["--release-dir", rel_dir.as_posix(), "--portals", "snowflake,carto", "--gates", "1a,5", "--sample-only", "1"]) == 0
        cli_out = cli_buf.getvalue()
        for tok in ("make_sandbox_build", "make_sandbox_validate", "docker_compose_cmd", "docker_run_cmd", "validator_cli_cmd", TEST_GUIDE_REF, "44 rasterized PNGs", "05_map_*"):
            assert tok in cli_out
        assert m_run.call_count == 1 and m_run.call_args.kwargs["portals"] == "snowflake,carto" and m_run.call_args.kwargs["gates"] == "1a,5"

        assert MakeHelpTool(root_dir=repo_root).validate_makefile_docs() == [] and "data/exports/active" not in (repo_root / "makefiles/04_dag_exports.mk").read_text(encoding="utf-8")
        help_out = subprocess.run(["make", "help"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "[DAG: EXPORTS]" in help_out and "make sandbox-validate" in help_out
        for mk_cmd, needle in (
            (["make", "-n", "exports"], "main.py --dag exports"),
            (["make", "-n", "exp-activate", "stages=10-40", "parent_run=ISO_DEMO"], "tools/toggle_aliases.py --dag exports"),
            (["make", "-n", "sandbox-build"], "--profile sandbox build geo-sandbox"),
            (["make", "-n", "sandbox-validate", "run=EXP_DEMO", "portals=snowflake,carto"], "mixin_exp_sandbox_commands.py"),
        ):
            out = subprocess.run(mk_cmd, cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
            assert needle in out
            if "sandbox-validate" in mk_cmd:
                assert '--portals "snowflake,carto"' in out and " -c " not in out

        # 5) AuditParquetMetaTool EXPORTS double WKB guard, GeoParquet 1.1 OGC:CRS84 & validation_out skip
        exp_runs_root = self.tmp_path / "exp_meta_runs"
        exp_cap = exp_runs_root / "exports/EXP_20261213T110000_2026-11-18.0_benelux_fr_de_v1.0"
        d_root = exp_cap / "release_v1.0/carto/data"
        p_spine, p_poles = d_root / "canonical/pack_spine_res12/territory=be_national/part-00000.parquet", d_root / "canonical/poles_hierarchy_ref/territory=be_national/poles_hierarchy_ref.parquet"
        p_r9, p_r8 = d_root / "rollups/parquet/rollup_res9/territory=be_national/rollup_res9.parquet", d_root / "rollups/parquet/rollup_res8/territory=be_national/rollup_res8.parquet"
        p_g9, p_g8 = d_root / "rollups/geoparquet/rollup_geo_res9/territory=be_national/rollup_geo_res9.geoparquet", d_root / "rollups/geoparquet/rollup_geo_res8/territory=be_national/rollup_geo_res8.geoparquet"
        p_skip = exp_cap / "40_exp_validate_sandbox_and_publish/validation_out/delta/part-00000.parquet"
        for pf in (p_spine, p_poles, p_r9, p_r8, p_g9, p_g8, p_skip):
            pf.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({"h3_res12": pa.array([10, 20], type=pa.int64()), "n_buildings": pa.array([1, 2], type=pa.int32())}), p_spine, compression="zstd")
        pq.write_table(pa.table({"pole_id": ["p1", "p2"], "pole_lat": [50.8, 50.9]}), p_poles, compression="zstd")
        pq.write_table(pa.table({"h3_res9": pa.array([100, 200], type=pa.int64())}), p_r9, compression="zstd")
        pq.write_table(pa.table({"h3_res8": pa.array([1000, 2000], type=pa.int64())}), p_r8, compression="zstd")
        pq.write_table(pa.table({"bad": [1], "geometry": [b"\x01"]}), p_skip, compression="snappy")
        crs84, poly = pyproj.CRS.from_user_input("OGC:CRS84"), [Polygon([(4.35, 50.81), (4.36, 50.81), (4.36, 50.82), (4.35, 50.82)])]
        for g_col, g_path in (("h3_res9", p_g9), ("h3_res8", p_g8)):
            gpd.GeoDataFrame({g_col: [100]}, geometry=poly, crs=crs84).to_parquet(g_path.as_posix(), schema_version="1.1.0", compression="zstd")
            gt = pq.read_table(g_path.as_posix()); gmd = dict(gt.schema.metadata or {}); gobj = json.loads(gmd[b"geo"].decode("utf-8"))
            gobj["columns"]["geometry"]["crs"] = crs84.to_json_dict(); gmd[b"geo"] = json.dumps(gobj).encode("utf-8")
            pq.write_table(gt.replace_schema_metadata(gmd), g_path.as_posix(), compression="zstd")
        meta_tool = AuditParquetMetaTool(root_dir=self.tmp_path, config=cfg)
        with contextlib.redirect_stdout(io.StringIO()):
            m_ok = meta_tool.execute(dag_name="exports", fail_on_error=True, runs_base_dir=exp_runs_root)
        assert m_ok["exit_code"] == 0 and m_ok["total_files"] == 6 and not m_ok["violations"]
        by_lbl = {f["file"]: f for f in m_ok["files"]}
        assert by_lbl["pack_spine_res12/territory=be_national/part-00000.parquet"]["class"] == "SCALAR_WKB_FORBIDDEN" and by_lbl["rollup_geo_res9/territory=be_national/rollup_geo_res9.geoparquet"]["class"] == "QGIS_WKB_REQUIRED"
        pq.write_table(pa.table({"h3_res12": [10], "geometry": [b"\x01"]}), p_spine, compression="zstd")
        bad_gt = pq.read_table(p_g9.as_posix()); bad_md = dict(bad_gt.schema.metadata or {}); bad_gobj = json.loads(bad_md[b"geo"].decode("utf-8"))
        bad_gobj["version"] = "1.0.0"; bad_md[b"geo"] = json.dumps(bad_gobj).encode("utf-8")
        pq.write_table(bad_gt.replace_schema_metadata(bad_md), p_g9.as_posix(), compression="zstd")
        with contextlib.redirect_stdout(io.StringIO()):
            m_bad = meta_tool.execute(dag_name="exports", fail_on_error=True, runs_base_dir=exp_runs_root)
        assert m_bad["exit_code"] == 2 and "WKB_FORBIDDEN_SCALAR" in "\n".join(m_bad["violations"]) and "GEOPARQUET_11_INVALID" in "\n".join(m_bad["violations"])
