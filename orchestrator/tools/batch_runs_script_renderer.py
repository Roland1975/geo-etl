# tools/batch_runs_script_renderer.py
"""[ORCH-BATCH-01] Pure stdlib renderer for multi-target run_batch.sh scripts and closure check snippets."""

import os
import shlex
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

__all__ = ["build_closure_check_snippet", "render_run_batch_script_lines", "write_run_batch_script"]


def build_closure_check_snippet() -> str:
    """[ORCH-BATCH-01] Builds the inline Python one-liner verifying final_report.md and closure markers."""
    return (
        r'import sys; from pathlib import Path; '
        r'from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _AUTO_CONT_BLOCK_RE; '
        r'from tools.mixins.batch_scheduler.mixin_agy_pty_filter import _CLOSURE_FRAG_RE; '
        r'sd=Path(sys.argv[1]); lf=sys.argv[2] if len(sys.argv)>2 else "run_thinking.log"; '
        r'rep=(sd/"final_report.md").read_text(encoding="utf-8",errors="replace").strip() if (sd/"final_report.md").is_file() else ""; '
        r'raw=(sd/lf).read_text(encoding="utf-8",errors="replace") if (sd/lf).is_file() else ""; '
        r'body=raw.split("=================================\n",1)[1] if "=================================\n" in raw else raw; '
        r'body=body.rsplit("--- [USAGE FIN] ---",1)[0] if "--- [USAGE FIN] ---" in body else body; '
        r'body="\n".join(l for l in body.splitlines() if not l.lstrip().startswith("=== [TÉLÉMÉTRIE FIN] END=")); '
        r'eff=_AUTO_CONT_BLOCK_RE.sub("",body); '
        r'ok=bool(rep) and ("=== RAPPORT DE CLÔTURE ===" in eff or "[TÉLÉMÉTRIE FIN]" in eff or any(_CLOSURE_FRAG_RE.match(l.strip()) for l in eff.splitlines())); '
        r'sys.exit(0 if ok else 1)'
    )


def render_run_batch_script_lines(
    *, batch_id: str, clean_ver: str, build_id: str, orch_pos: str, root_pos: str, batch_pos: str, ssot_pos: str,
    t_spec: Dict[str, Any], t_pypath: str, c_inv_m: str, c_run_m: str, def_inv_eff: str, def_run_eff: str,
    def_to: str, def_ito: str, queue: Sequence[Tuple[str, str, str, Path]],
) -> List[str]:
    """[ORCH-BATCH-01] Renders multi-target run_batch.sh lines with 5A HEAD_BEFORE guards and CLI hooks."""
    t_name, t_root_rel, t_root_dir = str(t_spec["name"]), str(t_spec["root_rel"]), Path(t_spec["root_dir"]).resolve().as_posix()
    t_docker, t_qa_cmd, t_qa_stamp = str(t_spec["docker_container"] or "").strip(), str(t_spec["qa_command"]).strip(), str(t_spec["qa_stamp_command"] or "").strip()
    t_smoke_cmd, t_tree_cmd, t_hdr_cmd = str(t_spec["smoke_command"] or "").strip(), str(t_spec["tree_command"] or "").strip(), str(t_spec["sync_headers_command"] or "").strip()
    closure_py = build_closure_check_snippet()
    has_brief_py = (
        "import sys; from pathlib import Path; "
        "from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import AgyPromptContractMixin; "
        "sys.exit(0 if AgyPromptContractMixin.has_custom_mission_brief(Path('${STEP_DIR}/prompt_initio.txt')) else 1)"
    )
    return [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "trap '' HUP PIPE",
        "unset MAKEFLAGS MFLAGS MAKEOVERRIDES MAKELEVEL lot ids timeout idle_timeout target om_targets",
        'for _aws_v in $(compgen -e || true); do case "${_aws_v^^}" in AWS_*) unset "${_aws_v}" ;; esac; done; unset _aws_v',
        'export AWS_SHARED_CREDENTIALS_FILE="/dev/null" AWS_CONFIG_FILE="/dev/null" AWS_EC2_METADATA_DISABLED="true"',
        f"ORCH_ROOT={shlex.quote(orch_pos)}",
        f"ROOT_DIR={shlex.quote(root_pos)}",
        f'BATCH_DIR="{batch_pos}"',
        f'BATCH_ID="{batch_id}"',
        f'VERSION="{clean_ver}"',
        f'BUILD_ID="{build_id}"',
        'BUILD_ID="${BATCH_BUILD_ID:-${BUILD_ID}}"',
        'export GEO_ETL_BUILD_ID="${BUILD_ID}"',
        'export GEO_ETL_BATCH_ID="${BATCH_ID}"',
        'export TZ="Europe/Brussels"',
        f"TARGET_NAME={shlex.quote(t_name)}",
        f"TARGET_ROOT_REL={shlex.quote(t_root_rel)}",
        f"TARGET_ROOT_DIR={shlex.quote(t_root_dir)}",
        f"TARGET_PYTHONPATH_DIR={shlex.quote(t_pypath)}",
        f"TARGET_DOCKER_CONTAINER={shlex.quote(t_docker)}",
        f"TARGET_QA_CMD={shlex.quote(t_qa_cmd)}",
        f"TARGET_QA_STAMP_CMD={shlex.quote(t_qa_stamp)}",
        f"TARGET_SMOKE_CMD={shlex.quote(t_smoke_cmd)}",
        f"TARGET_TREE_CMD={shlex.quote(t_tree_cmd)}",
        f"TARGET_SYNC_HEADERS_CMD={shlex.quote(t_hdr_cmd)}",
        f'BATCH_INV_MODEL="${{BATCH_INV_MODEL:-${{BATCH_MODEL:-{c_inv_m}}}}}"',
        f'BATCH_RUN_MODEL="${{BATCH_RUN_MODEL:-${{BATCH_MODEL:-{c_run_m}}}}}"',
        f'BATCH_MODEL="${{BATCH_MODEL:-{c_inv_m}}}"',
        f'BATCH_INV_EFFORT="${{BATCH_INV_EFFORT-${{BATCH_EFFORT:-{def_inv_eff}}}}}"',
        f'BATCH_RUN_EFFORT="${{BATCH_RUN_EFFORT-${{BATCH_EFFORT:-{def_run_eff}}}}}"',
        f'BATCH_EFFORT="${{BATCH_EFFORT:-{def_inv_eff}}}"',
        'BATCH_RESUME="${BATCH_RESUME:-0}"',
        'BATCH_REINV="${BATCH_REINV:-0}"',
        f'BATCH_TIMEOUT="${{BATCH_TIMEOUT:-{def_to}}}"',
        f'BATCH_IDLE_TIMEOUT="${{BATCH_IDLE_TIMEOUT:-{def_ito}}}"',
        f'BATCH_SSOT_DIR="${{BATCH_SSOT_DIR:-${{GEO_ETL_SSOT_DIR:-{ssot_pos}}}}}"',
        'orch_py() { env -u MAKEFLAGS -u MFLAGS PYTHONPATH="${ORCH_ROOT}" python3 -P "$@"; }',
        'sched_cli() { orch_py "${ORCH_ROOT}/tools/batch_scheduler.py" --repo-root "${ROOT_DIR}" --orchestrator-root "${ORCH_ROOT}" "$@"; }',
        "run_target_cmd() {",
        '  local cmd="$1"',
        '  if [ -n "${TARGET_DOCKER_CONTAINER}" ]; then',
        '    orch_py -c "import sys; from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin; r=AgyDockerExecMixin.run_container_command(sys.argv[1], sys.argv[2], workdir=\'/app\'); sys.stdout.write(r.stdout); sys.stderr.write(r.stderr); sys.exit(r.returncode)" "${TARGET_DOCKER_CONTAINER}" "${cmd}"',
        "  else",
        '    orch_py -c "import subprocess, sys; from pathlib import Path; from tools.agy_run import build_isolated_agy_env; r=subprocess.run([\'sh\', \'-c\', sys.argv[2]], cwd=sys.argv[1], env=build_isolated_agy_env(root_dir=Path(sys.argv[3])), check=False); sys.exit(r.returncode)" "${TARGET_ROOT_DIR}" "${cmd}" "${TARGET_PYTHONPATH_DIR}"',
        "  fi",
        "}",
        'cd "${ROOT_DIR}" && mkdir -p "${ROOT_DIR}/data/batches" && echo "$$" > "${BATCH_DIR}/batch.pid"',
        'if [ "${BATCH_SUPERVISED:-0}" != "1" ]; then echo "$$" > "${ROOT_DIR}/data/batches/batch_active.pid"; fi',
        'trap \'pkill -P $$ 2>/dev/null || true; rm -f "${BATCH_DIR}/batch.pid"; if [ "${BATCH_SUPERVISED:-0}" != "1" ]; then rm -f "${ROOT_DIR}/data/batches/batch_active.pid"; fi\' EXIT',
        'if [ -n "${TARGET_DOCKER_CONTAINER}" ] && [ "$(docker inspect -f \'{{.State.Running}}\' "${TARGET_DOCKER_CONTAINER}" 2>/dev/null || true)" != "true" ]; then echo "❌ [ORCH-BATCH-01] Fail-Fast: Target Docker container \'${TARGET_DOCKER_CONTAINER}\' is not running."; exit 1; fi',
        "run_step() {",
        '  local SEQ="$1" SOURCE_ID="$2" SLUG="$3" STEP_STATUS COMMIT_SHA COMMIT_MSG FULL_QA_CMD="" HEAD_BEFORE="" HEAD_AFTER="" IS_READ_ONLY=0 IS_READ_ONLY_PLAN=0 STEP_MODE="WRITE_COMMIT" STEP_RC=0',
        '  export STEP_DIR="${BATCH_DIR}/$1__$2_$3"',
        "  local -a INV_EFFORT_ARGS=() RUN_EFFORT_ARGS=() TIMEOUT_ARGS=() SSOT_ARGS=() TARGET_ARGS=()",
        '  if [ -n "${BATCH_INV_EFFORT}" ]; then INV_EFFORT_ARGS=(--effort "${BATCH_INV_EFFORT}"); fi',
        '  if [ -n "${BATCH_RUN_EFFORT}" ]; then RUN_EFFORT_ARGS=(--effort "${BATCH_RUN_EFFORT}"); fi',
        '  if [ -n "${BATCH_TIMEOUT}" ]; then TIMEOUT_ARGS+=(--timeout "${BATCH_TIMEOUT}"); fi',
        '  if [ -n "${BATCH_IDLE_TIMEOUT}" ]; then TIMEOUT_ARGS+=(--idle-timeout "${BATCH_IDLE_TIMEOUT}"); fi',
        '  if [ -n "${BATCH_SSOT_DIR}" ]; then SSOT_ARGS=(--ssot-dir "${BATCH_SSOT_DIR}"); export GEO_ETL_SSOT_DIR="${BATCH_SSOT_DIR}"; fi',
        '  TARGET_ARGS=(--root-dir "${TARGET_ROOT_DIR}" --orchestrator-root "${ORCH_ROOT}" --qa-cmd "${TARGET_QA_CMD}" --tree-cmd "${TARGET_TREE_CMD}")',
        '  if [ -n "${TARGET_DOCKER_CONTAINER}" ]; then TARGET_ARGS+=(--docker-container "${TARGET_DOCKER_CONTAINER}"); fi',
        '  STEP_STATUS=$(orch_py -c "import pyarrow.parquet as pq; rows = pq.read_table(\'${BATCH_DIR}/batch_state.parquet\').to_pylist(); print(next((r[\'status\'] for r in rows if r[\'seq\'] == \'${SEQ}\'), \'PENDING\'))")',
        '  if [ "${BATCH_RESUME}" = "1" ] && [ "${STEP_STATUS}" = "DONE" ]; then echo "⏭️ [SKIP DONE] ${SEQ}__${SOURCE_ID}_${SLUG}"; return 0; fi',
        '  if [ -n "${TARGET_TREE_CMD}" ] && { [ ! -s "${TARGET_ROOT_DIR}/tmp/repo_tree.txt" ] || [ "${TARGET_NAME}" != "geo-etl" ]; }; then run_target_cmd "${TARGET_TREE_CMD}"; fi',
        '  if [ -f "${TARGET_ROOT_DIR}/tmp/repo_tree.txt" ]; then cp "${TARGET_ROOT_DIR}/tmp/repo_tree.txt" "${STEP_DIR}/repo_tree.txt"; fi',
        '  if ! grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*WRITE_COMMIT\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then',
        '    if grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY_PLAN\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then IS_READ_ONLY=1; IS_READ_ONLY_PLAN=1; STEP_MODE="READ_ONLY_PLAN"',
        '    elif grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then IS_READ_ONLY=1; STEP_MODE="READ_ONLY"; fi',
        "  fi",
        '  HEAD_BEFORE=$(git rev-parse HEAD 2>/dev/null || true)',
        '  if [ "${IS_READ_ONLY}" = "1" ]; then',
        '    : > "${STEP_DIR}/inv_thinking.log" && : > "${STEP_DIR}/inv_raw.log" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && rm -f "${STEP_DIR}/final_report.md" "${STEP_DIR}/audit_report.md" && sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_INV',
        f'    STEP_RC=0; if ! {{ orch_py "${{ORCH_ROOT}}/tools/agy_run.py" inv --om "${{SLUG}}" --draft-file "${{STEP_DIR}}/draft.md" --prompt-file "${{STEP_DIR}}/prompt_initio.txt" --report-file "${{STEP_DIR}}/final_report.md" --log-file "${{STEP_DIR}}/inv_thinking.log" --raw-log-file "${{STEP_DIR}}/inv_raw.log" --inv-model "${{BATCH_INV_MODEL}}" --model "${{BATCH_INV_MODEL}}" ${{INV_EFFORT_ARGS[@]+"${{INV_EFFORT_ARGS[@]}}"}} ${{TIMEOUT_ARGS[@]+"${{TIMEOUT_ARGS[@]}}"}} ${{SSOT_ARGS[@]+"${{SSOT_ARGS[@]}}"}} ${{TARGET_ARGS[@]+"${{TARGET_ARGS[@]}}"}} || {{ STEP_RC=$?; false; }}; }} || [ ! -s "${{STEP_DIR}}/final_report.md" ] || ! orch_py -c \'{closure_py}\' "${{STEP_DIR}}" "inv_thinking.log"; then',
        '      if [ "${STEP_RC}" -eq 0 ]; then STEP_RC=1; fi',
        '      if ! sched_cli heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase run --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
        "    fi",
        '    echo "⏭️ [SKIP RUN MONOPHASE] ${SEQ}__${SOURCE_ID}_${SLUG} (MODE: ${STEP_MODE})"',
        "  else",
        f'    if [ "${{BATCH_RESUME}}" = "1" ] && [ "${{BATCH_REINV}}" != "1" ] && orch_py -c "{has_brief_py}"; then',
        '      echo "⏭️ [REUSE BRIEF] ${STEP_DIR}/prompt_initio.txt"',
        "    else",
        '      : > "${STEP_DIR}/inv_thinking.log" && : > "${STEP_DIR}/inv_raw.log" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && rm -f "${STEP_DIR}/final_report.md" "${STEP_DIR}/audit_report.md" && sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_INV',
        f'      if ! orch_py "${{ORCH_ROOT}}/tools/agy_run.py" inv --om "${{SLUG}}" --draft-file "${{STEP_DIR}}/draft.md" --prompt-file "${{STEP_DIR}}/prompt_initio.txt" --log-file "${{STEP_DIR}}/inv_thinking.log" --raw-log-file "${{STEP_DIR}}/inv_raw.log" --inv-model "${{BATCH_INV_MODEL}}" --model "${{BATCH_INV_MODEL}}" ${{INV_EFFORT_ARGS[@]+"${{INV_EFFORT_ARGS[@]}}"}} ${{TIMEOUT_ARGS[@]+"${{TIMEOUT_ARGS[@]}}"}} ${{SSOT_ARGS[@]+"${{SSOT_ARGS[@]}}"}} ${{TARGET_ARGS[@]+"${{TARGET_ARGS[@]}}"}} || ! orch_py -c "{has_brief_py}"; then sched_cli update-state --batch-dir "${{BATCH_DIR}}" --seq "${{SEQ}}" --status FAILED --exit-code 1; exit 1; fi',
        "    fi",
        '    if [ "${IS_READ_ONLY}" = "0" ] && ! grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*WRITE_COMMIT\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then',
        '      if grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY_PLAN\\b\' "${STEP_DIR}/prompt_initio.txt" 2>/dev/null; then IS_READ_ONLY=1; IS_READ_ONLY_PLAN=1; STEP_MODE="READ_ONLY_PLAN"',
        '      elif grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY\\b\' "${STEP_DIR}/prompt_initio.txt" 2>/dev/null; then IS_READ_ONLY=1; STEP_MODE="READ_ONLY"; fi',
        "    fi",
        '    rm -f "${STEP_DIR}/final_report.md" "${STEP_DIR}/audit_report.md" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_RUN',
        f'    STEP_RC=0; if ! {{ orch_py "${{ORCH_ROOT}}/tools/agy_run.py" run --om "${{SLUG}}" --prompt-file "${{STEP_DIR}}/prompt_initio.txt" --report-file "${{STEP_DIR}}/final_report.md" --log-file "${{STEP_DIR}}/run_thinking.log" --raw-log-file "${{STEP_DIR}}/run_raw.log" --run-model "${{BATCH_RUN_MODEL}}" --model "${{BATCH_RUN_MODEL}}" ${{RUN_EFFORT_ARGS[@]+"${{RUN_EFFORT_ARGS[@]}}"}} ${{TIMEOUT_ARGS[@]+"${{TIMEOUT_ARGS[@]}}"}} ${{SSOT_ARGS[@]+"${{SSOT_ARGS[@]}}"}} ${{TARGET_ARGS[@]+"${{TARGET_ARGS[@]}}"}} || {{ STEP_RC=$?; false; }}; }} || [ ! -s "${{STEP_DIR}}/final_report.md" ] || ! orch_py -c \'{closure_py}\' "${{STEP_DIR}}"; then',
        '      if [ "${STEP_RC}" -eq 0 ]; then STEP_RC=1; fi',
        '      if ! sched_cli heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase run --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_RUN_MODEL}" ${RUN_EFFORT_ARGS[@]+"${RUN_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
        "    fi",
        "  fi",
        '  HEAD_AFTER=$(git rev-parse HEAD 2>/dev/null || true)',
        '  if [ "${IS_READ_ONLY}" = "1" ]; then',
        '    if [ -n "$(git status --porcelain)" ] || [ "${HEAD_AFTER}" != "${HEAD_BEFORE}" ]; then echo "❌ [ORCH-BATCH-01] Fail-Fast: READ_ONLY mission mutated workspace or HEAD (${HEAD_BEFORE} -> ${HEAD_AFTER}):"; git status --porcelain; sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1; fi',
        '    if [ "${IS_READ_ONLY_PLAN}" = "1" ]; then COMMIT_SHA="READ_ONLY_PLAN"; else COMMIT_SHA="READ_ONLY"; fi',
        "  else",
        '    FULL_QA_CMD=""',
        '    if [ -n "${TARGET_SYNC_HEADERS_CMD}" ]; then FULL_QA_CMD="${TARGET_SYNC_HEADERS_CMD}"; fi',
        '    if [ -n "${TARGET_TREE_CMD}" ]; then FULL_QA_CMD="${FULL_QA_CMD:+${FULL_QA_CMD} && }${TARGET_TREE_CMD}"; fi',
        '    FULL_QA_CMD="${FULL_QA_CMD:+${FULL_QA_CMD} && }${TARGET_QA_CMD}"',
        '    if [ -n "${TARGET_SMOKE_CMD}" ]; then FULL_QA_CMD="${FULL_QA_CMD} && ${TARGET_SMOKE_CMD}"; fi',
        '    if [ -n "$(git status --porcelain)" ]; then',
        '      STEP_RC=0; if [ -n "${TARGET_QA_STAMP_CMD}" ] && run_target_cmd "${TARGET_QA_STAMP_CMD}"; then echo "⏭️ [SKIP QA STAMP] Valid QA stamp — skipping redundant post-run QA"; else run_target_cmd "${FULL_QA_CMD}" || STEP_RC=$?; fi',
        '      if [ "${STEP_RC}" -ne 0 ] && ! sched_cli heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase qa --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_RUN_MODEL}" ${RUN_EFFORT_ARGS[@]+"${RUN_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
        '      if ! sched_cli check-scope --target "${TARGET_NAME}" ${HEAD_BEFORE:+--from-head "${HEAD_BEFORE}"}; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1; fi',
        '      COMMIT_MSG=$(sched_cli format-commit --batch-dir "${BATCH_DIR}" --slug "${SLUG}" --target "${TARGET_NAME}") && git add -A && git commit -m "${COMMIT_MSG}" && COMMIT_SHA=$(git rev-parse --short HEAD)',
        '    elif [ -n "${HEAD_BEFORE}" ] && [ "${HEAD_AFTER}" != "${HEAD_BEFORE}" ]; then',
        '      STEP_RC=0; if [ -n "${TARGET_QA_STAMP_CMD}" ] && run_target_cmd "${TARGET_QA_STAMP_CMD}"; then echo "⏭️ [SKIP QA STAMP] Valid QA stamp on pre-committed HEAD"; else run_target_cmd "${FULL_QA_CMD}" || STEP_RC=$?; fi',
        '      if [ "${STEP_RC}" -ne 0 ] && ! sched_cli heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase qa --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_RUN_MODEL}" ${RUN_EFFORT_ARGS[@]+"${RUN_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
        '      if ! sched_cli check-scope --target "${TARGET_NAME}" --from-head "${HEAD_BEFORE}"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1; fi',
        '      COMMIT_SHA=$(git rev-parse --short HEAD)',
        '    else echo "⏭️ [SKIP QA] Clean Git tree (NO_CHANGES) — skipping redundant post-run QA"; COMMIT_SHA="NO_CHANGES"; fi',
        "  fi",
        '  sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status DONE --exit-code 0 --commit-sha "${COMMIT_SHA}"',
        '  if [ "${IS_READ_ONLY}" = "1" ]; then',
        '    STEP_RC=0; orch_py "${ORCH_ROOT}/tools/batch_spawn_plan.py" --repo-root "${ROOT_DIR}" --orchestrator-root "${ORCH_ROOT}" --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --report-file "${STEP_DIR}/final_report.md" || STEP_RC=$?',
        '    if [ "${STEP_RC}" -ne 0 ] && ! sched_cli heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase spawn --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
        "  fi",
        "}",
        *[f'run_step "{seq}" "{src_id}" "{slug}"' for seq, src_id, slug, _ in queue],
    ]


def write_run_batch_script(
    batch_dir: Path, *, clean_ver: str, build_id: str, orch_pos: str, root_pos: str, batch_pos: str, ssot_pos: str,
    t_spec: Dict[str, Any], t_pypath: str, c_inv_m: str, c_run_m: str, def_inv_eff: str, def_run_eff: str,
    def_to: str, def_ito: str, queue: Sequence[Tuple[str, str, str, Path]],
) -> Path:
    """[ORCH-BATCH-01] Writes executable run_batch.sh (0o755) into batch_dir and returns its Path."""
    lines = render_run_batch_script_lines(
        batch_id=batch_dir.name, clean_ver=clean_ver, build_id=build_id, orch_pos=orch_pos,
        root_pos=root_pos, batch_pos=batch_pos, ssot_pos=ssot_pos, t_spec=t_spec,
        t_pypath=t_pypath, c_inv_m=c_inv_m, c_run_m=c_run_m, def_inv_eff=def_inv_eff,
        def_run_eff=def_run_eff, def_to=def_to, def_ito=def_ito, queue=queue,
    )
    script_path = batch_dir / "run_batch.sh"
    script_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(script_path, 0o755)
    return script_path
