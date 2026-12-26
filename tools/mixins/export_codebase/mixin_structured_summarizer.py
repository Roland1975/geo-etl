# tools/mixins/export_codebase/mixin_structured_summarizer.py

from pathlib import Path
import re
from typing import List
import yaml

_SQL_CREATE_RE = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP(?:ORARY)?\s+)?(?:TABLE|VIEW|MACRO)\s+(?:IF\s+NOT\s+EXISTS\s+)?(\{[a-zA-Z0-9_]+\}|[a-zA-Z0-9_.]+)", re.IGNORECASE)
_MISSION_MODE_RE = re.compile(r"^\s*<!--\s*MODE:\s*(READ_ONLY_PLAN|READ_ONLY|WRITE_COMMIT)\b", re.MULTILINE)
_MISSION_H1_PFX_RE = re.compile(r"^Mission\s+\d+\s*(?:\[[A-Z_]+\]\s*)?[—–-]\s*")
_J2_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_.]*)")
_SH_VAR_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]+)=", re.MULTILINE)
_STAGE_INI_BOILERPLATE = ("enabled", "executor", "depends_on")
_MAX_SQL_CREATES = 2
_MAX_SQL_PARAMS = 1
_MAX_INI_KEYS = 3
_MAX_INI_DEPS = 2
_MAX_CSV_COLS = 6
_MAX_SPEC_BINDINGS = 1
_MAX_CONTRACTS_INLINE = 4
_MAX_MK_TARGETS = 8


class ExportStructuredSummarizerMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Structured metadata summarizer (SQL/YAML/INI/CSV/Make/MD/SH/TXT) for tmp/repo_tree.txt."""

    @staticmethod
    def _format_structured_file(rel_path: str, fpath: Path, raw_txt: str, lines: List[str], head_prefix: str, tags_s: str) -> List[str]:
        if rel_path.startswith("core/sql/") and rel_path.endswith(".sql"):
            clean_sql = re.sub(r"--[^\n]*", "", raw_txt)
            creates = list(dict.fromkeys(_SQL_CREATE_RE.findall(clean_sql)))
            params = sorted(set(re.findall(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", clean_sql)))
            creates_inner = ",".join(creates[:_MAX_SQL_CREATES]) + (f",+{len(creates) - _MAX_SQL_CREATES}" if len(creates) > _MAX_SQL_CREATES else "")
            creates_s = f" creates=[{creates_inner}]" if creates else ""
            params_inner = ",".join(params[:_MAX_SQL_PARAMS]) + (f",+{len(params) - _MAX_SQL_PARAMS}" if len(params) > _MAX_SQL_PARAMS else "")
            params_s = f" params=[{params_inner}]" if params else ""
            return [f"{head_prefix}{tags_s}{creates_s}{params_s}"]

        if rel_path.endswith((".yaml", ".yml")):
            try:
                y_doc = yaml.safe_load(raw_txt)
            except yaml.YAMLError:
                y_doc = None
            if isinstance(y_doc, dict):
                if rel_path.endswith(".yml") and "services" in y_doc and isinstance(y_doc["services"], dict):
                    return [f"{head_prefix}{tags_s} services=[{','.join(str(k) for k in y_doc['services'])}]"]
                if rel_path.startswith(("docs/ssot/", "docs/v")) and "/yaml/specs/" in rel_path and "specifications" in y_doc and isinstance(y_doc["specifications"], list) and y_doc["specifications"]:
                    sp = y_doc["specifications"][0]
                    sid = sp["id"] if "id" in sp else "-"
                    prms = len(sp["perimeters"]) if "perimeters" in sp and isinstance(sp["perimeters"], list) else 0
                    tb = [t.strip() for t in str(sp["test_binding"] if "test_binding" in sp else "").split(",") if t.strip()]
                    tb_s = ",".join(tb[:_MAX_SPEC_BINDINGS]) + (f",+{len(tb) - _MAX_SPEC_BINDINGS}" if len(tb) > _MAX_SPEC_BINDINGS else "")
                    p_s = f" p={prms}" if prms != 1 else ""
                    return [f"{head_prefix} spec_id={sid}{p_s} test_binding=[{tb_s}]"]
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
                    c_inner = ",".join(c_items[:_MAX_CONTRACTS_INLINE]) + (f",+{len(c_items) - _MAX_CONTRACTS_INLINE}" if len(c_items) > _MAX_CONTRACTS_INLINE else "")
                    return [f"{head_prefix}{exec_s} contracts=[{c_inner}]"]
                if rel_path.startswith(("docs/ssot/", "docs/v")) and "/yaml/pipeline/" in rel_path and "steps" in y_doc and isinstance(y_doc["steps"], list) and y_doc["steps"]:
                    st = y_doc["steps"][0]
                    stid, qar = (st["id"] if "id" in st else "-"), (st["qa_role"] if "qa_role" in st else "-")
                    inik = len(st["ini_keys"]) if "ini_keys" in st and isinstance(st["ini_keys"], list) else 0
                    qar_s = "" if qar == stid else f" qa_role={qar}"
                    return [f"{head_prefix} stage_id={stid}{qar_s} ini_keys={inik}"]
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
            if dep_m:
                keys = [k for k in keys if k not in _STAGE_INI_BOILERPLATE]
                deps = [d for d in re.sub(r'["\'\s\[\]]+', "", dep_m.group(1)).split(",") if d]
                dep_inner = ",".join(deps[:_MAX_INI_DEPS]) + (f",+{len(deps) - _MAX_INI_DEPS}" if len(deps) > _MAX_INI_DEPS else "")
                dep_s = f" depends_on=[{dep_inner}]"
            else:
                dep_s = ""
            loads_s = f" loads={loads_cnt}" if loads_cnt else ""
            sec_s = "" if secs in ([fpath.stem], [fpath.stem.removeprefix("iso_")], [fpath.stem.removeprefix("common_")]) else f" sections=[{','.join(secs)}]"
            keys_s = ",".join(keys[:_MAX_INI_KEYS]) + (f",+{len(keys) - _MAX_INI_KEYS}" if len(keys) > _MAX_INI_KEYS else "")
            return [f"{head_prefix}{sec_s}{dep_s}{loads_s} keys=[{keys_s}]"]

        if rel_path.startswith("config/csv/") and rel_path.endswith(".csv"):
            d_lines = [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
            cols = [c.strip() for c in d_lines[0].split(",") if c.strip()] if d_lines else []
            cols_s = ",".join(cols[:_MAX_CSV_COLS]) + (f",+{len(cols) - _MAX_CSV_COLS}" if len(cols) > _MAX_CSV_COLS else "")
            return [f"{head_prefix} rows={max(0, len(d_lines) - 1)} cols({len(cols)})=[{cols_s}]"]
        if rel_path == "Makefile" or rel_path.endswith(".mk"):
            tgts = list(dict.fromkeys(t for t in re.findall(r"^([a-zA-Z0-9_.-]+)\s*:(?!=)", raw_txt, flags=re.MULTILINE) if t != ".PHONY"))
            incs = [m.strip() for m in re.findall(r"^include\s+(.+)$", raw_txt, flags=re.MULTILINE)] if not tgts else []
            tgts_inner = ",".join(tgts[:_MAX_MK_TARGETS]) + (f",+{len(tgts) - _MAX_MK_TARGETS}" if len(tgts) > _MAX_MK_TARGETS else "")
            return [f"{head_prefix}{tags_s} includes=[{','.join(incs)}]"] if incs else [f"{head_prefix}{tags_s} targets=[{tgts_inner}]"]
        if rel_path.endswith(".j2"):
            return [f"{head_prefix}{tags_s} vars=[{','.join(sorted(set(_J2_VAR_RE.findall(raw_txt))))}]"]
        if rel_path.endswith(".md"):
            heads = [h for ln in lines if re.match(r"^#\s+\S", ln) and (h := re.sub(r"^#+\s*", "", ln).strip()) != rel_path]
            h0 = _MISSION_H1_PFX_RE.sub("", heads[0]).strip() if (heads and rel_path.startswith("docs/missions/")) else (heads[0] if heads else "")
            title = (h0[:36] + "...") if len(h0) > 39 else h0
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
