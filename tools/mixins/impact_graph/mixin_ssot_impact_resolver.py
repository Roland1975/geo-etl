# tools/mixins/impact_graph/mixin_ssot_impact_resolver.py

import fnmatch
from pathlib import Path
import re
from typing import Any, Dict, List, Set, Tuple
import yaml

from core.utils.utils_logging_cli import resolve_ssot_dir

_CSV_REF_RE = re.compile(r"\b([a-zA-Z0-9_]+_cfg\.csv)\b")
_TEST_FILE_RE = re.compile(r"\b(test_[a-zA-Z0-9_]+\.py)\b")


class SsotImpactResolverMixin:
    """[TOOL-DEVEX-08] & [GLOBAL-ARC-31] Resolves SQL/Config/Contract/SSOT/Test impact and formats UTF-8 byte-bounded reports."""

    @staticmethod
    def resolve_sql_and_config_impact(root_dir: Path, tokens: Dict[str, Any]) -> Dict[str, List[str]]:
        stage_ids: Set[str] = set(tokens["stage_ids"])
        all_files: Set[str] = set(tokens["all_files"])
        py_files: Set[str] = set(tokens["py_files"])
        tag_filter: Set[str] = set(tokens["tags"]) if tokens["kind"] == "tag" else set()
        sql_files: Set[str] = {f for f in all_files if f.endswith(".sql")}
        stage_code: Set[str] = set()
        for sid in stage_ids:
            sql_dir = root_dir / "core/sql" / sid
            if sql_dir.is_dir():
                sql_files.update(p.relative_to(root_dir).as_posix() for p in sorted(sql_dir.glob("*.sql")))
            if any(f.startswith(f"core/sql/{sid}/") for f in all_files):
                logic_p = root_dir / f"core/logic_{sid}.py"
                if logic_p.is_file():
                    stage_code.add(logic_p.relative_to(root_dir).as_posix())
                mix_dir = root_dir / "core/mixins" / sid
                if mix_dir.is_dir():
                    stage_code.update(p.relative_to(root_dir).as_posix() for p in sorted(mix_dir.glob("*.py")) if p.name != "__init__.py")
        if tag_filter and (root_dir / "core/sql").is_dir():
            for sf in sorted((root_dir / "core/sql").rglob("*.sql")):
                txt = sf.read_text(encoding="utf-8", errors="replace")
                if any(f"[{t}]" in txt for t in tag_filter):
                    sql_files.add(sf.relative_to(root_dir).as_posix())

        contracts: Set[str] = {f for f in all_files if f.startswith("config/contracts/")}
        if (root_dir / "config/contracts").is_dir():
            for cf in sorted((root_dir / "config/contracts").rglob("*.yaml")):
                rel_c = cf.relative_to(root_dir).as_posix()
                txt = cf.read_text(encoding="utf-8", errors="replace")
                if any(sid in rel_c or f"exec_{sid}" in txt for sid in stage_ids) or any(f"[{t}]" in txt for t in tag_filter):
                    contracts.add(rel_c)

        ini_files: Set[str] = {f for f in all_files if f.startswith("config/ini/")}
        csv_refs: Set[str] = {Path(f).name for f in all_files if f.startswith("config/csv/")}
        if (root_dir / "config/ini").is_dir():
            for inf in sorted((root_dir / "config/ini").glob("*.ini")):
                rel_i = inf.relative_to(root_dir).as_posix()
                txt = inf.read_text(encoding="utf-8", errors="replace")
                if inf.stem.removeprefix("iso_").removeprefix("common_") in stage_ids or any(cn in txt for cn in csv_refs) or any(f"[{t}]" in txt for t in tag_filter):
                    ini_files.add(rel_i)
                    csv_refs.update(_CSV_REF_RE.findall(txt))

        csv_files: Set[str] = {f for f in all_files if f.startswith("config/csv/")}
        if (root_dir / "config/csv").is_dir():
            for cvf in sorted((root_dir / "config/csv").glob("*.csv")):
                rel_v = cvf.relative_to(root_dir).as_posix()
                if cvf.name in csv_refs or any(sid in cvf.stem for sid in stage_ids):
                    csv_files.add(rel_v)
                    continue
                txt = cvf.read_text(encoding="utf-8", errors="replace")
                if any(pf in txt for pf in py_files) or any(f"[{t}]" in txt for t in tag_filter):
                    csv_files.add(rel_v)
        return {"sql": sorted(sql_files), "contracts": sorted(contracts), "ini": sorted(ini_files), "csv": sorted(csv_files), "stage_code": sorted(stage_code)}

    @staticmethod
    def resolve_ssot_specs_and_pipeline(root_dir: Path, version: str, tokens: Dict[str, Any]) -> Dict[str, List[str]]:
        ver_dir = version if (version == "ssot" or version.startswith("v")) else (f"v{version}" if version and version[0].isdigit() else "")
        ssot_dir = (root_dir / "docs" / ver_dir) if (ver_dir and (root_dir / "docs" / ver_dir).is_dir()) else resolve_ssot_dir(root_dir)
        specs_dir, pipe_dir = ssot_dir / "yaml/specs", ssot_dir / "yaml/pipeline"
        all_files: Set[str] = set(tokens["all_files"])
        stage_ids: Set[str] = set(tokens["stage_ids"])
        tags: Set[str] = set(tokens["tags"])
        is_tag_kind = tokens["kind"] == "tag"
        primary_specs: List[str] = []
        secondary_specs: List[str] = []
        spec_test_bindings: Set[str] = set()
        if specs_dir.is_dir():
            for sf in sorted(specs_dir.rglob("*.yaml")):
                if sf.name == "00_document.yaml":
                    continue
                rel_s = sf.relative_to(root_dir).as_posix()
                data = yaml.safe_load(sf.read_text(encoding="utf-8", errors="replace")) or {}
                for sp in data.get("specifications", []):
                    if not isinstance(sp, dict):
                        continue
                    sp_id = str(sp.get("id", "")).strip()
                    impl_raw = str(sp.get("implementation", ""))
                    impl_pats = [tok.strip() for tok in re.split(r"[,&]", impl_raw) if tok.strip()]
                    tb_raw = str(sp.get("test_binding", ""))
                    tb_files = _TEST_FILE_RE.findall(tb_raw)
                    perims = {str(p).strip() for p in sp.get("perimeters", [])}
                    is_primary = sp_id in tags or str(tokens["canonical"]) == sp_id
                    matched = (
                        is_primary
                        or bool(perims & stage_ids)
                        or any(Path(f).name in tb_files for f in all_files)
                        or any(
                            f == pat or fnmatch.fnmatch(f, pat) or (pat.endswith("/") and f.startswith(pat))
                            for f in all_files for pat in impl_pats
                        )
                    )
                    if matched:
                        entry = f"{sp_id} ({rel_s})"
                        (primary_specs if is_primary else secondary_specs).append(entry)
                        if is_primary or not is_tag_kind:
                            spec_test_bindings.update(tb_files)
        pipelines: List[str] = []
        if pipe_dir.is_dir():
            for yf in sorted(pipe_dir.glob("*.yaml")):
                rel_y = yf.relative_to(root_dir).as_posix()
                if yf.stem in stage_ids or rel_y in all_files:
                    pipelines.append(rel_y)
        ordered_specs = sorted(set(primary_specs)) + sorted(set(secondary_specs) - set(primary_specs))
        return {"specs": ordered_specs, "pipelines": sorted(set(pipelines)), "spec_test_bindings": sorted(spec_test_bindings)}

    @staticmethod
    def resolve_tests_and_check_fast(
        root_dir: Path, tokens: Dict[str, Any], spec_test_bindings: List[str], py_callers: List[str]
    ) -> Tuple[List[str], str]:
        tests_dir = root_dir / "tests"
        by_name: Dict[str, str] = {}
        all_test_paths: List[Tuple[str, Path]] = []
        if tests_dir.is_dir():
            for tf in sorted(tests_dir.rglob("test_*.py")):
                rel_t = tf.relative_to(root_dir).as_posix()
                by_name[tf.name] = rel_t
                all_test_paths.append((rel_t, tf))
        direct_tests: Set[str] = {by_name[bn] for bn in spec_test_bindings if bn in by_name}
        caller_tests: Set[str] = {pc for pc in py_callers if pc.startswith("tests/") and Path(pc).name.startswith("test_")}
        matched: Set[str] = set(direct_tests) | caller_tests
        norm_tags = {t.replace("-", "_") for t in tokens["tags"]}
        stem_keys: Set[str] = set(tokens["stems"]) | set(tokens["stage_ids"])
        match_keys = stem_keys | norm_tags
        sym_only, is_tag_kind = tokens["kind"] == "symbol", tokens["kind"] == "tag"
        for rel_t, tf in all_test_paths:
            if any(nt and len(nt) >= 4 and nt in tf.stem for nt in norm_tags):
                direct_tests.add(rel_t)
                matched.add(rel_t)
            elif rel_t in matched:
                continue
            elif any(k and len(k) >= 4 and k in tf.stem for k in match_keys):
                matched.add(rel_t)
            elif sym_only and str(tokens["canonical"]) in tf.read_text(encoding="utf-8", errors="replace"):
                matched.add(rel_t)
        sorted_tests = sorted(
            matched,
            key=lambda t: (
                (0 if t in direct_tests else 1 if t in caller_tests else 2) if is_tag_kind
                else (0 if t in caller_tests and (not t.startswith("tests/global_arc/") or any(k and len(k) >= 4 and k in Path(t).stem for k in stem_keys))
                      else 1 if t in caller_tests else 2 if t in direct_tests and not t.startswith("tests/global_arc/") else 3 if t in direct_tests else 4),
                0 if any(k and len(k) >= 4 and k in Path(t).stem for k in stem_keys) else 1,
                t,
            ),
        )
        k_expr = (
            str(tokens["canonical"]).replace("-", "_") if is_tag_kind
            else (" or ".join(Path(t).stem.replace("test_", "", 1) for t in sorted_tests[:4]) if sorted_tests else Path(str(tokens["canonical"])).stem.replace("-", "_"))
        )
        return sorted_tests, f'make check-fast k="{k_expr}"'

    @staticmethod
    def format_bounded_impact_report(
        sections: List[Tuple[str, List[str]]], max_bytes: int = 4096
    ) -> Tuple[str, bool]:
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
            truncated = True
            best_idx = -1
            best_key: Tuple[int, int] = (0, 0)
            for idx, (hdr, items, _dropped) in enumerate(work):
                is_protected = (hdr in ("TARGET", "PROBE TARGET") and bool(items)) or (
                    hdr == "TESTS & CHECK-FAST CMD" and bool(items) and items[-1].startswith("cmd: ")
                )
                droppable = len(items) - (1 if is_protected else 0)
                if droppable > 0:
                    cand_key = (droppable, sum(len(it.encode("utf-8")) for it in items))
                    if cand_key > best_key:
                        best_key = cand_key
                        best_idx = idx
            if best_idx < 0:
                suffix = "\n... (+1 truncated)"
                budget = max(0, max_bytes - len(suffix.encode("utf-8")))
                clipped = text.encode("utf-8")[:budget].decode("utf-8", errors="ignore").rstrip()
                return f"{clipped}{suffix}", True
            hdr, items, dropped = work[best_idx]
            if hdr == "TESTS & CHECK-FAST CMD" and len(items) >= 2 and items[-1].startswith("cmd: "):
                items.pop(-2)
            else:
                items.pop()
            work[best_idx] = (hdr, items, dropped + 1)
