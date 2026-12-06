# core/utils/dag/lineage_pinning_guard.py

import configparser
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from core.utils.dag.dag_run_paths import resolve_run_dir
from core.utils.execution.exec_overture_locks import resolve_active_overture_release
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import (
    compute_toi_required_h3_res6,
    parse_pinned_res6_scope,
)

logger = logging.getLogger(__name__)


def _load_baseline_lineage_context(config: Mapping[str, Any], baseline_ref: str) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-VAL-11] Loads lineage hashes and metadata from a baseline capsule (lineage_v1 or legacy INI)."""
    direct_path = Path(baseline_ref)
    if direct_path.is_dir():
        run_path = direct_path
    else:
        base_out = Path(str(config["global.output_base_dir"]).strip().strip('"').strip("'"))
        if "dags.registry" in config:
            try:
                run_path = resolve_run_dir(
                    config,
                    run_override=baseline_ref,
                    runs_base_dir=base_out,
                    error_tag="[GLOBAL-ARC-14] [REG-VAL-11]",
                )
            except FileNotFoundError as exc:
                logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline run directory not found: {exc}")
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline run directory not found: {exc}"
                ) from exc
            except ValueError as exc:
                logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline run resolution failed: {exc}")
                raise ValueError(
                    f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline run resolution failed: {exc}"
                ) from exc
        else:
            run_path = base_out / baseline_ref
            if not run_path.is_dir():
                logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline run directory not found: {run_path.as_posix()}")
                raise FileNotFoundError(
                    f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline run directory not found: {run_path.as_posix()}"
                )

    manifest_path = run_path / "lineage_manifest.json"
    if manifest_path.is_file():
        try:
            doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Unreadable baseline lineage_manifest.json at {manifest_path.as_posix()}: {exc}")
            raise ValueError(
                f"[GLOBAL-ARC-14] [REG-VAL-11] Unreadable baseline lineage_manifest.json at {manifest_path.as_posix()}: {exc}"
            ) from exc
        if not isinstance(doc, dict):
            logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid non-dict baseline lineage_manifest.json at {manifest_path.as_posix()}")
            raise ValueError(f"[GLOBAL-ARC-14] [REG-VAL-11] Invalid non-dict baseline lineage_manifest.json at {manifest_path.as_posix()}")
        raw_scope = doc["res6_scope"] if "res6_scope" in doc and isinstance(doc["res6_scope"], list) else []
        return {
            "tiles_hash": str(doc["tiles_hash"]).strip() if "tiles_hash" in doc and doc["tiles_hash"] is not None else "",
            "valhalla_graph_hash": (
                str(doc["valhalla_graph_hash"]).strip()
                if "valhalla_graph_hash" in doc and doc["valhalla_graph_hash"] is not None
                else ""
            ),
            "gtfs_bundle_hash": (
                str(doc["gtfs_bundle_hash"]).strip()
                if "gtfs_bundle_hash" in doc and doc["gtfs_bundle_hash"] is not None
                else ""
            ),
            "overture_release": (
                str(doc["overture_release"]).strip()
                if "overture_release" in doc and doc["overture_release"] is not None
                else ""
            ),
            "profile": str(doc["profile"]).strip() if "profile" in doc and doc["profile"] is not None else "",
            "res6_scope": [str(t).strip().lower() for t in raw_scope if str(t).strip()],
            "source": "lineage_manifest",
            "run_dir": run_path.as_posix(),
        }

    settings_path = run_path / "settings.ini"
    if settings_path.is_file():
        ini_parser = configparser.ConfigParser(interpolation=None)
        try:
            ini_parser.read(settings_path, encoding="utf-8")
        except (OSError, configparser.Error) as exc:
            logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Unreadable legacy baseline settings.ini at {settings_path.as_posix()}: {exc}")
            raise ValueError(
                f"[GLOBAL-ARC-14] [REG-VAL-11] Unreadable legacy baseline settings.ini at {settings_path.as_posix()}: {exc}"
            ) from exc
        profile = (
            str(ini_parser["global"]["active_gtfs_profile"]).strip().strip('"').strip("'")
            if ini_parser.has_option("global", "active_gtfs_profile")
            else ""
        )
        overture_release = (
            str(ini_parser["global"]["overture_release"]).strip().strip('"').strip("'")
            if ini_parser.has_option("global", "overture_release")
            else (
                str(ini_parser["ingest_overture_transit"]["overture_release"]).strip().strip('"').strip("'")
                if ini_parser.has_option("ingest_overture_transit", "overture_release")
                else ""
            )
        )
        return {
            "tiles_hash": "",
            "valhalla_graph_hash": "",
            "gtfs_bundle_hash": "",
            "overture_release": overture_release,
            "profile": profile,
            "res6_scope": [],
            "source": "legacy_settings_ini",
            "run_dir": run_path.as_posix(),
        }

    logger.error(f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline run {run_path.as_posix()} has neither lineage_manifest.json nor settings.ini.")
    raise FileNotFoundError(
        f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline run {run_path.as_posix()} has neither lineage_manifest.json nor settings.ini."
    )


def _resolve_live_lineage_context(config: Mapping[str, Any]) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-VAL-11] Resolves current live Valhalla graph/cache hashes, GTFS profile and Overture release."""
    cache_info = resolve_valhalla_cache_paths(dict(config))
    tiles_hash = str(cache_info["tiles_hash"]).strip()
    gtfs_bundle_hash = str(cache_info["gtfs_bundle_hash"]).strip()
    profile = str(cache_info["profile_id"]).strip()

    valhalla_graph_hash = ""
    if "global.infra_manifest_path" in config:
        infra_mp = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
        if infra_mp.is_file():
            try:
                im_doc = json.loads(infra_mp.read_text(encoding="utf-8"))
                if isinstance(im_doc, dict) and "valhalla_graph_hash" in im_doc and im_doc["valhalla_graph_hash"]:
                    valhalla_graph_hash = str(im_doc["valhalla_graph_hash"]).strip()
            except (OSError, ValueError) as exc:
                logger.warning("[GLOBAL-ARC-14] [REG-VAL-11] Ignoring unreadable infra manifest %s: %s", infra_mp.as_posix(), exc)
    if not valhalla_graph_hash:
        from core.utils.time_capsule.capsule_lineage import build_lineage_manifest

        valhalla_graph_hash = str(build_lineage_manifest(Path("live_pinning_probe"), config)["valhalla_graph_hash"]).strip()

    overture_release = (
        resolve_active_overture_release(config)
        if ("global.overture_release" in config or "ingest_overture_transit.overture_release" in config)
        else ""
    )
    return {
        "tiles_hash": tiles_hash,
        "valhalla_graph_hash": valhalla_graph_hash,
        "gtfs_bundle_hash": gtfs_bundle_hash,
        "profile": profile,
        "overture_release": overture_release,
    }


def verify_lineage_pinning(
    config: Mapping[str, Any],
    active_stages: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """[GLOBAL-ARC-14] [REG-VAL-11] Enforces Fail-Fast lineage pinning on graph hash, baseline run and H3 Res 6 scope."""
    raw_baseline = str(config["global.pinned_baseline_run"]).strip().strip('"').strip("'")
    raw_graph_hash = str(config["global.pinned_graph_hash"]).strip().strip('"').strip("'").lower()
    pinned_scope: List[str] = parse_pinned_res6_scope(config["global.pinned_res6_scope"])

    if not raw_baseline and not raw_graph_hash and not pinned_scope:
        return {"pinned": False, "pinned_baseline_run": "", "pinned_graph_hash": "", "pinned_res6_scope": []}

    live = _resolve_live_lineage_context(config)

    if raw_graph_hash:
        live_graph_hashes = {h.lower() for h in (live["tiles_hash"], live["valhalla_graph_hash"]) if h}
        if raw_graph_hash not in live_graph_hashes:
            logger.error(
                f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned graph hash drift: expected={raw_graph_hash!r}, "
                f"live tiles_hash={live['tiles_hash']!r}, valhalla_graph_hash={live['valhalla_graph_hash']!r}."
            )
            raise ValueError(
                f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned graph hash drift: expected={raw_graph_hash!r}, "
                f"live tiles_hash={live['tiles_hash']!r}, valhalla_graph_hash={live['valhalla_graph_hash']!r}."
            )

    baseline_ctx: Optional[Dict[str, Any]] = None
    if raw_baseline:
        baseline_ctx = _load_baseline_lineage_context(config, raw_baseline)
        for field in ("gtfs_bundle_hash", "overture_release", "profile", "tiles_hash", "valhalla_graph_hash"):
            expected_val = str(baseline_ctx[field]).strip()
            live_val = str(live[field]).strip()
            if expected_val and expected_val.lower() != live_val.lower():
                logger.error(
                    f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline '{raw_baseline}' drift on '{field}': "
                    f"baseline={expected_val!r} != live={live_val!r}."
                )
                raise ValueError(
                    f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned baseline '{raw_baseline}' drift on '{field}': "
                    f"baseline={expected_val!r} != live={live_val!r}."
                )

    if pinned_scope and "global.active_toi" in config:
        active_toi = str(config["global.active_toi"]).strip().strip('"').strip("'")
        if active_toi and active_toi != "test_toi":
            required_tiles = compute_toi_required_h3_res6(config, toi_slug=active_toi)
            missing = sorted(set(required_tiles) - set(pinned_scope))
            if missing:
                logger.error(
                    f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned Res 6 scope does not cover active TOI '{active_toi}': "
                    f"missing {len(missing)}/{len(required_tiles)} tile(s) (sample={missing[:5]})."
                )
                raise ValueError(
                    f"[GLOBAL-ARC-14] [REG-VAL-11] Pinned Res 6 scope does not cover active TOI '{active_toi}': "
                    f"missing {len(missing)}/{len(required_tiles)} tile(s) (sample={missing[:5]})."
                )

    logger.info(
        f"[GLOBAL-ARC-14] [REG-VAL-11] Lineage pinning verified "
        f"(baseline={raw_baseline or 'none'}, graph_hash={raw_graph_hash or 'none'}, "
        f"res6_scope={len(pinned_scope)} tiles, active_stages={len(active_stages) if active_stages else 0})."
    )
    return {
        "pinned": True,
        "pinned_baseline_run": raw_baseline,
        "pinned_graph_hash": raw_graph_hash,
        "pinned_res6_scope": pinned_scope,
        "live": live,
        "baseline": baseline_ctx,
    }
