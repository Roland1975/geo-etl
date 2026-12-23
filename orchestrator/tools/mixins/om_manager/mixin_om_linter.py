# tools/mixins/om_manager/mixin_om_linter.py
"""[ORCH-BATCH-01] Orthogonal Fail-Fast OM mission header, section, placeholder, and source report linter mixin."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import pyarrow.parquet as pq

from tools.mixins.om_manager import (
    OM_CANONICAL_SECTIONS,
    OM_GENERIC_STRICT_MAX_ID,
    OM_STRICT_MIN_ID,
    OM_TEMPLATE_MARKER_RE,
)

_OM_FILE_ID_RE = re.compile(r"^(\d{3})_")
_L2_MODE_RE = re.compile(r"\[(READ_ONLY_PLAN|READ_ONLY|WRITE_COMMIT)\]")
_L3_MODE_RE = re.compile(r"^<!--\s*MODE:\s*(READ_ONLY_PLAN|READ_ONLY|WRITE_COMMIT)\b(?:\s*\|\s*MUTATIONS:\s*(FORBIDDEN|ALLOWED)\b)?.*-->$")
_L3_STRICT_RE = re.compile(r"^<!-- MODE: (READ_ONLY_PLAN|READ_ONLY|WRITE_COMMIT) \| MUTATIONS: (FORBIDDEN|ALLOWED) \| DELIVERABLE: final_report\.md -->$")
_H2_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TODO_PLACEHOLDER_RE = re.compile(r"\b(?:TODO|TBD|FIXME|XXX)\b")
_ELLIPSIS_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?\.\.\.\s*$", re.MULTILINE)
_ANGLE_PLACEHOLDER_RE = re.compile(r"<([A-Za-zÀ-ÿ][^<>\n]{0,80})>")
_ALLOWED_CLI_ANGLES = frozenset({"<new_run_id>", "<ref_run_id>", "<RUN_ID>", "<BATCH_ID>", "<STEP_DIR>", "<dag>", "<stage_id>"})
EXCLUDED_NANO_SENTINELS = ("uccle_churchill", "uccle_commune", "colfontaine_commune")
_NANO_SENTINEL_RE = re.compile(r"(?<![a-z0-9])(uccle_churchill|uccle_commune|colfontaine_commune)(?![a-z0-9])", re.IGNORECASE)
_NA_ONLY_RE = re.compile(r"^(?:[-*]\s*)?N/A(?:\s*\([^)\n]*\))?\.?$", re.IGNORECASE)
_REPORT_PATH_RE = re.compile(r"((?:data/batches|docs/missions|tmp)/[^\s`'\"\)\],;]+\.(?:md|txt|yaml|json|parquet))")
_PENDING_BATCH_REPORT_RE = re.compile(
    r"^data/batches/((?:b\d{1,5}-lot\d+(?:\.\d+)?__[^/]+|[^/]+_lot\d+(?:\.\d+)?))/(\d+__\d+_[a-z0-9_]+)/final_report\.md$"
)
_TPL_TO_MODE = {"om_read": "READ_ONLY", "om_plan": "READ_ONLY_PLAN", "om_write": "WRITE_COMMIT"}


class OmLinterMixin:
    """[ORCH-BATCH-01] Orthogonal mixin providing OM Fail-Fast linting, target resolution, and report formatting."""

    def lint_mission_text(
        self: Any,
        rel_path: str,
        text: str,
        preflight: bool = False,
        spawn_depth: int = 0,
    ) -> List[str]:
        issues: List[str] = []
        lines = text.splitlines()
        m_id = _OM_FILE_ID_RE.match(Path(rel_path).name)
        mission_id = int(m_id.group(1)) if m_id is not None else None
        tpl_m = OM_TEMPLATE_MARKER_RE.search(text)
        tpl_name = tpl_m.group(1) if tpl_m is not None else None

        l2_line = lines[1].strip() if len(lines) >= 2 else ""
        l2_m = _L2_MODE_RE.search(l2_line)
        l2_mode = l2_m.group(1) if l2_m is not None else None
        l3_mode: Optional[str] = None
        l3_mut: Optional[str] = None
        head_non_empty = [ln.strip() for ln in lines[:6] if ln.strip()]
        for hln in head_non_empty[:5]:
            l3_m = _L3_MODE_RE.match(hln)
            if l3_m is not None:
                l3_mode, l3_mut = l3_m.group(1), l3_m.group(2)
                break

        if l2_mode is not None and l3_mode is not None and l2_mode != l3_mode:
            issues.append(f"inconsistent mode between L2 [{l2_mode}] and L3 MODE: {l3_mode}")
        if l3_mode is not None and l3_mut is not None:
            exp_mut = "ALLOWED" if l3_mode == "WRITE_COMMIT" else "FORBIDDEN"
            if l3_mut != exp_mut:
                issues.append(f"inconsistent MUTATIONS '{l3_mut}' for MODE '{l3_mode}' (expected '{exp_mut}')")
        eff_mode = l3_mode or l2_mode
        if tpl_name is not None and eff_mode is not None and _TPL_TO_MODE[tpl_name] != eff_mode:
            issues.append(f"inconsistent OM_TEMPLATE '{tpl_name}' for mode '{eff_mode}' (expected '{_TPL_TO_MODE[tpl_name]}')")

        run_strict = (
            (not preflight)
            or (tpl_name is not None)
            or (
                int(spawn_depth) == 0
                and mission_id is not None
                and (mission_id <= OM_GENERIC_STRICT_MAX_ID or mission_id >= OM_STRICT_MIN_ID)
            )
        )
        if not run_strict:
            return issues

        expected_l1 = f"# {rel_path}"
        if not lines or lines[0].strip() != expected_l1:
            issues.append(f"invalid L1 fractal header (expected '{expected_l1}')")
        l2_strict_pat = (
            rf"^# Mission {mission_id:03d} \[(READ_ONLY|READ_ONLY_PLAN|WRITE_COMMIT)\] — .+$"
            if mission_id is not None
            else r"^# Mission \d{3} \[(READ_ONLY|READ_ONLY_PLAN|WRITE_COMMIT)\] — .+$"
        )
        if not re.match(l2_strict_pat, l2_line):
            issues.append("invalid L2 mission header (expected '# Mission <id> [<MODE>] — <Title>')")
        l3_line = lines[2].strip() if len(lines) >= 3 else ""
        if _L3_STRICT_RE.match(l3_line) is None:
            issues.append("invalid L3 mode header (expected '<!-- MODE: <MODE> | MUTATIONS: <FORBIDDEN|ALLOWED> | DELIVERABLE: final_report.md -->')")

        found_order: List[str] = []
        sec_lines: Dict[str, List[str]] = {}
        dup_secs: List[str] = []
        cur_sec: Optional[str] = None
        for ln in lines:
            hm = _H2_HEADING_RE.match(ln.strip())
            if hm is not None:
                sec = hm.group(1).strip()
                if sec in sec_lines:
                    dup_secs.append(sec)
                else:
                    sec_lines[sec] = []
                    found_order.append(sec)
                cur_sec = sec
            elif cur_sec is not None:
                sec_lines[cur_sec].append(ln)

        if dup_secs:
            issues.append(f"duplicate section(s): {sorted(set(dup_secs))}")
        missing_secs = [s for s in OM_CANONICAL_SECTIONS if s not in sec_lines]
        if missing_secs:
            issues.append(f"missing required section(s): {missing_secs}")
        seen_canonical = [s for s in found_order if s in OM_CANONICAL_SECTIONS]
        if not missing_secs and seen_canonical != list(OM_CANONICAL_SECTIONS):
            issues.append(f"canonical sections out of order (got {seen_canonical}, expected {list(OM_CANONICAL_SECTIONS)})")
        for sec in OM_CANONICAL_SECTIONS:
            if sec in sec_lines:
                cleaned = _HTML_COMMENT_RE.sub("", "\n".join(sec_lines[sec]))
                if not any(s_ln.strip() for s_ln in cleaned.splitlines()):
                    issues.append(f"empty section '## {sec}'")

        no_html = _HTML_COMMENT_RE.sub("", text)
        kw_hits = sorted(set(_TODO_PLACEHOLDER_RE.findall(no_html)))
        if kw_hits:
            issues.append(f"unresolved placeholder keyword(s): {kw_hits}")
        if _ELLIPSIS_LINE_RE.search(no_html):
            issues.append("unresolved ellipsis placeholder line ('...')")
        bad_angles = sorted({f"<{m.group(1)}>" for m in _ANGLE_PLACEHOLDER_RE.finditer(no_html) if f"<{m.group(1)}>" not in _ALLOWED_CLI_ANGLES})
        if bad_angles:
            issues.append(f"unresolved angle placeholder(s): {bad_angles[:5]}")

        if "Rapports Sources" in sec_lines:
            rs_clean = _HTML_COMMENT_RE.sub("", "\n".join(sec_lines["Rapports Sources"])).strip()
            if rs_clean and not _NA_ONLY_RE.match(rs_clean):
                orch_root = getattr(self, "orchestrator_root", self.root_dir)
                repo_root = getattr(self, "repo_root", None)
                if repo_root is not None and (repo_root / "data/batches").is_dir():
                    batches_base = repo_root
                elif (self.root_dir / "data/batches").is_dir():
                    batches_base = self.root_dir
                else:
                    batches_base = repo_root if repo_root is not None else orch_root
                q_path = batches_base / "data/batches/batch_queue.parquet"
                q_row_by_id: Dict[str, Dict[str, Any]] = {}
                if q_path.is_file() and q_path.stat().st_size > 0:
                    q_cols = [c for c in ("batch_id", "status", "mission_ids", "enqueued_paths", "materialized") if c in pq.read_schema(q_path).names]
                    q_row_by_id = {str(r["batch_id"]): r for r in pq.read_table(q_path, columns=q_cols).to_pylist() if r.get("batch_id")}
                non_batch_bases = tuple(dict.fromkeys(b for b in (self.root_dir, repo_root, orch_root) if b is not None))
                m_dirs = tuple(dict.fromkeys(b / "docs/missions" for b in (self.root_dir, batches_base, orch_root) if b is not None))
                for rp in sorted(set(_REPORT_PATH_RE.findall(rs_clean))):
                    if rp.startswith("data/batches/"):
                        b_cand, r_cand = batches_base / rp, self.root_dir / rp
                        target_rp = b_cand if b_cand.is_file() else (r_cand if r_cand.is_file() else (b_cand if b_cand.parent.is_dir() else (r_cand if r_cand.parent.is_dir() else b_cand)))
                    else:
                        target_rp = next((b / rp for b in non_batch_bases if (b / rp).is_file()), self.root_dir / rp)
                    m_pend = _PENDING_BATCH_REPORT_RE.match(rp)
                    q_row = q_row_by_id.get(m_pend.group(1)) if m_pend is not None else None
                    q_status = str(q_row.get("status") or "").strip().upper() if q_row is not None else None
                    is_pending_step = m_pend is not None and target_rp.parent.is_dir() and q_status in (None, "QUEUED", "RUNNING")
                    if not is_pending_step and m_pend is not None and q_row is not None and q_status in ("QUEUED", "RUNNING") and not bool(q_row.get("materialized", True)):
                        enq_p = [p.strip() for p in str(q_row.get("enqueued_paths") or "").split(",") if p.strip()]
                        stems = [Path(p).stem for p in enq_p] if enq_p else [p.stem for mid in str(q_row.get("mission_ids") or "").split(",") if mid.strip() for p in [f for md in m_dirs for f in sorted(md.glob(f"{mid.strip()}_*.md"))][:1]]
                        is_pending_step = m_pend.group(2) in {f"{idx:02d}__{st}" for idx, st in enumerate(stems, start=1)}
                    if not target_rp.is_file() and not is_pending_step:
                        suffix = f" (terminal batch status: {q_status})" if (m_pend is not None and q_status is not None and q_status not in ("QUEUED", "RUNNING") and (target_rp.parent.is_dir() or not bool((q_row or {}).get("materialized", True)))) else ""
                        issues.append(f"missing source report on disk: '{rp}'{suffix}")
        if "Validation" in sec_lines:
            val_clean = _HTML_COMMENT_RE.sub("", "\n".join(sec_lines["Validation"]))
            nano_hits = sorted({m.group(1).lower() for m in _NANO_SENTINEL_RE.finditer(val_clean)})
            if nano_hits:
                issues.append(f"excluded nano-sentinel(s) in '## Validation': {nano_hits} (use brussels_ring2_res6 / westhoek_rural_ring1_res6)")
        return issues

    def lint_mission_file(self: Any, mission_path: Path, preflight: bool = False, spawn_depth: int = 0) -> List[str]:
        orch_root = getattr(self, "orchestrator_root", self.root_dir)
        repo_root = getattr(self, "repo_root", None)
        search_bases = tuple(dict.fromkeys(b for b in (self.root_dir, repo_root, orch_root) if b is not None))
        cand = mission_path if mission_path.is_absolute() else next((c for c in (*(b / mission_path for b in search_bases), mission_path) if c.is_file()), mission_path)
        if not cand.is_file():
            raise FileNotFoundError(f"[ORCH-BATCH-01] Mission file not found: {mission_path}")
        c_res, r_res = cand.resolve(), self.root_dir.resolve()
        rel_path = c_res.relative_to(r_res).as_posix() if c_res.is_relative_to(r_res) else cand.as_posix()
        issues = self.lint_mission_text(rel_path, cand.read_text(encoding="utf-8"), preflight=preflight, spawn_depth=spawn_depth)
        if preflight and issues:
            raise ValueError(f"[ORCH-BATCH-01] Fail-Fast pre-flight lint failed for '{rel_path}': " + " | ".join(issues))
        return issues

    def resolve_lint_target(self: Any, mission_id: Optional[str] = None, file_path: Optional[str] = None, lot: Optional[str] = None) -> Path:
        if file_path is not None and (mission_id is not None or lot is not None):
            raise ValueError("[ORCH-BATCH-01] Conflicting lint selectors: --file cannot be combined with --id or --lot.")
        if file_path is not None:
            fp_tok = str(file_path).strip()
            if not fp_tok:
                raise ValueError("[ORCH-BATCH-01] Empty --file selector provided for om-lint.")
            raw_p = Path(fp_tok)
            orch_root = getattr(self, "orchestrator_root", self.root_dir)
            repo_root = getattr(self, "repo_root", None)
            search_bases = tuple(dict.fromkeys(b for b in (self.root_dir, repo_root, orch_root) if b is not None))
            cand = raw_p if raw_p.is_absolute() else next((c for c in (*(b / raw_p for b in search_bases), raw_p) if c.is_file()), raw_p)
            if not cand.is_file():
                raise FileNotFoundError(f"[ORCH-BATCH-01] Mission file not found: {file_path}")
            return cand
        if mission_id is not None and lot is not None and str(mission_id).strip() != str(lot).strip():
            raise ValueError(f"[ORCH-BATCH-01] Conflicting lint selectors: --id '{mission_id}' != --lot '{lot}'.")
        missions_dir = self.root_dir / "docs/missions"
        eff_id = mission_id if mission_id is not None else lot
        if eff_id is not None:
            tok = str(eff_id).strip()
            if not tok.isdigit() or not (1 <= int(tok) <= 999):
                raise ValueError(f"[ORCH-BATCH-01] Invalid mission id '{eff_id}'. Expected integer in 1..999.")
            src_id = f"{int(tok):03d}"
            matches = [p for p in sorted(missions_dir.glob(f"{src_id}_*.md")) if p.is_file()] if missions_dir.is_dir() else []
            if len(matches) != 1:
                raise ValueError(f"[ORCH-BATCH-01] Expected exactly 1 mission file for id '{src_id}' in {missions_dir.as_posix()}, found {len(matches)}.")
            return matches[0]
        cands: List[Tuple[int, str, Path]] = [
            (int(m.group(1)), mf.name, mf)
            for mf in (sorted(missions_dir.glob("[0-9][0-9][0-9]_*.md")) if missions_dir.is_dir() else [])
            if mf.is_file() and (m := _OM_FILE_ID_RE.match(mf.name)) is not None
        ]
        if not cands:
            raise FileNotFoundError(f"[ORCH-BATCH-01] No mission files found in {missions_dir.as_posix()}.")
        return max(cands, key=lambda item: (item[0], item[1]))[2]

    @staticmethod
    def format_lint_report(target_rel: str, issues: List[str]) -> str:
        if not issues:
            return f"✅ [OM-LINT OK] {target_rel} (0 issues)"
        lines = [f"❌ [OM-LINT FAIL] {target_rel} ({len(issues)} issue(s))"]
        lines.extend(f"  {idx}. {msg}" for idx, msg in enumerate(issues, start=1))
        return "\n".join(lines)
