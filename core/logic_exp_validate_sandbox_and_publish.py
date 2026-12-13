# core/logic_exp_validate_sandbox_and_publish.py

import json
import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional

from core.base_processor import BaseProcessor
from core.mixins.exp_validate_sandbox_and_publish import ExpSandboxDockerMixin
from core.utils.dag.exports_preflight_guard import (
    COMMERCIAL_BASELINE_TOI,
    _TEST_ONLY_DATASETS,
    load_parent_iso_lineage_and_overture,
    resolve_parent_iso_run_dir,
)

logger = logging.getLogger(__name__)


class ExpValidateSandboxAndPublishProcessor(ExpSandboxDockerMixin, BaseProcessor):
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
    ) -> Dict[str, Any]:
        """Atomically copies validated PNGs and sandbox report to release_dir/out_dir and updates lineage_manifest.json."""
        rel_assets = Path(release_dir) / "assets"
        rel_manifests = Path(release_dir) / "manifests"
        rel_assets.mkdir(parents=True, exist_ok=True)
        rel_manifests.mkdir(parents=True, exist_ok=True)
        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)

        synced_pngs: List[str] = []
        src_assets = Path(validation_out) / "assets"
        if src_assets.is_dir():
            for png_src in sorted(src_assets.glob("*.png")):
                dst = rel_assets / png_src.name
                tmp_png = rel_assets / f".{png_src.name}.tmp.{os.getpid()}"
                try:
                    shutil.copy2(png_src, tmp_png)
                    os.replace(tmp_png, dst)
                except Exception as exc:
                    tmp_png.unlink(missing_ok=True)
                    logger.error("[REG-EXP-04] [GLOBAL-ARC-27] Failed atomic PNG sync '%s' -> '%s': %s", png_src.as_posix(), dst.as_posix(), exc)
                    raise RuntimeError(
                        f"[REG-EXP-04] [GLOBAL-ARC-27] Failed atomic PNG sync '{png_src.as_posix()}' -> '{dst.as_posix()}': {exc}"
                    ) from exc
                synced_pngs.append(png_src.name)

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

        lineage_updated = False
        lineage_p = Path(run_dir) / "lineage_manifest.json"
        if lineage_p.is_file():
            try:
                lin_doc = json.loads(lineage_p.read_text(encoding="utf-8"))
                if isinstance(lin_doc, dict):
                    lin_doc["sandbox_image_digest"] = str(image_digest)
                    tmp_lin = lineage_p.parent / f".{lineage_p.name}.tmp.{os.getpid()}"
                    tmp_lin.write_text(json.dumps(lin_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                    os.replace(tmp_lin, lineage_p)
                    lineage_updated = True
            except Exception as exc:
                logger.error("[REG-EXP-04] [GLOBAL-ARC-27] Failed updating sandbox_image_digest in '%s': %s", lineage_p.as_posix(), exc)
                raise RuntimeError(
                    f"[REG-EXP-04] [GLOBAL-ARC-27] Failed updating sandbox_image_digest in '{lineage_p.as_posix()}': {exc}"
                ) from exc

        return {
            "pngs_synced": synced_pngs,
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
        """Runs DooD geo-sandbox validation, syncs artifacts, enforces COMMERCIAL benelux_fr_de promotion guard and audits."""
        sandbox_image = str(self.config["exp_validate_sandbox_and_publish.sandbox_image"]).strip().strip('"').strip("'")
        sandbox_memory_limit = str(self.config["exp_validate_sandbox_and_publish.sandbox_memory_limit"]).strip().strip('"').strip("'")
        sandbox_cpus = self.config["exp_validate_sandbox_and_publish.sandbox_cpus"]
        sandbox_user = str(self.config["exp_validate_sandbox_and_publish.sandbox_user"]).strip().strip('"').strip("'")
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
        )
        sync_res = self._sync_validated_artifacts(
            validation_out=validation_out,
            release_dir=Path(release_dir),
            out_dir=Path(out_dir),
            run_dir=Path(run_dir),
            image_digest=str(sandbox_res["image_digest"]),
        )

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

        summary: Dict[str, Any] = {
            "status": str(sandbox_res["report"].get("status", "PASS")),
            "catalog_version": catalog_version,
            "sandbox_image_digest": str(sandbox_res["image_digest"]),
            "release_mode": release_mode,
            "parent_iso_run_id": str(parent_ctx["parent_iso_run_id"]),
            "parent_active_toi": parent_active_toi,
            "parent_overture_dataset": parent_overture_dataset,
            "promotion_status": promotion_status,
            "promoted": bool(promo_res["promoted"]),
            "active_symlink": str(promo_res["active_link"]),
            "target_rel": str(promo_res["target_rel"]),
            "pngs_synced": len(sync_res["pngs_synced"]),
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
