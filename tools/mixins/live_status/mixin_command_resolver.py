# tools/mixins/live_status/mixin_command_resolver.py
"""[TOOL-DEVEX-09], [TOOL-DEVEX-13], [GLOBAL-ARC-25] & [GLOBAL-ARC-46] Read-only 4-DAG active_dag & make command resolver."""

import configparser, json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from core.utils.utils_dag_routing import get_dag_spec

_TRUTHY_TOKENS = ("true", "1", "yes", "on")
_FULL_STAGE_RANGE: Dict[str, str] = {"iso": "0-100", "overture": "0-60", "exports": "10-40"}


class CommandResolverMixin:
    """[TOOL-DEVEX-09] [TOOL-DEVEX-13] Read-only 4-DAG stages compression, make command reconstruction & active_dag resolver."""

    @staticmethod
    def _pick_param(
        lin_doc: Mapping[str, Any], ini_doc: configparser.RawConfigParser, lin_key: str, *ini_keys: Tuple[str, str]
    ) -> str:
        """Resolves parameter with precedence lineage_manifest.json > *_override.ini > settings.ini."""
        raw = lin_doc.get(lin_key) if lin_key else None
        if isinstance(raw, list):
            return ",".join(str(x).strip() for x in raw if str(x).strip())
        val = str(raw or "")
        if not val:
            for sec, opt in ini_keys:
                if ini_doc.has_option(sec, opt) and ini_doc[sec][opt]:
                    val = ini_doc[sec][opt]
                    break
        return val.strip().strip('"').strip("'")

    @staticmethod
    def format_stages_spec(
        dag_name: str, active_stages: Sequence[str], config: Mapping[str, Any]
    ) -> Tuple[str, Dict[str, int]]:
        """Compresses active stage IDs into canonical Makefile stages spec and returns (stages_spec, stage_indices)."""
        dag_norm = str(dag_name).strip().lower()
        exec_order = list(get_dag_spec(config, dag_norm)["execution_order"])
        stage_indices: Dict[str, int] = {str(s["id"]).strip().lower(): int(s["idx"]) for s in exec_order if str(s["id"]).strip()}
        all_idxs: List[int] = [int(s["idx"]) for s in exec_order]
        wanted = {str(s).strip().lower() for s in active_stages if str(s).strip()}
        active_idxs: List[int] = [int(s["idx"]) for s in exec_order if str(s["id"]).strip().lower() in wanted] or list(all_idxs)

        if not active_idxs:
            stages_spec = ""
        elif active_idxs == all_idxs and dag_norm in _FULL_STAGE_RANGE:
            stages_spec = _FULL_STAGE_RANGE[dag_norm]
        elif len(active_idxs) == 1:
            stages_spec = str(active_idxs[0])
        elif len(active_idxs) >= 3 and all_idxs[all_idxs.index(active_idxs[0]) : all_idxs.index(active_idxs[-1]) + 1] == active_idxs:
            stages_spec = f"{active_idxs[0]}-{active_idxs[-1]}"
        else:
            stages_spec = ",".join(str(i) for i in active_idxs)
        return stages_spec, stage_indices

    @staticmethod
    def resolve_capsule_make_command(
        run_dir: Path, dag_name: str, active_stages: Sequence[str], config: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Reconstructs the exact 4-DAG Makefile activation + execution command from read-only capsule metadata."""
        dag_norm = str(dag_name).strip().lower()
        prefix = str(get_dag_spec(config, dag_norm)["prefix"]).strip()

        lin_doc: Dict[str, Any] = {}
        lin_path = run_dir / "lineage_manifest.json"
        if lin_path.is_file():
            try:
                loaded_lin = json.loads(lin_path.read_text(encoding="utf-8"))
                if isinstance(loaded_lin, dict):
                    lin_doc = loaded_lin
            except (OSError, json.JSONDecodeError, ValueError):
                lin_doc = {}

        ini_doc = configparser.RawConfigParser()
        ini_candidates: List[Path] = [run_dir / "settings.ini"] if (run_dir / "settings.ini").is_file() else []
        if run_dir.is_dir():
            override_files = sorted(run_dir.glob(f"{prefix}_*_override.ini"))
            if override_files:
                ini_candidates.append(override_files[-1])
        for ini_p in ini_candidates:
            try:
                ini_doc.read(ini_p, encoding="utf-8")
            except (OSError, configparser.Error):
                pass

        pick = CommandResolverMixin._pick_param
        release = pick(lin_doc, ini_doc, "overture_release", ("overture_fetch_raw", "candidate_release"), ("global", "overture_release"))
        dataset = pick(lin_doc, ini_doc, "overture_dataset", ("overture_fetch_raw", "candidate_dataset"), ("global", "overture_source_dataset"))
        toi = pick(lin_doc, ini_doc, "active_toi", ("global", "active_toi"))
        profile = pick(lin_doc, ini_doc, "profile", ("global", "active_gtfs_profile"))
        drop_date = pick(lin_doc, ini_doc, "drop_date", ("global", "active_infra_drop"), ("global", "osm_release"))
        lean_mode = pick({}, ini_doc, "", ("overture_fetch_raw", "lean_mode")).lower() in _TRUTHY_TOKENS
        pinned_baseline_run = pick(lin_doc, ini_doc, "pinned_baseline_run", ("global", "pinned_baseline_run"))
        pinned_graph_hash = pick(lin_doc, ini_doc, "pinned_graph_hash", ("global", "pinned_graph_hash"))
        pinned_res6_scope = pick(lin_doc, ini_doc, "pinned_res6_scope", ("global", "pinned_res6_scope"))
        parent_iso_run = pick(lin_doc, ini_doc, "parent_iso_run_id", ("exp_build_canonical_packs", "parent_iso_run"), ("global", "parent_iso_run"))

        stages_spec, stage_indices = CommandResolverMixin.format_stages_spec(dag_norm, active_stages, config)
        norm_active = [str(s).strip().lower() for s in active_stages if str(s).strip()]

        if dag_norm == "overture":
            parts: List[str] = [f'make overture-activate stages="{stages_spec}"']
            parts.extend(f'{k}="{v}"' for k, v in (("release", release), ("dataset", dataset)) if v)
            if norm_active and "overture_fetch_raw" not in norm_active:
                parts.append("skip_schema_check=1")
            if lean_mode:
                parts.append("lean=1")
            make_command = " ".join(parts) + " && make overture"
        elif dag_norm in ("infra", "iso"):
            act_tgt, run_tgt = ("infra-activate", "infra") if dag_norm == "infra" else ("iso-activate", "etl")
            kv_pairs = (
                (("drop", drop_date), ("toi", toi), ("dataset", dataset), ("release", release), ("profile", profile))
                if dag_norm == "infra"
                else (("release", release), ("dataset", dataset), ("toi", toi), ("profile", profile))
            ) + (("baseline_run", pinned_baseline_run), ("graph_hash", pinned_graph_hash), ("res6_scope", pinned_res6_scope))
            parts = [f'make {act_tgt} stages="{stages_spec}"', *(f'{k}="{v}"' for k, v in kv_pairs if v)]
            make_command = " ".join(parts) + f" && make {run_tgt}"
        elif dag_norm == "exports":
            parts = [f'make exp-activate stages="{stages_spec}"', *([f'parent_run="{parent_iso_run}"'] if parent_iso_run else [])]
            make_command = " ".join(parts) + " && make exports"
        else:
            make_command = ""

        return {
            "stages_spec": stages_spec, "stage_indices": stage_indices, "drop_date": drop_date,
            "parent_iso_run": parent_iso_run, "lean_mode": lean_mode,
            "pinned_baseline_run": pinned_baseline_run, "pinned_graph_hash": pinned_graph_hash,
            "pinned_res6_scope": pinned_res6_scope, "make_command": make_command,
        }

    @staticmethod
    def resolve_active_dag_and_command(
        etl_info: Optional[Mapping[str, Any]], batch_info: Mapping[str, Any]
    ) -> Tuple[Optional[str], str]:
        """Resolves root-level (active_dag, make_command) with fallback to batch.launch_command when no ETL is active."""
        active_dag: Optional[str] = None
        etl_cmd = ""
        if etl_info is not None:
            active_dag = str(etl_info.get("dag_name") or "").strip().lower() or None
            etl_cmd = str(etl_info.get("make_command") or "").strip()
        batch_cmd = str(batch_info.get("launch_command") or "").strip() if batch_info.get("found") else ""
        return active_dag, (etl_cmd or batch_cmd)
