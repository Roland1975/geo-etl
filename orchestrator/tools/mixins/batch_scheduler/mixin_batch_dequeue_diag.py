# tools/mixins/batch_scheduler/mixin_batch_dequeue_diag.py
"""[ORCH-BATCH-01] [ORCH-AGY-01] JIT dequeue failure classifier, bounded headless AGY commentary, and artifact writer."""

import math, os, re, subprocess
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from tools.base_tool import now_brussels
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import VALID_EFFORT_LEVELS
from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
from tools.mixins.batch_scheduler.mixin_batch_target_scope import BatchTargetScopeMixin, DEFAULT_TARGET_NAME

DEQUEUE_ERROR_FILENAME = "dequeue_error.md"
DEQUEUE_REPORT_FILENAME = "final_report.md"
DEFAULT_DEQUEUE_DIAG_TIMEOUT = 30.0
DEQUEUE_DIAG_TIMEOUT_ENV = "AGY_DEQUEUE_DIAG_TIMEOUT"
DEQUEUE_DIAG_ACTIVE_ENV = "BATCH_DEQUEUE_DIAG_ACTIVE"

_MAX_PROMPT_CHARS, _MAX_COMMENT_CHARS, _MAX_EXCERPT_CHARS = 1500, 1200, 300
_LAUNCH_TARGET_RE = re.compile(r'\btarget="([^"]+)"')
_OPT1_TARGET_RE = re.compile(r"__([a-z0-9_-]+)__\d{8}[_T]\d{6}$")
_LINT_FILE_RE = re.compile(r"Fail-Fast pre-flight lint failed for '([^']+)'")
_DRIFT_FILES_RE = re.compile(r"drifted from '([^']+)' to '([^']+)'")
_MISSING_FILE_RE = re.compile(r"Mission file not found:\s*'?([^\s'\",;]+)'?")
_ANY_FILE_RE = re.compile(r"'([^'\n]+\.(?:md|yaml|yml|ini|py|txt))'")
_LINE_NO_RE = re.compile(r"\bL(\d+):")
_EMPTY_SEC_RE = re.compile(r"empty section '## ([^']+)'")
_DUP_SEC_RE = re.compile(r"duplicate section\(s\):\s*\['([^']+)'")
_MISSING_REP_RE = re.compile(r"missing source report on disk:\s*'([^']+)'")


class BatchDequeueDiagMixin:
    """[ORCH-BATCH-01] Generates atomic dequeue_error.md and final_report.md with bounded headless AGY commentary."""

    @staticmethod
    def classify_dequeue_error(
        exc: BaseException,
        q_row: Optional[Dict[str, Any]] = None,
        repo_root: Optional[Path] = None,
        error_code: Optional[str] = None,
    ) -> Dict[str, Any]:
        """[ORCH-BATCH-01] Classifies a JIT dequeue exception and extracts faulty file, line number, excerpt, and fix."""
        from tools.agy_run import redact_aws_secrets

        row = dict(q_row or {})
        raw_err = str(exc or "").strip() or type(exc).__name__
        low_err = raw_err.lower()
        batch_id = str(row.get("batch_id") or "").strip() or "unknown_batch"
        build_id = str(row.get("build_id") or "").strip() or "N/A"
        lot_num, lot_minor = (int(row["lot"]) if row.get("lot") is not None else 0), int(row.get("lot_minor") or 0)
        mission_ids, run_model, launch_cmd = str(row.get("mission_ids") or "").strip(), str(row.get("run_model") or "").strip(), str(row.get("launch_command") or "")

        target = str(row.get("target") or "").strip()
        if not target and (m_t := _LAUNCH_TARGET_RE.search(launch_cmd)): target = m_t.group(1).strip()
        if not target and (m_o := _OPT1_TARGET_RE.search(batch_id)): target = m_o.group(1).strip()
        target = target or DEFAULT_TARGET_NAME

        code = str(error_code or "").strip()
        if not code:
            if "om_lint_failed_at_dequeue" in raw_err or "pre-flight lint failed" in low_err: code = "om_lint_failed_at_dequeue"
            elif "missing_mission_at_dequeue" in raw_err or "mission file not found" in low_err or ("found 0" in low_err and "mission" in low_err): code = "missing_mission_at_dequeue"
            elif "mission_path_drift_at_dequeue" in raw_err or "drifted from" in low_err or ("expected exactly 1 mission file" in low_err and "found 0" not in low_err): code = "mission_path_drift_at_dequeue"
            elif "om_targets_failed_at_dequeue" in raw_err or "om_targets" in low_err or "generic om file" in low_err: code = "om_targets_failed_at_dequeue"
            elif "target_resolution_failed_at_dequeue" in raw_err or any(k in low_err for k in ("unknown workspace target", "unknown target", "workspace_targets", "invalid target")): code = "target_resolution_failed_at_dequeue"
            elif "preflight_failed_at_dequeue" in raw_err or any(k in low_err for k in ("git working tree is not clean", "git_dirty", "missing_run_script", "active runner", "failed to inspect git")): code = "preflight_failed_at_dequeue"
            else: code = "materialize_failed"

        faulty_file = ""
        if m_lf := _LINT_FILE_RE.search(raw_err): faulty_file = m_lf.group(1).strip()
        elif m_df := _DRIFT_FILES_RE.search(raw_err): faulty_file = m_df.group(2).strip() or m_df.group(1).strip()
        elif m_mf := _MISSING_FILE_RE.search(raw_err): faulty_file = m_mf.group(1).strip()
        elif m_af := _ANY_FILE_RE.search(raw_err): faulty_file = m_af.group(1).strip()
        elif enq := [p.strip() for p in str(row.get("enqueued_paths") or "").split(",") if p.strip()]: faulty_file = enq[0]

        disk_path: Optional[Path] = None
        if faulty_file:
            fp = Path(faulty_file)
            cands = [fp] if fp.is_absolute() else []
            if repo_root is not None and not fp.is_absolute():
                rr = Path(repo_root)
                try: cands.append(Path(BatchTargetScopeMixin.resolve_target_spec(rr, target_ref=target)["root_dir"]) / fp)
                except (ValueError, FileNotFoundError, KeyError, OSError): pass
                cands.extend([rr / target / fp, rr / "modules" / target / fp, rr / fp, rr / "orchestrator" / fp])
            disk_path = next((c for c in cands if c.is_file()), None)

        file_lines = disk_path.read_text(encoding="utf-8", errors="replace").splitlines() if disk_path is not None else []
        line_no: Optional[int] = None
        if m_ln := _LINE_NO_RE.search(raw_err): line_no = int(m_ln.group(1))
        elif "invalid l1" in low_err: line_no = 1
        elif "invalid l2" in low_err or "between l2" in low_err: line_no = 2
        elif "invalid l3" in low_err or "inconsistent mutations" in low_err: line_no = 3
        elif "inconsistent om_template" in low_err: line_no = next((i for i, ln in enumerate(file_lines, start=1) if "OM_TEMPLATE:" in ln), 4)
        elif (m_sec := _EMPTY_SEC_RE.search(raw_err) or _DUP_SEC_RE.search(raw_err)) and file_lines:
            heading = f"## {m_sec.group(1).strip()}"
            line_no = next((i for i, ln in enumerate(file_lines, start=1) if ln.strip() == heading), None)
        elif (m_rep := _MISSING_REP_RE.search(raw_err)) and file_lines:
            needle = m_rep.group(1).strip()
            line_no = next((i for i, ln in enumerate(file_lines, start=1) if needle in ln), None)

        line_excerpt = file_lines[line_no - 1].strip()[:_MAX_EXCERPT_CHARS] if (line_no is not None and 1 <= line_no <= len(file_lines)) else ""
        file_ref = faulty_file or mission_ids or "mission file"
        fix_map: Dict[str, str] = {
            "om_lint_failed_at_dequeue": f"Fix lint issue in '{file_ref}' (line {line_no if line_no is not None else '?'}), verify with `make om-lint target={target} file={file_ref}`, then run `make batch-resume id={batch_id}`.",
            "missing_mission_at_dequeue": f"Restore missing mission '{file_ref}' under target '{target}' docs/missions/, then run `make batch-resume id={batch_id}`.",
            "mission_path_drift_at_dequeue": f"Resolve mission path/prefix conflict for '{file_ref}' (keep a single 0XX_*.md file in target '{target}' docs/missions/), then run `make batch-resume id={batch_id}`.",
            "om_targets_failed_at_dequeue": f"Fix `om_targets` (expected unique 001..049 IDs existing in target '{target}' docs/missions/) and re-plan or resume via `make batch-resume id={batch_id}`.",
            "target_resolution_failed_at_dequeue": f"Declare or correct target '{target}' in `config/agent_harness_contract.yaml` (`workspace_targets`), then re-plan the batch.",
            "preflight_failed_at_dequeue": f"Resolve pre-flight prerequisite (clean Git tree via `git status --short` or missing capsule script), then run `make batch-resume id={batch_id}`.",
            "materialize_failed": f"Inspect the raw materialization error below, fix missing assets/config in target '{target}', then run `make batch-resume id={batch_id}`.",
        }
        return {
            "batch_id": redact_aws_secrets(batch_id), "build_id": redact_aws_secrets(build_id),
            "lot": lot_num, "lot_minor": lot_minor, "target": redact_aws_secrets(target),
            "mission_ids": redact_aws_secrets(mission_ids), "run_model": redact_aws_secrets(run_model),
            "error_code": code, "faulty_file": redact_aws_secrets(faulty_file),
            "line_no": line_no, "line_excerpt": redact_aws_secrets(line_excerpt),
            "raw_error": redact_aws_secrets(raw_err), "suggested_fix": redact_aws_secrets(fix_map.get(code, fix_map["materialize_failed"])),
            "timestamp": now_brussels().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def generate_dequeue_agy_comment(
        self: Any,
        diag: Dict[str, Any],
        timeout_s: Optional[float] = None,
        agy_runner: Optional[Callable[..., Any]] = None,
    ) -> Tuple[str, str]:
        """[ORCH-BATCH-01] [ORCH-AGY-01] Generates a bounded read-only AGY commentary with deterministic fallback."""
        from tools.agy_run import build_isolated_agy_env, redact_aws_secrets

        fallback = redact_aws_secrets(f"Deterministic fallback ({diag.get('error_code', 'materialize_failed')}): {diag.get('suggested_fix', '')}").strip()[:_MAX_COMMENT_CHARS]
        if os.environ.get(DEQUEUE_DIAG_ACTIVE_ENV, "").strip() == "1":
            return fallback, "fallback_recursion_guard"

        eff_to = DEFAULT_DEQUEUE_DIAG_TIMEOUT
        raw_to: Any = timeout_s if timeout_s is not None else (os.environ.get(DEQUEUE_DIAG_TIMEOUT_ENV, "").strip() or DEFAULT_DEQUEUE_DIAG_TIMEOUT)
        if not isinstance(raw_to, bool):
            try:
                parsed_to = float(raw_to)
                if math.isfinite(parsed_to) and parsed_to > 0.0: eff_to = parsed_to
            except (TypeError, ValueError): eff_to = DEFAULT_DEQUEUE_DIAG_TIMEOUT

        prompt_lines = [
            "[ORCH-BATCH-01] Read-only JIT dequeue failure diagnostic (ZERO file edits, ZERO commands).",
            f"Error code: {diag.get('error_code', 'materialize_failed')} | Target: {diag.get('target', DEFAULT_TARGET_NAME)}",
            f"File: {diag.get('faulty_file') or 'N/A'} | Line: {diag.get('line_no') if diag.get('line_no') is not None else 'N/A'}",
            f"Excerpt: {str(diag.get('line_excerpt') or 'N/A')[:200]}",
            f"Raw error: {str(diag.get('raw_error') or '')[:500]}",
            f"Deterministic fix: {str(diag.get('suggested_fix') or '')[:300]}",
            "Provide a concise 2-4 line actionable explanation for the operator.",
        ]
        prompt_txt = redact_aws_secrets("\n".join(prompt_lines))[:_MAX_PROMPT_CHARS]
        orch_root = getattr(self, "orchestrator_root", getattr(self, "root_dir", Path(".")))
        iso_env = {**build_isolated_agy_env(root_dir=Path(orch_root)), DEQUEUE_DIAG_ACTIVE_ENV: "1"}
        q_run_m = str(diag.get("run_model") or "").strip() or None
        _, _, c_run_m, c_run_e = AgySettingsMixin.resolve_phase_models(run_model=q_run_m)
        has_sfx = "-" in c_run_m and c_run_m.rsplit("-", 1)[-1].lower() in VALID_EFFORT_LEVELS
        cmd = [
            AgySettingsMixin._resolve_agy_binary(), "--dangerously-skip-permissions", "--model", c_run_m,
            *(["--effort", c_run_e] if c_run_e and not has_sfx else []),
            "--disable-slash-commands", "--print-timeout", f"{max(1, int(eff_to))}s", "--print", prompt_txt,
        ]
        try:
            res = agy_runner(cmd=cmd, env=iso_env, timeout_s=eff_to, prompt=prompt_txt) if agy_runner is not None else subprocess.run(cmd, cwd=str(orch_root), env=iso_env, capture_output=True, text=True, timeout=eff_to, check=False)
            if isinstance(res, str): rc, out = 0, res
            elif isinstance(res, tuple) and len(res) >= 2: rc, out = int(res[0]), str(res[1] or "")
            else: rc, out = int(getattr(res, "returncode", 1)), str(getattr(res, "stdout", "") or "")
            cleaned = redact_aws_secrets(out).strip()
            return (cleaned[:_MAX_COMMENT_CHARS], "agy_ok") if (rc == 0 and cleaned) else (fallback, "fallback_error")
        except (subprocess.TimeoutExpired, TimeoutError): return fallback, "fallback_timeout"
        except (FileNotFoundError, OSError): return fallback, "fallback_unavailable"
        except Exception: return fallback, "fallback_error"

    @staticmethod
    def render_dequeue_failure_markdown(
        diag: Dict[str, Any],
        agy_comment: str,
        agy_status: str,
        as_final_report: bool = False,
    ) -> str:
        """[ORCH-BATCH-01] Renders redacted structured Markdown for dequeue_error.md or synthetic final_report.md."""
        from tools.agy_run import redact_aws_secrets

        lot_label = f"lot{int(diag.get('lot') or 0)}.{int(diag.get('lot_minor') or 0)}"
        ts = str(diag.get("timestamp") or now_brussels().strftime("%Y-%m-%d %H:%M:%S"))
        line_val = str(diag["line_no"]) if diag.get("line_no") is not None else "N/A"
        lines = ["<!-- REPORT_FILE -->"] if as_final_report else []
        lines.extend([
            f"# JIT Dequeue Failure Diagnostic — `{diag.get('batch_id', 'unknown_batch')}`", "",
            f"- **batch_id**: `{diag.get('batch_id', 'unknown_batch')}`", f"- **build_id**: `{diag.get('build_id', 'N/A')}`",
            f"- **lot**: `{lot_label}`", f"- **target**: `{diag.get('target', DEFAULT_TARGET_NAME)}`",
            f"- **timestamp**: `{ts}`", f"- **error_code**: `{diag.get('error_code', 'materialize_failed')}`",
            f"- **faulty_file**: `{diag.get('faulty_file') or 'N/A'}`", f"- **line_no**: `{line_val}`", "",
            "## Faulty Line Excerpt", "```text", str(diag.get("line_excerpt") or "N/A"), "```", "",
            "## Raw Error", "```text", str(diag.get("raw_error") or "N/A"), "```", "",
            "## Suggested Deterministic Fix", str(diag.get("suggested_fix") or "N/A"), "",
            f"## AGY Diagnostic Comment (`{agy_status}`)", str(agy_comment or "N/A"),
        ])
        return redact_aws_secrets("\n".join(lines)) + "\n"

    def write_dequeue_failure_artifacts(
        self: Any,
        batch_id: str,
        q_row: Dict[str, Any],
        exc: BaseException,
        error_code: Optional[str] = None,
        timeout_s: Optional[float] = None,
        agy_runner: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """[ORCH-BATCH-01] Atomically writes dequeue_error.md and final_report.md without materializing the batch."""
        repo_root = Path(getattr(self, "repo_root", self.root_dir))
        batch_dir = repo_root / "data/batches" / str(batch_id)
        batch_dir.mkdir(parents=True, exist_ok=True)
        diag = self.classify_dequeue_error(exc, q_row={**dict(q_row or {}), "batch_id": str(batch_id)}, repo_root=repo_root, error_code=error_code)
        agy_comment, agy_status = self.generate_dequeue_agy_comment(diag, timeout_s=timeout_s, agy_runner=agy_runner)
        err_path, rep_path, pid = batch_dir / DEQUEUE_ERROR_FILENAME, batch_dir / DEQUEUE_REPORT_FILENAME, os.getpid()
        for dst_p, as_rep in ((err_path, False), (rep_path, True)):
            tmp_p = batch_dir / f"{dst_p.name}.tmp.{pid}"
            tmp_p.write_text(self.render_dequeue_failure_markdown(diag, agy_comment, agy_status, as_final_report=as_rep), encoding="utf-8")
            os.replace(tmp_p, dst_p)
        return {"batch_id": str(batch_id), "batch_dir": batch_dir, "dequeue_error_path": err_path, "final_report_path": rep_path, "error_code": diag["error_code"], "agy_status": agy_status, "diag": diag}
