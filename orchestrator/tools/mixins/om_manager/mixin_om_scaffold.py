# tools/mixins/om_manager/mixin_om_scaffold.py
"""[ORCH-BATCH-01] Orthogonal OM scaffolding, ID allocation, from_lot report resolution, and section assembly mixin."""

import os, re, subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import pyarrow.parquet as pq

from tools.base_tool import now_brussels, parse_lot_from_name
from tools.mixins.om_manager import OM_CANONICAL_SECTIONS, OM_MODE_SPECS, OM_SLUG_RE

_OM_ID_PREFIX_RE = re.compile(r"^(\d{1,3})_")
_FROM_LOT_TOKEN_RE = re.compile(r"^(?:_?lot)?(\d+)(?:\.(\d+))?$", re.IGNORECASE)
_STEP_DIR_RE = re.compile(r"^\d+__\d+_[a-z0-9_]+$")
_H2_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_NA_ONLY_RE = re.compile(r"^(?:[-*]\s*)?N/A(?:\s*\([^)\n]*\))?\.?$", re.IGNORECASE)
_DATE_ANCHOR_RE = re.compile(r"^\s*[-*]\s*\*\*Date\*\*\s*:", re.MULTILINE)
_TITLE_ACRONYMS: Dict[str, str] = {
    "v2": "V2", "v3": "V3", "dag": "DAG", "multidag": "MultiDAG", "om": "OM", "cli": "CLI", "ssot": "SSOT", "sql": "SQL",
    "etl": "ETL", "h3": "H3", "wkb": "WKB", "qgis": "QGIS", "devex": "DevEx", "qa": "QA", "ast": "AST", "ini": "INI",
    "csv": "CSV", "yaml": "YAML", "iso": "ISO", "infra": "INFRA", "osm": "OSM", "gtfs": "GTFS", "toi": "TOI", "nms": "NMS",
    "ram": "RAM", "pty": "PTY", "udf": "UDF", "crs": "CRS", "svg": "SVG", "html": "HTML",
}


class OmScaffoldMixin:
    """[ORCH-BATCH-01] Orthogonal mixin providing OM ID allocation, from_lot lookup, body parsing, and assembly."""

    def allocate_next_om_id(self: Any) -> str:
        missions_dir = self.root_dir / "docs/missions"
        found = [49] + [
            int(m.group(1))
            for d in (missions_dir, missions_dir / "_archive")
            if d.is_dir()
            for f in d.glob("*.md")
            if f.is_file() and (m := _OM_ID_PREFIX_RE.match(f.name)) is not None
        ]
        if (next_id := max(found) + 1) > 999:
            raise ValueError(f"[ORCH-BATCH-01] Mission ID overflow: allocated id={next_id} exceeds maximum 999.")
        return f"{next_id:03d}"

    def resolve_from_lot_reports(self: Any, from_lot: Optional[str]) -> List[Dict[str, str]]:
        if from_lot is None or not str(from_lot).strip():
            return []
        parsed_tokens: List[Tuple[str, int, Optional[int]]] = []
        for raw_tok in str(from_lot).split(","):
            if not (tok := raw_tok.strip()):
                raise ValueError(f"[ORCH-BATCH-01] Empty lot token in from_lot='{from_lot}'.")
            m = _FROM_LOT_TOKEN_RE.match(tok)
            if m is None or int(m.group(1)) <= 0:
                raise ValueError(f"[ORCH-BATCH-01] Invalid from_lot token '{tok}'. Expected <N>, <N.M>, lot<N>[.<M>] or _lot<N>[.<M>].")
            parsed_tokens.append((tok, int(m.group(1)), int(m.group(2)) if m.group(2) is not None else None))

        orch_root = getattr(self, "orchestrator_root", self.root_dir)
        repo_root = getattr(self, "repo_root", None)
        if repo_root is not None and (repo_root / "data/batches").is_dir():
            batches_base = repo_root
        elif (self.root_dir / "data/batches").is_dir():
            batches_base = self.root_dir
        else:
            batches_base = repo_root if repo_root is not None else orch_root
        batches_dir = batches_base / "data/batches"
        q_path = batches_dir / "batch_queue.parquet"
        q_rows: List[Dict[str, Any]] = []
        if q_path.is_file() and q_path.stat().st_size > 0:
            q_cols = [c for c in ("batch_id", "lot", "lot_minor", "status", "mission_ids", "enqueued_paths", "materialized") if c in pq.read_schema(q_path).names]
            q_rows = [r for r in pq.read_table(q_path, columns=q_cols).to_pylist() if r.get("batch_id")]
        q_status_by_id: Dict[str, str] = {str(r["batch_id"]): str(r.get("status") or "").strip().upper() for r in q_rows}
        scan_roots = [r for r in (batches_dir, batches_dir / "_archive", batches_dir / "archived") if r.is_dir()]
        m_dirs = tuple(dict.fromkeys(b / "docs/missions" for b in (self.root_dir, batches_base, orch_root) if b is not None))
        indexed: List[Tuple[int, int, str, str, str]] = []
        for root in scan_roots:
            is_active = root == batches_dir
            for bdir in sorted(root.iterdir()):
                parsed = parse_lot_from_name(bdir.name) if bdir.is_dir() else None
                if parsed is None:
                    continue
                b_major, b_minor = parsed
                done_paths: Set[str] = set()
                for rep_file in sorted(bdir.glob("*/final_report.md")):
                    if rep_file.is_file():
                        rel_p = rep_file.relative_to(batches_base).as_posix()
                        done_paths.add(rel_p)
                        indexed.append((b_major, b_minor, bdir.name, rel_p, "DONE"))
                if is_active and q_status_by_id.get(bdir.name) in (None, "QUEUED", "RUNNING"):
                    for step_dir in sorted(bdir.iterdir()):
                        if step_dir.is_dir() and _STEP_DIR_RE.match(step_dir.name):
                            if (pred_rel := (step_dir / "final_report.md").relative_to(batches_base).as_posix()) not in done_paths:
                                indexed.append((b_major, b_minor, bdir.name, pred_rel, "PENDING"))
        for r in q_rows:
            bid, st = str(r["batch_id"]), str(r.get("status") or "").strip().upper()
            if st in ("QUEUED", "RUNNING") and not bool(r.get("materialized", True)) and not (batches_dir / bid).is_dir():
                parsed_q = parse_lot_from_name(bid)
                b_maj = int(r["lot"]) if r.get("lot") is not None else (parsed_q[0] if parsed_q else 0)
                b_min = int(r.get("lot_minor") or 0) if r.get("lot_minor") is not None else (parsed_q[1] if parsed_q else 0)
                if b_maj <= 0:
                    continue
                enq_p = [p.strip() for p in str(r.get("enqueued_paths") or "").split(",") if p.strip()]
                stems = [Path(p).stem for p in enq_p] if enq_p else [p.stem for mid in str(r.get("mission_ids") or "").split(",") if mid.strip() for p in [f for md in m_dirs for f in sorted(md.glob(f"{mid.strip()}_*.md"))][:1]]
                indexed.extend((b_maj, b_min, bid, f"data/batches/{bid}/{s_idx:02d}__{stem}/final_report.md", "PENDING") for s_idx, stem in enumerate(stems, start=1))

        matched_by_path: Dict[str, Tuple[int, int, str, str, str]] = {}
        for tok, req_major, req_minor in parsed_tokens:
            tok_hits = [it for it in indexed if it[0] == req_major and (req_minor is None or it[1] == req_minor)]
            if not tok_hits:
                raise FileNotFoundError(f"[ORCH-BATCH-01] No final_report.md or queued/running batch capsule found for from_lot='{tok}' in active or archived batches.")
            for hit in tok_hits:
                matched_by_path[hit[3]] = hit

        results: List[Dict[str, str]] = []
        for maj, mn, bid, rel_p, status in sorted(matched_by_path.values(), key=lambda x: (x[0], x[1], x[2], x[3])):
            lot_lbl = f"lot{maj}.{mn}"
            if status == "PENDING":
                print(f"⚠️ [PENDING_REPORT] {lot_lbl} ({bid}): predictive path '{rel_p}' (queued/running batch, final_report.md not yet generated).")
            results.append({"lot": lot_lbl, "batch_id": bid, "report_path": rel_p, "status": status})
        return results

    @staticmethod
    def parse_body_sections(raw_text: str) -> Dict[str, str]:
        sections: Dict[str, List[str]] = {}
        current: Optional[str] = None
        for line in raw_text.splitlines():
            m = _H2_HEADING_RE.match(line.strip())
            if m is not None:
                sec_name = m.group(1).strip()
                if sec_name not in OM_CANONICAL_SECTIONS:
                    raise ValueError(f"[ORCH-BATCH-01] Unknown mission section '## {sec_name}'. Allowed: {list(OM_CANONICAL_SECTIONS)}.")
                if sec_name in sections:
                    raise ValueError(f"[ORCH-BATCH-01] Duplicate mission section '## {sec_name}'.")
                sections[sec_name] = []
                current = sec_name
            elif current is not None:
                sections[current].append(line)
        missing = [s for s in OM_CANONICAL_SECTIONS if s not in sections]
        if missing:
            raise ValueError(f"[ORCH-BATCH-01] Missing canonical mission section(s): {missing}.")
        return {k: "\n".join(v).strip() for k, v in sections.items()}

    def assemble_mission_markdown(
        self: Any, mode_key: str, slug: str, body_path: Optional[Path] = None,
        from_lot: Optional[str] = None, title: Optional[str] = None, dryrun: bool = False,
    ) -> Dict[str, Any]:
        clean_mode = str(mode_key or "").strip().lower()
        if clean_mode not in OM_MODE_SPECS:
            raise ValueError(f"[ORCH-BATCH-01] Unsupported OM mode '{mode_key}'. Expected one of {sorted(OM_MODE_SPECS)}.")
        clean_slug = str(slug or "").strip()
        if not OM_SLUG_RE.match(clean_slug):
            raise ValueError(f"[ORCH-BATCH-01] Invalid mission slug '{slug}'. Expected pattern ^[a-z0-9_]+$.")
        om_id = self.allocate_next_om_id()
        rel_path = f"docs/missions/{om_id}_{clean_slug}.md"
        target_path = self.root_dir / rel_path
        if target_path.exists():
            raise FileExistsError(f"[ORCH-BATCH-01] Refusing to overwrite existing mission file: {rel_path}")
        reports = self.resolve_from_lot_reports(from_lot)
        spec = OM_MODE_SPECS[clean_mode]

        git_vals = ["unknown", "unknown"]
        for idx, flag in enumerate(("--abbrev-ref", "--short")):
            try:
                proc = subprocess.run(["git", "rev-parse", flag, "HEAD"], cwd=str(self.root_dir), capture_output=True, text=True, check=False)
                if proc.returncode == 0 and proc.stdout.strip():
                    git_vals[idx] = proc.stdout.strip()
            except OSError:
                pass
        git_branch, git_head = git_vals
        today_str = now_brussels().strftime("%Y-%m-%d")
        eff_title = title.strip() if (title and title.strip()) else " ".join(_TITLE_ACRONYMS.get(tok.lower(), tok.title()) for tok in clean_slug.split("_") if tok)
        header_lines = [
            f"# {rel_path}",
            f"# Mission {om_id} [{spec['mode']}] — {eff_title}",
            f"<!-- MODE: {spec['mode']} | MUTATIONS: {spec['mutations']} | DELIVERABLE: final_report.md -->",
            f"<!-- OM_TEMPLATE: {spec['template_name']} -->",
        ]

        orch_root = getattr(self, "orchestrator_root", self.root_dir)
        repo_root = getattr(self, "repo_root", None)
        is_skeleton = body_path is None
        if body_path is not None:
            search_bases = tuple(dict.fromkeys(b for b in (self.root_dir, repo_root, orch_root) if b is not None))
            resolved_body = body_path if body_path.is_absolute() else next((c for c in (*(b / body_path for b in search_bases), body_path) if c.is_file()), body_path)
            if not resolved_body.is_file():
                raise FileNotFoundError(f"[ORCH-BATCH-01] Mission body file not found: {body_path}")
            sections = self.parse_body_sections(resolved_body.read_text(encoding="utf-8"))
        else:
            tpl_name = spec["template_file"]
            if self.ssot_dir is not None:
                cands = (self.ssot_dir.parent / "prompts" / tpl_name,) if (self.ssot_dir.name == "ssot" and self.ssot_dir.parent.name == "docs") else (self.ssot_dir / "docs/prompts" / tpl_name, self.ssot_dir / "prompts" / tpl_name, self.ssot_dir / tpl_name)
                tpl_path = next((p for p in cands if p.is_file()), None)
                if tpl_path is None:
                    raise FileNotFoundError(f"[ORCH-BATCH-01] OM template not found in explicit ssot_dir '{self.ssot_dir}': {tpl_name}")
            else:
                tpl_cands = (self.root_dir / "docs/prompts" / tpl_name, orch_root / "docs/prompts" / tpl_name, Path(__file__).resolve().parents[3] / "docs/prompts" / tpl_name)
                tpl_path = next((p for p in tpl_cands if p.is_file()), tpl_cands[-1])
                if not tpl_path.is_file():
                    raise FileNotFoundError(f"[ORCH-BATCH-01] OM template not found: docs/prompts/{tpl_name}")
            sections = self.parse_body_sections(tpl_path.read_text(encoding="utf-8"))

        anchor_line = f"- **Date** : {today_str} | **Branche** : `{git_branch}` | **HEAD** : `{git_head}`"
        ctx_body = sections["Contexte"].strip()
        sections["Contexte"] = ctx_body if (ctx_body and _DATE_ANCHOR_RE.search(ctx_body)) else (f"{anchor_line}\n{ctx_body}" if ctx_body else anchor_line)

        rs_body = sections["Rapports Sources"].strip()
        if reports:
            rep_lines = [f"- `{r['report_path']}` ({r['lot']}, `{r['batch_id']}`)" + (" (en cours / en file)" if r["status"] == "PENDING" else "") for r in reports]
            kept = [ln for ln in rs_body.splitlines() if not _NA_ONLY_RE.match(ln.strip())]
            kept_txt = "\n".join(kept).strip()
            extra = [ln for ln, r in zip(rep_lines, reports) if r["report_path"] not in kept_txt]
            sections["Rapports Sources"] = "\n".join([p for p in (kept_txt, "\n".join(extra)) if p])
        elif not rs_body:
            sections["Rapports Sources"] = "- N/A"

        val_cmd = spec["default_validation"]
        val_body = sections["Validation"].strip()
        norm_v = re.sub(r"\bpython3\b", "python", val_body)
        req_parts = [p.strip() for p in re.sub(r"\bpython3\b", "python", val_cmd).split("&&") if p.strip()]
        if not all(part in norm_v for part in req_parts):
            sections["Validation"] = (f"{val_body}\n- `{val_cmd}`" if val_body else f"- `{val_cmd}`")

        blocks = ["\n".join(header_lines)] + [f"## {sec}\n{sections[sec].strip()}" for sec in OM_CANONICAL_SECTIONS]
        rendered = "\n\n".join(blocks) + "\n"
        issues = self.lint_mission_text(rel_path, rendered, preflight=False)
        if not is_skeleton and issues:
            raise ValueError(f"[ORCH-BATCH-01] Strict OM lint failed for '{rel_path}': " + " | ".join(issues))
        if is_skeleton:
            structural = [msg for msg in issues if "placeholder" not in msg.lower()]
            if structural:
                raise ValueError(f"[ORCH-BATCH-01] Skeleton OM template validation failed for '{rel_path}': " + " | ".join(structural))

        if dryrun:
            return {"id": om_id, "rel_path": rel_path, "written": False, "dryrun": True, "skeleton": is_skeleton, "content": rendered, "issues": issues, "reports": reports}
        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.parent / f".{target_path.name}.tmp.{os.getpid()}"
        tmp_path.write_text(rendered, encoding="utf-8")
        os.replace(tmp_path, target_path)
        return {"id": om_id, "rel_path": rel_path, "written": True, "dryrun": False, "skeleton": is_skeleton, "content": rendered, "issues": issues, "reports": reports}
