#!/usr/bin/env python3
# tools/make_help.py

import argparse
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))

from tools.base_tool import BaseCLITool

MAKEFILE_SECTIONS: Tuple[Tuple[str, str], ...] = (
    ("makefiles/00_helpers.mk", "HELPERS"),
    ("makefiles/01_dag_overture.mk", "DAG: OVERTURE"),
    ("makefiles/02_dag_infra.mk", "DAG: INFRA"),
    ("makefiles/03_dag_iso.mk", "DAG: ISO"),
    ("makefiles/04_dag_exports.mk", "DAG: EXPORTS"),
    ("makefiles/05_batch.mk", "BATCH SCHEDULER"),
)
DEPRECATED_WRAPPERS: Tuple[str, ...] = (
    "fetch-overture", "prep-transit", "check-valhalla", "build-valhalla",
    "start-valhalla", "build-valhalla-isochrones", "prune-valhalla-cache",
)
UNDERSCORE_ALIASES: Tuple[str, ...] = ("audit_fractal", "export_validate", "export_validation")
EXCLUDED_DEPRECATED_AND_ALIASES: Tuple[str, ...] = (*DEPRECATED_WRAPPERS, *UNDERSCORE_ALIASES, "activate", "etl-activate")
TARGET_DEF_RE = re.compile(r"^([a-zA-Z0-9_-]+(?:\s+[a-zA-Z0-9_-]+)*)\s*:(?!=)")
FRENCH_ACCENT_RE = re.compile(r"[àâäçéèêëîïôöùûüÿœæÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŸŒÆ]")
FRENCH_TYPO_RE = re.compile(r"Usage\s+:|\b(?:Filtrage|mot-clé)\b")


class MakeHelpTool(BaseCLITool):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-31] Autonomous Makefile help renderer and English doc standard validator."""

    def parse_makefiles(self) -> Tuple[List[Tuple[str, List[Dict[str, Any]]]], List[str]]:
        sections: List[Tuple[str, List[Dict[str, Any]]]] = []
        issues: List[str] = []
        seen_global: Dict[str, str] = {}
        for rel_path, section_title in MAKEFILE_SECTIONS:
            mk_path = self.root_dir / rel_path
            if not mk_path.is_file():
                issues.append(f"[TOOL-DEVEX-01] Missing makefile: {rel_path}")
                sections.append((section_title, []))
                continue
            lines = mk_path.read_text(encoding="utf-8").splitlines()
            phony = [t for ln in lines if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
            for target in phony:
                if target in EXCLUDED_DEPRECATED_AND_ALIASES:
                    issues.append(f"[TOOL-DEVEX-01] Excluded alias/deprecated target in .PHONY ({rel_path}): {target}")
                if target in seen_global:
                    issues.append(f"[TOOL-DEVEX-01] Duplicate .PHONY target '{target}' in {rel_path} and {seen_global[target]}")
                else:
                    seen_global[target] = rel_path
            phony_set, defined = set(phony), set()
            entries: List[Dict[str, Any]] = []
            for idx, ln in enumerate(lines):
                m = TARGET_DEF_RE.match(ln)
                if not m:
                    continue
                for target in m.group(1).split():
                    if target not in phony_set:
                        if target not in EXCLUDED_DEPRECATED_AND_ALIASES:
                            issues.append(f"[TOOL-DEVEX-01] Non-.PHONY target not in EXCLUDED_DEPRECATED_AND_ALIASES ({rel_path}): {target}")
                        continue
                    defined.add(target)
                    block: List[str] = []
                    j = idx - 1
                    while j >= 0 and lines[j].lstrip().startswith("#"):
                        block.append(lines[j].strip())
                        j -= 1
                    purpose, examples, in_examples = "", [], False
                    for comment in reversed(block):
                        if comment.startswith("# Purpose:"):
                            purpose, in_examples = comment.split("# Purpose:", 1)[1].strip(), False
                        elif comment.startswith("# Examples:"):
                            in_examples = True
                        elif in_examples and comment.startswith("#") and comment[1:].strip():
                            examples.append(comment[1:].strip())
                    entries.append({"target": target, "purpose": purpose, "examples": examples, "file": rel_path})
            issues.extend(f"[TOOL-DEVEX-01] .PHONY target missing recipe in {rel_path}: {t}" for t in phony if t not in defined)
            sections.append((section_title, entries))
        return sections, issues

    def validate_makefile_docs(self) -> List[str]:
        sections, issues = self.parse_makefiles()
        phony_targets: List[str] = []
        for _title, entries in sections:
            for item in entries:
                t = str(item["target"])
                phony_targets.append(t)
                if not str(item["purpose"]).strip():
                    issues.append(f"[TOOL-DEVEX-01] Missing '# Purpose:' for .PHONY target '{t}' ({item['file']})")
                valid_ex = [ex for ex in item["examples"] if ex == f"make {t}" or ex.startswith(f"make {t} ")]
                if len(valid_ex) < 2:
                    issues.append(f"[TOOL-DEVEX-01] Target '{t}' ({item['file']}) requires >= 2 'make {t}' examples, found {len(valid_ex)}")
        for path in [self.root_dir / "Makefile", *(self.root_dir / rel for rel, _ in MAKEFILE_SECTIONS)]:
            if not path.is_file():
                continue
            rel = path.relative_to(self.root_dir).as_posix()
            for lineno, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if (ln.lstrip().startswith("#") or "echo" in ln) and FRENCH_ACCENT_RE.search(ln):
                    issues.append(f"[TOOL-DEVEX-01] French accented character in {rel}:{lineno}")
                if FRENCH_TYPO_RE.search(ln):
                    issues.append(f"[TOOL-DEVEX-01] French typography/lexicon in {rel}:{lineno}")
        rendered = self.render_help(show_examples=False)
        issues.extend(f"[TOOL-DEVEX-01] Target missing from rendered help: {t}" for t in phony_targets if f"make {t}" not in rendered)
        issues.extend(f"[TOOL-DEVEX-01] Excluded alias/deprecated target leaked in help output: {e}" for e in EXCLUDED_DEPRECATED_AND_ALIASES if re.search(rf"^\s+make\s+{re.escape(e)}\s+:", rendered, re.MULTILINE))
        return issues

    def render_help(self, show_examples: bool = False) -> str:
        sections, _issues = self.parse_makefiles()
        bar = "=" * 80
        out: List[str] = [bar, "GEO-ETL MAKEFILE COMMAND REFERENCE", bar]
        for section_title, entries in sections:
            out.append(f"\n[{section_title}]")
            for item in entries:
                out.append(f"  make {str(item['target']):<24} : {item['purpose']}")
                if show_examples:
                    out.extend(f"    $ {ex}" for ex in item["examples"])
        out.append(f"\n{bar}")
        return "\n".join(out)

    def execute(self, examples: bool = False, check: bool = False) -> int:
        if check:
            issues = self.validate_makefile_docs()
            print("✅ [TOOL-DEVEX-01] All Makefile targets satisfy English # Purpose:/# Examples: standard.") if not issues else [print(f"❌ {e}") for e in issues]
            return 0 if not issues else 1
        print(self.render_help(show_examples=examples))
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-01] Render grouped Makefile help or validate English doc headers.")
    parser.add_argument("--examples", action="store_true", help="Display concrete usage examples under each target.")
    parser.add_argument("--check", action="store_true", help="Validate full English # Purpose:/# Examples: compliance.")
    args = parser.parse_args(argv)
    return MakeHelpTool(root_dir=Path(__file__).resolve().parent.parent).execute(examples=args.examples, check=args.check)


if __name__ == "__main__":
    sys.exit(main())
