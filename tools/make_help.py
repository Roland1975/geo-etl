#!/usr/bin/env python3
# tools/make_help.py

import argparse
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Tuple
import yaml

sys.path.append(str(Path(__file__).resolve().parent.parent))

from tools.base_tool import BaseCLITool

_HELP_RULES: Dict[str, Any] = yaml.safe_load((Path(__file__).resolve().parents[1] / "config/audit_rules.yaml").read_text(encoding="utf-8"))["make_help"]
MAKEFILE_SECTIONS: Tuple[Tuple[str, str], ...] = tuple((str(s["file"]), str(s["title"])) for s in _HELP_RULES["makefile_sections"])
DEPRECATED_WRAPPERS: Tuple[str, ...] = tuple(str(w) for w in _HELP_RULES["deprecated_wrappers"])
UNDERSCORE_ALIASES: Tuple[str, ...] = tuple(str(a) for a in _HELP_RULES["underscore_aliases"])
EXCLUDED_DEPRECATED_AND_ALIASES: Tuple[str, ...] = (*DEPRECATED_WRAPPERS, *UNDERSCORE_ALIASES, *(str(a) for a in _HELP_RULES["extra_excluded_aliases"]))
TARGET_DEF_RE = re.compile(r"^([a-zA-Z0-9_-]+(?:\s+[a-zA-Z0-9_-]+)*)\s*:(?!=)")
FRENCH_ACCENT_RE = re.compile(r"[àâäçéèêëîïôöùûüÿœæÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŸŒÆ]")
FRENCH_TYPO_RE = re.compile(r"Usage\s+:|\b(?:Filtrage|mot-clé)\b")


class MakeHelpTool(BaseCLITool):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-31] Autonomous Makefile help renderer and English doc standard validator."""

    def __init__(self, root_dir: Path = Path("."), config: Optional[Dict[str, Any]] = None, rules_path: Optional[Path] = None) -> None:
        super().__init__(root_dir=root_dir, config=config)
        self.rules_path: Optional[Path] = Path(rules_path) if rules_path is not None else None

    def _load_help_rules(self, rules_path: Optional[Path] = None) -> Tuple[Tuple[Tuple[str, str], ...], Tuple[str, ...]]:
        eff_rp = Path(rules_path) if rules_path is not None else self.rules_path
        if eff_rp is not None:
            if not eff_rp.is_file():
                raise FileNotFoundError(f"[TOOL-DEVEX-01] [GLOBAL-ARC-27] Audit rules file not found: {eff_rp}")
            target = eff_rp
        else:
            local_rp = self.root_dir / "config/audit_rules.yaml"
            if not local_rp.is_file():
                return MAKEFILE_SECTIONS, EXCLUDED_DEPRECATED_AND_ALIASES
            target = local_rp
        try:
            doc = yaml.safe_load(target.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or not isinstance(doc["make_help"], dict):
                raise ValueError(f"[TOOL-DEVEX-01] [GLOBAL-ARC-27] Invalid 'make_help' mapping in {target}")
            sec = doc["make_help"]
            raw_secs, dep_w, und_a, ext_a = sec["makefile_sections"], sec["deprecated_wrappers"], sec["underscore_aliases"], sec["extra_excluded_aliases"]
            if not all(isinstance(x, list) for x in (raw_secs, dep_w, und_a, ext_a)):
                raise ValueError(f"[TOOL-DEVEX-01] [GLOBAL-ARC-27] Invalid list fields in 'make_help' ({target})")
            mk_secs = tuple((str(s["file"]), str(s["title"])) for s in raw_secs)
            excl = (*tuple(str(w) for w in dep_w), *tuple(str(a) for a in und_a), *tuple(str(a) for a in ext_a))
            return mk_secs, excl
        except (yaml.YAMLError, KeyError, TypeError) as exc:
            raise ValueError(f"[TOOL-DEVEX-01] [GLOBAL-ARC-27] Invalid audit rules in {target}: {exc}") from exc

    def parse_makefiles(self, rules_path: Optional[Path] = None) -> Tuple[List[Tuple[str, List[Dict[str, Any]]]], List[str]]:
        mk_sections, excl_aliases = self._load_help_rules(rules_path=rules_path)
        sections: List[Tuple[str, List[Dict[str, Any]]]] = []
        issues: List[str] = []
        seen_global: Dict[str, str] = {}
        for rel_path, section_title in mk_sections:
            mk_path = self.root_dir / rel_path
            if not mk_path.is_file():
                issues.append(f"[TOOL-DEVEX-01] Missing makefile: {rel_path}")
                sections.append((section_title, []))
                continue
            lines = mk_path.read_text(encoding="utf-8").splitlines()
            phony = [t for ln in lines if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()]
            for target in phony:
                if target in excl_aliases:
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
                        if target not in excl_aliases:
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

    def validate_makefile_docs(self, rules_path: Optional[Path] = None) -> List[str]:
        mk_sections, excl_aliases = self._load_help_rules(rules_path=rules_path)
        sections, issues = self.parse_makefiles(rules_path=rules_path)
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
        for path in [self.root_dir / "Makefile", *(self.root_dir / rel for rel, _ in mk_sections)]:
            if not path.is_file():
                continue
            rel = path.relative_to(self.root_dir).as_posix()
            for lineno, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if (ln.lstrip().startswith("#") or "echo" in ln) and FRENCH_ACCENT_RE.search(ln):
                    issues.append(f"[TOOL-DEVEX-01] French accented character in {rel}:{lineno}")
                if FRENCH_TYPO_RE.search(ln):
                    issues.append(f"[TOOL-DEVEX-01] French typography/lexicon in {rel}:{lineno}")
        rendered = self.render_help(show_examples=False, rules_path=rules_path)
        issues.extend(f"[TOOL-DEVEX-01] Target missing from rendered help: {t}" for t in phony_targets if f"make {t}" not in rendered)
        issues.extend(f"[TOOL-DEVEX-01] Excluded alias/deprecated target leaked in help output: {e}" for e in excl_aliases if re.search(rf"^\s+make\s+{re.escape(e)}\s+:", rendered, re.MULTILINE))
        return issues

    def render_help(self, show_examples: bool = False, rules_path: Optional[Path] = None) -> str:
        sections, _issues = self.parse_makefiles(rules_path=rules_path)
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

    def execute(self, examples: bool = False, check: bool = False, rules_path: Optional[Path] = None) -> int:
        if check:
            issues = self.validate_makefile_docs(rules_path=rules_path)
            print("✅ [TOOL-DEVEX-01] All Makefile targets satisfy English # Purpose:/# Examples: standard.") if not issues else [print(f"❌ {e}") for e in issues]
            return 0 if not issues else 1
        print(self.render_help(show_examples=examples, rules_path=rules_path))
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="[TOOL-DEVEX-01] Render grouped Makefile help or validate English doc headers.")
    parser.add_argument("--examples", action="store_true", help="Display concrete usage examples under each target.")
    parser.add_argument("--check", action="store_true", help="Validate full English # Purpose:/# Examples: compliance.")
    parser.add_argument("--root-dir", type=str, default=None, help="Optional workspace root directory.")
    parser.add_argument("--rules-path", type=str, default=None, help="Optional path to audit_rules.yaml.")
    args = parser.parse_args(argv)
    return MakeHelpTool(
        root_dir=Path(args.root_dir) if args.root_dir else Path(__file__).resolve().parent.parent,
        rules_path=Path(args.rules_path) if args.rules_path else None,
    ).execute(examples=args.examples, check=args.check)


if __name__ == "__main__":
    sys.exit(main())
