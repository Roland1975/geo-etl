# tests/global_arc/time_capsule/test_GLOBAL_ARC_04_standalone_docs.py
# VERSION ID: 01

from tests.base_test import BaseGeoETLTest
from tests.global_arc.time_capsule.mixin_time_capsule import TimeCapsuleSuiteMixin
from tools.generate_docs import generate_html_docs


class TestGlobalArc04StandaloneDocs(TimeCapsuleSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-04] Validates standalone CLI mode (refresh_yaml=True) on a fresh run directory."""

    def test_GLOBAL_ARC_04_generate_html_docs_standalone(self) -> None:
        run_dir = self.tmp_path / "run_standalone"
        generate_html_docs(run_dir, "v1.10", refresh_yaml=True)

        assert (run_dir / "yaml" / "parquet_contracts.yaml").exists()
        assert (run_dir / "yaml" / "pipeline.yaml").exists()
        assert (run_dir / "yaml" / "specs.yaml").exists()
        assert (run_dir / "html" / "README.html").exists()
        assert (run_dir / "md" / "README.md").exists()