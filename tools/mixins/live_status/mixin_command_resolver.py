# tools/mixins/live_status/mixin_command_resolver.py
"""[TOOL-DEVEX-09], [TOOL-DEVEX-13], [GLOBAL-ARC-25] & [GLOBAL-ARC-46] Read-only 4-DAG active_dag & make command resolver."""

import configparser
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from core.utils.utils_dag_routing import get_dag_spec

_TRUTHY_TOKENS = ("true", "1", "yes", "on")


class CommandResolverMixin:
    """[TOOL-DEVEX-09] [TOOL-DEVEX-13] Read-only 4-DAG stages compression, make command reconstruction & active_dag resolver."""

    @staticmethod
    def format_stages_spec(
        dag_name: str,
        active_stages: Sequence[str],
        config: Mapping[str, Any],
    ) -> Tuple[str, Dict[str, int]]:
        """Compresses active stage IDs into canonical Makefile stages spec and returns (stages_spec, stage_indices)."""
        dag_norm = str(dag_name).strip().lower()
        exec_order = list(get_dag_spec(config, dag_norm)["execution_order"])
        stage_indices: Dict[str, int] = {
            str(s["id"]).strip().lower(): int(s["idx"])
            for s in exec_order
            if str(s["id"]).strip()
        }
        all_idxs: List[int] = [int(s["idx"]) for s in exec_order]
        wanted = {str(s).strip().lower() for s in active_stages if str(s).strip()}
        active_idxs: List[int] = [
            int(s["idx"])
            for s in exec_order
            if str(s["id"]).strip().lower() in wanted
        ] or list(all_idxs)

        if not active_idxs:
            stages_spec = ""
        elif active_idxs == all_idxs and dag_norm == "iso":
            stages_spec = "0-100"
        elif active_idxs == all_idxs and dag_norm == "overture":
            stages_spec = "0-60"
        elif active_idxs == all_idxs and dag_norm == "exports":
            stages_spec = "10-40"
        elif len(active_idxs) == 1:
            stages_spec = str(active_idxs[0])
        elif (
            len(active_idxs) >= 3
            and all_idxs[all_idxs.index(active_idxs[0]) : all_idxs.index(active_idxs[-1]) + 1] == active_idxs
        ):
            stages_spec = f"{active_idxs[0]}-{active_idxs[-1]}"
        else:
            stages_spec = ",".join(str(i) for i in active_idxs)
        return stages_spec, stage_indices

    @staticmethod
    def resolve_capsule_make_command(
        run_dir: Path,
        dag_name: str,
        active_stages: Sequence[str],
        config: Mapping[str, Any],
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
        ini_candidates: List[Path] = []
        if (run_dir / "settings.ini").is_file():
            ini_candidates.append(run_dir / "settings.ini")
        if run_dir.is_dir():
            override_files = sorted(run_dir.glob(f"{prefix}_*_override.ini"))
            if override_files:
                ini_candidates.append(override_files[-1])
        for ini_p in ini_candidates:
            try:
                ini_doc.read(ini_p, encoding="utf-8")
            except (OSError, configparser.Error):
                pass

        release = (
            str(lin_doc.get("overture_release") or "")
            or (ini_doc["overture_fetch_raw"]["candidate_release"] if ini_doc.has_option("overture_fetch_raw", "candidate_release") else "")
            or (ini_doc["global"]["overture_release"] if ini_doc.has_option("global", "overture_release") else "")
        ).strip().strip('"').strip("'")
        dataset = (
            str(lin_doc.get("overture_dataset") or "")
            or (ini_doc["overture_fetch_raw"]["candidate_dataset"] if ini_doc.has_option("overture_fetch_raw", "candidate_dataset") else "")
            or (ini_doc["global"]["overture_source_dataset"] if ini_doc.has_option("global", "overture_source_dataset") else "")
        ).strip().strip('"').strip("'")
        toi = (
            str(lin_doc.get("active_toi") or "")
            or (ini_doc["global"]["active_toi"] if ini_doc.has_option("global", "active_toi") else "")
        ).strip().strip('"').strip("'")
        profile = (
            str(lin_doc.get("profile") or "")
            or (ini_doc["global"]["active_gtfs_profile"] if ini_doc.has_option("global", "active_gtfs_profile") else "")
        ).strip().strip('"').strip("'")
        drop_date = (
            str(lin_doc.get("drop_date") or "")
            or (ini_doc["global"]["active_infra_drop"] if ini_doc.has_option("global", "active_infra_drop") else "")
            or (ini_doc["global"]["osm_release"] if ini_doc.has_option("global", "osm_release") else "")
        ).strip().strip('"').strip("'")
        lean_mode = (
            ini_doc["overture_fetch_raw"]["lean_mode"].strip().strip('"').strip("'").lower() in _TRUTHY_TOKENS
            if ini_doc.has_option("overture_fetch_raw", "lean_mode")
            else False
        )
        pinned_baseline_run = (
            str(lin_doc.get("pinned_baseline_run") or "")
            or (ini_doc["global"]["pinned_baseline_run"] if ini_doc.has_option("global", "pinned_baseline_run") else "")
        ).strip().strip('"').strip("'")
        pinned_graph_hash = (
            str(lin_doc.get("pinned_graph_hash") or "")
            or (ini_doc["global"]["pinned_graph_hash"] if ini_doc.has_option("global", "pinned_graph_hash") else "")
        ).strip().strip('"').strip("'")
        raw_pr6 = lin_doc.get("pinned_res6_scope")
        pinned_res6_scope = (
            ",".join(str(x).strip() for x in raw_pr6 if str(x).strip())
            if isinstance(raw_pr6, list)
            else (
                str(raw_pr6 or "")
                or (ini_doc["global"]["pinned_res6_scope"] if ini_doc.has_option("global", "pinned_res6_scope") else "")
            ).strip().strip('"').strip("'")
        )
        parent_iso_run = (
            str(lin_doc.get("parent_iso_run_id") or "")
            or (ini_doc["exp_build_canonical_packs"]["parent_iso_run"] if ini_doc.has_option("exp_build_canonical_packs", "parent_iso_run") else "")
            or (ini_doc["global"]["parent_iso_run"] if ini_doc.has_option("global", "parent_iso_run") else "")
        ).strip().strip('"').strip("'")

        stages_spec, stage_indices = CommandResolverMixin.format_stages_spec(dag_norm, active_stages, config)
        norm_active = [str(s).strip().lower() for s in active_stages if str(s).strip()]

        if dag_norm == "overture":
            parts: List[str] = [f'make overture-activate stages="{stages_spec}"']
            if release:
                parts.append(f'release="{release}"')
            if dataset:
                parts.append(f'dataset="{dataset}"')
            if norm_active and "overture_fetch_raw" not in norm_active:
                parts.append("skip_schema_check=1")
            if lean_mode:
                parts.append("lean=1")
            make_command = " ".join(parts) + " && make overture"
        elif dag_norm == "infra":
            parts = [f'make infra-activate stages="{stages_spec}"']
            for key, val in (
                ("drop", drop_date), ("toi", toi), ("dataset", dataset), ("release", release), ("profile", profile),
                ("baseline_run", pinned_baseline_run), ("graph_hash", pinned_graph_hash), ("res6_scope", pinned_res6_scope),
            ):
                if val:
                    parts.append(f'{key}="{val}"')
            make_command = " ".join(parts) + " && make infra"
        elif dag_norm == "iso":
            parts = [f'make iso-activate stages="{stages_spec}"']
            for key, val in (
                ("release", release), ("dataset", dataset), ("toi", toi), ("profile", profile),
                ("baseline_run", pinned_baseline_run), ("graph_hash", pinned_graph_hash), ("res6_scope", pinned_res6_scope),
            ):
                if val:
                    parts.append(f'{key}="{val}"')
            make_command = " ".join(parts) + " && make etl"
        elif dag_norm == "exports":
            parts = [f'make exp-activate stages="{stages_spec}"']
            if parent_iso_run:
                parts.append(f'parent_run="{parent_iso_run}"')
            make_command = " ".join(parts) + " && make exports"
        else:
            make_command = ""

        return {
            "stages_spec": stages_spec,
            "stage_indices": stage_indices,
            "drop_date": drop_date,
            "parent_iso_run": parent_iso_run,
            "lean_mode": lean_mode,
            "pinned_baseline_run": pinned_baseline_run,
            "pinned_graph_hash": pinned_graph_hash,
            "pinned_res6_scope": pinned_res6_scope,
            "make_command": make_command,
        }

    @staticmethod
    def resolve_active_dag_and_command(
        etl_info: Optional[Mapping[str, Any]],
        batch_info: Mapping[str, Any],
    ) -> Tuple[Optional[str], str]:
        """Resolves root-level (active_dag, make_command) with fallback to batch.launch_command when no ETL is active."""
        active_dag: Optional[str] = None
        etl_cmd = ""
        if etl_info is not None:
            raw_dag = str(etl_info.get("dag_name") or "").strip().lower()
            active_dag = raw_dag or None
            etl_cmd = str(etl_info.get("make_command") or "").strip()
        batch_cmd = str(batch_info.get("launch_command") or "").strip() if batch_info.get("found") else ""
        return active_dag, (etl_cmd or batch_cmd)
