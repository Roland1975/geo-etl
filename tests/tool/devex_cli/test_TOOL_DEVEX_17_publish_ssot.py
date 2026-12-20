# tests/tool/devex_cli/test_TOOL_DEVEX_17_publish_ssot.py
"""[TOOL-DEVEX-17] Validates tools/publish_ssot.py, ssot_manifest.json, immutability, Fail-Fast guards, and make ssot-publish."""

import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
import pytest

from tests.base_test import BaseGeoETLTest
from tools.base_tool import BaseCLITool
from tools.make_help import MakeHelpTool
from tools.publish_ssot import PublishSsotTool, main as publish_ssot_main

_EXPECTED_MANIFEST_KEYS = {
    "schema_version", "source_repo", "source_scope", "build_id", "lot_id", "batch_id",
    "git_commit", "git_commit_short", "git_branch", "git_dirty", "published_at_utc",
    "published_at_brussels", "file_count", "total_bytes", "bundle_sha256", "files",
}


class TestToolDevex17PublishSsot(BaseGeoETLTest):
    """[TOOL-DEVEX-17] [TOOL-DEVEX-01] [GLOBAL-ARC-27] Validates versioned SSOT publishing CLI and Makefile parity."""

    def test_TOOL_DEVEX_17_publish_ssot(self, capsys: pytest.CaptureFixture[str]) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        assert issubclass(PublishSsotTool, BaseCLITool)

        # Static boundary check: tools/publish_ssot.py has 0 imports from core.* or config.*
        pub_src = (repo_root / "tools/publish_ssot.py").read_text(encoding="utf-8")
        assert len(pub_src.splitlines()) <= 250
        for node in ast.walk(ast.parse(pub_src)):
            if isinstance(node, ast.Import):
                assert all(a.name.split(".", 1)[0] not in ("core", "config") for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".", 1)[0] not in ("core", "config")

        def _git(cwd: Path, *args: str) -> str:
            res = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True)
            return res.stdout.strip()

        with tempfile.TemporaryDirectory(prefix="ssot_pub_test_") as tmp_dir:
            sim = Path(tmp_dir) / "sim_repo"
            sim.mkdir(parents=True)
            _git(sim, "init")
            _git(sim, "config", "user.email", "test@geo-etl.local")
            _git(sim, "config", "user.name", "GeoETL Tester")

            seed_files = {
                "config/agent_harness_contract.yaml": "# config/agent_harness_contract.yaml\nauto_spawn_read_only_contract: {}\n",
                "docs/prompts/om_write.txt": "om_write template\n",
                "docs/prompts/run_plan.txt": "run_plan template\n",
                "docs/prompts/run_read.txt": "run_read template\n",
                "meta_prompt.yaml": "# meta_prompt.yaml\ndocument: {}\n",
                "AGENTS.md": "# AGENTS.md\n",
                "docs/ssot/prompt_initio.txt": "# docs/ssot/prompt_initio.txt\n",
                "docs/prompts/inv_plan.txt": "inv_plan template\n",
                "docs/prompts/run_write.txt": "run_write template\n",
                "config/audit_rules.yaml": "# config/audit_rules.yaml\nmake_help: {}\n",
                "docs/ssot/yaml/specs/00_document.yaml": "# 00_document\ndocument: {}\n",
                "docs/ssot/yaml/specs/tool/TOOL_DEVEX_17.yaml": "# TOOL_DEVEX_17\nspecifications: []\n",
                "docs/ssot/yaml/pipeline/pre_flight.yaml": "# pre_flight\nstage: pre_flight\n",
            }
            for rel_p, body in seed_files.items():
                fp = sim / rel_p
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(body, encoding="utf-8")
            (sim / ".gitignore").write_text("data/\n", encoding="utf-8")
            _git(sim, "add", "-A")
            _git(sim, "commit", "-m", "b661-lot292.1: ssot_publish_cli_and_make_target")
            head_sha = _git(sim, "rev-parse", "HEAD")

            # Add an older batch_queue.parquet under ignored data/ to prove it never masks HEAD build_id
            stale_q = sim / "data/batches/batch_queue.parquet"
            stale_q.parent.mkdir(parents=True, exist_ok=True)
            stale_q.write_bytes(b"b100-lot10.0_stale_queue_sentinel")

            tool = PublishSsotTool(root_dir=sim)

            # 1. scope=full publication: relative tree, 16 manifest fields, 4 scope_class values, exact SHA-256 & 0 .tmp
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                res_full = tool.publish(scope="full", batch_id="ISO_20261220_150642_lot292.1")
            assert res_full["status"] == "published"
            target_full = sim / "data/ssot/b661-lot292.1"
            assert target_full.is_dir() and list((sim / "data/ssot").glob("*.tmp.*")) == []
            mf_path = target_full / "ssot_manifest.json"
            mf = json.loads(mf_path.read_text(encoding="utf-8"))
            assert set(mf.keys()) == _EXPECTED_MANIFEST_KEYS
            assert mf["schema_version"] == "1.0" and mf["source_repo"] == "geo-etl" and mf["source_scope"] == "full"
            assert mf["build_id"] == "b661-lot292.1" and mf["lot_id"] == "lot292.1" and mf["batch_id"] == "ISO_20261220_150642_lot292.1"
            assert mf["git_commit"] == head_sha and mf["git_commit_short"] == head_sha[:8] and mf["git_dirty"] is False
            assert mf["published_at_utc"].endswith("Z") and "+" in mf["published_at_brussels"]
            assert mf["file_count"] == len(seed_files) and mf["total_bytes"] == sum(len(v.encode("utf-8")) for v in seed_files.values())
            by_path = {f["path"]: f for f in mf["files"]}
            assert [f["path"] for f in mf["files"]] == sorted(seed_files.keys())
            assert {f["scope_class"] for f in mf["files"]} == {"portable_contract", "harness_template_mixed", "geo_etl_schema_example", "geo_etl_domain"}
            assert by_path["config/agent_harness_contract.yaml"]["scope_class"] == "portable_contract"
            assert by_path["docs/prompts/om_write.txt"]["scope_class"] == "portable_contract"
            assert by_path["docs/prompts/inv_plan.txt"]["scope_class"] == "harness_template_mixed"
            assert by_path["meta_prompt.yaml"]["scope_class"] == "harness_template_mixed"
            assert by_path["config/audit_rules.yaml"]["scope_class"] == "geo_etl_schema_example"
            assert by_path["docs/ssot/yaml/specs/tool/TOOL_DEVEX_17.yaml"]["scope_class"] == "geo_etl_domain"
            for rel_p, body in seed_files.items():
                copied = target_full / rel_p
                assert copied.is_file() and copied.read_text(encoding="utf-8") == body
                assert by_path[rel_p]["sha256"] == hashlib.sha256(body.encode("utf-8")).hexdigest()
            exp_bundle = hashlib.sha256("\n".join(f"{f['path']}:{f['sha256']}" for f in mf["files"]).encode("utf-8")).hexdigest()
            assert mf["bundle_sha256"] == exp_bundle

            # 2. scope=portable: only portable_contract + harness_template_mixed
            out_port = Path(tmp_dir) / "out_portable"
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                res_port = tool.publish(scope="portable", output_dir=out_port)
            assert res_port["status"] == "published" and res_port["manifest"]["source_scope"] == "portable"
            port_paths = {f["path"] for f in res_port["manifest"]["files"]}
            assert "config/audit_rules.yaml" not in port_paths and not any(p.startswith("docs/ssot/yaml/") for p in port_paths)
            assert {f["scope_class"] for f in res_port["manifest"]["files"]} == {"portable_contract", "harness_template_mixed"}
            assert res_port["manifest"]["file_count"] == 9

            # 3. --dry-run and --json: 0 disk write and valid JSON
            out_dry = Path(tmp_dir) / "out_dry"
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                rc_dry = publish_ssot_main(["--root-dir", sim.as_posix(), "--output-dir", out_dry.as_posix(), "--dry-run", "--json"])
            assert rc_dry == 0 and not out_dry.exists()
            dry_json = json.loads(capsys.readouterr().out)
            assert dry_json["status"] == "dry_run" and dry_json["manifest"]["build_id"] == "b661-lot292.1"

            # 4. build_id precedence: --build-id > GEO_ETL_BUILD_ID > HEAD subject (never batch_queue.parquet)
            out_prec = Path(tmp_dir) / "out_prec"
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "b700-lot300.2", "GEO_ETL_BATCH_ID": "ISO_ENV_BATCH"}, clear=False):
                r_env = tool.publish(output_dir=out_prec, dry_run=True)
                assert r_env["manifest"]["build_id"] == "b700-lot300.2" and r_env["manifest"]["lot_id"] == "lot300.2" and r_env["manifest"]["batch_id"] == "ISO_ENV_BATCH"
                r_cli = tool.publish(build_id="b701-lot301.3", output_dir=out_prec, dry_run=True)
                assert r_cli["manifest"]["build_id"] == "b701-lot301.3" and r_cli["manifest"]["lot_id"] == "lot301.3"
                r_manual = tool.publish(build_id="release-manual-v1", output_dir=out_prec, dry_run=True)
                assert r_manual["manifest"]["build_id"] == "release-manual-v1" and r_manual["manifest"]["lot_id"] == "release-manual-v1"

            # 5. Strict idempotence (mtime_ns unchanged, exit 0) vs Fail-Fast FileExistsError on divergence/corruption
            mtime_before = mf_path.stat().st_mtime_ns
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                rc_idem = publish_ssot_main(["--root-dir", sim.as_posix(), "--json"])
            assert rc_idem == 0 and mf_path.stat().st_mtime_ns == mtime_before
            assert json.loads(capsys.readouterr().out)["status"] == "already_published"

            with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-17\]"):
                tool.publish(build_id="b661-lot292.1", scope="portable")
            assert mf_path.stat().st_mtime_ns == mtime_before

            # Corrupt existing snapshot manifest -> FileExistsError without overwrite
            corrupt_dir = Path(tmp_dir) / "out_corrupt"
            (corrupt_dir / "b661-lot292.1").mkdir(parents=True)
            (corrupt_dir / "b661-lot292.1/ssot_manifest.json").write_text("{broken json", encoding="utf-8")
            with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-17\]"):
                tool.publish(build_id="b661-lot292.1", output_dir=corrupt_dir)

            # Divergent commit / bundle_sha256 for same build_id -> FileExistsError without overwrite
            (sim / "AGENTS.md").write_text("# AGENTS.md updated\n", encoding="utf-8")
            _git(sim, "add", "AGENTS.md")
            _git(sim, "commit", "-m", "b662-lot292.2: update_agents")
            with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-17\]"):
                tool.publish(build_id="b661-lot292.1")
            assert mf_path.stat().st_mtime_ns == mtime_before

            # 6. Fail-Fast rejections: dirty tree, invalid build_id/batch_id/scope, missing root, 0 files
            for bad_bid in ("", "unknown", "none", "b0-lot0.0", "../escape", "dir/sub"):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                    tool.publish(build_id=bad_bid, output_dir=out_dry, dry_run=True)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                tool.publish(build_id="b662-lot292.2", batch_id="unknown", output_dir=out_dry, dry_run=True)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                tool.publish(build_id="b662-lot292.2", scope="invalid_scope", output_dir=out_dry, dry_run=True)
            with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-17\]"):
                PublishSsotTool(root_dir=Path(tmp_dir) / "missing_root").publish(build_id="b662-lot292.2", dry_run=True)

            (sim / "dirty_untracked.txt").write_text("dirty\n", encoding="utf-8")
            with pytest.raises(RuntimeError, match=r"\[TOOL-DEVEX-17\]"):
                tool.publish(build_id="b662-lot292.2", output_dir=out_dry, dry_run=True)
            assert publish_ssot_main(["--root-dir", sim.as_posix(), "--build-id", "b662-lot292.2", "--dry-run"]) == 1
            assert "[TOOL-DEVEX-17]" in capsys.readouterr().err

            empty_repo = Path(tmp_dir) / "empty_repo"
            empty_repo.mkdir()
            _git(empty_repo, "init")
            _git(empty_repo, "config", "user.email", "test@geo-etl.local")
            _git(empty_repo, "config", "user.name", "GeoETL Tester")
            (empty_repo / "README.md").write_text("hi\n", encoding="utf-8")
            _git(empty_repo, "add", "README.md")
            _git(empty_repo, "commit", "-m", "b663-lot292.3: empty")
            with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-17\]"):
                PublishSsotTool(root_dir=empty_repo).publish(dry_run=True)

        # 7. Autonomous CLI without PYTHONPATH + make -n ssot-publish + MakeHelpTool parity
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        r_help = subprocess.run([sys.executable, "tools/publish_ssot.py", "--help"], cwd=str(repo_root), env=clean_env, capture_output=True, text=True, check=False)
        assert r_help.returncode == 0 and "--build-id" in r_help.stdout and "--scope" in r_help.stdout and "--dry-run" in r_help.stdout

        dry_base = subprocess.run(["make", "-n", "ssot-publish"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "python3 tools/publish_ssot.py" in dry_base and "--build-id" not in dry_base and "--dry-run" not in dry_base and "--json" not in dry_base
        dry_env = subprocess.run(["make", "-n", "ssot-publish"], cwd=str(repo_root), env={**os.environ, "build_id": "ENV_B", "scope": "portable", "dry_run": "1", "json": "1"}, capture_output=True, text=True, check=True).stdout
        assert "--build-id" not in dry_env and "--scope" not in dry_env and "--dry-run" not in dry_env and "--json" not in dry_env
        dry_opts = subprocess.run(["make", "-n", "ssot-publish", "build_id=b661-lot292.1", "scope=portable", "output_dir=tmp/ssot", "root_dir=.", "dry_run=1", "json=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert all(tok in dry_opts for tok in ('--build-id "b661-lot292.1"', '--scope "portable"', '--output-dir "tmp/ssot"', '--root-dir "."', "--dry-run", "--json"))
        dry_off = subprocess.run(["make", "-n", "ssot-publish", "dry_run=0", "json=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--dry-run" not in dry_off and "--json" not in dry_off

        mh = MakeHelpTool(root_dir=repo_root)
        assert mh.validate_makefile_docs() == []
        assert "make ssot-publish" in mh.render_help() and "$ make ssot-publish" in mh.render_help(show_examples=True)
