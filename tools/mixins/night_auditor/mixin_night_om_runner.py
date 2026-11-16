# tools/mixins/night_auditor/mixin_night_om_runner.py
# VERSION ID: 02

from datetime import datetime, timedelta
import io
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import zipfile

from tools.mixins.night_auditor.mixin_night_contract import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    VALID_EFFORT_LEVELS,
)
from tools.run_patches import RunPatchesTool

logger = logging.getLogger(__name__)

_VALID_OM_PHASES = {"PHASE_0_1", "PHASE_2", "PHASE_3_FIX"}
_VALID_OP_TYPES = {"write", "patch", "delete_file"}
_OM_JSON_SCHEMA = (
    '{"phase": "PHASE_0_1|PHASE_2|PHASE_3_FIX", "batch_index": 1, '
    '"total_batches_estimated": 2, "is_last_batch": false, '
    '"summary_table_md": "| File | Operation | Justification |", '
    '"operations": [{"type": "write|patch|delete_file", "path": "...", '
    '"content": "...", "old": "...", "new": "..."}]}'
)


class NightOmRunnerMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Orthogonal headless OM multi-batch ZIP orchestrator mixin."""

    @staticmethod
    def resolve_om_export_file(root_dir: Path, export_file: Optional[str] = None) -> Path:
        if export_file and export_file.strip():
            raw_p = Path(export_file.strip())
            cand = raw_p if raw_p.is_absolute() or raw_p.exists() else (root_dir / raw_p)
            if not cand.exists() or not cand.is_file():
                raise FileNotFoundError(f"[GLOBAL-ARC-27] OM export file not found: '{cand.as_posix()}'.")
            return cand
        tmp_dir = root_dir / "tmp"
        cands = (
            sorted(
                [p for p in tmp_dir.glob("export_geo-etl_full_*.txt") if p.is_file()],
                key=lambda p: (p.stat().st_mtime, p.name),
                reverse=True,
            )
            if tmp_dir.exists() else []
        )
        if not cands:
            raise FileNotFoundError(f"[GLOBAL-ARC-27] No 'export_geo-etl_full_*.txt' in '{tmp_dir.as_posix()}'.")
        return cands[0]

    @staticmethod
    def parse_om_agent_json(raw_output: str) -> Dict[str, Any]:
        text = raw_output.strip()
        if not text:
            raise ValueError("[GLOBAL-ARC-27] Empty headless JSON response returned by agy.")
        decoder = json.JSONDecoder()
        parsed: Optional[Dict[str, Any]] = None
        pos = text.find("{")
        while pos != -1:
            try:
                cand, end_pos = decoder.raw_decode(text, pos)
                if isinstance(cand, dict):
                    parsed = cand
                    if "phase" in cand and str(cand["phase"]) in _VALID_OM_PHASES:
                        break
                    pos = text.find("{", end_pos)
                    continue
            except json.JSONDecodeError:
                pass
            pos = text.find("{", pos + 1)

        if parsed is None:
            raise ValueError(f"[GLOBAL-ARC-27] Invalid or malformed JSON returned by agy: {text[:160]}")
        if (
            "phase" not in parsed or str(parsed["phase"]) not in _VALID_OM_PHASES
            or "is_last_batch" not in parsed or not isinstance(parsed["is_last_batch"], bool)
            or "operations" not in parsed or not isinstance(parsed["operations"], list)
        ):
            raise ValueError(f"[GLOBAL-ARC-27] Missing or invalid OM JSON contract keys: {list(parsed.keys())}")
        for idx, op in enumerate(parsed["operations"]):
            if (
                not isinstance(op, dict) or "type" not in op or str(op["type"]) not in _VALID_OP_TYPES
                or "path" not in op or not isinstance(op["path"], str) or not op["path"].strip()
            ):
                raise ValueError(f"[GLOBAL-ARC-27] Malformed operation #{idx} in OM JSON response.")
        return parsed

    @staticmethod
    def write_om_batch_zip(
        bundles_dir: Path,
        applied_dir: Path,
        operations: List[Dict[str, Any]],
        cursor_dt: datetime,
        batch_idx: int = 1,
    ) -> Tuple[Path, datetime]:
        if not operations:
            raise ValueError("[GLOBAL-ARC-27] Cannot create patch bundle from empty operations list.")
        bundles_dir.mkdir(parents=True, exist_ok=True)
        dt = cursor_dt
        while True:
            ts = dt.strftime("%Y%m%dT%H%M%S")
            zip_path = bundles_dir / f"{ts}_patches_bundle.zip"
            if not zip_path.exists() and not (applied_dir / zip_path.name).exists():
                break
            dt = dt + timedelta(seconds=1)
        script_name = f"{ts}_apply_batch_{batch_idx:02d}.py"
        script_body = f"# {script_name}\n# VERSION ID: 01\n\nOPERATIONS = {repr(operations)}\n"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(script_name, script_body)
        zip_path.write_bytes(buf.getvalue())
        return zip_path, dt + timedelta(seconds=1)

    @classmethod
    def run_om_agy(
        cls: Any,
        export_file: Optional[str] = None,
        model: str = DEFAULT_AGY_MODEL,
        effort: str = DEFAULT_AGY_EFFORT,
        session: Optional[str] = None,
        interactive: bool = False,
        no_patch: bool = False,
        max_retries: int = 2,
        root_dir: Path = Path("."),
        config: Optional[Dict[str, Any]] = None,
        settings_path: Optional[Path] = None,
    ) -> List[Path]:
        clean_effort = effort.strip().lower()
        if clean_effort not in VALID_EFFORT_LEVELS:
            raise ValueError(f"[GLOBAL-ARC-25] Invalid effort level '{effort}'.")
        cls._ensure_high_thinking_settings(model=model, effort=clean_effort, settings_path=settings_path)
        export_payload = cls.resolve_om_export_file(root_dir, export_file).read_text(encoding="utf-8")

        patcher = RunPatchesTool(root_dir=root_dir, config=config)
        sess_id, bundles_dir, applied_dir, _, logs_dir = patcher.resolve_session_dirs(session)
        agy_log = logs_dir / "om_agy_cli.log"

        p0 = (
            "Analyze the active Mission Brief (OM) in the attached codebase export and return "
            f"ONLY one valid JSON object matching {_OM_JSON_SCHEMA} with phase='PHASE_0_1', "
            "operations=[], and is_last_batch=false."
        )
        resp0 = cls.parse_om_agent_json(
            cls.invoke_gemini_headless(
                p0, export_payload, model=model, effort=clean_effort, log_file=agy_log, mission_id="om_phase_0_1"
            )
        )
        if "summary_table_md" in resp0 and resp0["summary_table_md"]:
            print(str(resp0["summary_table_md"]))

        is_last, cursor_dt = bool(resp0["is_last_batch"]), datetime.now().replace(microsecond=0)
        generated_zips: List[Path] = []
        batch_history: List[str] = []

        while not is_last:
            if len(generated_zips) >= 20:
                raise RuntimeError("[GLOBAL-ARC-27] Maximum OM batch iterations (20) exceeded.")
            if interactive:
                input("Press Enter to send 'SUIVANT' for next OM batch...")
            b_idx = len(generated_zips) + 1
            hist_txt = "; ".join(batch_history) if batch_history else "none"
            p_next = (
                f"SUIVANT — Generate batch #{b_idx} (already emitted: [{hist_txt}]). "
                f"Return ONLY one valid JSON object matching {_OM_JSON_SCHEMA} with phase='PHASE_2'."
            )
            resp_b = cls.parse_om_agent_json(
                cls.invoke_gemini_headless(
                    p_next, export_payload, model=model, effort=clean_effort,
                    log_file=agy_log, mission_id=f"om_batch_{b_idx:02d}",
                )
            )
            if "summary_table_md" in resp_b and resp_b["summary_table_md"]:
                print(str(resp_b["summary_table_md"]))
            ops = resp_b["operations"]
            if not ops:
                raise ValueError(f"[GLOBAL-ARC-27] PHASE_2 batch #{b_idx} returned empty operations.")
            z_path, cursor_dt = cls.write_om_batch_zip(bundles_dir, applied_dir, ops, cursor_dt, batch_idx=b_idx)
            generated_zips.append(z_path)
            batch_history.append(f"batch_{b_idx}({','.join(str(o['type']) + ':' + str(o['path']) for o in ops)})")
            is_last = bool(resp_b["is_last_batch"])

        if not no_patch and generated_zips:
            retries_left = max_retries
            while True:
                err_msg = ""
                try:
                    rc = patcher.execute(session_override=sess_id)
                    if isinstance(rc, int) and rc != 0:
                        err_msg = f"RunPatchesTool returned non-zero code {rc}"
                except SystemExit as exc:
                    if exc.code not in (0, None):
                        err_msg = f"SystemExit({exc.code})"
                except (RuntimeError, ValueError, FileNotFoundError) as exc:
                    err_msg = str(exc)
                if not err_msg:
                    break
                err_file = logs_dir / "last_error_report.txt"
                diag = (
                    err_file.read_text(encoding="utf-8").strip()
                    if err_file.exists() and err_file.read_text(encoding="utf-8").strip()
                    else err_msg
                )
                if retries_left <= 0:
                    raise RuntimeError(
                        f"[GLOBAL-ARC-27] OM-AGY auto-fix exhausted ({max_retries} retries): {diag[:240]}"
                    )
                retries_left -= 1
                fix_num = max_retries - retries_left
                p_fix = (
                    f"PHASE_3_FIX #{fix_num} — Previous batches [{'; '.join(batch_history)}] failed QA.\n"
                    f"Diagnostic:\n{diag}\nReturn ONLY one JSON object matching {_OM_JSON_SCHEMA} "
                    "with phase='PHASE_3_FIX', is_last_batch=true, and corrective operations."
                )
                resp_f = cls.parse_om_agent_json(
                    cls.invoke_gemini_headless(
                        p_fix, export_payload, model=model, effort=clean_effort,
                        log_file=agy_log, mission_id=f"om_fix_{fix_num:02d}",
                    )
                )
                fix_ops = resp_f["operations"]
                if not fix_ops:
                    raise ValueError("[GLOBAL-ARC-27] PHASE_3_FIX returned empty operations.")
                f_zip, cursor_dt = cls.write_om_batch_zip(
                    bundles_dir, applied_dir, fix_ops, cursor_dt, batch_idx=fix_num
                )
                generated_zips.append(f_zip)
                batch_history.append(f"fix_{fix_num}({len(fix_ops)} ops)")

        return generated_zips
