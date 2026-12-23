# tests/tool/devex_cli/test_TOOL_DEVEX_17_publish_ssot.py
"""[TOOL-DEVEX-17] Validates tools/publish_ssot.py, SsotIndexAndVerifyMixin, INDEX.md, verify, .ssot-pin.json, contract YAML, and make ssot-publish."""

import ast, hashlib, json, os, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch
import pytest, yaml

from tests.base_test import BaseGeoETLTest
from tools.base_tool import BaseCLITool
from tools.make_help import MakeHelpTool
from tools.mixins.publish_ssot import (
    CONSUMER_PIN_SCHEMA_VERSION, REQUIRED_CONSUMER_PIN_KEYS, REQUIRED_MANIFEST_KEYS,
    SSOT_INDEX_FILENAME, SSOT_MANIFEST_FILENAME, SsotIndexAndVerifyMixin,
)
from tools.publish_ssot import PublishSsotTool, main as publish_ssot_main


class TestToolDevex17PublishSsot(BaseGeoETLTest):
    """[TOOL-DEVEX-17] [TOOL-DEVEX-01] [GLOBAL-ARC-27] Validates versioned SSOT publishing, INDEX.md, verify, consumer pin, and Makefile parity."""

    def test_TOOL_DEVEX_17_publish_ssot(self, capsys: pytest.CaptureFixture[str]) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        assert issubclass(PublishSsotTool, (SsotIndexAndVerifyMixin, BaseCLITool))

        # 0. Static AST boundary checks (0 core.*/config.* imports, def=4/4 mixin) + declarative ssot_publication_contract
        for rel_py in ("tools/publish_ssot.py", "tools/mixins/publish_ssot/mixin_ssot_index_and_verify.py"):
            src = (repo_root / rel_py).read_text(encoding="utf-8")
            assert len(src.splitlines()) <= 212
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    assert all(a.name.split(".", 1)[0] not in ("core", "config") for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert node.module.split(".", 1)[0] not in ("core", "config")
            if rel_py.endswith("mixin_ssot_index_and_verify.py"):
                classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
                assert len(classes) == 1 and classes[0].bases == []
                assert [n for n in tree.body if isinstance(n, ast.FunctionDef)] == []
                all_defs = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
                assert len(all_defs) == 4 and set(all_defs) == {"list_published_snapshots", "rebuild_ssot_index", "verify_snapshot", "write_consumer_pin"}

        ahc = yaml.safe_load((repo_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))
        spc = ahc["ssot_publication_contract"]
        assert spc["spec_id"] == "TOOL-DEVEX-17" and spc["master_repo"] == "geo-etl" and spc["output_rel_dir"] == "data/ssot"
        assert spc["index_filename"] == SSOT_INDEX_FILENAME and spc["manifest_filename"] == SSOT_MANIFEST_FILENAME
        assert spc["auto_publish_on_lot_done"] is True and spc["default_scope"] == "full" and spc["pin_symlink_active"] is False
        assert spc["trigger_path_prefixes"] == ["docs/ssot/yaml/specs/", "docs/ssot/yaml/pipeline/", "docs/prompts/"]
        assert set(spc["trigger_exact_files"]) == {"meta_prompt.yaml", "AGENTS.md", "config/agent_harness_contract.yaml", "config/audit_rules.yaml", "docs/ssot/prompt_initio.txt"}
        pin_schema = spc["consumer_pin_schema"]
        assert pin_schema["schema_version"] == CONSUMER_PIN_SCHEMA_VERSION and pin_schema["default_filename"] == ".ssot-pin.json"
        assert set(pin_schema["required_fields"]) == REQUIRED_CONSUMER_PIN_KEYS

        def _git(cwd: Path, *args: str) -> str:
            return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()

        with tempfile.TemporaryDirectory(prefix="ssot_pub_test_") as tmp_dir:
            sim = Path(tmp_dir) / "sim_repo"
            sim.mkdir(parents=True)
            _git(sim, "init")
            _git(sim, "config", "user.email", "test@geo-etl.local")
            _git(sim, "config", "user.name", "GeoETL Tester")

            seed_files = {
                "config/agent_harness_contract.yaml": "# config/agent_harness_contract.yaml\nauto_spawn_read_only_contract: {}\n",
                "docs/prompts/om_write.txt": "om_write template\n", "docs/prompts/run_plan.txt": "run_plan template\n",
                "docs/prompts/run_read.txt": "run_read template\n", "meta_prompt.yaml": "# meta_prompt.yaml\ndocument: {}\n",
                "AGENTS.md": "# AGENTS.md\n", "docs/ssot/prompt_initio.txt": "# docs/ssot/prompt_initio.txt\n",
                "docs/prompts/inv_plan.txt": "inv_plan template\n", "docs/prompts/run_write.txt": "run_write template\n",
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
            stale_q = sim / "data/batches/batch_queue.parquet"
            stale_q.parent.mkdir(parents=True, exist_ok=True)
            stale_q.write_bytes(b"b100-lot10.0_stale_queue_sentinel")
            tool = PublishSsotTool(root_dir=sim)

            # 1. scope=full publication: 16 manifest fields, 4 scope_class, SHA-256, INDEX.md (0 active symlink)
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                res_full = tool.publish(scope="full", batch_id="ISO_20261220_150642_lot292.1")
            assert res_full["status"] == "published" and res_full["index_path"].endswith("data/ssot/INDEX.md")
            target_full, ssot_root = sim / "data/ssot/b661-lot292.1", sim / "data/ssot"
            assert target_full.is_dir() and list(ssot_root.glob("*.tmp.*")) == [] and not (ssot_root / "active").exists()
            idx_txt = (ssot_root / SSOT_INDEX_FILENAME).read_text(encoding="utf-8")
            mf_path = target_full / SSOT_MANIFEST_FILENAME
            mf = json.loads(mf_path.read_text(encoding="utf-8"))
            assert set(mf.keys()) == REQUIRED_MANIFEST_KEYS and mf["schema_version"] == "1.0" and mf["source_scope"] == "full"
            assert mf["build_id"] == "b661-lot292.1" and mf["lot_id"] == "lot292.1" and mf["batch_id"] == "ISO_20261220_150642_lot292.1"
            assert mf["git_commit"] == head_sha and mf["git_commit_short"] == head_sha[:8] and mf["git_dirty"] is False
            assert mf["published_at_utc"].endswith("Z") and "+" in mf["published_at_brussels"]
            assert mf["file_count"] == len(seed_files) and mf["total_bytes"] == sum(len(v.encode("utf-8")) for v in seed_files.values())
            assert all(tok in idx_txt for tok in ("b661-lot292.1", mf["bundle_sha256"], ".ssot-pin.json", "active"))
            by_path = {f["path"]: f for f in mf["files"]}
            assert [f["path"] for f in mf["files"]] == sorted(seed_files.keys())
            assert {f["scope_class"] for f in mf["files"]} == {"portable_contract", "harness_template_mixed", "geo_etl_schema_example", "geo_etl_domain"}
            for rel_p, body in seed_files.items():
                assert (target_full / rel_p).read_text(encoding="utf-8") == body
                assert by_path[rel_p]["sha256"] == hashlib.sha256(body.encode("utf-8")).hexdigest()
            assert mf["bundle_sha256"] == hashlib.sha256("\n".join(f"{f['path']}:{f['sha256']}" for f in mf["files"]).encode("utf-8")).hexdigest()

            # 2. scope=portable + --dry-run (0 disk write, 0 INDEX.md)
            out_port, out_dry = Path(tmp_dir) / "out_portable", Path(tmp_dir) / "out_dry"
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                res_port = tool.publish(scope="portable", output_dir=out_port)
                rc_dry = publish_ssot_main(["--root-dir", sim.as_posix(), "--output-dir", out_dry.as_posix(), "--dry-run", "--json"])
            assert res_port["status"] == "published" and res_port["manifest"]["file_count"] == 9 and (out_port / SSOT_INDEX_FILENAME).is_file()
            assert {f["scope_class"] for f in res_port["manifest"]["files"]} == {"portable_contract", "harness_template_mixed"}
            assert rc_dry == 0 and not out_dry.exists() and json.loads(capsys.readouterr().out)["status"] == "dry_run"

            # 3. build_id precedence: --build-id > HEAD subject bN-lotX.Y > GEO_ETL_BUILD_ID (manual commit only; 0 READ_ONLY poisoning)
            out_prec = Path(tmp_dir) / "out_prec"
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "b701-lot306.0", "GEO_ETL_BATCH_ID": "ISO_READ_ONLY_BATCH"}, clear=False):
                r_head = tool.publish(output_dir=out_prec, dry_run=True)
                assert r_head["manifest"]["build_id"] == "b661-lot292.1" and r_head["manifest"]["lot_id"] == "lot292.1" and r_head["manifest"]["batch_id"] is None
                r_cli = tool.publish(build_id="b701-lot301.3", output_dir=out_prec, dry_run=True)
                assert r_cli["manifest"]["build_id"] == "b701-lot301.3" and r_cli["manifest"]["lot_id"] == "lot301.3" and r_cli["manifest"]["batch_id"] is None
                r_man = tool.publish(build_id="release-manual-v1", output_dir=out_prec, dry_run=True)
                assert r_man["manifest"]["build_id"] == "release-manual-v1" and r_man["manifest"]["lot_id"] == "release-manual-v1"
                r_ext = tool.publish(build_id="b0766-lot325.0__geo-etl__20261223T153409", output_dir=out_prec, dry_run=True)
                assert r_ext["manifest"]["build_id"] == "b0766-lot325.0__geo-etl__20261223T153409" and r_ext["manifest"]["lot_id"] == "lot325.0"
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "b661-lot292.1", "GEO_ETL_BATCH_ID": "ISO_MATCH_BATCH"}, clear=False):
                assert tool.publish(output_dir=out_prec, dry_run=True)["manifest"]["batch_id"] == "ISO_MATCH_BATCH"
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                for subj, exp_bid, exp_lot in (("b747-lot320.5: legacy", "b747-lot320.5", "lot320.5"), ("[b42-lot12.3] bracket", "b42-lot12.3", "lot12.3"), ("b0766-lot325.0__geo-etl__20261223T153409: ext", "b0766-lot325.0__geo-etl__20261223T153409", "lot325.0"), ("[geo-etl] b0766-lot325.0__geo-etl__20261223T153409: pfx", "b0766-lot325.0__geo-etl__20261223T153409", "lot325.0"), ("b0766-lot325.0__isfyou-builder__20261223T153409 [isfyou-builder]: sfx", "b0766-lot325.0__isfyou-builder__20261223T153409", "lot325.0")):
                    with patch.object(PublishSsotTool, "_run_git", side_effect=lambda _r, a, _s=subj: "" if a[0] == "status" else ("a" * 40 if a == ["rev-parse", "HEAD"] else ("main" if a[0] == "rev-parse" else _s))):
                        pv = tool.resolve_git_provenance()
                    assert pv["build_id"] == exp_bid and pv["lot_id"] == exp_lot
                for bad_subj in ("chore: untagged", "b42-lot12.3x: bad", "b123456-lot1.0: over", "b0766-lot325.0__BAD__20261223T153409: upper", "b0766-lot325.0__geo-etl__20261223: short"):
                    with patch.object(PublishSsotTool, "_run_git", side_effect=lambda _r, a, _s=bad_subj: "" if a[0] == "status" else ("a" * 40 if a == ["rev-parse", "HEAD"] else ("main" if a[0] == "rev-parse" else _s))), pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                        tool.resolve_git_provenance()

            # 4. Strict idempotence (mtime_ns unchanged + INDEX.md backfill) vs Fail-Fast divergence/corruption
            mtime_before = mf_path.stat().st_mtime_ns
            (ssot_root / SSOT_INDEX_FILENAME).unlink()
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                rc_idem = publish_ssot_main(["--root-dir", sim.as_posix(), "--json"])
            assert rc_idem == 0 and mf_path.stat().st_mtime_ns == mtime_before and (ssot_root / SSOT_INDEX_FILENAME).is_file()
            assert json.loads(capsys.readouterr().out)["status"] == "already_published"
            with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-17\]"):
                tool.publish(build_id="b661-lot292.1", scope="portable")
            corrupt_dir = Path(tmp_dir) / "out_corrupt"
            (corrupt_dir / "b661-lot292.1").mkdir(parents=True)
            (corrupt_dir / "b661-lot292.1/ssot_manifest.json").write_text("{broken json", encoding="utf-8")
            with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-17\]"):
                tool.publish(build_id="b661-lot292.1", output_dir=corrupt_dir)

            # 5. Second commit + --list, --verify, --write-pin round-trip, and Fail-Fast tamper/orphan/symlink/pin rejections
            (sim / "AGENTS.md").write_text("# AGENTS.md updated\n", encoding="utf-8")
            _git(sim, "add", "AGENTS.md")
            _git(sim, "commit", "-m", "b662-lot292.2: update_agents")
            with pytest.raises(FileExistsError, match=r"\[TOOL-DEVEX-17\]"):
                tool.publish(build_id="b661-lot292.1")
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                res_v2 = tool.publish(scope="full")
            assert res_v2["status"] == "published" and publish_ssot_main(["--root-dir", sim.as_posix(), "--list", "--json"]) == 0
            listed = json.loads(capsys.readouterr().out)
            assert listed["count"] == 2 and {s["build_id"] for s in listed["snapshots"]} == {"b661-lot292.1", "b662-lot292.2"}
            assert publish_ssot_main(["--root-dir", sim.as_posix(), "--list"]) == 0 and "b662-lot292.2" in capsys.readouterr().out

            pin_p = Path(tmp_dir) / "consumer_app/.ssot-pin.json"
            assert publish_ssot_main(["--root-dir", sim.as_posix(), "--verify", "b661-lot292.1", "--expected-sha256", mf["bundle_sha256"], "--write-pin", pin_p.as_posix(), "--json"]) == 0
            ver_out = json.loads(capsys.readouterr().out)
            assert ver_out["status"] == "verified" and pin_p.is_file() and set(ver_out["pin"].keys()) == REQUIRED_CONSUMER_PIN_KEYS
            assert publish_ssot_main(["--root-dir", sim.as_posix(), "--verify", target_full.as_posix(), "--pin-file", pin_p.as_posix(), "--json"]) == 0
            assert json.loads(capsys.readouterr().out)["pin_verified"] is True

            bad_pin = Path(tmp_dir) / "consumer_app/bad.ssot-pin.json"
            bad_pin.write_text(json.dumps({**ver_out["pin"], "bundle_sha256": "0" * 64}), encoding="utf-8")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                tool.verify_snapshot(target_full, expected_sha256="f" * 64)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                tool.verify_snapshot(target_full, pin_file=bad_pin)
            orphan = target_full / "stray_orphan.txt"
            orphan.write_text("stray\n", encoding="utf-8")
            with pytest.raises(ValueError, match=r"orphan"):
                tool.verify_snapshot(target_full)
            orphan.unlink()
            sym = target_full / "bad_link"
            sym.symlink_to(target_full / "AGENTS.md")
            with pytest.raises(ValueError, match=r"symlink"):
                tool.verify_snapshot(target_full)
            sym.unlink()
            (target_full / "AGENTS.md").write_text("# TAMPERED\n", encoding="utf-8")
            refused_pin = Path(tmp_dir) / "consumer_app/refused.ssot-pin.json"
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                tool.write_consumer_pin(target_full, refused_pin)
            assert not refused_pin.exists()

            # 6. Manual commit fallback to GEO_ETL_BUILD_ID + Fail-Fast CLI/tree/token/empty rejections
            (sim / "AGENTS.md").write_text("# AGENTS.md manual\n", encoding="utf-8")
            _git(sim, "add", "AGENTS.md")
            _git(sim, "commit", "-m", "manual commit 025 without batch prefix")
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "b700-lot300.2", "GEO_ETL_BATCH_ID": "ISO_ENV_BATCH"}, clear=False):
                r_env = tool.publish(output_dir=out_prec, dry_run=True)
                assert r_env["manifest"]["build_id"] == "b700-lot300.2" and r_env["manifest"]["batch_id"] == "ISO_ENV_BATCH"
            with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}, clear=False):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                    tool.publish(output_dir=out_prec, dry_run=True)
            for bad_args in (["--list", "--dry-run"], ["--expected-sha256", "abc"], ["--write-pin", pin_p.as_posix(), "--dry-run"]):
                assert publish_ssot_main(["--root-dir", sim.as_posix(), *bad_args]) == 1 and "[TOOL-DEVEX-17]" in capsys.readouterr().err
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

        # 7. Autonomous CLI without PYTHONPATH + make -n ssot-publish (all flags & anti-bleed) + MakeHelpTool parity
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        r_help = subprocess.run([sys.executable, "tools/publish_ssot.py", "--help"], cwd=str(repo_root), env=clean_env, capture_output=True, text=True, check=False)
        assert r_help.returncode == 0 and all(f in r_help.stdout for f in ("--build-id", "--list", "--verify", "--expected-sha256", "--pin-file", "--write-pin"))
        dry_env = subprocess.run(
            ["make", "-n", "ssot-publish"], cwd=str(repo_root),
            env={**os.environ, "build_id": "ENV_B", "scope": "portable", "verify": "b1", "expected_sha256": "abc", "pin_file": "p.json", "write_pin": "w.json", "list": "1", "dry_run": "1", "json": "1"},
            capture_output=True, text=True, check=True,
        ).stdout
        assert "python3 tools/publish_ssot.py" in dry_env and all(f not in dry_env for f in ("--build-id", "--scope", "--verify", "--expected-sha256", "--pin-file", "--write-pin", "--list", "--dry-run", "--json"))
        dry_opts = subprocess.run(
            ["make", "-n", "ssot-publish", "build_id=b661-lot292.1", "scope=portable", "output_dir=tmp/ssot", "root_dir=.", "verify=b661-lot292.1", "expected_sha256=deadbeef", "pin_file=p.json", "write_pin=.ssot-pin.json", "list=1", "dry_run=1", "json=1"],
            cwd=str(repo_root), capture_output=True, text=True, check=True,
        ).stdout
        assert all(t in dry_opts for t in ('--build-id "b661-lot292.1"', '--scope "portable"', '--output-dir "tmp/ssot"', '--root-dir "."', '--verify "b661-lot292.1"', '--expected-sha256 "deadbeef"', '--pin-file "p.json"', '--write-pin ".ssot-pin.json"', "--list", "--dry-run", "--json"))
        dry_off = subprocess.run(["make", "-n", "ssot-publish", "list=0", "dry_run=0", "json=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--list" not in dry_off and "--dry-run" not in dry_off and "--json" not in dry_off
        mh = MakeHelpTool(root_dir=repo_root)
        assert mh.validate_makefile_docs() == [] and "make ssot-publish" in mh.render_help() and "$ make ssot-publish" in mh.render_help(show_examples=True)
