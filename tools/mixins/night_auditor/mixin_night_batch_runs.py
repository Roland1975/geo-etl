# tools/mixins/night_auditor/mixin_night_batch_runs.py
# VERSION ID: 01

import configparser
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple

TARGET_RUNS_START_MARKER = "<!-- >>> [TARGET_RUNS_START] -->"
TARGET_RUNS_END_MARKER = "<!-- <<< [TARGET_RUNS_END] -->"
KNOWN_TOI_SLUGS = ("uccle_churchill", "uccle_commune", "colfontaine_commune", "brussels", "belgium", "hainaut", "namur", "arlon", "leuven")
_ISO_TRIPLET_RE = re.compile(r"^ISO_[0-9]{8}T?[0-9]{6}_([^_]+)_(.+)$")


class NightBatchRunsMixin:
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Orthogonal target run resolution, triplet extraction, and non-destructive draft hydration mixin."""

    @staticmethod
    def extract_run_triplet(run_dir: Path, root_dir: Path = Path(".")) -> Tuple[str, str, str]:
        release, dataset, toi = "2026-10-21.0", "uccle_churchill", "uccle_churchill"
        if m := _ISO_TRIPLET_RE.match(run_dir.name):
            release, rem = m.group(1).strip(), m.group(2).strip()
            known_tois: Set[str] = set(KNOWN_TOI_SLUGS)
            for cand_ini in (root_dir / "config/ini/01_global_routing_cube.ini", run_dir / "settings.ini"):
                if cand_ini.is_file():
                    known_tois.update(
                        re.findall(r"^\s*toi_([a-z0-9_]+)\s*=", cand_ini.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
                    )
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
            cp = configparser.ConfigParser()
            cp.read(ini_p, encoding="utf-8")
            if cp.has_option("ingest_overture_transit", "overture_release") and cp["ingest_overture_transit"]["overture_release"].strip():
                release = cp["ingest_overture_transit"]["overture_release"].strip()
            if cp.has_option("ingest_overture_transit", "overture_source_dataset") and cp["ingest_overture_transit"]["overture_source_dataset"].strip():
                dataset = cp["ingest_overture_transit"]["overture_source_dataset"].strip()
            if cp.has_option("global", "active_toi") and cp["global"]["active_toi"].strip():
                toi = cp["global"]["active_toi"].strip()
        return release, dataset, toi

    def resolve_target_runs(self: Any, runs_str: Optional[str] = None) -> List[Dict[str, str]]:
        runs_base = self.root_dir / "data/runs"
        resolved_dirs: List[Path] = []
        seen: Set[str] = set()
        if runs_str is not None and runs_str.strip():
            tokens = [t.strip().rstrip("/") for t in runs_str.split(",") if t.strip()]
            if not tokens:
                raise ValueError("[TOOL-DEVEX-04] --runs must specify at least one valid ISO_* run directory.")
            for tok in tokens:
                matched: Optional[Path] = None
                for cand in (runs_base / Path(tok).name, self.root_dir / tok, Path(tok)):
                    if cand.is_dir() and cand.name.startswith("ISO_"):
                        matched = cand
                        break
                if matched is None:
                    raise ValueError(f"[TOOL-DEVEX-04] Target run '{tok}' does not match any valid ISO_* directory in {runs_base.as_posix()}.")
                if matched.name not in seen:
                    seen.add(matched.name)
                    resolved_dirs.append(matched)
        elif runs_base.is_dir():
            resolved_dirs = sorted([d for d in runs_base.glob("ISO_*") if d.is_dir()], key=lambda p: p.name, reverse=True)[:1]
        target_runs: List[Dict[str, str]] = []
        for r_dir in resolved_dirs:
            rel, ds, toi = self.extract_run_triplet(r_dir, self.root_dir)
            target_runs.append({"run_id": r_dir.name, "run_dir": f"data/runs/{r_dir.name}", "release": rel, "dataset": ds, "toi": toi})
        return target_runs

    @staticmethod
    def hydrate_draft_target_runs(raw_md: str, target_runs: List[Dict[str, str]]) -> str:
        lines: List[str] = [TARGET_RUNS_START_MARKER]
        if target_runs:
            for r in target_runs:
                lines.append(
                    f"- `{r['run_id']}` (`{r['run_dir']}`) -> triplet `release={r['release']} dataset={r['dataset']} toi={r['toi']}` | Inspection : `make capsule-inspect run={r['run_id']}`"
                )
            triplets: List[Tuple[str, str, str]] = []
            for r in target_runs:
                tr = (r["release"], r["dataset"], r["toi"])
                if tr not in triplets:
                    triplets.append(tr)
            replay_cmds = " ; ".join(f'`make activate aliases="0-100" release={rel} dataset={ds} toi={toi} && make etl`' for rel, ds, toi in triplets)
            cmp_cmds = " ; ".join(f"`make capsule-inspect run=<new_run_id> compare={r['run_id']}` (`Delta_Rows = +0`)" for r in target_runs)
            lines.append(f"- Rejeu iso-périmètre obligatoire (`agy-run`, si code pipeline modifié) : {replay_cmds}")
            lines.append(f"- Comparaison anti-régression obligatoire (`agy-run`) : {cmp_cmds}")
        else:
            lines.append(
                '- Aucun run `data/runs/ISO_*` de référence détecté (`target_runs: []`). Repli smoke-run par défaut (si code pipeline modifié) : `make activate aliases="0-100" toi=uccle_churchill dataset=uccle_churchill && make etl` suivi de `make capsule-inspect`.'
            )
        lines.append(TARGET_RUNS_END_MARKER)
        block = "\n".join(lines)
        if TARGET_RUNS_START_MARKER in raw_md and TARGET_RUNS_END_MARKER in raw_md:
            s_idx = raw_md.index(TARGET_RUNS_START_MARKER)
            e_idx = raw_md.index(TARGET_RUNS_END_MARKER, s_idx) + len(TARGET_RUNS_END_MARKER)
            return raw_md[:s_idx] + block + raw_md[e_idx:]
        return raw_md.rstrip() + "\n\n## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)\n" + block + "\n"
