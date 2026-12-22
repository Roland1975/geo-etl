# tools/mixins/reproduce_script/mixin_reproduce_exports.py

import configparser
import json
import logging
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

logger = logging.getLogger(__name__)


class ReproduceExportsMixin:
    """[TOOL-DEVEX-13] [REG-EXP-01] [GLOBAL-ARC-27] Orthogonal EXPORTS reverse lineage chaining and Bash phase renderer mixin."""

    @classmethod
    def resolve_exports_capsule_chain(
        cls: Any,
        config: Mapping[str, Any],
        root_dir: Path,
        exp_ctx: Mapping[str, Any],
    ) -> Dict[str, Any]:
        cap_rel = str(exp_ctx["capsule_rel_path"]).strip()
        exp_cap_dir = Path(cap_rel) if Path(cap_rel).is_absolute() else (root_dir / cap_rel)
        exp_lin: Dict[str, Any] = {}
        lin_p = exp_cap_dir / "lineage_manifest.json"
        if lin_p.is_file():
            try:
                loaded_lin = json.loads(lin_p.read_text(encoding="utf-8"))
                if isinstance(loaded_lin, dict):
                    exp_lin = loaded_lin
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("[TOOL-DEVEX-13] [REG-EXP-01] Ignoring unreadable EXPORTS lineage '%s': %s", lin_p.as_posix(), exc)

        exp_ini = configparser.RawConfigParser()
        ini_files = sorted(exp_cap_dir.glob("EXP_*_override.ini")) if exp_cap_dir.is_dir() else []
        ini_p: Optional[Path] = (
            ini_files[-1]
            if ini_files
            else ((exp_cap_dir / "settings.ini") if (exp_cap_dir / "settings.ini").is_file() else None)
        )
        if ini_p is not None:
            exp_ini.read(ini_p, encoding="utf-8")

        exports_stages = str(exp_ctx["iso_stages"]).strip() or "10-40"
        parent_iso_run_id = (
            str(exp_lin.get("parent_iso_run_id") or "").strip()
            or (exp_ini["exp_build_canonical_packs"]["parent_iso_run"] if exp_ini.has_option("exp_build_canonical_packs", "parent_iso_run") else "")
            or (exp_ini["global"]["parent_iso_run"] if exp_ini.has_option("global", "parent_iso_run") else "")
            or (str(config["exp_build_canonical_packs.parent_iso_run"]) if "exp_build_canonical_packs.parent_iso_run" in config else "")
            or (str(config["global.parent_iso_run"]) if "global.parent_iso_run" in config else "")
        ).strip().strip('"').strip("'")
        if not parent_iso_run_id:
            logger.error("[TOOL-DEVEX-13] [GLOBAL-ARC-27] Missing parent_iso_run_id for EXPORTS capsule '%s'.", exp_cap_dir.name)
            raise ValueError(f"[TOOL-DEVEX-13] [GLOBAL-ARC-27] Missing parent_iso_run_id for EXPORTS capsule '{exp_cap_dir.name}'.")

        resolved_parent_iso = parent_iso_run_id
        try:
            parent_ctx = cls.resolve_capsule_lineage_chain(config, root_dir, run_override=parent_iso_run_id, dag_name="iso")
            merged: Dict[str, Any] = dict(parent_ctx)
            parent_prov: Dict[str, str] = dict(parent_ctx["provenance"])
            resolved_parent_iso = str(parent_ctx["run_id"]).strip() or parent_iso_run_id
        except FileNotFoundError as exc:
            logger.warning(
                "[TOOL-DEVEX-13] [REG-EXP-01] Parent ISO capsule '%s' not found on disk (%s); falling back to EXPORTS lineage.",
                parent_iso_run_id,
                exc,
            )
            merged = dict(exp_ctx)
            for ctx_k, lin_k in (
                ("release", "overture_release"),
                ("dataset", "overture_dataset"),
                ("toi", "active_toi"),
                ("profile", "profile"),
                ("osm_bundle_id", "osm_bundle_id"),
                ("drop_date", "drop_date"),
                ("overture_run_id", "overture_run_id"),
            ):
                lin_v = str(exp_lin.get(lin_k) or "").strip().strip('"').strip("'")
                if lin_v:
                    merged[ctx_k] = lin_v
            merged.update({
                "overture_enabled": True,
                "overture_stages": str(merged.get("overture_stages") or "0-60").strip() or "0-60",
                "infra_enabled": True,
                "infra_run_0_30": True,
                "infra_stages_0_30": str(merged.get("infra_stages_0_30") or "0-30").strip() or "0-30",
                "infra_run_40_55": True,
                "infra_stages_40_55": str(merged.get("infra_stages_40_55") or "40-55").strip() or "40-55",
                "iso_enabled": True,
                "iso_stages": "0-100",
            })
            parent_prov = dict(exp_ctx["provenance"])
            parent_prov["iso"] = f"parent_ref:{parent_iso_run_id}"

        merged["mode"] = "reverse"
        merged["target_dag"] = "exports"
        merged["run_id"] = str(exp_ctx["run_id"])
        merged["capsule_rel_path"] = cap_rel
        merged["exports_enabled"] = True
        merged["exports_stages"] = exports_stages
        merged["parent_iso_run_id"] = resolved_parent_iso
        merged["provenance"] = {**parent_prov, "exports": f"capsule:{exp_cap_dir.name}"}
        return merged

    @classmethod
    def render_exports_section(cls: Any, ctx: Mapping[str, Any]) -> str:
        if not ctx.get("exports_enabled"):
            return ""
        prov = ctx["provenance"]
        exp_prov = str(prov.get("exports") or "exports")
        return "\n".join([
            "# ------------------------------------------------------------------------------",
            f"# PHASE 4: EXPORTS Commercial Packaging & Geo-Sandbox (source={exp_prov})",
            "# ------------------------------------------------------------------------------",
            'if [[ "${RUN_EXPORTS}" == "1" ]]; then',
            '  run_cmd make exp-activate stages="${EXPORTS_STAGES}" parent_run="${PARENT_ISO_RUN}"',
            "  run_cmd make exports",
            "fi",
        ])
