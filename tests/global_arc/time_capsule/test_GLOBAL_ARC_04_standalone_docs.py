# tests/global_arc/time_capsule/test_GLOBAL_ARC_04_standalone_docs.py

import os
from pathlib import Path
import re
import subprocess
from unittest.mock import patch
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from core.utils.logging import cli_doc_consolidator
from core.utils.utils_logging_cli import (
    get_latest_doc_version,
    resolve_current_build_id,
    resolve_ssot_dir,
)
from tests.base_test import BaseGeoETLTest
from tests.global_arc.time_capsule.mixin_time_capsule import TimeCapsuleSuiteMixin
from tools import base_tool
from tools.base_tool import BaseCLITool, resolve_current_build_id as resolve_tools_build_id
from tools.generate_docs import generate_capsule_docs, main as generate_docs_main


class TestGlobalArc04StandaloneDocs(TimeCapsuleSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-4] Validates standalone YAML + Markdown synchronization and zero HTML/Jinja2 generation."""

    def test_GLOBAL_ARC_04_generate_capsule_docs_standalone(self) -> None:
        latest_ver = get_latest_doc_version()

        # 1. Standalone refresh_yaml=True mode with ISO DAG detection and zero HTML
        run_dir = self.tmp_path / "ISO_STANDALONE"
        generate_capsule_docs(run_dir, latest_ver, refresh_yaml=True)

        for fname in ("parquet_contracts.yaml", "pipeline.yaml", "specs.yaml"):
            assert (run_dir / "yaml" / fname).is_file()
        pipeline_doc = yaml.safe_load((run_dir / "yaml" / "pipeline.yaml").read_text(encoding="utf-8"))
        assert pipeline_doc["document"]["active_dag"] == "iso"
        assert pipeline_doc["document"]["dag_prefix"] == "ISO"

        assert (run_dir / "md" / "README.md").is_file()
        for md_name in self.EXPECTED_MD_FILES:
            assert (run_dir / "md" / md_name).is_file()
        assert not (run_dir / "html").exists()
        assert list(run_dir.rglob("*.html")) == []

        # 2. preserve_yaml (refresh_yaml=False) keeps custom YAML marker while syncing Markdown
        specs_path = run_dir / "yaml" / "specs.yaml"
        specs_path.write_text("# custom_preserved_marker\n" + specs_path.read_text(encoding="utf-8"), encoding="utf-8")
        generate_capsule_docs(run_dir, latest_ver, refresh_yaml=False)
        assert specs_path.read_text(encoding="utf-8").startswith("# custom_preserved_marker\n")
        assert (run_dir / "md" / "README.md").is_file()
        assert not (run_dir / "html").exists()

        # 3. CLI entrypoint synchronization without HTML
        cli_run_dir = self.tmp_path / "ISO_CLI_SYNC"
        generate_docs_main(["--run-dir", str(cli_run_dir)])
        for fname in ("parquet_contracts.yaml", "pipeline.yaml", "specs.yaml"):
            assert (cli_run_dir / "yaml" / fname).is_file()
        assert (cli_run_dir / "md" / "README.md").is_file()
        assert not (cli_run_dir / "html").exists()
        assert list(cli_run_dir.rglob("*.html")) == []

        # 4. Accepted version formats (None, "ssot", build_id legacy/extended, legacy vX.XX) & build_id injection
        ext_bid = "b0766-lot325.0__geo-etl__20261223T153409"
        for idx, accepted_ver in enumerate((None, "ssot", "b211-lot144.1", ext_bid, "v1.62")):
            acc_dir = self.tmp_path / f"ISO_ACC_{idx}"
            generate_capsule_docs(acc_dir, accepted_ver, refresh_yaml=True)
            acc_pipe = yaml.safe_load((acc_dir / "yaml" / "pipeline.yaml").read_text(encoding="utf-8"))
            assert re.match(r"^b\d{1,5}-lot\d+\.\d+(?:__[a-z0-9_-]+__\d{8}T\d{6})?$", str(acc_pipe["document"]["build_id"]))
            if accepted_ver in ("b211-lot144.1", ext_bid):
                assert acc_pipe["document"]["build_id"] == accepted_ver

        # 5. Fail-Fast negative guards (anti-tautology)
        for bad_ver in ("1.62", "", "vfoo", "b-lot0", "b123456-lot1.0", "b0766-lot325.0__BAD__20261223T153409", "b0766-lot325.0__geo-etl__20261223"):
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-4\]"):
                generate_capsule_docs(run_dir, bad_ver, refresh_yaml=False)

        missing_yaml_dir = self.tmp_path / "ISO_NO_YAML"
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-4\]"):
            generate_capsule_docs(missing_yaml_dir, latest_ver, refresh_yaml=False)

        empty_root = self.tmp_path / "empty_repo_root"
        empty_root.mkdir(parents=True, exist_ok=True)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-4\]"):
            generate_capsule_docs(run_dir, latest_ver, root_dir=empty_root, refresh_yaml=False)

        # 6. Dual-read resolve_ssot_dir() & get_latest_doc_version() (docs/ssot/ > docs/v*.*)
        iso_root = self.tmp_path / "ssot_dual_read_root"
        (iso_root / "docs" / "v1.62").mkdir(parents=True, exist_ok=True)
        assert resolve_ssot_dir(iso_root) == iso_root / "docs" / "v1.62"
        assert get_latest_doc_version(iso_root / "docs") == "v1.62"
        (iso_root / "docs" / "ssot").mkdir(parents=True, exist_ok=True)
        assert resolve_ssot_dir(iso_root) == iso_root / "docs" / "ssot"
        assert get_latest_doc_version(iso_root / "docs") == "ssot"

        # 7. 5-level precedence chain of resolve_current_build_id() & BaseCLITool delegation
        bid_root = self.tmp_path / "build_id_chain_root"
        b_dir = bid_root / "data" / "batches" / "ISO_20261203_153859_lot144.1"
        b_dir.mkdir(parents=True, exist_ok=True)
        (b_dir / "batch_plan.yaml").write_text("build_id: b500-lot50.1\n", encoding="utf-8")
        q_path = bid_root / "data" / "batches" / "batch_queue.parquet"
        pq.write_table(
            pa.Table.from_pylist([
                {"batch_id": "ISO_20261203_150000_lot10.0", "lot": 10, "lot_minor": 0, "queue_rank": 100.0, "queued_at": "2026-12-03T15:00:00", "status": "DONE"},
                {"batch_id": "ISO_20261203_151000_lot10.1", "lot": 10, "lot_minor": 1, "queue_rank": 200.0, "queued_at": "2026-12-03T15:10:00", "status": "RUNNING"},
            ]),
            q_path,
        )
        with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "b999-lot99.9"}):
            assert resolve_current_build_id(bid_root, batch_dir=b_dir) == "b999-lot99.9"
        clean_env = {k: v for k, v in os.environ.items() if k != "GEO_ETL_BUILD_ID"}
        with patch.dict(os.environ, clean_env, clear=True):
            assert resolve_current_build_id(bid_root, batch_dir=b_dir) == "b500-lot50.1"
            assert resolve_current_build_id(bid_root) == "b2-lot10.1"
            pq.write_table(
                pa.Table.from_pylist([
                    {"batch_id": "ISO_20261203_150000_lot10.0", "lot": 10, "lot_minor": 0, "queue_rank": 100.0, "queued_at": "2026-12-03T15:00:00", "status": "DONE"},
                ]),
                q_path,
            )
            assert resolve_current_build_id(bid_root) == "b1-lot10.0"
            q_path.unlink()
            assert cli_doc_consolidator._GIT_BUILD_ID_RE.pattern == base_tool._GIT_BUILD_ID_RE.pattern
            assert resolve_current_build_id is cli_doc_consolidator.resolve_current_build_id
            for subj, exp_bid in (
                ("b747-lot320.5: legacy\n", "b747-lot320.5"),
                ("b217-lot144.7: update_readme_ssot_specs\n", "b217-lot144.7"),
                ("[b42-lot12.3] feat(core): test\n", "b42-lot12.3"),
                (f"{ext_bid}: ext\n", ext_bid),
                (f"[geo-etl] {ext_bid}: pfx\n", ext_bid),
                ("[geo-etl] [b42-lot12.3]: pfx_br\n", "b42-lot12.3"),
                ("b0766-lot325.0__isfyou-builder__20261223T153409 [isfyou-builder]: sfx\n", "b0766-lot325.0__isfyou-builder__20261223T153409"),
            ):
                git_ok = subprocess.CompletedProcess(args=["git"], returncode=0, stdout=subj, stderr="")
                with patch("core.utils.logging.cli_doc_consolidator.subprocess.run", return_value=git_ok), patch(
                    "tools.base_tool.subprocess.run", return_value=git_ok
                ):
                    core_res = resolve_current_build_id(bid_root)
                    tools_res = resolve_tools_build_id(bid_root)
                    assert core_res == tools_res == exp_bid
            for bad_msg in (
                "chore: untagged\n",
                "b42-lot12.3x: bad\n",
                "b123456-lot1.0: over\n",
                "b0766-lot325.0__BAD__20261223T153409: upper\n",
                "b0766-lot325.0__geo-etl__20261223: short\n",
            ):
                git_miss = subprocess.CompletedProcess(args=["git"], returncode=0, stdout=bad_msg, stderr="")
                with patch("core.utils.logging.cli_doc_consolidator.subprocess.run", return_value=git_miss), patch(
                    "tools.base_tool.subprocess.run", return_value=git_miss
                ):
                    core_res = resolve_current_build_id(bid_root)
                    tools_res = resolve_tools_build_id(bid_root)
                    assert core_res == tools_res == "b0-lot0.0"

        tool = BaseCLITool(root_dir=iso_root)
        assert tool.resolve_ssot_dir() == iso_root / "docs" / "ssot"
        with patch.dict(os.environ, {"GEO_ETL_BUILD_ID": "b211-lot144.1"}):
            assert tool.get_current_build_id() == "b211-lot144.1"

        # 8. Static guard: zero jinja2 imports and zero obsolete HTML templates
        assert "jinja2" not in Path("tools/generate_docs.py").read_text(encoding="utf-8").lower()
        assert "jinja2" not in Path("tools/mixins/generate_docs/mixin_yaml_loaders.py").read_text(encoding="utf-8").lower()
        assert list(Path("tools").rglob("*.html.j2")) == []
