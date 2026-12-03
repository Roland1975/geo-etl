# tools/check_qa.py

import argparse
from datetime import datetime
from pathlib import Path
import re
import subprocess
import sys
from typing import List, Optional, Set, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool

_FILE_LINE_RE = re.compile(r"([a-zA-Z0-9_./-]+\.(?:py|sql|ini|yaml)):(\d+)")
_NEAR_COUNT_RE = re.compile(r"NEAR >= 85%:\s*(\d+)")
_IMPORT_RE = re.compile(r"^\s*(?:from\s+([a-zA-Z0-9_.]+)\s+import\b|import\s+([a-zA-Z0-9_.]+))", re.MULTILINE)
_STEM_PREFIX_RE = re.compile(r"^(?:logic_|exec_|mixin_|utils_)")


class CheckQaTool(BaseCLITool):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Autonomous 4/4 QA Tollgate and fast Fail-Fast loop runner with contextual error reporting."""

    @staticmethod
    def _format_step_status(label: str, stdout: str, ok: bool) -> str:
        """Format compact per-step QA status including explicit NEAR >= 85% visibility for FRACTAL."""
        if not ok:
            return "FAIL"
        if "FRACTAL" in label:
            m = _NEAR_COUNT_RE.search(stdout)
            near_cnt = int(m.group(1)) if m else 0
            return f"OK (NEAR: {near_cnt})" if near_cnt > 0 else "OK"
        if "MYPY" in label or "PYTEST" in label:
            lines = stdout.strip().splitlines()
            return lines[-1] if lines else "OK"
        return "OK"

    @staticmethod
    def write_error_diagnostic_report(root_dir: Path, failed_blocks: List[Tuple[str, str]], report_path: Optional[Path] = None) -> Path:
        """Write full failure output and +/- 10 numbered source lines per referenced file:line."""
        rep_path = report_path if report_path is not None else (root_dir / "tmp/last_error_report.txt")
        rep_path.parent.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lines: List[str] = ["=" * 95, f"GEO-ETL DIAGNOSTIC ERROR REPORT | Timestamp: {ts}", "=" * 95]
        seen_snips: Set[Tuple[str, int]] = set()
        for label, raw_out in failed_blocks:
            lines.extend([f"\n--- FAILED CHECK: {label} ---", raw_out.strip()])
            for m in _FILE_LINE_RE.finditer(raw_out):
                rel_f, lno = m.group(1), int(m.group(2))
                fp = root_dir / rel_f
                if fp.exists() and fp.is_file() and (rel_f, lno) not in seen_snips:
                    seen_snips.add((rel_f, lno))
                    src_lns = fp.read_text(encoding="utf-8", errors="replace").splitlines()
                    lo, hi = max(1, lno - 10), min(len(src_lns), lno + 10)
                    lines.append(f"\n[SOURCE CONTEXT] {rel_f}:{lno} (lines {lo}..{hi}):")
                    lines.extend(f"  {'>>' if i == lno else '  '} {i:04d} | {src_lns[i - 1]}" for i in range(lo, hi + 1))
        rep_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return rep_path

    @staticmethod
    def resolve_fast_targets(root_dir: Path, files_arg: Optional[str] = None) -> List[str]:
        """Resolve normalized relative target paths from explicit --files or git status --porcelain."""
        raw_items: List[str] = []
        if files_arg and files_arg.strip():
            raw_items = [tok.strip() for tok in re.split(r"[\s,]+", files_arg.strip()) if tok.strip()]
        else:
            res = subprocess.run(["git", "status", "--porcelain"], cwd=root_dir.as_posix(), capture_output=True, text=True)
            if res.returncode == 0:
                for ln in res.stdout.splitlines():
                    if len(ln) >= 4:
                        entry = ln[3:].strip()
                        raw_items.append((entry.split(" -> ")[-1].strip() if " -> " in entry else entry).strip('"'))
        return list(dict.fromkeys(p.replace("\\", "/").lstrip("./") for p in raw_items if p.strip()))

    @staticmethod
    def resolve_impacted_tests(root_dir: Path, target_files: List[str]) -> List[str]:
        """Resolve test files directly modified, matching target stems/imports, or via targeted parent-module fallback."""
        direct: List[str] = []
        non_tests: List[str] = []
        for rel in target_files:
            p = Path(rel)
            if rel.startswith("tests/") and p.name.startswith("test_") and p.suffix == ".py" and (root_dir / rel).is_file():
                direct.append(rel)
            else:
                non_tests.append(rel)
        matched: List[str] = list(dict.fromkeys(direct))
        tests_dir = root_dir / "tests"
        if not non_tests or not tests_dir.is_dir():
            return matched
        test_index: List[Tuple[str, str, Set[str]]] = [
            (
                tf.relative_to(root_dir).as_posix(),
                tf.stem,
                {m.group(1) or m.group(2) for m in _IMPORT_RE.finditer(tf.read_text(encoding="utf-8", errors="replace"))},
            )
            for tf in sorted(tests_dir.rglob("test_*.py"))
        ]
        seen: Set[str] = set(matched)
        for rel in non_tests:
            p = Path(rel)
            stems: Set[str] = {cand for cand in (_STEM_PREFIX_RE.sub("", p.stem), p.stem) if p.stem != "__init__" and len(cand) >= 4}
            mod = rel[:-3].replace("/", ".").removesuffix(".__init__") if p.suffix == ".py" else ""
            tier1 = [
                rel_t for rel_t, t_stem, t_imps in test_index
                if any(s in t_stem for s in stems) or (mod and any(im == mod or im.startswith(f"{mod}.") for im in t_imps))
            ]
            if tier1:
                for rel_t in tier1:
                    if rel_t not in seen:
                        seen.add(rel_t)
                        matched.append(rel_t)
            elif len(p.parts) >= 4 and p.parts[1] in ("mixins", "sql"):
                pkg = p.parts[2]
                parent_pair: Optional[Tuple[str, str]] = (
                    (pkg, f"tools.{pkg}") if p.parts[0] == "tools" and p.parts[1] == "mixins" and (root_dir / f"tools/{pkg}.py").is_file()
                    else (pkg, f"core.logic_{pkg}") if p.parts[0] == "core" and (root_dir / f"core/logic_{pkg}.py").is_file()
                    else (pkg, f"executors.exec_{pkg}") if p.parts[0] == "executors" and p.parts[1] == "mixins" and (root_dir / f"executors/exec_{pkg}.py").is_file()
                    else None
                )
                if parent_pair:
                    p_stem, p_mod = parent_pair
                    for rel_t, t_stem, t_imps in test_index:
                        if rel_t not in seen and ((len(p_stem) >= 4 and p_stem in t_stem) or any(im == p_mod or im.startswith(f"{p_mod}.") for im in t_imps)):
                            seen.add(rel_t)
                            matched.append(rel_t)
        return matched

    def _run_fast_loop(self, report_path: Optional[Path], files: Optional[str], k_expr: Optional[str]) -> int:
        """Execute Fail-Fast intermediate QA loop (sync_headers --no-tree -> audit_fractal --dirty -> audit_workspace --dirty -> mypy -> pytest)."""
        targets = self.resolve_fast_targets(self.root_dir, files_arg=files)
        explicit_files = bool(files and files.strip())
        files_flags = ["--files", ",".join(targets)] if explicit_files and targets else []
        fractal_cmd = [sys.executable, "tools/audit_fractal.py", "--dirty", *files_flags]
        workspace_cmd = [sys.executable, "tools/audit_workspace.py", "--dirty", *files_flags]
        mypy_targets = [t for t in targets if t.endswith(".py") and (self.root_dir / t).is_file()]
        impacted_tests = self.resolve_impacted_tests(self.root_dir, targets)
        pytest_cmd: Optional[List[str]] = (
            [sys.executable, "-m", "pytest", "-p", "no:sugar", "-q", "--tb=short", "--no-header", "tests/", "-k", k_expr.strip()]
            if (k_expr and k_expr.strip())
            else ([sys.executable, "-m", "pytest", "-p", "no:sugar", "-q", "--tb=short", "--no-header", *impacted_tests] if impacted_tests else None)
        )
        steps: List[Tuple[str, Optional[List[str]], str]] = [
            ("1. HEADERS  ", [sys.executable, "tools/sync_headers.py", "--no-tree"], ""),
            ("2. FRACTAL  ", fractal_cmd, ""),
            ("3. WORKSPACE", workspace_cmd, ""),
            ("4. MYPY     ", [sys.executable, "-m", "mypy", *mypy_targets] if mypy_targets else None, "SKIP (no modified .py files)"),
            ("5. PYTEST   ", pytest_cmd, "SKIP (no impacted test files)"),
        ]
        for label, cmd, skip_msg in steps:
            if cmd is None:
                print(f"{label} : {skip_msg}")
                continue
            r = subprocess.run(cmd, cwd=self.root_dir.as_posix(), capture_output=True, text=True)
            ok = r.returncode == 0 and ("FRACTAL" not in label or "Zero files exceed" in r.stdout or "Total OVER: 0" in r.stdout)
            print(f"{label} : {self._format_step_status(label, r.stdout, ok)}")
            if not ok:
                raw_err = (r.stdout + "\n" + r.stderr).strip()
                print(raw_err)
                rep = self.write_error_diagnostic_report(self.root_dir, [(label.strip(), raw_err)], report_path=report_path)
                print(f"📄 [ERROR REPORT] {rep.relative_to(self.root_dir).as_posix() if rep.is_relative_to(self.root_dir) else rep.as_posix()}")
                return 1
        return 0

    def execute(self, report_path: Optional[Path] = None, fast: bool = False, files: Optional[str] = None, k_expr: Optional[str] = None) -> int:
        """Run 4/4 QA Tollgate (or Fail-Fast intermediate loop when fast=True) and persist error diagnostics on failure."""
        if fast:
            return self._run_fast_loop(report_path=report_path, files=files, k_expr=k_expr)
        cmds = (
            ("1. WORKSPACE", [sys.executable, "tools/audit_workspace.py"]),
            ("2. FRACTAL  ", [sys.executable, "tools/audit_fractal.py", "--dirty"]),
            ("3. MYPY     ", [sys.executable, "-m", "mypy", "config", "core", "executors", "tests", "tools", "main.py"]),
            ("4. PYTEST   ", [sys.executable, "-m", "pytest", "-p", "no:sugar", "-q", "--tb=short", "--no-header", "tests/"]),
        )
        failed_blocks: List[Tuple[str, str]] = []
        for label, cmd in cmds:
            r = subprocess.run(cmd, cwd=self.root_dir.as_posix(), capture_output=True, text=True)
            ok = r.returncode == 0 and ("FRACTAL" not in label or "Zero files exceed" in r.stdout or "Total OVER: 0" in r.stdout)
            print(f"{label} : {self._format_step_status(label, r.stdout, ok)}")
            if not ok:
                raw_err = (r.stdout + "\n" + r.stderr).strip()
                failed_blocks.append((label.strip(), raw_err))
                print(raw_err)
        if failed_blocks:
            rep = self.write_error_diagnostic_report(self.root_dir, failed_blocks, report_path=report_path)
            disp = rep.relative_to(self.root_dir).as_posix() if rep.is_relative_to(self.root_dir) else rep.as_posix()
            print(f"📄 [ERROR REPORT] {disp}")
            return 1
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-01] Autonomous 4/4 QA Tollgate & fast Fail-Fast loop.")
    parser.add_argument("--report-path", type=str, default=None, help="Optional custom error diagnostic report path.")
    parser.add_argument("--fast", action="store_true", help="Run fast Fail-Fast loop (headers, dirty fractal, dirty workspace AST, targeted mypy, filtered pytest).")
    parser.add_argument("--files", type=str, default=None, help="Comma/space-separated relative paths for --fast mode.")
    parser.add_argument("--k", type=str, default=None, help="Pytest -k filter expression for --fast mode.")
    args = parser.parse_args(argv)
    return CheckQaTool().execute(report_path=Path(args.report_path) if args.report_path else None, fast=bool(args.fast), files=args.files, k_expr=args.k)


__all__ = ["CheckQaTool", "main"]
if __name__ == "__main__":
    sys.exit(main())
