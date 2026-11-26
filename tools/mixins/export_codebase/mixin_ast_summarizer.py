# tools/mixins/export_codebase/mixin_ast_summarizer.py

import ast
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import yaml

from tools.mixins.audit_fractal.mixin_workspace_scanner import WorkspaceScannerMixin

_TAG_RE = re.compile(r"\[(?:GLOBAL|REG|TOOL|DAG)-[A-Z0-9_-]+\]")
_SQL_CREATE_RE = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP(?:ORARY)?\s+)?(?:TABLE|VIEW|MACRO)\s+(?:IF\s+NOT\s+EXISTS\s+)?(\{[a-zA-Z0-9_]+\}|[a-zA-Z0-9_.]+)", re.IGNORECASE)
_CONTRACT_GETTER_RE = re.compile(r"^get_[a-z0-9_]+_contract$")
_MISSION_MODE_RE = re.compile(r"^\s*<!--\s*MODE:\s*(READ_ONLY|WRITE_COMMIT)\b", re.MULTILINE)
_J2_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_.]*)")
_SH_VAR_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]+)=", re.MULTILINE)
_MAX_SIG_ARGS = 2
_MAX_EXPORTS_INLINE = 12
_EXPORTS_HEAD = 8
_MAX_SQL_PARAMS = 15
_MAX_INI_KEYS = 15


class ExportAstSummarizerMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Compact AST and structured metadata summarizer for tmp/repo_tree.txt."""

    @staticmethod
    def _format_python_ast(rel_path: str, fpath: Path, raw_txt: str, head_prefix: str, tags_s: str) -> List[str]:
        try:
            tree = ast.parse(raw_txt, filename=rel_path)
        except SyntaxError:
            return [f"{head_prefix}{tags_s}"]
        cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        if rel_path.startswith("tests/") and fpath.name.startswith("test_") and cls_nodes:
            c0 = cls_nodes[0]
            t_defs = [f"def {m.name}" for m in c0.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test_")]
            if t_defs:
                return [f"{head_prefix}{tags_s} - {';'.join(t_defs)}"]
            bases0 = f"({','.join(ast.unparse(b) for b in c0.bases)})" if c0.bases else ""
            return [f"{head_prefix}{tags_s} - class {c0.name}{bases0}"]

        defined_names = {c.name for c in cls_nodes} | {fn.name for fn in tree.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))}
        exp_s = ""
        for st in tree.body:
            if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in st.targets) and isinstance(st.value, (ast.List, ast.Tuple)):
                exps = [e.value for e in st.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str) and (not cls_nodes or e.value not in defined_names)]
                if len(exps) > _MAX_EXPORTS_INLINE:
                    exp_s = f" exports({len(exps)})=[{','.join(exps[:_EXPORTS_HEAD])},+{len(exps) - _EXPORTS_HEAD}]"
                elif exps:
                    exp_s = f" exports=[{','.join(exps)}]"

        out = [f"{head_prefix}{tags_s}{exp_s}"]
        for c_node in cls_nodes:
            bases = f"({','.join(ast.unparse(b) for b in c_node.bases)})" if c_node.bases else ""
            m_entries: List[Tuple[Any, List[str], bool]] = []
            for m in c_node.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args_l = [a.arg for a in (m.args.posonlyargs + m.args.args + m.args.kwonlyargs) if a.arg not in ("self", "cls")]
                    is_getter = (not isinstance(m, ast.AsyncFunctionDef)) and bool(_CONTRACT_GETTER_RE.match(m.name)) and (not args_l or args_l == ["metric_crs"])
                    m_entries.append((m, args_l, is_getter))
            n_getters = sum(1 for _, _, g in m_entries if g)
            m_sigs: List[str] = []
            getters_emitted = False
            for m, args_l, is_getter in m_entries:
                if is_getter and n_getters >= 3:
                    if not getters_emitted:
                        m_sigs.append(f"{n_getters}× get_*_contract()")
                        getters_emitted = True
                    continue
                a_str = ",".join(args_l[:_MAX_SIG_ARGS]) + (f",+{len(args_l) - _MAX_SIG_ARGS}" if len(args_l) > _MAX_SIG_ARGS else "")
                m_sigs.append(f"{'async def' if isinstance(m, ast.AsyncFunctionDef) else 'def'} {m.name}({a_str})")
            out.append(f"  class {c_node.name}{bases}: {';'.join(m_sigs)}" if m_sigs else f"  class {c_node.name}{bases}")

        f_sigs: List[str] = []
        for fn in tree.body:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args_l = [a.arg for a in (fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs) if a.arg not in ("self", "cls")]
                a_str = ",".join(args_l[:_MAX_SIG_ARGS]) + (f",+{len(args_l) - _MAX_SIG_ARGS}" if len(args_l) > _MAX_SIG_ARGS else "")
                f_sigs.append(f"{'async def' if isinstance(fn, ast.AsyncFunctionDef) else 'def'} {fn.name}({a_str})")
        if f_sigs:
            out.append(f"  {';'.join(f_sigs)}")
        return out

    @staticmethod
    def _format_structured_file(rel_path: str, fpath: Path, raw_txt: str, lines: List[str], head_prefix: str, tags_s: str) -> List[str]:
        if rel_path.startswith("core/sql/") and rel_path.endswith(".sql"):
            clean_sql = re.sub(r"--[^\n]*", "", raw_txt)
            creates = list(dict.fromkeys(_SQL_CREATE_RE.findall(clean_sql)))
            params = sorted(set(re.findall(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", clean_sql)))
            params_s = ",".join(params[:_MAX_SQL_PARAMS]) + (f",+{len(params) - _MAX_SQL_PARAMS}" if len(params) > _MAX_SQL_PARAMS else "")
            return [f"{head_prefix}{tags_s} creates=[{','.join(creates)}] params=[{params_s}]"]

        if rel_path.endswith((".yaml", ".yml")):
            try:
                y_doc = yaml.safe_load(raw_txt)
            except yaml.YAMLError:
                y_doc = None
            if isinstance(y_doc, dict):
                if rel_path.endswith(".yml") and "services" in y_doc and isinstance(y_doc["services"], dict):
                    return [f"{head_prefix}{tags_s} services=[{','.join(str(k) for k in y_doc['services'])}]"]
                if rel_path.startswith("docs/v") and "/yaml/specs/" in rel_path and "specifications" in y_doc and isinstance(y_doc["specifications"], list) and y_doc["specifications"]:
                    sp = y_doc["specifications"][0]
                    sid = sp["id"] if "id" in sp else "-"
                    prms = len(sp["perimeters"]) if "perimeters" in sp and isinstance(sp["perimeters"], list) else 0
                    tb = [t.strip() for t in str(sp["test_binding"] if "test_binding" in sp else "").split(",") if t.strip()]
                    return [f"{head_prefix} spec_id={sid} perimeters={prms} test_binding=[{', '.join(tb)}]"]
                if rel_path.startswith("config/contracts/"):
                    c_list = y_doc["contracts"] if "contracts" in y_doc and isinstance(y_doc["contracts"], list) else []
                    ex = str(c_list[0]["executor"]) if c_list and "executor" in c_list[0] else "-"
                    c_items: List[str] = []
                    for c in c_list:
                        if isinstance(c, dict):
                            cid = str(c["contract_id"]) if "contract_id" in c else (str(c["theme"]) + "_" + str(c["type"]) if "theme" in c and "type" in c else (str(c["theme"]) if "theme" in c else "contract"))
                            is_add = "columns" not in c and "added_columns" in c and isinstance(c["added_columns"], list)
                            ncols = len(c["added_columns"]) if is_add else (len(c["columns"]) if "columns" in c and isinstance(c["columns"], list) else 0)
                            c_ex = str(c["executor"]) if "executor" in c else ex
                            pfx = f"{c_ex}:" if c_ex != ex else ""
                            c_items.append(f"{pfx}{cid}({'+' if is_add else ''}{ncols}c)")
                    omit_exec = rel_path.startswith("config/contracts/contract_") and ex == f"exec_{fpath.stem[len('contract_'):]}"
                    exec_s = "" if omit_exec else f" exec={ex}"
                    return [f"{head_prefix}{exec_s} contracts=[{','.join(c_items)}]"]
                if rel_path.startswith("docs/v") and "/yaml/pipeline/" in rel_path and "steps" in y_doc and isinstance(y_doc["steps"], list) and y_doc["steps"]:
                    st = y_doc["steps"][0]
                    stid, qar = (st["id"] if "id" in st else "-"), (st["qa_role"] if "qa_role" in st else "-")
                    inik = len(st["ini_keys"]) if "ini_keys" in st and isinstance(st["ini_keys"], list) else 0
                    return [f"{head_prefix} stage_id={stid} qa_role={qar} ini_keys={inik}"]
                doc_d = y_doc["document"] if "document" in y_doc and isinstance(y_doc["document"], dict) else {}
                summary = str(doc_d["title"]).strip() if "title" in doc_d else f"keys=[{', '.join(str(k) for k in y_doc.keys())}]"
                return [f"{head_prefix}{tags_s} — {summary}"]

        if rel_path.endswith(".ini"):
            secs = re.findall(r"^\s*\[([^\]]+)\]", raw_txt, flags=re.MULTILINE)
            if not rel_path.startswith("config/ini/"):
                return [f"{head_prefix}{tags_s} sections=[{','.join(secs)}]"]
            all_keys = re.findall(r"^\s*([a-zA-Z0-9_]+)\s*=", raw_txt, flags=re.MULTILINE)
            loads_cnt = sum(1 for k in all_keys if k.startswith("load_") and k.endswith("_current_run"))
            keys = [k for k in all_keys if not (k.startswith("load_") and k.endswith("_current_run"))]
            dep_m = re.search(r"^\s*depends_on\s*=\s*(\[[^\]]*\])", raw_txt, flags=re.MULTILINE | re.DOTALL)
            dep_s = (" depends_on=" + re.sub(r'["\s]+', "", dep_m.group(1))) if dep_m else ""
            loads_s = f" loads={loads_cnt}" if loads_cnt else ""
            sec_s = "" if secs == [fpath.stem] else f" sections=[{','.join(secs)}]"
            keys_s = ",".join(keys[:_MAX_INI_KEYS]) + (f",+{len(keys) - _MAX_INI_KEYS}" if len(keys) > _MAX_INI_KEYS else "")
            return [f"{head_prefix}{sec_s}{dep_s}{loads_s} keys=[{keys_s}]"]

        if rel_path.startswith("config/csv/") and rel_path.endswith(".csv"):
            d_lines = [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
            cols = [c.strip() for c in d_lines[0].split(",") if c.strip()] if d_lines else []
            return [f"{head_prefix} rows={max(0, len(d_lines) - 1)} cols({len(cols)})=[{','.join(cols)}]"]
        if rel_path == "Makefile" or rel_path.endswith(".mk"):
            tgts = list(dict.fromkeys(t for t in re.findall(r"^([a-zA-Z0-9_.-]+)\s*:(?!=)", raw_txt, flags=re.MULTILINE) if t != ".PHONY"))
            incs = [m.strip() for m in re.findall(r"^include\s+(.+)$", raw_txt, flags=re.MULTILINE)] if not tgts else []
            return [f"{head_prefix}{tags_s} includes=[{','.join(incs)}]"] if incs else [f"{head_prefix}{tags_s} targets=[{','.join(tgts)}]"]
        if rel_path.endswith(".j2"):
            return [f"{head_prefix}{tags_s} vars=[{','.join(sorted(set(_J2_VAR_RE.findall(raw_txt))))}]"]
        if rel_path.endswith(".md"):
            heads = [h for ln in lines if re.match(r"^#\s+\S", ln) and (h := re.sub(r"^#+\s*", "", ln).strip()) != rel_path]
            title = (heads[0][:69] + "...") if heads and len(heads[0]) > 72 else (heads[0] if heads else "")
            mode_m = _MISSION_MODE_RE.search(raw_txt) if rel_path.startswith("docs/missions/") else None
            mode_s = f" [{mode_m.group(1)}]" if mode_m else ""
            return [f"{head_prefix}{tags_s}{mode_s} — {title}" if title else f"{head_prefix}{tags_s}{mode_s}"]
        if rel_path.endswith(".sh"):
            return [f"{head_prefix}{tags_s} vars=[{','.join(sorted(set(_SH_VAR_RE.findall(raw_txt))))}]"]
        if rel_path == "requirements.txt":
            return [f"{head_prefix}{tags_s} pkgs={sum(1 for ln in lines if ln.strip() and not ln.lstrip().startswith('#'))}"]
        if rel_path.endswith(".txt"):
            p_vars = sorted(set(re.findall(r"\{([A-Z0-9_]+)\}", raw_txt)))
            t_ln = next((ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith(("#", "="))), "")
            return [f"{head_prefix}{tags_s} vars=[{','.join(p_vars)}]"] if p_vars else ([f"{head_prefix}{tags_s} — {t_ln[:72]}"] if t_ln else [f"{head_prefix}{tags_s}"])
        return [f"{head_prefix}{tags_s}"]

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
        elif rel_path.startswith("docs/v") and "/yaml/specs/" in rel_path and rel_path.endswith(".yaml"):
            max_l_int = ceilings["YAML_SPEC"]

        near_sfx = "!NEAR" if (max_l_int is not None and n_lines * 100 >= max_l_int * 85) else ""
        def_b = WorkspaceScannerMixin.compute_ast_def_budget(fpath, rel_path)
        if max_l_int is not None:
            head_prefix = f"{rel_path} [{n_lines}/{max_l_int}L{near_sfx} | def={def_b}]" if def_b != "-/-" else f"{rel_path} [{n_lines}/{max_l_int}L{near_sfx}]"
        else:
            head_prefix = f"{rel_path} [{n_lines} / -]"

        raw_tags = sorted(set(_TAG_RE.findall(raw_txt)))
        if raw_tags and not rel_path.endswith(".md"):
            tg_grp: Dict[str, List[str]] = {}
            for t in (x.strip("[]") for x in raw_tags):
                p, _, sfx = t.rpartition("-")
                tg_grp.setdefault(p, []).append(sfx)
            tags_s = " tags=[" + ";".join(f"{p}-{','.join(sorted(v, key=lambda s: (0, int(s)) if s.isdigit() else (1, s)))}" if p else ",".join(v) for p, v in tg_grp.items()) + "]"
        else:
            tags_s = ""

        if rel_path.endswith(".py"):
            return cls._format_python_ast(rel_path, fpath, raw_txt, head_prefix, tags_s)
        return cls._format_structured_file(rel_path, fpath, raw_txt, lines, head_prefix, tags_s)
