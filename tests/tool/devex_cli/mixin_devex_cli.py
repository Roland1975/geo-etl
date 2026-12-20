# tests/tool/devex_cli/mixin_devex_cli.py

import functools, json, os, re, subprocess, sys, types
from pathlib import Path
from typing import Any, Dict, List, Tuple

from tests.base_test import BaseGeoETLTest
from tools.base_tool import BaseCLITool
from tools.make_help import MAKEFILE_SECTIONS, MakeHelpTool


class DevexCliSuiteMixin(BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-35] Shared fixtures for DevEx CLI override and validation export tests."""

    EXECUTION_ORDER: List[Any] = [
        {"idx": 0, "id": "ingest_overture_transit"},
        {"idx": 12, "id": "filter_entity_store"},
    ]

    def setup_mock_ini_environment(self) -> Tuple[Path, Path, str, str]:
        ini_dir = self.tmp_path / "ini"
        ini_dir.mkdir(parents=True, exist_ok=True)
        runs_dir = self.tmp_path / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)

        (ini_dir / "00_dags.ini").write_text(
            "[dag]\n"
            'execution_order = [{"idx": 0, "id": "ingest_overture_transit"}, {"idx": 12, "id": "filter_entity_store"}]\n'
            "[dags]\n"
            'registry = ["iso"]\n'
            "default_dag = iso\n"
            "[dags.iso]\n"
            "prefix = ISO\n"
            "order_key = dag.execution_order\n"
            'run_id_fields = ["global.overture_release", "global.overture_source_dataset", "global.active_toi"]\n'
            "requires_infra_preflight = true\n"
            "requires_overture_preflight = true\n"
            "requires_footprint_preflight = true\nrequires_iso_parent_preflight = false\n",
            encoding="utf-8",
        )
        (ini_dir / "00_global.ini").write_text(
            "[global]\n"
            "active_toi = uccle_commune\n"
            "overture_release = 2026-10-21.0\n"
            "overture_source_dataset = uccle_commune\n"
            "toi_uccle_commune = [4.3100, 50.7600, 4.4000, 50.8300]\n"
            "halo_buffer_km = 0.0\n"
            "output_base_dir = data/runs\n",
            encoding="utf-8",
        )
        ingest_raw = (
            "[ingest_overture_transit]\n"
            "enabled = True\n"
            "depends_on = []\n"
            "overture_release = 2026-10-21.0\n"
            "overture_source_dataset = uccle_commune\n"
        )
        (ini_dir / "ingest_overture_transit.ini").write_text(ingest_raw, encoding="utf-8")

        filter_raw = (
            "[filter_entity_store]\n"
            "enabled = True\n"
            'depends_on = ["ingest_overture_transit"]\n'
            "load_ingest_overture_transit_current_run = True\n"
            "fallback_ingest_overture_transit_dir = data/in/ingest_overture_transit_stable\n"
            "fallback_dir = data/in/filter_entity_store_stable\n"
        )
        (ini_dir / "filter_entity_store.ini").write_text(filter_raw, encoding="utf-8")
        return ini_dir, runs_dir, ingest_raw, filter_raw

    def assert_makefiles_english_doc_contract(self, repo_root: Path) -> None:
        expected_counts = {
            "makefiles/00_helpers.mk": 41,
            "makefiles/01_dag_overture.mk": 10,
            "makefiles/02_dag_infra.mk": 18,
            "makefiles/03_dag_iso.mk": 6,
            "makefiles/04_dag_exports.mk": 5,
            "makefiles/05_batch.mk": 11,
        }
        accent_re = re.compile(r"[àâäçéèêëîïôöùûüÿœæÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŸŒÆ]")
        typo_re = re.compile(r"Usage\s+:|\b(?:Filtrage|mot-clé)\b")
        target_re = re.compile(r"^([a-zA-Z0-9_-]+)\s*:(?!=)")
        total_phony = 0

        for rel_path, expected_n in expected_counts.items():
            lines = (repo_root / rel_path).read_text(encoding="utf-8").splitlines()
            phony: List[str] = []
            for ln in lines:
                if ln.startswith(".PHONY:"):
                    phony.extend(ln.split(":", 1)[1].split())
            assert len(phony) == expected_n, f"{rel_path}: expected {expected_n} .PHONY targets, got {len(phony)}"
            total_phony += len(phony)
            phony_set = set(phony)
            for idx, ln in enumerate(lines):
                m = target_re.match(ln)
                if not m or m.group(1) not in phony_set:
                    continue
                t = m.group(1)
                block: List[str] = []
                j = idx - 1
                while j >= 0 and lines[j].lstrip().startswith("#"):
                    block.append(lines[j].strip())
                    j -= 1
                block.reverse()
                purpose_lines = [b.split("# Purpose:", 1)[1].strip() for b in block if b.startswith("# Purpose:")]
                assert len(purpose_lines) == 1 and purpose_lines[0], f"{rel_path}:{t} missing non-empty # Purpose:"
                assert any(b.startswith("# Examples:") for b in block), f"{rel_path}:{t} missing # Examples:"
                ex_idx = next(k for k, b in enumerate(block) if b.startswith("# Examples:"))
                ex_lines = [b[1:].strip() for b in block[ex_idx + 1:] if b.startswith("#")]
                valid_ex = [ex for ex in ex_lines if ex == f"make {t}" or ex.startswith(f"make {t} ")]
                assert len(valid_ex) >= 2, f"{rel_path}:{t} needs >=2 'make {t}' examples, got {valid_ex}"
        assert total_phony == 91
        mk4_txt = (repo_root / "makefiles/04_dag_exports.mk").read_text(encoding="utf-8")
        assert "portals=datarade" in mk4_txt and "[portals=datarade]" in mk4_txt and "portals=snowflake" not in mk4_txt and "portals=all" not in mk4_txt
        assert "[TOOL-DEVEX-15]" in (repo_root / "tools/sandbox_validator.py").read_text(encoding="utf-8")

        for scan_rel in ("Makefile", *expected_counts.keys()):
            for lineno, ln in enumerate((repo_root / scan_rel).read_text(encoding="utf-8").splitlines(), start=1):
                if ln.lstrip().startswith("#") or "echo" in ln:
                    assert not accent_re.search(ln), f"French accent in {scan_rel}:{lineno}: {ln}"
                assert not typo_re.search(ln), f"French typography/lexicon in {scan_rel}:{lineno}: {ln}"

        help_std = subprocess.run(["make", "help"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        positions = [help_std.index(f"[{title}]") for _rel, title in MAKEFILE_SECTIONS]
        assert positions == sorted(positions), f"Canonical section order violated: {positions}"

        help_ex = subprocess.run(["make", "help", "examples=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "$ make help examples=1" in help_ex and "$ make iso-activate" in help_ex and "$ make iso" in help_ex and "$ make etl-activate" not in help_ex
        assert len(help_ex.splitlines()) > len(help_std.splitlines())

        no_pypath_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        for flag in ("--help", "--check"):
            res = subprocess.run([sys.executable, "tools/make_help.py", flag], cwd=str(repo_root), env=no_pypath_env, capture_output=True, text=True)
            assert res.returncode == 0, f"tools/make_help.py {flag} failed without PYTHONPATH: {res.stdout}{res.stderr}"
        assert issubclass(MakeHelpTool, BaseCLITool)

        # Negative tests (anti-tautology): missing # Purpose:, <2 examples, French accent/typo, excluded alias & unlisted non-.PHONY targets
        for case_name, mk0_body, expected_tok in (
            ("missing_purpose", ".PHONY: alpha\n# Examples:\n#   make alpha\n#   make alpha x=1\nalpha:\n\t@echo ok\n", ""),
            ("too_few_examples", ".PHONY: alpha\n# Purpose: Alpha task\n# Examples:\n#   make alpha\nalpha:\n\t@echo ok\n", ""),
            ("french_typo", ".PHONY: alpha\n# Purpose: Alpha task\n# Examples:\n#   make alpha\n#   make alpha x=1\nalpha:\n\t@echo \"Usage : Filtrage été\"\n", ""),
            ("excluded_alias", ".PHONY: etl-activate\n# Purpose: Alias\n# Examples:\n#   make etl-activate\n#   make etl-activate stages=0\netl-activate:\n\t@echo ok\n", ""),
            ("unlisted_non_phony", ".PHONY: alpha\n# Purpose: Alpha task\n# Examples:\n#   make alpha\n#   make alpha x=1\nalpha:\n\t@echo ok\nstray-target:\n\t@echo bad\n", "stray-target"),
            ("unlisted_multi_target", ".PHONY: alpha\n# Purpose: Alpha task\n# Examples:\n#   make alpha\n#   make alpha x=1\nalpha:\n\t@echo ok\nexport_validate stray-multi:\n\t@echo bad\n", "stray-multi"),
        ):
            bad_ws = self.tmp_path / f"bad_mk_{case_name}"
            (bad_ws / "makefiles").mkdir(parents=True, exist_ok=True)
            (bad_ws / "Makefile").write_text("# Makefile\n", encoding="utf-8")
            (bad_ws / "makefiles/00_helpers.mk").write_text(f"# makefiles/00_helpers.mk\n{mk0_body}", encoding="utf-8")
            for rel, _title in MAKEFILE_SECTIONS[1:]:
                (bad_ws / rel).write_text(f"# {rel}\n.PHONY:\n", encoding="utf-8")
            mh_bad = MakeHelpTool(root_dir=bad_ws)
            assert mh_bad.execute(check=True) == 1, f"Expected check failure for {case_name}"
            if expected_tok:
                assert any(expected_tok in issue for issue in mh_bad.validate_makefile_docs()), f"Missing {expected_tok} in issues for {case_name}"

    def _stage40_fake_popen(self, val_out: Path, captured_cmds: List[List[str]], mock_state: Dict[str, Any], cmd: List[str], **_kw: Any) -> Any:
        captured_cmds.append(list(cmd))
        if mock_state["popen_rc"] == 0 and not mock_state.get("popen_timeout") and not mock_state.get("stream_err"):
            for sub in ("datarade/assets", "datarade/reports", "datarade/docs/portal/assets", "_internal_qa/reports"):
                (val_out / sub).mkdir(parents=True, exist_ok=True)
            (val_out / "datarade/assets/01_layers_res12.png").write_bytes(b"PNG_ASSET_datarade")
            (val_out / "datarade/reports/coverage_map_datarade.png").write_bytes(b"PNG_MAP_datarade")
            (val_out / "datarade/docs/portal/assets/dr_sample_brussels_free_sample_m1.png").write_bytes(b"PNG_MINIMAP_1200x560")
            (val_out / "_internal_qa/reports/commercial_lots_map.png").write_bytes(b"PNG_LOTS_ROOT")
            rep = {"status": mock_state["verdict"], "global_status": mock_state["verdict"], "exit_code": 0 if mock_state["verdict"] == "PASS" else 1, "gates": {"hygiene": {"status": "PASS", "elapsed_s": 0.1}, "flat_portal": {"status": "PASS", "elapsed_s": 0.1}, "1a": {"status": "PASS", "elapsed_s": 0.1}, "5": {"status": "PASS", "elapsed_s": 0.2}}}
            (val_out / "sandbox_validation_report.json").write_text(json.dumps(rep), encoding="utf-8")
        stream_it = (ln if not mock_state.get("stream_err") else (_ for _ in ()).throw(mock_state["stream_err"]) for ln in ["[REG-EXP-04] PASS\n"])
        wait_fn = lambda timeout=None: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, timeout or 1)) if mock_state.get("popen_timeout") else mock_state["popen_rc"]
        return types.SimpleNamespace(stdout=stream_it, wait=wait_fn, poll=lambda: (-9 if mock_state.get("killed") else None), kill=lambda: mock_state.__setitem__("killed", True))

    def build_stage40_sandbox_fixture(self) -> Tuple[Path, Path, Path, Path, Path, List[List[str]], Dict[str, Any], Any, Any]:
        ws = self.tmp_path / "ws"
        rel_dir = ws / "data/runs/exports/EXP_20261214T100000_2026-11-18.0_benelux_fr_de_v1.0/release_v1.0"
        exp_run_dir, val_out = rel_dir.parent, rel_dir.parent / "40_exp_validate_sandbox_and_publish/validation_out"
        (rel_dir / "manifests").mkdir(parents=True, exist_ok=True); (rel_dir / "datarade/manifests").mkdir(parents=True, exist_ok=True)
        pmf = rel_dir / "datarade/manifests/release_manifest.json"
        pmf.write_text(json.dumps({
            "portal": "datarade", "files_count": 3, "kit_files_count": 1, "data_files_count": 2, "deliverable_files_count": 1, "qa_companion_txt_count": 1, "total_size_bytes": 45,
            "files": [
                {"path": "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.parquet", "artifact_role": "deliverable", "size_bytes": 20, "sha256": "1" * 64},
                {"path": "data/free_sample/sample_brussels_uccle/FREE_SAMPLE/sample_01_address_grid_res12.txt", "artifact_role": "qa_companion_txt", "size_bytes": 15, "sha256": "2" * 64},
                {"path": "docs/CHANGELOG.md", "artifact_role": "portal_kit_doc", "size_bytes": 10, "sha256": "0" * 64},
            ],
        }), encoding="utf-8")
        (rel_dir / "manifests/release_manifest.json").write_text(json.dumps({
            "catalog_version": "v1.0", "crs": "OGC:CRS84", "files_count": 1, "total_size_bytes": pmf.stat().st_size,
            "portals": {"datarade": {"files_count": 3, "kit_files_count": 1, "data_files_count": 2, "total_size_bytes": 45}},
            "files": [{"path": "datarade/manifests/release_manifest.json", "artifact_role": "portal_kit_doc", "size_bytes": pmf.stat().st_size, "sha256": "stale"}],
        }), encoding="utf-8")
        captured_cmds: List[List[str]] = []
        mock_state: Dict[str, Any] = {"inspect_rc": 0, "digest": "sha256:abc123def456", "popen_rc": 0, "verdict": "PASS", "popen_timeout": False, "stream_err": None, "killed": False, "run_cmds": []}
        fake_inspect = lambda _cmd, **_kw: (mock_state["run_cmds"].append(list(_cmd)), types.SimpleNamespace(returncode=0, stdout="", stderr="") if list(_cmd)[:3] == ["docker", "rm", "-f"] else types.SimpleNamespace(returncode=mock_state["inspect_rc"], stdout=mock_state["digest"], stderr="missing img"))[1]
        fake_popen = functools.partial(self._stage40_fake_popen, val_out, captured_cmds, mock_state)
        return ws, rel_dir, exp_run_dir, val_out, pmf, captured_cmds, mock_state, fake_inspect, fake_popen
