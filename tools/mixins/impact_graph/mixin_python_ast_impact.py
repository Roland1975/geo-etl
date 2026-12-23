# tools/mixins/impact_graph/mixin_python_ast_impact.py

import ast
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Set

_TAG_RE = re.compile(r"\[((?:GLOBAL-ARC|GLOBAL-CFG|GLOBAL-DEF|REG|TOOL)-[A-Z0-9_.-]+)\]")
_BARE_TAG_RE = re.compile(r"^\[?((?:GLOBAL-ARC|GLOBAL-CFG|GLOBAL-DEF|REG|TOOL)-[A-Z0-9_.-]+)\]?$")
_UPPER_CONST_RE = re.compile(r"^_?[A-Z][A-Z0-9_]+$")
_BASENAME_SKIP_DIRS = frozenset({".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".venv", "venv", "data", "tmp", "override", "logs", "qgis_profile", "_archive", "node_modules", "modules", "orchestrator"})
_PY_SCAN_ROOTS = ("main.py", "config", "core", "executors", "tools", "tests")
_KNOWN_EXTS = (".py", ".sql", ".yaml", ".ini", ".csv", ".mk")
_GENERIC_CALLS = {"__init__", "execute", "main", "run", "get", "items", "keys", "values"}
_GENERIC_BASE_CLASSES = {"BaseCLITool", "BaseProcessor", "BaseExecutor"}
_GENERIC_BASE_MODULES = {"tools.base_tool", "core.base_processor", "executors.base_executor"}


class PythonAstImpactMixin:
    """[TOOL-DEVEX-08] & [GLOBAL-ARC-31] Single-pass Python AST indexer, target resolver, and caller/mixin impact analyzer."""

    @staticmethod
    def scan_python_ast_index(root_dir: Path) -> Dict[str, Dict[str, Any]]:
        py_files: List[Path] = [f for e in _PY_SCAN_ROOTS for p in (root_dir / e,) for f in ([p] if p.is_file() and p.suffix == ".py" else ([x for x in sorted(p.rglob("*.py")) if "__pycache__" not in x.parts] if p.is_dir() else []))]
        index: Dict[str, Dict[str, Any]] = {}
        for pf in py_files:
            rel = pf.relative_to(root_dir).as_posix()
            mod = rel[:-3].replace("/", ".").removesuffix(".__init__")
            src = pf.read_text(encoding="utf-8", errors="replace")
            imports: Set[str] = set()
            classes: Dict[str, List[str]] = {}
            defs: Set[str] = set()
            calls: Set[str] = set()
            tree = ast.parse(src, filename=rel)
            for stmt in tree.body:
                if isinstance(stmt, ast.Assign):
                    for tgt in stmt.targets:
                        for nm in (tgt.elts if isinstance(tgt, (ast.Tuple, ast.List)) else (tgt,)):
                            if isinstance(nm, ast.Name) and _UPPER_CONST_RE.match(nm.id):
                                defs.add(nm.id)
                elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and _UPPER_CONST_RE.match(stmt.target.id):
                    defs.add(stmt.target.id)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module)
                    imports.update(x for a in node.names if a.name != "*" for x in (a.name, f"{node.module}.{a.name}"))
                elif isinstance(node, ast.ClassDef):
                    defs.add(node.name)
                    classes[node.name] = [b.id if isinstance(b, ast.Name) else b.attr for b in node.bases if isinstance(b, (ast.Name, ast.Attribute))]
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    defs.add(node.name)
                elif isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
                    calls.add(node.func.id if isinstance(node.func, ast.Name) else node.func.attr)
                elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and _UPPER_CONST_RE.match(node.id):
                    calls.add(node.id)
                elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and _UPPER_CONST_RE.match(node.attr):
                    calls.add(node.attr)
            index[rel] = {"module": mod, "imports": imports, "classes": classes, "defs": defs, "calls": calls, "tags": set(_TAG_RE.findall(src))}
        return index

    @staticmethod
    def resolve_impact_target(root_dir: Path, raw_target: str, ast_index: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        cleaned = raw_target.strip()
        m_tag = _BARE_TAG_RE.match(cleaned)
        if m_tag:
            tag_id = m_tag.group(1)
            matched: Set[str] = {r for r, info in ast_index.items() if tag_id in info["tags"]}
            for base_sub in ("config", "core/sql", "docs"):
                if (bp := root_dir / base_sub).is_dir():
                    for f in sorted(bp.rglob("*")):
                        if f.is_file() and f.suffix in (".sql", ".ini", ".yaml") and any(tok in f.read_text(encoding="utf-8", errors="replace") for tok in (f"[{tag_id}]", f'id: "{tag_id}"', f"id: {tag_id}")):
                            matched.add(f.relative_to(root_dir).as_posix())
            if not matched:
                raise ValueError(f"[TOOL-DEVEX-08] Unresolved impact tag: '{raw_target}'.")
            return {"kind": "tag", "raw": raw_target, "canonical": tag_id, "files": sorted(matched), "symbols": [], "tags": [tag_id]}

        norm = cleaned.lstrip("./")
        cand = root_dir / norm
        if cand.is_file() or norm.endswith(_KNOWN_EXTS):
            if not cand.is_file():
                if "/" not in cleaned:
                    matches: List[str] = []
                    for cur_root, dirnames, filenames in os.walk(root_dir):
                        dirnames[:] = sorted(d for d in dirnames if d not in _BASENAME_SKIP_DIRS and not d.startswith("."))
                        if norm in filenames:
                            matches.append((Path(cur_root) / norm).relative_to(root_dir).as_posix())
                    if len(matches) == 1:
                        norm, cand = matches[0], root_dir / matches[0]
                    elif len(matches) > 1:
                        preview = ", ".join(matches[:8]) + (f", ... (+{len(matches) - 8} more)" if len(matches) > 8 else "")
                        raise ValueError(f"[TOOL-DEVEX-08] Ambiguous target basename '{raw_target}' matches {len(matches)} files: {preview}.")
                    else:
                        raise FileNotFoundError(f"[TOOL-DEVEX-08] Target path not found: '{raw_target}'.")
                else:
                    raise FileNotFoundError(f"[TOOL-DEVEX-08] Target path not found: '{raw_target}'.")
            info = ast_index.get(norm)
            syms = sorted(info["defs"]) if info else []
            tags = sorted(info["tags"]) if info else sorted(set(_TAG_RE.findall(cand.read_text(encoding="utf-8", errors="replace"))))
            return {"kind": "path", "raw": raw_target, "canonical": norm, "files": [norm], "symbols": syms, "tags": tags}

        matched_py = sorted(r for r, info in ast_index.items() if cleaned in info["defs"])
        if matched_py:
            return {"kind": "symbol", "raw": raw_target, "canonical": cleaned, "files": matched_py, "symbols": [cleaned], "tags": sorted({t for r in matched_py for t in ast_index[r]["tags"]})}

        stage_cands = [p for p in (f"config/ini/iso_{cleaned}.ini", f"config/ini/common_{cleaned}.ini", f"config/ini/{cleaned}.ini", f"core/logic_{cleaned}.py", f"executors/exec_{cleaned}.py") if (root_dir / p).is_file()]
        if stage_cands:
            return {"kind": "symbol", "raw": raw_target, "canonical": cleaned, "files": sorted(stage_cands), "symbols": [cleaned], "tags": sorted({t for r in stage_cands if r in ast_index for t in ast_index[r]["tags"]})}
        if "." in cleaned and "/" not in cleaned:
            sec, key = cleaned.rsplit(".", 1)
            ini_dir = root_dir / "config/ini"
            if sec and key and ini_dir.is_dir():
                key_lo = key.lower()
                matched_ini: Set[str] = set()
                matched_linenos: Dict[str, int] = {}
                matched_tags: Set[str] = set()
                for inf in sorted(ini_dir.glob("*.ini")):
                    rel_i, cur_sec = inf.relative_to(root_dir).as_posix(), ""
                    pending_tags: List[str] = []
                    for lno, raw in enumerate(inf.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                        stripped = raw.strip()
                        if not stripped or stripped.startswith((";", "#")):
                            pending_tags = (pending_tags + _TAG_RE.findall(stripped)) if stripped else []
                            continue
                        if raw[:1].isspace():
                            continue
                        if stripped.startswith("[") and stripped.endswith("]"):
                            cur_sec, pending_tags = stripped[1:-1].strip(), []
                            continue
                        sep_idx = min((i for i in (stripped.find("="), stripped.find(":")) if i > 0), default=-1)
                        if cur_sec == sec and sep_idx > 0 and stripped[:sep_idx].strip().lower() == key_lo:
                            matched_ini.add(rel_i)
                            matched_linenos.setdefault(rel_i, lno)
                            matched_tags.update(pending_tags)
                        pending_tags = []
                if matched_ini:
                    return {"kind": "ini_key", "raw": raw_target, "canonical": f"{sec}.{key}", "files": sorted(matched_ini), "symbols": [], "tags": sorted(matched_tags), "ini_section": sec, "ini_key": key, "ini_linenos": matched_linenos}
        raise ValueError(f"[TOOL-DEVEX-08] Unresolved impact target: '{raw_target}'.")

    @staticmethod
    def compute_python_impact(ast_index: Dict[str, Dict[str, Any]], target_info: Dict[str, Any]) -> Dict[str, List[str]]:
        t_files, t_syms = set(target_info["files"]), set(target_info["symbols"])
        t_mods = {ast_index[f]["module"] for f in t_files if f in ast_index}
        t_classes = {c for f in t_files if f in ast_index for c in ast_index[f]["classes"]}
        if target_info["kind"] == "tag":
            t_classes, t_mods = t_classes - _GENERIC_BASE_CLASSES, t_mods - _GENERIC_BASE_MODULES
        if target_info["kind"] == "symbol":
            t_classes, call_syms = t_classes | t_syms, t_syms
        else:
            call_syms = {s for s in t_syms if s not in _GENERIC_CALLS and not s.startswith("_")}
        t_tags = set(target_info["tags"]) if target_info["kind"] == "tag" else set()
        importers: List[str] = []
        hierarchy: List[str] = []
        callers: List[str] = []
        tag_refs: List[str] = []
        for rel, info in sorted(ast_index.items()):
            imps: Set[str] = info["imports"]
            if rel not in t_files:
                if bool(imps & t_mods) or any(imp.startswith(f"{m}.") for m in t_mods for imp in imps) or (target_info["kind"] == "symbol" and bool(imps & t_syms)):
                    importers.append(rel)
                if call_syms and (info["calls"] & call_syms):
                    callers.append(rel)
            for cls_name, bases in sorted(info["classes"].items()):
                if target_info["kind"] == "tag" and rel.startswith("tests/") and cls_name.startswith("Test"):
                    continue
                if bases and ((rel in t_files and cls_name in t_classes) or any(b in t_classes for b in bases)):
                    hierarchy.append(f"{cls_name}({', '.join(bases)}) [{rel}]")
            if t_tags and (info["tags"] & t_tags):
                tag_refs.append(rel)
        return {"importers": sorted(set(importers)), "hierarchy": sorted(set(hierarchy)), "callers": sorted(set(callers)), "tag_refs": sorted(set(tag_refs))}

    @staticmethod
    def extract_target_tokens(target_info: Dict[str, Any], ast_index: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        all_files = sorted(set(target_info["files"]))
        py_files = [f for f in all_files if f.endswith(".py")]
        stage_ids: Set[str] = set()
        stems: Set[str] = {Path(f).stem for f in all_files if Path(f).stem != "__init__"}
        for f in all_files:
            p = Path(f)
            if f.startswith("core/logic_") and f.endswith(".py"):
                stage_ids.add(p.stem[len("logic_"):])
            elif f.startswith("executors/exec_") and f.endswith(".py"):
                stage_ids.add(p.stem[len("exec_"):])
            elif f.startswith(("core/mixins/", "core/sql/")) and len(p.parts) >= 4:
                stage_ids.add(p.parts[2])
            elif f.startswith("config/ini/") and f.endswith(".ini") and not p.stem.startswith(("0", "global_")) and not p.stem.endswith("_dag"):
                stage_ids.add(p.stem.removeprefix("iso_").removeprefix("common_"))
            elif f.startswith("config/contracts/contract_") and f.endswith(".yaml"):
                stage_ids.add(p.stem[len("contract_"):])
            elif "/yaml/pipeline/" in f and f.endswith(".yaml") and p.stem not in ("meta_schema", "pre_flight"):
                stage_ids.add(p.stem)
        if target_info["kind"] == "symbol" and any(f.endswith(f"{target_info['canonical']}.ini") for f in all_files):
            stage_ids.add(str(target_info["canonical"]))
        symbols: Set[str] = set(target_info["symbols"]) | {c for pf in py_files if pf in ast_index for c in ast_index[pf]["classes"]}
        return {"kind": target_info["kind"], "canonical": target_info["canonical"], "all_files": all_files, "py_files": py_files, "stage_ids": sorted(stage_ids), "stems": sorted(stems), "symbols": sorted(symbols), "tags": sorted(set(target_info["tags"]))}
