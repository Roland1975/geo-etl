# tools/check_qa.py

import argparse, hashlib, json, os, re, subprocess, sys
from pathlib import Path
from typing import FrozenSet, List, Optional, Set, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool, now_brussels

QA_STAMP_REL_PATH: str = "tmp/.check_qa_stamp.json"
_FILE_LINE_RE = re.compile(r"([a-zA-Z0-9_./-]+\.(?:py|sql|ini|yaml)):(\d+)")
_NEAR_COUNT_RE = re.compile(r"NEAR >= 85%:\s*(\d+)")
_IMPORT_RE = re.compile(r"^\s*(?:from\s+([a-zA-Z0-9_.]+)\s+import\b|import\s+([a-zA-Z0-9_.]+))", re.MULTILINE)
_STEM_PREFIX_RE = re.compile(r"^(?:logic_|exec_|mixin_|utils_)")
_MIXIN_CLS_RE = re.compile(r"^\s*class\s+([A-Za-z0-9_]+Mixin)\b", re.MULTILINE)
_GENERIC_STEM_TOKS: FrozenSet[str] = frozenset({"batch", "mixin", "utils", "audit"})
_NON_PY_SSOT_RULES: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("config/csv/", ".csv", ("tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_csv_sovereignty_and_docs.py", "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_canonical_footprint_cascade.py")),
    ("config/csv/commercial_", ".csv", ("tests/reg/exports/test_REG_EXP_01_commercial_exports_invariants.py",)),
    ("config/contracts/", ".yaml", ("tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_yaml_syntax.py", "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_pipeline_ini_sync.py", "tests/reg/h3_contracts/test_REG_H3_SCH_03_magnet_and_wide_res12_contracts.py")),
    ("config/ini/", ".ini", ("tests/global_arc/config/test_GLOBAL_ARC_25_physical_ini_no_inline_comments.py", "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_pipeline_ini_sync.py")),
    ("config/templates/exports/", ".yaml", ("tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_yaml_syntax.py", "tests/reg/exports/test_REG_EXP_03_datarade_business_sql.py", "tests/reg/exports/test_REG_EXP_03_portal_kits_playbooks_and_svg.py")),
    ("makefiles/", ".mk", ("tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa.py", "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py", "tests/tool/agent_governance/test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py")),
    ("Makefile", "", ("tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa.py", "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py", "tests/tool/agent_governance/test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py")),
    ("docs/ssot/yaml/specs/", ".yaml", ("tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_yaml_syntax.py", "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_perimeters_sync.py", "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_test_binding_sync.py")),
    ("docs/ssot/yaml/pipeline/", ".yaml", ("tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_yaml_syntax.py", "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_pipeline_ini_sync.py")),
    ("docs/missions/0", ".md", ("tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py",)),
    ("docs/prompts/", ".txt", ("tests/tool/agent_governance/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py", "tests/tool/agent_governance/test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py", "tests/tool/agent_governance/test_TOOL_DEVEX_17_meta_prompt_ground_truth_parity.py")),
    ("meta_prompt.yaml", "", ("tests/tool/agent_governance/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py", "tests/tool/agent_governance/test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py", "tests/tool/agent_governance/test_TOOL_DEVEX_17_meta_prompt_ground_truth_parity.py")),
    ("config/agent_harness_contract.yaml", "", ("tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_yaml_syntax.py", "tests/tool/agent_governance/test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py", "tests/tool/agent_governance/test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py")),
    ("AGENTS.md", "", ("tests/reg/exports/test_REG_EXP_01_commercial_exports_invariants.py", "tests/tool/agent_governance/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py", "tests/tool/agent_governance/test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py", "tests/tool/agent_governance/test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py")),
    ("mypy.ini", "", ("tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_mixin_mro_integrity.py", "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py", "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py")),
    (".gitignore", "", ("tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py", "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py")),
    ("config/audit_rules.yaml", "", ("tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_yaml_syntax.py", "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_workspace_integrity.py", "tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa.py")),
    ("Dockerfile.sandbox", "", ("tests/reg/exports/test_REG_EXP_04_sandbox_validator_gates.py",)),
    ("requirements-sandbox.txt", "", ("tests/reg/exports/test_REG_EXP_04_sandbox_validator_gates.py",)),
    ("docker-compose.yml", "", ("tests/global_arc/scale_up/test_GLOBAL_ARC_42_asymmetric_worker_ram.py", "tests/reg/exports/test_REG_EXP_04_sandbox_validator_gates.py", "tests/reg/valhalla/test_REG_VAL_10_valhalla_gtfs_invariants.py", "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py")),
    (".dockerignore", "", ("tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py",)),
    ("docs/ssot/prompt_initio.txt", "", ("tests/tool/agent_governance/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py", "tests/tool/devex_cli/test_TOOL_DEVEX_17_publish_ssot.py")),
)


class CheckQaTool(BaseCLITool):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Autonomous 4/4 QA Tollgate, Git-tree stamp cache, and fast Fail-Fast loop runner."""

    @staticmethod
    def compute_git_tree_fingerprint(root_dir: Path) -> Optional[str]:
        """Compute a deterministic SHA-256 fingerprint of HEAD, tracked diffs, and untracked non-ignored files."""
        if not (root_dir / ".git").exists(): return None
        cwd, h = root_dir.as_posix(), hashlib.sha256()
        for cmd in (["git", "rev-parse", "HEAD"], ["git", "status", "--porcelain", "-uall"], ["git", "diff", "--binary", "HEAD"]):
            r = subprocess.run(cmd, cwd=cwd, capture_output=True)
            if r.returncode != 0: return None
            h.update(r.stdout + b"\x00")
        r_un = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=cwd, capture_output=True)
        if r_un.returncode != 0: return None
        for raw_rel in sorted(p for p in r_un.stdout.split(b"\x00") if p):
            fp = root_dir / raw_rel.decode("utf-8", errors="surrogateescape"); h.update(raw_rel + b"\x00")
            if fp.is_symlink(): h.update(b"L:" + os.readlink(fp).encode("utf-8", errors="surrogateescape") + b"\x00")
            elif fp.is_file():
                try: h.update(b"F:" + fp.read_bytes() + b"\x00")
                except OSError: h.update(b"MISSING\x00")
            else: h.update(b"MISSING\x00")
        return h.hexdigest()

    def check_stamp(self, stamp_path: Optional[Path] = None) -> bool:
        """Verify tmp/.check_qa_stamp.json against the current Git tree fingerprint."""
        sp = stamp_path if stamp_path is not None else (self.root_dir / QA_STAMP_REL_PATH)
        if not sp.is_file(): return False
        try: doc = json.loads(sp.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError): return False
        if not isinstance(doc, dict) or doc.get("status") != "4/4 OK" or not isinstance(doc.get("fingerprint"), str): return False
        cur_fp = self.compute_git_tree_fingerprint(self.root_dir)
        if cur_fp is None or cur_fp != doc["fingerprint"]: return False
        print(f"⏭️ [SKIP QA STAMP] Valid 4/4 OK stamp ({cur_fp[:12]})"); return True

    @staticmethod
    def _format_step_status(label: str, stdout: str, ok: bool) -> str:
        """Format compact per-step QA status including explicit NEAR >= 85% visibility for FRACTAL."""
        if not ok: return "FAIL"
        if "FRACTAL" in label: m = _NEAR_COUNT_RE.search(stdout); return f"OK (NEAR: {int(m.group(1))})" if m and int(m.group(1)) > 0 else "OK"
        if "MYPY" in label or "PYTEST" in label: lines = stdout.strip().splitlines(); return lines[-1] if lines else "OK"
        return "OK"

    @staticmethod
    def write_error_diagnostic_report(root_dir: Path, failed_blocks: List[Tuple[str, str]], report_path: Optional[Path] = None) -> Path:
        """Write full failure output and +/- 10 numbered source lines per referenced file:line."""
        rep_path = report_path if report_path is not None else (root_dir / "tmp/last_error_report.txt"); rep_path.parent.mkdir(parents=True, exist_ok=True)
        ts = now_brussels().strftime("%Y-%m-%d %H:%M:%S"); seen_snips: Set[Tuple[str, int]] = set()
        lines: List[str] = ["=" * 95, f"GEO-ETL DIAGNOSTIC ERROR REPORT | Timestamp: {ts}", "=" * 95]
        for label, raw_out in failed_blocks:
            lines.extend([f"\n--- FAILED CHECK: {label} ---", raw_out.strip()])
            for m in _FILE_LINE_RE.finditer(raw_out):
                rel_f, lno = m.group(1), int(m.group(2)); fp = root_dir / rel_f
                if fp.exists() and fp.is_file() and (rel_f, lno) not in seen_snips:
                    seen_snips.add((rel_f, lno)); src_lns = fp.read_text(encoding="utf-8", errors="replace").splitlines(); lo, hi = max(1, lno - 10), min(len(src_lns), lno + 10)
                    lines.extend([f"\n[SOURCE CONTEXT] {rel_f}:{lno} (lines {lo}..{hi}):", *(f"  {'>>' if i == lno else '  '} {i:04d} | {src_lns[i - 1]}" for i in range(lo, hi + 1))])
        rep_path.write_text("\n".join(lines) + "\n", encoding="utf-8"); return rep_path

    @staticmethod
    def resolve_fast_targets(root_dir: Path, files_arg: Optional[str] = None) -> List[str]:
        """Resolve normalized relative target paths from explicit --files or git status --porcelain."""
        raw_items: List[str] = [tok.strip() for tok in re.split(r"[\s,]+", files_arg.strip()) if tok.strip()] if (files_arg and files_arg.strip()) else [(ln[3:].strip().split(" -> ")[-1].strip()).strip('"') for ln in res.stdout.splitlines() if len(ln) >= 4] if (res := subprocess.run(["git", "status", "--porcelain"], cwd=root_dir.as_posix(), capture_output=True, text=True)).returncode == 0 else []
        return list(dict.fromkeys(p.replace("\\", "/").lstrip("./") for p in raw_items if p.strip()))

    @staticmethod
    def resolve_impacted_tests(root_dir: Path, target_files: List[str]) -> List[str]:
        """Resolve test files directly modified, matching target stems/imports, mixin tier1b, parent modules, or non-Python SSOT rules."""
        direct: List[str] = []; non_tests: List[str] = []; iso_pfx = "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_"
        for rel in target_files:
            p = Path(rel)
            if "modules" in p.parts or "orchestrator" in p.parts:
                iso_t = f"{iso_pfx}{'modules' if 'modules' in p.parts else 'orchestrator'}_isolation.py"
                if p.suffix == ".py" and (root_dir / iso_t).is_file(): direct.append(iso_t)
            elif rel.startswith("tests/") and p.name.startswith("test_") and p.suffix == ".py" and (root_dir / rel).is_file(): direct.append(rel)
            else: non_tests.append(rel)
        matched: List[str] = list(dict.fromkeys(direct)); tests_dir = root_dir / "tests"
        if not non_tests or not tests_dir.is_dir(): return matched
        test_index: List[Tuple[str, str, Set[str], str, Set[str]]] = [(tf.relative_to(root_dir).as_posix(), tf.stem, {m.group(1) or m.group(2) for m in _IMPORT_RE.finditer(t_txt)}, t_txt, set(tf.stem.lower().split("_"))) for tf in sorted(tests_dir.rglob("test_*.py")) if (t_txt := tf.read_text(encoding="utf-8", errors="replace")) is not None]
        seen: Set[str] = set(matched); existing_tests: Set[str] = {rel_t for rel_t, _, _, _, _ in test_index}
        for rel in non_tests:
            p = Path(rel); hits: List[str] = []
            stems: Set[str] = {cand for cand in (_STEM_PREFIX_RE.sub("", p.stem), p.stem) if p.stem != "__init__" and len(cand) >= 4} if p.suffix in (".py", ".sql") else set()
            mod = rel[:-3].replace("/", ".").removesuffix(".__init__") if p.suffix == ".py" else ""
            tier1 = [rel_t for rel_t, t_stem, t_imps, _, _ in test_index if any(s in t_stem for s in stems) or (mod and any(im == mod or im.startswith(f"{mod}.") for im in t_imps))]
            if tier1: hits = tier1
            elif len(p.parts) >= 4 and p.parts[1] in ("mixins", "sql"):
                pkg = p.parts[2]
                parent_pair: Optional[Tuple[str, str]] = (pkg, f"tools.{pkg}") if p.parts[0] == "tools" and p.parts[1] == "mixins" and (root_dir / f"tools/{pkg}.py").is_file() else (pkg, f"core.logic_{pkg}") if p.parts[0] == "core" and (root_dir / f"core/logic_{pkg}.py").is_file() else (pkg, f"executors.exec_{pkg}") if p.parts[0] == "executors" and p.parts[1] == "mixins" and (root_dir / f"executors/exec_{pkg}.py").is_file() else None
                parent_tests = [rel_t for rel_t, t_stem, t_imps, _, _ in test_index if parent_pair and ((len(parent_pair[0]) >= 4 and parent_pair[0] in t_stem) or any(im == parent_pair[1] or im.startswith(f"{parent_pair[1]}.") for im in t_imps))]
                if p.parts[1] == "mixins" and p.suffix == ".py":
                    src = (root_dir / rel).read_text(encoding="utf-8", errors="replace") if (root_dir / rel).is_file() else ""
                    cls_names = _MIXIN_CLS_RE.findall(src); cls_re = re.compile(r"\b(?:" + "|".join(re.escape(c) for c in cls_names) + r")\b") if cls_names else None
                    sig_toks = [tok for tok in _STEM_PREFIX_RE.sub("", p.stem).lower().split("_") if len(tok) >= 4 and tok not in _GENERIC_STEM_TOKS]; parent_set = set(parent_tests)
                    hits = [rel_t for rel_t, _, _, t_txt, t_toks in test_index if (mod and mod in t_txt) or (cls_re is not None and cls_re.search(t_txt)) or (sig_toks and any(tok in t_toks for tok in sig_toks) and (not parent_set or rel_t in parent_set))] or parent_tests
                else: hits = parent_tests
            for rel_t in hits:
                if rel_t not in seen: seen.add(rel_t); matched.append(rel_t)
            for pfx, sfx, gov_tests in _NON_PY_SSOT_RULES:
                if rel == pfx if not sfx else (rel.startswith(pfx) and p.suffix == sfx):
                    for rel_t in gov_tests:
                        if rel_t in existing_tests and rel_t not in seen: seen.add(rel_t); matched.append(rel_t)
        return matched

    def _run_fast_loop(self, report_path: Optional[Path], files: Optional[str], k_expr: Optional[str]) -> int:
        """Execute Fail-Fast intermediate QA loop (sync_headers --no-tree -> audit_fractal --dirty -> audit_workspace --dirty -> mypy -> pytest)."""
        targets = self.resolve_fast_targets(self.root_dir, files_arg=files); files_flags = ["--files", ",".join(targets)] if (files and files.strip()) and targets else []
        mypy_targets = [t for t in targets if t.endswith(".py") and not ({"modules", "orchestrator"} & set(Path(t).parts)) and (self.root_dir / t).is_file()]
        impacted_tests = self.resolve_impacted_tests(self.root_dir, targets); pt_base = [sys.executable, "-m", "pytest", "-p", "no:sugar", "-q", "--tb=short", "--no-header"]
        pytest_cmd: Optional[List[str]] = [*pt_base, "tests/", "-k", k_expr.strip()] if (k_expr and k_expr.strip()) else ([*pt_base, *impacted_tests] if impacted_tests else None)
        steps: List[Tuple[str, Optional[List[str]], str]] = [
            ("1. HEADERS  ", [sys.executable, "tools/sync_headers.py", "--no-tree"], ""), ("2. FRACTAL  ", [sys.executable, "tools/audit_fractal.py", "--dirty", *files_flags], ""),
            ("3. WORKSPACE", [sys.executable, "tools/audit_workspace.py", "--dirty", *files_flags], ""), ("4. MYPY     ", [sys.executable, "-m", "mypy", *mypy_targets] if mypy_targets else None, "SKIP (no modified .py files)"),
            ("5. PYTEST   ", pytest_cmd, "SKIP (no impacted test files)"),
        ]
        for label, cmd, skip_msg in steps:
            if cmd is None: print(f"{label} : {skip_msg}"); continue
            r = subprocess.run(cmd, cwd=self.root_dir.as_posix(), capture_output=True, text=True)
            ok = r.returncode == 0 and ("FRACTAL" not in label or "Zero files exceed" in r.stdout or "Total OVER: 0" in r.stdout)
            print(f"{label} : {self._format_step_status(label, r.stdout, ok)}")
            if not ok:
                (self.root_dir / QA_STAMP_REL_PATH).unlink(missing_ok=True); raw_err = (r.stdout + "\n" + r.stderr).strip(); print(raw_err)
                rep = self.write_error_diagnostic_report(self.root_dir, [(label.strip(), raw_err)], report_path=report_path)
                print(f"📄 [ERROR REPORT] {rep.relative_to(self.root_dir).as_posix() if rep.is_relative_to(self.root_dir) else rep.as_posix()}"); return 1
        return 0

    def execute(self, report_path: Optional[Path] = None, fast: bool = False, files: Optional[str] = None, k_expr: Optional[str] = None, check_stamp: bool = False, use_stamp: bool = False) -> int:
        """Run 4/4 QA Tollgate (or --check-stamp / --use-stamp / --fast loop) and maintain atomic tmp/.check_qa_stamp.json."""
        if check_stamp: return 0 if self.check_stamp() else 1
        if fast: return self._run_fast_loop(report_path=report_path, files=files, k_expr=k_expr)
        if use_stamp and self.check_stamp(): return 0
        cmds = (("1. WORKSPACE", [sys.executable, "tools/audit_workspace.py"]), ("2. FRACTAL  ", [sys.executable, "tools/audit_fractal.py", "--dirty"]),
                ("3. MYPY     ", [sys.executable, "-m", "mypy", "config", "core", "executors", "tests", "tools", "main.py"]), ("4. PYTEST   ", [sys.executable, "-m", "pytest", "-p", "no:sugar", "-q", "--tb=short", "--no-header", "tests/"]))
        failed_blocks: List[Tuple[str, str]] = []
        for label, cmd in cmds:
            r = subprocess.run(cmd, cwd=self.root_dir.as_posix(), capture_output=True, text=True)
            ok = r.returncode == 0 and ("FRACTAL" not in label or "Zero files exceed" in r.stdout or "Total OVER: 0" in r.stdout)
            print(f"{label} : {self._format_step_status(label, r.stdout, ok)}")
            if not ok: raw_err = (r.stdout + "\n" + r.stderr).strip(); failed_blocks.append((label.strip(), raw_err)); print(raw_err)
        stamp_p = self.root_dir / QA_STAMP_REL_PATH
        if failed_blocks:
            stamp_p.unlink(missing_ok=True); rep = self.write_error_diagnostic_report(self.root_dir, failed_blocks, report_path=report_path)
            print(f"📄 [ERROR REPORT] {rep.relative_to(self.root_dir).as_posix() if rep.is_relative_to(self.root_dir) else rep.as_posix()}"); return 1
        fp = self.compute_git_tree_fingerprint(self.root_dir)
        if fp is not None:
            stamp_p.parent.mkdir(parents=True, exist_ok=True); tmp_p = stamp_p.with_name(f"{stamp_p.name}.tmp.{os.getpid()}")
            tmp_p.write_text(json.dumps({"fingerprint": fp, "stamped_at": now_brussels().strftime("%Y-%m-%d %H:%M:%S"), "status": "4/4 OK"}, indent=2) + "\n", encoding="utf-8"); os.replace(tmp_p, stamp_p)
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="[TOOL-DEVEX-01] Autonomous 4/4 QA Tollgate, stamp cache & fast Fail-Fast loop.")
    p.add_argument("--report-path", type=str, default=None, help="Optional custom error diagnostic report path."); p.add_argument("--fast", action="store_true", help="Run fast Fail-Fast loop (headers, dirty fractal, dirty workspace AST, targeted mypy, filtered pytest).")
    p.add_argument("--files", type=str, default=None, help="Comma/space-separated relative paths for --fast mode."); p.add_argument("--k", type=str, default=None, help="Pytest -k filter expression for --fast mode.")
    p.add_argument("--check-stamp", action="store_true", help="Verify tmp/.check_qa_stamp.json against current Git tree fingerprint."); p.add_argument("--use-stamp", action="store_true", help="Short-circuit 4/4 tollgate via tmp/.check_qa_stamp.json when Git tree matches.")
    a = p.parse_args(argv); return CheckQaTool().execute(report_path=Path(a.report_path) if a.report_path else None, fast=bool(a.fast), files=a.files, k_expr=a.k, check_stamp=bool(a.check_stamp), use_stamp=bool(a.use_stamp))


__all__ = ["QA_STAMP_REL_PATH", "CheckQaTool", "main"]
if __name__ == "__main__": sys.exit(main())
