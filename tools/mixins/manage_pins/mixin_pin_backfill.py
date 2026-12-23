# tools/mixins/manage_pins/mixin_pin_backfill.py

import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from core.utils.dag.pin_resolver import (
    BETA_ID_RE, PATCH_RELEASE_ID_RE, PIN_DAG_KEYS, RELEASE_ID_RE, RELEASE_MANIFEST_FILENAME,
)

logger = logging.getLogger(__name__)

PROMOTION_MODES: Tuple[str, ...] = ("E2E_FULL", "QUASI_E2E_COLD", "PATCH_EXPORTS", "PATCH_ISO", "PATCH_INFRA", "PATCH_OVERTURE")
DOWNSTREAM_DAGS: Tuple[str, ...] = ("overture", "infra", "iso", "exports")
PATCH_ORIGIN_DAGS: Tuple[str, ...] = ("exports", "iso", "infra", "overture")
PATCH_CASCADE_OWN_DAGS: Dict[str, Tuple[str, ...]] = {
    "PATCH_EXPORTS": ("exports",), "PATCH_ISO": ("iso", "exports"),
    "PATCH_INFRA": ("infra", "iso", "exports"), "PATCH_OVERTURE": ("overture", "infra", "iso", "exports"),
}
ORIGIN_TO_PATCH_MODE: Dict[str, str] = {"exports": "PATCH_EXPORTS", "iso": "PATCH_ISO", "infra": "PATCH_INFRA", "overture": "PATCH_OVERTURE"}
_VERDICT_LINE_RE = re.compile(r"(?i)\bverdict\b[^:\n]*[:=]\s*(.+)$")
_AMBIGUOUS_GO_NOGO_RE = re.compile(r"(?i)\bgo\s*/\s*no[- ]?go\b")
_NOGO_RE = re.compile(r"(?i)(?:\bno[- ]?go\b|\bnogo\b|\bfail(?:ed)?\b|\bblocked\b|\breject(?:ed)?\b)")
_EXPLICIT_GO_RE = re.compile(r"(?i)\bgo\b")


class PinReleaseGuardMixin:
    """[TOOL-DEVEX-14] [GLOBAL-ARC-27] [GLOBAL-ARC-31] Fail-Fast anti-promotion guard, certification check, and beta inheritance."""

    @classmethod
    def validate_go_verdict_report(cls, report_ref: Optional[str], root_dir: Path) -> str:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Verifies go_verdict_report exists and carries an explicit GO verdict (rejects NO-GO/ambiguous)."""
        clean = str(report_ref or "").strip().strip('"').strip("'")
        if not clean:
            raise ValueError("[TOOL-DEVEX-14] [GLOBAL-ARC-27] Official RELEASE requires non-empty go_verdict_report.")
        raw_p = Path(clean)
        cand = raw_p if raw_p.is_absolute() else (Path(root_dir) / raw_p)
        if not cand.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] go_verdict_report not found: '{cand.as_posix()}'.")
        has_go, has_nogo = False, False
        for line in cand.read_text(encoding="utf-8", errors="replace").splitlines():
            norm = line.replace("`", "").replace("**", "").replace("*", "").strip()
            if not norm or _AMBIGUOUS_GO_NOGO_RE.search(norm):
                continue
            if (m := _VERDICT_LINE_RE.search(norm)) is None:
                continue
            rhs = m.group(1).strip()
            if _NOGO_RE.search(rhs):
                has_nogo = True
            elif _EXPLICIT_GO_RE.search(rhs):
                has_go = True
        if has_nogo or not has_go:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] go_verdict_report '{cand.as_posix()}' must contain an explicit GO verdict (NO-GO/FAIL/ambiguous rejected).")
        root_res, cand_res = Path(root_dir).resolve(), cand.resolve()
        return cand_res.relative_to(root_res).as_posix() if cand_res.is_relative_to(root_res) else cand_res.as_posix()

    @classmethod
    def validate_exports_certification_and_coherence(cls, resolved_targets: Dict[str, Path]) -> Dict[str, Any]:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Verifies Stage 40 CERTIFIED_COMMERCIAL PASS on exports and inter-DAG manifest coherence."""
        if missing := [d for d in DOWNSTREAM_DAGS if d not in resolved_targets]:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing required RELEASE target(s): {missing}.")
        exp_dir, iso_dir, inf_tgt, ov_dir = resolved_targets["exports"], resolved_targets["iso"], resolved_targets["infra"], resolved_targets["overture"]
        s40_cands = [p for p in sorted(exp_dir.glob("*_exp_validate_sandbox_and_publish")) if p.is_dir()]
        if not s40_cands:
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing exp_validate_sandbox_and_publish stage directory in '{exp_dir.as_posix()}'.")
        s40_dir = s40_cands[0]
        s40_json = s40_dir / "sandbox_validation_report.json"
        s40_txt = s40_dir / "reports" / "01_report_exp_validate_sandbox_and_publish.txt"
        if not s40_json.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing Stage 40 validation report JSON: '{s40_json.as_posix()}'.")
        if not s40_txt.is_file():
            raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Missing Stage 40 certification report TXT: '{s40_txt.as_posix()}'.")
        try:
            s40_doc = json.loads(s40_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unreadable Stage 40 report JSON '{s40_json.as_posix()}': {exc}") from exc
        if not isinstance(s40_doc, dict) or str(s40_doc.get("status") or "").strip().upper() != "PASS" or isinstance(s40_doc.get("exit_code"), bool) or s40_doc.get("exit_code") != 0:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Stage 40 sandbox validation must be PASS with exit_code=0 in '{s40_json.as_posix()}'.")
        txt = s40_txt.read_text(encoding="utf-8", errors="replace")
        if "BLOCKED_TEST_ONLY" in txt or "CERTIFIED_COMMERCIAL" not in txt or "benelux_fr_de" not in txt:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Exports Stage 40 report '{s40_txt.as_posix()}' must carry CERTIFIED_COMMERCIAL + benelux_fr_de (BLOCKED_TEST_ONLY rejected).")

        manifests: Dict[str, Dict[str, Any]] = {}
        for k, p in (("exports", exp_dir / "lineage_manifest.json"), ("iso", iso_dir / "lineage_manifest.json"), ("overture", ov_dir / "lineage_manifest.json"), ("infra", inf_tgt if (inf_tgt.is_file() and inf_tgt.suffix == ".json") else (inf_tgt / "lineage_manifest.json"))):
            if p.is_file():
                try:
                    loaded = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        manifests[k] = loaded
                except (OSError, json.JSONDecodeError) as exc:
                    raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Unreadable manifest '{p.as_posix()}': {exc}") from exc
        exp_m, iso_m, inf_m, ov_m = manifests.get("exports", {}), manifests.get("iso", {}), manifests.get("infra", {}), manifests.get("overture", {})
        if (exp_parent := str(exp_m.get("parent_iso_run_id") or "").strip()) and exp_parent != iso_dir.name:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Inter-DAG mismatch: exports parent_iso_run_id='{exp_parent}' != iso '{iso_dir.name}'.")
        ov_rels = {v for v in (resolved_targets["overture_raw"].name if "overture_raw" in resolved_targets else "", str(ov_m.get("overture_release") or "").strip(), str(inf_m.get("overture_release") or "").strip(), str(iso_m.get("overture_release") or "").strip(), str(exp_m.get("overture_release") or "").strip()) if v}
        if len(ov_rels) > 1:
            raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Inter-DAG overture_release mismatch across pointers: {sorted(ov_rels)}.")
        if ov_dir.name.startswith("OVERTURE_"):
            for lbl, md in (("iso", iso_m), ("exports", exp_m)):
                if (ov_rid := str(md.get("overture_run_id") or "").strip()) and ov_rid != ov_dir.name:
                    raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Inter-DAG mismatch: {lbl} overture_run_id='{ov_rid}' != overture '{ov_dir.name}'.")
        for key_lbl, inf_ks, iso_ks in (("tiles_hash", ("tiles_hash", "graph_hash"), ("tiles_hash", "valhalla_graph_hash")), ("gtfs_bundle_hash", ("gtfs_bundle_hash",), ("gtfs_bundle_hash",)), ("drop_date", ("drop_date",), ("drop_date",))):
            v_inf = next((str(inf_m.get(k) or "").strip() for k in inf_ks if str(inf_m.get(k) or "").strip()), "")
            v_iso = next((str(iso_m.get(k) or "").strip() for k in iso_ks if str(iso_m.get(k) or "").strip()), "")
            if v_inf and v_iso and v_inf != v_iso:
                raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Inter-DAG {key_lbl} mismatch: infra='{v_inf}' != iso='{v_iso}'.")
        return {"certified": True, "stage40_status": "PASS", "coherence_checked": True}

    @classmethod
    def resolve_release_inheritance(
        cls, release_id: str, status: str, provided_dags: Dict[str, Path], data_dir: Path,
        parent: Optional[str] = None, promotion_mode: Optional[str] = None, origin_dag: Optional[str] = None,
    ) -> Tuple[List[str], Dict[str, str], Dict[str, Path]]:
        """[TOOL-DEVEX-14] [GLOBAL-ARC-27] Enforces RELEASE/PATCH/BETA naming, anti-promotion beta->release ban, cascade, and inheritance."""
        clean_id, clean_status = str(release_id).strip(), str(status).strip().upper()
        if clean_status not in ("RELEASE", "BETA"): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid release status {status!r} (expected 'RELEASE' or 'BETA').")
        clean_parent = str(parent).strip() if (parent is not None and str(parent).strip()) else None
        clean_origin = str(origin_dag).strip().lower() if (origin_dag is not None and str(origin_dag).strip()) else None
        if clean_origin is not None and clean_origin not in PATCH_ORIGIN_DAGS: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid origin_dag {origin_dag!r} (expected one of {list(PATCH_ORIGIN_DAGS)}).")
        data_root, pins_root = Path(data_dir).resolve(), Path(data_dir) / "pins"
        parent_dir: Optional[Path] = None
        is_patch_mode = False

        if clean_status == "RELEASE":
            if not RELEASE_ID_RE.match(clean_id): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid RELEASE id {release_id!r} (expected ^v\\d+\\.\\d{{2}}(?:\\.\\d{{2}})?$; beta promotion forbidden).")
            if promotion_mode not in PROMOTION_MODES: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid promotion_mode {promotion_mode!r} (expected one of {list(PROMOTION_MODES)}).")
            is_patch, is_patch_mode = bool(PATCH_RELEASE_ID_RE.match(clean_id)), (promotion_mode in PATCH_CASCADE_OWN_DAGS)
            if is_patch and not is_patch_mode: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Patch RELEASE '{clean_id}' requires a PATCH_* promotion_mode (got {promotion_mode!r}).")
            if not is_patch and (is_patch_mode or clean_origin is not None): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Standard RELEASE '{clean_id}' forbids PATCH_* promotion_mode or origin_dag.")
            if clean_origin is not None and ORIGIN_TO_PATCH_MODE[clean_origin] != promotion_mode: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Conflict between origin_dag={clean_origin!r} and promotion_mode={promotion_mode!r}.")
            if is_patch_mode and clean_parent is None: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Patch RELEASE '{clean_id}' ({promotion_mode}) requires an official RELEASE parent.")
            if clean_parent is not None:
                if not RELEASE_ID_RE.match(clean_parent): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] RELEASE '{clean_id}' cannot chain from non-RELEASE parent '{clean_parent}' (beta->release forbidden).")
                parent_dir = pins_root / clean_parent
                pm = parent_dir / RELEASE_MANIFEST_FILENAME
                if not pm.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Parent release manifest not found: '{pm.as_posix()}'.")
                pdoc = json.loads(pm.read_text(encoding="utf-8"))
                if not isinstance(pdoc, dict) or str(pdoc.get("status") or "").strip().upper() != "RELEASE": raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Parent '{clean_parent}' is not an official RELEASE.")
            if is_patch_mode:
                req_own = PATCH_CASCADE_OWN_DAGS[promotion_mode]
                if missing_down := [d for d in req_own if d not in provided_dags]: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Patch RELEASE '{clean_id}' ({promotion_mode}) missing required cascade own DAG(s): {missing_down}.")
                if unexpected := [d for d in provided_dags if d not in req_own]: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Patch RELEASE '{clean_id}' ({promotion_mode}) forbids unexpected upstream DAG(s) in own: {unexpected}.")
            else:
                if missing_down := [d for d in DOWNSTREAM_DAGS if d not in provided_dags]: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] RELEASE '{clean_id}' forbids downstream inheritance; missing own DAGs: {missing_down}.")
                if promotion_mode == "E2E_FULL" and "overture_raw" not in provided_dags: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] RELEASE '{clean_id}' in E2E_FULL mode requires 'overture_raw' in own.")
        else:
            if not BETA_ID_RE.match(clean_id): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid BETA id {release_id!r} (expected ^v\\d+\\.\\d{{2}}(?:\\.\\d{{2}})?_beta\\d{{3}}$).")
            if not provided_dags: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] BETA '{clean_id}' requires at least one own DAG pointer.")
            if clean_parent is not None:
                if not (RELEASE_ID_RE.match(clean_parent) or BETA_ID_RE.match(clean_parent)): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid parent id '{clean_parent}' for BETA '{clean_id}'.")
                parent_dir = pins_root / clean_parent
                pm = parent_dir / RELEASE_MANIFEST_FILENAME
                if not pm.is_file(): raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Parent manifest not found: '{pm.as_posix()}'.")
                pdoc = json.loads(pm.read_text(encoding="utf-8"))
                if not isinstance(pdoc, dict) or str(pdoc.get("status") or "").strip().upper() not in ("RELEASE", "BETA"): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Invalid parent release.json status in '{pm.as_posix()}'.")

        own = [d for d in PIN_DAG_KEYS if d in provided_dags]
        inherited: Dict[str, str] = {}
        final_targets: Dict[str, Path] = {d: provided_dags[d] for d in own}
        for dk in PIN_DAG_KEYS:
            if dk in final_targets: continue
            is_rel_inh = clean_status == "RELEASE" and (is_patch_mode or dk == "overture_raw")
            if clean_status == "RELEASE" and not is_rel_inh: continue
            if parent_dir is None or clean_parent is None:
                if is_rel_inh: raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] RELEASE '{clean_id}' in {promotion_mode} mode requires '{dk}' or a valid parent RELEASE.")
                continue
            plink = parent_dir / dk
            if not plink.is_symlink():
                if is_rel_inh: raise FileNotFoundError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Parent '{clean_parent}' missing '{dk}' symlink for {promotion_mode} inheritance.")
                continue
            pres = plink.resolve()
            if Path(os.readlink(plink)).is_absolute() or not pres.is_relative_to(data_root) or not pres.exists(): raise ValueError(f"[TOOL-DEVEX-14] [GLOBAL-ARC-27] Parent '{clean_parent}/{dk}' symlink is broken or unconfined.")
            inherited[dk], final_targets[dk] = clean_parent, pres
        return own, inherited, final_targets

    @staticmethod
    def resolve_latest_release_id(data_dir: Path) -> Optional[str]:
        """[TOOL-DEVEX-14] Finds the highest semver official RELEASE directory under data/pins/ (never selects BETA)."""
        pins_root = Path(data_dir) / "pins"
        if not pins_root.is_dir():
            return None
        cands: List[Tuple[Tuple[int, int, int], str]] = []
        for entry in pins_root.iterdir():
            if entry.is_symlink() or not entry.is_dir() or not RELEASE_ID_RE.match(entry.name) or not (mp := entry / RELEASE_MANIFEST_FILENAME).is_file():
                continue
            try:
                doc = json.loads(mp.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("WARN [TOOL-DEVEX-14] Unreadable release.json '%s': %s", mp.as_posix(), exc)
                continue
            if isinstance(doc, dict) and str(doc.get("status") or "").strip().upper() == "RELEASE":
                parts = entry.name[1:].split(".")
                cands.append(((int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) > 2 else 0), entry.name))
        cands.sort(key=lambda item: item[0], reverse=True)
        return cands[0][1] if cands else None
