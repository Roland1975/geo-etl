# tools/mixins/batch_scheduler/mixin_agy_prompt_contract.py
"""[ORCH-AGY-01] AGY prompt builder, isolated brief preparer, and deliverable readiness mixin."""

from pathlib import Path
import os, re
from typing import Any, Dict, Optional
import yaml

from tools.base_tool import resolve_current_build_id, resolve_orchestrator_root
from tools.mixins.batch_scheduler.mixin_agy_pty_filter import _CLOSURE_FRAG_RE
from tools.mixins.batch_scheduler.mixin_batch_resume_recovery import RESUME_CONTEXT_FILENAME

DEFAULT_AGY_INV_MODEL = "gemini-4-neon-high"
DEFAULT_AGY_RUN_MODEL = "gemini-4-neon-medium"
DEFAULT_AGY_MODEL = DEFAULT_AGY_INV_MODEL
DEFAULT_AGY_EFFORT = "high"
VALID_EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
_CUSTOM_BRIEF_RE = re.compile(r"(^[^\n]*DÉBUT ZONE CUSTOM : MISSION BRIEF[^\n]*\n)([\s\S]*?)(^[^\n]*FIN ZONE CUSTOM : MISSION BRIEF[^\n]*)", re.MULTILINE)
_IMMUTABLE_TEMPLATE_RE = re.compile(r"(^|/)docs/(?:ssot|v[^/]+)/prompt_initio\.txt$")
_AUTO_CONT_BLOCK_RE = re.compile(r"^--- \[AUTO-CONTINUATION #\d+/\d+\] ---\n[^\n]*(?:\n|$)", re.MULTILINE)
_NEUTRAL_PROMPT_SKELETON = "# prompt_initio.txt\n>>> [ DÉBUT ZONE CUSTOM : MISSION BRIEF ]\n\n<<< [ FIN ZONE CUSTOM : MISSION BRIEF ]\n"
_MODE_WRITE_RE = re.compile(r"^[ \t]*<!--[ \t]*MODE:[ \t]*WRITE_COMMIT\b", re.MULTILINE)
_MODE_RO_PLAN_RE = re.compile(r"^[ \t]*<!--[ \t]*MODE:[ \t]*READ_ONLY_PLAN\b", re.MULTILINE)
_MODE_RO_PURE_RE = re.compile(r"^[ \t]*<!--[ \t]*MODE:[ \t]*READ_ONLY\b", re.MULTILINE)
_MODE_RO_ANY_RE = re.compile(r"^[ \t]*<!--[ \t]*MODE:[ \t]*READ_ONLY(?:_PLAN)?\b", re.MULTILINE)
_AUTO_PLAN_START_MARKER = "<!-- >>> [AUTO_PLAN_MANIFEST_START] -->"
_AUTO_PLAN_END_MARKER = "<!-- <<< [AUTO_PLAN_MANIFEST_END] -->"
_OUTER_FENCE_RE = re.compile(r"^([`~]{3,})(.*)$")
_MODE_PROMPT_SUFFIX = {"READ_ONLY": "read", "READ_ONLY_PLAN": "plan", "WRITE_COMMIT": "write"}


class AgyPromptContractMixin:
    """[ORCH-AGY-01] AGY prompt builder, isolated brief preparer, and deliverable readiness mixin."""

    @staticmethod
    def prepare_isolated_prompt_initio(template_path: Path, target_path: Path) -> Path:
        resolved_target, resolved_tpl = target_path.resolve(), template_path.resolve()
        if resolved_target == resolved_tpl or _IMMUTABLE_TEMPLATE_RE.search(resolved_target.as_posix()) or "/tmp/agy_logs/" in resolved_target.as_posix():
            raise ValueError(
                f"[ORCH-AGY-01] Refusing to write to immutable template or legacy tmp/agy_logs path '{target_path.as_posix()}'; "
                "use an isolated batch capsule path."
            )
        if template_path.is_file():
            raw = template_path.read_text(encoding="utf-8")
            sanitized = _CUSTOM_BRIEF_RE.sub(r"\1\n\3", raw)
        else:
            sanitized = _NEUTRAL_PROMPT_SKELETON
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(sanitized, encoding="utf-8")
        return target_path

    @staticmethod
    def has_custom_mission_brief(prompt_initio_path: Path) -> bool:
        if not prompt_initio_path.is_file():
            return False
        p_txt = prompt_initio_path.read_text(encoding="utf-8")
        if (m := _CUSTOM_BRIEF_RE.search(p_txt)) is not None:
            return bool(m.group(2).strip("=\n\r\t "))
        return bool(p_txt.strip())

    @staticmethod
    def build_consolidated_prompt(
        mode: str,
        version: str,
        om_slug: str,
        log_rel_path: str,
        draft_file: Optional[Path] = None,
        prompts_dir: Path = Path("docs/prompts"),
        prompt_file_rel: Optional[str] = None,
        report_file_rel: Optional[str] = None,
        build_id: Optional[str] = None,
        root_dir: Optional[Path] = None,
        contract_path: Optional[Path] = None,
    ) -> str:
        if mode not in ("inv", "run"):
            raise ValueError(f"[ORCH-AGY-01] Unsupported mode '{mode}'. Expected 'inv' or 'run'.")
        if not prompt_file_rel or not prompt_file_rel.strip():
            raise ValueError("[ORCH-AGY-01] prompt_file_rel is required; standalone tmp/agy_logs/ fallback is removed.")
        eff_prompt_rel = prompt_file_rel.strip()
        norm_prompt = eff_prompt_rel.replace("\\", "/")
        if _IMMUTABLE_TEMPLATE_RE.search(norm_prompt) or norm_prompt.lstrip("./").startswith("tmp/"):
            raise ValueError(
                f"[ORCH-AGY-01] Refusing to bind immutable template or tmp/ path '{eff_prompt_rel}' as {mode} prompt_file; "
                "use an isolated batch capsule path."
            )
        eff_report_rel = (
            report_file_rel.strip()
            if (report_file_rel and report_file_rel.strip())
            else (Path(eff_prompt_rel).parent / "final_report.md").as_posix()
        )
        if eff_report_rel.replace("\\", "/").lstrip("./").startswith("tmp/"):
            raise ValueError(
                f"[ORCH-AGY-01] Refusing to bind tmp/ report path '{eff_report_rel}'; use an isolated batch capsule path."
            )
        draft_content = ""
        if mode == "inv":
            if draft_file is None:
                raise ValueError("[ORCH-AGY-01] --draft-file is required in 'inv' mode.")
            if not draft_file.is_file():
                raise FileNotFoundError(f"[ORCH-AGY-01] Draft file not found: {draft_file.as_posix()}")
            draft_content = draft_file.read_text(encoding="utf-8").strip()
            if not draft_content:
                raise ValueError(f"[ORCH-AGY-01] Draft file is empty: {draft_file.as_posix()}")
        base_root = Path(root_dir) if root_dir is not None else (prompts_dir.parent.parent if (prompts_dir.name == "prompts" and prompts_dir.parent.name == "docs") else Path("."))
        p_cand = Path(eff_prompt_rel) if Path(eff_prompt_rel).is_absolute() else (base_root / eff_prompt_rel)
        if mode == "inv":
            d_txt, p_txt = draft_content, ""
        else:
            d_src = draft_file if (draft_file is not None and draft_file.is_file()) else (p_cand.parent / "draft.md")
            d_txt = d_src.read_text(encoding="utf-8", errors="replace") if d_src.is_file() else ""
            p_txt = p_cand.read_text(encoding="utf-8", errors="replace") if p_cand.is_file() else ""
        mode_rules = ((_MODE_WRITE_RE, "WRITE_COMMIT"), (_MODE_RO_PLAN_RE, "READ_ONLY_PLAN"), (_MODE_RO_PURE_RE, "READ_ONLY"))
        mission_mode = next((m_name for txt in (d_txt, p_txt) for rx, m_name in mode_rules if rx.search(txt)), "WRITE_COMMIT")
        spec_tpl = prompts_dir / f"{mode}_{_MODE_PROMPT_SUFFIX[mission_mode]}.txt"
        tpl_path = spec_tpl if spec_tpl.is_file() else (prompts_dir / f"{mode}.txt")
        if not tpl_path.is_file():
            raise FileNotFoundError(f"[ORCH-AGY-01] Prompt template not found: {tpl_path.as_posix()}")
        auto_plan_block = ""
        if mission_mode == "READ_ONLY_PLAN":
            c_rel = "config/agent_harness_contract.yaml"
            c_cands = [Path(contract_path) if Path(contract_path).is_absolute() else (base_root / contract_path)] if contract_path is not None else [base_root / c_rel, resolve_orchestrator_root() / c_rel]
            c_path = next((p for p in c_cands if p.is_file()), None)
            if c_path is None:
                raise FileNotFoundError(f"[ORCH-AGY-01] Missing harness contract file: {c_cands[0].as_posix() if contract_path is not None else c_rel}")
            loaded_c = yaml.safe_load(c_path.read_text(encoding="utf-8"))
            if not isinstance(loaded_c, dict) or "auto_spawn_read_only_contract" not in loaded_c or not isinstance(loaded_c["auto_spawn_read_only_contract"], dict):
                raise ValueError(f"[ORCH-AGY-01] Missing auto_spawn_read_only_contract in {c_path.as_posix() if contract_path is not None else c_rel}.")
            auto_cfg: Dict[str, Any] = loaded_c["auto_spawn_read_only_contract"]
            markers, tpl_yaml = auto_cfg["manifest_markers"], str(auto_cfg["yaml_template"]).strip()
            auto_plan_block = (
                f"Contrat `AUTO_PLAN_MANIFEST` (`READ_ONLY_PLAN`->`WRITE_COMMIT`, depth={auto_cfg['max_spawn_depth']}, Fail-Fast `[ORCH-BATCH-01]`):\n"
                f"- `<= {auto_cfg['max_non_doc_files_normative']}` hors `docs/`, `0 OVER`, Fail-Fast `>{auto_cfg['max_non_doc_files_fail_fast']}` ; 0 chevrons (`{{stage}}`, `{{slug}}`) ; sans écart -> `status: NO_OP_CLEAN`, `missions: []`, `reason` non vide.\n"
                f"- Matrice DAG `[ORCH-BATCH-01]` : `DEVEX_ONLY`->`requires_etl_replay: false` (`make check-q`) ; pipeline->`true` (`EXPORTS`/`INFRA`/`OVERTURE`/`ISO`, `brussels_ring2_res6` 82t + `westhoek_rural_ring1_res6` 60t, 0 nano, 0 RO).\n"
                f"- YAML entre `{markers['start']}` et `{markers['end']}` :\n```yaml\n{tpl_yaml}\n```\n"
            )
        raw_tpl = tpl_path.read_text(encoding="utf-8")
        if "{AUTO_PLAN_BLOCK}" in raw_tpl:
            rendered = raw_tpl.replace("{AUTO_PLAN_BLOCK}\n", auto_plan_block + ("\n" if auto_plan_block else "")).replace("{AUTO_PLAN_BLOCK}", auto_plan_block)
        else:
            rendered = raw_tpl + (f"\n{auto_plan_block}" if auto_plan_block else "")
        b_cand = p_cand.parent.parent if (p_cand.parent.parent / "batch_plan.yaml").is_file() else (p_cand.parent if (p_cand.parent / "batch_plan.yaml").is_file() else None)
        eff_build_id = (build_id or "").strip() or resolve_current_build_id(base_root, batch_dir=b_cand)
        prompt_out = (rendered.replace("{VERSION}", version).replace("{BUILD_ID}", eff_build_id).replace("{OM_SLUG}", om_slug)
            .replace("{LOG_FILE}", log_rel_path).replace("{DRAFT_CONTENT}", draft_content)
            .replace("{PROMPT_FILE}", eff_prompt_rel).replace("{REPORT_FILE}", eff_report_rel))
        if os.environ.get("BATCH_RESUME", "").strip() == "1" and (rc_p := p_cand.parent / RESUME_CONTEXT_FILENAME).is_file():
            if (rc_txt := rc_p.read_text(encoding="utf-8", errors="replace").strip()):
                prompt_out = f"{prompt_out}\n\n{rc_txt}\n"
        return prompt_out

    @staticmethod
    def _is_mission_deliverable_ready(
        mode: str,
        om_slug: str,
        root_dir: Path,
        version: str,
        log_path: Path,
        session_start_epoch: float,
        prompt_initio_path: Optional[Path] = None,
        report_path: Optional[Path] = None,
    ) -> bool:
        log_txt = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
        sep_idx = log_txt.find("=================================\n")
        body_txt = log_txt[sep_idx + 34 :] if sep_idx >= 0 else log_txt
        cont_matches = list(_AUTO_CONT_BLOCK_RE.finditer(body_txt))
        effective_body = _AUTO_CONT_BLOCK_RE.sub("", body_txt[cont_matches[-1].end() :]) if cont_matches else body_txt
        d_path = (prompt_initio_path.parent / "draft.md") if prompt_initio_path is not None else (report_path.parent / "draft.md" if report_path is not None else None)
        d_txt = d_path.read_text(encoding="utf-8", errors="replace") if (d_path is not None and d_path.is_file()) else ""
        if mode == "inv":
            if prompt_initio_path is None:
                raise ValueError("[ORCH-AGY-01] prompt_initio_path is required in 'inv' mode.")
            if _MODE_WRITE_RE.search(d_txt) or not _MODE_RO_ANY_RE.search(d_txt):
                if prompt_initio_path.is_file():
                    return bool(AgyPromptContractMixin.has_custom_mission_brief(prompt_initio_path) and prompt_initio_path.stat().st_mtime >= session_start_epoch - 1.0)
                return "[TÉLÉMÉTRIE FIN]" in effective_body
        target_report = report_path if report_path is not None else (prompt_initio_path.parent / "final_report.md" if prompt_initio_path is not None else None)
        if target_report is None:
            raise ValueError("[ORCH-AGY-01] report_path or prompt_initio_path is required in 'run' mode.")
        ready_rep = next(
            (p for p in (target_report, target_report.parent / "audit_report.md") if p.is_file() and p.stat().st_size > 0 and p.stat().st_mtime >= session_start_epoch - 1.0),
            None,
        )
        if ready_rep is None:
            return False
        p_txt = prompt_initio_path.read_text(encoding="utf-8", errors="replace") if (prompt_initio_path is not None and prompt_initio_path.is_file()) else ""
        is_ro_plan = not _MODE_WRITE_RE.search(d_txt) and bool(_MODE_RO_PLAN_RE.search(d_txt) or (not _MODE_RO_PURE_RE.search(d_txt) and _MODE_RO_PLAN_RE.search(p_txt)))
        if is_ro_plan:
            fence_char: Optional[str] = None
            blocks_cnt, in_block, cur_has_body, fence_len = 0, False, False, 0
            for ln in ready_rep.read_text(encoding="utf-8", errors="replace").splitlines():
                s = ln.strip()
                if not in_block:
                    if (mf := _OUTER_FENCE_RE.match(s)) is not None:
                        ch, flen, tail = mf.group(1)[0], len(mf.group(1)), mf.group(2).strip()
                        if fence_char is None: fence_char, fence_len = ch, flen
                        elif ch == fence_char and flen >= fence_len and not tail: fence_char, fence_len = None, 0
                    elif fence_char is None and s == _AUTO_PLAN_START_MARKER:
                        in_block, cur_has_body = True, False
                elif s == _AUTO_PLAN_START_MARKER: return False
                elif s == _AUTO_PLAN_END_MARKER:
                    if not cur_has_body: return False
                    blocks_cnt, in_block = blocks_cnt + 1, False
                elif s: cur_has_body = True
            if in_block or blocks_cnt != 1: return False
        return (
            "=== RAPPORT DE CLÔTURE ===" in effective_body
            or "[TÉLÉMÉTRIE FIN]" in effective_body
            or any(_CLOSURE_FRAG_RE.match(ln.strip()) for ln in effective_body.splitlines())
        )
