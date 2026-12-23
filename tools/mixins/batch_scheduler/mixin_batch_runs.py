# tools/mixins/batch_scheduler/mixin_batch_runs.py

import configparser, csv, json, os, re, shlex
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from config.settings import CONFIG
from core.utils.utils_dag_routing import get_dag_spec, infer_run_dag, iter_dag_run_dirs, resolve_run_dir
from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import VALID_EFFORT_LEVELS, _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin

TARGET_RUNS_START_MARKER = "<!-- >>> [TARGET_RUNS_START] -->"
TARGET_RUNS_END_MARKER = "<!-- <<< [TARGET_RUNS_END] -->"
_DAG_TRIPLET_RE = re.compile(r"^[A-Z][A-Z0-9]*_[0-9]{8}T?[0-9]{6}_([^_]+)_(.+)$")
_DUAL_SENTINELS: Tuple[str, str] = ("brussels_ring2_res6", "westhoek_rural_ring1_res6")
_CORRIDOR_FULL_TOI = "benelux_fr_de"


class BatchRunsMixin:
    """[TOOL-DEVEX-04], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] Orthogonal target run resolution, triplet extraction, draft hydration, and batch script renderer mixin."""

    @staticmethod
    def extract_run_triplet(run_dir: Path, root_dir: Path = Path(".")) -> Tuple[str, str, str]:
        release, dataset, toi = "", "", ""
        csv_p = root_dir / "config/csv/perimeters_toi_cfg.csv"; csv_p = csv_p if csv_p.is_file() else Path("config/csv/perimeters_toi_cfg.csv")
        csv_slugs: Set[str] = {r["toi_slug"].strip() for r in csv.DictReader(ln for ln in csv_p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")) if r["toi_slug"] and r["toi_slug"].strip()} if csv_p.is_file() else set()
        if m := _DAG_TRIPLET_RE.match(run_dir.name):
            release, rem = m.group(1).strip(), m.group(2).strip()
            known_tois: Set[str] = set(csv_slugs)
            for cand_ini in (root_dir / "config/ini/global_routing_cube.ini", root_dir / "config/ini/global_crossborder_perimeters.ini", run_dir / "settings.ini"):
                if cand_ini.is_file():
                    known_tois.update(re.findall(r"^\s*toi_([a-z0-9_]+)\s*=", cand_ini.read_text(encoding="utf-8", errors="replace"), re.MULTILINE))
            for k_toi in sorted(known_tois, key=len, reverse=True):
                if rem.endswith(f"_{k_toi}") and len(rem) > len(k_toi) + 1:
                    dataset, toi = rem[: -(len(k_toi) + 1)], k_toi
                    break
            else:
                parts = rem.split("_")
                if len(parts) % 2 == 0 and parts[: len(parts) // 2] == parts[len(parts) // 2 :]:
                    dataset = toi = "_".join(parts[: len(parts) // 2])
                elif "_" in rem:
                    dataset, toi = rem.rsplit("_", 1)
        if (ini_p := run_dir / "settings.ini").is_file():
            cp = configparser.ConfigParser(); cp.read(ini_p, encoding="utf-8")
            for sec in ("global", "ingest_overture_transit"):
                if cp.has_option(sec, "overture_release"):
                    ini_rel = cp[sec]["overture_release"].strip()
                    if ini_rel and not (ini_rel.lower() == "active" and release and release.lower() != "active"): release = ini_rel
                if cp.has_option(sec, "overture_source_dataset") and cp[sec]["overture_source_dataset"].strip(): dataset = cp[sec]["overture_source_dataset"].strip()
            if cp.has_option("global", "active_toi") and cp["global"]["active_toi"].strip(): toi = cp["global"]["active_toi"].strip()
        g_cp: Optional[configparser.ConfigParser] = None
        if (not release or release.lower() == "active" or not toi or not dataset) and (g_ini := root_dir / "config/ini/global_routing_cube.ini").is_file():
            g_cp = configparser.ConfigParser(); g_cp.read(g_ini, encoding="utf-8")
        if not release or release.lower() == "active":
            raw_lmp = g_cp["global"]["overture_manifest_path"].strip().strip('"').strip("'") if (g_cp is not None and g_cp.has_option("global", "overture_manifest_path")) else ""
            loc_mp = (Path(raw_lmp) if Path(raw_lmp).is_absolute() else root_dir / raw_lmp) if raw_lmp else (root_dir / "data/in/overture/manifests/overture_manifest.json")
            c_mp = str(CONFIG["global.overture_manifest_path"]).strip().strip('"').strip("'") if "global.overture_manifest_path" in CONFIG else ""
            c_bd = str(CONFIG["global.overture_base_dir"]).strip().strip('"').strip("'") if "global.overture_base_dir" in CONFIG else ""
            cands: List[Tuple[str, Union[str, Path, None]]] = [("man", loc_mp), ("sym", root_dir / "data/in/overture/active"), ("str", g_cp["global"]["overture_release"].strip().strip('"').strip("'") if (g_cp is not None and g_cp.has_option("global", "overture_release")) else ""), ("str", str(CONFIG["global.overture_release"]).strip().strip('"').strip("'") if "global.overture_release" in CONFIG else ""), ("man", Path(c_mp) if c_mp else None), ("sym", Path(c_bd) / "active" if c_bd else None)]
            for kind, val in cands:
                cand_rel = val if (kind == "str" and isinstance(val, str)) else ""
                if kind == "man" and isinstance(val, Path) and val.is_file():
                    try: mdoc = json.loads(val.read_text(encoding="utf-8")); cand_rel = str(mdoc.get("active_release", "")).strip() if isinstance(mdoc, dict) else ""
                    except (OSError, json.JSONDecodeError): cand_rel = ""
                elif kind == "sym" and isinstance(val, Path) and val.is_symlink() and val.resolve().is_dir(): cand_rel = val.resolve().name.strip()
                if cand_rel and cand_rel.lower() != "active": release = cand_rel; break
        if not toi or not dataset:
            cfg_toi = g_cp["global"]["active_toi"].strip() if (g_cp is not None and g_cp.has_option("global", "active_toi")) else ""
            cfg_ds = g_cp["global"]["overture_source_dataset"].strip() if (g_cp is not None and g_cp.has_option("global", "overture_source_dataset")) else ""
            if not cfg_toi and "global.active_toi" in CONFIG: cfg_toi = str(CONFIG["global.active_toi"]).strip()
            cfg_toi = cfg_toi or next(iter(sorted(csv_slugs)), "")
            if not cfg_ds and "global.overture_source_dataset" in CONFIG: cfg_ds = str(CONFIG["global.overture_source_dataset"]).strip()
            toi, dataset = toi or cfg_toi, dataset or cfg_ds or (toi or cfg_toi)
        return release or "active", dataset, toi

    def resolve_target_runs(self: Any, runs_str: Optional[str] = None) -> List[Dict[str, str]]:
        runs_base, cfg = self.root_dir / "data/runs", getattr(self, "config", None) or CONFIG
        resolved_dirs: List[Path] = []
        seen: Set[str] = set()
        if runs_str is not None and runs_str.strip():
            tokens = [t.strip().rstrip("/") for t in runs_str.split(",") if t.strip()]
            if not tokens: raise ValueError("[TOOL-DEVEX-04] --runs must specify at least one valid registered DAG run directory.")
            for tok in tokens:
                try: matched = resolve_run_dir(cfg, run_override=tok, runs_base_dir=runs_base, root_dir=self.root_dir)
                except FileNotFoundError as exc: raise ValueError(f"[TOOL-DEVEX-04] Target run '{tok}' not found in {runs_base.as_posix()}.") from exc
                if infer_run_dag(cfg, matched.name) is None: raise ValueError(f"[TOOL-DEVEX-04] Target run '{tok}' does not match any registered DAG prefix.")
                if matched.name not in seen: seen.add(matched.name); resolved_dirs.append(matched)
        elif runs_base.is_dir():
            default_dag = str(get_dag_spec(cfg)["name"])
            default_runs = iter_dag_run_dirs(cfg, runs_base_dir=runs_base, dag_name=default_dag)
            resolved_dirs = default_runs[:1] if default_runs else iter_dag_run_dirs(cfg, runs_base_dir=runs_base)[:1]
        root_res = self.root_dir.resolve()
        target_runs: List[Dict[str, str]] = []
        for r_dir in resolved_dirs:
            rel, ds, toi = self.extract_run_triplet(r_dir, self.root_dir)
            r_res = r_dir.resolve()
            rel_dir = r_res.relative_to(root_res).as_posix() if r_res.is_relative_to(root_res) else r_dir.as_posix()
            target_runs.append({"run_id": r_dir.name, "run_dir": rel_dir, "release": rel, "dataset": ds, "toi": toi})
        return target_runs

    @staticmethod
    def hydrate_draft_target_runs(raw_md: str, target_runs: List[Dict[str, str]], root_dir: Path = Path("."), target_spec: Optional[Dict[str, Any]] = None) -> str:
        is_write = bool(_MODE_WRITE_RE.search(raw_md))
        is_ro_plan = (not is_write) and bool(_MODE_RO_PLAN_RE.search(raw_md))
        is_ro_pure = (not is_write) and (not is_ro_plan) and bool(_MODE_RO_PURE_RE.search(raw_md))
        lines: List[str] = [TARGET_RUNS_START_MARKER]
        if target_spec is not None and not bool(target_spec["supports_etl_replay"]):
            t_name, t_rel, t_qa, t_smoke = str(target_spec["name"]), str(target_spec["root_rel"]), str(target_spec["qa_command"]), str(target_spec["smoke_command"] or "").strip()
            qa_str = f"`{t_qa}` && `{t_smoke}`" if t_smoke else f"`{t_qa}`"
            lines.extend([f"- Cible module `{t_name}` (`{t_rel}`) — périmètre `MODULE_ONLY` (`target_runs: []`, 0 rejeu ETL pipeline `geo-etl`).", f"- Validation QA cible : {qa_str} | Garde confinement Git : `python3 tools/batch_scheduler.py check-scope --target {t_name}`."])
            if is_ro_pure: lines.append("- Mode `READ_ONLY` (0 mutation Git, inspection lecture seule uniquement).")
            elif is_ro_plan: lines.append("- Mode `READ_ONLY_PLAN` (0 mutation Git ; propager `MODULE_ONLY` / `requires_etl_replay: false` et la commande QA cible dans `AUTO_PLAN_MANIFEST`).")
        elif target_runs:
            for r in target_runs:
                lines.append(f"- `{r['run_id']}` (`{r['run_dir']}`) -> triplet `release={r['release']} dataset={r['dataset']} toi={r['toi']}` | Inspection : `make capsule-inspect run={r['run_id']}`")
            if is_ro_pure:
                lines.append("- Mode `READ_ONLY` (0 mutation Git, rejeu ETL sauté légitimement — inspection lecture seule uniquement).")
            else:
                triplets: List[Tuple[str, str, str]] = list(dict.fromkeys((r["release"], r["dataset"], s_toi) for r in target_runs for s_toi in (_DUAL_SENTINELS if r["toi"] == _CORRIDOR_FULL_TOI else (r["toi"],))))
                replay_cmds = " ; ".join(f'`make iso-activate stages="0-100" release={rel} dataset={ds} toi={toi} && make etl`' for rel, ds, toi in triplets)
                cmp_cmds = " ; ".join(f"`make capsule-inspect run=<new_run_id> compare={r['run_id']}` (`Delta_Rows = +0`)" for r in target_runs)
                matrix_hint = "- Matrice de rejeu proportionnelle par DAG (`[TOOL-DEVEX-17]`) : `DEVEX_ONLY` -> `0` ETL (`make check-q`) ; `EXPORTS` -> `make exp-activate && make exports` / `make exp-docs` ; `INFRA`/`OVERTURE`/`ISO` -> double sentinelle `brussels_ring2_res6` + `westhoek_rural_ring1_res6` (`0` cross-DAG ; `benelux_fr_de` réservé benchmarks/scale-up/releases)."
                if is_ro_plan:
                    lines.append(f"- Commandes de rejeu/comparaison à propager dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST` ; ne pas exécuter en phase `READ_ONLY_PLAN`) : {replay_cmds} | {cmp_cmds}")
                    lines.append(matrix_hint)
                else:
                    lines.append(f"- Rejeu iso-périmètre obligatoire (phase `run`, si code pipeline modifié) : {replay_cmds}")
                    lines.append(f"- Comparaison anti-régression obligatoire (phase `run`) : {cmp_cmds}")
                    lines.append(matrix_hint)
        elif is_ro_pure:
            lines.append("- Aucun run `data/runs/<dag>/<RUN_ID>/` de référence détecté (`target_runs: []`). Mode `READ_ONLY` (0 mutation Git, rejeu ETL sauté légitimement).")
        elif is_ro_plan:
            lines.append("- Aucun run `data/runs/<dag>/<RUN_ID>/` de référence détecté (`target_runs: []`). Mode `READ_ONLY_PLAN` (0 mutation Git, 0 ETL en phase parent ; propager la matrice DAG `[TOOL-DEVEX-17]` dans `validation_cmd` : `DEVEX_ONLY` -> `0` ETL `make check-q`, pipeline -> double sentinelle `brussels_ring2_res6` / `westhoek_rural_ring1_res6`).")
        else:
            _, fb_ds, fb_toi = BatchRunsMixin.extract_run_triplet(root_dir / "__no_run__", root_dir)
            fb_tois = _DUAL_SENTINELS if fb_toi == _CORRIDOR_FULL_TOI else (fb_toi,)
            fb_cmds = " ; ".join(f'`make iso-activate stages="0-100" toi={t} dataset={fb_ds} && make etl`' for t in fb_tois)
            lines.append(f"- Aucun run `data/runs/<dag>/<RUN_ID>/` de référence détecté (`target_runs: []`). Repli smoke-run par défaut (résolu depuis `config/ini/global_routing_cube.ini` / `config/csv/perimeters_toi_cfg.csv`, si code pipeline modifié) : {fb_cmds} suivi de `make capsule-inspect`.")
        lines.append(TARGET_RUNS_END_MARKER)
        block = "\n".join(lines)
        if TARGET_RUNS_START_MARKER in raw_md and TARGET_RUNS_END_MARKER in raw_md:
            s_idx = raw_md.index(TARGET_RUNS_START_MARKER)
            return raw_md[:s_idx] + block + raw_md[raw_md.index(TARGET_RUNS_END_MARKER, s_idx) + len(TARGET_RUNS_END_MARKER):]
        return raw_md.rstrip() + "\n\n## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)\n" + block + "\n"

    def render_run_batch_script(self: Any, batch_dir: Path, version: str, queue: List[Tuple[str, str, str, Path]], model: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, timeout: Optional[float] = None, idle_timeout: Optional[float] = None, target_spec: Optional[Dict[str, Any]] = None) -> Path:
        t_spec = target_spec if target_spec is not None else self.resolve_target_spec(self.root_dir)
        t_name, t_root_rel, t_root_dir = str(t_spec["name"]), str(t_spec["root_rel"]), Path(t_spec["root_dir"]).resolve().as_posix()
        t_docker, t_qa_cmd, t_smoke_cmd = str(t_spec["docker_container"] or "").strip(), str(t_spec["qa_command"]).strip(), str(t_spec["smoke_command"] or "").strip()
        c_inv_m, c_inv_e, c_run_m, c_run_e = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
        exp_eff = (effort or "").strip().lower() if (effort and effort.strip()) else ""
        def_inv_eff = exp_eff or (c_inv_e if c_inv_m.rsplit("-", 1)[-1].lower() not in VALID_EFFORT_LEVELS else "")
        def_run_eff = exp_eff or (c_run_e if c_run_m.rsplit("-", 1)[-1].lower() not in VALID_EFFORT_LEVELS else "")
        def_to = "" if timeout is None else str(AgySettingsMixin.resolve_batch_timeout("max", override=timeout))
        def_ito = "" if idle_timeout is None else str(AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout))
        root_pos, batch_id, clean_ver, build_id = self.root_dir.resolve().as_posix(), batch_dir.name, version.lstrip("v"), self.resolve_lot_build_id(batch_dir)
        batch_pos, ssot_pos = f"data/batches/{batch_id}", (self.ssot_dir.resolve().as_posix() if getattr(self, "ssot_dir", None) is not None else "")
        closure_py = r'import sys; from pathlib import Path; from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _AUTO_CONT_BLOCK_RE; from tools.mixins.batch_scheduler.mixin_agy_pty_filter import _CLOSURE_FRAG_RE; sd=Path(sys.argv[1]); lf=sys.argv[2] if len(sys.argv)>2 else "run_thinking.log"; rep=(sd/"final_report.md").read_text(encoding="utf-8",errors="replace").strip() if (sd/"final_report.md").is_file() else ""; raw=(sd/lf).read_text(encoding="utf-8",errors="replace") if (sd/lf).is_file() else ""; body=raw.split("=================================\n",1)[1] if "=================================\n" in raw else raw; body=body.rsplit("--- [USAGE FIN] ---",1)[0] if "--- [USAGE FIN] ---" in body else body; body="\n".join(l for l in body.splitlines() if not l.lstrip().startswith("=== [TÉLÉMÉTRIE FIN] END=")); eff=_AUTO_CONT_BLOCK_RE.sub("",body); ok=bool(rep) and ("=== RAPPORT DE CLÔTURE ===" in eff or "[TÉLÉMÉTRIE FIN]" in eff or any(_CLOSURE_FRAG_RE.match(l.strip()) for l in eff.splitlines())); sys.exit(0 if ok else 1)'
        lines = [
            "#!/usr/bin/env bash", "set -euo pipefail", "trap '' HUP PIPE", "unset MAKEFLAGS MFLAGS MAKEOVERRIDES MAKELEVEL lot ids timeout idle_timeout target",
            f'ROOT_DIR="{root_pos}" ; BATCH_DIR="{batch_pos}" ; BATCH_ID="{batch_id}" ; VERSION="{clean_ver}" ; BUILD_ID="{build_id}" ; BUILD_ID="${{BATCH_BUILD_ID:-${{BUILD_ID}}}}" ; export GEO_ETL_BUILD_ID="${{BUILD_ID}}" ; export GEO_ETL_BATCH_ID="${{BATCH_ID}}" ; export TZ="Europe/Brussels"',
            f'TARGET_NAME={shlex.quote(t_name)} ; TARGET_ROOT_REL={shlex.quote(t_root_rel)} ; TARGET_ROOT_DIR={shlex.quote(t_root_dir)} ; TARGET_DOCKER_CONTAINER={shlex.quote(t_docker)} ; TARGET_QA_CMD={shlex.quote(t_qa_cmd)} ; TARGET_SMOKE_CMD={shlex.quote(t_smoke_cmd)}',
            f'BATCH_INV_MODEL="${{BATCH_INV_MODEL:-${{BATCH_MODEL:-{c_inv_m}}}}}" ; BATCH_RUN_MODEL="${{BATCH_RUN_MODEL:-${{BATCH_MODEL:-{c_run_m}}}}}" ; BATCH_MODEL="${{BATCH_MODEL:-{c_inv_m}}}"',
            f'BATCH_INV_EFFORT="${{BATCH_INV_EFFORT-${{BATCH_EFFORT:-{def_inv_eff}}}}}" ; BATCH_RUN_EFFORT="${{BATCH_RUN_EFFORT-${{BATCH_EFFORT:-{def_run_eff}}}}}" ; BATCH_EFFORT="${{BATCH_EFFORT:-{def_inv_eff}}}" ; BATCH_RESUME="${{BATCH_RESUME:-0}}" ; BATCH_REINV="${{BATCH_REINV:-0}}"',
            f'BATCH_TIMEOUT="${{BATCH_TIMEOUT:-{def_to}}}" ; BATCH_IDLE_TIMEOUT="${{BATCH_IDLE_TIMEOUT:-{def_ito}}}" ; BATCH_SSOT_DIR="${{BATCH_SSOT_DIR:-${{GEO_ETL_SSOT_DIR:-{ssot_pos}}}}}"',
            'cd "${ROOT_DIR}" && mkdir -p "${ROOT_DIR}/data/batches"', 'echo "$$" > "${BATCH_DIR}/batch.pid"',
            'if [ "${BATCH_SUPERVISED:-0}" != "1" ]; then echo "$$" > "${ROOT_DIR}/data/batches/batch_active.pid"; fi',
            'trap \'pkill -P $$ 2>/dev/null || true; rm -f "${BATCH_DIR}/batch.pid"; if [ "${BATCH_SUPERVISED:-0}" != "1" ]; then rm -f "${ROOT_DIR}/data/batches/batch_active.pid"; fi\' EXIT',
            'if [ -n "${TARGET_DOCKER_CONTAINER}" ]; then if [ "$(docker inspect -f \'{{.State.Running}}\' "${TARGET_DOCKER_CONTAINER}" 2>/dev/null || true)" != "true" ]; then echo "❌ [TOOL-DEVEX-07] Fail-Fast: Target Docker container \'${TARGET_DOCKER_CONTAINER}\' is not running."; exit 1; fi; fi',
            "run_step() {",
            '  local SEQ="$1" SOURCE_ID="$2" SLUG="$3" STEP_STATUS COMMIT_SHA COMMIT_MSG MOD_QA_CMD="" IS_READ_ONLY=0 IS_READ_ONLY_PLAN=0 STEP_MODE="WRITE_COMMIT" STEP_RC=0 ; export STEP_DIR="${BATCH_DIR}/$1__$2_$3" ; local -a INV_EFFORT_ARGS=() RUN_EFFORT_ARGS=() TIMEOUT_ARGS=() SSOT_ARGS=() TARGET_ARGS=()',
            '  if [ -n "${BATCH_INV_EFFORT}" ]; then INV_EFFORT_ARGS=(--effort "${BATCH_INV_EFFORT}"); fi ; if [ -n "${BATCH_RUN_EFFORT}" ]; then RUN_EFFORT_ARGS=(--effort "${BATCH_RUN_EFFORT}"); fi',
            '  if [ -n "${BATCH_TIMEOUT}" ]; then TIMEOUT_ARGS+=(--timeout "${BATCH_TIMEOUT}"); fi ; if [ -n "${BATCH_IDLE_TIMEOUT}" ]; then TIMEOUT_ARGS+=(--idle-timeout "${BATCH_IDLE_TIMEOUT}"); fi ; if [ -n "${BATCH_SSOT_DIR}" ]; then SSOT_ARGS=(--ssot-dir "${BATCH_SSOT_DIR}"); export GEO_ETL_SSOT_DIR="${BATCH_SSOT_DIR}"; fi',
            '  if [ "${TARGET_NAME}" != "geo-etl" ]; then TARGET_ARGS=(--root-dir "${TARGET_ROOT_DIR}" --orchestrator-root "${ROOT_DIR}" --qa-cmd "${TARGET_QA_CMD}"); if [ -n "${TARGET_DOCKER_CONTAINER}" ]; then TARGET_ARGS+=(--docker-container "${TARGET_DOCKER_CONTAINER}"); fi; fi',
            '  STEP_STATUS=$(python3 -c "import pyarrow.parquet as pq; rows = pq.read_table(\'${BATCH_DIR}/batch_state.parquet\').to_pylist(); print(next((r[\'status\'] for r in rows if r[\'seq\'] == \'${SEQ}\'), \'PENDING\'))")',
            '  if [ "${BATCH_RESUME}" = "1" ] && [ "${STEP_STATUS}" = "DONE" ]; then echo "⏭️ [SKIP DONE] ${SEQ}__${SOURCE_ID}_${SLUG}"; return 0; fi',
            '  if [ "${TARGET_NAME}" = "geo-etl" ]; then if [ ! -s tmp/repo_tree.txt ]; then make tree; fi && cp tmp/repo_tree.txt "${STEP_DIR}/repo_tree.txt"; else python3 -c "import sys; from pathlib import Path; from tools.export_codebase import sync_repo_tree; sync_repo_tree(Path(sys.argv[1]), version=\'ssot\')" "${TARGET_ROOT_DIR}" && cp "${TARGET_ROOT_DIR}/tmp/repo_tree.txt" "${STEP_DIR}/repo_tree.txt"; fi',
            '  if ! grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*WRITE_COMMIT\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then if grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY_PLAN\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then IS_READ_ONLY=1; IS_READ_ONLY_PLAN=1; STEP_MODE="READ_ONLY_PLAN"; elif grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then IS_READ_ONLY=1; STEP_MODE="READ_ONLY"; fi; fi',
            '  if [ "${IS_READ_ONLY}" = "1" ]; then',
            '    : > "${STEP_DIR}/inv_thinking.log" && : > "${STEP_DIR}/inv_raw.log" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && rm -f "${STEP_DIR}/final_report.md" "${STEP_DIR}/audit_report.md" && python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_INV',
            f'    STEP_RC=0 ; if ! {{ env -u MAKEFLAGS -u MFLAGS python3 tools/agy_run.py inv --om "${{SLUG}}" --draft-file "${{STEP_DIR}}/draft.md" --prompt-file "${{STEP_DIR}}/prompt_initio.txt" --report-file "${{STEP_DIR}}/final_report.md" --log-file "${{STEP_DIR}}/inv_thinking.log" --raw-log-file "${{STEP_DIR}}/inv_raw.log" --inv-model "${{BATCH_INV_MODEL}}" --model "${{BATCH_INV_MODEL}}" ${{INV_EFFORT_ARGS[@]+"${{INV_EFFORT_ARGS[@]}}"}} ${{TIMEOUT_ARGS[@]+"${{TIMEOUT_ARGS[@]}}"}} ${{SSOT_ARGS[@]+"${{SSOT_ARGS[@]}}"}} ${{TARGET_ARGS[@]+"${{TARGET_ARGS[@]}}"}} || {{ STEP_RC=$?; false; }}; }} || [ ! -s "${{STEP_DIR}}/final_report.md" ] || ! python3 -c \'{closure_py}\' "${{STEP_DIR}}" "inv_thinking.log"; then',
            '      if [ "${STEP_RC}" -eq 0 ]; then STEP_RC=1; fi ; if ! python3 tools/batch_scheduler.py heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase run --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
            "    fi", '    echo "⏭️ [SKIP RUN MONOPHASE] ${SEQ}__${SOURCE_ID}_${SLUG} (MODE: ${STEP_MODE})"', "  else",
            '    if [ "${BATCH_RESUME}" = "1" ] && [ "${BATCH_REINV}" != "1" ] && python3 -c "import sys; from pathlib import Path; from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import AgyPromptContractMixin; sys.exit(0 if AgyPromptContractMixin.has_custom_mission_brief(Path(\'${STEP_DIR}/prompt_initio.txt\')) else 1)"; then',
            '      echo "⏭️ [REUSE BRIEF] ${STEP_DIR}/prompt_initio.txt"', "    else",
            '      : > "${STEP_DIR}/inv_thinking.log" && : > "${STEP_DIR}/inv_raw.log" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && rm -f "${STEP_DIR}/final_report.md" "${STEP_DIR}/audit_report.md" && python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_INV',
            '      if ! env -u MAKEFLAGS -u MFLAGS python3 tools/agy_run.py inv --om "${SLUG}" --draft-file "${STEP_DIR}/draft.md" --prompt-file "${STEP_DIR}/prompt_initio.txt" --log-file "${STEP_DIR}/inv_thinking.log" --raw-log-file "${STEP_DIR}/inv_raw.log" --inv-model "${BATCH_INV_MODEL}" --model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"} ${TIMEOUT_ARGS[@]+"${TIMEOUT_ARGS[@]}"} ${SSOT_ARGS[@]+"${SSOT_ARGS[@]}"} ${TARGET_ARGS[@]+"${TARGET_ARGS[@]}"} || ! python3 -c "import sys; from pathlib import Path; from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import AgyPromptContractMixin; sys.exit(0 if AgyPromptContractMixin.has_custom_mission_brief(Path(\'${STEP_DIR}/prompt_initio.txt\')) else 1)"; then',
            '        python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1', "      fi", "    fi",
            '    if [ "${IS_READ_ONLY}" = "0" ] && ! grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*WRITE_COMMIT\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then if grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY_PLAN\\b\' "${STEP_DIR}/prompt_initio.txt" 2>/dev/null; then IS_READ_ONLY=1; IS_READ_ONLY_PLAN=1; STEP_MODE="READ_ONLY_PLAN"; elif grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY\\b\' "${STEP_DIR}/prompt_initio.txt" 2>/dev/null; then IS_READ_ONLY=1; STEP_MODE="READ_ONLY"; fi; fi',
            '    rm -f "${STEP_DIR}/final_report.md" "${STEP_DIR}/audit_report.md" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_RUN',
            f'    STEP_RC=0 ; if ! {{ env -u MAKEFLAGS -u MFLAGS python3 tools/agy_run.py run --om "${{SLUG}}" --prompt-file "${{STEP_DIR}}/prompt_initio.txt" --report-file "${{STEP_DIR}}/final_report.md" --log-file "${{STEP_DIR}}/run_thinking.log" --raw-log-file "${{STEP_DIR}}/run_raw.log" --run-model "${{BATCH_RUN_MODEL}}" --model "${{BATCH_RUN_MODEL}}" ${{RUN_EFFORT_ARGS[@]+"${{RUN_EFFORT_ARGS[@]}}"}} ${{TIMEOUT_ARGS[@]+"${{TIMEOUT_ARGS[@]}}"}} ${{SSOT_ARGS[@]+"${{SSOT_ARGS[@]}}"}} ${{TARGET_ARGS[@]+"${{TARGET_ARGS[@]}}"}} || {{ STEP_RC=$?; false; }}; }} || [ ! -s "${{STEP_DIR}}/final_report.md" ] || ! python3 -c \'{closure_py}\' "${{STEP_DIR}}"; then',
            '      if [ "${STEP_RC}" -eq 0 ]; then STEP_RC=1; fi ; if ! python3 tools/batch_scheduler.py heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase run --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_RUN_MODEL}" ${RUN_EFFORT_ARGS[@]+"${RUN_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
            "    fi", "  fi", '  if [ "${IS_READ_ONLY}" = "1" ]; then',
            '    if [ -n "$(git status --porcelain)" ]; then echo "❌ [TOOL-DEVEX-04] Fail-Fast: READ_ONLY mission mutated workspace:"; git status --porcelain; python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1; fi',
            '    if [ "${IS_READ_ONLY_PLAN}" = "1" ]; then COMMIT_SHA="READ_ONLY_PLAN"; else COMMIT_SHA="READ_ONLY"; fi', "  else", '    if [ -n "$(git status --porcelain)" ]; then', '      STEP_RC=0', '      if [ "${TARGET_NAME}" = "geo-etl" ]; then',
            '        if python3 tools/check_qa.py --check-stamp; then echo "⏭️ [SKIP QA STAMP] Valid 4/4 OK QA stamp — skipping redundant post-run make check-q"; else (python3 tools/sync_headers.py && make tree && make check-q) || STEP_RC=$?; fi',
            "      else", '        MOD_QA_CMD="${TARGET_QA_CMD}"; if [ -n "${TARGET_SMOKE_CMD}" ]; then MOD_QA_CMD="${MOD_QA_CMD} && ${TARGET_SMOKE_CMD}"; fi',
            '        if [ -n "${TARGET_DOCKER_CONTAINER}" ]; then python3 -c "import sys; from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin; r=AgyDockerExecMixin.run_container_command(sys.argv[1], sys.argv[2], workdir=\'/app\'); sys.stdout.write(r.stdout); sys.stderr.write(r.stderr); sys.exit(r.returncode)" "${TARGET_DOCKER_CONTAINER}" "${MOD_QA_CMD}" || STEP_RC=$?; else python3 -c "import subprocess, sys; from pathlib import Path; from tools.agy_run import build_isolated_agy_env; r=subprocess.run([\'sh\', \'-c\', sys.argv[2]], cwd=sys.argv[1], env=build_isolated_agy_env(root_dir=Path(sys.argv[1])), check=False); sys.exit(r.returncode)" "${TARGET_ROOT_DIR}" "${MOD_QA_CMD}" || STEP_RC=$?; fi',
            "      fi",
            '      if [ "${STEP_RC}" -ne 0 ] && ! python3 tools/batch_scheduler.py heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase qa --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_RUN_MODEL}" ${RUN_EFFORT_ARGS[@]+"${RUN_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
            '      if ! python3 tools/batch_scheduler.py check-scope --target "${TARGET_NAME}"; then python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1; fi',
            '      COMMIT_MSG=$(python3 tools/batch_scheduler.py format-commit --batch-dir "${BATCH_DIR}" --slug "${SLUG}") && git add -A && git commit -m "${COMMIT_MSG}" && COMMIT_SHA=$(git rev-parse --short HEAD)',
            '    else echo "⏭️ [SKIP QA] Clean Git tree (NO_CHANGES) — skipping redundant post-run make check-q"; COMMIT_SHA="NO_CHANGES"; fi', "  fi",
            '  python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status DONE --exit-code 0 --commit-sha "${COMMIT_SHA}"',
            '  if [ "${IS_READ_ONLY}" = "1" ]; then STEP_RC=0; python3 tools/batch_spawn_plan.py --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --report-file "${STEP_DIR}/final_report.md" || STEP_RC=$?; if [ "${STEP_RC}" -ne 0 ] && ! python3 tools/batch_scheduler.py heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase spawn --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then python3 tools/batch_scheduler.py update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi; fi',
            "}",
            *[f'run_step "{seq}" "{src_id}" "{slug}"' for seq, src_id, slug, _ in queue],
        ]
        script_path = batch_dir / "run_batch.sh"
        script_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.chmod(script_path, 0o755)
        return script_path
