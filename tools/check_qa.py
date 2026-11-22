# tools/check_qa.py
# VERSION ID: 01

import argparse
from datetime import datetime
from pathlib import Path
import re
import subprocess
import sys
from typing import List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.base_tool import BaseCLITool

_FILE_LINE_RE = re.compile(r"([a-zA-Z0-9_./-]+\.(?:py|sql|ini|yaml)):(\d+)")


class CheckQaTool(BaseCLITool):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Autonomous 4/4 QA Tollgate runner with contextual error reporting."""

    @staticmethod
    def write_error_diagnostic_report(
        root_dir: Path,
        failed_blocks: List[Tuple[str, str]],
        report_path: Optional[Path] = None,
    ) -> Path:
        """Write full failure output and +/- 10 numbered source lines per referenced file:line."""
        rep_path = report_path if report_path is not None else (root_dir / "tmp/last_error_report.txt")
        rep_path.parent.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lines: List[str] = ["=" * 95, f"GEO-ETL DIAGNOSTIC ERROR REPORT | Timestamp: {ts}", "=" * 95]
        seen_snips: set[Tuple[str, int]] = set()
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

    def execute(self, report_path: Optional[Path] = None) -> int:
        """Run workspace, fractal, mypy, and pytest in compact 4-line mode and persist error diagnostics on failure."""
        cmds = (
            ("1. WORKSPACE", [sys.executable, "tools/audit_workspace.py"]),
            ("2. FRACTAL  ", [sys.executable, "tools/audit_fractal.py"]),
            ("3. MYPY     ", [sys.executable, "-m", "mypy", "config", "core", "executors", "tests", "tools", "main.py"]),
            ("4. PYTEST   ", [sys.executable, "-m", "pytest", "-p", "no:sugar", "-q", "--tb=short", "--no-header", "tests/"]),
        )
        failed_blocks: List[Tuple[str, str]] = []
        for label, cmd in cmds:
            r = subprocess.run(cmd, cwd=self.root_dir.as_posix(), capture_output=True, text=True)
            ok = r.returncode == 0 and ("FRACTAL" not in label or "Zero files exceed" in r.stdout or "Total OVER: 0" in r.stdout)
            tail = r.stdout.strip().splitlines()[-1] if (r.stdout.strip() and label.startswith(("3.", "4."))) else ("OK" if ok else "FAIL")
            print(f"{label} : {tail if ok else 'FAIL'}")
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
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-01] Autonomous 4/4 QA Tollgate (WORKSPACE, FRACTAL, MYPY, PYTEST).")
    parser.add_argument("--report-path", type=str, default=None, help="Optional custom error diagnostic report path.")
    args = parser.parse_args(argv)
    rep_p = Path(args.report_path) if args.report_path else None
    return CheckQaTool().execute(report_path=rep_p)


__all__ = ["CheckQaTool", "main"]

if __name__ == "__main__":
    sys.exit(main())
