# tests/tool/batch_scheduler/test_TOOL_DEVEX_17_batch_auto_publish_ssot.py
"""[TOOL-DEVEX-17] Validates post-lot SSOT auto-publish hook in BatchSsotPublishMixin & BatchWorkerMixin."""

import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Dict
from unittest.mock import patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import render_canonical_om, write_exec_script
from tools.batch_scheduler import BATCH_QUEUE_SCHEMA, BATCH_STATE_SCHEMA, BatchSchedulerTool
from tools.mixins.batch_scheduler import BATCH_AUTO_PUBLISH_SSOT_ENV, SSOT_CONTRACT_REL_PATH, BatchSsotPublishMixin
from tools.mixins.publish_ssot import SSOT_INDEX_FILENAME, SSOT_MANIFEST_FILENAME
from tools.publish_ssot import PublishSsotTool


class TestToolDevex17BatchAutoPublishSsot(BaseGeoETLTest):
    """[TOOL-DEVEX-17] [GLOBAL-ARC-25] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Validates post-lot SSOT auto-publish hook."""

    def test_TOOL_DEVEX_17_batch_auto_publish_ssot(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        assert issubclass(BatchSchedulerTool, BatchSsotPublishMixin)
        assert len(BATCH_QUEUE_SCHEMA) == 29 and len(BATCH_STATE_SCHEMA) == 13

        # 0. Static AST guardrails: fractal ceilings, 0 base, 0 core.*/config.*, 0 .get() on contract
        mixin_p = repo_root / "tools/mixins/batch_scheduler/mixin_batch_ssot_publish.py"
        mixin_src = mixin_p.read_text(encoding="utf-8")
        assert len(mixin_src.splitlines()) <= 160
        m_tree = ast.parse(mixin_src)
        m_classes = [n for n in m_tree.body if isinstance(n, ast.ClassDef)]
        assert len(m_classes) == 1 and m_classes[0].bases == []
        assert [n for n in m_tree.body if isinstance(n, ast.FunctionDef)] == []
        m_defs = [n.name for n in ast.walk(m_tree) if isinstance(n, ast.FunctionDef)]
        assert len(m_defs) == 3 and set(m_defs) == {"load_ssot_publish_contract", "compute_lot_changed_files", "maybe_auto_publish_ssot"}
        for node in ast.walk(m_tree):
            if isinstance(node, ast.Import):
                assert all(a.name.split(".", 1)[0] not in ("core", "config") for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".", 1)[0] not in ("core", "config")
        assert all(tok not in mixin_src for tok in ("spc.get(", "loaded_doc.get(", "contract.get(", ": Callable", "NotImplementedError"))
        worker_src = (repo_root / "tools/mixins/batch_scheduler/mixin_batch_worker.py").read_text(encoding="utf-8")
        assert len(worker_src.splitlines()) <= 212
        assert len([n for n in ast.walk(ast.parse(worker_src)) if isinstance(n, ast.FunctionDef)]) == 4

        def _git(cwd: Path, *args: str) -> str:
            return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()

        def _make_step_script(sim_dir: Path, b_dir: Path, steps: list[tuple[str, str, str, str]]) -> str:
            py_exe, rp = sys.executable, repo_root.as_posix()
            cmds = ["#!/usr/bin/env bash", "set -euo pipefail", f"export PYTHONPATH={rp!r}"]
            for seq, rel_f, content, commit_msg in steps:
                abs_f = (sim_dir / rel_f).as_posix()
                cmds.append(f"{py_exe} -c \"from pathlib import Path; p=Path({abs_f!r}); p.parent.mkdir(parents=True, exist_ok=True); p.write_text({content!r}, encoding='utf-8')\"")
                cmds.append(f"git add -- {rel_f!r}")
                cmds.append(f"git commit -q -m {commit_msg!r}")
                cmds.append("SHA=$(git rev-parse --short HEAD)")
                cmds.append(f"{py_exe} -c \"from pathlib import Path; from tools.batch_scheduler import BatchSchedulerTool; BatchSchedulerTool(root_dir=Path({sim_dir.as_posix()!r})).update_step_state(Path({b_dir.as_posix()!r}), {seq!r}, 'DONE', exit_code=0, commit_sha='$SHA')\"")
            return "\n".join(cmds) + "\n"

        contract_text = (repo_root / SSOT_CONTRACT_REL_PATH).read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="batch_ssot_hook_") as tmp_dir:
            # 1. load_ssot_publish_contract(): None fallback, Fail-Fast ValueError, env toggles 0/1
            no_c_root = Path(tmp_dir) / "no_contract"
            no_c_root.mkdir()
            no_c_tool = BatchSchedulerTool(root_dir=no_c_root)
            assert no_c_tool.load_ssot_publish_contract() is None
            assert no_c_tool.maybe_auto_publish_ssot("ISO_0_lot1.0", no_c_root, pre_lot_head=None) == {"status": "skipped", "reason": "no_contract"}

            bad_c_root = Path(tmp_dir) / "bad_contract"
            (bad_c_root / "config").mkdir(parents=True)
            bad_c_p = bad_c_root / SSOT_CONTRACT_REL_PATH
            bad_c_tool = BatchSchedulerTool(root_dir=bad_c_root)
            for bad_yaml in ("ssot_publication_contract:\n  spec_id: TOOL-DEVEX-17\n", ":\n  - [unterminated\n", "other: true\n"):
                bad_c_p.write_text(bad_yaml, encoding="utf-8")
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                    bad_c_tool.load_ssot_publish_contract()
            bad_c_p.write_text(contract_text, encoding="utf-8")
            with patch.dict(os.environ, {BATCH_AUTO_PUBLISH_SSOT_ENV: "maybe"}, clear=False):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-17\]"):
                    bad_c_tool.load_ssot_publish_contract()
            with patch.dict(os.environ, {BATCH_AUTO_PUBLISH_SSOT_ENV: "0"}, clear=False):
                assert bad_c_tool.load_ssot_publish_contract()["enabled"] is False  # type: ignore[index]
            bad_c_p.write_text(contract_text.replace("auto_publish_on_lot_done: true", "auto_publish_on_lot_done: false"), encoding="utf-8")
            with patch.dict(os.environ, {BATCH_AUTO_PUBLISH_SSOT_ENV: ""}, clear=False):
                assert bad_c_tool.load_ssot_publish_contract()["enabled"] is False  # type: ignore[index]
            with patch.dict(os.environ, {BATCH_AUTO_PUBLISH_SSOT_ENV: "1"}, clear=False):
                assert bad_c_tool.load_ssot_publish_contract()["enabled"] is True  # type: ignore[index]

            # Build isolated Git repository with full SSOT contract & seed files
            sim = Path(tmp_dir) / "sim_repo"
            seed_files: Dict[str, str] = {
                SSOT_CONTRACT_REL_PATH: contract_text,
                "meta_prompt.yaml": "# meta_prompt.yaml\ndocument: {}\n",
                "AGENTS.md": "# AGENTS.md\n",
                "docs/ssot/prompt_initio.txt": "# docs/ssot/prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n",
                "docs/prompts/om_write.txt": "om_write\n",
                "docs/prompts/run_write.txt": "run_write\n",
                "docs/prompts/inv_write.txt": "inv_write\n",
                "docs/prompts/inv_read.txt": "inv_read\n",
                "docs/prompts/run_read.txt": "run_read\n",
                "docs/prompts/inv_plan.txt": "inv_plan\n",
                "docs/prompts/run_plan.txt": "run_plan\n",
                "docs/ssot/yaml/specs/tool/TOOL_DEVEX_17.yaml": "# TOOL_DEVEX_17\nspecifications: []\n",
                "tools/foo.py": "# tools/foo.py\nX = 1\n",
                "docs/missions/001_write_meta.md": render_canonical_om("docs/missions/001_write_meta.md", "001", "WRITE_COMMIT", "Write Meta"),
                "docs/missions/002_write_spec.md": render_canonical_om("docs/missions/002_write_spec.md", "002", "WRITE_COMMIT", "Write Spec"),
                "docs/missions/003_write_tool.md": render_canonical_om("docs/missions/003_write_tool.md", "003", "WRITE_COMMIT", "Write Tool"),
                "docs/missions/004_read_audit.md": render_canonical_om("docs/missions/004_read_audit.md", "004", "READ_ONLY", "Read Audit"),
                "docs/missions/005_plan_parent.md": render_canonical_om("docs/missions/005_plan_parent.md", "005", "READ_ONLY_PLAN", "Plan Parent"),
                ".gitignore": "data/\ntmp/\n",
            }
            for rel_p, body in seed_files.items():
                fp = sim / rel_p
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(body, encoding="utf-8")
            for gcmd in (("init", "-q"), ("config", "user.email", "t@geo.local"), ("config", "user.name", "Tester"), ("add", "-A"), ("commit", "-q", "-m", "b0-lot0.0: init")):
                _git(sim, *gcmd)
            tool = BatchSchedulerTool(root_dir=sim)
            pub_tool = PublishSsotTool(root_dir=sim)
            ssot_root = sim / "data/ssot"
            clean_env = {BATCH_AUTO_PUBLISH_SSOT_ENV: "", "GEO_ETL_BUILD_ID": "", "GEO_ETL_BATCH_ID": ""}

            # 2. Mono-mission WRITE_COMMIT modifying meta_prompt.yaml -> auto-published, verified, logged
            with patch.dict(os.environ, clean_env, clear=False):
                pre_head_1 = _git(sim, "rev-parse", "HEAD")
                lot1 = tool.plan_batch("001", auto_start=False, materialize=True)
                b1_id = next(r["build_id"] for r in tool.read_queue_rows() if r["batch_id"] == lot1.name)
                write_exec_script(lot1 / "run_batch.sh", _make_step_script(sim, lot1, [("01", "meta_prompt.yaml", "# meta_prompt.yaml\ndocument: {v: 2}\n", f"{b1_id}: write_meta")]))
                assert tool.run_worker_loop() == 0
            snap1 = ssot_root / b1_id
            assert snap1.is_dir() and (snap1 / SSOT_MANIFEST_FILENAME).is_file() and (ssot_root / SSOT_INDEX_FILENAME).is_file()
            assert pub_tool.verify_snapshot(snap1)["status"] == "verified"
            assert "✅ [SSOT AUTO-PUBLISH]" in (lot1 / "batch_master.log").read_text(encoding="utf-8")

            # 7. Strict idempotence: 2nd maybe_auto_publish_ssot() -> already_published & unchanged mtime_ns
            mf1 = snap1 / SSOT_MANIFEST_FILENAME
            mtime_before = mf1.stat().st_mtime_ns
            with patch.dict(os.environ, clean_env, clear=False):
                res_idem = tool.maybe_auto_publish_ssot(lot1.name, lot1, pre_lot_head=pre_head_1, build_id=b1_id, master_log=lot1 / "batch_master.log")
            assert res_idem["status"] == "already_published" and mf1.stat().st_mtime_ns == mtime_before

            # 3. Multi-mission K=2 (C1 touches TOOL_DEVEX_17.yaml, C2 touches tools/foo.py) -> 1 final publish on HEAD=C2
            with patch.dict(os.environ, clean_env, clear=False), patch.object(PublishSsotTool, "publish", autospec=True, wraps=PublishSsotTool.publish) as spy_pub:
                lot2 = tool.plan_batch("002,003", auto_start=False, materialize=True)
                b2_id = next(r["build_id"] for r in tool.read_queue_rows() if r["batch_id"] == lot2.name)
                write_exec_script(lot2 / "run_batch.sh", _make_step_script(sim, lot2, [
                    ("01", "docs/ssot/yaml/specs/tool/TOOL_DEVEX_17.yaml", "# TOOL_DEVEX_17\nspecifications: [v2]\n", f"{b2_id}: write_spec"),
                    ("02", "tools/foo.py", "# tools/foo.py\nX = 2\n", f"{b2_id}: write_tool"),
                ]))
                assert tool.run_worker_loop() == 0
                assert spy_pub.call_count == 1
            head_c2 = _git(sim, "rev-parse", "HEAD")
            snap2 = ssot_root / b2_id
            assert json.loads((snap2 / SSOT_MANIFEST_FILENAME).read_text(encoding="utf-8"))["git_commit"] == head_c2
            assert pub_tool.verify_snapshot(snap2)["status"] == "verified"

            # 4. Non-SSOT diff (tools/foo.py only) -> 0 publication, Skipped logged
            snaps_before = sorted(p.name for p in ssot_root.iterdir() if p.is_dir())
            with patch.dict(os.environ, clean_env, clear=False):
                lot3 = tool.plan_batch("003", auto_start=False, materialize=True)
                b3_id = next(r["build_id"] for r in tool.read_queue_rows() if r["batch_id"] == lot3.name)
                write_exec_script(lot3 / "run_batch.sh", _make_step_script(sim, lot3, [("01", "tools/foo.py", "# tools/foo.py\nX = 3\n", f"{b3_id}: tool_only")]))
                assert tool.run_worker_loop() == 0
            assert sorted(p.name for p in ssot_root.iterdir() if p.is_dir()) == snaps_before
            log3 = (lot3 / "batch_master.log").read_text(encoding="utf-8")
            assert "Skipped" in log3 and "non_ssot_diff" in log3

            # 5a. READ_ONLY, NO_CHANGES, and READ_ONLY_PLAN (with real commit_parent_plan_missions on docs/missions/050_*.md) -> 0 pub
            rp_exp = f"export PYTHONPATH={repo_root.as_posix()!r}\n"
            with patch.dict(os.environ, clean_env, clear=False):
                lot_ro = tool.plan_batch("004", auto_start=False, materialize=True)
                write_exec_script(lot_ro / "run_batch.sh", f"#!/usr/bin/env bash\n{rp_exp}{sys.executable} -c \"from pathlib import Path; from tools.batch_scheduler import BatchSchedulerTool; BatchSchedulerTool(root_dir=Path({sim.as_posix()!r})).update_step_state(Path({lot_ro.as_posix()!r}), '01', 'DONE', exit_code=0, commit_sha='READ_ONLY')\"\n")
                assert tool.run_worker_loop() == 0

                lot_nc = tool.plan_batch("001", auto_start=False, materialize=True)
                write_exec_script(lot_nc / "run_batch.sh", f"#!/usr/bin/env bash\n{rp_exp}{sys.executable} -c \"from pathlib import Path; from tools.batch_scheduler import BatchSchedulerTool; BatchSchedulerTool(root_dir=Path({sim.as_posix()!r})).update_step_state(Path({lot_nc.as_posix()!r}), '01', 'DONE', exit_code=0, commit_sha='NO_CHANGES')\"\n")
                assert tool.run_worker_loop() == 0

                lot_plan = tool.plan_batch("005", auto_start=False, materialize=True)
                child_rel = "docs/missions/050_spawned_child.md"
                child_body = render_canonical_om(child_rel, "050", "WRITE_COMMIT", "Spawned Child")
                write_exec_script(
                    lot_plan / "run_batch.sh",
                    f"#!/usr/bin/env bash\nset -euo pipefail\n{rp_exp}{sys.executable} - <<'PYEOF'\n"
                    f"from pathlib import Path\nfrom tools.batch_scheduler import BatchSchedulerTool\n"
                    f"root = Path({sim.as_posix()!r})\ncp = root / {child_rel!r}\ncp.write_text({child_body!r}, encoding='utf-8')\n"
                    f"BatchSchedulerTool(root_dir=root).commit_parent_plan_missions(Path({lot_plan.as_posix()!r}), '01', [cp], parent_slug='plan_parent')\nPYEOF\n",
                )
                assert tool.run_worker_loop() == 0
            assert sorted(p.name for p in ssot_root.iterdir() if p.is_dir()) == snaps_before
            plan_sha = next(r["commit_sha"] for r in tool.read_queue_rows() if r["batch_id"] == lot_plan.name)
            assert plan_sha not in ("", "READ_ONLY", "READ_ONLY_PLAN", "NO_CHANGES")
            assert "read_only_lot" in (lot_plan / "batch_master.log").read_text(encoding="utf-8")

            # 5b. FAILED (exit 1) and dirty tree -> 0 publication
            with patch.dict(os.environ, clean_env, clear=False):
                lot_fail = tool.plan_batch("001", auto_start=False, materialize=True)
                write_exec_script(lot_fail / "run_batch.sh", "#!/usr/bin/env bash\necho FAIL; exit 1\n")
                assert tool.run_worker_loop() == 1
            assert sorted(p.name for p in ssot_root.iterdir() if p.is_dir()) == snaps_before

            (sim / "untracked_dirty.txt").write_text("dirty\n", encoding="utf-8")
            with patch.dict(os.environ, clean_env, clear=False):
                res_dirty = tool.maybe_auto_publish_ssot(lot1.name, lot1, pre_lot_head=pre_head_1, build_id=b1_id)
            assert res_dirty == {"status": "skipped", "reason": "git_dirty"}
            (sim / "untracked_dirty.txt").unlink()

            # 6. Opt-out BATCH_AUTO_PUBLISH_SSOT=0 on WRITE_COMMIT modifying AGENTS.md -> 0 publication
            with patch.dict(os.environ, {**clean_env, BATCH_AUTO_PUBLISH_SSOT_ENV: "0"}, clear=False):
                lot_off = tool.plan_batch("001", auto_start=False, materialize=True)
                b_off_id = next(r["build_id"] for r in tool.read_queue_rows() if r["batch_id"] == lot_off.name)
                write_exec_script(lot_off / "run_batch.sh", _make_step_script(sim, lot_off, [("01", "AGENTS.md", "# AGENTS.md opt-out\n", f"{b_off_id}: opt_out")]))
                assert tool.run_worker_loop() == 0
            assert sorted(p.name for p in ssot_root.iterdir() if p.is_dir()) == snaps_before
            assert "disabled" in (lot_off / "batch_master.log").read_text(encoding="utf-8")

            # 8. Publish failure does not break a DONE lot: logs warning & returns status=error
            err_log = lot1 / "err_probe.log"
            with patch.dict(os.environ, clean_env, clear=False), patch.object(PublishSsotTool, "publish", side_effect=RuntimeError("[TOOL-DEVEX-17] simulated_err")):
                res_err = tool.maybe_auto_publish_ssot(lot1.name, lot1, pre_lot_head=pre_head_1, build_id=b1_id, master_log=err_log)
            assert res_err["status"] == "error" and res_err["reason"] == "publish_failed" and "simulated_err" in res_err["error"]
            assert "⚠️ [SSOT AUTO-PUBLISH]" in err_log.read_text(encoding="utf-8")
