# tools/mixins/batch_scheduler/mixin_batch_runs.py
"""[ORCH-BATCH-01] Declarative target run discovery, triplet extraction, draft hydration, and batch script renderer."""

import configparser, csv, json, os, re, shlex
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import VALID_EFFORT_LEVELS, _MODE_RO_PLAN_RE, _MODE_RO_PURE_RE, _MODE_WRITE_RE
from tools.mixins.batch_scheduler.mixin_agy_settings import AgySettingsMixin
from tools.mixins.batch_scheduler.mixin_batch_target_scope import BatchTargetScopeMixin

TARGET_RUNS_START_MARKER = "<!-- >>> [TARGET_RUNS_START] -->"
TARGET_RUNS_END_MARKER = "<!-- <<< [TARGET_RUNS_END] -->"
_DAG_TRIPLET_RE = re.compile(r"^[A-Z][A-Z0-9]*_[0-9]{8}T?[0-9]{6}_([^_]+)_(.+)$")
_DUAL_SENTINELS: Tuple[str, str] = ("brussels_ring2_res6", "westhoek_rural_ring1_res6")
_CORRIDOR_FULL_TOI = "benelux_fr_de"
_DEFAULT_DISCOVERY_PATHS: Dict[str, str] = {
    "perimeters_toi_csv": "config/csv/perimeters_toi_cfg.csv", "routing_cube_ini": "config/ini/global_routing_cube.ini",
    "crossborder_perimeters_ini": "config/ini/global_crossborder_perimeters.ini", "overture_manifest_json": "data/in/overture/manifests/overture_manifest.json",
}


class BatchRunsMixin:
    """[ORCH-BATCH-01] Orthogonal target run resolution, triplet extraction, draft hydration, and run_batch.sh renderer."""

    @staticmethod
    def extract_run_triplet(run_dir: Path, root_dir: Path = Path("."), target_spec: Optional[Dict[str, Any]] = None) -> Tuple[str, str, str]:
        """[ORCH-BATCH-01] Extracts (release, dataset, toi) using filesystem discovery paths from replay_policy."""
        release, dataset, toi = "", "", ""
        rp = target_spec["replay_policy"] if (isinstance(target_spec, dict) and isinstance(target_spec.get("replay_policy"), dict)) else {}
        rdp = rp["run_discovery_paths"] if isinstance(rp.get("run_discovery_paths"), dict) else {}
        toi_csv_rel = str(rdp.get("perimeters_toi_csv") or _DEFAULT_DISCOVERY_PATHS["perimeters_toi_csv"])
        cube_ini_rel = str(rdp.get("routing_cube_ini") or _DEFAULT_DISCOVERY_PATHS["routing_cube_ini"])
        xb_ini_rel = str(rdp.get("crossborder_perimeters_ini") or _DEFAULT_DISCOVERY_PATHS["crossborder_perimeters_ini"])
        manifest_rel = str(rdp.get("overture_manifest_json") or _DEFAULT_DISCOVERY_PATHS["overture_manifest_json"])
        csv_p = root_dir / toi_csv_rel
        csv_slugs: Set[str] = ({r["toi_slug"].strip() for r in csv.DictReader(ln for ln in csv_p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")) if r.get("toi_slug") and r["toi_slug"].strip()} if csv_p.is_file() else set())
        if m := _DAG_TRIPLET_RE.match(run_dir.name):
            release, rem, known_tois = m.group(1).strip(), m.group(2).strip(), set(csv_slugs)
            for cand_ini in (root_dir / cube_ini_rel, root_dir / xb_ini_rel, run_dir / "settings.ini"):
                if cand_ini.is_file(): known_tois.update(re.findall(r"^\s*toi_([a-z0-9_]+)\s*=", cand_ini.read_text(encoding="utf-8", errors="replace"), re.MULTILINE))
            for k_toi in sorted(known_tois, key=len, reverse=True):
                if rem.endswith(f"_{k_toi}") and len(rem) > len(k_toi) + 1:
                    dataset, toi = rem[: -(len(k_toi) + 1)], k_toi; break
            else:
                parts = rem.split("_")
                if len(parts) % 2 == 0 and parts[: len(parts) // 2] == parts[len(parts) // 2 :]: dataset = toi = "_".join(parts[: len(parts) // 2])
                elif "_" in rem: dataset, toi = rem.rsplit("_", 1)
        if (ini_p := run_dir / "settings.ini").is_file():
            cp = configparser.ConfigParser(); cp.read(ini_p, encoding="utf-8")
            for sec in ("global", "ingest_overture_transit"):
                if cp.has_option(sec, "overture_release") and (ini_rel := cp[sec]["overture_release"].strip()) and not (ini_rel.lower() == "active" and release and release.lower() != "active"): release = ini_rel
                if cp.has_option(sec, "overture_source_dataset") and cp[sec]["overture_source_dataset"].strip(): dataset = cp[sec]["overture_source_dataset"].strip()
            if cp.has_option("global", "active_toi") and cp["global"]["active_toi"].strip(): toi = cp["global"]["active_toi"].strip()
        g_cp: Optional[configparser.ConfigParser] = None
        if (not release or release.lower() == "active" or not toi or not dataset) and (g_ini := root_dir / cube_ini_rel).is_file():
            g_cp = configparser.ConfigParser(); g_cp.read(g_ini, encoding="utf-8")
        if not release or release.lower() == "active":
            raw_lmp = g_cp["global"]["overture_manifest_path"].strip().strip('"').strip("'") if (g_cp is not None and g_cp.has_option("global", "overture_manifest_path")) else ""
            loc_mp = (Path(raw_lmp) if Path(raw_lmp).is_absolute() else root_dir / raw_lmp) if raw_lmp else (root_dir / manifest_rel)
            cands: List[Tuple[str, Union[str, Path, None]]] = [("man", loc_mp), ("sym", root_dir / "data/in/overture/active"), ("str", g_cp["global"]["overture_release"].strip().strip('"').strip("'") if (g_cp is not None and g_cp.has_option("global", "overture_release")) else "")]
            for kind, val in cands:
                cand_rel = val if (kind == "str" and isinstance(val, str)) else ""
                if kind == "man" and isinstance(val, Path) and val.is_file():
                    try: mdoc = json.loads(val.read_text(encoding="utf-8")); cand_rel = str(mdoc.get("active_release", "")).strip() if isinstance(mdoc, dict) else ""
                    except (OSError, json.JSONDecodeError): cand_rel = ""
                elif kind == "sym" and isinstance(val, Path) and val.is_symlink() and val.resolve().is_dir(): cand_rel = val.resolve().name.strip()
                if cand_rel and cand_rel.lower() != "active": release = cand_rel; break
        if not toi or not dataset:
            def_toi = (g_cp["global"]["active_toi"].strip() if (g_cp is not None and g_cp.has_option("global", "active_toi")) else "") or next(iter(sorted(csv_slugs)), "")
            def_ds = g_cp["global"]["overture_source_dataset"].strip() if (g_cp is not None and g_cp.has_option("global", "overture_source_dataset")) else ""
            toi, dataset = toi or def_toi, dataset or def_ds or (toi or def_toi)
        return release or "active", dataset, toi

    def resolve_target_runs(self: Any, runs_str: Optional[str] = None, target_spec: Optional[Dict[str, Any]] = None) -> List[Dict[str, str]]:
        """[ORCH-BATCH-01] Resolves data/runs/<dag>/<RUN_ID> and flat runs with dual-layout anti-collision guard."""
        repo_root, orch_root = getattr(self, "repo_root", self.root_dir), getattr(self, "orchestrator_root", self.root_dir)
        catalog = BatchTargetScopeMixin.load_workspace_targets(repo_root, orchestrator_root=orch_root)
        prefixes = tuple(str(p).strip().upper() for p in catalog["batch_dir_prefixes"] if str(p).strip())
        t_spec = target_spec if target_spec is not None else self.resolve_target_spec(repo_root, orchestrator_root=orch_root)
        t_root, runs_base = Path(t_spec["root_dir"]), repo_root / "data/runs"
        rp = t_spec["replay_policy"] if isinstance(t_spec.get("replay_policy"), dict) else {}
        dag_names = tuple(dict.fromkeys(["iso", *(str(d).strip().lower() for d in (rp.get("dags") or {}).keys()), *(p.lower() for p in prefixes)]))
        has_pfx: Any = lambda nm: any(nm.upper().startswith(f"{pfx}_") for pfx in prefixes)
        resolved_dirs: List[Path] = []; seen: Set[str] = set()
        if runs_str is not None and runs_str.strip():
            tokens = [t.strip().rstrip("/") for t in runs_str.split(",") if t.strip()]
            if not tokens: raise ValueError("[ORCH-BATCH-01] --runs must specify at least one valid registered DAG run directory.")
            for tok in tokens:
                tok_p, cands_raw = Path(tok), []
                if tok_p.is_absolute() and tok_p.is_dir(): cands_raw.append(tok_p)
                else:
                    if (c_rel := repo_root / tok).is_dir() and c_rel != repo_root: cands_raw.append(c_rel)
                    if (c_flat := runs_base / tok).is_dir(): cands_raw.append(c_flat)
                    if runs_base.is_dir():
                        cands_raw.extend(c_nest for sub in sorted(runs_base.iterdir()) if sub.is_dir() and sub.name.lower() in dag_names and (c_nest := sub / tok_p.name).is_dir())
                uniq = list({c.resolve(): c for c in cands_raw}.values())
                if not uniq: raise ValueError(f"[ORCH-BATCH-01] Target run '{tok}' not found in {runs_base.as_posix()}.")
                if len(uniq) > 1: raise ValueError(f"[ORCH-BATCH-01] Dual-layout collision for target run '{tok}': {[u.as_posix() for u in uniq]}.")
                matched = uniq[0]
                if not has_pfx(matched.name): raise ValueError(f"[ORCH-BATCH-01] Target run '{tok}' does not match any registered DAG prefix {prefixes}.")
                if matched.name not in seen: seen.add(matched.name); resolved_dirs.append(matched)
        elif runs_base.is_dir():
            by_name: Dict[str, List[Path]] = {}
            for d in sorted(runs_base.iterdir()):
                if d.is_dir() and has_pfx(d.name): by_name.setdefault(d.name, []).append(d)
                elif d.is_dir() and d.name.lower() in dag_names:
                    for sub_r in sorted(d.iterdir()):
                        if sub_r.is_dir() and has_pfx(sub_r.name): by_name.setdefault(sub_r.name, []).append(sub_r)
            for rname, rpaths in by_name.items():
                if len({p.resolve() for p in rpaths}) > 1: raise ValueError(f"[ORCH-BATCH-01] Dual-layout run collision detected for '{rname}': {[p.as_posix() for p in rpaths]}.")
            all_runs = [paths[0] for paths in by_name.values()]
            iso_runs = sorted([p for p in all_runs if p.parent.name.lower() == "iso" or p.name.upper().startswith("ISO_")], key=lambda p: p.name, reverse=True)
            resolved_dirs = iso_runs[:1] if iso_runs else sorted(all_runs, key=lambda p: p.name, reverse=True)[:1]
        root_res, target_runs = repo_root.resolve(), []
        for r_dir in resolved_dirs:
            rel, ds, toi = self.extract_run_triplet(r_dir, t_root, target_spec=t_spec); r_res = r_dir.resolve()
            rel_dir = r_res.relative_to(root_res).as_posix() if r_res.is_relative_to(root_res) else r_dir.as_posix()
            target_runs.append({"run_id": r_dir.name, "run_dir": rel_dir, "release": rel, "dataset": ds, "toi": toi})
        return target_runs

    @staticmethod
    def hydrate_draft_target_runs(raw_md: str, target_runs: List[Dict[str, str]], root_dir: Path = Path("."), target_spec: Optional[Dict[str, Any]] = None) -> str:
        """[ORCH-BATCH-01] Hydrates mission draft.md with target run guidance driven by replay_policy."""
        is_write = bool(_MODE_WRITE_RE.search(raw_md))
        is_ro_plan = (not is_write) and bool(_MODE_RO_PLAN_RE.search(raw_md))
        is_ro_pure = (not is_write) and (not is_ro_plan) and bool(_MODE_RO_PURE_RE.search(raw_md))
        rp = target_spec["replay_policy"] if (isinstance(target_spec, dict) and isinstance(target_spec.get("replay_policy"), dict)) else {}
        dual_s = tuple(str(s) for s in rp["dual_sentinels"]) if rp.get("dual_sentinels") else _DUAL_SENTINELS
        full_toi = str(rp["corridor_full_toi"]) if rp.get("corridor_full_toi") else _CORRIDOR_FULL_TOI
        lines: List[str] = [TARGET_RUNS_START_MARKER]
        if target_spec is not None and not bool(target_spec["supports_etl_replay"]):
            t_name, t_rel, t_qa, t_smoke = str(target_spec["name"]), str(target_spec["root_rel"]), str(target_spec["qa_command"]), str(target_spec["smoke_command"] or "").strip()
            qa_str = f"`{t_qa}` && `{t_smoke}`" if t_smoke else f"`{t_qa}`"
            lines.extend([f"- Target module `{t_name}` (`{t_rel}`) — `MODULE_ONLY` scope (`target_runs: []`, 0 ETL replay).", f"- Target QA validation: {qa_str} | Git scope guard: `python3 tools/batch_scheduler.py check-scope --target {t_name}`."])
            if is_ro_pure: lines.append("- Mode `READ_ONLY` (0 Git mutations, read-only inspection only).")
            elif is_ro_plan: lines.append("- Mode `READ_ONLY_PLAN` (0 Git mutations; propagate `MODULE_ONLY` / `requires_etl_replay: false` and target QA command in `AUTO_PLAN_MANIFEST`).")
        elif target_runs:
            lines.extend(f"- `{r['run_id']}` (`{r['run_dir']}`) -> triplet `release={r['release']} dataset={r['dataset']} toi={r['toi']}` | Inspection: `make capsule-inspect run={r['run_id']}`" for r in target_runs)
            if is_ro_pure: lines.append("- Mode `READ_ONLY` (0 Git mutations, ETL replay skipped — read-only inspection only).")
            else:
                triplets: List[Tuple[str, str, str]] = list(dict.fromkeys((r["release"], r["dataset"], s_toi) for r in target_runs for s_toi in (dual_s if r["toi"] == full_toi else (r["toi"],))))
                replay_cmds = " ; ".join(f'`make iso-activate stages="0-100" release={rel} dataset={ds} toi={toi} && make etl`' for rel, ds, toi in triplets)
                cmp_cmds = " ; ".join(f"`make capsule-inspect run=<new_run_id> compare={r['run_id']}` (`Delta_Rows = +0`)" for r in target_runs)
                matrix_hint = f"- Proportional DAG replay matrix (`[ORCH-BATCH-01]`): `DEVEX_ONLY` -> `0` ETL (`make check-q`); `EXPORTS` -> `make exp-activate && make exports` / `make exp-docs`; `INFRA`/`OVERTURE`/`ISO` -> dual sentinels `{' + '.join(dual_s)}` (`{full_toi}` reserved for scale-up/releases)."
                lines.extend([f"- Replay/comparison commands to propagate into `WRITE_COMMIT` child `validation_cmd` (`AUTO_PLAN_MANIFEST`): {replay_cmds} | {cmp_cmds}", matrix_hint] if is_ro_plan else [f"- Mandatory iso-perimeter replay (`run` phase, if pipeline code changed): {replay_cmds}", f"- Mandatory anti-regression comparison (`run` phase): {cmp_cmds}", matrix_hint])
        elif is_ro_pure: lines.append("- No reference `data/runs/<dag>/<RUN_ID>/` detected (`target_runs: []`). Mode `READ_ONLY` (0 Git mutations).")
        elif is_ro_plan: lines.append(f"- No reference `data/runs/<dag>/<RUN_ID>/` detected (`target_runs: []`). Mode `READ_ONLY_PLAN` (propagate DAG matrix in `validation_cmd`: `DEVEX_ONLY` -> `make check-q`, pipeline -> `{' / '.join(dual_s)}`).")
        else:
            _, fb_ds, fb_toi = BatchRunsMixin.extract_run_triplet(root_dir / "__no_run__", root_dir, target_spec=target_spec)
            fb_cmds = " ; ".join(f'`make iso-activate stages="0-100" toi={t} dataset={fb_ds} && make etl`' for t in (dual_s if fb_toi == full_toi else (fb_toi,)))
            lines.append(f"- No reference `data/runs/<dag>/<RUN_ID>/` detected (`target_runs: []`). Default smoke-run fallback (if pipeline code changed): {fb_cmds} followed by `make capsule-inspect`.")
        lines.append(TARGET_RUNS_END_MARKER); block = "\n".join(lines)
        if TARGET_RUNS_START_MARKER in raw_md and TARGET_RUNS_END_MARKER in raw_md:
            si = raw_md.index(TARGET_RUNS_START_MARKER)
            return raw_md[:si] + block + raw_md[raw_md.index(TARGET_RUNS_END_MARKER, si) + len(TARGET_RUNS_END_MARKER):]
        return raw_md.rstrip() + "\n\n## Target Runs & Iso-Perimeter Replay (`[ORCH-BATCH-01]`)\n" + block + "\n"

    def render_run_batch_script(self: Any, batch_dir: Path, version: str, queue: List[Tuple[str, str, str, Path]], model: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, timeout: Optional[float] = None, idle_timeout: Optional[float] = None, target_spec: Optional[Dict[str, Any]] = None) -> Path:
        """[ORCH-BATCH-01] Renders isolated multi-target run_batch.sh with HEAD_BEFORE 5A guard and CLI hooks."""
        repo_root, orch_root = getattr(self, "repo_root", self.root_dir), getattr(self, "orchestrator_root", self.root_dir)
        t_spec = target_spec if target_spec is not None else self.resolve_target_spec(repo_root, orchestrator_root=orch_root)
        t_name, t_root_rel, t_root_dir = str(t_spec["name"]), str(t_spec["root_rel"]), Path(t_spec["root_dir"]).resolve().as_posix()
        t_pypath = (repo_root / t_spec["pythonpath_rel"]).resolve().as_posix()
        t_docker, t_qa_cmd, t_qa_stamp = str(t_spec["docker_container"] or "").strip(), str(t_spec["qa_command"]).strip(), str(t_spec["qa_stamp_command"] or "").strip()
        t_smoke_cmd, t_tree_cmd, t_hdr_cmd = str(t_spec["smoke_command"] or "").strip(), str(t_spec["tree_command"] or "").strip(), str(t_spec["sync_headers_command"] or "").strip()
        c_inv_m, c_inv_e, c_run_m, c_run_e = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
        exp_eff = (effort or "").strip().lower() if (effort and effort.strip()) else ""
        def_inv_eff = exp_eff or (c_inv_e if c_inv_m.rsplit("-", 1)[-1].lower() not in VALID_EFFORT_LEVELS else "")
        def_run_eff = exp_eff or (c_run_e if c_run_m.rsplit("-", 1)[-1].lower() not in VALID_EFFORT_LEVELS else "")
        def_to = "" if timeout is None else str(AgySettingsMixin.resolve_batch_timeout("max", override=timeout))
        def_ito = "" if idle_timeout is None else str(AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout))
        orch_pos, root_pos, batch_id, clean_ver, build_id = orch_root.resolve().as_posix(), repo_root.resolve().as_posix(), batch_dir.name, version.lstrip("v"), self.resolve_lot_build_id(batch_dir)
        batch_pos, ssot_pos = f"data/batches/{batch_id}", (self.ssot_dir.resolve().as_posix() if getattr(self, "ssot_dir", None) is not None else "")
        closure_py = r'import sys; from pathlib import Path; from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import _AUTO_CONT_BLOCK_RE; from tools.mixins.batch_scheduler.mixin_agy_pty_filter import _CLOSURE_FRAG_RE; sd=Path(sys.argv[1]); lf=sys.argv[2] if len(sys.argv)>2 else "run_thinking.log"; rep=(sd/"final_report.md").read_text(encoding="utf-8",errors="replace").strip() if (sd/"final_report.md").is_file() else ""; raw=(sd/lf).read_text(encoding="utf-8",errors="replace") if (sd/lf).is_file() else ""; body=raw.split("=================================\n",1)[1] if "=================================\n" in raw else raw; body=body.rsplit("--- [USAGE FIN] ---",1)[0] if "--- [USAGE FIN] ---" in body else body; body="\n".join(l for l in body.splitlines() if not l.lstrip().startswith("=== [TÉLÉMÉTRIE FIN] END=")); eff=_AUTO_CONT_BLOCK_RE.sub("",body); ok=bool(rep) and ("=== RAPPORT DE CLÔTURE ===" in eff or "[TÉLÉMÉTRIE FIN]" in eff or any(_CLOSURE_FRAG_RE.match(l.strip()) for l in eff.splitlines())); sys.exit(0 if ok else 1)'
        lines = [
            "#!/usr/bin/env bash", "set -euo pipefail", "trap '' HUP PIPE", "unset MAKEFLAGS MFLAGS MAKEOVERRIDES MAKELEVEL lot ids timeout idle_timeout target om_targets",
            f'ORCH_ROOT={shlex.quote(orch_pos)} ; ROOT_DIR={shlex.quote(root_pos)} ; BATCH_DIR="{batch_pos}" ; BATCH_ID="{batch_id}" ; VERSION="{clean_ver}" ; BUILD_ID="{build_id}" ; BUILD_ID="${{BATCH_BUILD_ID:-${{BUILD_ID}}}}" ; export GEO_ETL_BUILD_ID="${{BUILD_ID}}" ; export GEO_ETL_BATCH_ID="${{BATCH_ID}}" ; export TZ="Europe/Brussels"',
            f'TARGET_NAME={shlex.quote(t_name)} ; TARGET_ROOT_REL={shlex.quote(t_root_rel)} ; TARGET_ROOT_DIR={shlex.quote(t_root_dir)} ; TARGET_PYTHONPATH_DIR={shlex.quote(t_pypath)} ; TARGET_DOCKER_CONTAINER={shlex.quote(t_docker)} ; TARGET_QA_CMD={shlex.quote(t_qa_cmd)} ; TARGET_QA_STAMP_CMD={shlex.quote(t_qa_stamp)} ; TARGET_SMOKE_CMD={shlex.quote(t_smoke_cmd)} ; TARGET_TREE_CMD={shlex.quote(t_tree_cmd)} ; TARGET_SYNC_HEADERS_CMD={shlex.quote(t_hdr_cmd)}',
            f'BATCH_INV_MODEL="${{BATCH_INV_MODEL:-${{BATCH_MODEL:-{c_inv_m}}}}}" ; BATCH_RUN_MODEL="${{BATCH_RUN_MODEL:-${{BATCH_MODEL:-{c_run_m}}}}}" ; BATCH_MODEL="${{BATCH_MODEL:-{c_inv_m}}}"',
            f'BATCH_INV_EFFORT="${{BATCH_INV_EFFORT-${{BATCH_EFFORT:-{def_inv_eff}}}}}" ; BATCH_RUN_EFFORT="${{BATCH_RUN_EFFORT-${{BATCH_EFFORT:-{def_run_eff}}}}}" ; BATCH_EFFORT="${{BATCH_EFFORT:-{def_inv_eff}}}" ; BATCH_RESUME="${{BATCH_RESUME:-0}}" ; BATCH_REINV="${{BATCH_REINV:-0}}"',
            f'BATCH_TIMEOUT="${{BATCH_TIMEOUT:-{def_to}}}" ; BATCH_IDLE_TIMEOUT="${{BATCH_IDLE_TIMEOUT:-{def_ito}}}" ; BATCH_SSOT_DIR="${{BATCH_SSOT_DIR:-${{GEO_ETL_SSOT_DIR:-{ssot_pos}}}}}"',
            'orch_py() { PYTHONPATH="${ORCH_ROOT}" python3 "$@"; }',
            'sched_cli() { orch_py "${ORCH_ROOT}/tools/batch_scheduler.py" --repo-root "${ROOT_DIR}" --orchestrator-root "${ORCH_ROOT}" "$@"; }',
            'run_target_cmd() { local cmd="$1"; if [ -n "${TARGET_DOCKER_CONTAINER}" ]; then orch_py -c "import sys; from tools.mixins.batch_scheduler.mixin_agy_docker_exec import AgyDockerExecMixin; r=AgyDockerExecMixin.run_container_command(sys.argv[1], sys.argv[2], workdir=\'/app\'); sys.stdout.write(r.stdout); sys.stderr.write(r.stderr); sys.exit(r.returncode)" "${TARGET_DOCKER_CONTAINER}" "${cmd}"; else orch_py -c "import subprocess, sys; from pathlib import Path; from tools.agy_run import build_isolated_agy_env; r=subprocess.run([\'sh\', \'-c\', sys.argv[2]], cwd=sys.argv[1], env=build_isolated_agy_env(root_dir=Path(sys.argv[3])), check=False); sys.exit(r.returncode)" "${TARGET_ROOT_DIR}" "${cmd}" "${TARGET_PYTHONPATH_DIR}"; fi; }',
            'cd "${ROOT_DIR}" && mkdir -p "${ROOT_DIR}/data/batches" && echo "$$" > "${BATCH_DIR}/batch.pid" ; if [ "${BATCH_SUPERVISED:-0}" != "1" ]; then echo "$$" > "${ROOT_DIR}/data/batches/batch_active.pid"; fi',
            'trap \'pkill -P $$ 2>/dev/null || true; rm -f "${BATCH_DIR}/batch.pid"; if [ "${BATCH_SUPERVISED:-0}" != "1" ]; then rm -f "${ROOT_DIR}/data/batches/batch_active.pid"; fi\' EXIT',
            'if [ -n "${TARGET_DOCKER_CONTAINER}" ] && [ "$(docker inspect -f \'{{.State.Running}}\' "${TARGET_DOCKER_CONTAINER}" 2>/dev/null || true)" != "true" ]; then echo "❌ [ORCH-BATCH-01] Fail-Fast: Target Docker container \'${TARGET_DOCKER_CONTAINER}\' is not running."; exit 1; fi',
            "run_step() {",
            '  local SEQ="$1" SOURCE_ID="$2" SLUG="$3" STEP_STATUS COMMIT_SHA COMMIT_MSG FULL_QA_CMD="" HEAD_BEFORE="" HEAD_AFTER="" IS_READ_ONLY=0 IS_READ_ONLY_PLAN=0 STEP_MODE="WRITE_COMMIT" STEP_RC=0 ; export STEP_DIR="${BATCH_DIR}/$1__$2_$3" ; local -a INV_EFFORT_ARGS=() RUN_EFFORT_ARGS=() TIMEOUT_ARGS=() SSOT_ARGS=() TARGET_ARGS=()',
            '  if [ -n "${BATCH_INV_EFFORT}" ]; then INV_EFFORT_ARGS=(--effort "${BATCH_INV_EFFORT}"); fi ; if [ -n "${BATCH_RUN_EFFORT}" ]; then RUN_EFFORT_ARGS=(--effort "${BATCH_RUN_EFFORT}"); fi ; if [ -n "${BATCH_TIMEOUT}" ]; then TIMEOUT_ARGS+=(--timeout "${BATCH_TIMEOUT}"); fi ; if [ -n "${BATCH_IDLE_TIMEOUT}" ]; then TIMEOUT_ARGS+=(--idle-timeout "${BATCH_IDLE_TIMEOUT}"); fi ; if [ -n "${BATCH_SSOT_DIR}" ]; then SSOT_ARGS=(--ssot-dir "${BATCH_SSOT_DIR}"); export GEO_ETL_SSOT_DIR="${BATCH_SSOT_DIR}"; fi',
            '  TARGET_ARGS=(--root-dir "${TARGET_ROOT_DIR}" --orchestrator-root "${ORCH_ROOT}" --qa-cmd "${TARGET_QA_CMD}" --tree-cmd "${TARGET_TREE_CMD}"); if [ -n "${TARGET_DOCKER_CONTAINER}" ]; then TARGET_ARGS+=(--docker-container "${TARGET_DOCKER_CONTAINER}"); fi',
            '  STEP_STATUS=$(orch_py -c "import pyarrow.parquet as pq; rows = pq.read_table(\'${BATCH_DIR}/batch_state.parquet\').to_pylist(); print(next((r[\'status\'] for r in rows if r[\'seq\'] == \'${SEQ}\'), \'PENDING\'))")',
            '  if [ "${BATCH_RESUME}" = "1" ] && [ "${STEP_STATUS}" = "DONE" ]; then echo "⏭️ [SKIP DONE] ${SEQ}__${SOURCE_ID}_${SLUG}"; return 0; fi',
            '  if [ -n "${TARGET_TREE_CMD}" ] && { [ ! -s "${TARGET_ROOT_DIR}/tmp/repo_tree.txt" ] || [ "${TARGET_NAME}" != "geo-etl" ]; }; then run_target_cmd "${TARGET_TREE_CMD}"; fi ; if [ -f "${TARGET_ROOT_DIR}/tmp/repo_tree.txt" ]; then cp "${TARGET_ROOT_DIR}/tmp/repo_tree.txt" "${STEP_DIR}/repo_tree.txt"; fi',
            '  if ! grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*WRITE_COMMIT\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then if grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY_PLAN\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then IS_READ_ONLY=1; IS_READ_ONLY_PLAN=1; STEP_MODE="READ_ONLY_PLAN"; elif grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then IS_READ_ONLY=1; STEP_MODE="READ_ONLY"; fi; fi',
            '  HEAD_BEFORE=$(git rev-parse HEAD 2>/dev/null || true)',
            '  if [ "${IS_READ_ONLY}" = "1" ]; then',
            '    : > "${STEP_DIR}/inv_thinking.log" && : > "${STEP_DIR}/inv_raw.log" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && rm -f "${STEP_DIR}/final_report.md" "${STEP_DIR}/audit_report.md" && sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_INV',
            f'    STEP_RC=0 ; if ! {{ env -u MAKEFLAGS -u MFLAGS orch_py "${{ORCH_ROOT}}/tools/agy_run.py" inv --om "${{SLUG}}" --draft-file "${{STEP_DIR}}/draft.md" --prompt-file "${{STEP_DIR}}/prompt_initio.txt" --report-file "${{STEP_DIR}}/final_report.md" --log-file "${{STEP_DIR}}/inv_thinking.log" --raw-log-file "${{STEP_DIR}}/inv_raw.log" --inv-model "${{BATCH_INV_MODEL}}" --model "${{BATCH_INV_MODEL}}" ${{INV_EFFORT_ARGS[@]+"${{INV_EFFORT_ARGS[@]}}"}} ${{TIMEOUT_ARGS[@]+"${{TIMEOUT_ARGS[@]}}"}} ${{SSOT_ARGS[@]+"${{SSOT_ARGS[@]}}"}} ${{TARGET_ARGS[@]+"${{TARGET_ARGS[@]}}"}} || {{ STEP_RC=$?; false; }}; }} || [ ! -s "${{STEP_DIR}}/final_report.md" ] || ! orch_py -c \'{closure_py}\' "${{STEP_DIR}}" "inv_thinking.log"; then',
            '      if [ "${STEP_RC}" -eq 0 ]; then STEP_RC=1; fi ; if ! sched_cli heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase run --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
            '    fi ; echo "⏭️ [SKIP RUN MONOPHASE] ${SEQ}__${SOURCE_ID}_${SLUG} (MODE: ${STEP_MODE})"', "  else",
            '    if [ "${BATCH_RESUME}" = "1" ] && [ "${BATCH_REINV}" != "1" ] && orch_py -c "import sys; from pathlib import Path; from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import AgyPromptContractMixin; sys.exit(0 if AgyPromptContractMixin.has_custom_mission_brief(Path(\'${STEP_DIR}/prompt_initio.txt\')) else 1)"; then echo "⏭️ [REUSE BRIEF] ${STEP_DIR}/prompt_initio.txt"; else',
            '      : > "${STEP_DIR}/inv_thinking.log" && : > "${STEP_DIR}/inv_raw.log" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && rm -f "${STEP_DIR}/final_report.md" "${STEP_DIR}/audit_report.md" && sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_INV',
            '      if ! env -u MAKEFLAGS -u MFLAGS orch_py "${ORCH_ROOT}/tools/agy_run.py" inv --om "${SLUG}" --draft-file "${STEP_DIR}/draft.md" --prompt-file "${STEP_DIR}/prompt_initio.txt" --log-file "${STEP_DIR}/inv_thinking.log" --raw-log-file "${STEP_DIR}/inv_raw.log" --inv-model "${BATCH_INV_MODEL}" --model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"} ${TIMEOUT_ARGS[@]+"${TIMEOUT_ARGS[@]}"} ${SSOT_ARGS[@]+"${SSOT_ARGS[@]}"} ${TARGET_ARGS[@]+"${TARGET_ARGS[@]}"} || ! orch_py -c "import sys; from pathlib import Path; from tools.mixins.batch_scheduler.mixin_agy_prompt_contract import AgyPromptContractMixin; sys.exit(0 if AgyPromptContractMixin.has_custom_mission_brief(Path(\'${STEP_DIR}/prompt_initio.txt\')) else 1)"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1; fi',
            "    fi",
            '    if [ "${IS_READ_ONLY}" = "0" ] && ! grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*WRITE_COMMIT\\b\' "${STEP_DIR}/draft.md" 2>/dev/null; then if grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY_PLAN\\b\' "${STEP_DIR}/prompt_initio.txt" 2>/dev/null; then IS_READ_ONLY=1; IS_READ_ONLY_PLAN=1; STEP_MODE="READ_ONLY_PLAN"; elif grep -qE \'^[[:space:]]*<!--[[:space:]]*MODE:[[:space:]]*READ_ONLY\\b\' "${STEP_DIR}/prompt_initio.txt" 2>/dev/null; then IS_READ_ONLY=1; STEP_MODE="READ_ONLY"; fi; fi',
            '    rm -f "${STEP_DIR}/final_report.md" "${STEP_DIR}/audit_report.md" && : > "${STEP_DIR}/run_thinking.log" && : > "${STEP_DIR}/run_raw.log" && sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status RUNNING_RUN',
            f'    STEP_RC=0 ; if ! {{ env -u MAKEFLAGS -u MFLAGS orch_py "${{ORCH_ROOT}}/tools/agy_run.py" run --om "${{SLUG}}" --prompt-file "${{STEP_DIR}}/prompt_initio.txt" --report-file "${{STEP_DIR}}/final_report.md" --log-file "${{STEP_DIR}}/run_thinking.log" --raw-log-file "${{STEP_DIR}}/run_raw.log" --run-model "${{BATCH_RUN_MODEL}}" --model "${{BATCH_RUN_MODEL}}" ${{RUN_EFFORT_ARGS[@]+"${{RUN_EFFORT_ARGS[@]}}"}} ${{TIMEOUT_ARGS[@]+"${{TIMEOUT_ARGS[@]}}"}} ${{SSOT_ARGS[@]+"${{SSOT_ARGS[@]}}"}} ${{TARGET_ARGS[@]+"${{TARGET_ARGS[@]}}"}} || {{ STEP_RC=$?; false; }}; }} || [ ! -s "${{STEP_DIR}}/final_report.md" ] || ! orch_py -c \'{closure_py}\' "${{STEP_DIR}}"; then',
            '      if [ "${STEP_RC}" -eq 0 ]; then STEP_RC=1; fi ; if ! sched_cli heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase run --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_RUN_MODEL}" ${RUN_EFFORT_ARGS[@]+"${RUN_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi',
            "    fi", "  fi", '  HEAD_AFTER=$(git rev-parse HEAD 2>/dev/null || true)',
            '  if [ "${IS_READ_ONLY}" = "1" ]; then',
            '    if [ -n "$(git status --porcelain)" ] || [ "${HEAD_AFTER}" != "${HEAD_BEFORE}" ]; then echo "❌ [ORCH-BATCH-01] Fail-Fast: READ_ONLY mission mutated workspace or HEAD (${HEAD_BEFORE} -> ${HEAD_AFTER}):"; git status --porcelain; sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code 1; exit 1; fi',
            '    if [ "${IS_READ_ONLY_PLAN}" = "1" ]; then COMMIT_SHA="READ_ONLY_PLAN"; else COMMIT_SHA="READ_ONLY"; fi',
            "  else",
            '    FULL_QA_CMD=""; if [ -n "${TARGET_SYNC_HEADERS_CMD}" ]; then FULL_QA_CMD="${TARGET_SYNC_HEADERS_CMD}"; fi; if [ -n "${TARGET_TREE_CMD}" ]; then FULL_QA_CMD="${FULL_QA_CMD:+${FULL_QA_CMD} && }${TARGET_TREE_CMD}"; fi; FULL_QA_CMD="${FULL_QA_CMD:+${FULL_QA_CMD} && }${TARGET_QA_CMD}"; if [ -n "${TARGET_SMOKE_CMD}" ]; then FULL_QA_CMD="${FULL_QA_CMD} && ${TARGET_SMOKE_CMD}"; fi',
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
            '    else echo "⏭️ [SKIP QA] Clean Git tree (NO_CHANGES) — skipping redundant post-run QA"; COMMIT_SHA="NO_CHANGES"; fi', "  fi",
            '  sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status DONE --exit-code 0 --commit-sha "${COMMIT_SHA}"',
            '  if [ "${IS_READ_ONLY}" = "1" ]; then STEP_RC=0; orch_py "${ORCH_ROOT}/tools/batch_spawn_plan.py" --repo-root "${ROOT_DIR}" --orchestrator-root "${ORCH_ROOT}" --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --report-file "${STEP_DIR}/final_report.md" || STEP_RC=$?; if [ "${STEP_RC}" -ne 0 ] && ! sched_cli heal --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --slug "${SLUG}" --phase spawn --mode "${STEP_MODE}" --exit-code "${STEP_RC}" --run-model "${BATCH_INV_MODEL}" ${INV_EFFORT_ARGS[@]+"${INV_EFFORT_ARGS[@]}"} --target "${TARGET_NAME}"; then sched_cli update-state --batch-dir "${BATCH_DIR}" --seq "${SEQ}" --status FAILED --exit-code "${STEP_RC}"; exit "${STEP_RC}"; fi; fi',
            "}",
            *[f'run_step "{seq}" "{src_id}" "{slug}"' for seq, src_id, slug, _ in queue],
        ]
        script_path = batch_dir / "run_batch.sh"
        script_path.write_text("\n".join(lines) + "\n", encoding="utf-8"); os.chmod(script_path, 0o755)
        return script_path
