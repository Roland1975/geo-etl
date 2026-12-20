# tools/mixins/impact_graph/mixin_ssot_impact_resolver.py

import fnmatch
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import yaml

from tools.base_tool import resolve_ssot_dir

_CSV_REF_RE = re.compile(r"\b([a-zA-Z0-9_]+_cfg\.csv)\b")
_TEST_FILE_RE = re.compile(r"\b(test_[a-zA-Z0-9_]+\.py)\b")


class SsotImpactResolverMixin:
    """[TOOL-DEVEX-08] & [GLOBAL-ARC-31] Resolves SQL/Config/Contract/SSOT/Test impact and formats UTF-8 byte-bounded reports."""

    @staticmethod
    def resolve_sql_and_config_impact(root_dir: Path, tokens: Dict[str, Any], corpus: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
        stage_ids, all_files, py_files = set(tokens["stage_ids"]), set(tokens["all_files"]), set(tokens["py_files"])
        tag_filter: Set[str] = set(tokens["tags"]) if tokens["kind"] == "tag" else set()
        sql_files: Set[str] = {f for f in all_files if f.endswith(".sql")}
        stage_code: Set[str] = set()
        sql_map: Optional[Dict[str, str]] = corpus["sql"] if corpus is not None else None
        for sid in stage_ids:
            if sql_map is not None:
                sql_files.update(rel for rel in sql_map if rel.startswith(f"core/sql/{sid}/"))
            elif (sql_dir := root_dir / "core/sql" / sid).is_dir():
                sql_files.update(p.relative_to(root_dir).as_posix() for p in sorted(sql_dir.glob("*.sql")))
            if any(f.startswith(f"core/sql/{sid}/") for f in all_files):
                if (logic_p := root_dir / f"core/logic_{sid}.py").is_file():
                    stage_code.add(logic_p.relative_to(root_dir).as_posix())
                if (mix_dir := root_dir / "core/mixins" / sid).is_dir():
                    stage_code.update(p.relative_to(root_dir).as_posix() for p in sorted(mix_dir.glob("*.py")) if p.name != "__init__.py")
        if tag_filter:
            if sql_map is not None:
                sql_files.update(rel for rel, txt in sql_map.items() if any(f"[{t}]" in txt for t in tag_filter))
            elif (root_dir / "core/sql").is_dir():
                sql_files.update(sf.relative_to(root_dir).as_posix() for sf in sorted((root_dir / "core/sql").rglob("*.sql")) if any(f"[{t}]" in sf.read_text(encoding="utf-8", errors="replace") for t in tag_filter))

        contracts: Set[str] = {f for f in all_files if f.startswith("config/contracts/")}
        c_items = list(corpus["contracts"].items()) if corpus is not None else [(cf.relative_to(root_dir).as_posix(), cf.read_text(encoding="utf-8", errors="replace")) for cf in (sorted((root_dir / "config/contracts").rglob("*.yaml")) if (root_dir / "config/contracts").is_dir() else [])]
        for rel_c, txt in c_items:
            if any(sid in rel_c or f"exec_{sid}" in txt for sid in stage_ids) or any(f"[{t}]" in txt for t in tag_filter):
                contracts.add(rel_c)

        ini_files: Set[str] = {f for f in all_files if f.startswith("config/ini/")}
        csv_refs: Set[str] = {Path(f).name for f in all_files if f.startswith("config/csv/")}
        ini_items = list(corpus["ini"].items()) if corpus is not None else [(inf.relative_to(root_dir).as_posix(), inf.read_text(encoding="utf-8", errors="replace")) for inf in (sorted((root_dir / "config/ini").glob("*.ini")) if (root_dir / "config/ini").is_dir() else [])]
        for rel_i, txt in ini_items:
            if Path(rel_i).stem.removeprefix("iso_").removeprefix("common_") in stage_ids or any(cn in txt for cn in csv_refs) or any(f"[{t}]" in txt for t in tag_filter):
                ini_files.add(rel_i)
                csv_refs.update(_CSV_REF_RE.findall(txt))

        csv_files: Set[str] = {f for f in all_files if f.startswith("config/csv/")}
        if corpus is not None:
            for rel_v, txt in corpus["csv"].items():
                p_v = Path(rel_v)
                if p_v.name in csv_refs or any(sid in p_v.stem for sid in stage_ids) or any(pf in txt for pf in py_files) or any(f"[{t}]" in txt for t in tag_filter):
                    csv_files.add(rel_v)
        elif (root_dir / "config/csv").is_dir():
            for cvf in sorted((root_dir / "config/csv").glob("*.csv")):
                rel_v = cvf.relative_to(root_dir).as_posix()
                if cvf.name in csv_refs or any(sid in cvf.stem for sid in stage_ids) or any(pf in (txt := cvf.read_text(encoding="utf-8", errors="replace")) for pf in py_files) or any(f"[{t}]" in txt for t in tag_filter):
                    csv_files.add(rel_v)
        return {"sql": sorted(sql_files), "contracts": sorted(contracts), "ini": sorted(ini_files), "csv": sorted(csv_files), "stage_code": sorted(stage_code)}

    @staticmethod
    def resolve_ssot_specs_and_pipeline(
        root_dir: Path,
        version: str,
        tokens: Dict[str, Any],
        corpus: Optional[Dict[str, Any]] = None,
        ssot_dir: Optional[Path] = None,
    ) -> Dict[str, List[str]]:
        all_files, stage_ids, tags, is_tag_kind = set(tokens["all_files"]), set(tokens["stage_ids"]), set(tokens["tags"]), tokens["kind"] == "tag"
        primary_specs: List[str] = []
        secondary_specs: List[str] = []
        spec_test_bindings: Set[str] = set()
        if corpus is not None:
            specs_entries: List[Tuple[str, str, List[str], List[str], Set[str]]] = corpus["specs"]
            pipelines = [rel_y for rel_y in corpus["pipelines"] if Path(rel_y).stem in stage_ids or rel_y in all_files]
        else:
            if ssot_dir is not None:
                eff_ssot = resolve_ssot_dir(root_dir, ssot_dir=ssot_dir)
            else:
                ver_dir = version if (version == "ssot" or version.startswith("v")) else (f"v{version}" if version and version[0].isdigit() else "")
                eff_ssot = (root_dir / "docs" / ver_dir) if (ver_dir and (root_dir / "docs" / ver_dir).is_dir()) else resolve_ssot_dir(root_dir)
            specs_dir, pipe_dir = eff_ssot / "yaml/specs", eff_ssot / "yaml/pipeline"
            root_res = root_dir.resolve()
            specs_entries = []
            if specs_dir.is_dir():
                for sf in sorted(specs_dir.rglob("*.yaml")):
                    if sf.name == "00_document.yaml":
                        continue
                    rel_s = sf.relative_to(root_dir).as_posix() if sf.is_relative_to(root_dir) else (sf.resolve().relative_to(root_res).as_posix() if sf.resolve().is_relative_to(root_res) else sf.as_posix())
                    data = yaml.safe_load(sf.read_text(encoding="utf-8", errors="replace")) or {}
                    for sp in data.get("specifications", []):
                        if isinstance(sp, dict):
                            specs_entries.append((str(sp.get("id", "")).strip(), rel_s, [tok.strip() for tok in re.split(r"[,&]", str(sp.get("implementation", ""))) if tok.strip()], _TEST_FILE_RE.findall(str(sp.get("test_binding", ""))), {str(p).strip() for p in sp.get("perimeters", [])}))
            pipelines = [
                rel_y
                for yf in (sorted(pipe_dir.glob("*.yaml")) if pipe_dir.is_dir() else [])
                for rel_y in (yf.relative_to(root_dir).as_posix() if yf.is_relative_to(root_dir) else (yf.resolve().relative_to(root_res).as_posix() if yf.resolve().is_relative_to(root_res) else yf.as_posix()),)
                if yf.stem in stage_ids or rel_y in all_files
            ]
        for sp_id, rel_s, impl_pats, tb_files, perims in specs_entries:
            is_primary = sp_id in tags or str(tokens["canonical"]) == sp_id
            if is_primary or bool(perims & stage_ids) or any(Path(f).name in tb_files for f in all_files) or any(f == pat or fnmatch.fnmatch(f, pat) or (pat.endswith("/") and f.startswith(pat)) for f in all_files for pat in impl_pats):
                (primary_specs if is_primary else secondary_specs).append(f"{sp_id} ({rel_s})")
                if is_primary or not is_tag_kind:
                    spec_test_bindings.update(tb_files)
        ordered_specs = sorted(set(primary_specs)) + sorted(set(secondary_specs) - set(primary_specs))
        return {"specs": ordered_specs, "pipelines": sorted(set(pipelines)), "spec_test_bindings": sorted(spec_test_bindings)}

    @staticmethod
    def resolve_tests_and_check_fast(root_dir: Path, tokens: Dict[str, Any], spec_test_bindings: List[str], py_callers: List[str], corpus: Optional[Dict[str, Any]] = None) -> Tuple[List[str], str]:
        if corpus is not None:
            all_test_rows: List[Tuple[str, str, str]] = corpus["tests"]
            py_texts: Optional[Dict[str, str]] = corpus["py_texts"]
        else:
            tests_dir = root_dir / "tests"
            all_test_rows = [(tf.relative_to(root_dir).as_posix(), tf.name, tf.stem) for tf in (sorted(tests_dir.rglob("test_*.py")) if tests_dir.is_dir() else [])]
            py_texts = None
        by_name: Dict[str, str] = {t_name: rel_t for rel_t, t_name, _ in all_test_rows}
        direct_tests: Set[str] = {by_name[bn] for bn in spec_test_bindings if bn in by_name}
        caller_tests: Set[str] = {pc for pc in py_callers if pc.startswith("tests/") and Path(pc).name.startswith("test_")}
        matched: Set[str] = set(direct_tests) | caller_tests
        norm_tags = {t.replace("-", "_") for t in tokens["tags"]}
        stem_keys = set(tokens["stems"]) | set(tokens["stage_ids"]) | {Path(f).parent.name for f in tokens["all_files"] if f.startswith("tools/mixins/") and len(Path(f).parts) >= 4}
        match_keys, sym_only, is_tag_kind = stem_keys | norm_tags, tokens["kind"] == "symbol", tokens["kind"] == "tag"
        for rel_t, _t_name, t_stem in all_test_rows:
            if any(nt and len(nt) >= 4 and nt in t_stem for nt in norm_tags):
                direct_tests.add(rel_t)
                matched.add(rel_t)
            elif rel_t in matched:
                continue
            elif any(k and len(k) >= 4 and k in t_stem for k in match_keys) or (sym_only and str(tokens["canonical"]) in (py_texts[rel_t] if (py_texts is not None and rel_t in py_texts) else (root_dir / rel_t).read_text(encoding="utf-8", errors="replace"))):
                matched.add(rel_t)
        sorted_tests = sorted(
            matched,
            key=lambda t: (
                (0 if t in direct_tests else 1 if t in caller_tests else 2) if is_tag_kind
                else (0 if t in caller_tests and (not t.startswith("tests/global_arc/") or any(k and len(k) >= 4 and k in Path(t).stem for k in stem_keys))
                      else 1 if t in caller_tests else 2 if t in direct_tests and not t.startswith("tests/global_arc/") else 3 if t in direct_tests else 4),
                0 if any(k and len(k) >= 4 and k in Path(t).stem for k in stem_keys) else 1, t,
            ),
        )
        k_expr = str(tokens["canonical"]).replace("-", "_") if is_tag_kind else (" or ".join(Path(t).stem.replace("test_", "", 1) for t in sorted_tests[:4]) if sorted_tests else Path(str(tokens["canonical"])).stem.replace("-", "_"))
        return sorted_tests, f'make check-fast k="{k_expr}"'

    @staticmethod
    def format_bounded_impact_report(sections: List[Tuple[str, List[str]]], max_bytes: int = 4096) -> Tuple[str, bool]:
        work: List[Tuple[str, List[str], int]] = [(hdr, list(items), 0) for hdr, items in sections]
        truncated = False
        while True:
            lines: List[str] = []
            for hdr, items, dropped in work:
                lines.append(f"[{hdr}]")
                if not items and dropped == 0:
                    lines.append("  (none)")
                else:
                    lines.extend(f"  - {it}" for it in items)
                    if dropped > 0:
                        lines.append(f"  ... (+{dropped} truncated)")
            text = "\n".join(lines)
            if len(text.encode("utf-8")) <= max_bytes:
                return text, truncated
            truncated, best_idx, best_key = True, -1, (0, 0)
            for idx, (hdr, items, _dropped) in enumerate(work):
                is_prot = (hdr in ("TARGET", "PROBE TARGET") and bool(items)) or (hdr == "TESTS & CHECK-FAST CMD" and bool(items) and items[-1].startswith("cmd: "))
                droppable = len(items) - (1 if is_prot else 0)
                if droppable > 0 and (cand_key := (droppable, sum(len(it.encode("utf-8")) for it in items))) > best_key:
                    best_key, best_idx = cand_key, idx
            if best_idx < 0:
                suffix = "\n... (+1 truncated)"
                clipped = text.encode("utf-8")[:max(0, max_bytes - len(suffix.encode("utf-8")))].decode("utf-8", errors="ignore").rstrip()
                return f"{clipped}{suffix}", True
            hdr, items, dropped = work[best_idx]
            items.pop(-2 if (hdr == "TESTS & CHECK-FAST CMD" and len(items) >= 2 and items[-1].startswith("cmd: ")) else -1)
            work[best_idx] = (hdr, items, dropped + 1)
