# tests/global_arc/time_capsule/test_GLOBAL_ARC_04_standalone_docs.py

from pathlib import Path
import pytest
import yaml

from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tests.global_arc.time_capsule.mixin_time_capsule import TimeCapsuleSuiteMixin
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

        # 4. Fail-Fast negative guards (anti-tautology)
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-4\]"):
            generate_capsule_docs(run_dir, "1.62", refresh_yaml=False)

        missing_yaml_dir = self.tmp_path / "ISO_NO_YAML"
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-4\]"):
            generate_capsule_docs(missing_yaml_dir, latest_ver, refresh_yaml=False)

        empty_root = self.tmp_path / "empty_repo_root"
        empty_root.mkdir(parents=True, exist_ok=True)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-4\]"):
            generate_capsule_docs(run_dir, latest_ver, root_dir=empty_root, refresh_yaml=False)

        # 5. Static guard: zero jinja2 imports and zero obsolete HTML templates
        assert "jinja2" not in Path("tools/generate_docs.py").read_text(encoding="utf-8").lower()
        assert "jinja2" not in Path("tools/mixins/generate_docs/mixin_yaml_loaders.py").read_text(encoding="utf-8").lower()
        assert list(Path("tools").rglob("*.html.j2")) == []
