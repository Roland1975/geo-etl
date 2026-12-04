# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_test_binding_sync.py

from pathlib import Path
import re
from typing import List, Set
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tests.global_arc.ssot_sync.mixin_ssot_sync import SsotSyncSuiteMixin


class TestGlobalArc30TestBindingSync(SsotSyncSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-30] Bidirectional SSOT Specification <-> Pytest, Implementation Path & [TAG-ID] Synchronization."""

    def test_GLOBAL_ARC_30_test_binding_and_implementation_files_exist(self) -> None:
        specs_dir = self.latest_specs_dir()
        assert specs_dir.exists(), f"Specs directory missing: {specs_dir.as_posix()}"

        tests_dir = Path("tests")
        physical_test_files = {p.name: p for p in tests_dir.rglob("test_*.py")}
        assert len(physical_test_files) > 0, "No test_*.py files found in tests/."

        missing_targets: List[str] = []
        missing_impls: List[str] = []
        bound_test_names: Set[str] = set()
        declared_spec_ids: Set[str] = set()
        impl_path_re = re.compile(r"\b(?:config|core|executors|tools|tests|makefiles)/[A-Za-z0-9_./*-]+\.(?:py|sql|yaml|ini|csv|mk|j2|sh)\b")
        tag_re = re.compile(r"\[((?:GLOBAL-ARC|GLOBAL-CFG|GLOBAL-DEF|REG|TOOL)-[A-Z0-9_.-]+)\]")
        req_keys = {"id", "perimeters", "title", "description", "implementation", "test_binding"}

        for spec_file in sorted(specs_dir.rglob("*.yaml")):
            if spec_file.name == "00_document.yaml":
                continue
            data = yaml.safe_load(spec_file.read_text(encoding="utf-8")) or {}
            for spec in data.get("specifications", []):
                spec_id = str(spec.get("id", "UNKNOWN"))
                declared_spec_ids.add(spec_id)
                if not req_keys.issubset(spec.keys()) or "business_logic" in spec:
                    missing_impls.append(f"{spec_file.name} [{spec_id}] -> invalid spec keys {sorted(spec.keys())}")
                raw_impl = str(spec.get("implementation", "")).strip()
                for m_path in impl_path_re.findall(raw_impl):
                    if "*" in m_path:
                        if not list(Path(".").glob(m_path)):
                            missing_impls.append(f"{spec_file.name} [{spec_id}] -> glob '{m_path}' matched 0 files")
                    elif not Path(m_path).exists():
                        missing_impls.append(f"{spec_file.name} [{spec_id}] -> '{m_path}' does not exist")

                raw_binding = str(spec.get("test_binding", "N/A")).strip()
                if not raw_binding or raw_binding.upper() == "N/A":
                    missing_targets.append(f"{spec_file.name} [{spec_id}] -> forbidden test_binding='N/A'")
                    continue
                for token in [t.strip() for t in raw_binding.split(",") if t.strip()]:
                    resolved_test: Path | None = None
                    if "/" in token:
                        target_path = Path(token)
                        if not target_path.exists():
                            missing_targets.append(f"{spec_file.name} [{spec_id}] -> '{token}' (path not found)")
                        elif target_path.name.startswith("test_"):
                            bound_test_names.add(target_path.name)
                            resolved_test = target_path
                    else:
                        matches = list(tests_dir.rglob(token))
                        if not matches:
                            missing_targets.append(f"{spec_file.name} [{spec_id}] -> '{token}' (not found in tests/)")
                        else:
                            bound_test_names.add(token)
                            if token.startswith("test_"):
                                resolved_test = matches[0]
                    if resolved_test is not None and f"[{spec_id}]" not in resolved_test.read_text(encoding="utf-8"):
                        missing_targets.append(f"{spec_file.name} [{spec_id}] -> '{resolved_test.name}' missing '[{spec_id}]' tag")

        referenced_tags: Set[str] = set()
        unknown_tags: List[str] = []
        pipeline_dir = self.latest_pipeline_dir()
        for base in (Path("config"), Path("core"), Path("executors"), Path("tools"), Path("tests"), pipeline_dir, Path("docs/guides")):
            if not base.exists():
                continue
            for f in sorted(base.rglob("*")):
                if f.is_file() and f.suffix in (".py", ".sql", ".ini", ".yaml", ".md"):
                    for m_tag in tag_re.findall(f.read_text(encoding="utf-8")):
                        if m_tag.endswith("-X") or m_tag.endswith("_X"):
                            continue
                        referenced_tags.add(m_tag)
                        if m_tag not in declared_spec_ids:
                            unknown_tags.append(f"{f.as_posix()}: [{m_tag}]")

        orphan_tests = sorted(set(physical_test_files.keys()) - bound_test_names)
        unreferenced_specs = sorted(declared_spec_ids - referenced_tags)
        if missing_targets or orphan_tests or missing_impls or unknown_tags or unreferenced_specs:
            pytest.fail(
                f"[GLOBAL-ARC-30] SSOT sync violation: missing_tests={missing_targets}, "
                f"orphans={orphan_tests}, missing_impls={missing_impls}, "
                f"unknown_tags={unknown_tags}, unreferenced_specs={unreferenced_specs}"
            )