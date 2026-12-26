# tools/mixins/export_codebase/mixin_ast_summarizer.py

import ast
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from tools.mixins.audit_fractal.mixin_workspace_scanner import WorkspaceScannerMixin

_TAG_RE = re.compile(r"\[(?:(?:GLOBAL|REG|TOOL|DAG)-[A-Z0-9_-]+|[A-Z]{2,}-[A-Z0-9]+(?:-[A-Z0-9]+)*-\d+)\]")
_CONTRACT_GETTER_RE = re.compile(r"^get_[a-z0-9_]+_contract$")
_UTILS_FACADE_RE = re.compile(r"^core/utils/utils_[a-z0-9_]+\.py$")
_MAX_FREE_FUNCS = 8
_MAX_EXPORTS_INLINE = 2
_EXPORTS_HEAD = 1
_MAX_BASES_INLINE = 2
_BASES_HEAD = 1
_MAX_CLASS_METHODS = 6
_MAX_INLINE_AST_LINE = 180
_MAX_TAGS_PER_GROUP = 6


class ExportAstSummarizerMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Compact Python AST summarizer and dispatcher for tmp/repo_tree.txt."""

    @staticmethod
    def _format_python_ast(rel_path: str, fpath: Path, raw_txt: str, head_prefix: str, tags_s: str) -> List[str]:
        try:
            tree = ast.parse(raw_txt, filename=rel_path)
        except SyntaxError:
            return [f"{head_prefix}{tags_s}"]
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        if rel_path.startswith("tests/") and fpath.name.startswith("test_") and cls_nodes:
            c0 = cls_nodes[0]
            t_nodes = [m for m in c0.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test_")]
            if t_nodes:
                stem = fpath.stem
                sp_t = stem.split("_")
                t_defs: List[str] = []
                for tm in t_nodes:
                    if tm.name == stem:
                        continue
                    if tm.name.startswith(f"{stem}_"):
                        t_defs.append(f"+{tm.name[len(stem) + 1:]}")
                        continue
                    mn_t = tm.name.split("_")
                    k = 0
                    while k < len(sp_t) and k < len(mn_t) and sp_t[k] == mn_t[k]:
                        k += 1
                    t_defs.append(f"~{'_'.join(mn_t[k:])}" if 4 <= k < len(mn_t) else f"def {tm.name}")
                return [f"{head_prefix}{tags_s} - {';'.join(t_defs)}"] if t_defs else [f"{head_prefix}{tags_s}"]
            bases0 = f"({','.join(ast.unparse(b) for b in c0.bases)})" if c0.bases else ""
            return [f"{head_prefix}{tags_s} - class {c0.name}{bases0}"]

        defined_names = {c.name for c in cls_nodes} | {fn.name for fn in tree.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))}
        exp_s = ""
        if not _UTILS_FACADE_RE.match(rel_path):
            for st in tree.body:
                if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in st.targets) and isinstance(st.value, (ast.List, ast.Tuple)):
                    exps = [e.value for e in st.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str) and (not cls_nodes or e.value not in defined_names)]
                    if len(exps) > _MAX_EXPORTS_INLINE:
                        exp_s = f" exports({len(exps)})=[{','.join(exps[:_EXPORTS_HEAD])},+{len(exps) - _EXPORTS_HEAD}]"
                    elif exps:
                        exp_s = f" exports=[{','.join(exps)}]"

        out = [f"{head_prefix}{tags_s}{exp_s}"]
        for c_node in cls_nodes:
            b_list = [ast.unparse(b) for b in c_node.bases]
            if len(b_list) > _MAX_BASES_INLINE:
                bases = f"({','.join(b_list[:_BASES_HEAD])},+{len(b_list) - _BASES_HEAD})"
            elif b_list:
                bases = f"({','.join(b_list)})"
            else:
                bases = ""
            m_entries: List[Tuple[Any, List[str], bool]] = []
            for m in c_node.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args_l = [a.arg for a in (m.args.posonlyargs + m.args.args + m.args.kwonlyargs) if a.arg not in ("self", "cls")]
                    is_getter = (not isinstance(m, ast.AsyncFunctionDef)) and bool(_CONTRACT_GETTER_RE.match(m.name)) and (not args_l or args_l == ["metric_crs"])
                    m_entries.append((m, args_l, is_getter))
            if len(m_entries) > 1:
                m_entries = [e for e in m_entries if e[0].name != "__init__"]
            pub_entries = [e for e in m_entries if not e[0].name.startswith("_")]
            if pub_entries:
                m_entries = [e for e in m_entries if not (e[0].name.startswith("_") and not e[0].name.startswith("__"))]
            n_getters = sum(1 for _, _, g in m_entries if g)
            eff_count = (len(m_entries) - n_getters + 1) if n_getters >= 3 else len(m_entries)
            m_sigs: List[str] = []
            getters_emitted = False
            for m, args_l, is_getter in m_entries:
                if is_getter and n_getters >= 3:
                    if not getters_emitted:
                        m_sigs.append(f"{n_getters}× get_*_contract()")
                        getters_emitted = True
                    continue
                a_str = str(len(args_l)) if args_l else ""
                if eff_count >= 2:
                    m_sigs.append(f"{'async ' if isinstance(m, ast.AsyncFunctionDef) else ''}{m.name}({a_str})")
                else:
                    m_sigs.append(f"{'async def' if isinstance(m, ast.AsyncFunctionDef) else 'def'} {m.name}({a_str})")
            if len(m_sigs) > _MAX_CLASS_METHODS:
                m_body = f"{';'.join(m_sigs[:_MAX_CLASS_METHODS])};+{len(m_sigs) - _MAX_CLASS_METHODS} defs"
            else:
                m_body = ";".join(m_sigs)
            out.append(f"  class {c_node.name}{bases}: {m_body}" if m_sigs else f"  class {c_node.name}{bases}")

        f_sigs: List[str] = []
        for fn in tree.body:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args_l = [a.arg for a in (fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs) if a.arg not in ("self", "cls")]
                a_str = str(len(args_l)) if args_l else ""
                f_sigs.append(f"{'async def' if isinstance(fn, ast.AsyncFunctionDef) else 'def'} {fn.name}({a_str})")
        if f_sigs:
            if len(f_sigs) > _MAX_FREE_FUNCS:
                out.append(f"  {';'.join(f_sigs[:_MAX_FREE_FUNCS])};+{len(f_sigs) - _MAX_FREE_FUNCS} defs")
            elif cls_nodes and len(f_sigs) == 1:
                out[-1] = f"{out[-1]} | {f_sigs[0]}"
            else:
                out.append(f"  {';'.join(f_sigs)}")
        if len(out) == 2 and out[1].startswith("  ") and len(out[0]) + 3 + len(out[1].strip()) <= _MAX_INLINE_AST_LINE:
            return [f"{out[0]} - {out[1].strip()}"]
        return out

    @classmethod
    def summarize_repo_file_ast(cls: Any, rel_path: str, ceilings: Dict[str, int], root_dir: Path = Path(".")) -> List[str]:
        fpath = root_dir / rel_path
        raw_txt = fpath.read_text(encoding="utf-8", errors="replace") if fpath.is_file() else ""
        lines = raw_txt.splitlines()
        n_lines = len(lines)
        max_l_int: Optional[int] = None
        if rel_path.startswith("config/ini/") and rel_path.endswith(".ini"):
            max_l_int = ceilings["INI"]
        elif rel_path.startswith("core/sql/") and rel_path.endswith(".sql"):
            max_l_int = ceilings["SQL"]
        elif rel_path == "tests/conftest.py":
            max_l_int = ceilings["CONFTEST"]
        elif rel_path.startswith("tests/") and rel_path.endswith(".py"):
            max_l_int = ceilings["TEST"]
        elif rel_path.startswith("tools/") and rel_path.endswith(".py"):
            max_l_int = ceilings["TOOL"]
        elif (rel_path == "main.py" or rel_path.startswith(("config/", "core/", "executors/"))) and rel_path.endswith(".py"):
            max_l_int = ceilings["PROD"]
        elif rel_path.startswith(("docs/ssot/", "docs/v")) and "/yaml/specs/" in rel_path and rel_path.endswith(".yaml"):
            max_l_int = ceilings["YAML_SPEC"]

        near_sfx = "!NEAR" if (max_l_int is not None and n_lines * 100 >= max_l_int * 85) else ""
        def_b = WorkspaceScannerMixin.compute_ast_def_budget(fpath, rel_path)
        if max_l_int is not None:
            head_prefix = f"{rel_path} [{n_lines}/{max_l_int}L{near_sfx} | def={def_b}]" if def_b != "-/-" else f"{rel_path} [{n_lines}/{max_l_int}L{near_sfx}]"
        else:
            head_prefix = f"{rel_path} [{n_lines} / -]"

        omit_tags = rel_path.endswith(".md") or rel_path.startswith(("tests/", "core/sql/", "mixins/")) or "/mixins/" in rel_path
        raw_tags: List[str] = [] if omit_tags else sorted(set(_TAG_RE.findall(raw_txt)))
        if raw_tags:
            tg_grp: Dict[str, List[str]] = {}
            for t in (x.strip("[]") for x in raw_tags):
                p, _, sfx = t.rpartition("-")
                tg_grp.setdefault(p, []).append(sfx)
            tg_parts: List[str] = []
            for p, v in tg_grp.items():
                sv = sorted(v, key=lambda s: (0, int(s)) if s.isdigit() else (1, s))
                body = ",".join(sv[:_MAX_TAGS_PER_GROUP]) + (f",+{len(sv) - _MAX_TAGS_PER_GROUP}" if len(sv) > _MAX_TAGS_PER_GROUP else "")
                tg_parts.append(f"{p}-{body}" if p else body)
            tags_s = " tags=[" + ";".join(tg_parts) + "]"
        else:
            tags_s = ""

        if rel_path.endswith(".py"):
            return cls._format_python_ast(rel_path, fpath, raw_txt, head_prefix, tags_s)
        return cls._format_structured_file(rel_path, fpath, raw_txt, lines, head_prefix, tags_s)
