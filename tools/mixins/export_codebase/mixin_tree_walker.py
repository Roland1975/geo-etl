# tools/mixins/export_codebase/mixin_tree_walker.py

import ast
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Tuple
import yaml

from tools.mixins.audit_fractal.mixin_workspace_scanner import WorkspaceScannerMixin
from tools.mixins.export_codebase.mixin_pattern_matcher import EXCLUDED_DIRS, EXCLUDED_EXTS, EXCLUDED_FILES

_TAG_RE = re.compile(r"\[(?:GLOBAL|REG|TOOL|DAG)-[A-Z0-9_-]+\]")
_SQL_CREATE_RE = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP(?:ORARY)?\s+)?(?:TABLE|VIEW|MACRO)\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-zA-Z0-9_.]+)", re.IGNORECASE)


class ExportTreeWalkerMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Physical workspace tree walker, filter, and AST symbol summarizer mixin."""

    @staticmethod
    def get_physical_files(version: str) -> List[str]:
        all_files: List[str] = []
        for root, dirs, files in os.walk("."):
            rel_root = "" if os.path.relpath(root, ".") == "." else os.path.relpath(root, ".")
            dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
            if rel_root.startswith("docs"):
                parts = rel_root.split(os.sep)
                if (len(parts) >= 2 and parts[1] not in (version, "guides", "prompts", "missions")) or (len(parts) >= 3 and parts[1] == version and parts[2] not in ["yaml"]):
                    continue
            for file in files:
                if file in EXCLUDED_FILES or any(file.endswith(ext) for ext in EXCLUDED_EXTS):
                    continue
                rel_path = os.path.join(rel_root, file).replace("\\", "/").lstrip("/")
                if (rel_path.startswith(f"docs/{version}/") and not (rel_path.endswith(".yaml") or rel_path.endswith("prompt_initio.txt"))) or (rel_path.startswith("docs/guides/") and not rel_path.endswith(".md")) or (rel_path.startswith("docs/prompts/") and not rel_path.endswith(".txt")) or (rel_path.startswith("docs/missions/") and not rel_path.endswith(".md")):
                    continue
                if file == "__init__.py" and not _TAG_RE.search(raw_i := Path(rel_path).read_text(encoding="utf-8", errors="replace")) and "__all__" not in raw_i and not re.search(r"^\s*(?:async\s+)?(?:def|class)\b", raw_i, re.MULTILINE):
                    continue
                all_files.append(rel_path)
        return sorted(all_files)

    @classmethod
    def should_skip_export_file(cls: Any, rel_path: str, inc_pats: List[str], excl_pats: List[str], explicit_excl: List[str]) -> bool:
        if inc_pats and not cls._matches_any_pattern(rel_path, inc_pats):
            return True
        active_excl = explicit_excl if inc_pats else excl_pats
        return bool(active_excl) and cls._matches_any_pattern(rel_path, active_excl)

    @classmethod
    def collect_filtered_files(cls: Any, version: str, inc_str: str = "", excl_str: str = "", include_yaml: bool = False, include_all: bool = False) -> Tuple[List[str], int]:
        inc_pats = [p.strip() for p in inc_str.split(",") if p.strip()]
        explicit_excl = [p.strip() for p in excl_str.split(",") if p.strip()]
        excl_pats = cls.build_active_exclusions(excl_str, include_yaml=include_yaml, include_all=include_all)
        selected: List[str] = []
        skipped_count = 0
        for rel_path in cls.get_physical_files(version):
            if cls.should_skip_export_file(rel_path, inc_pats, excl_pats, explicit_excl):
                skipped_count += 1
            else:
                selected.append(rel_path)
        if inc_pats and not selected:
            raise ValueError(f"[TOOL-DEVEX-04] Fail-Fast: No repository files matched inclusion filter incl='{inc_str}'.")
        return selected, skipped_count

    @classmethod
    def summarize_repo_file_ast(cls: Any, rel_path: str, ceilings: Dict[str, int], root_dir: Path = Path(".")) -> List[str]:
        fpath = root_dir / rel_path
        raw_txt = fpath.read_text(encoding="utf-8", errors="replace") if fpath.is_file() else ""
        lines = raw_txt.splitlines()
        n_lines = len(lines)
        if rel_path.startswith("config/ini/") and rel_path.endswith(".ini"):
            max_l = str(ceilings["INI"])
        elif rel_path.startswith("core/sql/") and rel_path.endswith(".sql"):
            max_l = str(ceilings["SQL"])
        elif rel_path == "tests/conftest.py":
            max_l = str(ceilings["CONFTEST"])
        elif rel_path.startswith("tests/") and rel_path.endswith(".py"):
            max_l = str(ceilings["TEST"])
        elif rel_path.startswith("tools/") and rel_path.endswith(".py"):
            max_l = str(ceilings["TOOL"])
        elif (rel_path == "main.py" or rel_path.startswith(("config/", "core/", "executors/"))) and rel_path.endswith(".py"):
            max_l = str(ceilings["PROD"])
        elif rel_path.startswith("docs/v") and "/yaml/specs/" in rel_path and rel_path.endswith(".yaml"):
            max_l = str(ceilings["YAML_SPEC"])
        else:
            max_l = "-"
        raw_tags = sorted(set(_TAG_RE.findall(raw_txt)))
        if raw_tags and not rel_path.endswith(".md"):
            tg_grp: Dict[str, List[str]] = {}
            for t in (x.strip("[]") for x in raw_tags):
                p, _, sfx = t.rpartition("-")
                tg_grp.setdefault(p, []).append(sfx)
            tags_s = " tags=[" + ";".join(f"{p}-{','.join(v)}" if p else ",".join(v) for p, v in tg_grp.items()) + "]"
        else:
            tags_s = ""
        def_b = WorkspaceScannerMixin.compute_ast_def_budget(fpath, rel_path)
        head_prefix = (f"{rel_path} [{n_lines}/{max_l}L | def={def_b}]" if def_b != "-/-" else f"{rel_path} [{n_lines}/{max_l}L]") if max_l != "-" else f"{rel_path} [{n_lines} / -]"

        if rel_path.endswith(".py"):
            try:
                tree = ast.parse(raw_txt, filename=rel_path)
            except SyntaxError:
                return [f"{head_prefix}{tags_s}"]
            cls_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
            if rel_path.startswith("tests/") and fpath.name.startswith("test_") and cls_nodes:
                c0 = cls_nodes[0]
                bases0 = f"({','.join(ast.unparse(b) for b in c0.bases)})" if c0.bases else ""
                t_defs = [f"def {m.name}" for m in c0.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test_")]
                t_s = f": {';'.join(t_defs)}" if t_defs else ""
                return [f"{head_prefix}{tags_s} - class {c0.name}{bases0}{t_s}"]
            defined_names = {c.name for c in cls_nodes} | {fn.name for fn in tree.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))}
            exp_s = ""
            for st in tree.body:
                if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in st.targets) and isinstance(st.value, (ast.List, ast.Tuple)):
                    exps = [e.value for e in st.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str) and (not cls_nodes or e.value not in defined_names)]
                    exp_s = f" exports=[{','.join(exps)}]" if exps else ""
            out = [f"{head_prefix}{tags_s}{exp_s}"]
            for c_node in cls_nodes:
                bases = f"({','.join(ast.unparse(b) for b in c_node.bases)})" if c_node.bases else ""
                m_sigs: List[str] = []
                for m in c_node.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        args_l = [a.arg for a in (m.args.posonlyargs + m.args.args + m.args.kwonlyargs) if a.arg not in ("self", "cls")]
                        a_str = ",".join(args_l[:5]) + (f",+{len(args_l) - 5}" if len(args_l) > 5 else "")
                        m_sigs.append(f"{'async def' if isinstance(m, ast.AsyncFunctionDef) else 'def'} {m.name}({a_str})")
                out.append(f"  class {c_node.name}{bases}: {';'.join(m_sigs)}" if m_sigs else f"  class {c_node.name}{bases}")
            f_sigs: List[str] = []
            for fn in tree.body:
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args_l = [a.arg for a in (fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs) if a.arg not in ("self", "cls")]
                    a_str = ",".join(args_l[:5]) + (f",+{len(args_l) - 5}" if len(args_l) > 5 else "")
                    f_sigs.append(f"{'async def' if isinstance(fn, ast.AsyncFunctionDef) else 'def'} {fn.name}({a_str})")
            if f_sigs:
                out.append(f"  {';'.join(f_sigs)}")
            return out

        if rel_path.startswith("core/sql/") and rel_path.endswith(".sql"):
            creates = list(dict.fromkeys(_SQL_CREATE_RE.findall(raw_txt)))
            params = sorted(set(re.findall(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", raw_txt)))
            return [f"{head_prefix}{tags_s} creates=[{','.join(creates)}] params=[{','.join(params)}]"]

        if rel_path.endswith(".yaml"):
            try:
                y_doc = yaml.safe_load(raw_txt)
            except Exception:
                y_doc = None
            if isinstance(y_doc, dict):
                if rel_path.startswith("docs/v") and "/yaml/specs/" in rel_path and "specifications" in y_doc and isinstance(y_doc["specifications"], list) and y_doc["specifications"]:
                    sp = y_doc["specifications"][0]
                    sid, prms = (sp["id"] if "id" in sp else "-"), (len(sp["perimeters"]) if "perimeters" in sp and isinstance(sp["perimeters"], list) else 0)
                    tb = [t.strip() for t in str(sp["test_binding"] if "test_binding" in sp else "").split(",") if t.strip()]
                    return [f"{head_prefix} spec_id={sid} perimeters={prms} test_binding=[{', '.join(tb)}]"]
                if rel_path.startswith("config/contracts/"):
                    c_list = y_doc["contracts"] if "contracts" in y_doc and isinstance(y_doc["contracts"], list) else []
                    ex = str(c_list[0]["executor"]) if c_list and "executor" in c_list[0] else "-"
                    c_items: List[str] = []
                    for c in c_list:
                        if isinstance(c, dict):
                            cid = str(c["contract_id"]) if "contract_id" in c else (str(c["theme"]) + "_" + str(c["type"]) if "theme" in c and "type" in c else (str(c["theme"]) if "theme" in c else "contract"))
                            ncols = len(c["columns"]) if "columns" in c and isinstance(c["columns"], list) else (len(c["added_columns"]) if "added_columns" in c and isinstance(c["added_columns"], list) else 0)
                            c_items.append(f"{cid}({ncols}c)")
                    return [f"{head_prefix} exec={ex} contracts=[{','.join(c_items)}]"]
                if rel_path.startswith("docs/v") and "/yaml/pipeline/" in rel_path and "steps" in y_doc and isinstance(y_doc["steps"], list) and y_doc["steps"]:
                    st = y_doc["steps"][0]
                    stid, qar = (st["id"] if "id" in st else "-"), (st["qa_role"] if "qa_role" in st else "-")
                    inik = len(st["ini_keys"]) if "ini_keys" in st and isinstance(st["ini_keys"], list) else 0
                    return [f"{head_prefix} stage_id={stid} qa_role={qar} ini_keys={inik}"]
                doc_d = y_doc["document"] if "document" in y_doc and isinstance(y_doc["document"], dict) else {}
                summary = str(doc_d["title"]).strip() if "title" in doc_d else f"keys=[{', '.join(str(k) for k in y_doc.keys())}]"
                return [f"{head_prefix}{tags_s} — {summary}"]

        if rel_path.startswith("config/ini/") and rel_path.endswith(".ini"):
            secs = re.findall(r"^\s*\[([^\]]+)\]", raw_txt, flags=re.MULTILINE)
            all_keys = re.findall(r"^\s*([a-zA-Z0-9_]+)\s*=", raw_txt, flags=re.MULTILINE)
            loads_cnt = sum(1 for k in all_keys if k.startswith("load_") and k.endswith("_current_run"))
            keys = [k for k in all_keys if not (k.startswith("load_") and k.endswith("_current_run"))]
            dep_m = re.search(r"^\s*depends_on\s*=\s*(\[[^\]]*\])", raw_txt, flags=re.MULTILINE | re.DOTALL)
            dep_s = (" depends_on=" + re.sub(r'["\s]+', "", dep_m.group(1))) if dep_m else ""
            loads_s = f" loads={loads_cnt}" if loads_cnt else ""
            keys_s = ",".join(keys[:25]) + (f",+{len(keys) - 25}" if len(keys) > 25 else "")
            return [f"{head_prefix} sections=[{','.join(secs)}]{dep_s}{loads_s} keys=[{keys_s}]"]

        if rel_path.startswith("config/csv/") and rel_path.endswith(".csv"):
            d_lines = [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
            cols = [c.strip() for c in d_lines[0].split(",") if c.strip()] if d_lines else []
            return [f"{head_prefix} rows={max(0, len(d_lines) - 1)} cols({len(cols)})=[{','.join(cols)}]"]

        if rel_path == "Makefile" or rel_path.endswith(".mk"):
            tgts = list(dict.fromkeys(t for t in re.findall(r"^([a-zA-Z0-9_.-]+)\s*:(?!=)", raw_txt, flags=re.MULTILINE) if t != ".PHONY"))
            return [f"{head_prefix}{tags_s} targets=[{','.join(tgts)}]"]
        if rel_path.endswith(".j2"):
            j_vars = sorted(set(re.findall(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_.]*)", raw_txt)))
            return [f"{head_prefix}{tags_s} vars=[{','.join(j_vars)}]"]
        if rel_path.endswith(".md"):
            heads = [re.sub(r"^#+\s*", "", ln).strip() for ln in lines if re.match(r"^#\s+\S", ln)]
            return [f"{head_prefix}{tags_s} — {heads[0]}" if heads else f"{head_prefix}{tags_s}"]
        if rel_path.endswith(".sh"):
            sh_vars = sorted(set(re.findall(r"^([A-Z][A-Z0-9_]+)=", raw_txt, flags=re.MULTILINE)))
            return [f"{head_prefix}{tags_s} vars=[{','.join(sh_vars)}]"]

        return [f"{head_prefix}{tags_s}"]
