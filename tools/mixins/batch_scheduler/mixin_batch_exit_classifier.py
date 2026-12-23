# tools/mixins/batch_scheduler/mixin_batch_exit_classifier.py
"""[TOOL-DEVEX-16] & [GLOBAL-ARC-31] Orthogonal premature-exit taxonomy classifier and Tier-1 deterministic self-healing mixin."""

import fcntl, json, math, os, re, time, yaml
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple
from config.settings import CONFIG
from tools.base_tool import now_brussels
from tools.export_codebase import sync_repo_tree
from tools.mixins.batch_scheduler.mixin_batch_auto_spawn import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, BatchAutoSpawnMixin
from tools.mixins.om_manager import OM_CANONICAL_SECTIONS
from tools.mixins.om_manager.mixin_om_linter import _ALLOWED_CLI_ANGLES, _ANGLE_PLACEHOLDER_RE
from tools.om_manager import OmManagerTool
from tools.sync_headers import sync_all_headers

EXIT_CATEGORIES: Tuple[str, ...] = ("fatal", "recoverable_deterministic", "recoverable_llm")
FATAL_SIGNAL_EXIT_CODES: FrozenSet[int] = frozenset({-15, 130, 137, 143})
SELF_HEAL_EVENTS_FILENAME, SELF_HEAL_ACTIVE_ENV = "self_heal_events.jsonl", "BATCH_SELF_HEAL_ACTIVE"
_PROTECTED_BLOCK_RE = re.compile(r"(<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>)")
_MANIFEST_START_LN_RE = re.compile(r"^[ \t]*" + re.escape(AUTO_PLAN_START_MARKER) + r"[ \t]*$", re.MULTILINE)
_VALIDATION_CMD_LINE_RE, _OM_DOC_MARKER_RE = re.compile(r"^\s*validation_cmd\s*:"), re.compile(r"(?:<!--\s*OM_TEMPLATE:|^\s*#\s*Mission\s+\d{3}\b)", re.MULTILINE)
_H2_LINE_RE, _HTML_COMMENT_STRIP_RE = re.compile(r"^##\s+(.+?)\s*$"), re.compile(r"<!--[\s\S]*?-->")
_QA_HEADER_WORD_RE, _NON_IDENT_RE = re.compile(r"\bheaders?\b"), re.compile(r"[^A-Za-z0-9_]+")
_QA_NON_MECH_RE = re.compile(r"\b(?:mypy|pytest|fractal|over|near|unused\s+import|untagged|forbidden)\b")
_TIMEOUT_TOKENS = ("timeouterror", "timeoutexpired", "timed out after", "max_timeout_sec", "idle_timeout_sec", "global phase timeout", "non-startup phase timeout", "of inactivity waiting for prompt")
_DEFAULT_OM_SECTION_LINES: Dict[str, str] = {"Contexte": "- Contexte normalisé par réparation déterministe Tier-1.", "Faits & Mesures": "- Mesures vérifiées à confirmer lors de l'exécution.", "Rapports Sources": "- N/A", "Objectif & Invariants": "- Préserver les invariants SSOT et les plafonds fractals.", "Pistes d'Exploration": "- Analyse ciblée sur le périmètre déclaré.", "Validation": "- `python tools/sync_headers.py && make tree && make budget && make check-q`"}

class BatchExitClassifierMixin:
    """[TOOL-DEVEX-16] & [GLOBAL-ARC-31] Classifies premature batch exits and applies atomic Tier-1 deterministic healing."""

    @staticmethod
    def resolve_self_heal_max_attempts(override: Optional[int] = None, config: Optional[Mapping[str, Any]] = None) -> int:
        raw: Any
        if override is not None: raw, source = override, "CLI/argument override"
        else:
            active_cfg: Mapping[str, Any] = CONFIG if config is None else config
            try: raw, source = active_cfg["batch.max_self_heal_attempts"], "INI 'batch.max_self_heal_attempts'"
            except KeyError as exc: raise KeyError("[GLOBAL-ARC-25] [TOOL-DEVEX-16] Missing required configuration key 'batch.max_self_heal_attempts'.") from exc
        if isinstance(raw, bool): raise ValueError(f"[TOOL-DEVEX-16] max_self_heal_attempts must be a non-negative integer ({source}), got bool {raw!r}.")
        if isinstance(raw, float):
            if not math.isfinite(raw) or not raw.is_integer(): raise ValueError(f"[TOOL-DEVEX-16] max_self_heal_attempts must be an exact integer ({source}), got float {raw!r}.")
            val = int(raw)
        elif isinstance(raw, int): val = raw
        elif isinstance(raw, str):
            try: val = int(raw.strip())
            except ValueError as exc: raise ValueError(f"[TOOL-DEVEX-16] max_self_heal_attempts must be a non-negative integer ({source}), got {raw!r}.") from exc
        else: raise ValueError(f"[TOOL-DEVEX-16] max_self_heal_attempts must be a non-negative integer ({source}), got {raw!r}.")
        if val < 0: raise ValueError(f"[TOOL-DEVEX-16] max_self_heal_attempts must be >= 0 ({source}), got {val}.")
        return val

    @staticmethod
    def classify_premature_exit(phase: str, mode: str, exit_code: int, stderr_text: str = "", error_report_text: str = "", git_dirty: bool = False, attempt: int = 0, max_attempts: int = 2) -> Dict[str, Any]:
        phase_norm, mode_norm, code = (phase or "").strip().lower(), (mode or "").strip().upper(), int(exit_code)
        low = f"{stderr_text or ''}\n{error_report_text or ''}".lower()
        category, tier, reason, recoverable = "recoverable_llm", 2, "phase_deliverable_or_exit_llm_heal", True
        if os.environ.get(SELF_HEAL_ACTIVE_ENV, "").strip() == "1": category, tier, reason, recoverable = "fatal", 0, "self_heal_recursion_guard", False
        elif mode_norm in ("READ_ONLY", "READ_ONLY_PLAN") and (git_dirty or "mutated workspace" in low): category, tier, reason, recoverable = "fatal", 0, "read_only_git_dirty", False
        elif "git working tree is not clean" in low: category, tier, reason, recoverable = "fatal", 0, "pre_lot_git_dirty", False
        elif code in FATAL_SIGNAL_EXIT_CODES: category, tier, reason, recoverable = "fatal", 0, f"fatal_signal_{code}", False
        elif phase_norm != "qa" and "pty_startup_stall" not in low and any(tok in low for tok in _TIMEOUT_TOKENS): category, tier, reason, recoverable = "fatal", 0, "phase_timeout", False
        elif "max_spawn_depth" in low: category, tier, reason, recoverable = "fatal", 0, "max_spawn_depth_exceeded", False
        elif attempt == 0 or attempt < max_attempts:
            has_qa_mech = phase_norm == "qa" and mode_norm == "WRITE_COMMIT" and ("[repo tree drift]" in low or "sync_headers" in low or "repo_tree.txt" in low or _QA_HEADER_WORD_RE.search(low) is not None) and _QA_NON_MECH_RE.search(low) is None
            if "unresolved angle placeholder" in low: category, tier, reason, recoverable = "recoverable_deterministic", 1, "unresolved_angle_placeholder", True
            elif "missing required section" in low or "empty section '##" in low: category, tier, reason, recoverable = "recoverable_deterministic", 1, "om_canonical_section_incomplete", True
            elif has_qa_mech: category, tier, reason, recoverable = "recoverable_deterministic", 1, "qa_mechanical_header_or_tree_drift", True
            elif max_attempts <= 0 or attempt >= max_attempts: category, tier, reason, recoverable = "fatal", 0, "self_heal_quota_exhausted", False
            elif phase_norm in ("spawn", "om_lint"): reason = "spawn_or_om_lint_llm_heal"
            elif phase_norm == "qa": reason = "qa_failure_llm_heal"
        else: category, tier, reason, recoverable = "fatal", 0, "self_heal_quota_exhausted", False
        return {"category": category, "tier": tier, "reason": reason, "recoverable": recoverable, "phase": phase_norm, "mode": mode_norm, "exit_code": code}

    @staticmethod
    def sanitize_manifest_or_om_text(text: str, is_shell_cmd: bool = False) -> Tuple[str, List[str]]:
        changes: List[str] = []; prefix, target, suffix = "", text, ""
        if not is_shell_cmd and AUTO_PLAN_START_MARKER in text and AUTO_PLAN_END_MARKER in text:
            s_i, e_i = -1, -1
            for m_st in reversed(list(_MANIFEST_START_LN_RE.finditer(text))):
                if (cand_e := text.find(AUTO_PLAN_END_MARKER, m_st.end())) != -1: s_i, e_i = m_st.start(), cand_e; break
            if s_i == -1: s_i = text.find(AUTO_PLAN_START_MARKER); e_i = text.find(AUTO_PLAN_END_MARKER, s_i + len(AUTO_PLAN_START_MARKER)) if s_i != -1 else -1
            if s_i != -1 and e_i != -1: e_end = e_i + len(AUTO_PLAN_END_MARKER); prefix, target, suffix = text[:s_i], text[s_i:e_end], text[e_end:]
        rebuilt: List[str] = []
        for idx, seg in enumerate(_PROTECTED_BLOCK_RE.split(target)):
            if idx % 2 == 1: rebuilt.append(seg); continue
            out_lines: List[str] = []
            for line in seg.splitlines(keepends=True):
                shell_ctx, chunks, pos = bool(is_shell_cmd or _VALIDATION_CMD_LINE_RE.match(line)), [], 0
                for match in _ANGLE_PLACEHOLDER_RE.finditer(line):
                    chunks.append(line[pos:match.start()]); inner, token = match.group(1), f"<{match.group(1)}>"
                    if token in _ALLOWED_CLI_ANGLES: chunks.append(token)
                    else:
                        repl = f"${{{_NON_IDENT_RE.sub('_', inner).strip('_').upper() or 'VAR'}}}" if shell_ctx else f"{{{inner}}}"
                        chunks.append(repl); changes.append(f"angle:{token}->{repl}")
                    pos = match.end()
                chunks.append(line[pos:]); out_lines.append("".join(chunks))
            rebuilt.append("".join(out_lines))
        sanitized = prefix + "".join(rebuilt) + suffix
        if not is_shell_cmd and AUTO_PLAN_START_MARKER not in sanitized and _OM_DOC_MARKER_RE.search(sanitized):
            had_nl, lines = sanitized.endswith("\n"), sanitized.splitlines()
            for sec in OM_CANONICAL_SECTIONS:
                headings = [(i, m.group(1).strip()) for i, ln in enumerate(lines) if (m := _H2_LINE_RE.match(ln.strip())) is not None]
                if (pos_idx := next((h_i for h_i, h_n in headings if h_n == sec), None)) is not None:
                    next_h = next((h_i for h_i, _ in headings if h_i > pos_idx), len(lines))
                    if not any(ln.strip() for ln in _HTML_COMMENT_STRIP_RE.sub("", "\n".join(lines[pos_idx + 1:next_h])).splitlines()): lines.insert(next_h, _DEFAULT_OM_SECTION_LINES[sec]); changes.append(f"fill_empty_section:{sec}")
            for c_idx, sec in enumerate(OM_CANONICAL_SECTIONS):
                headings = [(i, m.group(1).strip()) for i, ln in enumerate(lines) if (m := _H2_LINE_RE.match(ln.strip())) is not None]
                if any(h_n == sec for _, h_n in headings): continue
                later = set(OM_CANONICAL_SECTIONS[c_idx + 1:])
                ins_idx = next((h_i for h_i, h_n in headings if h_n in later), next((h_i for h_i, h_n in headings if h_n == "Runs Cibles"), len(lines)))
                lines[ins_idx:ins_idx] = ([""] if ins_idx > 0 and lines[ins_idx - 1].strip() else []) + [f"## {sec}", _DEFAULT_OM_SECTION_LINES[sec], ""]
                changes.append(f"insert_missing_section:{sec}")
            sanitized = "\n".join(lines) + ("\n" if had_nl or changes else "")
        return sanitized, changes

    def apply_tier1_deterministic_heal(self: Any, phase: str, mode: str, batch_dir: Path, seq: str, target_path: Optional[Path] = None, stderr_text: str = "", error_report_text: str = "", target_spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        t0, phase_norm, mode_norm = time.monotonic(), (phase or "").strip().lower(), (mode or "").strip().upper()
        bdir = batch_dir if batch_dir.is_absolute() else (self.root_dir / batch_dir)
        t_root, t_name = (Path(target_spec["root_dir"]) if target_spec is not None else self.root_dir), (str(target_spec["name"]).strip() if target_spec is not None else "geo-etl")
        if target_spec is None and (plan_p := bdir / "batch_plan.yaml").is_file():
            try: p_doc = yaml.safe_load(plan_p.read_text(encoding="utf-8", errors="replace"))
            except (OSError, yaml.YAMLError): p_doc = None
            if isinstance(p_doc, dict) and (p_tgt := str(p_doc.get("target") or "").strip()):
                t_name = p_tgt
                if p_tgt != "geo-etl" and hasattr(self, "resolve_target_spec"):
                    t_root = Path(self.resolve_target_spec(self.root_dir, target_ref=p_tgt)["root_dir"])
        cls_info = self.classify_premature_exit(phase=phase_norm, mode=mode_norm, exit_code=1, stderr_text=stderr_text, error_report_text=error_report_text)
        changes: List[str] = []; healed, action = False, "noop"
        if phase_norm in ("spawn", "om_lint"):
            tgt: Optional[Path] = (target_path if target_path.is_absolute() else (self.root_dir / target_path)) if target_path is not None else None
            if tgt is None and bdir.is_dir() and (matched := sorted(d for d in bdir.glob(f"{seq}__*") if d.is_dir())): tgt = matched[0] / "final_report.md"
            if tgt is not None and tgt.is_file():
                raw_text = tgt.read_text(encoding="utf-8", errors="replace")
                sanitized, changes = self.sanitize_manifest_or_om_text(raw_text, is_shell_cmd=False)
                if changes and sanitized != raw_text:
                    is_valid = False
                    if AUTO_PLAN_START_MARKER in sanitized:
                        try: is_valid = BatchAutoSpawnMixin.extract_auto_plan_manifest(sanitized, root_dir=self.root_dir, default_target=t_name) is not None
                        except (ValueError, RuntimeError): is_valid = False
                    else:
                        tgt_res, t_root_res = tgt.resolve(), t_root.resolve()
                        rel_p = tgt_res.relative_to(t_root_res).as_posix() if tgt_res.is_relative_to(t_root_res) else tgt.as_posix()
                        is_valid = OmManagerTool(root_dir=t_root, ssot_dir=getattr(self, "ssot_dir", None), orchestrator_root=self.root_dir).lint_mission_text(rel_p, sanitized, preflight=False) == []
                    if is_valid:
                        tmp_p = tgt.with_name(f".{tgt.name}.tmp.{os.getpid()}")
                        tmp_p.write_text(sanitized, encoding="utf-8"); os.replace(tmp_p, tgt); healed, action = True, "sanitize_and_rewrite_atomic"
                    else: action = "sanitize_rejected_post_validation"
        elif phase_norm == "qa" and mode_norm == "WRITE_COMMIT":
            sync_all_headers(t_root)
            if t_root.resolve() != self.root_dir.resolve(): sync_repo_tree(t_root, version="ssot")
            else: sync_repo_tree(t_root)
            changes, healed, action = ["sync_all_headers", "sync_repo_tree"], True, "sync_headers_and_repo_tree"
        verdict = "RECOVERED" if healed else "NOOP"
        print(f"🩹 [AUTO-HEAL TIER-1] phase={phase_norm} seq={seq} verdict={verdict} changes={len(changes)}")
        bdir.mkdir(parents=True, exist_ok=True); events_path = bdir / SELF_HEAL_EVENTS_FILENAME
        event: Dict[str, Any] = {"ts_brussels": now_brussels().strftime("%Y-%m-%d %H:%M:%S"), "seq": str(seq), "phase": phase_norm, "mode": mode_norm, "tier": 1, "category": cls_info["category"], "reason": cls_info["reason"], "action": action, "attempt": 1, "max_attempts": 1, "duration_s": round(max(0.0, time.monotonic() - t0), 4), "verdict": verdict, "changes": list(changes)}
        with open(events_path, "a", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try: fh.write(json.dumps(event, ensure_ascii=False) + "\n"); fh.flush(); os.fsync(fh.fileno())
            finally: fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return {"healed": healed, "tier": 1, "changes": changes, "event": event, "events_path": events_path.as_posix()}
