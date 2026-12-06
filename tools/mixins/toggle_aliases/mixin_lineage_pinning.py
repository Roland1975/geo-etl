# tools/mixins/toggle_aliases/mixin_lineage_pinning.py

import ast
import configparser
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional

from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import (
    compute_toi_required_h3_res6,
    parse_pinned_res6_scope,
)
from core.utils.utils_dag_routing import resolve_run_dir

_GRAPH_HASH_HEX_RE = re.compile(r"^[0-9a-f]{8,64}$")


class LineagePinningMixin:
    """[TOOL-DEVEX-05] & [GLOBAL-CFG-2] Orthogonal CLI lineage pinning resolver (baseline_run, graph_hash, res6_scope)."""

    @staticmethod
    def _validate_graph_hash(raw_hash: Optional[str]) -> str:
        if raw_hash is None:
            return ""
        clean = str(raw_hash).strip().strip('"').strip("'").lower()
        if not clean:
            return ""
        if not _GRAPH_HASH_HEX_RE.match(clean):
            raise ValueError(f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Invalid graph_hash hex format: {raw_hash!r}")
        return clean

    @staticmethod
    def _validate_res6_scope(raw_scope: Any) -> List[str]:
        if raw_scope is None:
            return []
        if isinstance(raw_scope, str) and not raw_scope.strip().strip('"').strip("'"):
            return []
        if isinstance(raw_scope, (list, tuple, set)) and not raw_scope:
            return []
        try:
            return parse_pinned_res6_scope(raw_scope)
        except ValueError as exc:
            raise ValueError(f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] {exc}") from exc

    @staticmethod
    def _load_baseline_run_metadata(
        baseline_ref: str, base_config: Mapping[str, Any], runs_base_dir: Path,
    ) -> Dict[str, Any]:
        clean_ref = baseline_ref.strip().strip('"').strip("'")
        run_path = resolve_run_dir(
            base_config,
            run_override=clean_ref,
            runs_base_dir=runs_base_dir,
            error_tag="[GLOBAL-CFG-2] [TOOL-DEVEX-05]",
        )

        manifest_path = run_path / "lineage_manifest.json"
        if manifest_path.is_file():
            try:
                doc = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(
                    f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Unreadable baseline lineage_manifest.json at {manifest_path.as_posix()}: {exc}"
                ) from exc
            if not isinstance(doc, dict):
                raise ValueError(
                    f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Invalid non-dict baseline lineage_manifest.json at {manifest_path.as_posix()}"
                )
            toi = str(doc["active_toi"]).strip() if ("active_toi" in doc and doc["active_toi"] is not None) else ""
            dataset = str(doc["overture_dataset"]).strip() if ("overture_dataset" in doc and doc["overture_dataset"] is not None) else ""
            release = str(doc["overture_release"]).strip() if ("overture_release" in doc and doc["overture_release"] is not None) else ""
            profile = str(doc["profile"]).strip() if ("profile" in doc and doc["profile"] is not None) else ""
            vgh = str(doc["valhalla_graph_hash"]).strip() if ("valhalla_graph_hash" in doc and doc["valhalla_graph_hash"] is not None) else ""
            th = str(doc["tiles_hash"]).strip() if ("tiles_hash" in doc and doc["tiles_hash"] is not None) else ""
            raw_scope = doc["res6_scope"] if ("res6_scope" in doc and isinstance(doc["res6_scope"], list)) else []
            res6_scope = [str(t).strip().lower() for t in raw_scope if str(t).strip()]
            return {
                "toi": toi, "dataset": dataset, "release": release, "profile": profile,
                "graph_hash": vgh or th, "res6_scope": res6_scope, "source": "lineage_manifest",
            }

        settings_path = run_path / "settings.ini"
        if settings_path.is_file():
            ini_parser = configparser.ConfigParser(interpolation=None)
            try:
                ini_parser.read(settings_path, encoding="utf-8")
            except (OSError, configparser.Error) as exc:
                raise ValueError(
                    f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Unreadable legacy baseline settings.ini at {settings_path.as_posix()}: {exc}"
                ) from exc
            toi = ""
            if ini_parser.has_option("global", "active_toi"):
                toi = str(ini_parser["global"]["active_toi"]).strip().strip('"').strip("'")
            elif ini_parser.has_option("global", "toi_name"):
                toi = str(ini_parser["global"]["toi_name"]).strip().strip('"').strip("'")
            profile = str(ini_parser["global"]["active_gtfs_profile"]).strip().strip('"').strip("'") if ini_parser.has_option("global", "active_gtfs_profile") else ""
            release = (
                str(ini_parser["global"]["overture_release"]).strip().strip('"').strip("'")
                if ini_parser.has_option("global", "overture_release")
                else (str(ini_parser["ingest_overture_transit"]["overture_release"]).strip().strip('"').strip("'") if ini_parser.has_option("ingest_overture_transit", "overture_release") else "")
            )
            dataset = (
                str(ini_parser["global"]["overture_source_dataset"]).strip().strip('"').strip("'")
                if ini_parser.has_option("global", "overture_source_dataset")
                else (str(ini_parser["ingest_overture_transit"]["overture_source_dataset"]).strip().strip('"').strip("'") if ini_parser.has_option("ingest_overture_transit", "overture_source_dataset") else "")
            )
            graph_hash = str(ini_parser["global"]["pinned_graph_hash"]).strip().strip('"').strip("'") if ini_parser.has_option("global", "pinned_graph_hash") else ""
            probe_cfg: Dict[str, Any] = dict(base_config)
            if profile:
                probe_cfg["global.active_gtfs_profile"] = profile
            if toi and f"global.toi_{toi}" not in probe_cfg and ini_parser.has_option("global", f"toi_{toi}"):
                raw_bbox = ini_parser["global"][f"toi_{toi}"].strip()
                try:
                    probe_cfg[f"global.toi_{toi}"] = ast.literal_eval(raw_bbox)
                except (SyntaxError, ValueError):
                    probe_cfg[f"global.toi_{toi}"] = raw_bbox
            val_keys = ("global.active_gtfs_profile", "global.valhalla_cache_dir", "global.valhalla_cache_schema_version")
            if not graph_hash and all(k in probe_cfg for k in val_keys):
                try:
                    graph_hash = str(resolve_valhalla_cache_paths(probe_cfg)["tiles_hash"]).strip()
                except (FileNotFoundError, KeyError, ValueError):
                    graph_hash = ""
            res6_scope = []
            if toi and "global.gtfs_profiles_cfg_csv" in probe_cfg and "global.gtfs_prune_polygons_cfg_csv" in probe_cfg:
                try:
                    res6_scope = compute_toi_required_h3_res6(probe_cfg, toi_slug=toi, profile_id_override=profile or None)
                except (FileNotFoundError, KeyError, ValueError):
                    res6_scope = []
            return {
                "toi": toi, "dataset": dataset, "release": release, "profile": profile,
                "graph_hash": graph_hash, "res6_scope": res6_scope, "source": "legacy_settings_ini",
            }

        raise FileNotFoundError(
            f"[GLOBAL-CFG-2] [TOOL-DEVEX-05] Baseline run '{run_path.as_posix()}' has neither lineage_manifest.json nor settings.ini."
        )

    @classmethod
    def resolve_lineage_pinning_overrides(
        cls: Any, base_config: Dict[str, Any], runs_base_dir: Path,
        baseline_run_override: Optional[str] = None, graph_hash_override: Optional[str] = None,
        res6_scope_override: Optional[str] = None, toi_override: Optional[str] = None,
        dataset_override: Optional[str] = None, release_override: Optional[str] = None,
        gtfs_profile_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_baseline = str(baseline_run_override).strip().strip('"').strip("'") if baseline_run_override is not None else ""
        explicit_hash = cls._validate_graph_hash(graph_hash_override)
        explicit_scope = cls._validate_res6_scope(res6_scope_override)
        if not clean_baseline and not explicit_hash and not explicit_scope:
            return {
                "toi_override": toi_override, "dataset_override": dataset_override,
                "release_override": release_override, "gtfs_profile_override": gtfs_profile_override,
                "pinned_baseline_run": "", "pinned_graph_hash": "", "pinned_res6_scope": [], "extra_global_lines": [],
            }

        if clean_baseline:
            meta = cls._load_baseline_run_metadata(clean_baseline, base_config, runs_base_dir)
            eff_toi = toi_override if (toi_override is not None and str(toi_override).strip()) else (meta["toi"] or None)
            eff_dataset = dataset_override if (dataset_override is not None and str(dataset_override).strip()) else (meta["dataset"] or None)
            eff_release = release_override if (release_override is not None and str(release_override).strip()) else (meta["release"] or None)
            eff_profile = gtfs_profile_override if (gtfs_profile_override is not None and str(gtfs_profile_override).strip()) else (meta["profile"] or None)
            eff_hash = explicit_hash or cls._validate_graph_hash(meta["graph_hash"])
            eff_scope = explicit_scope if explicit_scope else cls._validate_res6_scope(meta["res6_scope"])
        else:
            eff_toi, eff_dataset, eff_release, eff_profile = toi_override, dataset_override, release_override, gtfs_profile_override
            eff_hash, eff_scope = explicit_hash, explicit_scope

        pin_lines: List[str] = []
        if clean_baseline:
            base_config["global.pinned_baseline_run"] = clean_baseline
            pin_lines.append(f'pinned_baseline_run = "{clean_baseline}"')
        if eff_hash:
            base_config["global.pinned_graph_hash"] = eff_hash
            pin_lines.append(f'pinned_graph_hash = "{eff_hash}"')
        if eff_scope:
            scope_csv = ",".join(eff_scope)
            base_config["global.pinned_res6_scope"] = scope_csv
            pin_lines.append(f'pinned_res6_scope = "{scope_csv}"')

        return {
            "toi_override": eff_toi, "dataset_override": eff_dataset,
            "release_override": eff_release, "gtfs_profile_override": eff_profile,
            "pinned_baseline_run": clean_baseline, "pinned_graph_hash": eff_hash,
            "pinned_res6_scope": eff_scope, "extra_global_lines": pin_lines,
        }
