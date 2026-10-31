# tools/mixins/audit_workspace/mixin_exception_sig_auditor.py
# VERSION ID: 02

import ast
from pathlib import Path
import re
from typing import Dict, List, Tuple

_INI_TAG_COMMENT_RE = re.compile(r"^\s*[;#]\s*\[(?:GLOBAL|REG|TOOL|DAG)-[A-Z0-9_-]+\]")
_INLINE_SQL_RE = re.compile(
    r"\b(?:SELECT|WITH|CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+)?(?:TABLE|VIEW|MACRO)|INSERT\s+INTO)\b",
    re.IGNORECASE,
)

FORBIDDEN_DEFAULT_SIGNATURES: Dict[Tuple[str, str], Tuple[str, ...]] = {
    ("core/utils/reduce_reports/reduce_cartesian_hydrator.py", "hydrate_cartesian_cube_query"): ("num_dims",),
    ("core/udfs/udfs_polyfill_flat.py", "polyfill_wkb_to_flat_arrow_table"): (
        "target_res",
        "parent_res",
    ),
    ("core/udfs/udfs_polyfill_flat.py", "polyfill_divisions_to_flat_arrow_table"): (
        "target_res",
        "parent_res",
    ),
}


class ExceptionAndSignatureAuditorMixin:
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-27] & [GLOBAL-ARC-31] Audits INI modularity/tags,
    forbids bare 'raise' or untagged exceptions, forbids hardcoded signature defaults,
    and forbids inline SQL strings >= 10 lines in production Python files[cite: 1].
    """

    @staticmethod
    def collect_ini_hygiene_issues(root_dir: Path, max_ini_lines: int) -> List[str]:
        ini_dir = root_dir / "config/ini"
        if not ini_dir.exists():
            return []
        issues: List[str] = []
        for ini_path in sorted(ini_dir.glob("*.ini")):
            rel = ini_path.relative_to(root_dir).as_posix()
            lines = ini_path.read_text(encoding="utf-8").splitlines()
            if len(lines) > max_ini_lines:
                issues.append(f"{rel}: {len(lines)} lines > max_ini_lines={max_ini_lines}")
            if not any(_INI_TAG_COMMENT_RE.match(ln) for ln in lines):
                issues.append(f"{rel}: missing '; [TAG]' architectural comment header")
        return issues

    @staticmethod
    def collect_untagged_raises_and_defaults(
        root_dir: Path, prod_py: List[Path]
    ) -> Tuple[List[str], List[str]]:
        raise_issues: List[str] = []
        sig_issues: List[str] = []
        for py_file in prod_py:
            if not py_file.exists():
                continue
            rel = py_file.relative_to(root_dir).as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Raise):
                    if node.exc is None or isinstance(node.exc, ast.Name):
                        raise_issues.append(
                            f"{rel}:{node.lineno}: bare 'raise' or 'raise <var>' forbidden [GLOBAL-ARC-27]"
                        )
                    elif isinstance(node.exc, ast.Call):
                        unparsed = ast.unparse(node.exc)
                        if not any(t in unparsed for t in ("[", "rule_tag", "tagged_msg")):
                            raise_issues.append(
                                f"{rel}:{node.lineno}: exception raised without [TAG] -> {unparsed}"
                            )
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    key = (rel, node.name)
                    if key in FORBIDDEN_DEFAULT_SIGNATURES:
                        forbidden_args = set(FORBIDDEN_DEFAULT_SIGNATURES[key])
                        arg_names = [a.arg for a in node.args.args]
                        num_defs = len(node.args.defaults)
                        defaulted = set(arg_names[-num_defs:]) if num_defs > 0 else set()
                        bad = sorted(forbidden_args & defaulted)
                        if bad:
                            sig_issues.append(
                                f"{rel}:{node.lineno}: forbidden hardcoded default on {node.name}({', '.join(bad)})"
                            )
                elif isinstance(node, (ast.Constant, ast.JoinedStr)):
                    span = (getattr(node, "end_lineno", node.lineno) or node.lineno) - node.lineno + 1
                    if span >= 10:
                        raw_txt = (
                            node.value
                            if isinstance(node, ast.Constant) and isinstance(node.value, str)
                            else (
                                "".join(
                                    v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)
                                )
                                if isinstance(node, ast.JoinedStr)
                                else ""
                            )
                        )
                        if raw_txt and _INLINE_SQL_RE.search(raw_txt):
                            sig_issues.append(
                                f"[INLINE SQL >= 10L] {rel}:{node.lineno}: inline SQL string spans {span} lines (>= 10L)"
                            )
        return raise_issues, sig_issues