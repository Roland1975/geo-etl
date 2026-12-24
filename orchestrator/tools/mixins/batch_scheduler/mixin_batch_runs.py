# tools/mixins/batch_scheduler/mixin_batch_runs.py
"""[ORCH-BATCH-01] Declarative target run discovery, triplet extraction, draft hydration, and batch script renderer."""

import configparser, csv, json, re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from tools.batch_runs_script_renderer import write_run_batch_script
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
        toi_csv_rel, cube_ini_rel = str(rdp.get("perimeters_toi_csv") or _DEFAULT_DISCOVERY_PATHS["perimeters_toi_csv"]), str(rdp.get("routing_cube_ini") or _DEFAULT_DISCOVERY_PATHS["routing_cube_ini"])
        xb_ini_rel, manifest_rel = str(rdp.get("crossborder_perimeters_ini") or _DEFAULT_DISCOVERY_PATHS["crossborder_perimeters_ini"]), str(rdp.get("overture_manifest_json") or _DEFAULT_DISCOVERY_PATHS["overture_manifest_json"])
        csv_p = root_dir / toi_csv_rel
        csv_slugs: Set[str] = ({r["toi_slug"].strip() for r in csv.DictReader(ln for ln in csv_p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")) if r.get("toi_slug") and r["toi_slug"].strip()} if csv_p.is_file() else set())
        if m := _DAG_TRIPLET_RE.match(run_dir.name):
            release, rem, known_tois = m.group(1).strip(), m.group(2).strip(), set(csv_slugs)
            for cand_ini in (root_dir / cube_ini_rel, root_dir / xb_ini_rel, run_dir / "settings.ini"):
                if cand_ini.is_file(): known_tois.update(re.findall(r"^\s*toi_([a-z0-9_]+)\s*=", cand_ini.read_text(encoding="utf-8", errors="replace"), re.MULTILINE))
            for k_toi in sorted(known_tois, key=len, reverse=True):
                if rem.endswith(f"_{k_toi}") and len(rem) > len(k_toi) + 1:
                    dataset, toi = rem[: -(len(k_toi) + 1)], k_toi
                    break
            else:
                parts = rem.split("_")
                if len(parts) % 2 == 0 and parts[: len(parts) // 2] == parts[len(parts) // 2 :]: dataset = toi = "_".join(parts[: len(parts) // 2])
                elif "_" in rem: dataset, toi = rem.rsplit("_", 1)
        if (ini_p := run_dir / "settings.ini").is_file():
            cp = configparser.ConfigParser()
            cp.read(ini_p, encoding="utf-8")
            for sec in ("global", "ingest_overture_transit"):
                if cp.has_option(sec, "overture_release") and (ini_rel := cp[sec]["overture_release"].strip()) and not (ini_rel.lower() == "active" and release and release.lower() != "active"): release = ini_rel
                if cp.has_option(sec, "overture_source_dataset") and cp[sec]["overture_source_dataset"].strip(): dataset = cp[sec]["overture_source_dataset"].strip()
            if cp.has_option("global", "active_toi") and cp["global"]["active_toi"].strip(): toi = cp["global"]["active_toi"].strip()
        g_cp: Optional[configparser.ConfigParser] = None
        if (not release or release.lower() == "active" or not toi or not dataset) and (g_ini := root_dir / cube_ini_rel).is_file():
            g_cp = configparser.ConfigParser()
            g_cp.read(g_ini, encoding="utf-8")
        if not release or release.lower() == "active":
            raw_lmp = g_cp["global"]["overture_manifest_path"].strip().strip('"').strip("'") if (g_cp is not None and g_cp.has_option("global", "overture_manifest_path")) else ""
            loc_mp = (Path(raw_lmp) if Path(raw_lmp).is_absolute() else root_dir / raw_lmp) if raw_lmp else (root_dir / manifest_rel)
            cands: List[Tuple[str, Union[str, Path, None]]] = [("man", loc_mp), ("sym", root_dir / "data/in/overture/active"), ("str", g_cp["global"]["overture_release"].strip().strip('"').strip("'") if (g_cp is not None and g_cp.has_option("global", "overture_release")) else "")]
            for kind, val in cands:
                cand_rel = val if (kind == "str" and isinstance(val, str)) else ""
                if kind == "man" and isinstance(val, Path) and val.is_file():
                    try:
                        mdoc = json.loads(val.read_text(encoding="utf-8"))
                        cand_rel = str(mdoc.get("active_release", "")).strip() if isinstance(mdoc, dict) else ""
                    except (OSError, json.JSONDecodeError): cand_rel = ""
                elif kind == "sym" and isinstance(val, Path) and val.is_symlink() and val.resolve().is_dir(): cand_rel = val.resolve().name.strip()
                if cand_rel and cand_rel.lower() != "active":
                    release = cand_rel
                    break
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
        resolved_dirs: List[Path] = []
        seen: Set[str] = set()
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
                if matched.name not in seen:
                    seen.add(matched.name)
                    resolved_dirs.append(matched)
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
            rel, ds, toi = self.extract_run_triplet(r_dir, t_root, target_spec=t_spec)
            r_res = r_dir.resolve()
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
        lines.append(TARGET_RUNS_END_MARKER)
        block = "\n".join(lines)
        if TARGET_RUNS_START_MARKER in raw_md and TARGET_RUNS_END_MARKER in raw_md:
            si = raw_md.index(TARGET_RUNS_START_MARKER)
            return raw_md[:si] + block + raw_md[raw_md.index(TARGET_RUNS_END_MARKER, si) + len(TARGET_RUNS_END_MARKER):]
        return raw_md.rstrip() + "\n\n## Target Runs & Iso-Perimeter Replay (`[ORCH-BATCH-01]`)\n" + block + "\n"

    def render_run_batch_script(self: Any, batch_dir: Path, version: str, queue: List[Tuple[str, str, str, Path]], model: Optional[str] = None, effort: Optional[str] = None, inv_model: Optional[str] = None, run_model: Optional[str] = None, timeout: Optional[float] = None, idle_timeout: Optional[float] = None, target_spec: Optional[Dict[str, Any]] = None) -> Path:
        """[ORCH-BATCH-01] Renders isolated multi-target run_batch.sh with HEAD_BEFORE 5A guard and CLI hooks."""
        repo_root, orch_root = getattr(self, "repo_root", self.root_dir), getattr(self, "orchestrator_root", self.root_dir)
        t_spec = target_spec if target_spec is not None else self.resolve_target_spec(repo_root, orchestrator_root=orch_root)
        t_pypath = (repo_root / t_spec["pythonpath_rel"]).resolve().as_posix()
        c_inv_m, c_inv_e, c_run_m, c_run_e = AgySettingsMixin.resolve_phase_models(model, inv_model, run_model, effort)
        exp_eff = (effort or "").strip().lower() if (effort and effort.strip()) else ""
        def_inv_eff = exp_eff or (c_inv_e if c_inv_m.rsplit("-", 1)[-1].lower() not in VALID_EFFORT_LEVELS else "")
        def_run_eff = exp_eff or (c_run_e if c_run_m.rsplit("-", 1)[-1].lower() not in VALID_EFFORT_LEVELS else "")
        def_to = "" if timeout is None else str(AgySettingsMixin.resolve_batch_timeout("max", override=timeout))
        def_ito = "" if idle_timeout is None else str(AgySettingsMixin.resolve_batch_timeout("idle", override=idle_timeout))
        ssot_pos = self.ssot_dir.resolve().as_posix() if getattr(self, "ssot_dir", None) is not None else ""
        return write_run_batch_script(batch_dir, clean_ver=version.lstrip("v"), build_id=self.resolve_lot_build_id(batch_dir), orch_pos=orch_root.resolve().as_posix(), root_pos=repo_root.resolve().as_posix(), batch_pos=f"data/batches/{batch_dir.name}", ssot_pos=ssot_pos, t_spec=t_spec, t_pypath=t_pypath, c_inv_m=c_inv_m, c_run_m=c_run_m, def_inv_eff=def_inv_eff, def_run_eff=def_run_eff, def_to=def_to, def_ito=def_ito, queue=queue)
