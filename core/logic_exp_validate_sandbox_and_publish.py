# core/logic_exp_validate_sandbox_and_publish.py

import json
import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.base_processor import BaseProcessor
from core.mixins.exp_validate_sandbox_and_publish import (
    PORTAL_ORDER,
    TEST_GUIDE_REF,
    ExpSandboxCommandsMixin,
    ExpSandboxDockerMixin,
)
from core.utils.dag.exports_preflight_guard import (
    COMMERCIAL_BASELINE_TOI,
    _TEST_ONLY_DATASETS,
    load_parent_iso_lineage_and_overture,
    resolve_parent_iso_run_dir,
)

logger = logging.getLogger(__name__)


class ExpValidateSandboxAndPublishProcessor(ExpSandboxCommandsMixin, ExpSandboxDockerMixin, BaseProcessor):
    """[REG-EXP-04] [TOOL-DEVEX-15] [GLOBAL-ARC-25] [GLOBAL-ARC-27] [GLOBAL-ARC-52] [TOOL-AUDIT-00] Stage 40 DooD validation & active swap."""

    def __init__(self, conn: Any, config: Dict[str, Any]) -> None:
        super().__init__(conn, config, load_spatial=False)

    def _sync_validated_artifacts(
        self,
        validation_out: Path,
        release_dir: Path,
        out_dir: Path,
        run_dir: Path,
        image_digest: str,
        portals: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Atomically copies per-portal and internal QA PNGs, syncs report, refreshes manifest SHA-256s and updates lineage."""
        rel_root = Path(release_dir)
        rel_manifests = rel_root / "manifests"
        rel_manifests.mkdir(parents=True, exist_ok=True)
        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        active_portals = list(portals) if portals is not None else list(PORTAL_ORDER)

        copy_jobs: List[Tuple[Path, Path, Optional[str]]] = []
        for portal in active_portals:
            p_val = Path(validation_out) / portal
            if not p_val.is_dir():
                continue
            for sub in ("assets", "reports"):
                src_sub = p_val / sub
                if src_sub.is_dir():
                    for png_src in sorted(src_sub.glob("*.png")):
                        dst = rel_root / portal / sub / png_src.name
                        copy_jobs.append((png_src, dst, f"{portal}/{sub}/{png_src.name}"))

        qa_map_src = Path(validation_out) / "_internal_qa" / "reports" / "commercial_lots_map.png"
        capsule_map_dst: Optional[Path] = None
        if qa_map_src.is_file():
            copy_jobs.append((qa_map_src, rel_root / "reports" / "commercial_lots_map.png", "reports/commercial_lots_map.png"))
            capsule_map_dst = Path(run_dir) / "reports" / "commercial_lots_map.png"
            copy_jobs.append((qa_map_src, capsule_map_dst, None))

        synced_png_rels: List[str] = []
        synced_release_pngs: List[Path] = []
        for png_src, dst, rel_label in copy_jobs:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp_png = dst.parent / f".{dst.name}.tmp.{os.getpid()}"
            try:
                shutil.copy2(png_src, tmp_png)
                os.replace(tmp_png, dst)
            except Exception as exc:
                tmp_png.unlink(missing_ok=True)
                logger.error("[REG-EXP-04] [GLOBAL-ARC-27] Failed atomic PNG sync '%s' -> '%s': %s", png_src.as_posix(), dst.as_posix(), exc)
                raise RuntimeError(
                    f"[REG-EXP-04] [GLOBAL-ARC-27] Failed atomic PNG sync '{png_src.as_posix()}' -> '{dst.as_posix()}': {exc}"
                ) from exc
            if rel_label is not None:
                synced_png_rels.append(rel_label)
                synced_release_pngs.append(dst)

        src_report = Path(validation_out) / "sandbox_validation_report.json"
        raw_report = src_report.read_text(encoding="utf-8")
        rel_report = rel_manifests / "sandbox_validation_report.json"
        stg_report = out_path / "sandbox_validation_report.json"
        for dst_rep in (rel_report, stg_report):
            tmp_rep = dst_rep.parent / f".{dst_rep.name}.tmp.{os.getpid()}"
            try:
                tmp_rep.write_text(raw_report, encoding="utf-8")
                os.replace(tmp_rep, dst_rep)
            except Exception as exc:
                tmp_rep.unlink(missing_ok=True)
                logger.error("[REG-EXP-04] [GLOBAL-ARC-27] Failed atomic report sync to '%s': %s", dst_rep.as_posix(), exc)
                raise RuntimeError(
                    f"[REG-EXP-04] [GLOBAL-ARC-27] Failed atomic report sync to '{dst_rep.as_posix()}': {exc}"
                ) from exc

        manifest_refresh = self.refresh_release_manifests_png_entries(
            release_dir=rel_root,
            synced_release_pngs=synced_release_pngs,
            portals=active_portals,
        )

        lineage_updated = False
        lineage_p = Path(run_dir) / "lineage_manifest.json"
        if lineage_p.is_file():
            tmp_lin = lineage_p.parent / f".{lineage_p.name}.tmp.{os.getpid()}"
            try:
                lin_doc = json.loads(lineage_p.read_text(encoding="utf-8"))
                if isinstance(lin_doc, dict):
                    lin_doc["sandbox_image_digest"] = str(image_digest)
                    tmp_lin.write_text(json.dumps(lin_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                    os.replace(tmp_lin, lineage_p)
                    lineage_updated = True
            except Exception as exc:
                tmp_lin.unlink(missing_ok=True)
                logger.error("[REG-EXP-04] [GLOBAL-ARC-27] Failed updating sandbox_image_digest in '%s': %s", lineage_p.as_posix(), exc)
                raise RuntimeError(
                    f"[REG-EXP-04] [GLOBAL-ARC-27] Failed updating sandbox_image_digest in '{lineage_p.as_posix()}': {exc}"
                ) from exc

        return {
            "pngs_synced": synced_png_rels,
            "synced_release_pngs": [p.as_posix() for p in synced_release_pngs],
            "capsule_map_png": capsule_map_dst.as_posix() if capsule_map_dst is not None else "",
            "manifest_refresh": manifest_refresh,
            "release_report": rel_report,
            "stage_report": stg_report,
            "lineage_updated": lineage_updated,
        }

    def process_validate_sandbox_and_publish(
        self,
        run_dir: Path,
        out_dir: Path,
        release_dir: Path,
        root_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Runs DooD geo-sandbox validation, syncs artifacts, refreshes manifests, enforces promotion guard and audits."""
        sandbox_image = str(self.config["exp_validate_sandbox_and_publish.sandbox_image"]).strip().strip('"').strip("'")
        sandbox_memory_limit = str(self.config["exp_validate_sandbox_and_publish.sandbox_memory_limit"]).strip().strip('"').strip("'")
        sandbox_cpus = self.config["exp_validate_sandbox_and_publish.sandbox_cpus"]
        sandbox_user = str(self.config["exp_validate_sandbox_and_publish.sandbox_user"]).strip().strip('"').strip("'")
        sandbox_portals = str(self.config["exp_validate_sandbox_and_publish.sandbox_portals"]).strip().strip('"').strip("'")
        sandbox_gates = str(self.config["exp_validate_sandbox_and_publish.sandbox_gates"]).strip().strip('"').strip("'")
        sandbox_sample_only = bool(self.config["exp_validate_sandbox_and_publish.sandbox_sample_only"])
        sandbox_notebook_timeout_sec = int(self.config["exp_validate_sandbox_and_publish.sandbox_notebook_timeout_sec"])
        active_symlink_raw = str(self.config["exp_validate_sandbox_and_publish.active_exports_symlink"]).strip().strip('"').strip("'")
        swap_lock_raw = str(self.config["exp_validate_sandbox_and_publish.exports_swap_lock_path"]).strip().strip('"').strip("'")
        export_ascii = bool(self.config["exp_validate_sandbox_and_publish.export_ascii_reports"])
        catalog_version = str(self.config["exp_build_canonical_packs.catalog_version"]).strip().strip('"').strip("'")
        release_mode = str(self.config["exp_build_canonical_packs.release_mode"]).strip().strip('"').strip("'").upper()

        base_root = Path(root_dir).resolve() if root_dir is not None else Path.cwd().resolve()
        parent_iso_dir = resolve_parent_iso_run_dir(self.config, root_dir=base_root)
        parent_ctx = load_parent_iso_lineage_and_overture(parent_iso_dir, self.config, root_dir=base_root)
        parent_active_toi = str(parent_ctx["active_toi"]).strip()
        parent_overture_dataset = str(parent_ctx["overture_dataset"]).strip()

        active_portals = (
            list(PORTAL_ORDER)
            if sandbox_portals.lower() == "all"
            else [tok.strip().lower() for tok in sandbox_portals.split(",") if tok.strip().lower() in PORTAL_ORDER]
        ) or list(PORTAL_ORDER)

        validation_out = Path(out_dir) / "validation_out"
        sandbox_res = self.run_sandbox_docker(
            image=sandbox_image,
            uid_gid=sandbox_user,
            memory_limit=sandbox_memory_limit,
            cpus=sandbox_cpus,
            release_dir=Path(release_dir),
            validation_out_dir=validation_out,
            run_dir=Path(run_dir),
            repo_root=base_root,
            gates=sandbox_gates,
            sample_only=sandbox_sample_only,
            notebook_timeout_sec=sandbox_notebook_timeout_sec,
            portals=sandbox_portals,
        )
        sync_res = self._sync_validated_artifacts(
            validation_out=validation_out,
            release_dir=Path(release_dir),
            out_dir=Path(out_dir),
            run_dir=Path(run_dir),
            image_digest=str(sandbox_res["image_digest"]),
            portals=active_portals,
        )

        command_inventory = self.build_stage40_command_inventory(
            release_dir=Path(release_dir),
            validation_out_dir=validation_out,
            docker_cmd=sandbox_res["docker_cmd"],
            portals=sandbox_portals,
            gates=sandbox_gates,
            sample_only=sandbox_sample_only,
            notebook_timeout_sec=sandbox_notebook_timeout_sec,
        )
        for cmd_key, cmd_val in command_inventory.items():
            logger.info("[REG-EXP-04] [CMD] %s: %s", cmd_key, cmd_val)
        logger.info("[REG-EXP-04] [TEST_GUIDE] %s", TEST_GUIDE_REF)
        commands_guide_block = self.format_command_inventory_and_guide_block(command_inventory, TEST_GUIDE_REF)

        active_link = Path(active_symlink_raw)
        if not active_link.is_absolute():
            active_link = base_root / active_link
        lock_path = Path(swap_lock_raw)
        if not lock_path.is_absolute():
            lock_path = base_root / lock_path

        is_commercial_baseline = (
            release_mode == "COMMERCIAL"
            and parent_active_toi == COMMERCIAL_BASELINE_TOI
            and parent_overture_dataset not in _TEST_ONLY_DATASETS
        )
        if is_commercial_baseline:
            promo_res = self.atomic_promote_exports_active(
                active_link=active_link,
                release_dir=Path(release_dir),
                lock_path=lock_path,
                release_mode=release_mode,
                parent_active_toi=parent_active_toi,
                parent_overture_dataset=parent_overture_dataset,
            )
            promotion_status = "PROMOTED"
        else:
            logger.warning(
                "[REG-EXP-04] [TOOL-DEVEX-15] Commercial promotion to %s BLOCKED (release_mode=%s, parent_active_toi=%s, parent_overture_dataset=%s).",
                active_link.as_posix(), release_mode, parent_active_toi, parent_overture_dataset,
            )
            promo_res = {
                "promoted": False,
                "active_link": active_link.as_posix(),
                "target_rel": "",
                "previous_target": os.readlink(active_link) if active_link.is_symlink() else None,
            }
            promotion_status = "BLOCKED_TEST_ONLY"

        mf_ref = sync_res["manifest_refresh"]
        manifests_refreshed = len(mf_ref["portal_manifests_updated"]) + (1 if mf_ref["root_manifest_updated"] else 0)
        summary: Dict[str, Any] = {
            "status": str(sandbox_res["report"].get("status", "PASS")),
            "catalog_version": catalog_version,
            "sandbox_image_digest": str(sandbox_res["image_digest"]),
            "sandbox_portals": sandbox_portals,
            "release_mode": release_mode,
            "parent_iso_run_id": str(parent_ctx["parent_iso_run_id"]),
            "parent_active_toi": parent_active_toi,
            "parent_overture_dataset": parent_overture_dataset,
            "promotion_status": promotion_status,
            "promoted": bool(promo_res["promoted"]),
            "active_symlink": str(promo_res["active_link"]),
            "target_rel": str(promo_res["target_rel"]),
            "pngs_synced": len(sync_res["pngs_synced"]),
            "manifests_refreshed": manifests_refreshed,
            "capsule_map_png": str(sync_res["capsule_map_png"]),
            "command_inventory": command_inventory,
            "test_guide_ref": TEST_GUIDE_REF,
            "commands_guide_block": commands_guide_block,
            "elapsed_s": float(sandbox_res["elapsed_s"]),
            "gates": dict(sandbox_res["report"].get("gates", {})),
        }

        audit_parquet: Optional[Path] = None
        report_txt: Optional[Path] = None
        if export_ascii:
            rep_paths = self.generate_stage40_audit_report(Path(out_dir), summary)
            audit_parquet = rep_paths["audit_parquet"]
            report_txt = rep_paths["report_txt"]

        return {
            "summary": summary,
            "sandbox": sandbox_res,
            "sync": sync_res,
            "promotion": promo_res,
            "audit_parquet": audit_parquet,
            "report_txt": report_txt,
        }
